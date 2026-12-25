"""Explore one free joint or a keyframe path and return a reproducible minimum-gap pose."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import VERDICT_ORDER, Check, Result
from cad_for_ai.core.types import Angle, AngleRange, AsmIn, LengthRange, NonNegLength, Pose, PosLength

if TYPE_CHECKING:
    from cad_for_ai.kernel.asm import AsmModel
    from cad_for_ai.lib.kin.sweep import Sample


def _extra(ctx: Ctx, asm: AsmModel, samples: list[Sample], calls: list[dict]) -> tuple[dict, Any]:
    """Run analysis ops on the same poses. Preserve the worst verdict even if the table is truncated."""
    from cad_for_ai.core.registry import active
    from cad_for_ai.lib.kin.tree import rebase

    plan = []
    for item in calls:
        name, params = item.get("op"), item.get("with", {})
        if not isinstance(name, str) or not isinstance(params, dict) or set(item) - {"op", "with"}:
            raise CadError("E_PARAM_TYPE", "invalid also entry", "use {op: name, with: {...}}", param="also")
        spec = active().get(name)
        fields = spec.params_schema["properties"]
        target = "model" if "model" in spec.params_schema.get("required", ()) or "asm" not in fields else "asm"
        if target not in fields or spec.name == "asm.sweep" or any(k in params for k in ("asm", "model", "pose")):
            raise CadError(
                "E_PARAM_CONFLICT",
                f"cannot pose {name}",
                "choose an op taking model or asm and omit model, asm and pose",
                param="also",
            )
        plan.append((name, params, target))
    rows = []
    worst = None
    for sample in samples:
        posed = rebase(asm, asm.pose(sample.pose), asm.joint_values(sample.pose))
        for name, params, target in plan:
            result = ctx.call(name, **{target: posed, **params})
            if VERDICT_ORDER[result.verdict] > VERDICT_ORDER[worst]:
                worst = result.verdict
            rows.append([sample.pose, name, result.verdict, result.summary])
    return {"cols": ["pose", "op", "verdict", "summary"], "rows": rows}, worst


@op(
    "asm.sweep",
    version="1.2.0",
    accepts=("asm",),
    returns={
        "poses": Metric("count", "poses evaluated", priority=0),
        "min_gap_mm": Metric("mm", "smallest measured gap", priority=0),
        "min_gap_lower_mm": Metric("mm", "lower bound on mesh separation over the entire path"),
        "max_step_deg": Metric("deg", "largest sampled angular increment including driven joints"),
        "max_step_mm": Metric("mm", "largest sampled linear increment including driven joints"),
        "max_relative_travel_mm": Metric("mm", "largest pair travel bound between adjacent samples"),
        "unresolved_intervals": Metric("count", "intervals with a possible hidden clearance violation", priority=0),
        "review_interval": Metric(
            "factor", "free endpoint poses, path ratios, pair and travel bound to recheck", "map", exact=True
        ),
        "at_deg": Metric("deg", "revolute coordinate at minimum"),
        "at_mm": Metric("mm", "prismatic coordinate at minimum"),
        "at_path_ratio": Metric("ratio", "fraction of keyframe intervals at minimum"),
        "at_pose": Metric("factor", "free joint readings in degrees or mm at the minimum", "map", 0),
        "pair": Metric("ref", "closest pair of part references", "list", 0),
        "first_contact_deg": Metric("deg", "first touching or overlapping angle"),
        "first_contact_mm": Metric("mm", "first touching or overlapping linear position"),
        "first_contact_path_ratio": Metric("ratio", "first detected contact along the keyframe path"),
        "first_contact_pose": Metric("factor", "free joint readings at first detected contact", "map"),
        "first_contact_pair": Metric("ref", "one touching or overlapping pair at first detected contact", "list"),
        "first_overlap_deg": Metric("deg", "angle at which the parts begin to overlap"),
        "first_overlap_pose": Metric("factor", "first sampled pose with positive shared volume", "map"),
        "first_overlap_pair": Metric("ref", "pair with the largest volume at first detected overlap", "list"),
        "first_overlap_path_ratio": Metric("ratio", "fraction of the full sweep at first detected overlap"),
        "first_overlap_mm3": Metric("mm3", "shared volume of the first overlap pair at its replay pose"),
        "max_overlap_mm3": Metric("mm3", "largest sampled shared volume", priority=0),
        "interference_range_deg": Metric("deg", "first and last angles of sampled overlap", "list"),
        "interference_range_mm": Metric("mm", "first and last linear positions of sampled overlap", "list"),
        "also": Metric("table", "pose, op, verdict and summary of each additional check", "table"),
    },
    cost="slow",
    stability="stable",
    errors=("E_PARAM_MISSING", "E_PARAM_RANGE", "E_PARAM_CONFLICT", "E_PARAM_TYPE", "E_UNIT_DIMENSION", "E_TOO_LARGE"),
    keywords=(
        "do the parts collide when the lid opens",
        "motion",
        "clearance",
        "first contact",
        "hinge",
        "keyframes",
        "assembly collision throughout travel",
        "moving parts",
        "range of motion",
        "clearance lower bound",
        "missed collisions",
        "prismatic slider",
        "minimum gap over stroke",
        "slide step",
    ),
    validated_by=(
        "tests/ops/asm/test_sweep.py::test_polygon_clearance",
        "tests/ops/asm/test_sweep.py::test_thin_wall",
        "tests/ops/asm/test_sweep.py::test_path",
        "tests/ops/asm/test_sweep.py::test_slide_fixture_has_closed_form_gap_in_either_direction",
        "tests/ops/asm/test_sweep.py::test_rotating_shared_edge_stays_in_contact",
        "tests/ops/asm/test_sweep.py::test_the_angle_of_the_first_overlap_leads_back_to_the_start",
        "tests/ops/asm/test_sweep.py::test_overlap_up_to_a_depth_can_count_as_contact",
        "tests/ops/asm/test_sweep_resolution.py::test_coupled_contact_order_and_replay",
        "tests/ops/asm/test_sweep_resolution.py::test_narrow_obstruction_on_touching_rail_requires_a_finer_linear_step",
        "tests/ops/asm/test_sweep_resolution.py::test_relative_step_and_first_penetration_on_guide",
        "tests/ops/asm/test_sweep_resolution.py::test_relative_grid_accounts_for_both_moving_parts",
        "tests/ops/asm/test_sweep_resolution.py::test_a_contact_step_finds_what_stands_in_the_way_of_a_long_flap",
        "tests/ops/asm/test_sweep_resolution.py::test_a_gap_below_the_touch_depth_is_contact",
    ),
    examples=[
        Example(
            {"asm": "fixture:asm_hinge", "joint": "hinge", "range_deg": [0, 90]},
            expect={"min_gap_mm": (0, 1e-6), "first_contact_deg": (0, 1e-6), "max_step_deg": (0.625, 1e-8)},
            note="the shared edge remains in contact, so zero sampled overlap still leaves clearance unresolved",
        ),
        Example(
            {"asm": "fixture:asm_slide", "joint": "travel", "range_mm": [0, 4]},
            expect={
                "at_mm": (4, 1e-6),
                "min_gap_mm": (0.5, 1e-6),
                "min_gap_lower_mm": (0.5, 1e-6),
                "unresolved_intervals": (0, 0),
            },
            note="a 4 mm linear stroke closes a 4.5 mm gap to 0.5 mm",
        ),
        Example(
            {"asm": "fixture:asm_slide", "joint": "travel", "range_mm": [0, 4], "max_relative_step_mm": 0.125},
            expect={"max_relative_travel_mm": (0.125, 1e-9), "min_gap_lower_mm": (0.5, 1e-6)},
            note="bound point travel even when a part is already touching a guide",
        ),
        Example(
            {
                "asm": "fixture:asm_slide",
                "path": [{"travel": 3.9}, {"travel": 4}, {"travel": 3.8}],
                "also": [{"op": "measure.mass"}],
                "refine": False,
            },
            expect={"at_path_ratio": (0.5, 1e-6), "min_gap_mm": (0.5, 1e-6)},
            note="the closest pose is at the turnaround, halfway through two equal-duration intervals",
        ),
        Example(
            {"asm": "slide_stop@v1", "joint": "stroke", "range_mm": [10, 9.5], "refine": False},
            setup=(
                {
                    "op": "asm.create",
                    "params": {
                        "parts": {"stop": "fixture:cube", "bar": "fixture:cube"},
                        "joints": [
                            {"name": "stroke", "kind": "prismatic", "parent": "stop", "child": "bar", "axis": "+x"}
                        ],
                        "save_as": "slide_stop",
                    },
                },
            ),
            expect={"first_contact_mm": (10, 1e-8), "first_overlap_mm3": (25, 1e-8), "max_overlap_mm3": (50, 1e-8)},
            note="Two 10 mm cubes touch at the start. The next sample penetrates 0.25 mm and fails.",
        ),
    ],
)
def sweep(
    ctx: Ctx,
    asm: AsmIn,
    joint: str | None = None,
    range_deg: AngleRange | None = None,
    range_mm: LengthRange | None = None,
    path: list[Pose] = [],  # noqa: B006
    step_deg: Angle | Literal["auto"] = "auto",
    pairs: Literal["auto", "all"] | list[list[str]] = "auto",
    min_gap_mm: NonNegLength | None = None,
    refine: bool = True,
    also: list[dict] = [],  # noqa: B006
    step_mm: PosLength = 1.0,
    max_relative_step_mm: PosLength | None = None,
    touch_mm: NonNegLength = 0.0,
    contact_step_mm: PosLength | None = None,
) -> Result:
    """Find the smallest gap over a joint range or a path of assembly poses.

    Args:
        asm: assembly.
        joint: free joint to vary, unless using path.
        range_deg: start and end angle, default to the joint range.
        range_mm: start and end travel, default to the joint range.
        path: two or more keyframes. Each interval has equal duration. Omitted joints start at home.
        step_deg: initial angular step, auto uses 5 degrees.
        step_mm: maximum initial step for any linear joint, including driven axes. Defaults to 1 mm.
        max_relative_step_mm: optional bound on relative point travel per interval for every selected pair.
        pairs: auto skips rigid pairs. Or use all or explicit part pairs.
        min_gap_mm: optional required gap.
        touch_mm: gaps and shared volume up to this depth count as contact, for parts from STL files. Defaults to 0.
        contact_step_mm: look for overlap, not for the smallest gap: where parts keep touching, or nearly, sample once
            per this relative travel.
        refine: refine local minima and first contact.
        also: extra checks per pose, e.g. [{"op":"measure.mass","with":{"material":"material:pla"}}].

    Notes:
        Replay at_pose, first_contact_pose or first_overlap_pose with asm.interference.
        Mesh contact includes tangency. Overlap requires positive volume. Both events are sampled.
        A zero lower bound permits either. Unresolved gaps give incomplete unless a check fails.
        Inspect unresolved_intervals and review_interval. Narrow the path or reduce step_mm or step_deg.
    """
    from cad_for_ai.lib.kin.sweep import (
        RESOLUTION,
        Scene,
        coverage,
        keyframes,
        maximum_steps,
        motion_bounds,
        onset,
        sample_motion,
        select_pairs,
    )
    from cad_for_ai.lib.kin.tree import free_joints

    model = ctx.load(asm, "asm")
    frames = keyframes(model, joint, range_deg, range_mm, path)
    step = 5.0 if step_deg == "auto" else step_deg
    if step <= 0:
        raise CadError("E_PARAM_RANGE", "step must be positive", "use step_deg=auto", param="step_deg")
    selected = select_pairs(model, pairs)
    bounds = motion_bounds(model, selected, frames)
    if pairs == "auto":
        selected = [p for p in selected if any(row[p] > 0 for row in bounds)]
        if not selected:
            raise CadError(
                "E_PARAM_RANGE", "no relative motion", "select pairs=all to include rigid pairs", param="pairs"
            )
    scene = Scene(ctx, model, selected, touch=touch_mm)
    scene.settle(frames[0])
    required = min_gap_mm or 0.0
    samples = sample_motion(
        ctx, scene, frames, bounds, step, refine, required, step_mm, max_relative_step_mm, contact_step_mm
    )
    closest = min(samples, key=lambda s: (s.gap, -s.overlap))
    span = coverage(samples, bounds, required)
    lower = span.lower
    contact = [s for s in samples if s.gap == 0]
    overlap = [s for s in contact if s.overlap > 0]
    peak = max(s.overlap for s in samples)
    data: dict[str, Any] = {
        "poses": len(samples),
        "min_gap_mm": closest.gap,
        "min_gap_lower_mm": max(0.0, min(lower, closest.gap)),
        **maximum_steps(model, frames, span.widest),
        "max_relative_travel_mm": span.travel,
        "unresolved_intervals": span.unresolved,
        "max_overlap_mm3": peak,
        "at_pose": closest.pose,
        "pair": [f"{p}/all" for p in closest.closest.pair],
    }
    if span.review is not None:
        start, end, pair, travel = span.review
        data["review_interval"] = {
            "from_pose": start.pose,
            "to_pose": end.pose,
            "from_ratio": start.t / (len(frames) - 1),
            "to_ratio": end.t / (len(frames) - 1),
            "pair": [f"{p}/all" for p in pair],
            "travel_mm": travel,
        }
    if contact:
        data["first_contact_pose"] = contact[0].pose
        data["first_contact_pair"] = [f"{p}/all" for p in contact[0].closest.pair]
    if overlap:
        first = overlap[0]
        data["first_overlap_pose"] = first.pose
        data["first_overlap_pair"] = [f"{p}/all" for p in first.closest.pair]
        data["first_overlap_path_ratio"] = first.t / (len(frames) - 1)
        data["first_overlap_mm3"] = first.overlap
    if joint is None:
        data["at_path_ratio"] = closest.t / (len(frames) - 1)
        data["first_contact_path_ratio"] = contact[0].t / (len(frames) - 1) if contact else None
    elif free_joints(model)[joint].unit == "deg":
        data["at_deg"] = closest.pose[joint]
        data["first_contact_deg"] = contact[0].pose[joint] if contact else None
        data["interference_range_deg"] = [overlap[0].pose[joint], overlap[-1].pose[joint]] if overlap else None
        met = onset(samples, touch_mm)
        if met is not None:
            data["first_overlap_deg"] = (1 - met) * frames[0][joint] + met * frames[-1][joint]
    else:
        data["at_mm"] = closest.pose[joint]
        data["first_contact_mm"] = contact[0].pose[joint] if contact else None
        data["interference_range_mm"] = [overlap[0].pose[joint], overlap[-1].pose[joint]] if overlap else None
    checks = [Check("asm.max_overlap_mm3", peak, 0, "<=", "mm3")]
    if min_gap_mm is not None:
        checks.append(Check("asm.min_gap_mm", closest.gap, min_gap_mm, ">=", "mm", near_policy="fail"))
    verdict = None
    if also:
        data["also"], verdict = _extra(ctx, model, samples, also)
    if not peak and closest.gap >= required and lower < required and verdict != "fail":
        verdict = "incomplete"
        ctx.warn("W_LOW_RESOLUTION", "cannot rule out a clearance violation between samples; narrow the range")
    where = ""
    if overlap and joint is not None:
        ends = [f"{s.pose[joint]:.4g}" for s in (overlap[0], overlap[-1])]
        where = f" between {ends[0]} and {ends[1]} {free_joints(model)[joint].unit}"
    uncertainty = max(RESOLUTION, closest.gap - max(0.0, lower))
    return Result(
        data=data,
        checks=checks,
        verdict=verdict,
        summary=f"{len(samples)} poses, min gap {closest.gap:.6g} mm, max overlap {peak:.6g} mm3{where}",
        method="sampled",
        accuracy={"abs_mm": uncertainty + 2 * scene.tol, "abs_deg": 0.01 if refine else step},
    )
