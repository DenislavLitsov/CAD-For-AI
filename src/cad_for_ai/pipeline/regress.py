"""Regression files (section 8.15): checks.cadforai.json (or .yaml) in a workspace and
tests/regression/cases/R-*.json in this repository share one format:
{"cadforai": 1, "cases": [{"id", "title", "op", "with", "assert": [expr], "near_policy", "source", "pinned"}]}.

A case runs its op with `with`; each assertion is judged over the case's envelope (data, checks, verdict, findings,
models, files, ok, error, warn, summary; a bare metric name reads data.<name>) with the near band of the op's
accuracy and the case's near_policy, which defaults to fail: a regression that drifts inside the accuracy band on
the failing side fails. A case whose op errors is judged on its error envelope (ok == False, error.code == ...). When
an assertion cannot be evaluated (the op failed, or returned no such metric) the case is `error` and tells why. So is one
that an empty answer would pass, such as verdict != 'fail', when the call has failed (lib.intent.compile.judge).

A case guards a part, not one version of it: `case_params` leaves out the version a call was given, because every reply
names one and agents pass it on. A call that compares two versions keeps the older one. pinned: true says that a fixed
version is meant; without it check.regress warns when a newer one exists, also one that a recipe or a script reads.
"""

from __future__ import annotations

import contextlib
import copy
import json
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.errors import CadError

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.core.op import OpSpec
    from cad_for_ai.core.workspace import Workspace

__all__ = [
    "DEFAULT_FILE",
    "RUNS_CASES",
    "CaseOutcome",
    "add_case",
    "call_case",
    "case_params",
    "default_files",
    "models_checked",
    "next_case_id",
    "past_versions",
    "read_cases",
    "run_case",
    "write_cases",
]

DEFAULT_FILE = "checks.cadforai.json"
_DEFAULT_FILES = (DEFAULT_FILE, "checks.cadforai.yaml", "checks.cadforai.yml")
RUNS_CASES = ("check.regress", "report.card", "report.regress")  # ops that run or write the cases themselves
_ID_NUM_RE = re.compile(r"^R-(\d+)$")
_VERSION_RE = re.compile(r"v(\d+)")


def default_files(ws: Workspace) -> list[Path]:
    """The regression files of a project, the one that new cases go into first (empty: there is none yet)."""
    return [path for name in _DEFAULT_FILES if (path := ws.path_in(name)).is_file()]


def read_cases(path: Path, source: str = "") -> dict[str, Any]:
    """The regression document of `path` (JSON or YAML), validated as regression-1 (E_SCHEMA_INVALID listing every
    problem; a duplicate case id is a problem too)."""
    from cad_for_ai.core.schemas import validate
    from cad_for_ai.pipeline import schema as _schema  # noqa: F401 - registers regression-1
    from cad_for_ai.pipeline.load import read_document

    doc, problems = read_document(path, source or path.name)
    if problems:
        raise CadError("E_SCHEMA_INVALID", f"{source or path.name}: " + "; ".join(problems), "fix the file")
    validate(doc, "regression-1", source=source or path.name)
    ids = [str(c.get("id")) for c in doc.get("cases", [])]
    dups = sorted({i for i in ids if ids.count(i) > 1})
    if dups:
        raise CadError(
            "E_SCHEMA_INVALID",
            f"{source or path.name}: duplicate case ids {dups[:5]}",
            "give every case its own id",
        )
    return dict(doc)


def write_cases(path: Path, doc: Mapping[str, Any]) -> None:
    """Write a regression document as indented ASCII JSON (committed files diff well), atomically."""
    from cad_for_ai.core.workspace import atomic_write

    text = json.dumps(dict(doc), indent=2, ensure_ascii=True) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, text.encode("ascii"))


def next_case_id(cases: Sequence[Mapping[str, Any]]) -> str:
    """ "R-0001", "R-0002", ...: one more than the largest R-<n> id of the file (never reused)."""
    numbers = [int(m.group(1)) for c in cases if (m := _ID_NUM_RE.match(str(c.get("id", ""))))]
    n = max(numbers, default=0) + 1
    return f"R-{max(n, len(cases) + 1):04d}"


