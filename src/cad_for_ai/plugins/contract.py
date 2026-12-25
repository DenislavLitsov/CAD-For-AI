"""The contract kit of section 7.6: the checks every op, plugin and built-in module must pass.

Areas and what they check (each problem is a `Problem(area, check, target, msg, sev)`):

- spec: name grammar and namespace ownership, semver, summary, documented and schema-able params, unit suffixes
  (longest-suffix rule, plus parameters and metrics that look dimensional but carry no unit), reserved parameter
  names, None defaults, returns, >= 1 example, registered error and finding codes (declared ones and every literal
  code in the module source; a plugin's own codes carry its prefix E_X_<P>_ / W_X_<P>_ / X_<P>_), validated_by
  of stable ops, >= 1 analytic Case (a finite number to match) for every @interface, and for an op that gets a model
  of the kind it makes under another name than `model`, whether it edits this one or derives something from it.
- import: a fresh interpreter installs a meta-path finder over the heavy libraries (HEAVY_MODULES), records what
  `import cad_for_ai` pulls in, then imports the modules with those libraries blocked; each attempt is charged to
  the module whose code made it, or to the target being imported when that module is not a target ("scipy via
  <helper>"); output at import is recorded; optionally the incremental import time (best of 3, budget 0.3 s over
  `import cad_for_ai`).
- schema: JSON Schema 2020-12 validity, every example validates, the describe text builds, signature line budget.
- run: every example runs in-process with nothing written to file descriptor 1, files written only inside the
  workspace or a temp dir, Python threads within the call's len(ctx.cpus) + 1 (call_cpus fixes ctx.cpus), the cost
  class's time limit, declared metric keys, JSON-safe and finite data, the normal envelope within 600 tokens, an
  ASCII summary within 160 characters, `expect` values within tolerance and two successful runs of a deterministic
  op with identical envelopes (meta and volatile metrics out).
- errors: bad inputs (wrong types, zero or negative values, NaN, empty, clockwise and degenerate outlines, a
  non-manifold surface, unknown refs, wrong units), fixed ones and hypothesis-drawn ones, must give a registered
  error code with a fix, never a raw exception (E_INTERNAL) and never a silently empty result (no metric value,
  check, finding, model or file).
- geometry: models of producing ops are non-empty, valid, have every face named, no sliver bodies, the declared body
  count and plausible millimetre sizes (check.solid too when it is registered).
- calls: every literal ctx.call / ctx.submit target is an op of the same package or a declared call.
- accept: a provider (`implements=`) passes its interface's acceptance cases.
- layering: lib/<area> imports only core, kernel, types and its own area (AST scan).

Golden files and the regression runner live in cad_for_ai.testing (golden.py, contract.py); the pytest-facing
assertions too. pytest, hypothesis and jsonschema (the plugin-dev extra) are imported inside the functions that
need them.
"""

from __future__ import annotations

import ast
import contextlib
import dataclasses
import fnmatch
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from cad_for_ai.core.op import Case, OpSpec
    from cad_for_ai.core.result import Envelope

__all__ = [
    "AREAS",
    "COST_LIMITS_S",
    "COUNTED_WORDS",
    "DESCRIBE_TOKENS",
    "ENVELOPE_TOKENS",
    "HEAVY_MODULES",
    "IMPORT_BUDGET_S",
    "REPOSITORY_AREAS",
    "SIG_TOKENS",
    "KitReport",
    "LoadedTarget",
    "Problem",
    "RunRecord",
    "assert_names",
    "bad_inputs",
    "call_cpus",
    "case_close",
    "case_files_dir",
    "check_accept",
    "check_calls",
    "check_code_prefixes",
    "check_errors",
    "check_geometry",
    "check_import",
    "check_layering",
    "check_rules_pack",
    "check_run",
    "check_schema",
    "check_source",
    "check_spec",
    "copy_case_files",
    "load_target",
    "normalize_envelope",
    "package_of",
    "resolve_path",
    "resolve_target",
    "run_example",
    "run_kit",
    "scan_calls",
    "spec_of",
    "work_packages",
]

AREAS: tuple[str, ...] = (
    "spec",
    "import",
    "schema",
    "run",
    "errors",
    "geometry",
    "carry",
    "calls",
    "accept",
    "golden",
    "layering",
)
# Libraries that importing cad_for_ai, an op module, a CLI command module, cad_for_ai.mcp, cad_for_ai.serve or
# cad_for_ai.pipeline must not load (section 2.2): they are imported inside functions.
HEAVY_MODULES: tuple[str, ...] = (
    "scipy",
    "shapely",
    "skimage",
    "trimesh",
    "networkx",
    "OCP",
    "build123d",
    "pyvista",
    "vtk",
    "mcp",
    "yaml",
    "ezdxf",
    "psutil",
)
COST_LIMITS_S: Mapping[str, float] = {"instant": 10.0, "fast": 60.0, "slow": 600.0, "heavy": 3600.0}
# Areas that check the repository as a whole; run_kit names them as skipped when asked for on a target.
REPOSITORY_AREAS: Mapping[str, str] = {
    "carry": "runs over the merged tree in tests/contract/test_carry.py (integration), not on one target",
    "golden": "compares tests/golden/<op>.json in tests/contract/test_golden.py (cad_for_ai.testing.golden)",
    "layering": "scans lib/<area> imports of the repository in tests/contract/test_layering.py (check_layering)",
}
IMPORT_BUDGET_S = 0.3
ENVELOPE_TOKENS = 600  # detail=normal (section 9)
SIG_TOKENS = 40  # one signature line
DESCRIBE_TOKENS = 350
SIG_MAX_CHARS = 160
SUMMARY_MAX_CHARS = 160
OP_SUMMARY_MAX = 90
CASE_FILES = "case_files"  # templates/case_files: inputs of the interface acceptance cases

_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*){1,2}$")
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
_ERROR_CODE_RE = re.compile(r"^[EW]_[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*$")
_FINDING_CODE_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$")
_ID_RE = re.compile(r"\b([rjp])([:-])([0-9a-f]{8,64})\b")
# Words that make a number dimensional when its name has no unit suffix (spec.unit_suffix heuristics).
DIMENSIONAL_WORDS = frozenset(
    {
        "length",
        "width",
        "height",
        "depth",
        "thickness",
        "thick",
        "radius",
        "diameter",
        "dia",
        "distance",
        "dist",
        "gap",
        "offset",
        "clearance",
        "wall",
        "size",
        "angle",
        "mass",
        "weight",
        "force",
        "load",
        "torque",
        "pressure",
        "stress",
        "time",
        "duration",
        "speed",
        "velocity",
        "feed",
        "temperature",
        "temp",
        "area",
        "volume",
        "density",
        "pitch",
        "span",
        "stroke",
        "travel",
        "deflection",
        "kerf",
        "spacing",
        "stepover",
        "elevation",
        "rise",
    }
)
# Last words of a count metric that name what is counted (`z_gap_min_layers`, `holes`): not dimensional.
COUNTED_WORDS = frozenset(
    {
        "layers",
        "lines",
        "passes",
        "count",
        "n",
        "steps",
        "cycles",
        "holes",
        "bodies",
        "faces",
        "edges",
        "points",
        "tris",
        "parts",
        "islands",
        "levels",
        "risers",
        "moves",
        "segments",
        "sheets",
        "teeth",
        "turns",
        "loops",
        "poses",
        "copies",
        "evaluations",
        "zones",
    }
)
_UNIT_WORDS = re.compile(
    r"\b(?:mm|millimet(?:er|re)s?|cm|inch(?:es)?|degrees?|deg|radians?|seconds?|minutes?|hours?|newtons?|"
    r"N/mm|MPa|GPa|kPa|g/cm3|kg|grams?|celsius|kelvin|mm2|mm3)\b"
)
_E_INTERNAL = "E_INTERNAL"
_SKIP_CODES = ("E_DEP_MISSING", "E_TOOL_MISSING")
_NON_NUMERIC_UNITS = frozenset({"bool", "str", "enum", "ref", "table", "path"})  # metrics whose values are not numbers


# ---------------------------------------------------------------------------------------------------------------
# results


@dataclass(frozen=True)
class Problem:
    """One contract violation: the area of section 7.6, a short check id, the op, module or file it concerns, a
    one-line message and a severity ("fail" fails the kit, "warn" is reported only)."""

    area: str
    check: str
    target: str
    msg: str
    sev: str = "fail"

    def line(self) -> str:
        """`<area>.<check> <target>: <msg>` (what reports and assertion messages print)."""
        return f"{self.area}.{self.check} {self.target}: {self.msg}"

    def to_dict(self) -> dict[str, str]:
        """The problem as a JSON object."""
        return {"area": self.area, "check": self.check, "target": self.target, "msg": self.msg, "sev": self.sev}


@dataclass
class KitReport:
    """What `run_kit` found for one target: the ops and modules checked, every problem, the number of checks run per
    area, what was skipped and why, and the result of the target's own tests."""

    target: str
    ops: list[str] = field(default_factory=list)
    modules: list[str] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    checks: dict[str, int] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)
    tests: dict[str, Any] | None = None
    loaded: LoadedTarget | None = field(default=None, repr=False, compare=False)  # what load_target resolved

    @property
    def failures(self) -> list[Problem]:
        """The problems with severity "fail"."""
        return [p for p in self.problems if p.sev == "fail"]

    @property
    def ok(self) -> bool:
        """True when nothing failed (warnings allowed) and the target's own tests passed."""
        tests_ok = self.tests is None or self.tests.get("exit", 0) in (0, 5)  # 5: pytest collected no tests
        return not self.failures and tests_ok

    def add(self, problems: Iterable[Problem], area: str | None = None, checks: int = 1) -> None:
        """Record problems (and count `checks` checks run for `area`)."""
        self.problems.extend(problems)
        if area is not None:
            self.checks[area] = self.checks.get(area, 0) + checks

    def summary(self) -> str:
        """A one-line summary within 160 characters: "PASS 3 ops, 41 checks" or "FAIL 2 problems: run.stdout
        x.a.b; ...". Problem names are listed whole (repeats counted, "x3"), the rest as "(+N more)"."""
        n = sum(self.checks.values())
        if self.ok:
            warn = len(self.problems)
            tail = f", {warn} warnings" if warn else ""
            return f"PASS {len(self.ops)} ops, {n} checks{tail}"
        fails = self.failures
        tests = ""
        if self.tests is not None and self.tests.get("exit", 0) not in (0, 5):
            tests = f"; own tests failed ({self.tests.get('summary', 'exit ' + str(self.tests.get('exit')))})"
        if not fails:
            return f"FAIL{tests}"[:SUMMARY_MAX_CHARS]
        counts: dict[str, int] = {}
        for p in fails:
            label = f"{p.area}.{p.check} {p.target}"
            counts[label] = counts.get(label, 0) + 1
        labels = [label + (f" x{k}" if k > 1 else "") for label, k in counts.items()]
        prefix = f"FAIL {len(fails)} problems: "
        shown: list[str] = []
        for i, label in enumerate(labels[:3]):
            rest = len(labels) - i - 1
            tail = f" (+{rest} more)" if rest else ""
            if len(prefix + "; ".join([*shown, label]) + tail + tests) > SUMMARY_MAX_CHARS:
                break
            shown.append(label)
        if not shown:  # one very long name: cut it, but say how many follow
            rest = len(labels) - 1
            tail = f" (+{rest} more)" if rest else ""
            room = max(10, SUMMARY_MAX_CHARS - len(prefix) - len(tail) - len(tests))
            shown = [labels[0][:room]]
        more = len(labels) - len(shown)
        text = prefix + "; ".join(shown) + (f" (+{more} more)" if more else "") + tests
        return text[:SUMMARY_MAX_CHARS]

    def to_dict(self, limit: int = 20) -> dict[str, Any]:
        """The report as one compact JSON object (what `cadforai plugin test` prints)."""
        out: dict[str, Any] = {
            "ok": self.ok,
            "target": self.target,
            "summary": self.summary(),
            "verdict": "pass" if self.ok else "fail",
            "ops": list(self.ops),
            "checks": dict(self.checks),
        }
        if self.problems:
            ordered = sorted(self.problems, key=lambda p: (p.sev != "fail", p.area, p.target, p.check))
            out["problems"] = {"n": len(ordered), "top": [p.to_dict() for p in ordered[:limit]]}
        if self.skipped:
            out["skipped"] = list(self.skipped[:limit])
        if self.tests is not None:
            out["tests"] = dict(self.tests)
        return out


@dataclass
class RunRecord:
    """One in-process run of an op with the kit's monitors: the envelope, wall time, bytes written to file
    descriptor 1, files written outside the allowed roots and the peak number of extra Python threads."""

    op: str
    label: str
    params: dict[str, Any]
    env: Envelope | None = None
    seconds: float = 0.0
    stdout: bytes = b""
    writes: list[str] = field(default_factory=list)
    threads: int = 0
    skipped: str | None = None
    cpus: int | None = None  # len(ctx.cpus) of the call (None: not fixed by the kit, every allowed CPU)

    @property
    def full(self) -> dict[str, Any]:
        """The stored full-precision envelope (results/<fs id>.json content)."""
        if self.env is None:
            return {}
        return dict(self.env.full or json.loads(self.env.to_json("full")))

    def rendered(self, detail: str = "normal") -> dict[str, Any]:
        """The rendered envelope at `detail` as a dict."""
        if self.env is None:
            return {}
        return json.loads(self.env.to_json(detail))  # type: ignore[arg-type]


