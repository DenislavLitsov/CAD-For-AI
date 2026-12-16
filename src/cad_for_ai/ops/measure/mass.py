"""measure.mass: mass properties of a part or a multi-material assembly at a pose (section 8.9)."""

from __future__ import annotations

import math

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import AsmIn, Density, Pose, ProfileRef, SolidIn


@op(
    "measure.mass",
    version="1.0.0",
    returns={
        "mass_g": Metric("g", "mass (volume x density)", priority=0),
        "volume_mm3": Metric("mm3", "volume of the solids", priority=0),
        "density_g_cm3": Metric("g_cm3", "density used (assemblies: mass / volume)"),
        "com_mm": Metric("mm", "centre of mass", shape="vec3", priority=0),
        "inertia_com_g_mm2": Metric("g_mm2", "inertia tensor about the centre of mass (products negative)", "mat3"),
        "principal_g_mm2": Metric("g_mm2", "principal moments, ascending", shape="vec3"),
        "principal_axes": Metric("factor", "principal axes as rows (largest component positive)", shape="mat3"),
        "gyration_mm": Metric("mm", "radii of gyration about the principal axes", shape="vec3"),
        "degenerate": Metric("count", "index pairs of equal principal moments (their axes are not unique)", "list"),
        "parts": Metric("table", "assemblies: part, material, mass_g", shape="table"),
    },
    accepts=("brep", "mesh", "asm"),
    cost="fast",
    stability="stable",
    exclusive=[("material", "density_g_cm3")],
    keywords=(
        "weight",
        "density",
        "centre of gravity",
        "center of gravity",
        "center of mass",
        "mesh centroid",
        "solid volume",
        "balance point",
        "moment of inertia",
        "cog",
        "bom",
        "how heavy is this part",
        "weigh",
        "grams of solid PLA",
        "aluminum 6061",
        "aluminium",
        "material density",
    ),
    validated_by=(
        "tests/ops/measure/test_mass.py::test_cube_mass_and_inertia",
        "tests/ops/measure/test_mass.py::test_cylinder_brep_pla",
        "tests/ops/measure/test_mass.py::test_cylinder_mesh_polygon_exact",
        "tests/ops/measure/test_mass.py::test_bracket_al6061",
        "tests/ops/measure/test_mass.py::test_two_cube_assembly_parallel_axis",
        "tests/ops/measure/test_mass.py::test_open_and_inside_out_breps_are_invalid",
        "tests/ops/measure/test_mass.py::test_degenerate_within_declared_accuracy",
        "tests/ops/measure/test_mass.py::test_units_assumed_warns_on_every_measurement",
    ),
    examples=[
        Example(
            {"model": "fixture:cube", "material": "material:pla"},
            expect={"mass_g": (1.24, 1e-6), "volume_mm3": (1000.0, 1e-6)},
        ),
        Example({"model": "fixture:box", "density_g_cm3": 7.85}, expect={"mass_g": (47.1, 1e-6)}),
        Example(
            {"model": "fixture:asm_hinge"},
            expect={"mass_g": (27.968, 1e-6), "volume_mm3": (22400.0, 1e-6)},
            note="the PLA base contributes 19.84 g and the PETG lid contributes 8.128 g",
        ),
    ],
)
def mass(
    ctx: Ctx,
    model: SolidIn | AsmIn,
    material: ProfileRef | None = None,
    density_g_cm3: Density | None = None,
    pose: Pose = {},  # noqa: B006 - the design signature; never mutated
) -> Result:
    """Mass, centre of mass, inertia tensor and principal axes from a material or a density.

    Args:
        model: a B-rep, a mesh or an assembly (parts at the pose, with their own materials).
        material: material profile with density_g_cm3 (assembly parts without a material use it).
        density_g_cm3: density instead of a material profile.
        pose: assembly joint values (number in the joint's unit or "30deg"); home pose when empty.

    Notes:
        Exact on B-reps, polygon-exact on meshes; parts combine by the parallel-axis theorem. Products of inertia
        are negative in the tensor, principal moments ascend, equal ones are listed in degenerate.
    """
    import numpy as np

    from cad_for_ai.lib.measure import massprops, topology

    m = ctx.load(model)
    topology.warn_units(ctx, m)
    resolve = massprops.density_resolver(ctx, material, density_g_cm3)
    parts = massprops.parts_of(m, pose, resolve)
    combined = massprops.combine([(p.props, p.density_g_cm3) for p in parts])
    if combined.volume_mm3 <= 0:
        from cad_for_ai.core.errors import CadError

        raise CadError("E_MODEL_INVALID", "the model encloses no volume", "pass a closed solid", param="model")
    if m.kind == "asm":
        methods = [massprops.accuracy_of(m.part_model(name)) for name in sorted(m.parts)]
        method, accuracy = massprops._merge_methods(methods)
    else:
        method, accuracy = massprops.accuracy_of(m)
    # moments equal within the declared accuracy are a degenerate pair (a tessellated sphere: all three)
    moments, axes, degenerate = massprops.principal(combined.inertia_g_mm2, massprops.degenerate_tol(accuracy))
    density = combined.mass_g / combined.volume_mm3 / massprops.G_PER_MM3
    gyration = [math.sqrt(max(float(x), 0.0) / combined.mass_g) if combined.mass_g > 0 else 0.0 for x in moments]
    data = {
        "mass_g": combined.mass_g,
        "volume_mm3": combined.volume_mm3,
        "density_g_cm3": density,
        "com_mm": combined.com_mm.tolist(),
        "inertia_com_g_mm2": np.asarray(combined.inertia_g_mm2).tolist(),
        "principal_g_mm2": np.asarray(moments).tolist(),
        "principal_axes": np.asarray(axes).tolist(),
        "gyration_mm": gyration,
    }
    if degenerate:
        data["degenerate"] = degenerate
    if m.kind == "asm":
        rows = [[p.name, p.material, p.props.volume_mm3 * p.density_g_cm3 * massprops.G_PER_MM3] for p in parts]
        data["parts"] = {"cols": ["part", "material", "mass_g"], "rows": rows}
        what = f"{len(parts)} parts"
    else:
        label = parts[0].material.split(":", 1)[-1] if parts[0].material else "density"
        what = f"{label} {topology.fmt('density_g_cm3', density)} g/cm3"
    text = (
        f"mass {topology.fmt('mass_g', combined.mass_g, accuracy)} g ({what}), "
        f"volume {topology.fmt('volume_mm3', combined.volume_mm3, accuracy)} mm3, "
        f"CoM {topology.fmt('com_mm', data['com_mm'], accuracy)} mm"
    )
    return Result(data=data, method=method, accuracy=accuracy, summary=text)