# ---------------------------------------------------------------------------------------------------------------
# adding a case


def add_case(
    ws: Workspace, case: Mapping[str, Any], file: str = DEFAULT_FILE, *, write: bool = True
) -> tuple[Path, str, int]:
    """Add a case (without its id) to a regression file: (the file, the new id, the number of cases in it). For the
    default file that is the one in use, also a YAML one. The workspace lock is held from reading to writing, so cases
    that are added at the same time are all kept. `write` false: only say what would be added (a recipe that adds a case
    can be a case itself, and a check adds none)."""
    from cad_for_ai.pipeline.load import is_yaml

    ws.ensure()
    with ws.lock():
        path = ws.path_in(file)
        in_use = default_files(ws) if file == DEFAULT_FILE else []
        path = in_use[0] if in_use else path
        others = [case for other in in_use[1:] for case in read_cases(other, ws.rel(other))["cases"]]
        doc = read_cases(path, ws.rel(path)) if path.is_file() else {"cadforai": 1, "cases": []}
        case_id = next_case_id([*doc["cases"], *others])
        doc["cases"] = [*doc["cases"], {"id": case_id, **case}]
        if write and is_yaml(path):
            _write_yaml(path, doc, ws.rel(path))
        elif write:
            write_cases(path, doc)
    return path, case_id, len(doc["cases"])


def _write_yaml(path: Path, doc: Mapping[str, Any], source: str) -> None:
    """Add the last case of `doc` to a YAML file. Only its lines are new: the comments and the layout of the rest belong
    to the person who wrote them."""
    from cad_for_ai.core.workspace import atomic_write, read_bytes
    from cad_for_ai.pipeline.load import parse_yaml

    parse_yaml("", source)  # E_DEP_MISSING without the yaml extra
    if not path.is_file():
        import yaml

        text = yaml.safe_dump(dict(doc), sort_keys=False, allow_unicode=True, width=100)
        atomic_write(path, text.encode("utf-8"))
        return
    data = read_bytes(path)
    text = data.decode("utf-8-sig")
    try:
        json.loads(text)
    except ValueError:
        pass
    else:  # JSON in a YAML file (which earlier versions made of it) has no comments to lose
        write_cases(path, doc)
        return
    plain = text.replace("\r\n", "\n")
    plain += "" if plain.endswith("\n") else "\n"
    case = doc["cases"][-1]
    old = parse_yaml(plain)[0]
    wanted = {**old, "cases": [*old["cases"], case]}
    new = next((text_ for text_ in _with_case(plain, case) if parse_yaml(text_)[0] == wanted), None)
    if new is None:
        raise CadError(
            "E_SCHEMA_INVALID",
            f"{source}: cannot add a case without rewriting the file, which would lose its comments",
            "write its cases as a plain list (- id: ...), or pass file= with a .json name",
            param="file",
        )
    if "\r\n" in text:
        new = new.replace("\n", "\r\n")
    atomic_write(path, new.encode("utf-8-sig" if data.startswith(b"\xef\xbb\xbf") else "utf-8"))


def _with_case(text: str, case: Mapping[str, Any]) -> Iterator[str]:
    """YAML `text` (its lines end in \\n) with `case` at the end of its `cases` list: right after the last item, or, when
    the end of that cannot be told (it ends in an alias), after the comments that follow it."""
    import yaml

    root = yaml.compose(text, Loader=yaml.SafeLoader)
    cases = next(value for key, value in root.value if key.value == "cases")
    if cases.flow_style:
        item = yaml.safe_dump(dict(case), default_flow_style=True, sort_keys=False, allow_unicode=True, width=1 << 30)
        at = cases.value[-1].end_mark.index if cases.value else cases.end_mark.index - 1
        yield f"{text[:at]}{', ' if cases.value else ''}{item.strip()}{text[at:]}"
        return
    lines = yaml.safe_dump([dict(case)], sort_keys=False, allow_unicode=True, width=100).splitlines(keepends=True)
    block = "".join(" " * cases.start_mark.column + line for line in lines)
    for end in (_last_mark(cases.value[-1]), cases.end_mark):
        at = text.index("\n", end.index) + 1 if end.column else end.index  # behind a comment on the last line
        yield text[:at] + block + text[at:]