# ---------------------------------------------------------------------------------------------------------------
# small helpers


def spec_of(name: str) -> OpSpec:
    """The spec registered under exactly `name` (latest major); unlike Registry.get, an interface is not resolved
    to its provider, so two loaded providers (E_OP_CONFLICT when the interface is called) do not hide it. Raises
    CadError E_OP_UNKNOWN when no such op is registered."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.registry import active

    reg = active()

    def latest() -> OpSpec | None:
        found = [s for s in reg.specs() if s.name == name]
        if not found:
            return None
        return max(found, key=lambda s: int(s.version.split(".")[0]) if s.version.split(".")[0].isdigit() else 0)

    spec = latest()
    if spec is not None:
        return spec
    try:
        spec = reg.get(name)  # imports the module that registers `name`
    except CadError as exc:
        if exc.code != "E_OP_CONFLICT":
            raise
        spec = latest()  # the interface is registered; only its provider is ambiguous
        if spec is None:
            raise
        return spec
    if spec.name != name:  # an interface resolved to its provider: load the interface itself
        return latest() or spec
    return spec


def resolve_path(data: Any, path: str) -> Any:
    """Read an expectation such as levels[1].tris or levels[1][0]. Raise KeyError for a missing metric."""
    from cad_for_ai.core.examples import resolve_metric

    return resolve_metric(data, path)


def case_close(actual: Any, expected: Any, rel: float) -> bool:
    """The comparison of an interface acceptance Case: |actual - expected| <= rel x |expected|, and for an
    expected value of 0 the tolerance is absolute (|actual| <= rel). Non-numbers compare equal."""
    if isinstance(expected, bool) or not isinstance(expected, (int, float)):
        return bool(actual == expected)
    if isinstance(actual, bool) or not isinstance(actual, (int, float)) or not math.isfinite(float(actual)):
        return False
    if expected == 0:
        return abs(float(actual)) <= float(rel)
    # Form the closed interval first. Subtracting 0.95 from 1.0 would
    # otherwise reject the exact upper endpoint of [0.9, 1.0].
    center = float(expected)
    delta = float(rel) * abs(center)
    return center - delta <= float(actual) <= center + delta


def _example_close(actual: Any, expected: Any, tol: float) -> bool:
    """The comparison of an Example's expect: |actual - expected| <= tol (absolute; a boolean result reads as 0 or
    1); non-numbers compare equal."""
    if isinstance(expected, bool) or not isinstance(expected, (int, float)):
        return bool(actual == expected)
    if not isinstance(actual, (int, float)) or not math.isfinite(float(actual)):
        return False
    return abs(float(actual) - float(expected)) <= float(tol)


def normalize_envelope(env: Mapping[str, Any], volatile: Iterable[str] = ()) -> dict[str, Any]:
    """A rendered envelope without the parts that legitimately differ between identical runs: `meta`, the result
    id (it carries the code digest), volatile metrics, and result, job and plugin ids inside strings (file paths,
    messages), which become "r:<id>" / "r-<id>"."""
    skip = set(volatile)
    out: dict[str, Any] = {}
    for key, value in env.items():
        if key in ("meta", "id"):
            continue
        if key == "data" and isinstance(value, Mapping):
            value = {k: v for k, v in value.items() if k not in skip}
        if key == "more" and isinstance(value, list):
            value = [p for p in value if not (isinstance(p, str) and p.startswith("data.") and p[5:] in skip)]
        out[key] = _strip_ids(value)
    return out


def _strip_ids(value: Any) -> Any:
    if isinstance(value, str):
        return _ID_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}<id>", value)
    if isinstance(value, Mapping):
        return {k: _strip_ids(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_strip_ids(v) for v in value]
    return value


def _volatile(spec: OpSpec) -> list[str]:
    return [k for k, m in spec.returns.items() if getattr(m, "volatile", False)]


def _code_registered(code: str) -> bool:
    from cad_for_ai.core.errors import code_info

    return code_info(code) is not None


def _finding_registered(code: str) -> bool:
    from cad_for_ai.core.errors import FINDINGS, FindingInfo

    if code in FINDINGS:
        return True
    try:
        from cad_for_ai.core.registry import active

        return isinstance(active().extension("code", code), FindingInfo)
    except Exception:  # noqa: BLE001 - a registry problem means "not found here"
        return False


def _module_file(module: str) -> Path | None:
    mod = sys.modules.get(module)
    file = getattr(mod, "__file__", None) if mod is not None else None
    if file:
        path = Path(file)
        return path if path.suffix == ".py" and path.is_file() else None
    try:
        import importlib.util

        found = importlib.util.find_spec(module)
    except (ImportError, ValueError):
        return None
    origin = getattr(found, "origin", None) if found is not None else None
    return Path(origin) if isinstance(origin, str) and origin.endswith(".py") and Path(origin).is_file() else None


def _is_planned(spec: OpSpec) -> bool:
    return spec.stability == "planned"


def _cpus() -> int:
    try:
        from cad_for_ai.runner.cpu import allowed_cpus

        cpus = len(tuple(allowed_cpus()))
        if cpus:
            return cpus
    except Exception:  # noqa: BLE001 - the runner's CPU probe is optional here
        return max(1, os.cpu_count() or 1)
    return max(1, os.cpu_count() or 1)


# ---------------------------------------------------------------------------------------------------------------
# spec


def _plugin_segment(name: str) -> str | None:
    parts = name.split(".")
    return parts[1] if parts[0] == "x" and len(parts) == 3 else None


def check_spec(spec: OpSpec, *, plugin: str | None = None, root: Path | None = None) -> list[Problem]:
    """The spec area for one op (see the module docstring). `plugin`: the plugin name the op must use as its x.*
    namespace; `root`: the repository root, to check that validated_by test ids exist."""
    from cad_for_ai.core import taxonomy
    from cad_for_ai.core.op import NON_UNIT_METRICS, RESERVED_PARAMS, acceptance
    from cad_for_ai.core.units import suffix_of

    out: list[Problem] = []
    target = spec.name

    def add(check: str, msg: str, sev: str = "fail") -> None:
        out.append(Problem("spec", check, target, msg, sev))

    planned = _is_planned(spec)
    if not _NAME_RE.match(spec.name):
        add("name", "the name must match ^[a-z][a-z0-9_]*(\\.[a-z][a-z0-9_]*){1,2}$")
    ns = spec.name.split(".")[0]
    if spec.origin == "builtin":
        if ns == "x" or ns not in taxonomy.BY_NAMESPACE:
            add("namespace", f"built-in ops use a namespace of the taxonomy (cadforai ops lists them), not {ns!r}")
    elif spec.origin != "stub":
        if ns != "x" and not planned:
            add(
                "namespace",
                "plugin ops are named x.<plugin>.<op>; a built-in namespace takes plugins only through implements=",
            )
        segment = _plugin_segment(spec.name)
        if plugin is not None and segment is not None and segment != plugin:
            add("namespace", f"op is named x.{segment}.*, but the plugin is named {plugin!r}")
    if not isinstance(spec.version, str) or not _SEMVER_RE.match(spec.version):
        add("version", f"version {spec.version!r} is not semver MAJOR.MINOR.PATCH")
    if not spec.summary:
        add("summary", "the docstring needs a summary line")
    elif len(spec.summary) > OP_SUMMARY_MAX or not spec.summary.isascii():
        add("summary", f"summary is {len(spec.summary)} chars or not ASCII (<= {OP_SUMMARY_MAX} ASCII chars)")
    out += _param_problems(spec)
    props = (spec.params_schema or {}).get("properties") or {}
    injected = {"feature", "save_as"} if spec.produces is not None else set()
    for name in props:
        if name in RESERVED_PARAMS and name not in injected:
            add("reserved_param", f"{name!r} is a reserved parameter name (call options and injected params)")
    for name, schema in props.items():
        if name in injected:
            continue
        why = _looks_dimensional(name, schema)
        if why:
            add(
                "unit_suffix",
                f"parameter {name!r} looks dimensional ({why}) but has no unit suffix: annotate it with a unit type "
                f"(PosLength, Angle, ...) and name it <name>_<unit>",
                "fail" if why.startswith("the word") else "warn",
            )
    for key, metric in spec.returns.items():
        suffix = suffix_of(key)
        unit = getattr(metric, "unit", None)
        if suffix is not None and unit != suffix:
            add("unit_suffix", f"metric {key!r} ends in _{suffix} but declares unit {unit!r}")
        elif suffix is None and unit not in NON_UNIT_METRICS:
            add("unit_suffix", f"metric {key!r} has unit {unit!r} but no _{unit} suffix")
        elif suffix is None:
            words = key.split("_")
            hit = sorted(set(words) & DIMENSIONAL_WORDS)
            counted = unit == "count" and words[-1] in COUNTED_WORDS
            # A USD time code is a coordinate. The stage defines its conversion to seconds.
            explicit_factor = unit == "factor" and (words[-1] in ("factor", "factors") or key == "time_code")
            if hit and unit in ("count", "factor") and not (counted or explicit_factor):
                add("unit_suffix", f"metric {key!r} looks dimensional ({hit[0]}) but has no unit suffix", "warn")
    if not planned and not spec.examples:
        if spec.origin.startswith("composite:"):  # the composite-1 format has no examples (section 7.5)
            add("example", "a composite op has no example; its tests run it", "warn")
        else:
            add(
                "example",
                "an op needs >= 1 example on fixtures or inline values (one that needs workspace results or files "
                "sets note='manual: <why>' and is not run)",
            )
    for code in spec.errors:
        if not _ERROR_CODE_RE.match(code) or not _code_registered(code):
            add("code", f"declared error code {code} is not registered (register_error in the op module)")
    for code in spec.findings:
        if not _FINDING_CODE_RE.match(code) or not _finding_registered(code):
            add("code", f"declared finding code {code} is not registered (register_finding in the op module)")
    if spec.stability == "stable" and not spec.validated_by:
        add("validated_by", "a stable op needs validated_by (>= 1 analytic test id)")
    if (main := _undeclared_input(spec)) is not None:
        add(
            "main_input",
            f"the op makes a model from the one in {main!r}: declare edits={main!r} when it changes this model (the "
            f"result is its next version), derives={main!r} when it makes something else of it",
            "fail" if spec.origin == "builtin" else "warn",
        )
    if root is not None:
        out += _validated_by_problems(spec, root)
    if spec.implements:
        out += _implements_problems(spec)
    cases = acceptance(spec.name) if planned else _builtin_cases(spec)
    if planned and not cases:
        add("interface_case", "an @interface (stability planned) needs >= 1 analytic acceptance Case")
    for i, case in enumerate(cases, 1):
        out += _case_problems(spec, case, i)
    return out


def _undeclared_input(spec: OpSpec) -> str | None:
    """The parameter that takes a single model of the kind the op makes and is not called `model`, when the op does not
    say what it does with it. The result is then called after the op, and who goes on with the plain name of the input
    starts from the old one again."""
    from cad_for_ai.core.ctx import PART_KINDS
    from cad_for_ai.core.schema import _typed_params

    if spec.produces is None or spec.edits or spec.derives or _is_planned(spec) or spec.origin.startswith("composite:"):
        return None
    made = PART_KINDS if spec.produces in PART_KINDS else {spec.produces}

    def taken(kinds: Sequence[str]) -> bool:
        return "any" in kinds or (bool(kinds) if spec.produces == "any" else bool(made & set(kinds)))

    single = [p for p in _typed_params(spec)[0] or () if p.required and p.node.kind == "str" and p.node.ref is not None]
    mains = [p.name for p in single if not p.node.ref.entity and taken(p.node.ref.kinds)]
    return mains[0] if mains and "model" not in mains else None


def _param_problems(spec: OpSpec) -> list[Problem]:
    """Problems the core's own analysis finds in the op function (documentation, types, reserved names, None
    defaults, unit suffixes), for specs that did not come through @op (op loaders, hand-built specs)."""
    if spec.origin == "stub" or spec.origin.startswith("composite:"):
        return []
    from cad_for_ai.core.schema import analyze

    func = getattr(spec.func, "__cadforai_typed__", None) or spec.func
    try:
        analysis = analyze(func)
    except Exception as exc:  # noqa: BLE001 - an unanalysable function is itself a problem
        return [Problem("spec", "params", spec.name, f"the op function cannot be analysed: {exc}")]
    out = []
    for text in analysis.problems:
        if "reserved parameter" in text:
            check = "reserved_param"
        elif "not documented" in text or "docstring" in text:
            check = "param_doc"
        elif "None needs" in text:
            check = "none_default"
        elif "Unit(" in text or "_suffix" in text or "does not end in" in text:
            check = "unit_suffix"
        else:
            check = "params"
        out.append(Problem("spec", check, spec.name, text))
    return out


def _numeric_schema(schema: Mapping[str, Any]) -> bool:
    """True for a number, or an array (or nested array) of numbers; integers and unions with strings are not."""
    t = schema.get("type")
    if t == "number":
        return True
    if t == "array":
        items = schema.get("items")
        if isinstance(items, Mapping):
            return _numeric_schema(items)
        prefix = schema.get("prefixItems")
        if isinstance(prefix, list) and prefix:
            return all(isinstance(p, Mapping) and _numeric_schema(p) for p in prefix)
    if "anyOf" in schema:
        members = [m for m in schema["anyOf"] if isinstance(m, Mapping) and m.get("type") != "null"]
        return bool(members) and all(_numeric_schema(m) for m in members)
    return False


def _looks_dimensional(name: str, schema: Mapping[str, Any]) -> str | None:
    """Why a parameter without a unit suffix looks dimensional (a dimensional word in its name or a unit word in
    its description), or None. Only numbers and arrays of numbers without x-unit count; integers never do."""
    from cad_for_ai.core.units import suffix_of

    if not isinstance(schema, Mapping) or suffix_of(name) is not None or not _numeric_schema(schema):
        return None
    if _has_unit(schema):
        return None
    words = set(name.lower().split("_"))
    hit = sorted(words & DIMENSIONAL_WORDS)
    if hit:
        return f"the word {hit[0]!r}"
    desc = str(schema.get("description") or "")
    unit = _UNIT_WORDS.search(desc)
    if unit:
        return f"its description says {unit.group(0)!r}"
    return None


def _has_unit(schema: Any) -> bool:
    if isinstance(schema, Mapping):
        if "x-unit" in schema:
            return True
        return any(_has_unit(v) for v in schema.values())
    if isinstance(schema, list):
        return any(_has_unit(v) for v in schema)
    return False


def _validated_by_problems(spec: OpSpec, root: Path) -> list[Problem]:
    out = []
    for node_id in spec.validated_by:
        file_part, _, test = node_id.partition("::")
        path = root / file_part
        func = test.split("::")[-1].split("[")[0]
        if not path.is_file():
            out.append(Problem("spec", "validated_by", spec.name, f"validated_by {node_id}: no file {file_part}"))
            continue
        try:
            tree = ast.parse(path.read_bytes())
        except (OSError, SyntaxError, ValueError) as exc:
            out.append(Problem("spec", "validated_by", spec.name, f"validated_by {node_id}: {exc}"))
            continue
        names = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        if func and func not in names:
            out.append(Problem("spec", "validated_by", spec.name, f"validated_by {node_id}: no test named {func}"))
    return out


def _implements_problems(spec: OpSpec) -> list[Problem]:
    """A provider accepts every interface parameter and returns every declared metric with the same unit."""
    from cad_for_ai.core.errors import CadError

    target = spec.name
    try:
        iface = spec_of(str(spec.implements))
    except CadError as exc:
        why = "which is not registered" if exc.code in ("E_OP_UNKNOWN", "E_OP_VERSION") else "which cannot be loaded"
        return [Problem("spec", "implements", target, f"implements {spec.implements}, {why}: {exc.code} {exc.msg}")]
    except Exception as exc:  # noqa: BLE001 - a broken interface module
        return [Problem("spec", "implements", target, f"implements {spec.implements}, which cannot be loaded: {exc}")]
    if not _is_planned(iface):
        return [Problem("spec", "implements", target, f"implements {spec.implements}, which is not an @interface")]
    out = []
    mine = (spec.params_schema or {}).get("properties") or {}
    theirs = (iface.params_schema or {}).get("properties") or {}
    missing = [p for p in theirs if p not in mine]
    if missing:
        out.append(Problem("spec", "implements", target, f"does not accept interface parameters {missing}"))
    for key, metric in iface.returns.items():
        got = spec.returns.get(key)
        if got is None:
            out.append(Problem("spec", "implements", target, f"does not return interface metric {key!r}"))
        elif got.unit != metric.unit:
            out.append(Problem("spec", "implements", target, f"metric {key!r} has unit {got.unit}, not {metric.unit}"))
    return out


def _case_problems(spec: OpSpec, case: Case, index: int) -> list[Problem]:
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.schema import coerce

    out = []
    target = spec.name

    def add(msg: str) -> None:
        out.append(Problem("spec", "interface_case", target, f"case {index}: {msg}"))

    if not case.expect:
        add("needs at least one expected metric")
    numeric = 0
    for path, pair in case.expect.items():
        ok = isinstance(pair, tuple) and len(pair) == 2
        if ok:
            _value, rel = pair
            ok = isinstance(rel, (int, float)) and not isinstance(rel, bool) and math.isfinite(rel) and rel >= 0
        if not ok:
            add(f"expect[{path!r}] must be (value, relative tolerance >= 0)")
        root = path.removeprefix("data.")
        key = re.split(r"[.\[]", root, maxsplit=1)[0]
        if key not in spec.returns:
            add(f"expect[{path!r}] names no declared metric")
        if not ok:
            continue
        value, rel = pair
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if math.isfinite(float(value)):
                numeric += 1
            else:
                add(f"expect[{path!r}] = {value!r} is not a finite number")
            continue
        unit = getattr(spec.returns.get(key), "unit", None)
        bare = root == key
        if bare and unit not in _NON_NUMERIC_UNITS:
            add(f"expect[{path!r}] = {value!r}: metric {key!r} ({unit}) needs a number (the analytic value)")
        elif not isinstance(value, (str, bool)) or rel != 0:
            add(f"expect[{path!r}] = {value!r}: a non-numeric value is matched exactly (tolerance 0)")
    if case.expect and not numeric:
        add("needs an analytic value: at least one expected metric is a finite number")
    if not str(case.derivation).strip():
        add("needs a one-line derivation")
    try:
        coerce(spec, case.params, {})
    except CadError as exc:
        add(f"params do not validate: {exc.msg}")
    for name in _fixture_names(case.params):
        if not _fixture_known(name):
            add(f"uses fixture:{name}, which is not registered")
    return out


def _fixture_names(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, str) and value.startswith("fixture:"):
        found.append(value.split(":")[1])
    elif isinstance(value, Mapping):
        for v in value.values():
            found += _fixture_names(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            found += _fixture_names(v)
    return found


def _fixture_known(name: str) -> bool:
    from cad_for_ai.kernel.fixtures import FIXTURES

    if name in FIXTURES:
        return True
    try:
        from cad_for_ai.core.registry import active

        return active().extension("fixture", name) is not None
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------------------------------------------------------
# source scans: literal codes and ctx.call targets


@dataclass(frozen=True)
class _Literal:
    kind: str  # "error" | "warning" | "finding" | "call"
    value: str
    line: int


def _str_arg(call: ast.Call, index: int, keyword: str) -> ast.AST | None:
    if len(call.args) > index:
        return call.args[index]
    for kw in call.keywords:
        if kw.arg == keyword:
            return kw.value
    return None


def _literals(tree: ast.AST) -> list[_Literal]:
    """Literal codes (CadError / ctx.warn / Finding / Check sev aside) and literal ctx.call / ctx.submit targets."""
    found: list[_Literal] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
        if name == "CadError":
            arg = _str_arg(node, 0, "code")
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                found.append(_Literal("error", arg.value, node.lineno))
        elif name == "warn" and isinstance(func, ast.Attribute):
            arg = _str_arg(node, 0, "code")
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value.startswith("W_"):
                found.append(_Literal("warning", arg.value, node.lineno))
        elif name == "Finding":
            arg = _str_arg(node, 0, "code")
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                found.append(_Literal("finding", arg.value, node.lineno))
        elif name in ("call", "submit") and isinstance(func, ast.Attribute):
            owner = func.value
            if isinstance(owner, ast.Name) and owner.id == "ctx" and node.args:
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    found.append(_Literal("call", arg.value, node.lineno))
    return found


def _parse(path: Path) -> ast.AST | None:
    try:
        return ast.parse(path.read_bytes(), filename=str(path))
    except (OSError, SyntaxError, ValueError):
        return None


def check_source(module: str, path: Path | None = None) -> list[Problem]:
    """Every literal error, warning and finding code in a module's source must be registered (the module itself
    registers its own codes when imported). Returns spec.code problems."""
    path = path or _module_file(module)
    tree = _parse(path) if path is not None else None
    if tree is None:
        return []
    out = []
    for lit in _literals(tree):
        if lit.kind in ("error", "warning"):
            if not _ERROR_CODE_RE.match(lit.value) or not _code_registered(lit.value):
                out.append(
                    Problem("spec", "code", module, f"line {lit.line}: {lit.kind} code {lit.value} is not registered")
                )
        elif lit.kind == "finding" and not _finding_registered(lit.value):
            out.append(Problem("spec", "code", module, f"line {lit.line}: finding code {lit.value} is not registered"))
    return out


def check_code_prefixes(module: str, plugin: str) -> list[Problem]:
    """Namespace ownership of codes (sections 4.8 and 7.6 spec): every error and warning code a plugin module
    registers is E_X_<PLUGIN>_* / W_X_<PLUGIN>_*, every finding code X_<PLUGIN>_* (built-in domains own the other
    prefixes). Codes the module only uses (core codes such as E_PARAM_RANGE or W_ESTIMATE) are not its own."""
    from cad_for_ai.core.errors import CODES, FINDINGS, registered_by

    up = plugin.upper()
    out = []
    for code in sorted(CODES):
        if registered_by(code) == module and not code.startswith((f"E_X_{up}_", f"W_X_{up}_")):
            out.append(
                Problem(
                    "spec",
                    "code_namespace",
                    module,
                    f"{code} is outside the plugin's codes: register {code[0]}_X_{up}_<NAME>",
                )
            )
    for code in sorted(FINDINGS):
        if registered_by(code) == module and not code.startswith(f"X_{up}_"):
            out.append(
                Problem(
                    "spec",
                    "code_namespace",
                    module,
                    f"finding {code} is outside the plugin's codes: register X_{up}_<NAME>",
                )
            )
    return out


def scan_calls(path: Path) -> list[tuple[str, int]]:
    """The literal ctx.call / ctx.submit targets in a source file: [(op name, line)]."""
    tree = _parse(path)
    if tree is None:
        return []
    return [(lit.value, lit.line) for lit in _literals(tree) if lit.kind == "call"]


# ---------------------------------------------------------------------------------------------------------------
# work packages, ownership, calls and layering (repository mode)


def work_packages(path: Path) -> list[dict[str, Any]]:
    """The packages of docs/design/work_packages.json (each with owns, ops, calls)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    packages = data.get("packages", data) if isinstance(data, Mapping) else data
    return [dict(p) for p in packages if isinstance(p, Mapping)]


