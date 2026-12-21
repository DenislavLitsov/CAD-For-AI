"""Assemble solid models with named joints and couplings."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef, ProfileRef


@op(
    "asm.create",
    version="1.0.0",
    produces="asm",
    accepts=("mesh", "brep"),
    returns={
        "parts": Metric("count", "part instances", priority=0),
        "joints": Metric("count", "fixed and moving joints", priority=0),
        "dof": Metric("count", "independent joint coordinates", priority=0),
    },
    cost="fast",
    stability="stable",
    errors=("E_MODEL_INVALID", "E_PARAM_RANGE", "E_KERNEL_MISMATCH"),
    keywords=("assemble parts with a hinge joint", "assembly", "gear ratio", "rack and pinion", "mechanism"),
    validated_by=(
        "tests/ops/asm/test_create.py::test_coupled_gear_and_rack",
        "tests/ops/asm/test_create.py::test_saved_instances",
    ),
    examples=[
        Example(
            {
                "parts": {"base": "fixture:cube", "lid": "fixture:box"},
                "joints": [
                    {
                        "name": "hinge",
                        "kind": "revolute",
                        "parent": "base",
                        "child": "lid",
                        "axis": "+y",
                        "range_deg": [0, 90],
                    }
                ],
            },
            expect={"parts": (2, 0), "joints": (1, 0), "dof": (1, 0)},
        )
    ],
)
def create(
    ctx: Ctx,
    parts: dict[str, ModelRef],
    joints: list[dict] = [],  # noqa: B006
    placements: dict[str, list[list[float]]] = {},  # noqa: B006
    couplings: list[dict] = [],  # noqa: B006
    materials: dict[str, ProfileRef] = {},  # noqa: B006
) -> Result:
    """Assemble named parts with fixed, rotating, sliding or multi-axis joints.

    Args:
        parts: instance name to mesh or B-rep. Names start with a lowercase letter.
        joints: name, parent, child, origin_mm, axis and kind (fixed, revolute, prismatic, cylindrical, ball or planar). Single axes take range_deg/home_deg or range_mm/home_mm.
        placements: part to rigid 4x4 matrix at home in assembly coordinates.
        couplings: driver, driven, ratio and optional offset in the driven joint's unit.
        materials: part to material profile for mass and bill of materials.
    """
    from cad_for_ai.kernel.asm import AsmModel, PartRef
    from cad_for_ai.lib.kin.tree import coupling_from_input, free_joints, joint_from_input, rigid_placement

    if not parts:
        raise CadError("E_PARAM_RANGE", "empty assembly", "supply at least one named part", param="parts")
    if extra := sorted(materials.keys() - parts.keys()):
        raise CadError(
            "E_MODEL_INVALID", f"materials for unknown parts {extra}", "use names from parts", param="materials"
        )
    for material in sorted(set(materials.values())):
        if ctx.profile(material).kind != "material":
            raise CadError(
                "E_PARAM_RANGE",
                f"{material} is not a material",
                "use material:pla or another material",
                param="materials",
            )
    links = tuple(joint_from_input(ctx, j, i) for i, j in enumerate(joints))
    by_name = {c.name: c for j in links for c in j.coordinates()}
    ratios = tuple(coupling_from_input(ctx, c, i, by_name) for i, c in enumerate(couplings))
    models = {}
    refs = {}
    for name, ref in sorted(parts.items()):
        model = ctx.load(ref)
        if model.kind not in ("mesh", "brep"):
            raise CadError("E_KERNEL_MISMATCH", f"{name} is a {model.kind}", "use a mesh or B-rep solid", param="parts")
        models[name] = model
        digest = model.version_hash()
        # A hash reference remains valid after reusing a workspace name or removing a source file.
        refs[name] = PartRef(digest, f"{name}@{digest}", materials.get(name))
    asm = AsmModel(
        parts=refs,
        placements={k: rigid_placement(k, v) for k, v in placements.items()},
        joints=links,
        couplings=ratios,
    ).with_parts(models)
    asm.joint_values()
    dof = len(free_joints(asm))
    return Result(
        data={"parts": len(parts), "joints": len(joints), "dof": dof},
        models={"out": asm},
        summary=f"{len(parts)} parts, {len(joints)} joints, {dof} free",
        method="analytic",
        accuracy={"abs_mm": 1e-9},
    )
