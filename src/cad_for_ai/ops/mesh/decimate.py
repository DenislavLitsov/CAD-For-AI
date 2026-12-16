"""mesh.decimate: fewer triangles within a tolerance or to a target count, Hausdorff measured (section 8.5)."""

from __future__ import annotations

import math

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PosLength, SurfaceIn


@op(
    "mesh.decimate",
    version="1.0.0",
    produces="mesh",
    accepts=("mesh", "surface", "brep"),
    returns={
        "tris_before": Metric("count", "triangles of the input", priority=0),
        "tris_after": Metric("count", "triangles of the result", priority=0),
        "hausdorff_mm": Metric("mm", "symmetric Hausdorff distance input <-> result (20k samples a side)", priority=0),
        "steps": Metric("count", "simplify or collapse passes (tol_mm), bisection steps (target_tris)", priority=2),
    },
    exclusive=[("tol_mm", "target_tris")],
    cost="slow",
    stability="stable",
    errors=("E_GEOM_OP_FAILED",),
    keywords=("simplify", "reduce triangles", "lod", "polygon reduction", "lighter mesh", "optimize mesh"),
    validated_by=(
        "tests/ops/mesh/test_decimate.py::test_sphere_within_tolerance",
        "tests/ops/mesh/test_decimate.py::test_target_tris_by_bisection",
        "tests/ops/mesh/test_decimate.py::test_open_surface_keeps_its_boundary",
        "tests/ops/mesh/test_decimate.py::test_attributes_survive",
    ),
    examples=[Example({"model": "fixture:sphere", "tol_mm": 0.05}, expect={"tris_before": (5040, 0)})],
)
def decimate(ctx: Ctx, model: SurfaceIn, tol_mm: PosLength | None = None, target_tris: int | None = None) -> Result:
    """Reduce triangles within a tolerance or to a target count; reports the Hausdorff distance.

    Args:
        model: a mesh, a surface (open edges and label borders kept) or a brep (the result is then a mesh).
        tol_mm: largest deviation; the measured Hausdorff distance stays within it.
        target_tris: largest triangle count; unreachable: E_GEOM_OP_FAILED with the count reached as retry.

    Notes:
        Labels, UVs, colours and materials are kept. hausdorff_mm is measured on 20k samples a side.
    """
    from cad_for_ai.lib.meshops import decimate as dec

    if tol_mm is None and target_tris is None:
        raise CadError(
            "E_PARAM_MISSING", "pass tol_mm or target_tris", "tol_mm=0.05 keeps within 0.05 mm", retry={"tol_mm": 0.05}
        )
    if target_tris is not None and target_tris < 4:
        raise CadError("E_PARAM_RANGE", "target_tris must be >= 4", "pass target_tris >= 4", param="target_tris")
    src = ctx.load(model)
    if src.kind == "brep":
        src = ctx.load(src, "mesh")
    if src.kind == "mesh":
        before = src.tris()  # type: ignore[attr-defined]
        if tol_mm is not None:
            out, h, steps = dec.simplify_to_tol(src, float(tol_mm))
        else:
            out, steps, _ = dec.simplify_to_count(src, int(target_tris))  # type: ignore[arg-type]
            va, ta, _ = src.arrays()  # type: ignore[attr-defined]
            vb, tb, _ = out.arrays()
            h = dec.hausdorff(va, ta, vb, tb)[0]
        after = out.tris()
        area = src.area_mm2()  # type: ignore[attr-defined]
    elif src.kind == "surface":
        before = len(src.tris)  # type: ignore[attr-defined]
        if tol_mm is not None:
            out, h, steps, nodes_dropped = dec.surface_to_tol(src, float(tol_mm))
        else:
            out, nodes_dropped = dec.decimate_surface(src, None, target_tris)
            if len(out.tris) > int(target_tris):  # type: ignore[arg-type]
                raise CadError(
                    "E_GEOM_OP_FAILED",
                    f"edge collapse stops at {len(out.tris)} triangles (open edges, label borders and their corners "
                    f"stay); target_tris {target_tris} is too low",
                    f"use target_tris >= {len(out.tris)}",
                    param="target_tris",
                    retry={"target_tris": len(out.tris)},
                )
            h = dec.hausdorff(src.verts, src.tris, out.verts, out.tris)[0]  # type: ignore[attr-defined]
            steps = 1
        if nodes_dropped:
            ctx.warn("W_ATTRIBUTES_LOST", "mesh.decimate: scene nodes dropped (their triangle ranges changed)")
        after = len(out.tris)  # type: ignore[attr-defined]
        area = src.area_mm2()  # type: ignore[attr-defined]
    else:
        raise CadError("E_KERNEL_MISMATCH", f"cannot decimate a {src.kind}", "pass a mesh, surface or brep")
    # the sampled maximum misses the true one by at most the sample spacing (rounded up to 2 digits: still a bound)
    spacing = math.sqrt(max(area, 1e-12) / dec.HAUSDORFF_SAMPLES)
    step = 10.0 ** (math.floor(math.log10(spacing)) - 1)
    spacing = float(f"{math.ceil(spacing / step - 1e-9) * step:.2g}")
    return Result(
        data={"tris_before": int(before), "tris_after": int(after), "hausdorff_mm": float(h), "steps": int(steps)},
        models={"out": out},
        method="sampled",
        accuracy={"abs_mm": spacing},
    )