def package_of(rel_path: str, packages: Sequence[Mapping[str, Any]]) -> str | None:
    """The id of the package whose `owns` globs match a repository-relative POSIX path (None when none does)."""
    rel = rel_path.replace("\\", "/")
    for pkg in packages:
        for pattern in pkg.get("owns") or ():
            if _glob_match(rel, str(pattern)):
                return str(pkg.get("id"))
    return None


def _glob_match(rel: str, pattern: str) -> bool:
    if pattern.endswith("/**"):
        return rel.startswith(pattern[:-3] + "/")
    if "**" in pattern:
        regex = re.escape(pattern).replace(r"\*\*/", "(?:.*/)?").replace(r"\*\*", ".*").replace(r"\*", "[^/]*")
        return re.fullmatch(regex, rel) is not None
    return fnmatch.fnmatchcase(rel, pattern) and rel.count("/") == pattern.count("/")


def check_calls(
    calls: Mapping[str, Sequence[tuple[str, int]]],
    *,
    owner_of_file: Callable[[str], str | None],
    owner_of_op: Callable[[str], str | None],
    allowed: Mapping[str, Sequence[str]],
) -> list[Problem]:
    """The calls area: every literal ctx.call target in a file is an op of the file's own package or one of that
    package's declared `calls`. `calls`: file -> [(target, line)]."""
    out = []
    for file, targets in sorted(calls.items()):
        pkg = owner_of_file(file)
        if pkg is None:
            continue
        for target, line in targets:
            if owner_of_op(target) == pkg or target in set(allowed.get(pkg, ())):
                continue
            out.append(
                Problem(
                    "calls",
                    "undeclared_call",
                    f"{file}:{line}",
                    f"ctx.call({target!r}) from {pkg}: neither its own op nor listed in its calls",
                )
            )
    return out


def _resolve_relative(module: str, node: ast.ImportFrom, is_package: bool) -> str:
    if node.level == 0:
        return node.module or ""
    parts = module.split(".")
    base = parts if is_package else parts[:-1]
    if node.level > 1:
        base = base[: len(base) - (node.level - 1)]
    tail = [node.module] if node.module else []
    return ".".join(base + tail)


