"""Reserved contracts of the print namespace: typed signatures with one analytic acceptance case each; calling them
gives E_NOT_IMPLEMENTED with the plugin command."""

from __future__ import annotations

from typing import Any, Literal

from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.types import EntitySel, MeshIn, ProfileRef


@interface(
    "print.split_for_bed",
    version="1.0.0",
    returns={
        "parts": Metric("count", "pieces the model is cut into", priority=0),
        "volume_mm3": Metric("mm3", "summed volume of the pieces (the model's)", priority=0),
    },
    produces="mesh",
    acceptance=[
        Case(
            {"model": "fixture:box:x_mm=400,y_mm=40,z_mm=10"},
            {"parts": (2.0, 0.0), "volume_mm3": (160000.0, 1e-9)},
            "volume conserved: 400 x 40 x 10; 400 mm over a 220 (or 250) mm bed -> ceil(400 / 220) = 2 pieces",
        )
    ],
)
def split_for_bed(
    model: MeshIn, printer: ProfileRef = "printer:fdm_generic_0.4", joint: Literal["flat", "dowel"] = "flat"
) -> Any:
    """Cut a model too large for the bed into pieces that fit, with glue joints (planned).

    Args:
        model: the part (a B-rep is tessellated).
        printer: printer profile whose bed_mm the pieces must fit.
        joint: flat cut faces, or dowel holes in each cut face (pins printed separately).

    Notes:
        Cuts across the longest axis at the fewest planes that make every piece fit (print.place's fit test); each
        piece is models.part<k> with its cut faces named <feature>.cut[<k>].
    """


@interface(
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
)
def support_blocker(model: MeshIn, region: EntitySel) -> Any:
    """A slicer modifier zone where no support may be generated (planned).

    Args:
        model: the part (a B-rep is tessellated).
        region: faces or bodies whose bounding box the blocker covers.

    Notes:
        Like print.zones, the zone is returned as models.zone_<k> with role "modifier" and settings
        {"enable_support": false}; slice.run passes it to the slicer.
    """
