"""mesh.smooth: Taubin or normal-based smoothing of a mesh, kept faces pinned (section 8.5)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import FaceSel, MeshIn

MAX_CHANGE_PCT = 2.0  # the check mesh.volume_change_pct warns above this volume change


@op(
    "mesh.smooth",
    version="1.0.0",
    produces="mesh",
    accepts=("mesh", "brep"),
    returns={
        "volume_delta_pct": Metric("pct", "volume change", priority=0),
        "max_move_mm": Metric(
            "mm", "largest vertex move (taubin) or distance of a new vertex from the old surface (normals)", priority=0
        ),
        "tris": Metric("count", "triangles of the result"),
    },
    cost="fast",
    stability="stable",
    keywords=("fair", "relax", "denoise", "taubin", "laplacian", "soften", "scan cleanup"),
    validated_by=(
        "tests/ops/mesh/test_smooth.py::test_taubin_keeps_volume_and_pins",
        "tests/ops/mesh/test_smooth.py::test_noisy_sphere_gets_rounder",
        "tests/ops/mesh/test_smooth.py::test_normals_method",
    ),
    examples=[
        Example(
            {"model": "fixture:sphere", "iterations": 5},
            expect={"tris": (5040, 0), "max_move_mm": (0.08, 0.015), "volume_delta_pct": (0, 0.3)},
            note="Smoothing keeps the triangle count. Compare movement and volume change for this fixture.",
        )
    ],
)
def smooth(
    ctx: Ctx,
    model: MeshIn,
    iterations: int = 5,
    keep: FaceSel | None = None,
    method: Literal["taubin", "normals"] = "taubin",
) -> Result:
    """Smooth a mesh with Taubin's filter or along its vertex normals; kept faces stay put.

    Args:
        model: the mesh (B-reps are tessellated).
        iterations: Taubin passes (each a lambda = 0.5 and a mu = -0.53 step); unused by method normals.
        keep: faces whose vertices stay fixed (taubin only), e.g. a mounting face.
        method: taubin (vertices move, triangle count kept) or normals (manifold3d smooth_by_normals: the surface
            is refined to tess_tol_mm through the original vertices; edges sharper than 60 deg stay sharp).

    Notes:
        Labels, UV and colour channels and materials are kept. Check mesh.volume_change_pct warns above 2 %: coarse
        CAD meshes (few large triangles) collapse under Taubin; remesh them first (mesh.remesh) or pin faces (keep).
    """
    from cad_for_ai.lib.meshops import smooth as sm
    from cad_for_ai.lib.meshops.labels import selected_faces

    if iterations < 0:
        raise CadError("E_PARAM_RANGE", "iterations must be >= 0", "pass iterations >= 0", param="iterations")
    mesh = ctx.load(model, "mesh")
    before = mesh.volume_mm3()  # type: ignore[attr-defined]
    if method == "taubin":
        pinned = selected_faces(ctx, keep, mesh, "keep") if keep is not None else ()  # type: ignore[arg-type]
        out, move = sm.taubin(mesh, iterations, pinned)
    else:
        if keep is not None:
            raise CadError(
                "E_PARAM_CONFLICT",
                "keep pins faces of method=taubin only",
                "drop keep, or use method=taubin",
                param="keep",
                retry={"method": "taubin"},
            )
        out, move = sm.smooth_normals(mesh, 60.0, float(getattr(ctx.settings, "tess_tol_mm", 0.01)))
    delta = (out.volume_mm3() - before) / before * 100.0 if before else 0.0
    change = Check(
        "mesh.volume_change_pct",
        abs(delta),
        MAX_CHANGE_PCT,
        "<=",
        unit="pct",
        sev="warn",
        why="smoothing changed the volume: remesh coarse meshes first (mesh.remesh) or pin faces with keep",
    )
    return Result(
        data={"volume_delta_pct": delta, "max_move_mm": move, "tris": out.tris()},
        checks=[change],
        models={"out": out},
        method="exact_mesh",
        accuracy={"rel": 1e-9},
    )