def imported_modules(path: Path, module: str) -> list[tuple[str, int]]:
    """Every module a source file imports (absolute names, relative imports resolved): [(module, line)]. A
    `from pkg import name` also lists pkg.name (it may be a submodule)."""
    tree = _parse(path)
    if tree is None:
        return []
    is_package = path.name == "__init__.py"
    out: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [(alias.name, node.lineno) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = _resolve_relative(module, node, is_package)
            if base:
                out.append((base, node.lineno))
                out += [(f"{base}.{alias.name}", node.lineno) for alias in node.names if alias.name != "*"]
    return out


def check_layering(
    lib_root: Path,
    *,
    package: str = "cad_for_ai",
    same_owner: Callable[[str, str], bool] | None = None,
) -> list[Problem]:
    """The layering area: every module under lib_root/<area>/ imports, from `package`, only the package itself,
    core, kernel, types and its own area (AST scan, imports inside functions included). `same_owner(area, other)`
    (optional) allows imports between two areas one work package owns."""
    out: list[Problem] = []
    lib_root = Path(lib_root)
    allowed_roots = (f"{package}.core", f"{package}.kernel", f"{package}.types")
    for area_dir in sorted(p for p in lib_root.iterdir() if p.is_dir() and not p.name.startswith(("_", "."))):
        area = area_dir.name
        own = f"{package}.lib.{area}"
        for path in sorted(area_dir.rglob("*.py")):
            rel = path.relative_to(lib_root).with_suffix("")
            parts = list(rel.parts)
            if parts[-1] == "__init__":
                parts = parts[:-1]
            module = ".".join([package, "lib", *parts])
            seen: set[int] = set()
            for name, line in imported_modules(path, module):
                if not (name == package or name.startswith(package + ".")):
                    continue
                if name == package or name == f"{package}.lib":
                    continue
                if any(name == r or name.startswith(r + ".") for r in allowed_roots):
                    continue
                if name == own or name.startswith(own + "."):
                    continue
                if name.startswith(f"{package}.lib.") and name.split(".")[2] == area:
                    continue
                lib_area = name.split(".")[2] if name.startswith(f"{package}.lib.") else None
                if same_owner is not None and lib_area is not None and same_owner(area, lib_area):
                    continue
                if line in seen:
                    continue
                seen.add(line)
                out.append(
                    Problem(
                        "layering",
                        "cross_area_import",
                        f"{path.relative_to(lib_root.parent).as_posix()}:{line}",
                        f"lib/{area} imports {name}; lib code may import only core, kernel, types and its own area",
                    )
                )
    return out


# ---------------------------------------------------------------------------------------------------------------
# import probe

_PROBE = r"""
import importlib, importlib.abc, importlib.util, json, os, sys, tempfile, time

out_path, blocked, targets = sys.argv[1], set(sys.argv[2].split(",")), json.loads(sys.argv[3])
attempts = []
current = [None]
blocking = [False]  # the base `import cad_for_ai` is recorded, not blocked: the targets need the package
_SKIP = ("importlib", "importlib._bootstrap", "importlib._bootstrap_external", "importlib.util")


class _Blocker(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name.partition(".")[0] not in blocked:
            return None
        frame = sys._getframe(1)
        importer = None
        while frame is not None:
            g = frame.f_globals.get("__name__")
            if frame.f_code.co_filename.startswith("<frozen") or g in _SKIP:
                if g == "importlib.util" and frame.f_code.co_name == "find_spec":
                    return None
                frame = frame.f_back
                continue
            importer = g
            break
        if importer is not None and str(importer).partition(".")[0] in blocked:
            return None  # a heavy package importing its own parts (only while recording the base import)
        attempts.append({"module": name, "importer": importer, "target": current[0]})
        if not blocking[0]:
            return None
        raise ImportError("blocked heavy import of %s (contract kit)" % name, name=name)


def _redirect():
    for s in (sys.stdout, sys.stderr):
        try:
            s.flush()
        except Exception:
            pass
    saved = (os.dup(1), os.dup(2))
    files = (tempfile.TemporaryFile(), tempfile.TemporaryFile())
    os.dup2(files[0].fileno(), 1)
    os.dup2(files[1].fileno(), 2)
    return saved, files


def _restore(saved, files):
    for s in (sys.stdout, sys.stderr):
        try:
            s.flush()
        except Exception:
            pass
    os.dup2(saved[0], 1)
    os.dup2(saved[1], 2)
    os.close(saved[0])
    os.close(saved[1])
    data = []
    for f in files:
        f.seek(0)
        data.append(f.read().decode("utf-8", "replace"))
        f.close()
    return data


sys.meta_path.insert(0, _Blocker())
current[0] = "cad_for_ai"
saved, files = _redirect()
t0 = time.perf_counter()
base_err = None
try:
    import cad_for_ai  # noqa: E402, F401
except BaseException as exc:
    base_err = "%s: %s" % (type(exc).__name__, exc)
base = time.perf_counter() - t0
output = _restore(saved, files)
base_result = {"name": "cad_for_ai", "seconds": base, "error": base_err, "attempts": list(attempts),
               "stdout": output[0][:300], "stderr": output[1][:300]}
blocking[0] = True
results = []
for t in targets:
    current[0] = t["name"]
    if t["name"] == "cad_for_ai" and not t.get("path"):
        results.append(base_result)
        continue
    before = len(attempts)
    saved, files = _redirect()
    t1 = time.perf_counter()
    err = None
    try:
        if t.get("path"):
            spec = importlib.util.spec_from_file_location(t["name"], t["path"])
            mod = importlib.util.module_from_spec(spec)
            sys.modules[t["name"]] = mod
            spec.loader.exec_module(mod)
        else:
            importlib.import_module(t["name"])
    except BaseException as exc:
        err = "%s: %s" % (type(exc).__name__, exc)
    seconds = time.perf_counter() - t1
    output = _restore(saved, files)
    results.append(
        {"name": t["name"], "seconds": seconds, "error": err, "attempts": attempts[before:], "stdout": output[0][:300],
         "stderr": output[1][:300]}
    )
with open(out_path, "w", encoding="utf-8") as fh:
    json.dump({"base_s": base, "base": base_result, "results": results}, fh)
"""


def _probe(targets: Sequence[Mapping[str, str]], *, timeout_s: float = 300.0) -> dict[str, Any]:
    """Run the import probe in a fresh interpreter (cwd a temp dir, Python warnings ignored); its report."""
    with tempfile.TemporaryDirectory(prefix="cadforai-kit-") as tmp:
        report = Path(tmp) / "probe.json"
        script = Path(tmp) / "probe.py"
        script.write_text(_PROBE, encoding="utf-8")
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        cmd = [
            sys.executable,
            "-W",
            "ignore",
            str(script),
            str(report),
            ",".join(HEAVY_MODULES),
            json.dumps(list(targets)),
        ]
        try:
            proc = subprocess.run(
                cmd, cwd=tmp, env=env, capture_output=True, timeout=timeout_s, check=False, stdin=subprocess.DEVNULL
            )
        except subprocess.TimeoutExpired:
            return {"error": f"the import probe timed out after {timeout_s:g} s", "results": []}
        if not report.is_file():
            tail = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-3:]
            return {"error": "the import probe failed: " + " | ".join(tail), "results": []}
        data = json.loads(report.read_text(encoding="utf-8"))
        data["stdout"] = (proc.stdout or b"").decode("utf-8", "replace")
        return data


def _target_dict(item: str | Path | tuple[str, Path]) -> dict[str, str]:
    if isinstance(item, tuple):
        return {"name": item[0], "path": str(item[1])}
    if isinstance(item, Path) or (isinstance(item, str) and item.endswith(".py")):
        path = Path(item)
        return {"name": f"cadforai_kit_probe.{re.sub(r'[^a-z0-9_]', '_', path.stem.lower())}", "path": str(path)}
    return {"name": str(item)}


def check_import(
    modules: Sequence[str | Path | tuple[str, Path]], *, timing: bool = False, repeat: int = 3
) -> dict[str, list[Problem]]:
    """The import area for modules given by name, by file path, or as (module name, file path).

    One fresh interpreter installs the heavy-library blocker, records what `import cad_for_ai` itself pulls in
    (the target "cad_for_ai"), then imports the targets in order with heavy imports blocked. A blocked attempt is
    charged to the target whose code made it; an attempt made by a module that is not a target (a lib/ helper, a
    sibling module, a third-party package) is charged to the target being imported, naming that module ("scipy
    via cad_for_ai.lib.x"). A failed import that no blocked attempt explains is an import_error. Any output on
    file descriptors 1 or 2 during a module's import is a problem. With `timing`, each module is also imported
    alone in `repeat` fresh interpreters and the best incremental time must stay within IMPORT_BUDGET_S."""
    targets = [_target_dict(m) for m in modules]
    keys = [str(m[0]) if isinstance(m, tuple) else str(m) for m in modules]
    out: dict[str, list[Problem]] = {k: [] for k in keys}
    if not targets:
        return out
    data = _probe(targets)
    if data.get("error"):
        for key in keys:
            out[key].append(Problem("import", "probe", key, str(data["error"])))
        return out
    key_of = {t["name"]: key for key, t in zip(keys, targets)}
    by_name = {r["name"]: r for r in data.get("results", ())}
    charged: dict[str, set[str]] = {k: set() for k in keys}
    runs = [data.get("base") or {}, *data.get("results", ())]
    for res in runs:
        for a in res.get("attempts") or ():
            importer, during = a.get("importer"), a.get("target")
            if importer in key_of:
                charged[key_of[importer]].add(str(a["module"]))
            elif during in key_of:
                via = f" via {importer}" if importer else ""
                charged[key_of[during]].add(f"{a['module']}{via}")
    for key, t in zip(keys, targets):
        res = by_name.get(t["name"])
        if res is None:
            out[key].append(Problem("import", "probe", key, "the probe did not import it"))
            continue
        if charged[key]:
            out[key].append(
                Problem(
                    "import",
                    "heavy_import",
                    key,
                    f"imports {', '.join(sorted(charged[key]))} at module level; import heavy libraries inside "
                    "functions (2.2)",
                )
            )
        error = str(res.get("error") or "")
        if error and "blocked heavy import of" not in error:
            out[key].append(Problem("import", "import_error", key, f"import failed: {error}"))
        base_heavy = sorted({str(a["module"]) for a in (data.get("base") or {}).get("attempts") or ()})
        if base_heavy and "cad_for_ai" not in key_of:
            out[key].append(
                Problem(
                    "import",
                    "heavy_import",
                    key,
                    f"import cad_for_ai itself loads {', '.join(base_heavy)} (a core problem), so imports of them here "
                    "cannot be checked",
                    "warn",
                )
            )
        noise = (res.get("stdout") or "") + (res.get("stderr") or "")
        if noise.strip():
            out[key].append(Problem("import", "import_output", key, f"prints at import: {noise.strip()[:80]!r}"))
    if timing:
        for key, t in zip(keys, targets):
            if t["name"] == "cad_for_ai" and not t.get("path"):
                continue  # the base itself: nothing over `import cad_for_ai`
            best = math.inf
            for _ in range(max(1, repeat)):
                single = _probe([t])
                res = next(iter(single.get("results", ())), None)
                if res is not None and not res.get("error"):
                    best = min(best, float(res["seconds"]))
            if math.isfinite(best) and best > IMPORT_BUDGET_S:
                out[key].append(
                    Problem(
                        "import",
                        "import_time",
                        key,
                        f"import adds {best:.3f} s over import cad_for_ai (budget {IMPORT_BUDGET_S} s)",
                    )
                )
    return out


# ---------------------------------------------------------------------------------------------------------------
# schema


def check_schema(spec: OpSpec) -> list[Problem]:
    """The schema area: valid JSON Schema 2020-12, every example validates against it, the describe text builds
    within its budget and the signature line stays under SIG_MAX_CHARS and SIG_TOKENS."""
    from cad_for_ai.core.registry import active
    from cad_for_ai.core.render import estimate_tokens
    from cad_for_ai.core.schema import sig_line

    out: list[Problem] = []
    target = spec.name
    schema = json.loads(json.dumps(spec.params_schema, default=_json_default))
    try:
        import jsonschema
    except ImportError:
        jsonschema = None  # type: ignore[assignment]
    if jsonschema is not None:
        validator_cls = jsonschema.Draft202012Validator
        try:
            validator_cls.check_schema(schema)
        except jsonschema.SchemaError as exc:
            out.append(Problem("schema", "json_schema", target, f"not a valid JSON Schema 2020-12: {exc.message}"))
        else:
            validator = validator_cls(schema)
            for i, ex in enumerate(spec.examples, 1):
                params = json.loads(json.dumps(dict(ex.params), default=_json_default))
                errors = sorted(validator.iter_errors(params), key=lambda e: list(e.path))
                if errors:
                    first = errors[0]
                    where = ".".join(str(p) for p in first.path) or "params"
                    out.append(
                        Problem("schema", "example_schema", target, f"example {i}: {where}: {first.message[:120]}")
                    )
    if schema.get("type") != "object" or not isinstance(schema.get("properties", {}), Mapping):
        out.append(Problem("schema", "json_schema", target, "params schema must be an object with properties"))
    try:
        sig = sig_line(spec)
    except Exception as exc:  # noqa: BLE001 - a signature that cannot be built is the problem
        out.append(Problem("schema", "sig_line", target, f"signature line fails: {exc}"))
    else:
        if len(sig) >= SIG_MAX_CHARS:
            out.append(Problem("schema", "sig_line", target, f"signature line is {len(sig)} chars (< {SIG_MAX_CHARS})"))
        elif estimate_tokens(sig) > SIG_TOKENS:
            out.append(
                Problem(
                    "schema",
                    "sig_line",
                    target,
                    f"signature line is {estimate_tokens(sig)} tokens (budget {SIG_TOKENS})",
                    "warn",
                )
            )
    try:
        text = active().describe(spec.name).text() if not _is_planned(spec) else _describe_text(spec)
    except Exception as exc:  # noqa: BLE001 - the describe text must build for MCP and the CLI
        out.append(Problem("schema", "describe", target, f"describe text fails: {exc}"))
    else:
        if estimate_tokens(text) > DESCRIBE_TOKENS:
            out.append(
                Problem(
                    "schema",
                    "describe",
                    target,
                    f"describe is {estimate_tokens(text)} tokens (<= {DESCRIBE_TOKENS})",
                    "warn",
                )
            )
        if not text.isascii():
            out.append(Problem("schema", "describe", target, "describe text is not ASCII"))
    return out


def _describe_text(spec: OpSpec) -> str:
    """The describe text of a spec itself, built like Registry.describe (which resolves an interface to its
    provider, so a reserved contract is described here directly)."""
    from cad_for_ai.core.registry import Description, ParamDoc
    from cad_for_ai.core.schema import _typed_params, describe_type, parse_docstring, sig_line

    params, _ = _typed_params(spec)
    docs = [ParamDoc(p.name, describe_type(p.node), p.default, p.required, p.node.unit, p.doc) for p in params or ()]
    return Description(
        name=spec.name,
        version=spec.version,
        stability=spec.stability,
        summary=spec.summary,
        sig=sig_line(spec),
        params=tuple(docs),
        returns=spec.returns,
        errors=spec.errors,
        findings=spec.findings,
        examples=spec.examples,
        validated_by=spec.validated_by,
        notes=parse_docstring(spec.doc).notes,
        schema=spec.params_schema,
    ).text()


