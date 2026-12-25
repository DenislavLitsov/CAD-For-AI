"""Divide oversized parts into printable pieces and produce local support blockers."""

from __future__ import annotations

from typing import Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import register_error
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import EntitySel, MeshIn, NonNegLength, PosLength, ProfileRef

register_error(
    "W_PRINT_LOOSE_BODIES",
    exit=0,
    fix="print and join each body on its own, or turn the model so that the cuts fall elsewhere",
    doc="print.split_for_bed: a part consists of several separate bodies",
)
register_error(
    "W_PRINT_ONE_DOWEL",
    exit=0,
    fix="use a smaller dowel_mm, or hold the parts straight while the glue sets",
    doc="print.split_for_bed: a glue joint has room for one dowel only, so it can turn about it",
)
register_error(
    "W_PRINT_NO_DOWEL",
    exit=0,
    fix="use a smaller dowel_mm, or align the parts there by hand",
    doc="print.split_for_bed: a glue joint has no room for a dowel",
    critical=True,
    marker="joint without dowel",
)


@op(
    "print.split_for_bed",
    version="1.0.0",
    returns={
        "parts": Metric("count", "pieces the model is cut into", priority=0),
        "volume_mm3": Metric("mm3", "summed volume of the parts after drilling, excluding pins", priority=0),
        "input_volume_mm3": Metric("mm3", "volume before splitting"),
        "socket_volume_mm3": Metric("mm3", "material removed for dowels"),
        "cuts": Metric("table", "face name, axis and coordinate of each cut", shape="table"),
        "pieces": Metric("table", "part name, rotation for placement, turned size and volume", shape="table"),
        "bodies": Metric("count", "separate bodies of each part, in the order of pieces", shape="list"),
        "pins": Metric(
            "table",
            "pin, neighbouring parts, axis, centre, diameter, length, socket depth and radial clearance",
            shape="table",
        ),
    },
    produces="mesh",
    acceptance=[
        Case(
            {"model": "fixture:box:x_mm=400,y_mm=40,z_mm=10"},
            {"parts": (2.0, 0.0), "volume_mm3": (160000.0, 1e-9)},
            "volume conserved: 400 x 40 x 10; 400 mm over a 220 (or 250) mm bed -> ceil(400 / 220) = 2 pieces",
        )
    ],
    stability="stable",
    cost="slow",
    errors=["E_TOO_LARGE", "E_PROFILE_INVALID", "E_GEOM_OP_FAILED", "E_PARAM_RANGE", "E_GEOM_EMPTY"],
    keywords=["split model", "oversized part", "bed size", "dowel", "glue pins", "divide for printing"],
    validated_by=[
        "tests/ops/print/test_prepare.py::test_two_halves",
        "tests/ops/print/test_prepare.py::test_dowel",
        "tests/ops/print/test_prepare.py::test_grid",
        "tests/ops/print/test_split_dowels.py::test_every_cut_of_a_bar_gets_two_dowels",
        "tests/ops/print/test_split_dowels.py::test_every_loose_leg_gets_its_own_dowels",
        "tests/ops/print/test_split_dowels.py::test_two_dowels_far_apart",
        "tests/ops/print/test_split_dowels.py::test_a_slanted_bar_gets_the_dowels_it_has_room_for",
        "tests/ops/print/test_split_dowels.py::test_a_loose_body_without_room_is_named",
        "tests/ops/print/test_split_dowels.py::test_a_cut_between_separate_solids_needs_no_dowel",
    ],
    accepts=("mesh", "brep"),
)
def split_for_bed(
    ctx: Ctx,
    model: MeshIn,
    printer: ProfileRef = "printer:fdm_generic_0.4",
    joint: Literal["flat", "dowel"] = "flat",
    dowel_mm: PosLength = 3,
    clearance_mm: NonNegLength = 0.15,
) -> Result:
    """Cut a model too large for the bed into pieces that fit, with glue joints.

    Args:
        model: the part (a B-rep is tessellated).
        printer: printer profile whose bed_mm the pieces must fit.
        joint: flat cut faces, or two dowel holes in each glued face (pins printed separately).
        dowel_mm: pin diameter for dowel joints.
        clearance_mm: radial gap around a pin.

    Notes:
        Tries equal-spaced XYZ grids in order of fewest planes. Up to 128 pieces and 256 grids.
        Keep original coordinates. Use pieces.rotate_deg with print.place on each part.
        Dowel holes reduce material. Print pin models separately. Test the clearance before assembly.
        A cut can leave several loose bodies in one part (see bodies). Each gets its own two dowels. A warning
        names joints with room for one dowel or none. A cut without any dowel is an error, unless it only passes
        between separate solids.
    """
    from cad_for_ai.lib.prep.divide import split

    source = ctx.load(model, "mesh")
    models, data = split(ctx, source, ctx.profile(printer)["bed_mm"], joint, float(dowel_mm), float(clearance_mm))
    return Result(
        data=data, models=models, summary=_split_summary(data, joint), method="exact_mesh", accuracy={"rel": 1e-7}
    )


