"""Prepare one named plate for manual editing, checked export and slicing."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import ModelRef, NonNegLength, PosLength, ProfileRef

_TESTS = "tests/ops/print/test_plate.py::"


@op(
    "print.plate",
    version="1.0.0",
    produces="asm",
    accepts=("mesh", "brep", "asm", "surface"),
    returns={
        "ready": Metric("bool", "parts on bed, within build volume and clear of each other", priority=0),
        "bed_mm": Metric("mm", "rectangular width, depth and build height", shape="vec3"),
        "gap_mm": Metric("mm", "requested space between projected footprints"),
        "edge_mm": Metric("mm", "requested edge margin"),
        "min_gap_mm": Metric("mm", "smallest projected gap, null for a single part", priority=0),
        "min_edge_mm": Metric("mm", "closest bed edge, negative if outside", priority=0),
        "placed": Metric("table", "instance, centre, XYZ rotation and size in mm", shape="table", priority=0),
        "issues": Metric("table", "overlaps, contacts and shortfalls with instance names", shape="table", priority=0),
    },
    cost="fast",
    stability="stable",
    errors=("E_PARAM_RANGE", "E_PARAM_TYPE", "E_REF_NOT_FOUND", "E_KERNEL_MISMATCH", "E_GEOM_OP_FAILED"),
    keywords=(
        "prepare print bed",
        "build plate",
        "place multiple parts",
        "arrange assembly parts",
        "lay face flat",
        "check plate spacing",
        "print layout",
        "print preview",
    ),
    validated_by=(
        _TESTS + "test_manual_plate",
        _TESTS + "test_auto_turn_and_face_down",
        _TESTS + "test_actual_footprints",
    ),
    examples=[
        Example(
            {
                "models": {"left": "fixture:cube", "right": "fixture:cube"},
                "placements": {"left": {"at_mm": [20, 20]}, "right": {"at_mm": [35, 20]}},
            },
            expect={"ready": (True, 0), "min_gap_mm": (5.0, 1e-6), "min_edge_mm": (15.0, 1e-6)},
            note="Two 10 mm cubes on one editable plate. Their projected footprints are 5 mm apart.",
        )
    ],
)
def plate(
    ctx: Ctx,
    models: dict[str, ModelRef],
    placements: dict[str, dict] | None = None,
    printer: ProfileRef = "printer:fdm_generic_0.4",
    bed_mm: list[PosLength] | None = None,
    gap_mm: NonNegLength = 5,
    edge_mm: NonNegLength = 2.5,
    rotate: bool = True,
) -> Result:
    """Prepare an editable print bed and check spacing, overlap, edge margin and build height.

    Args:
        models: instance name to solid or assembly reference. Repeat a reference for copies.
        placements: per instance, part for assemblies, face down, rotate_deg [x,y,z], at_mm [x,y].
        printer: printer profile for the build volume.
        bed_mm: optional rectangular [width,depth,height] instead of the printer profile.
        gap_mm: minimum XY footprint clearance. Touching is always flagged.
        edge_mm: minimum distance to each bed edge.
        rotate: allow an extra quarter turn when arranging automatically.

    Notes:
        Omit every at_mm for shelf packing. Otherwise set every footprint centre from the lower left.
        Assembly parts use their local frames. A planar face can face down, then turn about Z.
        Inspect ready before slicing models.out. Checks concern geometry, excluding supports and travel.
    """
    from cad_for_ai.kernel.plate import Bed
    from cad_for_ai.lib.prep.plate import build_plate, edit_settings

    bed = Bed.create(bed_mm if bed_mm is not None else ctx.profile(printer)["bed_mm"], gap_mm, edge_mm)
    assembly, layout = build_plate(
        {name: ctx.load(ref) for name, ref in models.items()},
        placements if placements is not None else {},
        bed,
        rotate=rotate,
        ctx=ctx,
    )
    edits = edit_settings(layout)
    rows = [[key, item["at_mm"], item["rotate_deg"], layout.positions[key]["size_mm"]] for key, item in edits.items()]
    ready = not layout.issues
    return Result(
        data={
            "ready": ready,
            "bed_mm": list(bed.dimensions),
            "gap_mm": bed.gap,
            "edge_mm": bed.edge,
            "min_gap_mm": layout.min_gap_mm,
            "min_edge_mm": layout.min_edge_mm,
            "placed": {"cols": ["name", "at_mm", "rotate_deg", "size_mm"], "rows": rows},
            "issues": {
                "cols": ["kind", "parts", "shortfall_mm", "overlap_mm2", "message"],
                "rows": [
                    [issue["kind"], issue["parts"], issue["shortfall_mm"], issue.get("overlap_mm2"), issue["message"]]
                    for issue in layout.issues
                ],
            },
        },
        checks=[Check("print.plate_ready", ready, True, "==", why="bed fit and projected spacing")],
        models={"out": assembly},
        summary=f"{len(rows)} parts on one plate, "
        + ("spacing and volume pass" if ready else layout.issues[0]["message"])[:125],
        method="exact_mesh",
        accuracy={"abs_mm": 1e-6},
    )
