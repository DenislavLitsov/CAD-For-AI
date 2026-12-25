"""pytest-facing contract assertions (section 7.6) and the regression case runner (section 7.8).

The checks themselves live in cad_for_ai.plugins.contract; this module turns their problems into assertion errors
(failures) and warnings (warn-level problems), lists the ops a generic suite parametrizes over, and runs the JSON
regression cases of tests/regression/cases/ (format of section 8.15) inside cad_for_ai.testing.case_context(case),
which activates the core's fake ops for the cases that need them.

    from cad_for_ai.testing.contract import assert_contract, assert_plugin

    def test_my_op_contract():
        assert_contract("x.belt.length")            # spec, schema, run, errors, geometry and accept areas

    def test_my_plugin_file():
        assert_plugin("cadforai_plugins/belt.py")   # what `cadforai plugin test` runs, minus the plugin's own tests
"""

from __future__ import annotations

import contextlib
import json
import re
import warnings
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "CASE_ID_RE",
    "CaseOutcome",
    "ContractWarning",
    "appendix_a_ids",
    "assert_case",
    "assert_contract",
    "assert_errors",
    "assert_geometry",
    "assert_no_problems",
    "assert_plugin",
    "assert_run",
    "assert_schema",
    "assert_spec",
    "broken_modules",
    "case_file_problems",
    "case_names",
    "existing_case_ids",
    "load_cases",
    "missing_case_ids",
    "op_names",
    "plugin_sandbox",
    "provider_names",
    "run_case",
]

CASE_ID_RE = re.compile(r"^R-[a-z][a-z0-9]*-\d{4}(?:-[a-z0-9][a-z0-9_-]*)?$")
_FILE_RE = re.compile(r"^R-([a-z][a-z0-9]*)-(\d{4})\.json$")


class ContractWarning(UserWarning):
    """A warn-level contract problem (reported, never failing)."""


def assert_no_problems(problems: Iterable[Any], *, what: str = "") -> None:
    """Raise AssertionError listing every fail-level problem; warn-level problems become ContractWarnings."""
    fails, warns = [], []
    for p in problems:
        (fails if getattr(p, "sev", "fail") == "fail" else warns).append(p)
    for p in warns:
        warnings.warn(p.line(), ContractWarning, stacklevel=2)
    if fails:
        head = f"{what}: " if what else ""
        lines = "\n".join("  " + p.line() for p in fails)
        raise AssertionError(f"{head}{len(fails)} contract problems:\n{lines}")


def op_names(*, planned: bool = False, origin: str | None = "builtin", plugins: bool = False) -> list[str]:
    """The op names a generic suite parametrizes over: every op of a fresh registry's manifest (built-in ops by
    default; origin=None for all; plugins=True also loads installed distributions), without reserved contracts
    unless `planned`. The manifest is built in a temporary cache directory, so collecting tests never writes into
    the user's cache. Ops that land later are picked up by the next collection; modules that fail to import are
    listed by `broken_modules()`."""
    names = set()
    for key, entry in _collection_registry(plugins).manifest().items():
        if "@" in key:
            continue
        if not planned and entry.stability == "planned":
            continue
        if origin is not None and entry.origin != origin:
            continue
        names.add(entry.name)
    return sorted(names)


def provider_names(*, plugins: bool = True) -> list[str]:
    """Ops that implement a reserved contract (`implements=`), for the accept area of the generic suite: built-in
    ops and, with `plugins`, those of installed distributions (a fresh manifest, like op_names)."""
    names = set()
    for key, entry in _collection_registry(plugins).manifest().items():
        if "@" not in key and entry.implements and entry.stability != "planned":
            names.add(entry.name)
    return sorted(names)


_COLLECTION: dict[bool, Any] = {}
_COLLECT_DIRS: list[str] = []


def _collection_dir() -> str:
    """A fresh manifest cache directory under the system temp dir, removed when the process exits."""
    import atexit
    import tempfile

    path = tempfile.mkdtemp(prefix="cadforai-collect-")
    if not _COLLECT_DIRS:
        atexit.register(_remove_collection_dirs)
    _COLLECT_DIRS.append(path)
    return path


def _remove_collection_dirs(paths: Sequence[str] | None = None) -> None:
    """Remove the collection cache directories (`paths`, default all of them; errors ignored)."""
    import shutil

    for path in list(paths if paths is not None else _COLLECT_DIRS):
        shutil.rmtree(path, ignore_errors=True)
        if path in _COLLECT_DIRS:
            _COLLECT_DIRS.remove(path)


