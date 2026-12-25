"""Generate exact architectural elements and printable scale models."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import AsmIn, BrepIn, Length, Point2, PosLength, Ratio, SolidIn


@op(
    "arch.wall",
    version="1.0.0",
    produces="brep",
    returns={
        "segments": Metric("count", "number of straight segments"),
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
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_KERNEL_MISMATCH",
        "E_MODEL_INVALID",
        "E_GEOM_OP_FAILED",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "W_ESTIMATE",
        "W_NAMES_RESET",
    ],
    keywords=["architecture", "BIM", "building wall", "room", "mitre", "center line"],
    validated_by=["tests/ops/arch/test_building.py::test_wall", "tests/ops/arch/test_building.py::test_invalid"],
    requires=("brep",),
)
def wall(
    ctx: Ctx,
    path_mm: list[Point2],
    height_mm: PosLength,
    thickness_mm: PosLength,
    base_z_mm: Length = 0.0,
) -> Result:
    """A wall along a centre-line polyline, mitred at the corners.

    Args:
        path_mm: centre line of the wall in plan (x, y).
        height_mm: wall height above its base.
        thickness_mm: wall thickness, centred on the path.
        base_z_mm: elevation of the wall base.

    Notes:
        Straight and turning paths are centered on the given plan. Repeat the first point to close a perimeter.
    """
    from cad_for_ai.lib.arch.building import wall as build

    return build(ctx, path_mm, height_mm, thickness_mm, base_z_mm)


@op(
    "arch.slab",
    version="1.0.0",
    produces="brep",
    returns={
        "voids": Metric("count", "number of interior cutouts"),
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
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_KERNEL_MISMATCH",
        "E_MODEL_INVALID",
        "E_GEOM_OP_FAILED",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "W_ESTIMATE",
        "W_NAMES_RESET",
    ],
    keywords=["building slab", "floor plate", "roof", "atrium", "plan polygon"],
    validated_by=["tests/ops/arch/test_building.py::test_slab", "tests/ops/arch/test_building.py::test_invalid"],
    requires=("brep",),
)
def slab(
    ctx: Ctx,
    outline_mm: list[Point2],
    thickness_mm: PosLength,
    voids_mm: list[list[Point2]] | None = None,
    top_z_mm: Length = 0.0,
) -> Result:
    """A floor or roof slab from its plan outline.

    Args:
        outline_mm: plan outline (x, y), any orientation.
        thickness_mm: slab thickness, downwards from the top.
        voids_mm: closed interior outlines to exclude.
        top_z_mm: elevation of the upper face.

    Notes:
        Extrudes down from top_z_mm. Cutouts must be closed within the outline.
    """
    from cad_for_ai.lib.arch.building import slab as build

    return build(ctx, outline_mm, thickness_mm, voids_mm or [], top_z_mm)


@op(
    "arch.opening",
    version="1.0.0",
    produces="brep",
    edits="wall",
    returns={
        "volume_mm3": Metric("mm3", "volume remaining in the wall"),
        "center_mm": Metric("mm", "position of the centre of the cut", shape="vec3"),
        "segment": Metric("count", "zero-based wall segment"),
        "removed_mm3": Metric("mm3", "volume cut out of the wall", priority=0),
    },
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
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_KERNEL_MISMATCH",
        "E_MODEL_INVALID",
        "E_GEOM_OP_FAILED",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "W_ESTIMATE",
        "W_NAMES_RESET",
    ],
    keywords=["doorway", "window opening", "cut a wall", "door sill"],
    validated_by=["tests/ops/arch/test_building.py::test_opening", "tests/ops/arch/test_building.py::test_invalid"],
    requires=("brep",),
    accepts=("brep",),
)
def opening(ctx: Ctx, wall: BrepIn, at_mm: Point2, width_mm: PosLength, height_mm: PosLength) -> Result:
    """Cut a door or window opening through a wall.

    Args:
        wall: the wall solid.
        at_mm: centre of the opening along the wall (from the wall's middle) and its sill height.
        width_mm: opening width.
        height_mm: opening height above the sill.

    Notes:
        The first coordinate is the signed distance from the middle of the entire path. The second is the sill above the wall base.
        The opening must fit on one clear straight segment. Plain rectangular solids use their longer horizontal axis.
    """
    from cad_for_ai.lib.arch.building import opening as build

    return build(ctx, wall, at_mm, width_mm, height_mm)


@op(
    "arch.stair",
    version="1.0.0",
    produces="brep",
    returns={
        "volume_mm3": Metric("mm3", "solid stair volume"),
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
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_KERNEL_MISMATCH",
        "E_MODEL_INVALID",
        "E_GEOM_OP_FAILED",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "W_ESTIMATE",
        "W_NAMES_RESET",
    ],
    keywords=["architectural staircase", "stairs", "risers", "treads", "building"],
    validated_by=["tests/ops/arch/test_building.py::test_stair", "tests/ops/arch/test_building.py::test_invalid"],
    requires=("brep",),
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
        The top tread is included. The solid rises along +X and spans +Y. Verify code and site conditions separately.
    """
    from cad_for_ai.lib.arch.building import stair as build

    return build(ctx, total_rise_mm, max_riser_mm, tread_mm, width_mm)


@op(
    "arch.scale_for_print",
    version="1.0.0",
    produces="mesh",
    derives="model",
    returns={
        "volume_mm3": Metric("mm3", "volume of the print model"),
        "bodies": Metric("count", "final bodies"),
        "parts": Metric("table", "component, scaled and adjusted wall, changed count and method", shape="table"),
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
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_KERNEL_MISMATCH",
        "E_MODEL_INVALID",
        "E_GEOM_OP_FAILED",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "W_ESTIMATE",
        "W_NAMES_RESET",
    ],
    keywords=["architectural model", "3d print a building", "scale model", "thicken walls", "miniature"],
    validated_by=[
        "tests/ops/arch/test_building.py::test_scale_for_print",
        "tests/ops/arch/test_building.py::test_invalid",
    ],
    accepts=("mesh", "brep", "asm"),
    mem_mb=1400,
)
def scale_for_print(ctx: Ctx, model: SolidIn | AsmIn, scale_ratio: Ratio, min_wall_mm: PosLength) -> Result:
    """Scale a building model for printing and thicken walls that end up too thin.

    Args:
        model: a building solid or assembly in millimetres.
        scale_ratio: model scale (0.01 for 1:100).
        min_wall_mm: thinnest printable wall after scaling.

    Notes:
        Known walls are rebuilt around the original centerline. Thin component extents grow about their centers.
        Internal features may require dilation. Inspect parts and recheck openings after scaling. Minimum wall is sampled.
    """
    from cad_for_ai.lib.arch.printing import scale_for_print as build

    return build(ctx, model, scale_ratio, min_wall_mm)
