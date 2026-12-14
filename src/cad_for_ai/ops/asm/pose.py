"""asm.pose: solve the joint tree and keep a movable assembly or union its placed parts."""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import AsmIn, Pose
from cad_for_ai.kernel.asm import AsmModel
from cad_for_ai.kernel.model import Model, Provenance
from cad_for_ai.lib.kin.tree import free_joints


def _xyz_deg(matrix: np.ndarray) -> list[float]:
    """Extrinsic x, y, z angles of Rz Ry Rx. Choose x = 0 at either gimbal lock."""
    r = matrix[:3, :3]
    cy = math.hypot(r[0, 0], r[1, 0])
    y = math.atan2(-r[2, 0], cy)
    if cy <= 1e-12:
        x, z = 0.0, math.atan2(-r[0, 1], r[1, 1])
    else:
        x, z = math.atan2(r[2, 1], r[2, 2]), math.atan2(r[1, 0], r[0, 0])
    return [math.degrees(a) + 0.0 for a in (x, y, z)]


def _rebase(assembly: AsmModel, placed: dict[str, np.ndarray], values: dict[str, float]) -> AsmModel:
    """Move each joint frame with its parent and take the current joint reading as its new zero of motion."""
    joints = []
    for joint in assembly.joints:
        parent = joint.parent
        delta = placed[parent] @ np.linalg.inv(assembly.placements[parent])
        axis = delta[:3, :3] @ joint.axis
        origin = delta[:3, :3] @ joint.origin_mm + delta[:3, 3]
        joints.append(replace(joint, axis=tuple(axis), origin_mm=tuple(origin), home=values[joint.name]))
    return assembly.evolve(placements=placed, joints=tuple(joints), provenance=None)


def _union(ctx: Ctx, assembly: AsmModel, placed: dict[str, np.ndarray]) -> Model:
    from cad_for_ai.kernel.convert import to_mesh

    meshes = []
    tess: dict[str, float] = {}
    converted = 0
    for name, matrix in placed.items():
        ctx.check_cancel()
        part = assembly.part_model(name)
        mesh = to_mesh(
            part,
            tol_mm=ctx.settings.tess_tol_mm,
            angle_deg=ctx.settings.tess_angle_deg,
            max_tris=ctx.settings.max_tris,
            ctx=ctx,
        )
        if part.kind == "brep":
            converted += 1
        # Mesh transforms and booleans clear provenance. Keep the coarsest tolerance for later measurements.
        if mesh.provenance and mesh.provenance.tess:
            for key, default in (("tol_mm", ctx.settings.tess_tol_mm), ("angle_deg", ctx.settings.tess_angle_deg)):
                tess[key] = max(tess.get(key, 0.0), mesh.provenance.tess.get(key, default))
        meshes.append(mesh.transform(matrix))
    if converted:
        ctx.warn("W_AUTO_TESSELLATED", f"asm.pose: tessellated {converted} B-rep part(s) for the mesh union")
    out = meshes[0]
    if len(meshes) > 1:
        out = out.boolean(meshes[1:], "union", feature=ctx.feature, ctx=ctx)
    if tess:
        prov = Provenance(op=ctx.op, params_hash="", inputs=(assembly.version_hash(),), kernels={}, tess=tess)
        out = out.evolve(provenance=prov)
    return out


@op(
    "asm.pose",
    version="1.0.0",
    accepts=("asm",),
    produces="any",
    returns={
        "transforms": Metric("table", "part, translation_mm and extrinsic xyz rotation_deg", shape="table"),
    },
    stability="stable",
    errors=("E_PARAM_RANGE", "E_PARAM_CONFLICT", "E_UNIT_DIMENSION", "E_MODEL_INVALID", "W_AUTO_TESSELLATED"),
    keywords=("move assembly", "joint angle", "forward kinematics", "articulate", "merge parts"),
    validated_by=(
        "tests/ops/asm/test_pose.py::test_hinge_pose",
        "tests/ops/asm/test_pose.py::test_repose_coupled_tree",
        "tests/ops/asm/test_pose.py::test_merge_overlapping_parts",
    ),
    examples=[
        Example(
            {"asm": "fixture:asm_hinge", "pose": {"hinge": "90deg"}},
            expect={"transforms[1].translation_mm[2]": (30, 1e-8), "transforms[1].rotation_deg[1]": (-90, 1e-8)},
        )
    ],
)
def pose(ctx: Ctx, asm: AsmIn, pose: Pose, merge: bool = False) -> Result:
    """Move assembly joints and report each part's placement.

    Args:
        asm: an assembly.
        pose: free joints and absolute values in deg or mm, e.g. {"hinge": "30deg"}.
        merge: union the placed solids into a mesh, tessellating B-reps.

    Notes:
        Omitted joints start at home. The new assembly opens in this pose and remains movable.
        To place each part, rotate about fixed x, y, z axes in order and then translate.
    """
    assembly = ctx.load(asm, "asm")
    coordinates = dict(pose)
    for name, joint in free_joints(assembly).items():
        if name in coordinates:
            coordinates[name] = ctx.convert(coordinates[name], joint.unit, f"pose.{name}")
    placed = assembly.pose(coordinates)
    if not placed:
        raise CadError("E_MODEL_INVALID", "the assembly has no parts", "pass a populated assembly", param="asm")
    rows = [[name, matrix[:3, 3].tolist(), _xyz_deg(matrix)] for name, matrix in placed.items()]
    accuracy = {"abs_mm": 1e-9, "abs_deg": 1e-9}
    if merge:
        out = _union(ctx, assembly, placed)
        method = "exact_mesh"
        if out.provenance and out.provenance.tess:
            method = "tess"
            accuracy["abs_mm"] = out.provenance.tess["tol_mm"]
    else:
        out = _rebase(assembly, placed, assembly.joint_values(coordinates))
        method = "analytic"
    return Result(
        data={"transforms": {"cols": ["part", "translation_mm", "rotation_deg"], "rows": rows}},
        models={"out": out},
        summary=f"{len(rows)} parts placed" + (" and merged into a mesh" if merge else ""),
        method=method,
        accuracy=accuracy,
    )