def _last_mark(node: Any) -> Any:
    """Where the text of a YAML node ends. The end of a block list or mapping lies behind the comments that follow."""
    while getattr(node, "flow_style", None) is False and node.value:
        last = node.value[-1]
        node = last[1] if isinstance(last, tuple) else last
    return node.end_mark


# ---------------------------------------------------------------------------------------------------------------
# what a case asks


def case_params(spec: OpSpec, full: Mapping[str, Any], *, pinned: bool = False) -> tuple[dict[str, Any], list[str]]:
    """(`with` of a case that repeats the call of the stored result `full`, the models that its parameters name).

    Unused parameters are left out. A model is named without its version: the case checks the newest one. When the call
    names several versions of one model, it compares them: the one without a version, else the newest, stays open and
    the others keep theirs. `pinned` keeps every version that was read. What a recipe names in its steps was written
    there by its author and stays (`models_checked`)."""
    from cad_for_ai.core.execute import _model_refs
    from cad_for_ai.core.refs import parse_model_ref
    from cad_for_ai.core.schema import given

    params = copy.deepcopy(given(spec, full.get("params") or {}))
    read = full.get("inputs") or params  # the same parameters with the exact version of every model
    asked = []
    for path, ref in _model_refs(spec, params):
        if ref.startswith("model:"):  # how a stored result names a model object
            raise CadError(
                "E_PARAM_TYPE",
                "the result is about a model in memory, which a case could not find again",
                "save the model (cad.save(model, name)), measure it by its name and pass that result",
                param="from_result",
            )
        rest = _at(params, path)[len(ref) :]
        parsed = parse_model_ref(ref)
        name, _, version = str(_at(read, path)).removesuffix(rest).partition("@")
        if parsed.kind not in ("name", "result"):  # a file or a fixture has no versions
            name, version = ref, ""
        asked.append((path, rest, name, version, parsed.kind == "name" and parsed.version in (None, "latest")))
    models = []
    for path, rest, name, version, open_ in asked:
        versions = {row[3]: row[4] for row in sorted(asked, key=lambda row: row[4]) if row[2] == name}
        if any(versions.values()):
            free = open_
        else:
            free = version == max(versions, key=_number)
        model = name if (free and not pinned) or not version else f"{name}@{version}"
        models.append(model)
        _at(params, path[:-1])[path[-1]] = model + rest
    return params, list(dict.fromkeys(models))


def models_checked(ws: Workspace, case: Mapping[str, Any], read: Mapping[str, str]) -> tuple[list[str], list[str]]:
    """(the models of the project that a case checks, those of them that it checks in a fixed version: what becomes of the
    part later does not matter to it). `read` is what the run of the case has looked up (`CaseOutcome.read`), so this
    holds for a script, for a recipe that saves its result under the name of the part, and for a recipe in a file. A
    version that a call compares with the newest one is not a fixed one, and neither is the one that an op names in the
    calls it makes itself."""
    from cad_for_ai.core.reads import ABSENT

    compared: set[str] = set()
    alone: set[str] = set()
    for names in _calls(ws, case):
        for versions in names.values():
            (compared if "" in versions else alone).update(versions - {""})
    seen: dict[str, set[str]] = {}
    for key, digest in read.items():
        name, _, version = key.removeprefix("model:").partition("@")
        if not key.startswith("model:") or digest == ABSENT:
            continue
        exact = _exact(ws, f"{name}@{version}") if version else ""
        if not version or _VERSION_RE.fullmatch(version) or exact in alone:  # else a copy that a check has made
            seen.setdefault(name, set()).add(exact)
    fixed = {ref for versions in seen.values() for ref in versions if ref and ("" not in versions or ref in alone)}
    newest = {name for name, versions in seen.items() if "" in versions}
    known = {ref for versions in seen.values() for ref in versions}
    return sorted(newest | fixed | (compared & known)), sorted(fixed)