def _json_default(value: Any) -> Any:
    if isinstance(value, (set, frozenset, tuple)):
        return list(value)
    if isinstance(value, Mapping):
        return dict(value)
    return str(value)


# ---------------------------------------------------------------------------------------------------------------
# run monitors: file descriptor 1, writes, threads


def _flush_c_stdio() -> None:
    """Best effort: flush C stdio buffers so printf output reaches descriptor 1 before it is restored."""
    with contextlib.suppress(Exception):
        import ctypes

        if sys.platform == "win32":
            for lib in ("ucrtbase", "msvcrt"):
                with contextlib.suppress(OSError, AttributeError):
                    getattr(ctypes.cdll, lib).fflush(None)
        else:
            ctypes.CDLL(None).fflush(None)


def _flush_python_stdio() -> None:
    """Flush the Python-level buffers that end on descriptors 1 and 2 (sys.stdout, sys.__stdout__,
    sys.__stderr__), so their text is written while the capture's descriptor is in place."""
    for stream in (sys.stdout, sys.__stdout__, sys.__stderr__):
        with contextlib.suppress(Exception):
            if stream is not None:
                stream.flush()


@contextlib.contextmanager
def capture_fd1() -> Iterator[list[bytes]]:
    """Capture everything written to file descriptor 1 (os.write, C libraries) and to sys.stdout (print) while
    the block runs; yields a list that holds the bytes afterwards."""
    sink: list[bytes] = []
    _flush_python_stdio()  # earlier output is not the block's
    try:
        saved = os.dup(1)
    except OSError:
        yield sink
        return
    tmp = tempfile.TemporaryFile()  # noqa: SIM115 - open across the yield, closed in finally
    old = sys.stdout
    recorder = io.StringIO()
    os.dup2(tmp.fileno(), 1)
    sys.stdout = recorder
    try:
        yield sink
    finally:
        sys.stdout = old
        _flush_python_stdio()  # text the block left in sys.__stdout__'s buffer still goes to the temp file
        _flush_c_stdio()
        os.dup2(saved, 1)
        os.close(saved)
        tmp.seek(0)
        raw = tmp.read()
        tmp.close()
        sink.append(raw + recorder.getvalue().encode("utf-8", "replace"))


_AUDIT_LOCK = threading.Lock()
_AUDIT_SINKS: list[list[str]] = []
_AUDIT_INSTALLED: list[bool] = []
_AUDIT_BYTECODE_STATE: list[bool] = []
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
_PATH_EVENTS = {
    "os.remove": 0,
    "os.rmdir": 0,
    "os.mkdir": 0,
    "shutil.rmtree": 0,
    "sqlite3.connect": 0,
    "os.truncate": 0,
}
_DST_EVENTS = ("os.rename", "shutil.copyfile", "shutil.copytree", "shutil.move")
_DIR_FD_INDEX = {"os.remove": 1, "os.rmdir": 1, "os.mkdir": 2, "os.rename": 3, "shutil.rmtree": 1}


def _audit_hook(event: str, args: tuple[Any, ...]) -> None:
    if not _AUDIT_SINKS:
        return
    try:
        target: Any = None
        if event == "open":
            path, mode, flags = (tuple(args) + (None, None, None))[:3]
            writing = isinstance(mode, str) and any(c in mode for c in "wax+")
            if isinstance(flags, int) and flags & _WRITE_FLAGS:
                writing = True
            if writing:
                target = path
        elif event in _DST_EVENTS and len(args) >= 2:
            target = args[1]
        elif event in _PATH_EVENTS and args:
            target = args[0]
        if target is None or isinstance(target, int):
            return
        text = os.fsdecode(target) if isinstance(target, (str, bytes, os.PathLike)) else None
        if not text or text in (os.devnull, ":memory:") or text.startswith("file:"):
            return
        # shutil.rmtree uses descriptor-relative unlink/rmdir on Linux. Logging the basename
        # relative to cwd would report unrelated files outside a plugin's temporary workspace.
        index = _DIR_FD_INDEX.get(event)
        if index is not None and index < len(args) and not os.path.isabs(text):
            fd = args[index]
            if isinstance(fd, int) and fd >= 0:
                for base in ("/proc/self/fd", "/dev/fd"):
                    try:
                        text = os.path.join(os.readlink(f"{base}/{fd}"), text)
                        break
                    except OSError:
                        continue
        full = os.path.abspath(text)
        for sink in list(_AUDIT_SINKS):  # noqa: PERF101 - a copy: other threads may add or remove sinks
            sink.append(full)
    except BaseException:  # noqa: BLE001 - an audit hook must never break the operation it observes
        return


@contextlib.contextmanager
def record_writes() -> Iterator[list[str]]:
    """Record the absolute paths of every file opened for writing, created, renamed onto, removed or connected to
    (sqlite) by any thread while the block runs (a sys.addaudithook observer, installed once).

    Suppress the interpreter's own cache writes on lazy imports, including attempts in read-only library
    directories. Explicit writes to those same paths must still be observed."""
    sink: list[str] = []
    with _AUDIT_LOCK:
        if not _AUDIT_INSTALLED:
            sys.addaudithook(_audit_hook)
            _AUDIT_INSTALLED.append(True)
        # This flag is process-wide. The first monitor saves it and the last to leave restores it.
        if not _AUDIT_SINKS:
            _AUDIT_BYTECODE_STATE.append(sys.dont_write_bytecode)
            sys.dont_write_bytecode = True
        _AUDIT_SINKS.append(sink)
    try:
        yield sink
    finally:
        with _AUDIT_LOCK:
            for i in range(len(_AUDIT_SINKS) - 1, -1, -1):
                if _AUDIT_SINKS[i] is sink:
                    del _AUDIT_SINKS[i]
                    break
            if not _AUDIT_SINKS:
                sys.dont_write_bytecode = _AUDIT_BYTECODE_STATE.pop()


def _allowed_roots(workspace: Path | None) -> list[str]:
    roots = [tempfile.gettempdir()]
    if workspace is not None:
        roots.append(str(workspace))
    else:
        with contextlib.suppress(Exception):
            from cad_for_ai.core.workspace import Workspace

            roots.append(str(Workspace.find().root))
    with contextlib.suppress(Exception):
        from cad_for_ai.core import paths

        roots += [str(paths.cache_dir()), str(paths.data_dir()), str(paths.state_dir())]
    out = []
    for r in roots:
        with contextlib.suppress(OSError, ValueError):
            out.append(os.path.normcase(os.path.realpath(r)))
    return out


def _outside(path: str, roots: Sequence[str]) -> bool:
    try:
        real = os.path.normcase(os.path.realpath(path))
    except (OSError, ValueError):
        return False
    for root in roots:
        try:
            if os.path.commonpath([real, root]) == root:
                return False
        except ValueError:  # another drive
            continue
    return True


class _ThreadPeak:
    """Samples threading.active_count() every 2 ms; `extra` is the peak number of threads beyond those running
    when the block started (the sampler itself excluded)."""

    def __init__(self) -> None:
        self.base = 0
        self.peak = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def __enter__(self) -> _ThreadPeak:  # noqa: PYI034 - typing.Self needs Python 3.11
        self.base = threading.active_count()
        self.peak = self.base + 1
        self._thread = threading.Thread(target=self._run, name="cadforai-kit-threads", daemon=True)
        self._thread.start()
        return self

    def _run(self) -> None:
        while not self._stop.wait(0.002):
            self.peak = max(self.peak, threading.active_count())

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    @property
    def extra(self) -> int:
        return max(0, self.peak - self.base - 1)


@contextlib.contextmanager
def call_cpus(spec: OpSpec, timeout_s: float | None = None) -> Iterator[int | None]:
    """Fix the CPUs a monitored call sees as ctx.cpus and yield their number (section 7.6: each run respects
    ctx.cpus). Inside a held lease (a pool task) the held CPUs; a heavy op (or threads="all") leases its slot(s)
    here as the core would, so the call reuses them; any other op runs as in a pool worker, on the CPUs of one
    slot of the machine-wide partition (`runner.lease.assume_held`, no lease taken). runs_in="main" orchestrators
    keep the core's default (every allowed CPU), and so does any call when the runner is unavailable: then None."""
    if spec.runs_in == "main":
        yield None
        return
    try:
        from cad_for_ai.runner import lease
        from cad_for_ai.runner.cpu import slots_of
    except ImportError:
        yield None
        return
    held = lease.held_cpus()
    if held:
        yield len(held)
        return
    if spec.cost == "heavy" or spec.threads == "all":
        try:
            n = len(lease.CpuLease().slots) if spec.threads == "all" else 1
            holder = lease.hold(max(1, n), timeout_s if timeout_s is not None else COST_LIMITS_S["heavy"])
            got = holder.__enter__()
        except Exception:  # noqa: BLE001 - no slot (E_TIMEOUT) or no lock directory: the core leases itself
            yield None
            return
        try:
            yield len(got) or None
        finally:
            holder.__exit__(None, None, None)
        return
    try:
        cpus, per = lease.partition()
        slots = slots_of(cpus, per)
    except Exception:  # noqa: BLE001 - the runner's CPU probe is optional here
        slots = []
    if not slots:
        yield None
        return
    with lease.assume_held(slots[0]):
        yield len(slots[0])


def run_example(
    spec: OpSpec,
    params: Mapping[str, Any],
    *,
    workspace: Path | None = None,
    label: str = "example",
    timeout_s: float | None = None,
    setup: Sequence[Mapping[str, Any]] = (),
    result_from: Mapping[str, int] | None = None,
) -> RunRecord:
    """Run op `spec` once in-process (cache off) under the kit's monitors and return the RunRecord. The call's
    ctx.cpus is fixed by `call_cpus` (recorded in RunRecord.cpus); a provider's case input files that the params
    name are copied into the workspace first."""
    from cad_for_ai.core.errors import CadError, ErrorInfo
    from cad_for_ai.core.examples import prepared_workspace
    from cad_for_ai.core.execute import CallOptions, execute, in_process
    from cad_for_ai.core.result import Envelope

    record = RunRecord(op=spec.name, label=label, params=dict(params))
    if setup or result_from:
        # The cost class and output metrics describe the target call alone.
        try:
            with prepared_workspace(setup, params, result_from) as (root, resolved):
                return run_example(spec, resolved, workspace=root, label=label, timeout_s=timeout_s)
        except CadError as err:
            record.env = Envelope(ok=False, op=spec.name, id="", error=ErrorInfo.from_error(err))
            if err.code in _SKIP_CODES:
                record.skipped = f"{label}: {err.code} {err.msg}"[:200]
            return record
    opts = CallOptions(cache=False, workspace=Path(workspace) if workspace is not None else None, timeout_s=timeout_s)
    if spec.implements or (
        workspace is not None and spec.origin == "builtin" and getattr(spec.func, "__cadforai_acceptance__", ())
    ):
        _provide_case_files(params, workspace)
    with call_cpus(spec, timeout_s) as cpus:
        record.cpus = cpus
        with record_writes() as writes, _ThreadPeak() as threads, capture_fd1() as stdout, in_process():
            t0 = time.perf_counter()
            env = execute(spec.name, dict(params), opts)
            record.seconds = time.perf_counter() - t0
    record.env = env
    record.stdout = stdout[0] if stdout else b""
    roots = _allowed_roots(workspace)
    record.writes = sorted({w for w in writes if _outside(w, roots)})
    record.threads = threads.extra
    if not env.ok and env.error is not None and env.error.code in _SKIP_CODES:
        record.skipped = f"{label}: {env.error.code} {env.error.msg}"[:200]
    return record


# ---------------------------------------------------------------------------------------------------------------
# run


def _error_problems(area: str, target: str, env: Envelope, label: str) -> list[Problem]:
    """Problems an ok=false envelope shows: a raw exception (E_INTERNAL), an undeclared metric, an unregistered
    code or a missing fix."""
    err = env.error
    if err is None:
        return [Problem(area, "raw_exception", target, f"{label}: failed without an error record")]
    if err.code == _E_INTERNAL:
        if "undeclared metrics" in err.msg:
            return [Problem(area, "undeclared_metric", target, f"{label}: {err.msg}")]
        if "suffixes disagree" in err.msg:
            return [Problem(area, "unit_suffix", target, f"{label}: {err.msg}")]
        return [Problem(area, "raw_exception", target, f"{label}: {err.msg[:160]}")]
    if not _code_registered(err.code):
        return [Problem(area, "unregistered_code", target, f"{label}: error code {err.code} is not registered")]
    if not err.fix:
        return [Problem(area, "no_fix", target, f"{label}: {err.code} has no fix")]
    return []


