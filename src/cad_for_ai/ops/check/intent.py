"""check.intent: check every design intent of a model by compiling it into measurement and check ops."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import AsmIn, ModelRef, Pose, ToolpathIn


def _part_in(asm: Any, model: Any, ref: str | None) -> str | None:
    """The part of `asm` that is `model` (same content hash or same workspace name), else None."""
    parts = getattr(asm, "parts", {}) or {}
    try:
        h = model.version_hash()
    except Exception:  # noqa: BLE001 - an unhashable model: match by name only
        h = None
    for name, part in parts.items():
        if h is not None and getattr(part, "hash", None) == h:
            return str(name)
    if ref:
        base = ref.split("@", 1)[0]
        for name, part in parts.items():
            if str(getattr(part, "source", "")).split("@", 1)[0] == base:
                return str(name)
    return None


@op(
    "check.intent",
    version="1.0.0",
    returns={
        "intents": Metric(
            "table", "per intent, worst first: intent kind status value limit op", shape="table", priority=0
        ),
        "passed": Metric("count", "intents that pass", priority=0),
        "failed": Metric("count", "intents that fail or could not be evaluated (error)", priority=0),
        "near": Metric("count", "intents inside the accuracy band"),
        "warned": Metric("count", "intents whose sev-warn check does not hold (present when > 0)"),
        "unchecked": Metric("count", "intents without the evidence they need (op names the supplier)", priority=0),
        "measured": Metric("count", "dimension intents without a nominal: value reported only (present when > 0)"),
        "reasons": Metric("str", "by intent, in words: what is wrong, or missing to judge it (present if any)", "map"),
    },
    cost="slow",
    stability="stable",
    errors=("E_PARAM_RANGE", "E_REF_NOT_FOUND", "E_PARAM_TYPE", "W_NO_INTENTS"),
    keywords=("design intent", "requirements", "verify", "clearance", "strength", "fit", "load", "incomplete"),
    validated_by=(
        "tests/ops/check/test_intent.py::test_missing_op",
        "tests/ops/check/test_intent.py::test_symmetry",
        "tests/ops/check/test_intent.py::test_many_intents",
        "tests/ops/check/test_intent.py::test_load_intent_without_fe_is_incomplete",
        "tests/ops/check/test_intent.py::test_no_intents_names_pip_hinge_from_lineage",
        "tests/ops/check/test_intent.py::test_clearance_near_fails_by_near_policy",
        "tests/ops/check/test_intent.py::test_compiles_kinds_to_their_ops",
        "tests/ops/check/test_intent.py::test_fe_case_runs_once_for_loads_and_deflection",
        "tests/ops/check/test_intent.py::test_negative_control_clearance",
        "tests/ops/check/test_intent.py::test_kinds_keep_fixtures",
        "tests/ops/check/test_stop_intent.py::test_a_lid_that_rests_on_its_base_stops_at_the_wall",
        "tests/ops/check/test_stop_intent.py::test_what_blocks_the_lid_before_the_stop_fails_it",
        "tests/ops/check/test_stop_intent.py::test_parts_that_overlap_at_rest_are_stuck",
        "tests/ops/check/test_stop_intent.py::test_a_thin_tab_in_the_way_of_a_large_door_is_found",
        "tests/ops/check/test_stop_intent.py::test_a_long_reason_is_cut_between_words_and_kept_whole",
    ),
    examples=[
        Example(
            {"model": "fixture:review_pair"},
            expect={"passed": (1, 0), "warned": (1, 0), "measured": (1, 0), "failed": (0, 0)},
            note="the gap passes, the volume exceeds an advisory limit and the outside span has no nominal",
        ),
        Example(
            {"model": "fixture:cube"},
            expect={"passed": (0, 0), "failed": (0, 0)},
            note="A model without intents is incomplete even when the number of failures is zero.",
        ),
    ],
)
def intent(
    ctx: Ctx,
    model: ModelRef,
    kinds: list[str] | None = None,
    gcode: ToolpathIn | None = None,
    run_fe: bool = False,
    asm: AsmIn | None = None,
    pose: Pose = {},  # noqa: B006 - the documented signature; never mutated
) -> Result:
    """Check every design intent of a model through the ops it compiles to.

    Args:
        model: the model (an assembly checks its part intents).
        kinds: only these kinds.
        gcode: the printed toolpath (solid_zone, no_seam).
        run_fe: run fe.voxel_static for load intents.
        asm: an assembly holding the model (joints).
        pose: joint values on assemblies.

    Notes:
        Incomplete when evidence is missing (no FE, no toolpath, an op not installed) or there are no intents
        (W_NO_INTENTS). checks lists only what does not pass, or one row that counts the intents when all hold.
    """
    from cad_for_ai.kernel.model import intent_kind
    from cad_for_ai.lib.intent.compile import (
        STATUS_ORDER,
        Subject,
        compile_intents,
        least_exact,
        lineage_emitters,
        pinned_ref,
        resolve_plans,
        run_plans,
    )

    loaded = ctx.load(model)
    for kind in kinds or ():
        intent_kind(kind)  # E_PARAM_RANGE with did_you_mean
    all_intents = tuple(getattr(loaded, "intents", ()) or ())
    if not all_intents:
        emitters = lineage_emitters(loaded)
        msg = "the model has no intents (add them with model.intent)"
        if emitters:
            msg += (
                f"; its lineage contains {', '.join(emitters)}, which emit intents: they were dropped on the way"
                " (look for W_INTENT_LOST)"
            )
        ctx.warn("W_NO_INTENTS", msg, lineage=emitters)
        detail = f": lineage has {', '.join(emitters)}" if emitters else ""
        return Result(
            data={"passed": 0, "failed": 0, "near": 0, "unchecked": 0},
            verdict="incomplete",
            summary=f"INCOMPLETE 0 intents{detail}",
            method="analytic",
        )
    wanted = set(kinds or ())
    if wanted & {"load", "max_deflection"}:
        wanted.add("fixture")  # the supports of the load cases
    chosen = [i for i in all_intents if not wanted or i.kind in wanted]
    ref = pinned_ref(ctx, model)
    asm_ref = pinned_ref(ctx, asm) if asm is not None else None
    asm_model = ctx.load(asm, "asm") if asm is not None else None
    part = _part_in(asm_model, loaded, ref) if asm_model is not None else None
    if getattr(loaded, "kind", None) == "asm" and asm_ref is None:
        asm_ref, asm_model = ref, loaded

    def names_of(target: str) -> list[str]:
        return [str(n) for n in ctx.entities(target, loaded).names]

    def plane_of(text: str) -> tuple[tuple[float, float, float], float] | None:
        sel = ctx.entities(text, loaded)
        geo = dict(sel.geometry or {})
        normal, origin = geo.get("normal"), geo.get("origin_mm")
        if normal is None or origin is None:
            return None
        n = tuple(float(c) for c in normal)
        return (n[0], n[1], n[2]), sum(a * float(b) for a, b in zip(n, origin))

    subject = Subject(
        ref=ref,
        model=loaded,
        model_arg=ref if ref is not None else loaded,
        asm_ref=asm_ref,
        asm=asm_model,
        part=part,
        gcode=gcode,
        run_fe=bool(run_fe),
        pose=dict(pose or {}),
        resolve_names=names_of,
        resolve_plane=plane_of,
        ctx=ctx,
    )
    plans = compile_intents(chosen, subject)
    resolve_plans(plans)  # serially, before the parallel calls
    rows = run_plans(
        plans,
        lambda op_name, params: ctx.call(op_name, **params),
        mapper=lambda fn, items: ctx.map(fn, items),
    )
    if kinds:  # fixtures added for the load cases are reported only when asked for
        rows = [r for r in rows if r.intent.kind in kinds]
    rows = sorted(rows, key=lambda r: STATUS_ORDER.get(r.status, 99))  # worst first: a cut table keeps them
    counted = [r for r in rows if r.status != "input"]
    count = {k: sum(1 for r in counted if r.status == k) for k in STATUS_ORDER}
    failed = count["fail"] + count["error"]
    data: dict[str, Any] = {
        "intents": {"cols": ["intent", "kind", "status", "value", "limit", "op"], "rows": [r.row() for r in rows]},
        "passed": count["pass"],
        "failed": failed,
        "near": count["near"],
        "unchecked": count["unchecked"],
    }
    if count["warn"]:
        data["warned"] = count["warn"]
    if count["measured"]:
        data["measured"] = count["measured"]
    if reasons := {r.intent.id: r.why for r in counted if r.why and r.status != "pass"}:
        data["reasons"] = reasons
    checks = [c for r in rows for c in r.checks if c.status != "pass"]  # the passes are counted, not listed
    compared = [r for r in counted if r.status not in ("unchecked", "measured")]
    verdict = "incomplete" if count["unchecked"] or not counted else None
    if compared and not checks and verdict is None:  # a pass shows what it rests on
        why = "intents that hold, of those compared"
        checks = [Check("intent.passed", count["pass"], len(compared), "==", why=why)]
    accuracy: dict[str, Any] = {}
    for r in rows:
        for key, value in r.accuracy.items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                accuracy[key] = max(float(value), float(accuracy.get(key, 0.0)))
    return Result(
        data=data,
        checks=checks,
        verdict=verdict,
        summary=_summary(rows, counted, count, checks),
        method=least_exact([r.method for r in rows]),
        accuracy=accuracy,
    )


def _summary(rows: list[Any], counted: list[Any], count: dict[str, int], checks: list[Any]) -> str:
    """ "FAIL 3 intents: 1 pass, 1 fail, 1 unchecked (lid_gap: min_gap 0.2 mm vs 0.3 mm)"."""
    labels = (("pass", "pass"), ("near", "near"), ("warn", "warn"), ("fail", "fail"), ("error", "error"))
    parts = [f"{count[k]} {label}" for k, label in labels if count[k] or k == "pass"]
    for k in ("unchecked", "measured"):
        if count[k]:
            parts.append(f"{count[k]} {k}")
    statuses = {str(c.status) for c in checks}
    if "fail" in statuses:
        head = "FAIL "
    elif count["unchecked"] or not counted:
        head = "INCOMPLETE "
    elif statuses & {"near", "warn"}:
        head = "WARN "
    elif count["pass"]:
        head = "PASS "
    else:
        head = ""
    worst = next((r for r in rows if r.status not in ("pass", "input", "measured")), None)
    detail = ""
    if worst is not None:
        if worst.status == "unchecked":
            detail = f" ({worst.intent.id}: {worst.why}" + (f", needs {worst.op})" if worst.op else ")")
        elif worst.why:
            detail = f" ({worst.intent.id}: {worst.why})"
        else:
            unit = next((c.unit for c in worst.checks if c.value == worst.value and c.limit == worst.limit), "")
            detail = f" ({worst.intent.id}: {_fmt(worst.value, unit)} vs {_fmt(worst.limit, unit)})"
    return f"{head}{len(counted)} intents: {', '.join(parts)}{detail}"


def _fmt(value: Any, unit: str) -> str:
    """A number rounded by its unit's step (section 4.2) with the unit, e.g. "0.2 mm"; other values as text."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    from cad_for_ai.core.render import round_value

    shown = round_value(f"value_{unit}" if unit else "value", float(value))
    return f"{shown} {unit}" if unit else str(shown)
