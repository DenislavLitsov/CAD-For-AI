"""Divide oversized parts into printable pieces and produce local support blockers."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import EntitySel, MeshIn, NonNegLength, PosLength, ProfileRef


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
        joint: flat cut faces, or dowel holes in each cut face (pins printed separately).
        dowel_mm: pin diameter for dowel joints.
        clearance_mm: radial gap around a pin.

    Notes:
        Tries equal-spaced XYZ grids in order of fewest planes. Up to 128 pieces and 256 grids.
        Keep original coordinates. Use pieces.rotate_deg with print.place on each part.
        Dowel holes reduce material. Print pin models separately. Test the clearance before assembly.
    """
    from cad_for_ai.lib.prep.divide import split

    source = ctx.load(model, "mesh")
    models, data = split(ctx, source, ctx.profile(printer)["bed_mm"], joint, float(dowel_mm), float(clearance_mm))
    return Result(data=data, models=models, method="exact_mesh", accuracy={"rel": 1e-7})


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
        Each connected region gets a box in source coordinates. A flat selection spans 1 mm across its plane.
        Pass models.zone_1 and other returned references to slice.run support_blockers on the same input.
    """
    from cad_for_ai.lib.pip.blockers import blockers

    source = ctx.load(model, "mesh")
    models = blockers(ctx, source, region)
    return Result(
        data={"zones": len(models), "volume_mm3": sum(z.volume_mm3() for z in models.values())},
        models=models,
        method="exact_mesh",
        accuracy={"rel": 1e-9},
    )
