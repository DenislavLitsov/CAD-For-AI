"""Reserved contracts of the part namespace (section 2.1, work_packages.json WP-part "reserved"): typed signatures with
one analytic acceptance case each; calling them gives E_NOT_IMPLEMENTED with the plugin command (section 7.4)."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.types import BrepIn, EdgeSel, Length, Lengths, OneFace, PosLength

_V = {"volume_mm3": Metric("mm3", "volume of the result", priority=0)}


@interface(
    "part.variable_fillet",
    version="1.0.0",
    returns=_V,
    produces="brep",
    requires=("brep",),
    acceptance=[
        Case(
            {"model": "fixture:box:kernel=brep", "edge": "box.side[+x]^box.side[+y]", "radii_mm": [2, 2]},
            {"volume_mm3": (6000.0 - 4.0 * (1.0 - 0.7853981633974483) * 30.0, 1e-6)},
            "radii [2, 2] on the 30 mm edge of the 10 x 20 x 30 box removes r^2 (1 - pi/4) L = 25.752, as part.fillet",
        )
    ],
)
def variable_fillet(model: BrepIn, edge: EdgeSel, radii_mm: Lengths) -> Any:
    """Round an edge with a radius that varies along it (planned).

    Args:
        model: the solid.
        edge: the edge (or chain of tangent edges) to round.
        radii_mm: radii spaced evenly from the edge's start to its end (two values: a linear ramp).
    """


@interface(
    "part.surface_fill",
    version="1.0.0",
    returns={"area_mm2": Metric("mm2", "area of the filled surface", priority=0)},
    produces="brep",
    requires=("brep",),
    acceptance=[
        Case(
            {"boundary": "fixture:part_rect:w_mm=10,h_mm=10::all"},
            {"area_mm2": (100.0, 1e-6)},
            "a planar 10 x 10 square boundary fills with its plane: 10 x 10 = 100",
        )
    ],
)
def surface_fill(boundary: EdgeSel, model: BrepIn | None = None) -> Any:
    """Fill a closed boundary of edges with a smooth surface patch (planned).

    Args:
        boundary: closed chain of edges (sketch entities or model edges).
        model: the B-rep the boundary belongs to, sewn to the patch when given.
    """


@interface(
    "part.thicken",
    version="1.0.0",
    returns=_V,
    produces="brep",
    requires=("brep",),
    acceptance=[
        Case(
            {"model": "fixture:part_face:w_mm=20,h_mm=30", "thickness_mm": 2},
            {"volume_mm3": (1200.0, 1e-6)},
            "a 20 x 30 planar face thickened by 2: 20 x 30 x 2 = 1200",
        )
    ],
)
def thicken(model: BrepIn, thickness_mm: PosLength, both: bool = False) -> Any:
    """Thicken a face or open shell into a solid of constant thickness (planned).

    Args:
        model: faces or an open shell.
        thickness_mm: thickness along the face normals.
        both: thicken thickness_mm / 2 to each side.
    """


@interface(
    "part.move_face",
    version="1.0.0",
    returns=_V,
    produces="brep",
    requires=("brep",),
    acceptance=[
        Case(
            {"model": "fixture:part_plate", "face": "plate.end", "distance_mm": 2},
            {"volume_mm3": (24000.0, 1e-6)},
            "plate.end of the 60 x 40 x 8 plate moved by +2 along its normal: 60 x 40 x 10 = 24000",
        )
    ],
)
def move_face(model: BrepIn, face: OneFace, distance_mm: Length) -> Any:
    """Move a planar face along its normal and let the neighbours follow (direct edit, planned).

    Args:
        model: the solid.
        face: one planar face.
        distance_mm: distance along the outward normal (negative: into the material).
    """
