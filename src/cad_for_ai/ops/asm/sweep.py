"""Explore one free joint or a keyframe path and return a reproducible minimum-gap pose."""

from __future__ import annotations

from typing import Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import VERDICT_ORDER, Check, Result
from cad_for_ai.core.types import Angle, AngleRange, AsmIn, LengthRange, NonNegLength, Pose
from cad_for_ai.kernel.asm import AsmModel
from cad_for_ai.lib.kin.sweep import (
    RESOLUTION,
    Sample,
    Scene,
    gap_bound,
    keyframes,
    motion_bounds,
    sample_motion,
    select_pairs,
)
from cad_for_ai.lib.kin.tree import free_joints, rebase


def _extra(ctx: Ctx, asm: AsmModel, samples: list[Sample], calls: list[dict]) -> tuple[dict, Any]:
    """Run analysis ops on the same poses. Preserve the worst verdict even if the table is truncated."""
    from cad_for_ai.core.registry import active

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
    version="1.0.2",
    accepts=("asm",),
    returns={
        "poses": Metric("count", "poses evaluated", priority=0),
        "min_gap_mm": Metric("mm", "smallest measured gap", priority=0),
        "at_deg": Metric("deg", "revolute coordinate at minimum"),
        "at_mm": Metric("mm", "prismatic coordinate at minimum"),
        "at_path_ratio": Metric("ratio", "fraction of keyframe intervals at minimum"),
        "at_pose": Metric("factor", "free joint readings in degrees or mm at the minimum", "map", 0),
        "pair": Metric("ref", "closest pair of part references", "list", 0),
        "first_contact_deg": Metric("deg", "first touching or overlapping angle"),
        "max_overlap_mm3": Metric("mm3", "largest sampled shared volume", priority=0),
        "interference_range_deg": Metric("deg", "first and last angles of sampled overlap", "list"),
        "also": Metric("table", "pose, op, verdict and summary of each additional check", "table"),
    },
    cost="slow",
    stability="beta",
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
    ),
    validated_by=(
        "tests/ops/asm/test_sweep.py::test_polygon_clearance",
        "tests/ops/asm/test_sweep.py::test_thin_wall",
        "tests/ops/asm/test_sweep.py::test_path",
        "tests/ops/asm/test_sweep.py::test_slide_fixture_has_closed_form_gap_in_either_direction",
        "tests/ops/asm/test_sweep.py::test_rotating_shared_edge_stays_in_contact",
    ),
    examples=[
        Example(
            {"asm": "fixture:asm_hinge", "joint": "hinge", "range_deg": [0, 90]},
            expect={"min_gap_mm": (0, 1e-6), "first_contact_deg": (0, 1e-6)},
        ),
        Example(
            {"asm": "fixture:asm_slide", "joint": "travel", "range_mm": [0, 4]},
            expect={"at_mm": (4, 1e-6), "min_gap_mm": (0.5, 1e-6)},
            note="a 4 mm linear stroke closes a 4.5 mm gap to 0.5 mm",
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
) -> Result:
    """Find the smallest gap over a joint range or a path of assembly poses.

    Args:
        asm: assembly.
        joint: free joint to vary, unless using path.
        range_deg: start and end angle, default to the joint range.
        range_mm: start and end travel, default to the joint range.
        path: two or more keyframes. Each interval has equal duration. Omitted joints start at home.
        step_deg: initial angular step, auto uses 5 degrees.
        pairs: auto skips rigid pairs. Or use all or explicit part pairs.
        min_gap_mm: optional required gap.
        refine: refine local minima and first contact.
        also: extra checks per pose, e.g. [{"op":"measure.mass","with":{"material":"material:pla"}}].

    Notes:
        Sampled on meshes. Unresolved clearance gives incomplete. Replay at_pose with asm.interference.
    """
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
    scene = Scene(ctx, model, selected)
    samples = sample_motion(ctx, scene, frames, bounds, step, refine, min_gap_mm or 0.0)
    closest = min(samples, key=lambda s: (s.gap, -s.overlap))
    lower = gap_bound(samples, bounds)
    contact = [s for s in samples if s.gap == 0]
    overlap = [s for s in contact if s.overlap > 0]
    peak = max(s.overlap for s in samples)
    data: dict[str, Any] = {
        "poses": len(samples),
        "min_gap_mm": closest.gap,
        "max_overlap_mm3": peak,
        "at_pose": closest.pose,
        "pair": [f"{p}/all" for p in closest.closest.pair],
    }
    if joint is None:
        data["at_path_ratio"] = closest.t / (len(frames) - 1)
    elif free_joints(model)[joint].unit == "deg":
        data["at_deg"] = closest.pose[joint]
        data["first_contact_deg"] = contact[0].pose[joint] if contact else None
        data["interference_range_deg"] = [overlap[0].pose[joint], overlap[-1].pose[joint]] if overlap else None
    else:
        data["at_mm"] = closest.pose[joint]
    checks = [Check("asm.max_overlap_mm3", peak, 0, "<=", "mm3")]
    if min_gap_mm is not None:
        checks.append(Check("asm.min_gap_mm", closest.gap, min_gap_mm, ">=", "mm", near_policy="fail"))
    verdict = None
    if also:
        data["also"], verdict = _extra(ctx, model, samples, also)
    required = min_gap_mm or 0.0
    if not peak and closest.gap >= required and lower < required and verdict != "fail":
        verdict = "incomplete"
        ctx.warn("W_LOW_RESOLUTION", "cannot rule out a clearance violation between samples; narrow the range")
    uncertainty = max(RESOLUTION, closest.gap - max(0.0, lower))
    return Result(
        data=data,
        checks=checks,
        verdict=verdict,
        summary=f"{len(samples)} poses, min gap {closest.gap:.6g} mm, max overlap {peak:.6g} mm3",
        method="sampled",
        accuracy={"abs_mm": uncertainty + 2 * scene.tol, "abs_deg": 0.01 if refine else step},
    )
