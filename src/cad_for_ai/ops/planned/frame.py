"""Reserved contract of the frame namespace (section 2.1: structural frames and weldments)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Point3, ProfileRef


@interface(
    "frame.member",
    version="1.0.0",
    produces="brep",
    returns={
        "length_mm": Metric("mm", "length along the path", priority=0),
        "mass_g": Metric("g", "member mass", priority=0),
        "cut_angles_deg": Metric("deg", "mitre angle at each end", shape="list"),
    },
    acceptance=[
        Case(
            params={
                "path_mm": [[0, 0, 0], [1000, 0, 0]],
                "profile": "square_tube_20x20x2",
                "material": "material:steel_generic",
            },
            expect={"length_mm": (1000.0, 1e-9), "mass_g": (1130.4, 1e-6)},
            derivation="1000 mm of a 20 x 20 x 2 square tube in steel: (400 - 256) mm2 x 1000 mm x 7.85 g/cm3",
        )
    ],
)
def member(ctx: Ctx, path_mm: list[Point3], profile: str, material: ProfileRef) -> Result:
    """A structural member swept along a path, with its mass and end cut angles.

    Args:
        path_mm: polyline of the member's axis.
        profile: section designation, e.g. square_tube_20x20x2 (outer x outer x wall, mm).
        material: material profile (density_g_cm3).

    Notes:
        Produces a B-rep solid. Reserved contract.
    """
