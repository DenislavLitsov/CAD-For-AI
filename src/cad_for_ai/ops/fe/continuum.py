"""Solid elasticity, vibration, heat flow, buckling and loads in assembly poses."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.extensions import fixture
from cad_for_ai.core.op import Case, Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import AngleRange, AsmIn, PosLength, ProfileRef, SolidIn

_CANTILEVER = "fixture:box:x_mm=100,y_mm=10,z_mm=10"
_TIP_LOAD = [{"at": "box.side[+x]", "force_n": [0, 0, -10]}]


@fixture("fe_spin_beam", kernels=("asm",))
def _fe_spin_beam(kernel: str, length_mm: float = 100.0, side_mm: float = 10.0) -> tuple[Any, dict[str, float]]:
    """An assembly of a base block and a square beam (length_mm x side_mm x side_mm along +x from the base) on the
    revolute joint "spin" about the beam's own axis (0..360 deg). exact: second moment side^4 / 12 in every
    direction, so a tip load keeps the same deflection at every angle."""
    import numpy as np

    from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef
    from cad_for_ai.kernel.fixtures import get_fixture

    length, side = float(length_mm), float(side_mm)
    beam, _ = get_fixture("box", x_mm=length, y_mm=side, z_mm=side)
    base, _ = get_fixture("box", x_mm=side, y_mm=side, z_mm=side)
    beam_at = np.eye(4)
    beam_at[0, 3] = length / 2.0  # beam from x = 0 to length, base at -side/2..side/2 behind it
    base_at = np.eye(4)
    base_at[0, 3] = -side / 2.0
    asm = AsmModel(
        parts={"base": PartRef(base.version_hash(), "base"), "beam": PartRef(beam.version_hash(), "beam")},
        placements={"base": base_at, "beam": beam_at},
        joints=(Joint("spin", "revolute", "base", "beam", (0.0, 0.0, side / 2.0), (1.0, 0.0, 0.0), (0.0, 360.0)),),
    ).with_parts({"base": base, "beam": beam})
    return asm, {"second_moment_mm4": side**4 / 12.0, "length_mm": length}


@op(
    "fe.tet_static",
    version="1.0.0",
    returns={
        "size_mm": Metric("mm", "requested element size"),
        "elements": Metric("count", "number of quadratic tetrahedra"),
        "nodes": Metric("count", "volume mesh nodes"),
        "mesh_method": Metric("enum", "swept_section or netgen"),
        "mesh_volume_mm3": Metric("mm3", "integrated mesh volume"),
        "volume_error_ratio": Metric("ratio", "volume difference relative to source tessellation"),
        "residual_ratio": Metric("ratio", "relative numerical residual"),
        "applied_force_n": Metric("n", "total applied load", shape="vec3"),
        "reaction_force_n": Metric("n", "net support reaction", shape="vec3"),
        "strain_energy_nmm": Metric("nmm", "elastic strain energy"),
        "balance_error_ratio": Metric("ratio", "larger normalized force or moment imbalance"),
        "peak_at_mm": Metric("mm", "integration point of peak von Mises stress", shape="vec3"),
        "max_disp_at_mm": Metric("mm", "node of largest displacement", shape="vec3"),
        "max_disp_mm": Metric("mm", "largest displacement magnitude", priority=0),
        "max_von_mises_mpa": Metric("mpa", "largest von Mises stress", priority=0),
        "safety_factor": Metric("factor", "yield / largest von Mises stress", priority=0),
    },
    accepts=("brep", "mesh"),
    acceptance=[
        Case(
            {"model": _CANTILEVER, "material": "material:asa", "fixtures": ["box.side[-x]"], "loads": _TIP_LOAD},
            {"max_disp_mm": (2.0, 0.02)},
            "F L^3 / (3 E I) = 10 x 100^3 / (3 x 2000 x 10^4/12) = 2.000 mm (asa: E 2000 MPa)",
        )
    ],
    stability="stable",
    cost="heavy",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_PARAM_MISSING",
        "E_PROFILE_INVALID",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_MODEL_INVALID",
        "E_TOO_LARGE",
        "E_DEP_MISSING",
        "E_UNIT_DIMENSION",
        "W_ESTIMATE",
        "W_FE_LARGE_DISPLACEMENT",
        "W_LOW_RESOLUTION",
    ],
    keywords=[
        "tetrahedral FEA",
        "quadratic tetrahedra",
        "stress and displacement",
        "deflection",
        "elastic",
        "stress field",
    ],
    validated_by=[
        "tests/ops/fe/test_continuum.py::test_tet_static",
        "tests/ops/fe/test_continuum.py::test_tet_static_judges_the_safety_factor",
        "tests/ops/fe/test_continuum.py::test_the_stated_accuracy_covers_what_coarse_elements_miss",
        "tests/ops/fe/test_continuum.py::test_the_peak_at_a_sharp_inner_corner_is_as_uncertain_as_in_the_voxel_solver",
        "tests/ops/fe/test_continuum.py::test_input_errors",
    ],
    mem_mb=2500,
)
def tet_static(
    ctx: Ctx,
    model: SolidIn,
    material: ProfileRef,
    fixtures: list[str],
    loads: list[dict],
    size_mm: PosLength | None = None,
) -> Result:
    """Static stress and deflection on a tetrahedral mesh of the exact solid.

    Args:
        model: the solid (B-rep preferred: curved faces meshed to size).
        material: material profile (e_mpa, poisson_ratio, yield_mpa).
        fixtures: faces held fixed.
        loads: {"at": ref, "force_n": [x, y, z]} or {"at": ref, "pressure_mpa": p}, as fe.voxel_static.
        size_mm: target element size (default: thinnest wall / 3). Holes and fillets with a smaller radius need less.

    Notes:
        The verdict compares the safety factor with 1 by the rule of fe.voxel_static. Coarse elements read the stress at
        small holes and fillets too low, and accuracy.stress_rel allows for that. A warning says why a factor is
        too uncertain to pass and which one is enough. Stress maxima at restraints and sharp inner corners are singular.
        Isotropic small-strain solid. Check mesh_volume_mm3 and residual_ratio at a second size_mm.
        files.field contains nodal displacements.
        General solids use the tetra extra. Check sensitivity to size_mm.
    """
    from cad_for_ai.lib.fe.continuum import mechanical

    return mechanical(ctx, model, material, fixtures, loads, size_mm, "static")


@op(
    "fe.modal",
    version="1.0.0",
    returns={
        "size_mm": Metric("mm", "requested element size"),
        "elements": Metric("count", "number of quadratic tetrahedra"),
        "nodes": Metric("count", "volume mesh nodes"),
        "mesh_method": Metric("enum", "swept_section or netgen"),
        "mesh_volume_mm3": Metric("mm3", "integrated mesh volume"),
        "volume_error_ratio": Metric("ratio", "volume difference relative to source tessellation"),
        "residual_ratio": Metric("ratio", "relative numerical residual"),
        "freqs_hz": Metric("hz", "first n natural frequencies", shape="list", priority=0),
        "mass_g": Metric("g", "model mass", priority=0),
    },
    accepts=("brep", "mesh"),
    acceptance=[
        Case(
            {
                "model": "fixture:box:x_mm=100,y_mm=10,z_mm=5",
                "material": "material:steel_generic",
                "fixtures": ["faces(min=x)"],
                "n": 1,
            },
            {"freqs_hz[0]": (417.8, 0.03)},
            "1.875^2/(2 pi) sqrt(E I/(rho A L^4)), E 210 GPa, rho 7.85 g/cm3, I = 10*5^3/12, A = 50, L = 100",
        )
    ],
    stability="stable",
    cost="heavy",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_PARAM_MISSING",
        "E_PROFILE_INVALID",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_MODEL_INVALID",
        "E_TOO_LARGE",
        "E_DEP_MISSING",
        "E_UNIT_DIMENSION",
        "W_ESTIMATE",
    ],
    keywords=["natural frequencies", "eigenmode", "modal vibration", "resonance", "mode shape"],
    validated_by=["tests/ops/fe/test_continuum.py::test_modal", "tests/ops/fe/test_continuum.py::test_input_errors"],
    mem_mb=2500,
)
def modal(
    ctx: Ctx,
    model: SolidIn,
    material: ProfileRef,
    fixtures: list[str],
    n: int = 6,
    size_mm: PosLength | None = None,
) -> Result:
    """Natural frequencies and mode shapes of a fixed solid.

    Args:
        model: solid to analyse.
        material: material profile (e_mpa, poisson_ratio, density_g_cm3).
        fixtures: faces held fixed.
        n: number of modes.
        size_mm: target element size, default half the estimated thin section.

    Notes:
        Fixed, isotropic solid with consistent mass. No damping, contact or preload.
        files.field contains modes normalized to unit peak displacement. Refine size_mm and compare frequencies.
        Install the tetra extra for general solids.
    """
    from cad_for_ai.lib.fe.continuum import mechanical

    return mechanical(ctx, model, material, fixtures, [], size_mm, "modal", n)


@op(
    "fe.thermal",
    version="1.0.0",
    returns={
        "size_mm": Metric("mm", "requested element size"),
        "elements": Metric("count", "number of quadratic tetrahedra"),
        "nodes": Metric("count", "volume mesh nodes"),
        "mesh_method": Metric("enum", "swept_section or netgen"),
        "mesh_volume_mm3": Metric("mm3", "integrated mesh volume"),
        "volume_error_ratio": Metric("ratio", "volume difference relative to source tessellation"),
        "residual_ratio": Metric("ratio", "relative numerical residual"),
        "applied_heat_w": Metric("w", "net heat supplied by explicit fluxes"),
        "reaction_heat_w": Metric("w", "net heat supplied by temperature boundaries"),
        "heat_flow_w": Metric("w", "heat flowing from the hot to the cold faces", priority=0),
        "max_temp_degc": Metric("degc", "highest temperature", priority=0),
        "min_temp_degc": Metric("degc", "lowest temperature", priority=0),
    },
    accepts=("brep", "mesh"),
    acceptance=[
        Case(
            {
                "model": "fixture:box:x_mm=100,y_mm=10,z_mm=10",
                "material": "material:al6061",
                "temps": {"box.side[-x]": 100.0, "box.side[+x]": 0.0},
            },
            {"heat_flow_w": (16.7, 0.02), "max_temp_degc": (100.0, 0.001)},
            "k A dT / L = 167 W/(m K) x 1e-4 m2 x 100 K / 0.1 m = 16.7 W with a linear profile (al6061 k 167)",
        )
    ],
    stability="stable",
    cost="heavy",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_PARAM_MISSING",
        "E_PROFILE_INVALID",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_MODEL_INVALID",
        "E_TOO_LARGE",
        "E_DEP_MISSING",
        "E_UNIT_DIMENSION",
        "W_ESTIMATE",
    ],
    keywords=["heat flow", "temperature", "steady conduction", "heat sink", "thermal resistance"],
    validated_by=["tests/ops/fe/test_continuum.py::test_thermal", "tests/ops/fe/test_continuum.py::test_input_errors"],
    mem_mb=2500,
)
def thermal(
    ctx: Ctx,
    model: SolidIn,
    material: ProfileRef,
    temps: dict[str, float | str],
    flux: list[dict] = [],  # noqa: B006 - the documented signature; never mutated
    size_mm: PosLength | None = None,
) -> Result:
    """Steady heat conduction with fixed face temperatures and heat fluxes.

    Args:
        model: the solid.
        material: material profile (conductivity_w_per_m_k).
        temps: face ref -> fixed temperature (degC, or a quantity string).
        flux: {"at": ref, "w": total} or {"at": ref, "w_per_mm2": q} heat inputs.
        size_mm: target element size, default one third of the thin section.

    Notes:
        Unspecified boundaries are insulated. Positive flux adds heat. Conductivity is constant.
        files.field contains node locations, temperature and heat input. Check heat balance and mesh refinement.
        Install the tetra extra for general solids.
    """
    from cad_for_ai.lib.fe.continuum import thermal

    data, files = thermal(ctx, model, material, temps, flux, size_mm)
    return Result(data=data, files=files, method="quadratic_tetrahedra", accuracy={"element_mm": data["size_mm"]})


@op(
    "fe.buckling",
    version="1.0.0",
    returns={
        "size_mm": Metric("mm", "requested element size"),
        "elements": Metric("count", "number of quadratic tetrahedra"),
        "nodes": Metric("count", "volume mesh nodes"),
        "mesh_method": Metric("enum", "swept_section or netgen"),
        "mesh_volume_mm3": Metric("mm3", "integrated mesh volume"),
        "volume_error_ratio": Metric("ratio", "volume difference relative to source tessellation"),
        "residual_ratio": Metric("ratio", "relative numerical residual"),
        "reference_load_n": Metric("n", "sum of the applied load magnitudes"),
        "balance_error_ratio": Metric("ratio", "static force and moment imbalance"),
        "load_factors": Metric("factor", "critical load / applied load of the first n modes", shape="list", priority=0),
        "critical_load_n": Metric(
            "n",
            "smallest elastic critical load (first factor x applied load), too high for a short part that yields before",
            priority=0,
        ),
        "safety_factor": Metric(
            "factor",
            "yield strength / largest von Mises stress away from the held faces, at the applied load",
            priority=0,
        ),
    },
    accepts=("brep", "mesh"),
    acceptance=[
        Case(
            {
                "model": "fixture:cylinder:r_mm=10,h_mm=500,segments=128",
                "material": "material:steel_generic",
                "fixtures": ["cylinder.bottom"],
                "loads": [{"at": "cylinder.top", "force_n": [0, 0, -1]}],
            },
            {"critical_load_n": (16278.0, 0.05)},
            "pi^2 E I / (2 L)^2: d20 x 500 fixed-free = pinned d20 x 1000 column, E 210 GPa, I = pi 20^4 / 64",
        )
    ],
    stability="stable",
    cost="heavy",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_PARAM_MISSING",
        "E_PROFILE_INVALID",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_MODEL_INVALID",
        "E_TOO_LARGE",
        "E_DEP_MISSING",
        "E_UNIT_DIMENSION",
        "W_ESTIMATE",
    ],
    keywords=["buckling", "critical load", "stability", "column", "prestress", "eigenvalue"],
    validated_by=[
        "tests/ops/fe/test_continuum.py::test_buckling",
        "tests/ops/fe/test_continuum.py::test_buckling_judges_the_first_load_factor",
        "tests/ops/fe/test_continuum.py::test_a_short_column_is_crushed_before_it_buckles",
        "tests/ops/fe/test_continuum.py::test_an_elastic_critical_load_beyond_the_yield_strength_is_named",
        "tests/ops/fe/test_continuum.py::test_input_errors",
    ],
    mem_mb=2500,
)
def buckling(
    ctx: Ctx,
    model: SolidIn,
    material: ProfileRef,
    fixtures: list[str],
    loads: list[dict],
    n: int = 1,
    size_mm: PosLength | None = None,
) -> Result:
    """Linear buckling load factors of a fixed, loaded solid.

    Args:
        model: the solid.
        material: material profile (e_mpa, poisson_ratio, yield_mpa or uts_mpa).
        fixtures: faces held fixed.
        loads: the load to judge, as fe.voxel_static.
        n: number of buckling modes.
        size_mm: target element size, default half the estimated thin section.

    Notes:
        Apply the load the part has to carry. The verdict fails when the first load factor or safety_factor is below 1:
        a short column is crushed long before it buckles. Linearized elastic instability for the applied pattern.
        Critical force uses the sum of input magnitudes and holds only below the yield strength.
        Mode shapes in files.field use unit peak magnitude. Imperfections can lower actual capacity.
        Requires compression in the mean stress. General solids use the tetra extra.
    """
    from cad_for_ai.lib.fe.continuum import mechanical

    return mechanical(ctx, model, material, fixtures, loads, size_mm, "buckling", n)


_POSITION_CASE = Case(
    {
        "asm": "fixture:fe_spin_beam",
        "joint": "spin",
        "range_deg": [0, 90],
        "steps": 4,
        "material": "material:asa",
        "fixtures": ["beam/box.side[-x]"],
        "loads": [{"at": "beam/box.side[+x]", "force_n": [0, 0, -10]}],
    },
    {"rows[0][1]": (2.0, 0.03), "rows[3][1]": (2.0, 0.03)},
    "the beam's root face held at each pose (the part solved alone): square section, I = 10^4/12 about every "
    "axis, so F L^3 / (3 E I) = 2.000 mm at every pose (asa E 2000)",
)


@op(
    "fe.positions",
    version="1.0.0",
    returns={
        "voxel_mm": Metric("mm", "part frame voxel edge"),
        "max_disp_mm": Metric("mm", "largest displacement over the requested poses"),
        "part_name": Metric("str", "loaded component"),
        "evaluated": Metric("count", "number of completed pose solves"),
        "min_safety_factor": Metric("factor", "smallest safety factor over the poses", priority=0),
        "at_deg": Metric("deg", "joint angle of the smallest safety factor", priority=0),
        "rows": Metric(
            "table", "angle_deg, max_disp_mm, safety_factor, max_von_mises_mpa and verdict per pose", shape="table"
        ),
    },
    accepts=("asm",),
    acceptance=[_POSITION_CASE],
    examples=[
        Example(
            _POSITION_CASE.params,
            expect={"rows[0].max_disp_mm": (2.0, 0.06), "rows[3].max_disp_mm": (2.0, 0.06)},
            note=_POSITION_CASE.derivation,
        )
    ],
    stability="stable",
    cost="heavy",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_PARAM_MISSING",
        "E_PROFILE_INVALID",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_MODEL_INVALID",
        "E_TOO_LARGE",
        "E_DEP_MISSING",
        "E_UNIT_DIMENSION",
        "W_ESTIMATE",
    ],
    keywords=["sweep load cases", "stress at different angles", "assembly stress", "maximum deflection", "positions"],
    validated_by=[
        "tests/ops/fe/test_continuum.py::test_positions",
        "tests/ops/fe/test_continuum.py::test_positions_takes_the_worst_verdict_of_all_poses",
        "tests/ops/fe/test_continuum.py::test_input_errors",
    ],
    mem_mb=2500,
)
def positions(
    ctx: Ctx,
    asm: AsmIn,
    joint: str,
    range_deg: AngleRange,
    steps: int,
    material: ProfileRef,
    fixtures: list[str],
    loads: list[dict],
    voxel_mm: PosLength | None = None,
) -> Result:
    """Static FE of an assembly part at each pose of a joint.

    Args:
        asm: the assembly.
        joint: the joint swept.
        range_deg: first and last joint angle.
        steps: number of poses.
        material: material profile of the loaded part.
        fixtures: part-qualified faces held fixed (<part>/<selector>), on the loaded part.
        loads: part-qualified loads on that part, as fe.voxel_static.
        voxel_mm: part grid spacing. Defaults to one quarter of the thinnest wall.

    Notes:
        Runs fe.voxel_static on one part in its own frame, transforming world forces at every pose.
        The verdict is the worst of all poses.
        Supports move with the part. Contact and joint reactions are excluded. Compare voxel sizes.
    """
    from cad_for_ai.lib.fe.positions import positions

    return positions(ctx, asm, joint, range_deg, steps, material, fixtures, loads, voxel_mm)
