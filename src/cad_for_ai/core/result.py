"""Result, Check, Finding and verdicts (section 4.6), and the Envelope that call() returns (section 4.1).

Check status is normative (4.6): margin = limit - value for "<=" "<", value - limit for ">=" ">", -|value - limit|
for "==" on numbers, null for "!=", booleans and strings; a value equal to its limit passes "<=", ">=", "=="; status
is "near" when tol > 0 and |margin| <= tol ("fail" instead when near_policy is "fail" and margin < 0, "pass" when it
is "pass"), else check.sev when violated, else "pass". The runtime sets `status`, `margin`, the verdict and a generated
summary.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from cad_for_ai.core.errors import ErrorInfo
from cad_for_ai.core.types import Detail, Vec3

if TYPE_CHECKING:
    from cad_for_ai.kernel.model import Model

__all__ = [
    "SEV_ORDER",
    "VERDICT_ORDER",
    "Check",
    "Envelope",
    "Finding",
    "Result",
    "Verdict",
    "apply_status",
    "check_status",
    "check_tol",
    "derive_verdict",
    "expected_verdict",
    "sort_findings",
]

Verdict = Literal["pass", "warn", "fail", "incomplete"]
VERDICT_ORDER: Mapping[str | None, int] = {None: 0, "pass": 1, "warn": 2, "incomplete": 3, "fail": 4}
SEV_ORDER: Mapping[str, int] = {"fail": 0, "warn": 1, "info": 2}


@dataclass
class Check:
    """One checked metric: id "<domain>.<metric key>" (2.5 rule 7), e.g. "fdm.islands", "fdm.overhang_mm2".

    tol None takes the op's accuracy for `unit` (abs_mm for mm, abs_deg for deg, abs_<unit> otherwise), else 0;
    counts, booleans, strings and exact metrics have tol 0. `status` and `margin` are set by the runtime.
    """

    id: str
    value: float | int | bool | str
    limit: float | int | bool | str | None
    cmp: Literal["<=", "<", ">=", ">", "==", "!="] = "<="
    unit: str = ""  # unit symbol, "" for counts, booleans and strings
    sev: Literal["fail", "warn"] = "fail"  # status when violated beyond the tolerance
    tol: float | None = None  # accuracy band; None -> the op's accuracy for `unit`
    # "fail": a near result on the failing side fails; "pass": tol is how far off the limit is still met
    near_policy: Literal["warn", "fail", "pass"] = "warn"
    at: Vec3 | None = None
    ref: str | None = None
    why: str | None = None
    status: Literal["pass", "near", "warn", "fail"] | None = None  # set by the runtime
    margin: float | None = None  # set by the runtime; >= 0 on the passing side


@dataclass
class Finding:
    """A clustered problem place: registered code, severity, worst spot (model frame, mm), stable ref and a hint.

    Findings are clustered in space (merge radius 2 mm), sorted fail > warn > info, then by size descending.
    """

    code: str  # registered finding code, "FDM_ISLAND"
    sev: Literal["fail", "warn", "info"]
    at: Vec3 | None = None  # worst spot, model frame, mm
    extent: tuple[float, float, float, float, float, float] | None = None  # cluster bbox
    count: int = 1  # occurrences merged into this cluster
    size: float | None = None  # in the unit the code declares (area, volume, length, count)
    value: float | None = None
    limit: float | None = None
    unit: str | None = None
    z_mm: tuple[float, float] | None = None
    ref: str | None = None  # stable name or tag at `at` (4.9 syntax, model-relative)
    hint: str | None = None  # <= 100 chars, actionable
    fix: Mapping[str, Any] | None = None  # {"param": "gap_mm", "value": 0.4} or {"op": "model.intent", "with": {...}}


@dataclass
class Result:
    """What an op returns (or a mapping of metrics, wrapped as Result(data=...)); `raw` is never serialised."""

    data: dict[str, Any] = field(default_factory=dict)  # metrics; keys from spec.returns
    checks: list[Check] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    verdict: Verdict | None = None  # to lower it (warn, incomplete, fail); a pass comes from the checks alone
    models: dict[str, Model | str] = field(default_factory=dict)  # role -> Model (saved by the runtime) or ref
    files: dict[str, str] = field(default_factory=dict)  # role -> workspace-relative path
    method: str | None = None  # exact_brep exact_mesh tess voxel sampled analytic toolpath estimate
    accuracy: dict[str, float] = field(default_factory=dict)  # abs_mm abs_deg rel voxel_mm stress_rel, or metric names
    summary: str | None = None  # <= 160 ASCII chars; generated when None
    raw: dict[str, Any] = field(default_factory=dict)  # arrays, full precision; never serialised
    note: str | None = None  # a short remark behind the summary, also behind the generated one: ASCII, <= 90 chars


# ---------------------------------------------------------------------------------------------------------------
# the normative status rule (4.6)


def _is_number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def check_tol(check: Check, accuracy: Mapping[str, float] | None = None) -> float:
    """The tolerance band of a check: check.tol when given; else the op's accuracy entry for the check's metric
    name or unit (abs_mm for mm, abs_deg for deg, abs_<unit> otherwise); else 0. Counts, booleans, strings and
    unitless checks have tol 0."""
    if check.tol is not None:
        return float(check.tol)
    if not check.unit or not accuracy:
        return 0.0
    metric = check.id.split(".", 1)[1] if "." in check.id else check.id
    for key in (metric, f"abs_{check.unit}"):
        value = accuracy.get(key)
        if _is_number(value) and math.isfinite(value) and value > 0:
            return float(value)
    return 0.0


def _compare(value: Any, cmp: str, limit: Any) -> bool:
    if cmp == "<=":
        return bool(value <= limit)
    if cmp == "<":
        return bool(value < limit)
    if cmp == ">=":
        return bool(value >= limit)
    if cmp == ">":
        return bool(value > limit)
    if cmp == "==":
        return bool(value == limit)
    if cmp == "!=":
        return bool(value != limit)
    raise ValueError(f"unknown comparison {cmp!r}")


def check_status(check: Check, accuracy: Mapping[str, float] | None = None) -> tuple[str, float | None]:
    """(status, margin) of a check by the normative rule of section 4.6."""
    value, limit, cmp = check.value, check.limit, check.cmp
    if limit is None:
        return "pass", None
    margin: float | None = None
    numeric = _is_number(value) and _is_number(limit)
    if numeric:
        if cmp in ("<=", "<"):
            margin = float(limit) - float(value)
        elif cmp in (">=", ">"):
            margin = float(value) - float(limit)
        elif cmp == "==":
            margin = -abs(float(value) - float(limit))
        if margin is not None and not math.isfinite(margin):
            margin = None
        if margin is not None and margin == 0:
            margin = 0.0
    try:
        violated = not _compare(value, cmp, limit)
    except TypeError:
        violated = True
    tol = check_tol(check, accuracy) if numeric else 0.0
    if tol > 0 and margin is not None and abs(margin) <= tol:
        if check.near_policy == "fail" and margin < 0:
            return "fail", margin
        return ("pass" if check.near_policy == "pass" else "near"), margin
    if violated:
        return check.sev, margin
    return "pass", margin


def apply_status(check: Check, accuracy: Mapping[str, float] | None = None) -> Check:
    """Set check.status and check.margin by the normative rule; returns the same check."""
    check.status, check.margin = check_status(check, accuracy)  # type: ignore[assignment]
    return check


def derive_verdict(
    checks: Sequence[Check], findings: Sequence[Finding], op_verdict: str | None = None
) -> Verdict | None:
    """The runtime rule: any check or finding `fail` -> fail; else incomplete if the op set it; else any warn/near
    check or warn finding -> warn; else pass if a check compared a value with a limit; else None. An op verdict worse
    than the derived one (warn, fail) is kept. A pass is never taken from the op: without an evaluated check nobody
    can tell what was judged."""
    statuses = [c.status for c in checks]
    sevs = [f.sev for f in findings]
    if "fail" in statuses or "fail" in sevs or op_verdict == "fail":
        derived: str | None = "fail"
    elif op_verdict == "incomplete":
        derived = "incomplete"
    elif "warn" in statuses or "near" in statuses or "warn" in sevs or op_verdict == "warn":
        derived = "warn"
    elif any(c.limit is not None for c in checks):
        derived = "pass"
    else:
        derived = None
    return derived  # type: ignore[return-value]


def expected_verdict(
    checks: Sequence[Check],
    findings: Sequence[Finding] = (),
    op_verdict: str | None = None,
    accuracy: Mapping[str, float] | None = None,
) -> Verdict | None:
    """The verdict the runtime will derive for a result, for an op that writes it into its own summary line."""
    for check in checks:
        apply_status(check, accuracy)
    return derive_verdict(checks, findings, op_verdict)


def sort_findings(findings: Sequence[Finding]) -> list[Finding]:
    """fail > warn > info, then size descending (findings without a size last), stable otherwise."""
    return sorted(
        findings,
        key=lambda f: (SEV_ORDER.get(f.sev, 3), 0 if f.size is not None else 1, -(f.size or 0.0)),
    )


# ---------------------------------------------------------------------------------------------------------------
# the envelope


@dataclass
class Envelope:
    """What call() returns: the rounded view of one op run; str(env) is the compact JSON of section 4.7.

    ok=False envelopes carry `error`; `result` is the full-precision Result incl. Result.raw (Python only). The
    stored full-precision envelope (`full`, the content of results/<fs id>.json) is what to_json renders.
    """

    ok: bool
    op: str
    id: str
    summary: str = ""
    verdict: str | None = None
    data: dict[str, Any] = field(default_factory=dict)
    checks: list[Check] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    models: dict[str, str] = field(default_factory=dict)
    files: dict[str, str] = field(default_factory=dict)
    warn: list[dict[str, Any]] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)
    error: ErrorInfo | None = None
    result: Result | None = None
    full: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)
    render_options: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    def model(self, role: str = "out") -> Model:
        """The produced model of `role`: the in-memory Model of this run when there is one, else loaded from the
        workspace (models[role] is "name@vN")."""
        if self.result is not None:
            obj = self.result.models.get(role)
            if obj is not None and not isinstance(obj, str):
                return obj
        ref = self.models.get(role)
        if ref is None:
            from cad_for_ai.core.errors import CadError

            raise CadError(
                "E_REF_NOT_FOUND",
                f"{self.op} produced no model with role {role!r}",
                "use one of the roles in models",
                allowed=sorted(self.models),
            )
        from cad_for_ai.api import load

        return load(ref)

    def unwrap(self) -> Result:
        """The full-precision Result; raises CadError (from `error`) when ok is False."""
        if not self.ok:
            if self.error is not None:
                raise self.error.to_error()
            from cad_for_ai.core.errors import CadError

            raise CadError("E_INTERNAL", f"{self.op}: failed without an error record", "report it")
        if self.result is None:
            return Result()
        return self.result

    def to_json(self, detail: Detail = "normal", budget_tokens: int | None = None) -> str:
        """Compact envelope JSON at `detail` within `budget_tokens` (default 600), rendered by core.render."""
        from cad_for_ai.core.render import render

        return render(self.full or _minimal(self), detail=detail, budget_tokens=budget_tokens)

    def to_dict(self, detail: Detail = "normal", budget_tokens: int | None = None) -> dict[str, Any]:
        """The rendered envelope as a dict (what the CLI would print, parsed)."""
        import json

        return json.loads(self.to_json(detail, budget_tokens))

    def __str__(self) -> str:
        """The compact JSON of section 4.7 with the call's own options (detail, fields, since, budget)."""
        from cad_for_ai.core.render import render

        opts = self.render_options
        return render(
            self.full or _minimal(self),
            detail=opts.get("detail", "normal"),
            budget_tokens=opts.get("budget_tokens"),
            fields=opts.get("fields", ()),
            since=opts.get("since"),
        )


def _minimal(env: Envelope) -> dict[str, Any]:
    """A full-envelope mapping built from the fields (envelopes constructed by hand, e.g. in tests)."""
    from dataclasses import asdict

    out: dict[str, Any] = {"ok": env.ok, "op": env.op, "id": env.id, "summary": env.summary, "verdict": env.verdict}
    out["data"] = dict(env.data)
    out["checks"] = [asdict(c) for c in env.checks]
    out["findings"] = [asdict(f) for f in env.findings]
    out["models"] = dict(env.models)
    out["files"] = dict(env.files)
    out["warn"] = list(env.warn)
    out["error"] = env.error.to_dict() if env.error is not None else None
    out["meta"] = dict(env.meta)
    return out