def _exact(ws: Workspace, ref: str) -> str:
    """name@vN of a reference to a version or a result (name@<hash> for content that no version lists)."""
    try:
        handle = ws.resolve(ref)
    except CadError:  # it is gone meanwhile
        return ref
    return str(handle) if handle.name else ref


def _calls(ws: Workspace, case: Mapping[str, Any]) -> Iterator[dict[str, set[str]]]:
    """What each call in a case names, the call of the case itself and the steps of recipes in its parameters (also of
    one in a file): {model: its versions as name@vN, "" for the newest}. $vars and $item stand for their values; what a
    step makes is no model of the project."""
    from cad_for_ai.core.execute import _model_refs
    from cad_for_ai.core.refs import parse_model_ref, split_model
    from cad_for_ai.core.registry import active
    from cad_for_ai.pipeline.load import read_pipeline
    from cad_for_ai.pipeline.refs import get_path, parse_dollar

    Known = dict[str, list[Any]]  # vars and item -> the mappings that their names can be looked up in

    def values(value: Any, known: Known) -> list[Any]:
        if not isinstance(value, str) or not value.startswith(("$", "=")):
            return [value]
        found = []
        for entry in known.get(value[1:].partition(".")[0], ()):
            with contextlib.suppress(CadError):
                found.append(get_path(entry, parse_dollar(value).path))
        return found

    def each(lists: Any, known: Known) -> list[Any]:
        named = lists.items() if isinstance(lists, Mapping) else ()
        rows = [(name, row) for name, value in named for row in values(value, known) if isinstance(row, (list, tuple))]
        return [{name: item} for name, row in rows for item in row]

    def named_by(op_name: str, asked: Any, known: Known) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        try:
            refs = list(_model_refs(active().get(op_name), asked)) if isinstance(asked, Mapping) else []
        except CadError:  # no such op, which the run of the case says
            return out
        for ref in [str(value) for _, text in refs for value in values(text, known)]:
            with contextlib.suppress(CadError):
                parsed = parse_model_ref(split_model(ref)[0] or ref)
                if parsed.kind == "name" and parsed.version in (None, "latest"):
                    out.setdefault(parsed.value, set()).add("")
                elif parsed.kind in ("name", "result"):
                    exact = _exact(ws, ref)
                    out.setdefault(exact.partition("@")[0], set()).add(exact)
        return out

    def look(value: Any, known: Known) -> Iterator[dict[str, set[str]]]:
        if isinstance(value, (list, tuple)):
            for item in value:
                yield from look(item, known)
        if not isinstance(value, Mapping):
            return
        lists = [*each(value.get("matrix"), known), *each(value.get("grid"), known)]
        known = {
            "vars": [*known["vars"], value.get("vars") or {}, *lists],
            "item": [*known["item"], *each(value.get("foreach"), known)],
        }
        if isinstance(value.get("op"), str):
            yield named_by(value["op"], value.get("with"), known)
        for key, item in value.items():
            if key == "pipeline" and isinstance(item, str):
                with contextlib.suppress(CadError):
                    item = read_pipeline(ws, item)[0]
            yield from look(item, known)

    return look({"op": case.get("op"), "with": case.get("with")}, {"vars": [], "item": []})


def _number(version: str) -> int:
    match = _VERSION_RE.fullmatch(version)
    return int(match.group(1)) if match else 0  # content that no version lists is older than every version


def _at(value: Any, path: Sequence[str | int]) -> Any:
    for part in path:
        value = value[part]
    return value


def past_versions(ws: Workspace, case: Mapping[str, Any], read: Mapping[str, str]) -> list[tuple[str, str]]:
    """(name@vN, what there is instead) of each model that a case checks in a version that is no longer the newest one
    (`models_checked`). Not for a case that says it is meant (pinned)."""
    out: list[tuple[str, str]] = []
    for ref in models_checked(ws, case, read)[1] if case.get("pinned") is not True else ():
        try:
            newest = ws.resolve(ref.partition("@")[0])
            if ws.resolve(ref).hash != newest.hash:
                out.append((ref, f"not the newest version {newest}"))
        except CadError as err:  # the part lies in the Trash
            out.append((ref, f"but {err.msg}"))
    return out


