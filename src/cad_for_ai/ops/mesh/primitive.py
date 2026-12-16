"""mesh.primitive: a labelled mesh box, cylinder, sphere, cone, torus or capsule (section 8.5)."""

from __future__ import annotations

import math
from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import NonNegLength, Point3, PosLength

_NEEDS = {
    "box": ("size_mm",),
    "cylinder": ("r_mm", "h_mm"),
    "sphere": ("r_mm",),
    "cone": ("r_mm", "h_mm"),
    "torus": ("r_mm", "minor_r_mm"),
    "capsule": ("r_mm", "h_mm"),
}
_USES = {
    "box": ("size_mm",),
    "cylinder": ("r_mm", "h_mm", "segments"),
    "sphere": ("r_mm", "segments"),
    "cone": ("r_mm", "h_mm", "r2_mm", "segments"),
    "torus": ("r_mm", "minor_r_mm", "segments"),
    "capsule": ("r_mm", "h_mm", "segments"),
}


@op(
    "mesh.primitive",
    version="1.0.0",
    produces="mesh",
    returns={
        "volume_mm3": Metric("mm3", "volume of the tessellated solid", priority=0),
        "area_mm2": Metric("mm2", "surface area of the tessellated solid"),
        "tris": Metric("count", "triangles"),
    },
    cost="instant",
    stability="stable",
    errors=("E_TOO_LARGE",),
    keywords=(
        "cube",
        "create box",
        "solid block",
        "cuboid",
        "cylinder",
        "sphere",
        "cone",
        "torus",
        "capsule",
        "solid",
        "manifold",
    ),
    validated_by=(
        "tests/ops/mesh/test_primitive.py::test_box",
        "tests/ops/mesh/test_primitive.py::test_cylinder",
        "tests/ops/mesh/test_primitive.py::test_cone_torus_capsule",
        "tests/ops/mesh/test_primitive.py::test_sphere",
        "tests/ops/mesh/test_primitive.py::test_cone_wider_at_the_top_and_declared_accuracy",
    ),
    examples=[
        Example({"shape": "box", "size_mm": [10, 20, 30]}, expect={"volume_mm3": (6000.0, 1e-6)}),
        Example(
            {"shape": "cylinder", "r_mm": 5, "h_mm": 20, "segments": 64},
            expect={"volume_mm3": (32 * 25 * math.sin(2 * math.pi / 64) * 20, 1e-6)},
        ),
    ],
)
def primitive(
    ctx: Ctx,
    shape: Literal["box", "cylinder", "sphere", "cone", "torus", "capsule"],
    size_mm: Point3 | None = None,
    r_mm: PosLength | None = None,
    h_mm: PosLength | None = None,
    r2_mm: NonNegLength | None = None,
    minor_r_mm: PosLength | None = None,
    segments: int | None = None,
    center: bool = True,
) -> Result:
    """A labelled mesh box, cylinder, sphere, cone, torus or capsule.

    Args:
        shape: the solid (sizes below).
        size_mm: box edges.
        r_mm: radius (cone: bottom; torus: major).
        h_mm: height (capsule: overall, >= 2 r_mm).
        r2_mm: cone top radius (0 = pointed).
        minor_r_mm: torus tube radius.
        segments: per circle (default from tess_tol_mm).
        center: centred on 0; false: on z = 0.

    Notes:
        Roles as part.primitive; polygon-exact volumes.
    """
    import numpy as np

    from cad_for_ai.lib.meshops import labels as lab

    given = {
        "size_mm": size_mm,
        "r_mm": r_mm,
        "h_mm": h_mm,
        "r2_mm": r2_mm,
        "minor_r_mm": minor_r_mm,
        "segments": segments,
    }
    missing = [k for k in _NEEDS[shape] if given[k] is None]
    if missing:
        raise CadError(
            "E_PARAM_MISSING",
            f"a {shape} needs {', '.join(missing)}",
            f"pass {', '.join(missing)}",
            param=missing[0],
        )
    unused = [k for k, v in given.items() if v is not None and k not in _USES[shape]]
    if unused:
        raise CadError(
            "E_PARAM_CONFLICT",
            f"a {shape} does not use {', '.join(unused)}",
            f"drop {', '.join(unused)} (a {shape} takes {', '.join(_USES[shape])})",
            param=unused[0],
        )
    if size_mm is not None and min(size_mm) <= 0:
        raise CadError(
            "E_PARAM_RANGE", "size_mm must be > 0 in x, y and z", "pass positive edge lengths", param="size_mm"
        )
    if segments is not None and segments < 3:
        raise CadError(
            "E_PARAM_RANGE", f"segments must be >= 3, not {segments}", "pass segments >= 3", param="segments"
        )
    if shape == "capsule" and h_mm is not None and r_mm is not None and h_mm < 2 * r_mm:
        raise CadError(
            "E_PARAM_RANGE",
            f"a capsule needs h_mm >= 2 r_mm ({2 * r_mm:g})",
            "raise h_mm or lower r_mm",
            param="h_mm",
            retry={"h_mm": 2 * r_mm},
        )
    if shape == "torus" and r_mm is not None and minor_r_mm is not None and minor_r_mm >= r_mm:
        raise CadError(
            "E_PARAM_RANGE",
            f"minor_r_mm {minor_r_mm:g} must be < r_mm {r_mm:g} (the tube would cross the axis)",
            "lower minor_r_mm",
            param="minor_r_mm",
        )
    tol = float(getattr(ctx.settings, "tess_tol_mm", 0.01))
    dims = {k: v for k, v in given.items() if v is not None and k != "segments"}
    feature = ctx.feature
    sagitta = 0.0
    if shape == "box":
        names, ids = lab.role_table(feature, lab.BOX_ROLES)
        sx, sy, sz = (float(c) for c in size_mm)  # type: ignore[union-attr]
        verts, tris, labels = lab.box_arrays((-sx / 2, -sy / 2, 0.0), (sx / 2, sy / 2, sz), ids)
    else:
        # the widest circle sets the segment count: the outer rim of a torus, the larger end of a cone
        big = float(r_mm) + float(minor_r_mm or 0.0)  # type: ignore[arg-type]
        if shape == "cone":
            big = max(float(r_mm), float(r2_mm or 0.0))  # type: ignore[arg-type]
        n = int(segments) if segments is not None else lab.sagitta_count(big, tol)
        n_minor = int(segments) if segments is not None else None
        if shape == "torus" and n_minor is None:
            n_minor = lab.sagitta_count(float(minor_r_mm), tol)  # type: ignore[arg-type]
        loops, ids, _ = lab.primitive_parts(shape, dims, n, n_minor)
        limit = int(ctx.settings.max_tris)
        if lab.revolution_tris(loops, n) > limit:  # type: ignore[arg-type]
            lab.check_tris(
                lab.revolution_tris(loops, n),  # type: ignore[arg-type]
                limit,
                what=f"a {shape} with {n} segments",
                param="segments",
                fix="pass fewer segments (or a coarser settings.tess_tol_mm)",
                retry={"segments": _largest_segments(shape, dims, n, limit)},
            )
        names = lab.names_for(feature, ids)
        verts, tris, labels = lab.revolution(loops, n)  # type: ignore[arg-type]
        sagitta = _deviation(shape, dims, n, n_minor, big)
    lo, hi = verts.min(axis=0), verts.max(axis=0)
    if center:
        shift = -(lo + hi) / 2.0
    elif shape == "box":
        shift = -lo
    else:
        shift = np.array([0.0, 0.0, -lo[2]])
    model = lab.mesh_from_arrays(verts + shift, tris, labels, names, feature=feature, what=shape)
    accuracy: dict[str, float] = {"rel": 1e-9}
    if sagitta > 0:
        accuracy["abs_mm"] = sagitta
    return Result(
        data={"volume_mm3": model.volume_mm3(), "area_mm2": model.area_mm2(), "tris": model.tris()},
        models={"out": model},
        method="exact_mesh",
        accuracy=accuracy,
    )