def _split_summary(data: dict[str, Any], joint: str) -> str:
    """Parts, cuts, dowels and loose bodies in one line."""
    if data["parts"] == 1:
        turn = data["pieces"]["rows"][0][1]
        return "1 part: the model fits the bed" + (f" turned {turn:g} deg" if turn else "") + ", nothing was cut"
    cuts, pins = data["cuts"]["rows"], data["pins"]["rows"]
    text = f"{data['parts']} parts from {len(cuts)} cut{'s' if len(cuts) > 1 else ''}, "
    text += f"{len(pins)} dowel{'' if len(pins) == 1 else 's'}" if joint == "dowel" else "flat joints"
    joined = {(pin[3], pin[4]["xyz".index(pin[3])]) for pin in pins}
    free = sum((axis, at) not in joined for _, axis, at in cuts) if joint == "dowel" else 0
    if free:  # a cut without a dowel through anything else is an error
        text += f"; {free} cut{' passes' if free == 1 else 's pass'} between separate solids"
    loose = [(f"part{i}", n) for i, n in enumerate(data["bodies"], 1) if n > 1]
    if len(loose) == 1:
        text += f"; {loose[0][0]} is {loose[0][1]} loose bodies"
    elif loose:
        text += f"; {len(loose)} parts are several loose bodies"
    return text


@op(
    "print.support_blocker",
    version="1.0.0",
    returns={
        "zones": Metric("count", "blocker zones made", priority=0),
        "volume_mm3": Metric("mm3", "volume of the blocker zones", priority=0),
    },
    produces="mesh",
    acceptance=[
        Case(
            {"model": "fixture:cube", "region": "all"},
            {"zones": (1.0, 0.0), "volume_mm3": (1000.0, 1e-9)},
            "a blocker box around the whole 10 mm cube: one modifier zone of 10^3 = 1000 mm3",
        )
    ],
    stability="stable",
    cost="slow",
    errors=["E_PARAM_TYPE", "E_PARAM_RANGE", "E_REF_NOT_FOUND", "E_GEOM_EMPTY", "E_TOO_LARGE"],
    keywords=["support blocker", "no supports", "disable support", "modifier", "exclude supports", "3mf"],
    validated_by=[
        "tests/ops/print/test_prepare.py::test_blockers",
        "tests/ops/print/test_prepare.py::test_blocker_of_a_hollow_reaches_its_roof",
        "tests/ops/print/test_prepare.py::test_blocker_leaves_the_neighbours_alone",
        "tests/ops/print/test_prepare.py::test_blocker_of_a_face_that_is_flat_only_to_rounding",
        "tests/ops/print/test_prepare.py::test_qualified_region",
        "tests/ops/slice/test_run.py::test_support_blockers_follow_parent",
    ],
    accepts=("mesh", "brep"),
)
def support_blocker(ctx: Ctx, model: MeshIn, region: EntitySel) -> Result:
    """A slicer modifier zone where no support may be generated.

    Args:
        model: the part (a B-rep is tessellated).
        region: faces or bodies whose bounding box the blocker covers.

    Notes:
        Each connected region gets a box in source coordinates. A slicer cuts every layer at its middle, so the
        box of faces reaches 0.5 mm above the highest one that looks down (the roof of a slot or hole). It is at
        least 1 mm thick across a flat selection. A whole body gets its own bounding box.
        Pass models.zone_1 and other returned references to slice.run support_blockers on the same input.
    """
    from cad_for_ai.lib.pip.blockers import blockers

    source = ctx.load(model, "mesh")
    models = blockers(ctx, source, region)
    for code in ("W_INTENT_LOST", "W_TAG_LOST"):
        ctx.resolve_warning(code, "zone models are slicer modifier meshes; the model keeps its intents and tags")
    return Result(
        data={"zones": len(models), "volume_mm3": sum(z.volume_mm3() for z in models.values())},
        models=models,
        method="exact_mesh",
        accuracy={"rel": 1e-9},
    )
