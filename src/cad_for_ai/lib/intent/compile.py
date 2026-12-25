"""Intent compilation for check.intent (sections 4.10.1 and 8.15) and the assertion rule shared by pipelines, rule
packs, regression cases and the `assert` intent kind (section 4.14 with the near band of section 4.6).

Assertions. `assess(expr, env, accuracy=, near_policy=, sev=)` evaluates one expression over an envelope-like mapping (a
bare metric name reads data.<name>). A single comparison whose metric side is a path ending in a unit-suffixed key
(`min_gap_mm >= 0.35mm`, `0.35 <= data.min_gap_mm`) is judged by the normative check rule: the tolerance band comes from
`accuracy` (the metric's own entry, else abs_<unit>), so a value inside the band is `near` (or `fail` on the failing
side with near_policy "fail"). Any other expression passes when truthy and gets `sev` otherwise. An expression that
cannot be evaluated (a missing metric) or gives no verdict (a list, l10_h - 5000) fails with its message.

Intents. `compile_intents(intents, subject)` turns each intent into a Plan: an ordered list of op calls with the
checks to apply to their results, or the reason it cannot be checked now (`missing` names the op that supplies the
evidence: fe.voxel_static, slice.run, asm.create, model.intent). Built-in kinds follow the table of section 4.10.1;
plugin kinds bring a compile function returning [{"op", "with", "checks": {metric: (cmp, limit)}}]. `fixture`
intents are inputs of the finite-element calls, never checks by themselves. `run_plans(plans, call)` runs the calls
(identical calls once, plans in parallel through `mapper`) and returns one IntentRow per intent with its Check
objects; their ids are "intent.<intent id>" (primary check) and "intent.<intent id>.<label>" (further checks).

An intent whose op cannot run here (MISSING_CODES: not installed, a missing extra or tool, a reserved contract) is
`unchecked` naming that op, never `error`; `resolve_plans` looks every planned op up serially first (parallel first
lookups race in the core registry, core issue fix-pipeline/FP-1). A dimension intent without a nominal is `measured`
(its value reported, nothing compared). REQUIRED lists the params each built-in kind cannot do without
(`missing_params`), which model.intent and model.script enforce when an intent is made.
"""

from __future__ import annotations

import ast
import json
import math
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from cad_for_ai.core.check_files import APART, as_judged
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.expr import Expr, compile_expr, evaluate, reads
from cad_for_ai.core.expr import judge as judge_sides
from cad_for_ai.core.render import shortened
from cad_for_ai.core.result import Check, check_status, check_tol

__all__ = [
    "INTENT_EMITTERS",
    "MISSING_CODES",
    "NOT_ASKED",
    "REQUIRED",
    "STATUS_ORDER",
    "Call",
    "CheckSpec",
    "IntentRow",
    "Outcome",
    "Plan",
    "Subject",
    "assess",
    "check_metrics",
    "compile_intents",
    "failed_step",
    "judge",
    "least_exact",
    "lineage_emitters",
    "metric_key",
    "missing_params",
    "pinned_ref",
    "resolve_plans",
    "result_env",
    "run_plans",
    "unknown_names",
    "what_failed",
    "worst_status",
]

# Ops that put intents on the models they produce (section 2.6: W_NO_INTENTS names them when they are in a model's
# lineage but the model has no intents left).
INTENT_EMITTERS: tuple[str, ...] = (
    "gen.enclosure",
    "gen.hinge_box",
    "model.intent",
    "model.script",
    "print.pip_hinge",
    "print.pip_swivel",
)
# Worst first; used to rank assertion and intent statuses.
STATUS_ORDER: Mapping[str, int] = {
    "error": 0,
    "fail": 1,
    "unchecked": 2,
    "warn": 3,
    "near": 4,
    "pass": 5,
    "measured": 6,
    "input": 7,
    "skipped": 8,
}
# Error codes of an op that cannot run here: its evidence is missing (unchecked / incomplete), nothing failed.
MISSING_CODES = frozenset(
    {
        "E_OP_UNKNOWN",
        "E_OP_VERSION",
        "E_DEP_MISSING",
        "E_TOOL_MISSING",
        "E_PLUGIN",
        "E_PLUGIN_INCOMPATIBLE",
        "E_NOT_IMPLEMENTED",
    }
)
# Params a built-in kind cannot do without (section 4.10.1 table); a tuple of names means one of them.
REQUIRED: Mapping[str, tuple[tuple[str, ...], ...]] = {
    "clearance": (("min_gap_mm",),),
    "stop": (("joint",), ("at_deg",)),
    "min_wall": (("min_mm",),),
    "load": (("force_n", "pressure_mpa"),),
    "max_mass": (("max_g",),),
    "keep_out": (("min_gap_mm",),),
    "envelope": (("max_size_mm",),),
    "min_radius": (("min_mm",),),
    "max_deflection": (("max_mm",),),
    "assert": (("op",), ("assert",)),
}
# Methods from most to least exact (section 2.5): an aggregate reports the least exact of its evidence.
_METHOD_RANK: Mapping[str, int] = {
    "analytic": 0,
    "exact_brep": 1,
    "exact_mesh": 2,
    "tess": 3,
    "toolpath": 4,
    "sampled": 5,
    "voxel": 6,
    "estimate": 7,
}
_CMP: Mapping[type, str] = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==", ast.NotEq: "!="}
_MIRROR: Mapping[str, str] = {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "==": "==", "!=": "!="}
_ENVELOPE_KEYS = ("data", "checks", "verdict", "findings", "models", "files", "ok", "error", "warn", "summary")
_CLEARANCE_SEARCH_MM = 5.0  # measure.clearance's default search_mm (section 8.10)
_SWEEP_DEG = 0.01  # how exactly asm.sweep finds an angle
_SWEEP_STEP_MM = 1.0  # travel between two samples of parts that keep touching: two walls that meet are thicker
_REASON_CHARS = 200  # of the reason that a row and its check hold


def missing_params(kind: str, params: Mapping[str, Any]) -> list[str]:
    """The required params of built-in `kind` that `params` lacks ("force_n or pressure_mpa" for alternatives)."""
    out = []
    for names in REQUIRED.get(kind, ()):
        if not any(params.get(n) not in (None, "", [], {}) for n in names):
            out.append(" or ".join(names))
    return out


def least_exact(methods: Sequence[str | None]) -> str:
    """The least exact of the methods of nested results ("analytic" when there are none)."""
    known = [m for m in methods if m in _METHOD_RANK]
    return max(known, key=lambda m: _METHOD_RANK[m]) if known else "analytic"


def worst_status(statuses: Sequence[str]) -> str:
    """The worst of several statuses by STATUS_ORDER ("pass" for none)."""
    if not statuses:
        return "pass"
    return min(statuses, key=lambda s: STATUS_ORDER.get(s, 99))


def _is_number(x: Any) -> bool:
    """Whether a value has a margin: no truth value, no NaN and nothing beyond the range of floats (1000 ** 128)."""
    return isinstance(x, (int, float)) and not isinstance(x, bool) and abs(x) < 1e300


# ---------------------------------------------------------------------------------------------------------------
# assertions


_UNREADABLE = "E_EXPR_INVALID"  # an assertion on a metric that is not there, or one that gives no verdict


@dataclass(frozen=True)
class Outcome:
    """The verdict on one assertion: status pass, near, warn or fail; the two sides of a comparison (value is the
    metric side); the unit of the metric; the margin of the check rule; why it could not be judged, with a code."""

    expr: str
    status: str
    result: bool
    value: Any = None
    limit: Any = None
    cmp: str | None = None
    unit: str = ""
    margin: float | None = None
    error: str | None = None
    metric: str | None = None
    code: str | None = None

    def shown(self) -> tuple[Any, Any]:
        """(value, limit) of a check without two numbers. An assertion that could not be evaluated says nothing about
        the part, so its value is the code of the error."""
        return (self.code or _UNREADABLE, "ok") if self.error else (bool(self.result), True)

    def record(self) -> dict[str, Any]:
        """A compact JSON-safe record: {"assert", "status", "lhs", "rhs"} (+ "error")."""
        out: dict[str, Any] = {"assert": self.expr, "status": self.status, "lhs": _plain(self.value)}
        out["rhs"] = _plain(self.limit)
        if self.error:
            out["error"] = self.error
        return out


def _plain(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value][:12]
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in list(value.items())[:12]}
    return str(value)[:80]


def metric_key(node: ast.AST) -> str | None:
    """The last key of a metric path (a name, attribute chain or string subscript), else None."""
    if isinstance(node, ast.Name):
        return node.id if node.id not in ("pi", "True", "False", "None") else None
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript):
        key = node.slice
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            return key.value
        return metric_key(node.value) if isinstance(key, ast.Constant) else None
    return None