def _record_problems(spec: OpSpec, record: RunRecord, cpus: int) -> list[Problem]:
    """Checks common to every monitored run: stdout, writes, threads, cost class, codes."""
    out = []
    target = spec.name
    if record.stdout:
        out.append(
            Problem("run", "stdout", target, f"{record.label}: wrote {len(record.stdout)} bytes to file descriptor 1")
        )
    if record.writes:
        shown = ", ".join(Path(w).name for w in record.writes[:3])
        out.append(
            Problem(
                "run",
                "writes",
                target,
                f"{record.label}: wrote {len(record.writes)} files outside the workspace and temp dirs ({shown})",
            )
        )
    allowed = record.cpus if record.cpus else cpus
    if record.threads > allowed + 1:
        out.append(
            Problem(
                "run",
                "cpus",
                target,
                f"{record.label}: ran {record.threads} extra threads with len(ctx.cpus) = {allowed}; use ctx.map "
                "or size pools by len(ctx.cpus)",
            )
        )
    limit = COST_LIMITS_S.get(spec.cost, 60.0)
    if record.seconds > limit:
        out.append(
            Problem("run", "cost", target, f"{record.label}: took {record.seconds:.1f} s, over {spec.cost} ({limit} s)")
        )
    env = record.env
    if env is not None:
        for w in env.warn or ():
            code = str(w.get("code", ""))
            if code and not _code_registered(code):
                out.append(
                    Problem("run", "unregistered_code", target, f"{record.label}: warning {code} is not registered")
                )
        for f in env.findings or ():
            code = str(getattr(f, "code", ""))
            if code and not _finding_registered(code):
                out.append(
                    Problem("run", "unregistered_code", target, f"{record.label}: finding {code} is not registered")
                )
    return out


def check_run(spec: OpSpec, *, workspace: Path | None = None, records: list[RunRecord] | None = None) -> list[Problem]:
    """The run area for one op (see the module docstring). Runs every example twice; `records` (optional) receives
    the first run of each example for the geometry area."""
    from cad_for_ai.core.render import estimate_tokens

    out: list[Problem] = []
    target = spec.name
    if _is_planned(spec):
        return out
    cpus = _cpus()
    produced: set[str] = set()
    ran_ok = 0
    volatile = _volatile(spec)
    for i, ex in enumerate(spec.examples, 1):
        label = f"example {i}"
        if _manual(ex):
            continue
        first = run_example(
            spec, ex.params, workspace=workspace, label=label, setup=ex.setup, result_from=ex.result_from
        )
        if records is not None:
            records.append(first)
        if first.skipped:
            continue
        out += _record_problems(spec, first, cpus)
        env = first.env
        assert env is not None
        if not env.ok:
            problems = _error_problems("run", target, env, label)
            if not problems and env.error is not None:
                problems = [Problem("run", "example_error", target, f"{label}: {env.error.code} {env.error.msg}"[:220])]
            out += problems
            continue
        ran_ok += 1
        full = first.full
        data = full.get("data") or {}
        produced |= set(data)
        undeclared = [k for k in data if k not in spec.returns]
        if undeclared:
            out.append(Problem("run", "undeclared_metric", target, f"{label}: undeclared metrics {undeclared}"))
        try:
            json.dumps(data, allow_nan=False, default=_json_default)
        except (TypeError, ValueError) as exc:
            out.append(Problem("run", "json", target, f"{label}: data is not JSON-safe: {exc}"))
        if any(str(w.get("code")) == "W_NONFINITE" for w in env.warn or ()):
            out.append(
                Problem(
                    "run",
                    "nonfinite",
                    target,
                    f"{label}: a metric is NaN or infinite (replaced by null); omit or set None a metric that is "
                    "undefined, and raise CadError for input the op cannot measure",
                )
            )
        text = env.to_json("normal")
        tokens = estimate_tokens(text)
        if tokens > ENVELOPE_TOKENS:
            out.append(
                Problem("run", "envelope_budget", target, f"{label}: normal envelope is {tokens} tokens (<= 600)")
            )
        summary = str(full.get("summary") or "")
        if len(summary) > SUMMARY_MAX_CHARS or not summary.isascii():
            out.append(Problem("run", "summary", target, f"{label}: summary is {len(summary)} chars or not ASCII"))
        for path, pair in ex.expect.items():
            value, tol = pair
            try:
                actual = resolve_path(data, path)
            except KeyError:
                out.append(Problem("run", "expect", target, f"{label}: expect {path!r} is not in the result"))
                continue
            if not _example_close(actual, value, tol):
                out.append(
                    Problem("run", "expect", target, f"{label}: {path} = {actual!r}, expected {value!r} +- {tol!r}")
                )
        if spec.deterministic:
            second = run_example(
                spec, ex.params, workspace=workspace, label=label, setup=ex.setup, result_from=ex.result_from
            )
            if second.skipped:
                continue
            if second.env is None or not second.env.ok:
                err = second.env.error if second.env is not None else None
                why = f"{err.code} {err.msg}" if err is not None else "no envelope"
                out.append(
                    Problem(
                        "run",
                        "nondeterministic",
                        target,
                        f"{label}: the first run passed, the second failed: {why}"[:220],
                    )
                )
                continue
            a = normalize_envelope(json.loads(text), volatile)
            b = normalize_envelope(json.loads(second.env.to_json("normal")), volatile)
            if a != b:
                diff = _first_difference(a, b)
                out.append(Problem("run", "nondeterministic", target, f"{label}: two runs differ at {diff}"))
    if ran_ok and spec.returns:
        never = [k for k in spec.returns if k not in produced]
        if never:
            out.append(
                Problem("run", "metrics_missing", target, f"declared metrics no example returned: {never[:6]}", "warn")
            )
    return out


def _manual(example: Any) -> bool:
    """An example documented but not run: note "manual: <why>" (it needs workspace results or files)."""
    return str(getattr(example, "note", "")).strip().lower().startswith("manual:")


def _first_difference(a: Any, b: Any, path: str = "") -> str:
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        for key in list(a) + [k for k in b if k not in a]:
            if a.get(key) != b.get(key):
                return _first_difference(a.get(key), b.get(key), f"{path}.{key}" if path else str(key))
        return path or "(root)"
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            if x != y:
                return _first_difference(x, y, f"{path}[{i}]")
    return f"{path or '(root)'}: {str(a)[:40]} vs {str(b)[:40]}"


# ---------------------------------------------------------------------------------------------------------------
# errors: bad inputs

_CLOCKWISE = [[0.0, 0.0], [0.0, 10.0], [10.0, 10.0], [10.0, 0.0]]
_COLLINEAR = [[0.0, 0.0], [5.0, 0.0], [10.0, 0.0]]
_WRONG_UNIT = {"mm": "5 kg", "kg": "5 mm", "g": "5 mm"}
BAD_SURFACE = "kit_open_surface"