def _deviation(shape: str, dims: dict, n: int, n_minor: int | None, big: float) -> float:
    """Largest distance of the faceted primitive from the ideal surface: the chord sagitta around the axis (on the
    widest circle) plus, for doubly curved surfaces, the sagitta along the meridian (a face centre sits below both
    chords): sphere bands of pi/ceil(n/2), capsule quarter circles in ceil(n/4) steps, torus tube in n_minor."""
    around = big * (1.0 - math.cos(math.pi / n))
    if shape == "sphere":
        return around + float(dims["r_mm"]) * (1.0 - math.cos(math.pi / (2 * max(2, math.ceil(n / 2)))))
    if shape == "capsule":
        return around + float(dims["r_mm"]) * (1.0 - math.cos(math.pi / (4 * max(1, math.ceil(n / 4)))))
    if shape == "torus":
        return around + float(dims["minor_r_mm"]) * (1.0 - math.cos(math.pi / int(n_minor or n)))
    return around


def _largest_segments(shape: str, dims: dict, n: int, limit: int) -> int:
    """The largest segment count (<= n; segments also sets a torus tube) that stays within `limit` triangles."""
    from cad_for_ai.lib.meshops import labels as lab

    lo, hi = 3, max(3, int(n))
    while lo < hi:
        mid = (lo + hi + 1) // 2
        loops = lab.primitive_parts(shape, dims, mid, mid)[0]
        if lab.revolution_tris(loops, mid) <= limit:  # type: ignore[arg-type]
            lo = mid
        else:
            hi = mid - 1
    return lo