def _is_variable(node: ast.AST) -> bool:
    """Whether a path starts at the variables of a recipe: tg_degc - max_temp_degc >= vars.min_margin_k has its limit
    there."""
    while isinstance(node, (ast.Attribute, ast.Subscript)):
        node = node.value
    return isinstance(node, ast.Name) and node.id in ("vars", "item")


def _parts(body: ast.AST) -> list[ast.expr]:
    """The operands of and / or, which give the value of one of them; any other expression is its only part."""
    values = body.values if isinstance(body, ast.BoolOp) else [body]
    return [value for value in values if isinstance(value, ast.expr) and not isinstance(value, ast.Compare)]


def assess(
    src: str | Expr,
    env: Mapping[str, Any],
    *,
    accuracy: Mapping[str, Any] | None = None,
    near_policy: str = "warn",
    sev: str = "fail",
) -> Outcome:
    """Evaluate one assertion over `env` with the near band of section 4.6 (see the module docstring)."""
    text = src.src if isinstance(src, Expr) else str(src)
    try:
        expr = src if isinstance(src, Expr) else compile_expr(text)
    except CadError as err:
        return Outcome(text, "fail", False, error=err.msg, code=err.code)
    body = expr.tree.body
    try:
        if isinstance(body, ast.Compare) and len(body.ops) == 1 and type(body.ops[0]) in _CMP:
            found, (lhs, rhs), counted = judge_sides(expr, env)
            result, cmp = bool(found), _CMP[type(body.ops[0])]
            left, right = metric_key(body.left), metric_key(body.comparators[0])
            value, limit, key = lhs, rhs, left or right
            if left is None and right is not None and not _is_variable(body.comparators[0]):
                value, limit, cmp = rhs, lhs, _MIRROR[cmp]
            from cad_for_ai.core.units import suffix_of

            unit = counted if key and suffix_of(key) else ""  # d_m can be a mean diameter in mm
            if _is_number(value) and _is_number(limit):
                check = Check(
                    id=f"assert.{key or 'value'}",
                    value=value,
                    limit=limit,
                    cmp=cmp,  # type: ignore[arg-type]
                    unit=unit,
                    sev=sev,  # type: ignore[arg-type]
                    near_policy=near_policy,  # type: ignore[arg-type]
                )
                status, margin = check_status(check, dict(accuracy or {}))
                if status != "near" and (status == "pass") is not result:  # the last digit of a converted number
                    status = "pass" if result else sev
                return Outcome(text, status, result, value, limit, cmp, unit, margin, metric=key)
            return Outcome(text, "pass" if result else sev, result, value, limit, cmp, unit, metric=key)
        value = evaluate(expr, env)
        if isinstance(value, (list, tuple)):  # a list is true whatever it holds
            raise CadError(_UNREADABLE, f"{text!r} gives a list, not a verdict: compare one value with a limit")
        named = all(isinstance(part, (ast.Name, ast.Attribute, ast.Subscript)) for part in _parts(body))
        if isinstance(value, (int, float)) and not isinstance(value, bool) and not named:
            raise CadError(_UNREADABLE, f"{text!r} gives a number, not a verdict: compare it with a limit")
        return Outcome(text, "pass" if value else sev, bool(value))
    except CadError as err:
        return Outcome(text, "fail", False, error=err.msg, code=err.code)


# What an answer says about a run as a whole: an empty answer, without findings and warnings, looks as good as a clean one.
_ABOUT_THE_RUN = frozenset({"ok", "error", "summary", "verdict", "findings", "warn", "checks", "models", "files"})
# Errors that tell about this moment, this computer or the code of an op: it was not asked, or could not answer.
NOT_ASKED = ("E_TIMEOUT", "E_CANCELLED", "E_DEP_MISSING", "E_TOOL_MISSING", APART)


def judge(
    asserts: Sequence[str],
    answer: Any,
    *,
    accuracy: Mapping[str, Any] | None = None,
    near_policy: str = "warn",
    sev: str = "fail",
) -> tuple[list[Outcome], tuple[str, str] | None]:
    """Judge the assertions of a case, a requirement or a rule on one answer (as `result_env` takes it), and what has
    failed there (`what_failed`). When the call, or a step of its recipe, has failed, `verdict != 'fail'` and
    `len(findings) == 0` are true of an answer that is not there. They pass only when the assertions show that the
    failure is expected, by one on `ok` or `error` (of a recipe: on `failed` or on the verdict fail). What a recipe has
    measured in its other steps is judged. An answer without a file that somebody's own code was refused says nothing,
    whatever is expected. Files have the names that the call gave them, as in the user's own run."""
    env, failure = as_judged(result_env(answer)), what_failed(answer)
    outcomes = [assess(str(src), env, accuracy=accuracy, near_policy=near_policy, sev=sev) for src in asserts]
    if failure is None:
        return outcomes, None

    def asked(src: str) -> dict[str, Any]:
        try:
            found = reads(compile_expr(src), env)
        except CadError:  # not an expression, which the outcome says already
            return {}
        return {path.removeprefix("data."): value for path, value in found.items()}

    read = [asked(out.expr) for out in outcomes]
    roots = [{re.split(r"[.\[]", path)[0] for path in paths} for paths in read]
    code, text = failure
    ran = bool(env["ok"])
    if ran:
        expects = {"failed", "verdict"} if env["verdict"] == "fail" else {"failed"}
    elif code == APART:
        expects = set()
    else:
        expects = {"error"} if code in NOT_ASKED else {"ok", "error"}
    if any(names & expects for names in roots):
        return outcomes, failure
    judged = [
        out
        if out.error or (ran and not names <= _ABOUT_THE_RUN and None not in paths.values())
        else Outcome(out.expr, "fail", False, error=text, code=code, metric=out.metric)
        for out, names, paths in zip(outcomes, roots, read)
    ]
    return judged, failure


def what_failed(answer: Any) -> tuple[str, str] | None:
    """(code, text) of the error of a call, else of the first step that a recipe, or one inside it, could not run or
    judge: it answers all the same (`failed_step`)."""
    if isinstance(answer, Mapping) and not answer.get("ok", True):
        err = answer.get("error") or {}
        code = str(err.get("code") or "E_INTERNAL")
        return code, f"{code}: {err.get('msg')}" + (f" ({err['fix']})" if err.get("fix") else "")
    step = failed_step(answer)
    if step is None:
        return None
    code = str(step["error"])
    if step.get("assert"):
        return "E_EXPR_INVALID", f"step {step['step']}: {step['assert']}: {code}"
    return code, f"step {step['step']}: {code}: {step.get('msg')}"


def failed_step(answer: Any) -> dict[str, Any] | None:
    """The first step without a result, as design.run lists it in `failed`. That of a recipe inside a step (its `inner`)
    is named "<step> > <inner step>". An op made of steps and a sweep in which every run has failed hand theirs over in
    Result.raw."""
    get = answer.get if isinstance(answer, Mapping) else lambda key: getattr(answer, key, None)
    for steps in ((get(part) or {}).get("failed") for part in ("data", "raw")):
        for step in steps if isinstance(steps, list) else ():
            if isinstance(step, Mapping) and "step" in step and (step.get("error") or step.get("inner")):
                inner = step.get("inner")
                return {**inner, "step": f"{step['step']} > {inner['step']}"} if inner else dict(step)
    return None


def unknown_names(src: str | Expr, returns: Sequence[str]) -> list[tuple[str, list[str]]]:
    """(name, did_you_mean) of each metric an assertion over one op's envelope reads that the op does not declare:
    bare names and data.<name> (envelope keys, functions and pi are known). Empty when `returns` is empty (the
    op's metrics are unknown, e.g. a test stub)."""
    import difflib

    from cad_for_ai.core.expr import CONSTANTS, FUNCTIONS

    if not returns:
        return []
    expr = src if isinstance(src, Expr) else compile_expr(str(src))
    known = set(returns)
    called = {id(n.func) for n in ast.walk(expr.tree) if isinstance(n, ast.Call)}
    out: list[tuple[str, list[str]]] = []
    for node in ast.walk(expr.tree):
        name = None
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "data":
            name = node.attr
        elif isinstance(node, ast.Name) and id(node) not in called:
            if node.id in _ENVELOPE_KEYS or node.id in CONSTANTS or node.id in FUNCTIONS:
                continue
            name = node.id
        if name is not None and name not in known and name not in [n for n, _ in out]:
            out.append((name, difflib.get_close_matches(name, sorted(known), n=3, cutoff=0.6)))
    return out


