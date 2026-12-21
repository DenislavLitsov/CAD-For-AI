"""Edit a named planar face, fill or thicken a surface, and round one tangent contour."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn, EdgeSel, Length, Lengths, OneFace, PosLength

_V = {"volume_mm3": Metric("mm3", "volume of the result", priority=0)}
_ERRORS = ("E_GEOM_OP_FAILED", "E_GEOM_EMPTY", "E_PARAM_TYPE", "E_PARAM_RANGE", "E_REF_NOT_FOUND", "E_KERNEL_MISMATCH")


def _solid(out: Any) -> Result:
    from cad_for_ai.lib.part import features

    return Result(
        data={"volume_mm3": features.volume_of(out.shape)},
        models={"out": out},
        method="exact_brep",
        accuracy=dict(features.ACCURACY),
    )


@op(
    "part.move_face",
    version="1.0.0",
    returns=_V,
    produces="brep",
    requires=("brep",),
    cost="slow",
    stability="stable",
    errors=_ERRORS,
    keywords=("direct edit", "extend", "resize", "shift plane"),
    validated_by=(
        "tests/ops/part/test_direct.py::test_move_face",
        "tests/ops/part/test_direct.py::test_move_face_errors",
    ),
    acceptance=[
        Case(
            {"model": "fixture:part_plate", "face": "plate.end", "distance_mm": 2},
            {"volume_mm3": (24000.0, 1e-6)},
            "plate.end of the 60 x 40 x 8 plate moved by +2 along its normal: 60 x 40 x 10 = 24000",
        )
    ],
)
def move_face(ctx: Ctx, model: BrepIn, face: OneFace, distance_mm: Length) -> Result:
    """Move a planar face along its normal and let the neighbours follow.

    Args:
        model: the solid.
        face: one planar face.
        distance_mm: distance along the outward normal (negative: into the material).

    Notes:
        The selected plane moves along its outward normal. Neighbours are trimmed or extended.
        An offset that loses the selected plane or a solid fails. Zero keeps the shape.
    """
    from cad_for_ai.lib.part import direct, features

    base = features.load_brep(ctx, model)
    sel = features.selected(ctx, face, base, "face", "face", one=True)
    return _solid(direct.move_face(ctx, base, sel.ids[0], float(distance_mm)))


@op(
    "part.surface_fill",
    version="1.0.0",
    returns={
        "area_mm2": Metric("mm2", "area of the filled surface", priority=0),
        "bodies": Metric("count", "solid bodies after sewing", priority=0),
        "open_edges": Metric("count", "free edges remaining on the output surface"),
    },
    produces="brep",
    requires=("brep",),
    cost="slow",
    stability="stable",
    errors=_ERRORS,
    keywords=("patch", "cap", "close gap", "open shell"),
    validated_by=(
        "tests/ops/part/test_direct.py::test_surface_fill",
        "tests/ops/part/test_direct.py::test_surface_fill_errors",
    ),
    acceptance=[
        Case(
            {"boundary": "fixture:part_rect:w_mm=10,h_mm=10::all"},
            {"area_mm2": (100.0, 1e-6)},
            "a planar 10 x 10 square boundary fills with its plane: 10 x 10 = 100",
        )
    ],
)
def surface_fill(ctx: Ctx, boundary: EdgeSel, model: BrepIn | None = None) -> Result:
    """Fill a closed boundary of edges with a smooth surface patch.

    Args:
        boundary: closed chain of edges (sketch entities or model edges).
        model: the B-rep the boundary belongs to, sewn to the patch when given.

    Notes:
        Use sketch::all for a standalone patch. With model, select a loop of free edges.
        A closed shell becomes a solid. A curved patch matches positions without a tangency guarantee.
    """
    from cad_for_ai.lib.part import direct, features

    base = features.load_brep(ctx, model) if model is not None else None
    out, area = direct.fill(ctx, boundary, base)
    data = {"area_mm2": area, "bodies": features.solid_count(out), "open_edges": features._free_edge_count(out.shape)}
    return Result(data=data, models={"out": out}, method="brep_surface_fill", accuracy=dict(features.ACCURACY))


@op(
    "part.thicken",
    version="1.0.0",
    returns=_V,
    produces="brep",
    requires=("brep",),
    cost="slow",
    stability="stable",
    errors=_ERRORS,
    keywords=("surface offset", "wall thickness", "symmetric", "open shell"),
    validated_by=("tests/ops/part/test_direct.py::test_thicken", "tests/ops/part/test_direct.py::test_thicken_errors"),
    acceptance=[
        Case(
            {"model": "fixture:part_face:w_mm=20,h_mm=30", "thickness_mm": 2},
            {"volume_mm3": (1200.0, 1e-6)},
            "a 20 x 30 planar face thickened by 2: 20 x 30 x 2 = 1200",
        )
    ],
)
def thicken(ctx: Ctx, model: BrepIn, thickness_mm: PosLength, both: bool = False) -> Result:
    """Thicken a face or open shell into a solid of constant thickness.

    Args:
        model: faces or an open shell.
        thickness_mm: thickness along the face normals.
        both: thicken thickness_mm / 2 to each side.

    Notes:
        Use a single face or connected open shell. The total thickness stays the same with both=true.
        Inspect tight corners and curved regions for offset conflicts.
    """
    from cad_for_ai.lib.part import direct, features

    base = features.load_brep(ctx, model)
    return _solid(direct.thicken(ctx, base, float(thickness_mm), both))


@op(
    "part.variable_fillet",
    version="1.0.0",
    returns=_V,
    produces="brep",
    requires=("brep",),
    cost="slow",
    stability="stable",
    errors=_ERRORS,
    keywords=("variable radius", "round", "blend", "taper"),
    validated_by=(
        "tests/ops/part/test_direct.py::test_variable_fillet",
        "tests/ops/part/test_direct.py::test_variable_fillet_errors",
    ),
    acceptance=[
        Case(
            {"model": "fixture:box:kernel=brep", "edge": "box.side[+x]^box.side[+y]", "radii_mm": [2, 2]},
            {"volume_mm3": (6000.0 - 4.0 * (1.0 - 0.7853981633974483) * 30.0, 1e-6)},
            "radii [2, 2] on the 30 mm edge of the 10 x 20 x 30 box removes r^2 (1 - pi/4) L = 25.752, as part.fillet",
        )
    ],
)
def variable_fillet(ctx: Ctx, model: BrepIn, edge: EdgeSel, radii_mm: Lengths) -> Result:
    """Round an edge with a radius that varies along it.

    Args:
        model: the solid.
        edge: the edge (or chain of tangent edges) to round.
        radii_mm: radii spaced evenly from the edge's start to its end (two values: a linear ramp).

    Notes:
        One seed follows its full tangent contour in kernel order. Use 2 to 256 positive radii.
        Additional stations interpolate smoothly. On a closed loop the first and last radii must match.
    """
    from cad_for_ai.lib.part import direct, features

    base = features.load_brep(ctx, model)
    sel = features.selected(ctx, edge, base, "edge", "edge")
    return _solid(direct.variable_fillet(ctx, base, list(sel.ids), [float(r) for r in radii_mm]))
