"""The report card (section 8.15): which check groups apply to a model, the op call of each, the missing evidence,
and the combined verdict. report.card runs the planned calls in parallel and judges them with `group_verdict` and
`card_verdict`.

Groups: validity (check.solid); process (check.fdm, check.sla, check.sls, check.cnc, check.molding, check.sheet or
check.laser); intent (check.intent with gcode, asm and run_fe); walls (measure.thickness against the profile's
min_wall_mm, when the profile has one). When the model is an assembly, validity, process and walls run once per part
on the part's own model (`parts`: part name -> model ref); intent runs on the assembly. Then motion (with an assembly: asm.interference at home and asm.sweep per revolute
or prismatic joint with a range); slice (with a toolpath: gcode.twin, and gcode.compare against the previous slice of
the model when the workspace's slice index names one); strength (with run_fe or load intents: the FE evidence comes
from check.intent's load and max_deflection rows, so the model is solved once); regressions (check.regress when the
workspace has a checks file). Missing evidence becomes a row naming the op that supplies it: slice.run (FDM without
a toolpath), fe.voxel_static (load intents without run_fe), asm.create (joint intents without an assembly),
model.intent (run_fe without load intents, a model without intents), and the op of every unchecked intent.

A group whose op cannot run here (not installed, a missing extra or tool, a reserved contract: MISSING_CODES) is
`incomplete` with a row naming that op, never `fail`; any other error envelope is `error`, which also makes the card
incomplete (the group gave no evidence). The walls group judges min_mm >= min_wall_mm with the 4.6 near band of
measure.thickness's accuracy.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from cad_for_ai.lib.intent.compile import MISSING_CODES

__all__ = [
    "DEFAULT_PROFILES",
    "MISSING_CODES",
    "PROCESS_CHECKS",
    "CardCall",
    "Missing",
    "card_verdict",
    "group_verdict",
    "plan_card",
]

# process -> (check op, its profile parameter, its model parameter)
PROCESS_CHECKS: Mapping[str, tuple[str, str, str]] = {
    "fdm": ("check.fdm", "printer", "model"),
    "sla": ("check.sla", "printer", "model"),
    "sls": ("check.sls", "printer", "model"),
    "cnc": ("check.cnc", "machine", "model"),
    "molding": ("check.molding", "molding", "model"),
    "sheet": ("check.sheet", "sheet", "model"),
    "laser": ("check.laser", "cut2d", "target"),
}
# The profile each process reads its minimum wall from when `profile` is not given.
DEFAULT_PROFILES: Mapping[str, str] = {
    "fdm": "printer:fdm_generic_0.4",
    "sla": "printer:sla_generic_msla",
    "sls": "printer:sls_generic_pa12",
    "cnc": "machine:cnc_3axis_generic",
    "molding": "molding:generic_abs",
}
_LOAD_KINDS = ("load", "max_deflection")
_JOINT_KINDS = ("stop",)


@dataclass
class CardCall:
    """One op call of a group; `min_wall_mm` makes it the walls check (min_mm >= min_wall_mm)."""

    group: str
    op: str
    params: dict[str, Any]
    min_wall_mm: float | None = None
    part: str | None = None  # the assembly part a part-level check ran on


@dataclass
class Missing:
    """Evidence the card lacks and the op that supplies it."""

    group: str
    missing: str
    op: str


@dataclass
class CardPlan:
    calls: list[CardCall] = field(default_factory=list)
    missing: list[Missing] = field(default_factory=list)
    strength: bool = False  # the strength group reads check.intent's FE rows


def _needs_joint(intent: Any) -> bool:
    if intent.kind in _JOINT_KINDS:
        return True
    return intent.kind == "clearance" and bool((intent.params or {}).get("joint"))


def plan_card(
    *,
    model: Any,
    model_ref: Any,
    process: str,
    asm_ref: str | None = None,
    asm: Any = None,
    gcode: str | None = None,
    run_fe: bool = False,
    profile: str | None = None,
    min_wall_mm: float | None = None,
    checks_file: str | None = None,
    last_toolpath: str | None = None,
    parts: Mapping[str, Any] | None = None,
) -> CardPlan:
    """The calls and missing evidence of the card (see the module docstring). `min_wall_mm` is the profile's
    minimum wall (None: no walls group); `checks_file` the workspace's regression file; `last_toolpath` the toolpath
    of the previous slice of this model; `parts` the part models of an assembly model (name -> ref)."""
    plan = CardPlan()
    op, profile_param, model_param = PROCESS_CHECKS[process]
    subjects: list[tuple[str | None, Any]] = list(parts.items()) if parts else [(None, model_ref)]
    for part, ref in subjects:
        plan.calls.append(CardCall("validity", "check.solid", {"model": ref}, part=part))
    for part, ref in subjects:
        params: dict[str, Any] = {model_param: ref}
        if profile:
            params[profile_param] = profile
        plan.calls.append(CardCall("process", op, params, part=part))
    intent_params: dict[str, Any] = {"model": model_ref, "run_fe": bool(run_fe)}
    if gcode:
        intent_params["gcode"] = gcode
    if asm_ref:
        intent_params["asm"] = asm_ref
    plan.calls.append(CardCall("intent", "check.intent", intent_params))
    if min_wall_mm is not None and process not in ("sheet", "laser"):
        for part, ref in subjects:
            plan.calls.append(
                CardCall("walls", "measure.thickness", {"model": ref, "limit_mm": min_wall_mm}, min_wall_mm, part)
            )
    intents = tuple(getattr(model, "intents", ()) or ())
    if model is not None and getattr(model, "kind", None) == "asm" and asm_ref is None:
        asm_ref, asm = model_ref, model
    if asm_ref is not None:
        plan.calls.append(CardCall("motion", "asm.interference", {"asm": asm_ref}))
        driven = {c.driven for c in getattr(asm, "couplings", ())}
        for joint in getattr(asm, "joints", ()) or ():
            rng = getattr(joint, "range", None)
            if joint.name in driven or rng is None or getattr(joint, "kind", "fixed") not in ("revolute", "prismatic"):
                continue
            key = "range_deg" if joint.kind == "revolute" else "range_mm"
            plan.calls.append(
                CardCall("motion", "asm.sweep", {"asm": asm_ref, "joint": joint.name, key: [rng[0], rng[1]]})
            )
    elif any(_needs_joint(i) for i in intents):
        plan.missing.append(Missing("motion", "assembly for the joint intents", "asm.create"))
    if gcode:
        plan.calls.append(CardCall("slice", "gcode.twin", {"toolpath": gcode, "model": model_ref}))
        if last_toolpath and last_toolpath != gcode:
            plan.calls.append(CardCall("slice", "gcode.compare", {"a": last_toolpath, "b": gcode, "model": model_ref}))
    elif process == "fdm":
        plan.missing.append(Missing("slice", "toolpath (gcode)", "slice.run"))
    has_loads = any(i.kind in _LOAD_KINDS for i in intents)
    if has_loads and not run_fe:
        plan.missing.append(Missing("strength", "FE evidence for the load intents", "fe.voxel_static"))
    elif run_fe and not has_loads:
        plan.missing.append(Missing("strength", "load and fixture intents for FE", "model.intent"))
    elif run_fe and has_loads:
        plan.strength = True
    if checks_file:
        plan.calls.append(CardCall("regressions", "check.regress", {"file": checks_file}))
    return plan


def group_verdict(
    ok: bool,
    verdict: str | None,
    *,
    code: str | None = None,
    min_mm: Any = None,
    min_wall_mm: float | None = None,
    accuracy: Mapping[str, Any] | None = None,
) -> str:
    """The verdict of one group call: an op that cannot run here (MISSING_CODES) is incomplete, any other error
    envelope error; the walls group judges min_mm >= min_wall_mm by the rule of 4.6 (near inside the op's accuracy
    band: warn); else the op's own verdict (null counts as pass)."""
    if not ok:
        return "incomplete" if code in MISSING_CODES else "error"
    if min_wall_mm is not None:
        if not isinstance(min_mm, (int, float)) or isinstance(min_mm, bool):
            return "error"
        from cad_for_ai.core.result import Check, check_status

        check = Check("walls.min_mm", float(min_mm), float(min_wall_mm), ">=", unit="mm")
        status, _ = check_status(check, dict(accuracy or {}))
        return {"pass": "pass", "near": "warn", "warn": "warn"}.get(status, "fail")
    return str(verdict) if verdict in ("pass", "warn", "fail", "incomplete") else "pass"


def card_verdict(verdicts: Sequence[str], missing: Sequence[Missing]) -> str:
    """fail when a group failed; else incomplete when evidence is missing, a group is incomplete or errored; else
    warn when a group warns; else pass."""
    if "fail" in verdicts:
        return "fail"
    if missing or "incomplete" in verdicts or "error" in verdicts:
        return "incomplete"
    if "warn" in verdicts:
        return "warn"
    return "pass"