def check_metrics(op: str, asserts: str | Sequence[str], where: str = "") -> None:
    """E_EXPR_INVALID for an assertion on a metric that `op` does not return: it could never be judged. Nothing for an
    op that is not installed here."""
    from cad_for_ai.core.registry import active

    asserts = [asserts] if isinstance(asserts, str) else asserts
    for src in asserts:
        compile_expr(str(src))  # E_EXPR_INVALID with the column
    try:
        returns = list(active().get(op).returns or {})
    except CadError:
        return
    for src in asserts:
        for name, close in unknown_names(str(src), returns):
            raise CadError(
                "E_EXPR_INVALID",
                f"{where}{op} returns no {name!r} ({str(src)!r})",
                f"use a metric that cadforai describe {op} lists",
                did_you_mean=close,
            )


def result_env(result: Any, extra: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The expression environment of an op result (a Result, an Envelope's full dict or a mapping): the envelope
    keys data, checks, verdict, findings, models, files, ok, error, warn and summary, plus `extra`."""
    env: dict[str, Any] = {}
    if isinstance(result, Mapping):
        for key in _ENVELOPE_KEYS:
            if key in result:
                env[key] = result[key]
        env.setdefault("ok", bool(result.get("ok", True)))
    else:
        import dataclasses

        env["data"] = dict(getattr(result, "data", {}) or {})
        env["checks"] = [dataclasses.asdict(c) for c in getattr(result, "checks", ()) or ()]
        env["findings"] = [dataclasses.asdict(f) for f in getattr(result, "findings", ()) or ()]
        env["verdict"] = getattr(result, "verdict", None)
        env["models"] = {
            k: (v if isinstance(v, str) else f"model:{getattr(v, 'kind', '?')}")
            for k, v in (getattr(result, "models", {}) or {}).items()
        }
        env["files"] = dict(getattr(result, "files", {}) or {})
        env["summary"] = getattr(result, "summary", None)
        env["ok"] = True
    env.setdefault("data", {})
    env.setdefault("checks", [])
    env.setdefault("findings", [])
    env.setdefault("models", {})
    env.setdefault("files", {})
    env.setdefault("warn", [])
    env.setdefault("verdict", None)
    env.setdefault("error", None)
    env.setdefault("summary", None)
    if extra:
        env.update(extra)
    return env


# ---------------------------------------------------------------------------------------------------------------
# compiled intents


@dataclass
class CheckSpec:
    """One check of a compiled intent: `metric` is a key of the call's data (or an expression over the result);
    `value_fn(env)` overrides it for derived values; assertion=True evaluates `metric` as an assertion; `band(accuracy)`
    sets the near band when the op's accuracy is not the measurement's (symmetry); measure_only=True reports the value
    without comparing it (status measured)."""

    metric: str
    cmp: str
    limit: Any
    unit: str = ""
    label: str = ""
    value_fn: Callable[[Mapping[str, Any]], Any] | None = None
    assertion: bool = False
    band: Callable[[Mapping[str, Any]], float] | None = None
    measure_only: bool = False


@dataclass
class Call:
    """One op call of a plan; string values "$prev.out" are replaced by the previous call's out model."""

    op: str
    params: dict[str, Any]

    def key(self) -> str:
        """Identity of the call (identical calls of several plans run once)."""
        return self.op + "|" + json.dumps(self.params, sort_keys=True, separators=(",", ":"), default=_key_default)


def _key_default(value: Any) -> Any:
    version_hash = getattr(value, "version_hash", None)
    if callable(version_hash):
        return f"model:{version_hash()}"
    return str(value)


@dataclass
class Plan:
    """What checks one intent: calls in order, each with its checks; or why it cannot be checked."""

    intent: Any
    near_policy: str = "warn"
    steps: list[tuple[Call, list[CheckSpec]]] = field(default_factory=list)
    status: str = "check"  # check | unchecked | input
    missing: str | None = None  # the op that supplies the missing evidence
    why: str = ""
    sev: str = "fail"
    reason: Callable[[Mapping[str, Any]], str] | None = None  # says in words why the last call does not meet the intent
    accuracy: tuple[str, ...] | None = None  # what the checks need of the op's accuracy, None for all of it


@dataclass
class Subject:
    """What check.intent compiles against.

    ref: the model's ref text usable before "::" ("name@vN", "fixture:...", a file), None for in-memory models;
    model: the loaded model; model_arg: what to pass as `model` to other ops (ref or Model); asm_ref/asm: the
    assembly (the model itself when it is one, else the asm parameter); part: the model's part name in `asm`;
    gcode: a toolpath ref; resolve_names(target) -> face names (for no_seam and draft); resolve_plane(text) ->
    (normal, offset_mm) or None."""

    ref: str | None
    model: Any
    model_arg: Any
    asm_ref: str | None = None
    asm: Any = None
    part: str | None = None
    gcode: Any = None
    run_fe: bool = False
    pose: Mapping[str, Any] = field(default_factory=dict)
    resolve_names: Callable[[str], list[str]] | None = None
    resolve_plane: Callable[[str], tuple[tuple[float, float, float], float] | None] | None = None
    ctx: Any = None
    _frames: dict[tuple[str, str], Callable[[str], str]] = field(default_factory=dict, init=False, repr=False)

    @property
    def is_asm(self) -> bool:
        return getattr(self.model, "kind", None) == "asm"

    def parts(self) -> list[str]:
        """The part names of the assembly (empty without one)."""
        asm = self.model if self.is_asm else self.asm
        return sorted(getattr(asm, "parts", {}) or {}) if asm is not None else []

    def target(self, target: str) -> str:
        """A target as a selector on the subject model: a bare part name of an assembly becomes "<part>/all"."""
        if self.is_asm and target in self.parts():
            return f"{target}/all"
        return target

    def entity(self, target: str) -> str:
        """The target as an entity ref "<model ref>::<selector>" (ops without a `model` parameter)."""
        if self.ref is None:
            raise CadError(
                "E_PARAM_TYPE",
                "check.intent needs the model as a ref (name@vN, fixture or file) for this intent",
                "save the model first (cad.save) and pass its name",
                param="model",
            )
        return f"{self.ref}::{self.target(target)}"

    def split_part(self, target: str) -> tuple[str | None, str]:
        """(part, selector within the part, as the part itself reads it) of a target on an assembly subject:
        "lid/hinge1.pin" -> ("lid", "hinge1.pin"), "lid" -> ("lid", "all"); (None, target) for other targets and other
        subjects."""
        if not self.is_asm:
            return None, target
        text = target.split("::", 1)[-1]
        parts = self.parts()
        if text in parts:
            return text, "all"
        head, sep, rest = text.partition("/")
        if sep and head in parts:
            return head, self.on_its_own(head, rest or "all")
        return None, target

    def _reframed(self, how: str, asm: Any, part: str, selector: str, was: Any, now: Any) -> str:
        from cad_for_ai.kernel.follow import between_frames

        if (how, part) not in self._frames:
            self._frames[how, part] = between_frames(asm, part, was, now)
        return self._frames[how, part](selector)

    def on_its_own(self, part: str, selector: str) -> str:
        """A selector on a part of the assembly subject as the part itself reads it: a place or a direction in it is in
        the frame of the assembly, but the part is measured in its own."""
        return self._reframed("own", self.model, part, selector, {}, None)

    def posed(self, target: str) -> str:
        """entity() for an op that measures at the pose: a part has moved then, and a place or a direction in the target
        was written before it did."""
        if not self.is_asm or not self.pose:
            return self.entity(target)
        head, sep, rest = self.target(target).split("::", 1)[-1].partition("/")
        if not sep or head not in self.parts():
            return self.entity(target)
        return self.entity(self._reframed("posed", self.model, head, rest or "all", {}, self.pose))

    def part_arg(self, part: str) -> Any:
        """A part of the assembly subject as a model param: its source ref ("lid@v3"), else the attached model."""
        source = str(getattr(self.model.parts[part], "source", "") or "")
        return source if source else self.model.part_model(part)

    def placed(self, part: str) -> Any:
        """A part of the assembly subject exactly as it was put there: its ref by hash ("lid@3f9a..."), or the attached
        model when the workspace does not hold it. The source ref can be a name that means another version now."""
        ref = f"{part}@{self.model.parts[part].hash}"
        try:
            self.ctx.workspace.resolve(ref)
        except (AttributeError, CadError, NotImplementedError):
            return self.model.part_model(part)
        return ref

    def local(self, targets: Sequence[str]) -> tuple[Any, list[str], bool] | None:
        """(model param, selectors on it, is_part) to measure targets on one model: the subject itself, or on an
        assembly the one part every target lies in; None when the targets span several parts (or mix parts and the
        whole assembly)."""
        split = [self.split_part(t) for t in targets]
        parts = {p for p, _ in split}
        if parts == {None} or not split:
            return self.model_arg, [self.target(t) for t in targets], False
        if len(parts) == 1:
            (part,) = parts
            assert part is not None
            return self.part_arg(part), [sel for _, sel in split], True
        return None

    def part_of(self, target: str) -> str | None:
        """The assembly part a target lies in: its qualifier, a bare part name, else the subject's own part."""
        text = target.split("::", 1)[-1]
        head = text.split("/", 1)[0] if "/" in text else None
        parts = self.parts()
        if head is not None and head in parts:
            return head
        if text in parts:
            return text
        return self.part


def pinned_ref(ctx: Any, value: Any) -> str | None:
    """A model param as a ref other ops can read: workspace names pinned to name@vN; files, fixtures and r:ID refs
    as given; None for in-memory models."""
    if not isinstance(value, str):
        return None
    from cad_for_ai.core.refs import parse_model_ref

    try:
        parsed = parse_model_ref(value)
    except CadError:
        return value
    if parsed.kind == "name":
        try:
            return str(ctx.workspace.resolve(value))
        except (CadError, NotImplementedError):
            return value
    return value


def lineage_emitters(model: Any) -> list[str]:
    """The intent-emitting ops in a model's provenance lineage (W_NO_INTENTS names them)."""
    prov = getattr(model, "provenance", None)
    lineage = tuple(getattr(prov, "lineage", ()) or ())
    op = getattr(prov, "op", None)
    names = set(lineage)
    if isinstance(op, str) and op:
        names.add(op.split("@", 1)[0])
    return sorted(n for n in names if n in INTENT_EMITTERS)


def _num(params: Mapping[str, Any], key: str, default: float | None = None) -> float | None:
    value = params.get(key, default)
    if value is None:
        return None
    if isinstance(value, str):
        from cad_for_ai.core.units import convert, suffix_of

        unit = suffix_of(key)
        if unit is not None:
            return float(convert(value, unit)[0])
        return float(value)
    return float(value)


def _unchecked(plan: Plan, missing: str | None, why: str) -> Plan:
    plan.status = "unchecked"
    plan.missing = missing
    plan.why = why
    return plan


def _two_models(targets: Sequence[str]) -> str | None:
    """Why targets that name another model than this one are not checked, None for all others (see Ctx.targets)."""
    from cad_for_ai.core.refs import split_model

    if all(split_model(t)[0] is None for t in targets):
        return None
    return (
        f"the targets name another model ({', '.join(targets)}): put the parts into an assembly and name "
        "<part>/<selector>, or leave the name out for this part"
    )


def _on_one_model(plan: Plan, s: Subject, targets: Sequence[str], solid: bool = True) -> tuple[Any, list[str]] | None:
    """(model param, local selectors) of targets measured on one model; on an assembly that is the part holding
    every target. Marks the plan unchecked (and returns None) when the targets span parts, or when a solid-only
    kind would run on the whole assembly."""
    local = s.local(targets)
    if local is None:
        _unchecked(plan, None, f"{plan.intent.kind} targets lie in different parts; give each part its own intent")
        return None
    arg, selectors, is_part = local
    if solid and s.is_asm and not is_part:
        _unchecked(plan, None, f"{plan.intent.kind} is checked on a part: qualify its targets (<part>/<selector>)")
        return None
    return arg, selectors


def _plane_of(text: str) -> tuple[tuple[float, float, float], float] | None:
    """(normal, offset) of "xy", "yz", "xz" and "plane:<axis>=<number>"; None for other plane specs."""
    t = text.strip().lower()
    simple = {"xy": ((0.0, 0.0, 1.0), 0.0), "yz": ((1.0, 0.0, 0.0), 0.0), "xz": ((0.0, 1.0, 0.0), 0.0)}
    if t in simple:
        return simple[t]
    if t.startswith("plane:") and "=" in t:
        axis, _, value = t[6:].partition("=")
        normals = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}
        if axis.strip() in normals:
            try:
                return normals[axis.strip()], float(value)
            except ValueError:
                return None
    return None


def _table_rows(value: Any) -> list[dict[str, Any]]:
    """Rows of a {"cols", "rows"} table or a list of records as dicts."""
    if isinstance(value, Mapping) and "cols" in value and "rows" in value:
        cols = list(value["cols"])
        return [dict(zip(cols, row)) for row in value["rows"] if isinstance(row, (list, tuple))]
    if isinstance(value, (list, tuple)):
        return [dict(r) for r in value if isinstance(r, Mapping)]
    return []


def _compile_clearance(plan: Plan, s: Subject) -> Plan:
    p = plan.intent.params
    a, b = plan.intent.targets
    limit = _num(p, "min_gap_mm", 0.0) or 0.0
    joint = p.get("joint")
    if joint:
        if s.asm_ref is None:
            return _unchecked(plan, "asm.create", f"clearance over joint {joint} needs an assembly")
        pa, pb = s.part_of(a), s.part_of(b)
        if pa is not None and pb is not None and pa != pb:
            params: dict[str, Any] = {"asm": s.asm_ref, "joint": str(joint), "min_gap_mm": limit, "pairs": [[pa, pb]]}
            if p.get("range_deg") is not None:
                params["range_deg"] = list(p["range_deg"])
            plan.steps.append((Call("asm.sweep", params), [CheckSpec("min_gap_mm", ">=", limit, "mm")]))
            return plan
    params = {"a": s.posed(a), "b": s.posed(b)}
    _search(params, limit)
    if s.pose:
        params["pose"] = dict(s.pose)
    plan.steps.append((Call("measure.clearance", params), [CheckSpec("min_gap_mm", ">=", limit, "mm")]))
    return plan


def _search(params: dict[str, Any], limit: float) -> None:
    """measure.clearance reports gaps beyond search_mm (default 5 mm) as search_mm: search twice the limit."""
    if 2.0 * limit > _CLEARANCE_SEARCH_MM:
        params["search_mm"] = 2.0 * limit


def _compile_contact(plan: Plan, s: Subject) -> Plan:
    p = plan.intent.params
    a, b = plan.intent.targets
    limit = _num(p, "max_gap_mm", 0.01) or 0.0
    params = {"a": s.posed(a), "b": s.posed(b)}
    if s.pose:
        params["pose"] = dict(s.pose)
    checks = [
        CheckSpec("min_gap_mm", "<=", limit, "mm"),
        CheckSpec("interference_mm3", "<=", 0.0, "mm3", label="interference_mm3"),
    ]
    plan.steps.append((Call("measure.clearance", params), checks))
    return plan


def _compile_keep_out(plan: Plan, s: Subject) -> Plan:
    (region,) = plan.intent.targets
    limit = _num(plan.intent.params, "min_gap_mm", 0.0) or 0.0
    if s.asm_ref is None:
        return _unchecked(plan, "asm.create", "keep_out measures against the other parts of an assembly")
    own = s.part_of(region)
    others = [p for p in s.parts() if p != own]
    if not others:
        return _unchecked(plan, "asm.create", "keep_out needs an assembly with other parts")
    if own and not s.is_asm:  # the region of a part, in the part's own frame
        region_ref = f"{s.asm_ref}::{s._reframed('placed', s.asm, own, region, None, s.pose)}"
    else:
        region_ref = s.posed(region)
    for i, other in enumerate(others):
        params: dict[str, Any] = {"a": region_ref, "b": f"{s.asm_ref}::{other}/all"}
        _search(params, limit)
        if s.pose:
            params["pose"] = dict(s.pose)
        label = "" if i == 0 else other
        plan.steps.append((Call("measure.clearance", params), [CheckSpec("min_gap_mm", ">=", limit, "mm", label)]))
    return plan


def _compile_z_gap(plan: Plan, s: Subject) -> Plan:
    layers = int(_num(plan.intent.params, "min_layers", 2) or 2)
    found = _on_one_model(plan, s, plan.intent.targets)
    if found is None:
        return plan
    arg, (a, b) = found
    params: dict[str, Any] = {"model": arg, "between": [a, b], "z_gap_layers": layers}
    printer = plan.intent.params.get("printer")
    if printer:  # the one it was made for: another printer has other layers
        params["printer"] = str(printer)
        try:
            if s.ctx is not None:
                s.ctx.profile(params["printer"])
        except CadError as err:
            if err.code != "E_PROFILE_NOT_FOUND":
                raise
            return _unchecked(plan, None, f"{printer}, the printer it is made for, has no profile here")
    plan.steps.append((Call("check.fdm", params), [CheckSpec("z_gap_min_layers", ">=", layers, "")]))
    return plan


def _compile_stop(plan: Plan, s: Subject) -> Plan:
    """The parts block each other when the joint, turned from home, reaches at_deg, and not before: the first overlap on
    the way to a little beyond at_deg. A first touch says nothing, because a closed lid rests on its base."""
    from cad_for_ai.kernel.guards import LENGTH_MM

    p = plan.intent.params
    a, b = plan.intent.targets
    joint, at_deg = str(p.get("joint") or ""), _num(p, "at_deg")
    tol = max(_num(p, "tol_deg", 0.5) or 0.0, _SWEEP_DEG)
    if not joint or at_deg is None:
        return _unchecked(plan, "model.intent", "stop intents need joint and at_deg")
    asm = s.model if s.asm is None and s.is_asm else s.asm
    if asm is None:
        return _unchecked(plan, "asm.create", f"the stop of joint {joint} needs an assembly")
    link = next((j for j in asm.coordinate_joints() if j.name == joint), None)  # asm.sweep names an unknown one
    if link and link.kind == "prismatic":
        return _unchecked(plan, "model.intent", f"a stop is an angle, and {joint} moves in mm")
    home = link.home if link else 0.0
    side = math.copysign(1.0, at_deg - home)
    if math.isclose(at_deg, home, abs_tol=1e-9):  # the stop is the home position, so the range has to tell the side
        ends = link.range if link and link.range else (home, home)
        if ends[0] == ends[1] or home not in ends:
            why = f"the stop is the home position of {joint}, and its range does not tell on which side"
            return _unchecked(plan, "model.intent", why)
        side = -1.0 if home == ends[0] else 1.0
    end = at_deg + side * max(2.0 * tol, 1.0)
    # the solids stop the joint, not the range that it was given, which often ends at the stop
    free = asm.evolve(joints=tuple(replace(j, range=None) for j in asm.joints))
    params: dict[str, Any] = {"asm": free, "joint": joint, "range_deg": [home, end], "touch_mm": LENGTH_MM}
    params["contact_step_mm"] = _SWEEP_STEP_MM
    pa, pb = s.part_of(a), s.part_of(b)
    if pa is not None and pb is not None and pa != pb:
        params["pairs"] = [[pa, pb]]

    def at_rest(data: Mapping[str, Any]) -> bool:
        return (data.get("first_overlap_pose") or {}).get(joint) == home

    def found(env: Mapping[str, Any]) -> float | str:
        data = env.get("data") or {}
        if at_rest(data) and abs(at_deg - home) <= tol:
            return "stuck"  # at the right angle, and wrong all the same
        angle = data.get("first_overlap_deg")
        return float(angle) if _is_number(angle) else math.inf

    named = str(plan.intent.id).startswith(f"{joint}_")  # the id stands before the reason
    who = "the joint" if named else joint

    def reason(env: Mapping[str, Any]) -> str:
        data = env.get("data") or {}
        angle = data.get("first_overlap_deg")
        if angle is None:
            none = f"{'no stop' if named else f'nothing stops {joint}'} up to {end:g} deg"
            return f"{none}: {plan.intent.why}" if plan.intent.why else none
        parts = " and ".join(str(ref).partition("/")[0] for ref in data.get("first_overlap_pair") or ())
        if at_rest(data):
            shared = float(data.get("first_overlap_mm3") or 0.0)
            return f"{parts} overlap by {shared:.4g} mm3 at home ({home:g} deg), before {who} turns"
        if side * (at_deg - angle) > 0:
            return f"{parts} block {who} at {angle:.2f} deg, before the stop at {at_deg:g} deg"
        return f"{parts} block {who} only at {angle:.2f} deg, not at {at_deg:g} deg"

    plan.near_policy = "pass"  # tol_deg says how far off is still right
    plan.reason, plan.accuracy = reason, ("abs_deg",)
    check = CheckSpec("first_overlap_deg", "==", at_deg, "deg", value_fn=found, band=lambda accuracy: tol)
    plan.steps.append((Call("asm.sweep", params), [check]))
    return plan


def _compile_solid_zone(plan: Plan, s: Subject) -> Plan:
    p = plan.intent.params
    if s.gcode is None:
        return _unchecked(plan, "slice.run", "a solid_zone needs the printed toolpath (pass gcode=)")
    found = _on_one_model(plan, s, plan.intent.targets)
    if found is None:
        return plan
    arg, (region,) = found
    params: dict[str, Any] = {"toolpath": s.gcode, "model": arg, "zones": [region]}
    if p.get("reach_mm") is not None:
        params["reach_mm"] = p["reach_mm"]
    if p.get("direction") is not None:
        direction = p["direction"]
        params["load_dir"] = list(direction) if isinstance(direction, (list, tuple)) else direction
    fill = _num(p, "min_fill_ratio", 0.9) or 0.0
    along = _num(p, "min_along_ratio", 0.7) or 0.0
    checks = [CheckSpec("fill_min_ratio", ">=", fill, "ratio")]
    # A fill-only intent has no load vector to compare with the bead direction.
    # Keep an explicit directional requirement even if its evidence is unavailable.
    if p.get("direction") is not None or p.get("min_along_ratio") is not None:
        checks.append(CheckSpec("along_min_ratio", ">=", along, "ratio", label="along_min_ratio"))
    plan.steps.append((Call("gcode.coverage", params), checks))
    return plan


def _compile_no_seam(plan: Plan, s: Subject) -> Plan:
    if s.gcode is None:
        return _unchecked(plan, "slice.run", "no_seam needs the printed toolpath (pass gcode=)")
    located = _on_one_model(plan, s, plan.intent.targets)
    if located is None:
        return plan
    arg, selectors = located
    names = _face_names(s, plan.intent.targets, selectors)

    def seams_on(env: Mapping[str, Any]) -> int:
        total = 0
        for row in _table_rows((env.get("data") or {}).get("seams")):
            ref = str(row.get("ref", ""))
            if ref in names or any(ref.startswith(n + "~") for n in names):
                total += int(row.get("count") or 0)
        return total

    check = CheckSpec("seams", "<=", 0, "", value_fn=seams_on)
    plan.steps.append((Call("gcode.seams", {"toolpath": s.gcode, "model": arg}), [check]))
    return plan


def _face_names(s: Subject, targets: Sequence[str], selectors: Sequence[str]) -> set[str]:
    """The face names the targets select (part-local on assemblies: "lid/lid.wall" -> "lid.wall"), else the
    selectors themselves."""
    names: set[str] = set()
    for t, sel in zip(targets, selectors):
        found: list[str] = []
        if s.resolve_names is not None:
            try:
                found = [n.split("/", 1)[-1] for n in s.resolve_names(s.target(t))]
            except CadError:
                found = []
        names.update(found or [sel])
    return names


def _compile_min_wall(plan: Plan, s: Subject) -> Plan:
    limit = _num(plan.intent.params, "min_mm")
    if limit is None:
        return _unchecked(plan, "model.intent", "min_wall intents need min_mm")
    found = _on_one_model(plan, s, plan.intent.targets)
    if found is None:
        return plan
    arg, (region,) = found
    params: dict[str, Any] = {"model": arg, "limit_mm": limit}
    if region != "all":
        params["region"] = region
    plan.steps.append((Call("measure.thickness", params), [CheckSpec("min_mm", ">=", limit, "mm")]))
    return plan


def _compile_fit(plan: Plan, s: Subject) -> Plan:
    hole, shaft = plan.intent.targets
    fit = str(plan.intent.params.get("fit") or "H7/g6")
    params = {"hole": s.entity(hole), "shaft": s.entity(shaft), "fit": fit}
    checks = [CheckSpec("hole_ok", "==", True), CheckSpec("shaft_ok", "==", True, label="shaft_ok")]
    plan.steps.append((Call("fit.check", params), checks))
    return plan


def _compile_symmetry(plan: Plan, s: Subject) -> Plan:
    p = plan.intent.params
    tol = _num(p, "tol_mm", 0.01) or 0.01
    plane_text = p.get("plane")
    wanted = None
    if isinstance(plane_text, str):
        wanted = _plane_of(plane_text)
        if wanted is None and s.resolve_plane is not None:
            try:
                wanted = s.resolve_plane(plane_text)
            except CadError:
                wanted = None
        if wanted is None:
            return _unchecked(plan, None, f"plane {plane_text!r} cannot be resolved (use xy, yz, xz or plane:x=..)")

    def score(env: Mapping[str, Any]) -> float:
        rows = _table_rows((env.get("data") or {}).get("planes"))
        if wanted is None:
            return 0.0 if rows else math.inf
        (nx, ny, nz), offset = wanted
        best = math.inf
        for row in rows:
            normal = row.get("normal")
            if not isinstance(normal, (list, tuple)) or len(normal) != 3:
                continue
            length = math.sqrt(sum(float(c) ** 2 for c in normal)) or 1.0
            dot = (float(normal[0]) * nx + float(normal[1]) * ny + float(normal[2]) * nz) / length
            if abs(abs(dot) - 1.0) > 1e-6:
                continue
            off = float(row.get("offset_mm") or 0.0) * (1.0 if dot > 0 else -1.0)
            if abs(off - offset) > max(tol, 1e-6):
                continue
            best = min(best, float(row.get("score_mm") or 0.0))
        return best

    found = _on_one_model(plan, s, plan.intent.targets)
    if found is None:
        return plan
    # measure.symmetry lists planes scoring within its tol_mm and states that tol (plus twice the tessellation
    # chord) as its accuracy: ask for 2 x tol, so a failing plane is listed with its score, and judge with the
    # chord part of that accuracy (at least tol / 10) as the near band, never with the limit itself.
    listed = 2.0 * tol

    def band(accuracy: Mapping[str, Any]) -> float:
        reported = accuracy.get("abs_mm")
        chord = float(reported) - listed if _is_number(reported) else 0.0
        return max(chord, tol / 10.0)

    check = CheckSpec("score_mm", "<=", tol, "mm", value_fn=score, band=band)
    plan.steps.append((Call("measure.symmetry", {"model": found[0], "tol_mm": listed}), [check]))
    return plan


def _compile_max_mass(plan: Plan, s: Subject) -> Plan:
    p = plan.intent.params
    limit = _num(p, "max_g")
    if limit is None:
        return _unchecked(plan, "model.intent", "max_mass intents need max_g")
    found = _on_one_model(plan, s, plan.intent.targets, solid=False)  # measure.mass takes whole assemblies too
    if found is None:
        return plan
    params: dict[str, Any] = {"model": found[0]}
    if p.get("material"):
        params["material"] = str(p["material"])
    plan.steps.append((Call("measure.mass", params), [CheckSpec("mass_g", "<=", limit, "g")]))
    return plan


def _compile_bed_face(plan: Plan, s: Subject) -> Plan:
    found = _on_one_model(plan, s, plan.intent.targets)
    if found is None:
        return plan
    arg, (face,) = found

    def failing(env: Mapping[str, Any]) -> int:
        checks = env.get("checks") or []
        return sum(1 for c in checks if isinstance(c, Mapping) and c.get("status") == "fail")

    plan.steps.append((Call("model.align", {"model": arg, "face": face, "to": "bed"}), []))
    plan.steps.append(
        (Call("check.fdm", {"model": "$prev.out"}), [CheckSpec("failing_checks", "<=", 0, "", value_fn=failing)])
    )
    return plan


def _compile_dimension(plan: Plan, s: Subject) -> Plan:
    p = plan.intent.params
    targets = plan.intent.targets
    nominal = _num(p, "nominal_mm")
    plus = _num(p, "plus_mm", 0.0) or 0.0
    minus = _num(p, "minus_mm", 0.0) or 0.0
    if len(targets) >= 2:
        call = Call("measure.distance", {"a": s.entity(targets[0]), "b": s.entity(targets[1])})
        metric = "distance_mm"
    else:
        call = Call("measure.radius", {"entity": s.entity(targets[0])})
        metric = "diameter_mm" if str(p.get("measure") or "diameter") == "diameter" else "radius_mm"
    checks: list[CheckSpec] = []
    if nominal is not None:
        checks.append(CheckSpec(metric, ">=", nominal - abs(minus), "mm"))
        checks.append(CheckSpec(metric, "<=", nominal + abs(plus), "mm", label="max"))
    else:  # no nominal stored (model.intent measures it when it can): report the value, compare nothing
        checks.append(CheckSpec(metric, "", None, "mm", measure_only=True))
    plan.steps.append((call, checks))
    return plan


def _compile_envelope(plan: Plan, s: Subject) -> Plan:
    limits = plan.intent.params.get("max_size_mm")
    if not isinstance(limits, (list, tuple)) or len(limits) != 3:
        return _unchecked(plan, "model.intent", "envelope intents need max_size_mm [x, y, z]")
    checks: list[CheckSpec] = []
    for i, axis in enumerate("xyz"):
        if limits[i] is None:
            continue

        def size(env: Mapping[str, Any], i: int = i) -> float:
            value = (env.get("data") or {}).get("size_mm")
            return float(value[i]) if isinstance(value, (list, tuple)) and len(value) == 3 else math.inf

        label = "" if not checks else f"size_{axis}_mm"
        checks.append(CheckSpec(f"size_{axis}_mm", "<=", float(limits[i]), "mm", label=label, value_fn=size))
    found = _on_one_model(plan, s, plan.intent.targets, solid=False)  # measure.bbox takes any model
    if found is None:
        return plan
    plan.steps.append((Call("measure.bbox", {"model": found[0]}), checks))
    return plan


def _compile_min_radius(plan: Plan, s: Subject) -> Plan:
    (region,) = plan.intent.targets
    limit = _num(plan.intent.params, "min_mm")
    if limit is None:
        return _unchecked(plan, "model.intent", "min_radius intents need min_mm")

    def radius(env: Mapping[str, Any]) -> float:
        value = (env.get("data") or {}).get("min_concave_radius_mm")
        return float(value) if _is_number(value) else math.inf

    check = CheckSpec("min_concave_radius_mm", ">=", limit, "mm", value_fn=radius)
    plan.steps.append((Call("measure.curvature", {"target": s.entity(region)}), [check]))
    return plan


def _compile_draft(plan: Plan, s: Subject) -> Plan:
    p = plan.intent.params
    limit = _num(p, "min_deg", 1.0) or 0.0
    located = _on_one_model(plan, s, plan.intent.targets)
    if located is None:
        return plan
    arg, selectors = located
    names = _face_names(s, plan.intent.targets, selectors)

    def draft(env: Mapping[str, Any]) -> float:
        data = env.get("data") or {}
        values = [
            float(r["min_deg"])
            for r in _table_rows(data.get("faces"))
            if str(r.get("ref", "")) in names and _is_number(r.get("min_deg"))
        ]
        if values:
            return min(values)
        fallback = data.get("min_draft_deg")
        return float(fallback) if _is_number(fallback) else -math.inf

    params: dict[str, Any] = {"model": arg, "min_draft_deg": limit}
    if p.get("pull") is not None:
        pull = p["pull"]
        params["pull"] = list(pull) if isinstance(pull, (list, tuple)) else pull
    check = CheckSpec("min_draft_deg", ">=", limit, "deg", value_fn=draft)
    plan.steps.append((Call("measure.draft", params), [check]))
    return plan


def _compile_assert(plan: Plan, s: Subject) -> Plan:
    from cad_for_ai.kernel.intents import map_call, qualifiers

    p = plan.intent.params
    op = p.get("op")
    if not isinstance(op, str) or not op:
        return _unchecked(plan, "model.intent", "assert intents need op")
    params, arg = dict(p.get("with") or {}), s.model_arg
    part = None
    if plan.intent.targets:  # it came into the assembly with a part, and speaks of that one, in the part's own frame
        if _on_one_model(plan, s, plan.intent.targets) is None:
            return plan
        part = s.split_part(plan.intent.targets[0])[0]
        arg = arg if part is None else s.placed(part)

    def local(what: str, _: str, value: Any) -> Any:
        """The model itself, or a selector with the part in front as the part itself reads it."""
        if what == "model":
            return arg if value == "(all)" else value
        head, slash, rest = value.partition("/") if what in ("entity", "text") else ("", "", "")
        return s.on_its_own(head, rest) if slash and head == part else value

    def named(what: str, _: str, value: Any) -> Any:
        if what != "entity":
            return local(what, _, value)
        return s.entity(value) if part is None or not isinstance(arg, str) else f"{arg}::{local(what, _, value)}"

    if _takes(op, "model"):
        if params.get("model") is None:
            params = {**map_call(op, params, local), "model": arg}
    elif _takes(op, "asm"):
        if s.asm_ref is not None:
            params.setdefault("asm", s.asm_ref)
    else:  # its selectors have to name the model themselves
        params = map_call(op, params, named, qualifiers(s.model))
    exprs = p.get("assert") or []
    if isinstance(exprs, str):
        exprs = [exprs]
    plan.sev = "warn" if str(p.get("sev") or "fail") == "warn" else "fail"
    checks = [CheckSpec(str(e), "", None, label="" if i == 0 else str(i), assertion=True) for i, e in enumerate(exprs)]
    plan.steps.append((Call(op, params), checks))
    return plan


def _takes(op: str, param: str) -> bool:
    """True when the registered op declares `param` (unknown ops: False)."""
    try:
        from cad_for_ai.core.registry import active

        spec = active().get(op)
    except CadError:
        return False
    props = (spec.params_schema or {}).get("properties") or {}
    return param in props


_BUILTIN: Mapping[str, Callable[[Plan, Subject], Plan]] = {
    "clearance": _compile_clearance,
    "contact": _compile_contact,
    "keep_out": _compile_keep_out,
    "z_gap_layers": _compile_z_gap,
    "stop": _compile_stop,
    "solid_zone": _compile_solid_zone,
    "no_seam": _compile_no_seam,
    "min_wall": _compile_min_wall,
    "fit": _compile_fit,
    "symmetry": _compile_symmetry,
    "max_mass": _compile_max_mass,
    "bed_face": _compile_bed_face,
    "dimension": _compile_dimension,
    "envelope": _compile_envelope,
    "min_radius": _compile_min_radius,
    "draft": _compile_draft,
    "assert": _compile_assert,
}
FE_KINDS = ("load", "fixture", "max_deflection")


def _case(intent: Any) -> str:
    case = intent.params.get("case")
    return str(case) if case not in (None, "") else ""


def _fixture_dofs(intent: Any) -> str:
    """The DOFs a fixture intent holds, letters sorted ("xyz" when it names none, or names all three): a roller
    holds "z" only, and fe.voxel_static takes it as {"at": ref, "dofs": "z"}."""
    text = str(intent.params.get("dofs") or "xyz").strip().lower() or "xyz"
    letters = "".join(sorted(set(text)))
    return "xyz" if letters == "xyz" else text  # anything else goes as written (fe.voxel_static reports bad letters)


def _compile_fe(plans: list[Plan], s: Subject) -> None:
    """One fe.voxel_static call per load case: fixtures from the fixture intents of the case (case-less fixtures
    belong to every case) with the DOFs each holds, loads from its load intents; load intents pass at
    safety_factor >= 1, max_deflection intents at max_disp_mm <= max_mm."""
    fixtures = [p for p in plans if p.intent.kind == "fixture"]
    loads = [p for p in plans if p.intent.kind == "load"]
    deflections = [p for p in plans if p.intent.kind == "max_deflection"]
    for p in fixtures:
        p.status = "input"
        p.why = "a support of the finite-element load cases"
    cases = sorted({_case(p.intent) for p in loads + deflections})
    for case in cases:
        case_loads = [p for p in loads if _case(p.intent) == case]
        case_defl = [p for p in deflections if _case(p.intent) == case]
        members = case_loads + case_defl
        if not s.run_fe:
            for p in members:
                _unchecked(p, "fe.voxel_static", "no FE evidence: pass run_fe=true")
            continue
        holding = [p for p in fixtures if _case(p.intent) in ("", case)]
        supports = [t for p in holding for t in p.intent.targets]
        support_dofs = [_fixture_dofs(p.intent) for p in holding for _ in p.intent.targets]
        if not supports:
            for p in members:
                _unchecked(p, "model.intent", "no fixture intent holds the part for the load case")
            continue
        if not case_loads:
            for p in members:
                _unchecked(p, "model.intent", "no load intent in this load case")
            continue
        load_targets = [t for p in case_loads for t in p.intent.targets]
        if (why := _two_models([*supports, *load_targets])) is not None:
            for p in members:
                _unchecked(p, "asm.create", why)
            continue
        try:
            local = s.local([*supports, *load_targets])
        except CadError as err:
            for p in members:
                _unchecked(p, None, f"{err.code}: {err.msg}")
            continue
        if local is None or (s.is_asm and not local[2]):
            why = "the load case spans several parts" if local is None else "qualify the targets (<part>/<selector>)"
            for p in members:
                _unchecked(p, None, f"{why}: fe.voxel_static solves one part")
            continue
        arg, selectors, _ = local
        fixed, at_sel = selectors[: len(supports)], iter(selectors[len(supports) :])
        load_list: list[dict[str, Any]] = []
        loaded: list[Plan] = []
        for p in case_loads:
            at = "+".join(next(at_sel) for _ in p.intent.targets)
            if p.intent.params.get("force_n") is not None:
                load_list.append({"at": at, "force_n": list(p.intent.params["force_n"])})
                loaded.append(p)
            elif p.intent.params.get("pressure_mpa") is not None:
                load_list.append({"at": at, "pressure_mpa": _num(p.intent.params, "pressure_mpa")})
                loaded.append(p)
            else:
                _unchecked(p, "model.intent", "load intents need force_n or pressure_mpa")
        if not loaded:
            for p in case_defl:
                _unchecked(p, "model.intent", "no load intent with force_n or pressure_mpa in this load case")
            continue
        params: dict[str, Any] = {
            "model": arg,
            "fixtures": [sel if dofs == "xyz" else {"at": sel, "dofs": dofs} for sel, dofs in zip(fixed, support_dofs)],
            "loads": load_list,
            "from_intents": False,
        }
        if s.gcode is not None:
            params["mode"] = "printed"
            params["toolpath"] = s.gcode
        call = Call("fe.voxel_static", params)
        for p in loaded:
            p.steps.append((call, [CheckSpec("safety_factor", ">=", 1.0, "")]))
        for p in case_defl:
            limit = _num(p.intent.params, "max_mm")
            if limit is None:
                _unchecked(p, "model.intent", "max_deflection intents need max_mm")
                continue
            p.steps.append((call, [CheckSpec("max_disp_mm", "<=", limit, "mm")]))


def compile_intents(intents: Sequence[Any], subject: Subject) -> list[Plan]:
    """One Plan per intent (section 4.10.1 table; plugin kinds through their compile function)."""
    from cad_for_ai.kernel.model import intent_kind

    plans: list[Plan] = []
    for intent in intents:
        targets = intent.selectors if subject.ctx is None else subject.ctx.targets(intent, subject.model)
        if targets != intent.targets:
            intent = replace(intent, targets=targets)
        try:
            info = intent_kind(intent.kind)
            default_policy = info.near_policy
        except CadError:
            info = None
            default_policy = "warn"
        plan = Plan(intent=intent, near_policy=str(intent.near_policy or default_policy))
        plans.append(plan)
        if info is None:
            _unchecked(plan, None, f"intent kind {intent.kind!r} is not registered (load its plugin)")
            continue
        if intent.kind in FE_KINDS:
            continue
        if (why := _two_models(intent.targets)) is not None:
            _unchecked(plan, "asm.create", why)
            continue
        compiler = _BUILTIN.get(intent.kind)
        try:
            if compiler is not None:
                compiler(plan, subject)
            elif info.compile is not None:
                _plugin_plan(plan, info.compile, subject)
            else:
                _unchecked(plan, None, f"intent kind {intent.kind!r} has no compile function")
        except CadError as err:
            _unchecked(plan, None, f"{err.code}: {err.msg}")
    _compile_fe([p for p in plans if p.intent.kind in FE_KINDS and p.status == "check"], subject)
    return plans


def _plugin_plan(plan: Plan, compile_fn: Callable[..., Any], s: Subject) -> None:
    calls = compile_fn(plan.intent, s.model, s.ctx)
    for i, call in enumerate(calls or ()):
        if not isinstance(call, Mapping) or not isinstance(call.get("op"), str):
            raise CadError(
                "E_INTERNAL",
                f"the compile function of intent kind {plan.intent.kind!r} returned a malformed call",
                "return [{'op': ..., 'with': {...}, 'checks': {metric: (cmp, limit)}}]",
            )
        from cad_for_ai.core.units import suffix_of

        specs: list[CheckSpec] = []
        for j, (metric, rule) in enumerate(dict(call.get("checks") or {}).items()):
            cmp, limit = rule[0], rule[1]
            label = "" if i == 0 and j == 0 else str(metric)
            specs.append(CheckSpec(str(metric), str(cmp), limit, suffix_of(str(metric)) or "", label))
        plan.steps.append((Call(str(call["op"]), dict(call.get("with") or {})), specs))


# ---------------------------------------------------------------------------------------------------------------
# running plans


@dataclass
class IntentRow:
    """The outcome of one intent: status, the primary value and limit, the op used (or missing), its checks."""

    intent: Any
    status: str
    value: Any = None
    limit: Any = None
    op: str | None = None
    why: str = ""
    checks: list[Check] = field(default_factory=list)
    accuracy: dict[str, Any] = field(default_factory=dict)
    method: str | None = None  # the method of the result judged

    def row(self) -> list[Any]:
        """[intent, kind, status, value, limit, op] (the intents table of check.intent)."""
        return [self.intent.id, self.intent.kind, self.status, _plain(self.value), _plain(self.limit), self.op]


class _Calls:
    """Runs each distinct call once (threads may ask for the same FE call at the same time)."""

    def __init__(self, call: Callable[[str, dict[str, Any]], Any]) -> None:
        self.call = call
        self.lock = threading.Lock()
        self.done: dict[str, tuple[Any, CadError | None]] = {}
        self.events: dict[str, threading.Event] = {}

    def run(self, call: Call, params: dict[str, Any]) -> Any:
        key = Call(call.op, params).key()
        with self.lock:
            if key in self.done:
                result, err = self.done[key]
                if err is not None:
                    raise err
                return result
            event = self.events.get(key)
            owner = event is None
            if owner:
                event = threading.Event()
                self.events[key] = event
        if not owner:
            assert event is not None
            event.wait()
            with self.lock:
                result, err = self.done[key]
            if err is not None:
                raise err
            return result
        assert event is not None
        try:
            result = self.call(call.op, params)
        except CadError as err:
            with self.lock:
                self.done[key] = (None, err)
            event.set()
            raise
        except BaseException as exc:
            with self.lock:
                self.done[key] = (
                    None,
                    CadError("E_INTERNAL", f"{call.op}: {type(exc).__name__}: {exc}"[:200], "report it with the log"),
                )
            event.set()
            raise
        with self.lock:
            self.done[key] = (result, None)
        event.set()
        return result


def _resolve_prev(value: Any, prev: Any) -> Any:
    if isinstance(value, str) and value == "$prev.out":
        models = getattr(prev, "models", {}) or {}
        out = models.get("out") if hasattr(models, "get") else None
        if out is None:
            raise CadError("E_INTERNAL", "the previous call of the intent produced no model", "report it")
        return out
    if isinstance(value, list):
        return [_resolve_prev(v, prev) for v in value]
    if isinstance(value, dict):
        return {k: _resolve_prev(v, prev) for k, v in value.items()}
    return value


def _evaluate_spec(spec: CheckSpec, env: Mapping[str, Any], accuracy: Mapping[str, Any], plan: Plan) -> tuple[Any, str]:
    if spec.value_fn is not None:
        return spec.value_fn(env), ""
    data = env.get("data") or {}
    if spec.metric in data:
        return data[spec.metric], ""
    try:
        return evaluate(compile_expr(spec.metric), env, spec.unit or None), ""
    except CadError as err:
        return None, err.msg


def resolve_plans(plans: Sequence[Plan]) -> None:
    """Look every planned op up once, serially, before the plans run in parallel (the first lookup imports the op's
    module, and parallel first lookups race in the core registry: core issue fix-pipeline/FP-1). A plan whose op
    cannot run here (MISSING_CODES) becomes unchecked, naming that op."""
    from cad_for_ai.core.registry import active

    found: dict[str, str | None] = {}
    for plan in plans:
        if plan.status != "check":
            continue
        for call_spec, _ in plan.steps:
            op = call_spec.op
            if op not in found:
                try:
                    active().get(op)
                    found[op] = None
                except CadError as err:  # other codes surface when the op is called
                    found[op] = err.code if err.code in MISSING_CODES else None
            if found[op] is not None:
                _unchecked(plan, op, f"{op} is not available here ({found[op]})")
                break


def run_plans(
    plans: Sequence[Plan],
    call: Callable[[str, dict[str, Any]], Any],
    *,
    mapper: Callable[[Callable[[Plan], IntentRow], Sequence[Plan]], list[IntentRow]] | None = None,
) -> list[IntentRow]:
    """Run every plan (its calls in order; identical calls once) and judge its checks; `call(op, params)` returns a
    Result or raises CadError; `mapper(fn, plans)` runs plans in parallel (ctx.map), default in order. An op that
    cannot run here leaves the intent unchecked (naming the op); any other op error, and a check on a metric the op did
    not return, is status error with a failing check and the reason. The row's value and limit are those of its worst
    check."""
    calls = _Calls(call)

    def one(plan: Plan) -> IntentRow:
        if plan.status == "input":
            return IntentRow(plan.intent, "input", why=plan.why)
        if plan.status == "unchecked" or not plan.steps:
            return IntentRow(plan.intent, "unchecked", op=plan.missing, why=plan.why or "nothing to check")
        prev: Any = None
        checks: list[Check] = []
        unread: Outcome | None = None  # the first check that could not be judged
        measured: tuple[Any, str] | None = None
        accuracy: dict[str, Any] = {}
        method: str | None = None
        used = plan.steps[-1][0].op
        for call_spec, specs in plan.steps:
            params = _resolve_prev(call_spec.params, prev)
            try:
                result = calls.run(call_spec, params)
            except CadError as err:
                if err.code in MISSING_CODES:
                    why = f"{call_spec.op} is not available here ({err.code})"
                    return IntentRow(plan.intent, "unchecked", op=call_spec.op, why=why)
                check = Check(
                    id=_check_id(plan, ""),
                    value=err.code,
                    limit="ok",
                    cmp="==",
                    sev="fail",
                    why=shortened(f"{call_spec.op}: {err.msg}", _REASON_CHARS),
                )
                check.status, check.margin = "fail", None
                why = shortened(err.msg, _REASON_CHARS)
                return IntentRow(plan.intent, "error", err.code, None, call_spec.op, why, [check])
            prev = result
            env = result_env(result)
            accuracy = dict(getattr(result, "accuracy", {}) or {})
            if plan.accuracy is not None:
                accuracy = {key: accuracy[key] for key in plan.accuracy if key in accuracy}
            method = getattr(result, "method", None) or method
            asked = [spec.metric for spec in specs if spec.assertion]
            judged = iter(judge(asked, result, accuracy=accuracy, near_policy=plan.near_policy, sev=plan.sev)[0])
            for spec in specs:
                if spec.measure_only:
                    value, error = _evaluate_spec(spec, env, accuracy, plan)
                    measured = (None if error else value, spec.unit)
                    continue
                out = next(judged) if spec.assertion else _compared(spec, plan, env, accuracy)
                checks.append(_check(spec, plan, out, accuracy))
                unread = unread or (out if out.error else None)
        if not checks:
            if measured is None:  # nothing to compare (an assert intent without expressions): never a pass
                why = f"{plan.intent.kind} intent has nothing to compare"
                return IntentRow(plan.intent, "unchecked", op="model.intent", why=why)
            return IntentRow(plan.intent, "measured", measured[0], None, used, "", [], accuracy, method=method)
        if unread:
            code, why = unread.shown()[0], shortened(str(unread.error), _REASON_CHARS)
            return IntentRow(plan.intent, "error", code, None, used, why, checks, accuracy, method=method)
        worst = min(checks, key=lambda c: STATUS_ORDER.get(str(c.status), 99))
        status = str(worst.status)
        why = ""
        if plan.reason is not None and status != "pass":
            worst.why = why = shortened(plan.reason(env), _REASON_CHARS)
        return IntentRow(plan.intent, status, worst.value, worst.limit, used, why, checks, accuracy, method=method)

    plans = list(plans)
    if mapper is None:
        return [one(p) for p in plans]
    return mapper(one, plans)


def _compared(spec: CheckSpec, plan: Plan, env: Mapping[str, Any], accuracy: Mapping[str, Any]) -> Outcome:
    """What a check that is no assertion compares."""
    value, error = _evaluate_spec(spec, env, accuracy, plan)
    return Outcome(spec.metric, "", False, value, spec.limit, spec.cmp, spec.unit, error=error or None)


def _check(spec: CheckSpec, plan: Plan, out: Outcome, accuracy: Mapping[str, Any]) -> Check:
    """The Check of one CheckSpec, its status and margin set by the rule of 4.6. One that could not be judged fails
    whatever the intent's sev, so the runtime derives the same status, and holds the error code instead of a value."""
    value, limit, cmp, unit = out.value, out.limit, out.cmp or "==", out.unit
    numbers = out.cmp is not None and _is_number(value) and _is_number(limit)
    if out.error or (spec.assertion and not numbers):
        (value, limit), cmp, unit = out.shown(), "==", ""
    check = Check(
        id=_check_id(plan, spec.label),
        value=_check_value(value),
        limit=_check_value(limit),
        cmp=cmp,  # type: ignore[arg-type]
        unit=unit,
        sev=plan.sev,  # type: ignore[arg-type]
        near_policy=plan.near_policy,  # type: ignore[arg-type]
        why=plan.intent.why or None,
    )
    if spec.band is not None:
        check.tol = float(spec.band(accuracy))
    else:
        check.tol = check_tol(check, dict(accuracy)) if check.unit else None
    if out.error:
        check.sev, check.tol = "fail", None
        check.status, check.margin = "fail", None
        check.why = shortened(str(out.error), _REASON_CHARS)
    else:
        check.status, check.margin = check_status(check, dict(accuracy))  # type: ignore[assignment]
    return check


def _check_value(value: Any) -> Any:
    if value is None:
        return "none"
    if isinstance(value, (list, tuple, dict)):
        return json.dumps(_plain(value), separators=(",", ":"))[:80]
    return value


def _check_id(plan: Plan, label: str) -> str:
    base = f"intent.{plan.intent.id}"
    return f"{base}.{label}" if label else base