def _collection_registry(plugins: bool) -> Any:
    """One registry per process for test collection (its cache directory is removed at exit)."""
    from cad_for_ai.core.registry import Registry

    reg = _COLLECTION.get(plugins)
    if reg is None:
        reg = Registry(plugins=plugins, cache_dir=_collection_dir())
        _COLLECTION[plugins] = reg
    return reg


def broken_modules(*, plugins: bool = False) -> dict[str, str]:
    """Modules of cad_for_ai.ops (and installed plugins) that failed to import during the manifest build: module ->
    error text."""
    reg = _collection_registry(plugins)
    reg.manifest()
    return dict(reg.broken)


def _spec(name: str) -> Any:
    from cad_for_ai.plugins.contract import spec_of

    return spec_of(name)


def assert_spec(name: str, *, root: Path | None = None) -> None:
    """The spec area for op `name` (plus the literal codes of its module)."""
    from cad_for_ai.plugins import contract

    spec = _spec(name)
    problems = contract.check_spec(spec, root=root)
    if spec.module:
        problems += contract.check_source(spec.module)
    assert_no_problems(problems, what=name)


def assert_schema(name: str) -> None:
    """The schema area for op `name`."""
    from cad_for_ai.plugins import contract

    assert_no_problems(contract.check_schema(_spec(name)), what=name)


def _skip_if_unavailable(spec: Any) -> None:
    from cad_for_ai.plugins.contract import _missing_requirement

    missing = _missing_requirement(spec)
    if missing:
        import pytest

        pytest.skip(f"{spec.name} needs {missing}")


def assert_run(name: str, *, workspace: Path | None = None) -> None:
    """The run area for op `name` (every example twice, monitored). Skips when a requirement is missing here."""
    from cad_for_ai.plugins import contract

    spec = _spec(name)
    if spec.stability == "planned":
        return
    _skip_if_unavailable(spec)
    assert_no_problems(contract.check_run(spec, workspace=workspace), what=name)


def assert_errors(name: str, *, workspace: Path | None = None, max_examples: int = 20) -> None:
    """The errors area for op `name` (fixed bad values, then hypothesis draws)."""
    from cad_for_ai.plugins import contract

    spec = _spec(name)
    if spec.stability == "planned":
        return
    _skip_if_unavailable(spec)
    if workspace is None:
        workspace = _default_workspace()
    assert_no_problems(contract.check_errors(spec, workspace=workspace, max_examples=max_examples), what=name)


def assert_geometry(name: str, *, workspace: Path | None = None) -> None:
    """The geometry area for a producing op `name` (runs its examples once)."""
    from cad_for_ai.plugins import contract

    spec = _spec(name)
    if spec.stability == "planned" or spec.produces is None:
        return
    _skip_if_unavailable(spec)
    records = [
        contract.run_example(
            spec, ex.params, workspace=workspace, label=f"example {i}", setup=ex.setup, result_from=ex.result_from
        )
        for i, ex in enumerate(spec.examples, 1)
        if not contract._manual(ex)
    ]
    assert_no_problems(contract.check_geometry(spec, records, workspace=workspace), what=name)


def assert_contract(name: str, *, workspace: Path | None = None, max_examples: int = 20) -> None:
    """Every per-op area for `name`: spec, schema, run, geometry, errors and (providers) accept."""
    from cad_for_ai.plugins import contract

    spec = _spec(name)
    problems = contract.check_spec(spec)
    if spec.module:
        problems += contract.check_source(spec.module)
    if spec.stability != "planned":
        _skip_if_unavailable(spec)
        if workspace is None:
            workspace = _default_workspace()
        problems += contract.check_schema(spec)
        records: list[Any] = []
        problems += contract.check_run(spec, workspace=workspace, records=records)
        problems += contract.check_geometry(spec, records, workspace=workspace)
        problems += contract.check_errors(spec, workspace=workspace, max_examples=max_examples)
        problems += contract.check_accept(spec, workspace=workspace)
    assert_no_problems(problems, what=name)


