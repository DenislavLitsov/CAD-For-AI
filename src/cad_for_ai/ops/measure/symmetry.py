"""measure.symmetry: mirror planes and rotation axes of a solid, scored by the distance to its image."""

from __future__ import annotations

from typing import Annotated, Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PosLength, Range, SolidIn

_TESTS = "tests/ops/measure/test_symmetry.py::"


@op(
    "measure.symmetry",
    version="1.0.0",
    returns={
        "planes": Metric("table", "mirror planes: normal, offset_mm (along the normal), score_mm", "table", priority=0),
        "axes": Metric("table", "rotation axes: axis, point_mm, order (0 = any angle)", "table", priority=0),
    },
    accepts=("mesh", "brep"),
    cost="slow",
    stability="stable",
    errors=("E_KERNEL_MISMATCH", "E_GEOM_EMPTY"),
    keywords=("mirror", "symmetric", "symmetry plane", "rotational symmetry", "axis", "fold", "balanced"),
    validated_by=(
        _TESTS + "test_box_has_three_planes",
        _TESTS + "test_hexagonal_prism_planes_and_axis",
        _TESTS + "test_l_bracket_has_one_plane",
        _TESTS + "test_brep_cylinder_is_continuous",
        _TESTS + "test_tolerance_controls_acceptance",
        _TESTS + "test_principal_planes_come_first",
        _TESTS + "test_fine_polygon_orders",
    ),
    examples=[
        Example(
            {"model": "fixture:box"},
            expect={
                "axes[0].order": (2, 0),
                "axes[1].order": (2, 0),
                "axes[2].order": (2, 0),
                "planes[2].offset_mm": (15, 1e-7),
                "planes[0].score_mm": (0, 1e-7),
            },
            note="a 10 x 20 x 30 box: three mirror planes and three 2-fold axes through its centre (0, 0, 15)",
        )
    ],
)
def symmetry(
    ctx: Ctx,
    model: SolidIn,
    max_planes: Annotated[int, Range(ge=0, le=64)] = 7,
    tol_mm: PosLength = 0.01,
) -> Result:
    """Mirror planes and rotation axes of a solid, scored by the distance to its mirror image.

    Args:
        model: the solid (a B-rep is tessellated; its tolerance adds twice the chord tolerance).
        max_planes: planes listed at most, best scores first.
        tol_mm: largest Hausdorff distance between the surface and its image that still counts as symmetric.

    Notes:
        Planes pass through the volume centroid with normals along principal axes of inertia (or, for equal
        moments, hull-face normals and their bisectors). score_mm is the largest distance from mirrored samples and
        vertices to the surface. Rotation order n: turns by k 2 pi / n (k = 1, 2, 4, ...) within tol_mm (n <= 360).
    """
    import numpy as np

    from cad_for_ai.lib.measure import symmetry as ls
    from cad_for_ai.lib.measure.deviation import sig2_up

    loaded = ctx.load(model)
    if loaded.kind == "brep":
        from cad_for_ai.kernel import convert

        mesh = convert.to_mesh(
            loaded,
            tol_mm=float(ctx.settings.tess_tol_mm),
            angle_deg=float(ctx.settings.tess_angle_deg),
            max_tris=int(ctx.settings.max_tris),
            ctx=ctx,
        )
        tess = mesh.provenance.tess if mesh.provenance is not None else None
        chord = float(tess["tol_mm"]) if tess and "tol_mm" in tess else float(ctx.settings.tess_tol_mm)
        rel = 1e-3
    elif loaded.kind == "mesh":
        mesh, chord, rel = loaded, 0.0, 1e-4
    else:
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"measure.symmetry measures solids, not a {loaded.kind} model",
            "pass a mesh or B-rep",
            param="model",
        )
    verts, tris, _ = mesh.arrays()
    tol = float(tol_mm) + 2.0 * chord
    try:
        sym = ls.find_symmetry(verts, tris, tol_mm=tol, max_planes=int(max_planes), degenerate_rel=rel)
    except ValueError as exc:
        raise CadError("E_GEOM_EMPTY", f"measure.symmetry: {exc}", "pass a closed solid", param="model") from exc
    plane_rows, axis_rows = ls.rows(sym)
    data: dict[str, Any] = {
        "planes": {"cols": ["normal", "offset_mm", "score_mm"], "rows": plane_rows},
        "axes": {"cols": ["axis", "point_mm", "order"], "rows": axis_rows},
    }
    top = max((r[2] for r in axis_rows), default=0)
    any_angle = any(r[2] == 0 for r in axis_rows)
    order_txt = "any-angle axis" if any_angle else (f"{top}-fold axis" if top else "no axis")
    c = [float(x) + 0.0 for x in np.round(sym.centroid, 3)]
    planes_txt = f"{len(plane_rows)} mirror plane{'s' if len(plane_rows) != 1 else ''}"
    axes_txt = f"{len(axis_rows)} ax{'es' if len(axis_rows) != 1 else 'is'}"
    summary = f"{planes_txt}, {axes_txt} (highest: {order_txt}) through {c}"
    accuracy = {"abs_mm": sig2_up(max(tol, 1e-6))}
    return Result(data=data, summary=summary[:160], method="sampled", accuracy=accuracy)