# ---------------------------------------------------------------------------------------------------------------
# running a case


@dataclass
class CaseOutcome:
    """The judgement of one case: status (worst assertion; `error` when one could not be evaluated), its assertions,
    the envelope id, the error of its op and the code of it, what the run has looked up (dependency -> digest) and the
    summary of the op."""

    id: str
    status: str
    outcomes: list[Any] = field(default_factory=list)
    rid: str | None = None
    error: str | None = None
    accuracy: dict[str, Any] = field(default_factory=dict)
    code: str | None = None
    read: dict[str, str] = field(default_factory=dict)
    summary: str | None = None

    def worst(self) -> Any:
        """The outcome that set the status (the first among equals)."""
        from cad_for_ai.lib.intent.compile import STATUS_ORDER

        if not self.outcomes:
            return None
        return min(self.outcomes, key=lambda o: -1 if o.error else STATUS_ORDER.get(o.status, 99))

    @property
    def why(self) -> str | None:
        """What went wrong with the case itself: its op or a step of its recipe failed, or an assertion cannot be
        evaluated. When the op has not come to the verdict that the case wants, what the op says. None when the values
        tell the whole story."""
        if self.status in ("pass", "near"):
            return None
        said = self.summary if any("verdict" in o.expr and o.status == "fail" for o in self.outcomes) else None
        return self.error or next((o.error for o in self.outcomes if o.error), said)


def call_case(ctx: Ctx, op_name: str, params: dict[str, Any]) -> dict[str, Any]:
    """A case's full envelope through ctx.call (cached, its code digest recorded), `warn` as the codes of its warnings and
    `read` as what the call has looked up; an op error becomes an ok=false envelope the assertions can read (ok,
    error.code, error.msg)."""
    import dataclasses

    from cad_for_ai.core import reads
    from cad_for_ai.core.registry import active

    before = len(ctx.warnings)
    deps, ctx.deps = ctx.deps, reads.Deps(ctx.deps.root)  # of this case alone
    try:
        active().get(op_name)  # its own error names the ops that are close; the one of an inner call does not
        result = ctx.call(op_name, **params)
    except CadError as err:
        return {"ok": False, "op": op_name, "error": err.to_dict(), "read": dict(ctx.deps)}
    finally:
        reads.absorb(deps, ctx.deps)
        read, ctx.deps = dict(ctx.deps), deps
    models = {k: (v if isinstance(v, str) else f"model:{getattr(v, 'kind', '?')}") for k, v in result.models.items()}
    return {
        "ok": True,
        "raw": {"failed": result.raw.get("failed")},
        "op": op_name,
        "summary": result.summary,
        "verdict": result.verdict,
        "data": dict(result.data),
        "checks": [dataclasses.asdict(c) for c in result.checks],
        "findings": [dataclasses.asdict(f) for f in result.findings],
        "models": models,
        "files": dict(result.files),
        "accuracy": dict(result.accuracy),
        "warn": [str(warning.get("code")) for warning in ctx.warnings[before:]],
        "read": read,
    }


def run_case(case: Mapping[str, Any], call: Callable[[str, dict[str, Any]], Mapping[str, Any]]) -> CaseOutcome:
    """Run one case: `call(op, params)` returns the case's full envelope (an error envelope for op errors)."""
    from cad_for_ai.core.check_files import as_judged
    from cad_for_ai.lib.intent.compile import judge, worst_status

    policy = str(case.get("near_policy") or "fail")
    full = call(str(case.get("op")), dict(case.get("with") or {}))
    accuracy = dict(full.get("accuracy") or {})
    outcomes, failure = judge(case["assert"], full, accuracy=accuracy, near_policy=policy)
    status = "error" if any(o.error for o in outcomes) else worst_status([o.status for o in outcomes])
    rid = str(full.get("id") or "") or None
    code, error = failure or (None, None)
    read, said = dict(full.get("read") or {}), as_judged(str(full.get("summary") or "")) or None
    return CaseOutcome(str(case.get("id")), status, outcomes, rid, error, accuracy, code, read, said)