def assert_plugin(target: str | Path, *, areas: Sequence[str] | None = None, max_examples: int = 20) -> None:
    """The whole kit on a plugin file, directory, distribution or op name (cadforai plugin test without the
    plugin's own tests)."""
    from cad_for_ai.plugins.contract import run_kit

    report = run_kit(target, areas=areas, max_examples=max_examples)
    for line in report.skipped:
        warnings.warn(f"skipped: {line}", ContractWarning, stacklevel=2)
    assert_no_problems(report.problems, what=str(target))


def _default_workspace() -> Path:
    from cad_for_ai.core.workspace import Workspace

    return Path(Workspace.find().root)


@contextlib.contextmanager
def plugin_sandbox(root: str | Path, *, include: Sequence[str] = ()) -> Iterator[Any]:
    """A temporary registry for tests that load plugin files from `root`: no walked packages and no installed
    plugins, only the ops named in `include` (copied from the registry active before), and every plugin file
    under `root` forgotten by the loader afterwards (a later test may load another file of the same name).
    Yields the Registry."""
    from cad_for_ai.core.registry import Registry, active, use_registry
    from cad_for_ai.plugins import loader
    from cad_for_ai.plugins.contract import spec_of

    base = Path(root)
    copied = [spec_of(name) for name in include]
    previous = active()
    reg = Registry(packages=(), plugins=False, cache_dir=base / ".kit-cache")
    for spec in copied:
        reg.register(spec)
    try:
        with use_registry(reg):
            yield reg
    finally:
        for path in [*base.rglob("*.py"), *base.rglob("*.cadforai.json")]:
            loader.forget_file(path)
        del previous


# ---------------------------------------------------------------------------------------------------------------
# regression cases


@dataclass
class CaseOutcome:
    """The result of one regression case: status pass, warn (a near miss allowed by near_policy "warn"), fail or
    skip, with one line per failed assertion."""

    id: str
    status: str
    failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    reason: str | None = None


def load_cases(directory: str | Path, *, strict: bool = True) -> list[tuple[Path, dict[str, Any]]]:
    """Every case of the R-<pkg>-<nnnn>.json files in `directory`, in file order: [(file, case)]. Raises
    ValueError naming every malformed file and every case id used twice (format of section 8.15); with
    strict=False the cases of the files that parse are returned anyway (`case_file_problems` lists the rest)."""
    out, problems = _load_cases(Path(directory))
    if problems and strict:
        raise ValueError("malformed regression files: " + "; ".join(problems))
    return out


def case_file_problems(directory: str | Path) -> list[str]:
    """Every problem of the regression files in `directory` (empty when load_cases would succeed)."""
    return _load_cases(Path(directory))[1]