def _members(schema: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    if "anyOf" in schema:
        return [m for m in schema["anyOf"] if isinstance(m, Mapping)]
    return [schema]


def _ref_values(ref: Mapping[str, Any]) -> list[tuple[str, Any]]:
    kinds = set(ref.get("kinds") or ())
    out: list[tuple[str, Any]] = []
    if ref.get("entity"):
        out += [
            ("selector syntax", "faces("),
            ("unknown entity", "kit_no_such_face.side"),
            ("bad filter", "faces(type=x)"),
        ]
        return out
    if kinds & {"mesh", "brep", "surface", "any", "pointcloud", "sketch", "flat", "asm", "toolpath"}:
        out += [("unknown model", "kit_missing_model"), ("unknown fixture", "fixture:kit_no_such_fixture")]
        if kinds & {"mesh", "brep", "surface", "any"}:
            out.append(("non-manifold mesh", BAD_SURFACE))
    if "profile" in kinds:
        out += [("unknown profile", "material:kit_no_such_profile"), ("profile syntax", "kit-no-kind")]
    if "file" in kinds:
        out += [("missing file", "kit_missing_file.stl"), ("path outside", "../kit_outside.stl")]
    if "outfile" in kinds:
        out.append(("path outside", "../kit_outside_out.json"))
    if "result" in kinds:
        out.append(("unknown result", "r:00000000"))
    return out


def bad_inputs(name: str, schema: Mapping[str, Any]) -> list[tuple[str, Any]]:
    """The fixed bad values of section 7.6 for one parameter schema: wrong types, zero, negative, NaN, empty,
    clockwise and degenerate outlines, unknown refs, a non-manifold surface and wrong units. [(label, value)]."""
    from cad_for_ai.core.units import suffix_of

    out: list[tuple[str, Any]] = []
    unit = suffix_of(name)
    members = _members(schema)
    types = {m.get("type") for m in members}
    if types & {"number", "integer"}:
        out += [("wrong type", "abc"), ("zero", 0), ("negative", -1), ("nan", float("nan"))]
        if unit:
            out.append(("wrong unit", _WRONG_UNIT.get(unit, "5 kg" if unit != "kg" else "5 mm")))
    for m in members:
        if m.get("type") == "string" and isinstance(m.get("x-ref"), Mapping):
            out += _ref_values(m["x-ref"])
        elif m.get("type") == "string" and m.get("enum"):
            out.append(("unknown option", "kit_not_an_option"))
        elif m.get("type") == "string":
            out += [("empty string", ""), ("wrong type", 42)]
        elif m.get("type") == "boolean":
            out.append(("wrong type", "maybe"))
        elif m.get("type") == "object":
            out += [("wrong type", "abc"), ("unknown key", {"kit_bogus": 1})]
        elif m.get("type") == "array":
            out += [("empty", []), ("wrong type", "abc"), ("null item", [None])]
            items = m.get("items")
            if isinstance(items, Mapping) and items.get("type") == "array":
                prefix = items.get("prefixItems") or []
                if len(prefix) == 2:
                    out += [("clockwise outline", _CLOCKWISE), ("degenerate outline", _COLLINEAR)]
                    out.append(("nan point", [[0.0, 0.0], [float("nan"), 1.0], [1.0, 1.0]]))
                elif len(prefix) == 3:
                    out.append(("nan point", [[0.0, 0.0, 0.0], [float("nan"), 1.0, 0.0]]))
    seen: set[str] = set()
    unique = []
    for label, value in out:
        key = f"{label}|{value!r}"
        if key not in seen:
            seen.add(key)
            unique.append((label, value))
    return unique


def _ensure_bad_surface(workspace: Path) -> None:
    """Save a non-manifold, open surface (three triangles on one edge) as kit_open_surface in the workspace."""
    import numpy as np

    from cad_for_ai.core.workspace import Workspace
    from cad_for_ai.kernel.names import NameTable
    from cad_for_ai.kernel.surface import SurfaceModel

    ws = Workspace.find(explicit=Path(workspace))
    with contextlib.suppress(Exception):
        if ws.load(BAD_SURFACE) is not None:
            return
    verts = np.array([[0, 0, 0], [10, 0, 0], [5, 8, 0], [5, -8, 0], [5, 0, 8]], dtype=np.float64)
    tris = np.array([[0, 1, 2], [1, 0, 3], [0, 1, 4]], dtype=np.uint32)
    labels = np.array([1, 1, 1], dtype=np.uint32)
    model = SurfaceModel(verts=verts, tris=tris, labels=labels, names=NameTable({1: "kit.fan"}))
    ws.save(model, BAD_SURFACE, op="contract-kit", result=None)


def _has_value(value: Any) -> bool:
    """True when a metric value carries information: a finite number, a boolean, a non-empty string, or a
    container (a table's rows) holding such a value. None, NaN, inf and empty containers carry none."""
    if value is None:
        return False
    if isinstance(value, bool):
        return True
    if isinstance(value, (int, float)):
        return math.isfinite(float(value))
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, Mapping):
        if set(value) == {"cols", "rows"}:
            return _has_value(value.get("rows"))
        return any(_has_value(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(_has_value(v) for v in value)
    with contextlib.suppress(TypeError, ValueError):  # numpy scalars and arrays
        import numpy as np

        arr = np.asarray(value, dtype=float)
        return bool(arr.size) and bool(np.isfinite(arr).any())
    return True


def _empty_result(spec: OpSpec, env: Envelope) -> bool:
    """True when an ok envelope says nothing: no metric with a value (all None, NaN or empty), no check, finding,
    model or file, or a produced model that is empty (section 7.6: never a silently empty result)."""
    res = env.result
    if res is None:
        data: Mapping[str, Any] = env.data or {}
        return not (any(_has_value(v) for v in data.values()) or env.checks or env.findings or env.models or env.files)
    if spec.produces is not None:
        for model in res.models.values():
            if isinstance(model, str):
                continue
            with contextlib.suppress(Exception):
                if _model_empty(model):
                    return True
    filled = any(_has_value(v) for v in (res.data or {}).values())
    return not (filled or res.checks or res.findings or res.models or res.files)


def _bad_problems(spec: OpSpec, record: RunRecord, cpus: int) -> list[Problem]:
    out = [
        dataclasses.replace(p, area="errors")
        for p in _record_problems(spec, record, cpus)
        if p.check in ("stdout", "writes", "unregistered_code")
    ]
    env = record.env
    if env is None:
        return out
    if not env.ok:
        out += _error_problems("errors", spec.name, env, record.label)
    elif _empty_result(spec, env):
        out.append(
            Problem(
                "errors",
                "silent_empty",
                spec.name,
                f"{record.label}: ok with an empty result (no metric value, check, finding, model or file); raise "
                "CadError with a fix for input the op cannot use",
            )
        )
    return out


def check_errors(
    spec: OpSpec,
    *,
    workspace: Path | None = None,
    max_examples: int = 20,
    use_hypothesis: bool = True,
) -> list[Problem]:
    """The errors area: the fixed bad values of every parameter (one at a time, on the first example's params),
    then `max_examples` hypothesis draws that combine bad values of several parameters (derandomised)."""
    runnable = [ex for ex in spec.examples if not _manual(ex)]
    if _is_planned(spec) or not runnable:
        return []
    base = dict(runnable[0].params)
    props = (spec.params_schema or {}).get("properties") or {}
    candidates = {n: bad_inputs(n, s) for n, s in props.items() if n not in ("feature", "save_as")}
    candidates = {n: v for n, v in candidates.items() if v}
    if workspace is not None and any(v == BAD_SURFACE for vals in candidates.values() for _, v in vals):
        with contextlib.suppress(Exception):
            _ensure_bad_surface(workspace)
    cpus = _cpus()
    out: list[Problem] = []
    seen: set[tuple[str, str]] = set()

    def run(params: dict[str, Any], label: str) -> None:
        record = run_example(spec, params, workspace=workspace, label=label, timeout_s=_bad_timeout(spec))
        if record.skipped:
            return
        for p in _bad_problems(spec, record, cpus):
            key = (p.check, p.msg.split(":", 1)[-1][:60])
            if key not in seen:
                seen.add(key)
                out.append(p)

    for name, values in candidates.items():
        for label, value in values:
            run({**base, name: value}, f"{name}={label}")
    if use_hypothesis and candidates and max_examples > 0:
        try:
            from hypothesis import HealthCheck, given, settings
            from hypothesis import strategies as st
        except ImportError:
            return out
        names = sorted(candidates)
        strategy = st.fixed_dictionaries(
            {},
            optional={n: st.sampled_from([v for _, v in candidates[n]]) for n in names},
        )

        @settings(
            max_examples=max_examples,
            derandomize=True,
            database=None,
            deadline=None,
            suppress_health_check=list(HealthCheck),
        )
        @given(strategy)
        def explore(patch: dict[str, Any]) -> None:
            if not patch:
                return
            label = "hypothesis " + ",".join(sorted(patch))
            run({**base, **patch}, label)

        explore()
    return out


def _bad_timeout(spec: OpSpec) -> float:
    return min(COST_LIMITS_S.get(spec.cost, 60.0), 120.0)


# ---------------------------------------------------------------------------------------------------------------
# geometry


def _model_empty(model: Any) -> bool:
    kind = getattr(model, "kind", "")
    if kind == "mesh":
        return model.tris() == 0 or not model.volume_mm3() > 0
    if kind == "surface":
        return len(model.tris) == 0
    if kind == "pointcloud":
        return len(model.points) == 0
    if kind == "brep":
        return len(model.faces()) == 0
    if kind == "sketch":
        return len(getattr(model, "entities", ())) == 0
    if kind == "flat":
        return not any(getattr(model, "layers", {}).values())
    if kind == "asm":
        return len(getattr(model, "parts", {})) == 0
    return False


def _unnamed_faces(model: Any) -> int:
    kind = getattr(model, "kind", "")
    if kind == "mesh":
        return sum(1 for label in model.label_groups() if model.names.name(int(label)) is None)
    if kind == "brep" and getattr(model, "shape", None) is not None and not getattr(model, "meta", {}).get("sheet"):
        return sum(1 for i in range(len(model.faces())) if model.names.name(i) is None)
    return 0


def check_geometry(spec: OpSpec, records: Sequence[RunRecord], *, workspace: Path | None = None) -> list[Problem]:
    """The geometry area for producing ops, on the models their examples produced (see the module docstring)."""
    if spec.produces is None:
        return []
    out: list[Problem] = []
    target = spec.name
    for record in records:
        env = record.env
        if env is None or not env.ok or env.result is None:
            continue
        for role in list(env.models):
            try:
                model = env.model(role)
            except Exception as exc:  # noqa: BLE001 - a produced model that cannot be loaded is invalid
                out.append(Problem("geometry", "invalid", target, f"{record.label}: model {role} does not load: {exc}"))
                continue
            label = f"{record.label} model {role}"
            if _model_empty(model):
                out.append(Problem("geometry", "empty", target, f"{label} is empty"))
                continue
            unnamed = _unnamed_faces(model)
            if unnamed:
                out.append(Problem("geometry", "unnamed", target, f"{label}: {unnamed} faces have no name"))
            if getattr(model, "kind", "") == "mesh":
                out += _mesh_geometry(target, label, model, env)
            elif getattr(model, "kind", "") == "brep":
                # Surface construction can intentionally yield an open B-rep. Verify the
                # declared topology and kernel validity instead of requiring a sealed volume.
                data = env.data or {}
                if data.get("bodies") == 0 and data.get("open_edges", 0) and "open_edges" in spec.returns:
                    from OCP.TopAbs import TopAbs_SOLID
                    from OCP.TopExp import TopExp_Explorer

                    edges = sum(len(model.edge_faces(i)) == 1 for i in range(len(model.edges())))
                    if TopExp_Explorer(model.shape, TopAbs_SOLID).More() or not edges or edges != data["open_edges"]:
                        out.append(Problem("geometry", "invalid", target, f"{label}: incorrect open surface topology"))
                    for finding in model.check():
                        if finding.sev == "fail":
                            out.append(Problem("geometry", "invalid", target, f"{label}: {finding.code}"))
                    continue
                with contextlib.suppress(Exception):
                    ok = model.check()
                    if ok is False:
                        out.append(Problem("geometry", "invalid", target, f"{label}: the B-rep check fails"))
            out += _solid_check(target, label, env.models[role], workspace)
    return out


def _mesh_geometry(target: str, label: str, model: Any, env: Envelope) -> list[Problem]:
    out = []
    (x0, y0, z0), (x1, y1, z1) = model.bbox()
    diag = math.dist((x0, y0, z0), (x1, y1, z1))
    if not (1e-3 <= diag <= 1e7):
        out.append(Problem("geometry", "units", target, f"{label}: size {diag:.4g} mm is implausible for millimetres"))
    bodies = model.body_manifolds()
    tiny = [b for b in bodies if b.volume() < max(1e-3, 1e-9 * diag**3)]
    if tiny and len(bodies) > 1:
        out.append(Problem("geometry", "slivers", target, f"{label}: {len(tiny)} sliver bodies (< 1e-3 mm3)"))
    declared = (env.data or {}).get("bodies")
    if isinstance(declared, int) and not isinstance(declared, bool) and declared != len(bodies):
        out.append(Problem("geometry", "bodies", target, f"{label}: {len(bodies)} bodies, the op reports {declared}"))
    return out


def _solid_check(target: str, label: str, ref: str, workspace: Path | None) -> list[Problem]:
    """check.solid on a produced model when the op is registered (not planned, not a stub)."""
    from cad_for_ai.core.registry import active

    try:
        spec = active().get("check.solid")
    except Exception:  # noqa: BLE001 - not registered (yet): nothing to run
        return []
    if _is_planned(spec) or spec.origin == "stub" or not isinstance(ref, str):
        return []
    from cad_for_ai.core.execute import CallOptions, execute, in_process

    with in_process():
        env = execute("check.solid", {"model": ref}, CallOptions(workspace=workspace))
    if env.ok and env.verdict == "fail":
        return [Problem("geometry", "invalid", target, f"{label}: check.solid fails: {env.summary}"[:200])]
    return []


# ---------------------------------------------------------------------------------------------------------------
# accept


def case_files_dir() -> Path:
    """templates/case_files: input files of the interface acceptance cases, copied into the case workspace."""
    return Path(__file__).resolve().parent.parent / "templates" / CASE_FILES


def copy_case_files(dest: str | Path, names: Iterable[str] | None = None) -> list[Path]:
    """Copy the case input files (templates/case_files; only `names` when given) into `dest` (a workspace root)
    unless present; returns the files copied."""
    out = []
    target = Path(dest)
    target.mkdir(parents=True, exist_ok=True)
    wanted = None if names is None else set(names)
    for src in sorted(case_files_dir().glob("*")):
        if wanted is not None and src.name not in wanted:
            continue
        if src.is_file() and not (target / src.name).exists():
            shutil.copyfile(src, target / src.name)
            out.append(target / src.name)
    return out


def _provide_case_files(params: Mapping[str, Any], workspace: Path | None) -> None:
    """Copy the case input files that a provider's params name (its examples are the interface cases) into the
    workspace the call runs in, before the run, errors, accept and golden runs use them."""
    available = {p.name for p in case_files_dir().glob("*") if p.is_file()}
    named = {v for v in _flat_values(params) if isinstance(v, str) and v in available}
    if not named:
        return
    root = workspace
    if root is None:
        with contextlib.suppress(Exception):
            from cad_for_ai.core.workspace import Workspace

            root = Path(Workspace.find().root)
    if root is not None:
        with contextlib.suppress(OSError):
            copy_case_files(root, named)


def _flat_values(value: Any) -> list[Any]:
    if isinstance(value, Mapping):
        return [x for v in value.values() for x in _flat_values(v)]
    if isinstance(value, (list, tuple)):
        return [x for v in value for x in _flat_values(v)]
    return [value]


def _builtin_cases(spec: OpSpec) -> Sequence[Case]:
    if spec.origin != "builtin" or spec.stability == "planned":
        return ()
    return getattr(spec.func, "__cadforai_acceptance__", ())


def _run_builtin_case(spec: OpSpec, case: Case, label: str) -> RunRecord:
    """Keep bundled acceptance files and generated outputs separate from the caller's project."""
    with tempfile.TemporaryDirectory(prefix="cad-builtin-case-") as directory:
        root = Path(directory)
        # The original exchange contracts name the inputs under tests/data/io.
        # The same two fixtures ship in the wheel under templates/case_files.
        path = case.params.get("path")
        if path in ("tests/data/io/ifc_wall.ifc", "tests/data/io/usd_cube.usda"):
            copy_case_files(root / "tests" / "data" / "io", [Path(path).name])
        return run_example(spec, case.params, workspace=root, label=label)


def check_accept(spec: OpSpec, *, workspace: Path | None = None) -> list[Problem]:
    """Replay a provider's interface cases or a built-in's own cases with their original tolerances."""
    from cad_for_ai.core.op import acceptance

    if spec.implements:
        with contextlib.suppress(Exception):  # import the interface's module to register its cases
            spec_of(str(spec.implements))
        cases = acceptance(spec.implements)
        if not cases:
            return [
                Problem("accept", "case_missing", spec.name, f"interface {spec.implements} has no acceptance cases")
            ]
    else:
        cases = _builtin_cases(spec)
    out = []
    for i, case in enumerate(cases, 1):
        label = f"case {i}"
        if spec.implements:
            record = run_example(spec, case.params, workspace=workspace, label=label)
        else:
            record = _run_builtin_case(spec, case, label)
        env = record.env
        if env is None or not env.ok:
            msg = f"{env.error.code} {env.error.msg}" if env is not None and env.error else "no envelope"
            out.append(Problem("accept", "case_error", spec.name, f"case {i} ({case.derivation}): {msg}"[:220]))
            continue
        data = record.full.get("data") or {}
        for path, (value, rel) in case.expect.items():
            try:
                actual = resolve_path(data, path)
            except KeyError:
                out.append(Problem("accept", "case_failed", spec.name, f"case {i}: {path} missing"))
                continue
            if not case_close(actual, value, rel):
                out.append(
                    Problem(
                        "accept",
                        "case_failed",
                        spec.name,
                        f"case {i}: {path} = {actual!r}, expected {value!r} (rel {rel:g}; {case.derivation})"[:220],
                    )
                )
    return out


# ---------------------------------------------------------------------------------------------------------------
# rule packs and composite files (scaffold kinds rules and composite)


_PIPELINE_ROOTS = ("vars", "item", "steps", "baseline")


def assert_names(expr: Any) -> set[str]:
    """The metric names a compiled assertion reads: its bare names and the `data.<name>` paths, without functions,
    constants and the envelope and pipeline roots (ok, verdict, checks, findings, ..., steps, vars)."""
    from cad_for_ai.core.expr import CONSTANTS, ENVELOPE_ROOTS, FUNCTIONS

    skip = set(CONSTANTS) | set(ENVELOPE_ROOTS) | set(FUNCTIONS) | set(_PIPELINE_ROOTS)
    called = {id(node.func) for node in ast.walk(expr.tree) if isinstance(node, ast.Call)}
    out: set[str] = set()
    for node in ast.walk(expr.tree):
        if isinstance(node, ast.Name) and id(node) not in called and node.id not in skip:
            out.add(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "data":
            out.add(node.attr)
    return out


def check_rules_pack(path: Path) -> list[Problem]:
    """A rule pack file (section 7.5), every problem in one pass: the rules-1 shape, a semver version, unique
    [a-z][a-z0-9_]* ids, registered ops, sev fail or warn, and assertions that compile and read only metrics their
    op returns (or the envelope names ok, verdict, checks, findings, ...). A check's problems name it as the target:
    "<file>#<check id>"."""
    import difflib

    from cad_for_ai.core.expr import compile_expr
    from cad_for_ai.core.registry import active

    name = Path(path).name
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return [Problem("spec", "rules", name, f"not readable JSON: {exc}")]
    out: list[Problem] = []
    shape_checked = False
    with contextlib.suppress(Exception):
        from cad_for_ai.core import schemas

        if "rules-1" in schemas.schema_names():
            schema = schemas.get_schema("rules-1")
            shape_checked = True
            for text in schemas.problems(data, schema):
                out.append(Problem("spec", "rules", name, text))
    if (
        not isinstance(data, Mapping)
        or not isinstance(data.get("rules"), str)
        or not isinstance(data.get("checks"), list)
    ):
        return out or [Problem("spec", "rules", name, 'a rule pack has "rules" (its name), "version" and "checks"')]
    if not _SEMVER_RE.match(str(data.get("version", ""))):
        out.append(Problem("spec", "rules", name, "version must be semver MAJOR.MINOR.PATCH"))
    ids: set[str] = set()
    known = set(active().manifest()) | {s.name for s in active().specs()}
    for i, check in enumerate(data["checks"], 1):
        if not isinstance(check, Mapping):
            if not shape_checked:
                out.append(Problem("spec", "rules", name, f"check {i} is not an object"))
            continue
        cid = str(check.get("id", ""))
        target = f"{name}#{cid or i}"
        bad_id = not re.fullmatch(r"[a-z][a-z0-9_]*", cid) or cid in ids
        if bad_id and (cid or not shape_checked):  # a missing id is a shape problem the schema reports
            out.append(Problem("spec", "rules", target, f"id {cid!r} must be unique and [a-z][a-z0-9_]*"))
        ids.add(cid)
        op_name = str(check.get("op", "") or "")
        returns: set[str] | None = None
        if op_name or not shape_checked:
            if op_name not in known:
                out.append(Problem("spec", "rules", target, f"op {op_name!r} is not registered"))
            else:
                with contextlib.suppress(Exception):
                    returns = set(spec_of(op_name).returns)
        if not shape_checked and check.get("sev", "fail") not in ("fail", "warn"):
            out.append(Problem("spec", "rules", target, "sev must be fail or warn"))
        raw = check.get("assert")
        if raw is None and shape_checked:
            continue
        for text in raw if isinstance(raw, list) else [raw]:
            try:
                expr = compile_expr(str(text if text is not None else ""))
            except Exception as exc:  # noqa: BLE001 - CadError E_EXPR_INVALID
                out.append(Problem("spec", "rules", target, f"assert does not compile: {exc}"))
                continue
            unknown = sorted(assert_names(expr) - returns) if returns is not None else []
            for metric in unknown:
                close = difflib.get_close_matches(metric, sorted(returns or ()), n=1, cutoff=0.6)
                hint = f"; did you mean {close[0]}?" if close else f"; it returns {', '.join(sorted(returns or ()))}"
                out.append(
                    Problem("spec", "rules", target, f"assert reads {metric}, which {op_name} does not return{hint}")
                )
    return out


# ---------------------------------------------------------------------------------------------------------------
# targets and the whole kit


@dataclass
class LoadedTarget:
    """What `load_target` resolved: the plugin name (when known), ops, modules (name or (name, file)), rule
    packs, the test files that belong to the target, load problems, and the file or directory the target names
    (`path`; for an op of a workspace plugin file, that file; None for distributions and built-in ops)."""

    target: str
    plugin: str | None = None
    ops: list[str] = field(default_factory=list)
    modules: list[Any] = field(default_factory=list)
    rules: list[Path] = field(default_factory=list)
    tests: list[Path] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    root: Path | None = None
    path: Path | None = None


def _load_problem(target: str, error: str | None) -> Problem:
    text = error or "the plugin failed to load"
    if "reserved parameter" in text:
        check = "reserved_param"
    elif "Unit(" in text or "unit suffix" in text or "does not end in" in text or "_suffix" in text:
        check = "unit_suffix"
    elif "interface needs" in text or "acceptance" in text:
        check = "interface_case"
    elif "not registered" in text or "register_error" in text:
        check = "code"
    else:
        check = "load"
    return Problem("spec", check, target, text[:300])


def _is_rules_pack(path: Path) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return False
    return isinstance(data, Mapping) and "rules" in data and "checks" in data


def _scrub(text: str, path: Path, shown: str) -> str:
    """`text` with the absolute path of `path` (and of its directory) replaced by what the user named."""
    out = text
    for form in sorted({str(path), path.as_posix()}, key=len, reverse=True):
        out = out.replace(form, shown)
    parent = Path(shown).parent.as_posix()
    for form in sorted({str(path.parent), path.parent.as_posix()}, key=len, reverse=True):
        out = out.replace(form, "." if parent in ("", ".") else parent)
    return out


def _file_target(path: Path, out: LoadedTarget, *, explicit: bool = True, shown: str | None = None) -> None:
    from cad_for_ai.plugins import loader

    name = path.name
    label = shown or name
    if name.endswith(".json") and not name.endswith(".cadforai.json"):
        if explicit or _is_rules_pack(path):
            out.rules.append(path)
        return
    record = loader.load_file(path)
    if out.plugin is None and path.suffix == ".py":
        out.plugin = path.stem
    if record.status != "ok":
        out.problems.append(_load_problem(label, _scrub(record.error or "", path, label) or None))
    out.ops += [o for o in record.ops if o not in out.ops]
    if path.suffix == ".py":
        for module in record.modules:
            out.modules.append((module, path))
        test = path.with_name(f"test_{path.stem}.py")
        if test.is_file():
            out.tests.append(test.resolve())
    elif name.endswith(".cadforai.json"):
        test = path.with_name(f"test_{name.split('.')[0]}.py")
        if test.is_file():
            out.tests.append(test.resolve())


def resolve_target(target: str | Path, base: Path | None = None) -> Path | None:
    """The file or directory a TARGET names: as given (relative to the current directory), else relative to the
    workspace root `base` (default: the current workspace), where `cadforai plugin new` writes and which its
    printed paths are relative to. None when it names no existing path (a distribution or an op name)."""
    path = Path(str(target))
    if path.exists():
        return path
    if path.is_absolute() or not str(target).strip():
        return None
    root = base
    if root is None:
        with contextlib.suppress(Exception):
            from cad_for_ai.core.workspace import Workspace

            root = Path(Workspace.find().root)
    if root is not None and (Path(root) / path).exists():
        return Path(root) / path
    return None


def _loaded_file_of(op_name: str) -> Path | None:
    """The workspace plugin file (loaded in this process) that registers op `op_name`."""
    from cad_for_ai.plugins import loader

    for path in loader.loaded_files():
        if op_name in loader.load_file(path).ops:
            return path
    return None


def load_target(target: str | Path, *, base: Path | None = None) -> LoadedTarget:
    """Resolve what `cadforai plugin test TARGET` names: a plugin file (*.py, *.cadforai.json or a rule pack
    *.json), a directory of them (test_*.py, conftest.py and _*.py are not plugins), an installed distribution
    (entry point or distribution name) or an op name (an op of a workspace plugin file is checked as that file:
    its module and its test file). A relative path is read from the current directory, else from the workspace
    root `base` (see resolve_target). Loads it into the active registry; problems name the target as given."""
    text = str(target)
    out = LoadedTarget(target=text)
    path = resolve_target(text, base)
    if path is not None and path.is_file():
        out.root = path.parent
        out.path = path.resolve()
        _file_target(path.resolve(), out, shown=Path(text).as_posix())
        return out
    if path is not None and path.is_dir():
        out.root = path
        out.path = path.resolve()
        for p in sorted(path.iterdir()):
            if not p.is_file():
                continue
            if p.name.startswith(("test_", "_")) or p.name == "conftest.py":
                if p.name.startswith("test_") and p.suffix == ".py":
                    out.tests.append(p.resolve())
                continue
            if p.suffix == ".py" or p.name.endswith((".cadforai.json", ".json")):
                _file_target(p.resolve(), out, explicit=False, shown=(Path(text) / p.name).as_posix())
        out.tests = sorted(set(out.tests))
        return out
    from cad_for_ai.plugins import loader

    records = [r for r in loader.load_plugins(allow_files=False) if text in (r.name, r.origin.split("==")[0][5:])]
    if records:
        rec = records[0]
        out.plugin = rec.name
        out.ops = list(rec.ops)
        out.modules = list(rec.modules)
        if rec.status != "ok":
            out.problems.append(_load_problem(text, rec.error))
        return out
    from cad_for_ai.core.errors import CadError

    try:
        spec = spec_of(text)
    except CadError as exc:
        out.problems.append(Problem("spec", "load", text, f"no plugin file, directory, distribution or op: {exc.msg}"))
        return out
    file = _loaded_file_of(spec.name) if spec.origin.startswith(("file:", "composite:")) else None
    if file is not None:  # an op of a workspace plugin file: its module is imported from that file
        shown = spec.origin.split(":", 1)[1].rsplit("#", 1)[0]
        out.path = file
        _file_target(file, out, shown=shown)
        out.ops = [spec.name]
        out.plugin = _plugin_segment(spec.name) or out.plugin
        return out
    out.ops = [spec.name]
    out.modules = [spec.module] if spec.module else []
    out.plugin = _plugin_segment(spec.name)
    return out


def run_kit(
    target: str | Path,
    *,
    areas: Sequence[str] | None = None,
    timing: bool = False,
    workspace: Path | None = None,
    max_examples: int = 20,
    root: Path | None = None,
    base: Path | None = None,
) -> KitReport:
    """Run the contract kit on a target (see load_target) and return a KitReport. `areas` limits the areas (the
    default is every area that applies to a plugin: spec import schema run errors geometry calls accept);
    `workspace` is where examples run (default: a fresh temporary workspace); `root` enables validated_by checks;
    `base` is the workspace root a relative target is also looked up in (default: the current workspace)."""
    chosen = set(areas or ("spec", "import", "schema", "run", "errors", "geometry", "calls", "accept"))
    unknown = chosen - set(AREAS)
    if unknown:
        raise ValueError(f"unknown kit areas {sorted(unknown)}; use {', '.join(AREAS)}")
    loaded = load_target(target, base=base)
    report = KitReport(target=str(target), ops=list(loaded.ops), loaded=loaded)
    report.add(loaded.problems, "spec" if loaded.problems else None)
    for area in sorted(chosen & set(REPOSITORY_AREAS)):
        report.skipped.append(f"{area}: {REPOSITORY_AREAS[area]}")
    report.modules = [m[0] if isinstance(m, tuple) else str(m) for m in loaded.modules]
    tmp: tempfile.TemporaryDirectory[str] | None = None
    if workspace is None:
        tmp = tempfile.TemporaryDirectory(prefix="cadforai-kit-ws-")
        workspace = Path(tmp.name)
    try:
        _run_areas(
            loaded, report, chosen, workspace=Path(workspace), timing=timing, max_examples=max_examples, root=root
        )
    finally:
        if tmp is not None:
            with contextlib.suppress(OSError):
                tmp.cleanup()
    return report


def _run_areas(
    loaded: LoadedTarget,
    report: KitReport,
    chosen: set[str],
    *,
    workspace: Path,
    timing: bool,
    max_examples: int,
    root: Path | None,
) -> None:
    from cad_for_ai.core.registry import active

    if "import" in chosen and loaded.modules:
        for problems in check_import(loaded.modules, timing=timing).values():
            report.add(problems)
        report.checks["import"] = report.checks.get("import", 0) + len(loaded.modules)
    for rules in loaded.rules:
        report.add(check_rules_pack(rules), "spec")
    if "spec" in chosen and loaded.plugin:
        for module, _path in _pairs(loaded.modules):
            if not module.startswith("cad_for_ai."):
                report.add(check_code_prefixes(module, loaded.plugin), "spec")
    known = set(active().manifest()) | {s.name for s in active().specs()}
    for name in loaded.ops:
        try:
            spec = spec_of(name)
        except Exception as exc:  # noqa: BLE001 - CadError: the op vanished (a broken reload)
            report.add([Problem("spec", "load", name, f"cannot resolve: {exc}")], "spec")
            continue
        if "spec" in chosen:
            report.add(check_spec(spec, plugin=loaded.plugin, root=root), "spec")
            if spec.module and not spec.origin.startswith("composite:"):
                path = next((p for m, p in _pairs(loaded.modules) if m == spec.module), None)
                report.add(check_source(spec.module, path), "spec")
        if "calls" in chosen and spec.module and not spec.origin.startswith("composite:"):
            path = next((p for m, p in _pairs(loaded.modules) if m == spec.module), None) or _module_file(spec.module)
            if path is not None:
                for op_name, line in scan_calls(path):
                    if op_name not in known:
                        report.add(
                            [
                                Problem(
                                    "calls",
                                    "unknown_target",
                                    f"{path.name}:{line}",
                                    f"ctx.call({op_name!r}) names no registered op",
                                )
                            ]
                        )
                report.checks["calls"] = report.checks.get("calls", 0) + 1
        if _is_planned(spec):
            continue
        missing = _missing_requirement(spec)
        if missing:
            report.skipped.append(f"{spec.name}: run, errors, geometry and accept skipped ({missing})")
            if "schema" in chosen:
                report.add(check_schema(spec), "schema")
            continue
        if "schema" in chosen:
            report.add(check_schema(spec), "schema")
        records: list[RunRecord] = []
        if "run" in chosen or "geometry" in chosen:
            problems = check_run(spec, workspace=workspace, records=records)
            if "run" in chosen:
                report.add(problems, "run")
            report.skipped += [r.skipped for r in records if r.skipped]
        if "geometry" in chosen and spec.produces is not None:
            report.add(check_geometry(spec, records, workspace=workspace), "geometry")
        if "errors" in chosen:
            report.add(check_errors(spec, workspace=workspace, max_examples=max_examples), "errors")
        if "accept" in chosen and (spec.implements or _builtin_cases(spec)):
            report.add(check_accept(spec, workspace=workspace), "accept")


def _pairs(modules: Sequence[Any]) -> list[tuple[str, Path | None]]:
    return [(m[0], m[1]) if isinstance(m, tuple) else (str(m), None) for m in modules]


def _missing_requirement(spec: OpSpec) -> str | None:
    from cad_for_ai.core.registry import requirement_missing

    for req in spec.requires:
        reason = requirement_missing(req)
        if reason:
            return f"{req}: {reason}"
    return None
