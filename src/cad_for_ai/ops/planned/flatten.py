"""Reserved contract of the flatten namespace (section 2.1: developable surfaces and packaging)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import FaceSel, SolidIn


@interface(
    "flatten.surface",
    version="1.0.0",
    produces="flat",
    returns={
        "area_mm2": Metric("mm2", "area of the flat pattern", priority=0),
        "max_strain_pct": Metric("pct", "largest length change of the flattening"),
    },
    acceptance=[
        Case(
            params={"model": "fixture:cylinder:r_mm=10,h_mm=20,kernel=brep", "faces": "cylinder.wall"},
            expect={"area_mm2": (1256.6370614359173, 1e-6), "max_strain_pct": (0.0, 1e-6)},
            derivation="a cylinder wall r10 h20 is developable: a 2 pi 10 x 20 rectangle, strain 0",
        )
    ],
)
def surface(ctx: Ctx, model: SolidIn, faces: FaceSel) -> Result:
    """Flatten faces into a 2D pattern with the strain it needs.

    Args:
        model: the part.
        faces: the faces to flatten (developable faces flatten without strain).

    Notes:
        Produces a flat model (layer OUTLINE). Reserved contract.
    """