def _load_cases(directory: Path) -> tuple[list[tuple[Path, dict[str, Any]]], list[str]]:
    out: list[tuple[Path, dict[str, Any]]] = []
    problems: list[str] = []
    for path in sorted(directory.glob("R-*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            problems.append(f"{path.name}: {exc}")
            continue
        problems += _file_problems(path, data)
        for case in data.get("cases", ()) if isinstance(data, Mapping) else ():
            if isinstance(case, Mapping):
                out.append((path, dict(case)))
    seen: dict[str, str] = {}
    for path, case in out:
        cid = str(case.get("id", ""))
        if cid in seen:
            problems.append(f"{path.name}: case id {cid} is also used in {seen[cid]}")
        seen.setdefault(cid, path.name)
    return out, problems


def _file_problems(path: Path, data: Any) -> list[str]:
    name = path.name
    if not _FILE_RE.match(name):
        return [f"{name}: file names are R-<pkg>-<nnnn>.json"]
    if not isinstance(data, Mapping) or data.get("cadforai") != 1 or not isinstance(data.get("cases"), list):
        return [f'{name}: expected {{"cadforai": 1, "cases": [...]}}']
    out = []
    stem = path.stem
    for i, case in enumerate(data["cases"], 1):
        if not isinstance(case, Mapping):
            out.append(f"{name}: case {i} is not an object")
            continue
        cid = str(case.get("id", ""))
        if not CASE_ID_RE.match(cid) or not (cid == stem or cid.startswith(stem + "-")):
            out.append(f"{name}: case id {cid!r} must be {stem} or {stem}-<variant>")
        if not isinstance(case.get("op"), str) or not case.get("op"):
            out.append(f"{name}: case {cid} has no op")
        if not isinstance(case.get("with", {}), Mapping):
            out.append(f"{name}: case {cid}: with must be an object")
        asserts = case.get("assert")
        if not isinstance(asserts, list) or not asserts or not all(isinstance(a, str) for a in asserts):
            out.append(f"{name}: case {cid}: assert must be a non-empty list of expressions")
        if case.get("near_policy", "fail") not in ("fail", "warn"):
            out.append(f"{name}: case {cid}: near_policy must be fail or warn")
    return out


def case_names(env: Any) -> dict[str, Any]:
    """The names a case's assertions see (section 4.14): the full-precision data (also as bare metric names), ok,
    verdict, checks (by id), findings, models, files, summary, error (the error object, {} when ok) and warn (the
    list of warning codes)."""
    full = dict(env.full or {}) if env is not None else {}
    if env is not None and not full:
        full = json.loads(env.to_json("full"))
    error = full.get("error") or {}
    return {
        "ok": bool(full.get("ok", False)),
        "verdict": full.get("verdict"),
        "data": dict(full.get("data") or {}),
        "checks": list(full.get("checks") or ()),
        "findings": list(full.get("findings") or ()),
        "models": dict(full.get("models") or {}),
        "files": dict(full.get("files") or {}),
        "summary": full.get("summary") or "",
        "error": dict(error),
        "warn": [str(w.get("code")) for w in full.get("warn") or () if isinstance(w, Mapping)],
        "_accuracy": dict(full.get("accuracy") or {}),
    }


def _near(expr: Any, names: Mapping[str, Any]) -> bool:
    """A failed comparison within the result's accuracy band (abs_<unit> of a suffixed bare metric name, else
    rel x |limit|)."""
    import ast

    from cad_for_ai.core.expr import explain
    from cad_for_ai.core.units import suffix_of

    try:
        info = explain(expr, names)
    except Exception:  # noqa: BLE001 - an expression that cannot be explained is not near
        return False
    lhs, rhs = info.get("lhs"), info.get("rhs")
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (lhs, rhs)):
        return False
    accuracy = names.get("_accuracy") or {}
    body = expr.tree.body
    tol = 0.0
    if isinstance(body, ast.Compare) and isinstance(body.left, ast.Name):
        unit = suffix_of(body.left.id)
        if unit is not None:
            tol = float(accuracy.get(f"abs_{unit}", 0.0) or 0.0)
    if not tol and "rel" in accuracy:
        tol = float(accuracy["rel"]) * abs(float(rhs))
    return tol > 0 and abs(float(lhs) - float(rhs)) <= tol


def run_case(case: Mapping[str, Any], *, workspace: Path | None = None) -> CaseOutcome:
    """Run one regression case: its op with `with` (in-process, cache off, inside testing.case_context(case)),
    then every assertion. A case whose op is not registered, or needs a requirement or tool missing here, is
    skipped with the reason; near_policy "warn" turns a near miss into a warning (default "fail")."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.execute import CallOptions, execute, in_process
    from cad_for_ai.core.expr import compile_expr, evaluate, reads
    from cad_for_ai.lib.intent.compile import judge
    from cad_for_ai.plugins.contract import _missing_requirement, spec_of
    from cad_for_ai.testing import case_context

    cid = str(case.get("id", "?"))
    op_name = str(case.get("op", ""))
    with case_context(case):
        try:
            spec = spec_of(op_name)
        except CadError as exc:
            if exc.code in ("E_OP_UNKNOWN", "E_OP_VERSION"):
                return CaseOutcome(cid, "skip", reason=f"op {op_name} is not registered here ({exc.msg})")
            raise
        missing = _missing_requirement(spec)
        if missing:
            return CaseOutcome(cid, "skip", reason=f"{op_name} needs {missing}")
        opts = CallOptions(cache=False, workspace=Path(workspace) if workspace is not None else None)
        with in_process():
            env = execute(op_name, dict(case.get("with") or {}), opts)
    if not env.ok and env.error is not None and env.error.code == "E_TOOL_MISSING":
        return CaseOutcome(cid, "skip", reason=f"{op_name}: {env.error.msg}")
    names = case_names(env)
    policy = str(case.get("near_policy", "fail"))
    outcome = CaseOutcome(cid, "pass")
    expected = env.ok  # an error answer has no findings and no verdict: nothing is wrong with it but `ok` and `error`
    for text in case.get("assert") or ():
        try:
            expr = compile_expr(str(text))
            expected = expected or any(re.match(r"(ok|error)\b", path) for path in reads(expr, names))
            ok = bool(evaluate(expr, names))
        except CadError as exc:
            outcome.failures.append(f"{text}: {exc.msg}")
            continue
        if ok:
            continue
        if policy == "warn" and _near(expr, names):
            outcome.warnings.append(f"{text}: near miss within the accuracy band")
            continue
        detail = _explain(expr, names)
        outcome.failures.append(f"{text}: false{detail}")
    if not expected and not outcome.failures:
        outcome.failures.append("no assertion says that an error is expected")
    if env.ok and not outcome.failures:
        judged, failure = judge(list(case.get("assert") or ()), env.result)
        # a step of a recipe has not run, and nothing says that this is expected
        if failure is not None and any(out.error for out in judged):
            outcome.failures.append(failure[1])
    if outcome.failures:
        outcome.status = "fail"
        if not env.ok and env.error is not None:
            outcome.failures.append(f"(the op failed: {env.error.code} {env.error.msg})")
    elif outcome.warnings:
        outcome.status = "warn"
    return outcome


def _explain(expr: Any, names: Mapping[str, Any]) -> str:
    from cad_for_ai.core.expr import explain

    with contextlib.suppress(Exception):
        info = explain(expr, names)
        if info.get("lhs") is not None:
            return f" (lhs {info['lhs']!r}, rhs {info['rhs']!r})"
    return ""


def assert_case(case: Mapping[str, Any], *, workspace: Path | None = None) -> CaseOutcome:
    """Run a regression case and raise AssertionError listing its failed assertions; skips through pytest.skip;
    near misses allowed by near_policy "warn" become ContractWarnings."""
    outcome = run_case(case, workspace=workspace)
    if outcome.status == "skip":
        import pytest

        pytest.skip(outcome.reason or "skipped")
    for line in outcome.warnings:
        warnings.warn(f"{outcome.id}: {line}", ContractWarning, stacklevel=2)
    if outcome.status == "fail":
        raise AssertionError(f"{outcome.id}: " + "; ".join(outcome.failures))
    return outcome


# ---------------------------------------------------------------------------------------------------------------
# appendix A: every regression case id named in the lessons table exists as a case file

_CASE_REF_RE = re.compile(r"R-([a-z][a-z0-9]*)-(\d{4})")
_CASE_RANGE_RE = re.compile(r"R-([a-z][a-z0-9]*)-(\d{4})`?\s*(?:\.\.\.|\.\.|-|to)\s*`?R-\1-(\d{4})")


def appendix_a_ids(text: str) -> list[str]:
    """The regression case ids named in the table of "## Appendix A" of an ARCHITECTURE.md text, sorted and unique.
    A range written `R-slice-0001` ... `R-slice-0007` names every number in it. Raises ValueError when the
    section is missing."""
    start = text.find("\n## Appendix A")
    if start < 0:
        raise ValueError("no '## Appendix A' section")
    end = text.find("\n## ", start + 1)
    section = text[start : end if end > 0 else len(text)]
    ids: set[str] = set()
    for line in section.splitlines():
        if not line.startswith("|"):
            continue
        for pkg, first, last in _CASE_RANGE_RE.findall(line):
            ids.update(f"R-{pkg}-{n:04d}" for n in range(int(first), int(last) + 1))
        ids.update(f"R-{pkg}-{num}" for pkg, num in _CASE_REF_RE.findall(line))
    return sorted(ids)


def existing_case_ids(directory: str | Path) -> set[str]:
    """Every case id found in the R-<pkg>-<nnnn>.json files of `directory` (malformed files included as far as
    they parse), plus each file's own id when it holds a case <file stem>[-<variant>]."""
    out: set[str] = set()
    for path, case in load_cases(directory, strict=False):
        cid = str(case.get("id", ""))
        out.add(cid)
        if cid == path.stem or cid.startswith(path.stem + "-"):
            out.add(path.stem)
    return out


def missing_case_ids(ids: Iterable[str], directory: str | Path) -> list[str]:
    """The ids of `ids` with no case file in `directory`: R-<pkg>-<nnnn> needs R-<pkg>-<nnnn>.json holding a case
    with that id or a variant of it."""
    found = existing_case_ids(directory)
    return [cid for cid in ids if cid not in found]
