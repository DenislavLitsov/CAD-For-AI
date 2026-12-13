"""Reserved contracts of the arch namespace (section 2.1: architecture and BIM elements as exact solids)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn, Point2, PosLength, Ratio, SolidIn


@interface(
    "arch.wall",
    version="1.0.0",
    produces="brep",
    returns={
        "volume_mm3": Metric("mm3", "wall volume", priority=0),
        "length_mm": Metric("mm", "length of the wall's centre line", priority=0),
    },
    acceptance=[
        Case(
            params={"path_mm": [[0, 0], [1000, 0]], "height_mm": 2500, "thickness_mm": 200},
            expect={"volume_mm3": (5.0e8, 1e-9), "length_mm": (1000.0, 1e-9)},
            derivation="a straight wall: 1000 x 200 x 2500 = 5.0e8 mm3",
        )
    ],
)
def wall(ctx: Ctx, path_mm: list[Point2], height_mm: PosLength, thickness_mm: PosLength) -> Result:
    """A wall along a centre-line polyline, mitred at the corners.

    Args:
        path_mm: centre line of the wall in plan (x, y).
        height_mm: wall height from z = 0.
        thickness_mm: wall thickness, centred on the path.

    Notes:
        Produces a B-rep solid. Reserved contract.
    """


@interface(
    "arch.slab",
    version="1.0.0",
    produces="brep",
    returns={
        "area_mm2": Metric("mm2", "plan area of the slab", priority=0),
        "volume_mm3": Metric("mm3", "slab volume", priority=0),
    },
    acceptance=[
        Case(
            params={"outline_mm": [[0, 0], [10000, 0], [10000, 8000], [0, 8000]], "thickness_mm": 200},
            expect={"area_mm2": (8.0e7, 1e-9), "volume_mm3": (1.6e10, 1e-9)},
            derivation="a 10 x 8 m slab 200 thick: 10000 x 8000 x 200 = 1.6e10 mm3",
        )
    ],
)
def slab(ctx: Ctx, outline_mm: list[Point2], thickness_mm: PosLength) -> Result:
    """A floor or roof slab from its plan outline.

    Args:
        outline_mm: plan outline (x, y), any orientation.
        thickness_mm: slab thickness, downwards from z = 0.

    Notes:
        Produces a B-rep solid. Reserved contract.
    """


@interface(
    "arch.opening",
    version="1.0.0",
    produces="brep",
    returns={"removed_mm3": Metric("mm3", "volume cut out of the wall", priority=0)},
    acceptance=[
        Case(
            params={
                "wall": "fixture:box:x_mm=3000,y_mm=200,z_mm=2500,kernel=brep",
                "at_mm": [0, 0],
                "width_mm": 900,
                "height_mm": 2100,
            },
            expect={"removed_mm3": (3.78e8, 1e-9)},
            derivation="a 900 x 2100 door through a 200 thick wall: 900 x 2100 x 200 = 3.78e8 mm3",
        )
    ],
)
def opening(ctx: Ctx, wall: BrepIn, at_mm: Point2, width_mm: PosLength, height_mm: PosLength) -> Result:
    """Cut a door or window opening through a wall.

    Args:
        wall: the wall solid.
        at_mm: centre of the opening along the wall (from the wall's middle) and its sill height.
        width_mm: opening width.
        height_mm: opening height above the sill.

    Notes:
        Produces the cut B-rep. Reserved contract.
    """


@interface(
    "arch.stair",
    version="1.0.0",
    produces="brep",
    returns={
        "risers": Metric("count", "number of risers", priority=0),
        "riser_mm": Metric("mm", "height of each riser", priority=0),
        "run_mm": Metric("mm", "horizontal length of the flight"),
    },
    acceptance=[
        Case(
            params={"total_rise_mm": 2800, "max_riser_mm": 180, "tread_mm": 280, "width_mm": 1000},
            expect={"risers": (16, 0.0), "riser_mm": (175.0, 1e-9)},
            derivation="ceil(2800 / 180) = 16 risers of 2800 / 16 = 175 mm",
        )
    ],
)
def stair(
    ctx: Ctx, total_rise_mm: PosLength, max_riser_mm: PosLength, tread_mm: PosLength, width_mm: PosLength
) -> Result:
    """A straight stair flight with equal risers no higher than a maximum.

    Args:
        total_rise_mm: floor-to-floor height.
        max_riser_mm: largest allowed riser.
        tread_mm: tread depth (going).
        width_mm: stair width.

    Notes:
        Produces a B-rep solid. Reserved contract.
    """


@interface(
    "arch.scale_for_print",
    version="1.0.0",
    produces="mesh",
    returns={
        "thickened_walls": Metric("count", "walls thickened to min_wall_mm after scaling", priority=0),
        "min_wall_mm": Metric("mm", "thinnest wall of the scaled model", priority=0),
    },
    acceptance=[
        Case(
            params={"model": "fixture:box:x_mm=5000,y_mm=200,z_mm=2500", "scale_ratio": 0.01, "min_wall_mm": 2.4},
            expect={"thickened_walls": (1, 0.0), "min_wall_mm": (2.4, 1e-6)},
            derivation="a 200 mm wall at 1:100 is 200 x 0.01 = 2.0 mm, thickened to the 2.4 mm minimum",
        )
    ],
)
def scale_for_print(ctx: Ctx, model: SolidIn, scale_ratio: Ratio, min_wall_mm: PosLength) -> Result:
    """Scale a building model for printing and thicken walls that end up too thin.

    Args:
        model: the building model in millimetres.
        scale_ratio: model scale (0.01 for 1:100).
        min_wall_mm: thinnest printable wall after scaling.

    Notes:
        Produces a mesh. Reserved contract.
    """
