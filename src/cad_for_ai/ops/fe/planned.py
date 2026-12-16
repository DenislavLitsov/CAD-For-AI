"""Reserved contracts of the fe namespace (section 7.4, work_packages.json WP-fe "reserved"): typed signatures with one
analytic acceptance case each; calling them gives E_NOT_IMPLEMENTED with the plugin command. The fixture
fe_spin_beam (an assembly: a cantilever turning about its own axis) is the input of the fe.positions case."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.extensions import fixture
from cad_for_ai.core.op import Case, Metric, interface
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


@interface(
    "fe.tet_static",
    version="1.0.0",
    returns={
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
)
def tet_static(
    model: SolidIn,
    material: ProfileRef,
    fixtures: list[str],
    loads: list[dict],
    size_mm: PosLength | None = None,
) -> Any:
    """Static stress and deflection on a tetrahedral mesh of the exact solid (planned).

    Args:
        model: the solid (B-rep preferred: curved faces meshed to size).
        material: material profile (e_mpa, poisson_ratio, yield_mpa).
        fixtures: faces held fixed.
        loads: {"at": ref, "force_n": [x, y, z]} or {"at": ref, "pressure_mpa": p}, as fe.voxel_static.
        size_mm: target element size (default: thinnest wall / 3).

    Notes:
        Quadratic tetrahedra resolve curved faces and fillets without the voxel stair steps of fe.voxel_static.
    """


@interface(
    "fe.modal",
    version="1.0.0",
    returns={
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
)
def modal(model: SolidIn, material: ProfileRef, fixtures: list[str], n: int = 6) -> Any:
    """Natural frequencies and mode shapes of a fixed solid (planned).

    Args:
        model: solid to analyse.
        material: material profile (e_mpa, poisson_ratio, density_g_cm3).
        fixtures: faces held fixed.
        n: number of modes.
    """


@interface(
    "fe.thermal",
    version="1.0.0",
    returns={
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
)
def thermal(
    model: SolidIn,
    material: ProfileRef,
    temps: dict[str, float | str],
    flux: list[dict] = [],  # noqa: B006 - the documented signature; never mutated
) -> Any:
    """Steady heat conduction with fixed face temperatures and heat fluxes (planned).

    Args:
        model: the solid.
        material: material profile (conductivity_w_per_m_k).
        temps: face ref -> fixed temperature (degC, or a quantity string).
        flux: {"at": ref, "w": total} or {"at": ref, "w_per_mm2": q} heat inputs.
    """


@interface(
    "fe.buckling",
    version="1.0.0",
    returns={
        "load_factors": Metric("factor", "critical load / applied load of the first n modes", shape="list", priority=0),
        "critical_load_n": Metric("n", "smallest critical load (first factor x applied load)", priority=0),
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
)
def buckling(model: SolidIn, material: ProfileRef, fixtures: list[str], loads: list[dict], n: int = 1) -> Any:
    """Linear buckling load factors of a fixed, loaded solid (planned).

    Args:
        model: the solid.
        material: material profile (e_mpa, poisson_ratio).
        fixtures: faces held fixed.
        loads: the reference load pattern, as fe.voxel_static.
        n: number of buckling modes.
    """


@interface(
    "fe.positions",
    version="1.0.0",
    returns={
        "min_safety_factor": Metric("factor", "smallest safety factor over the poses", priority=0),
        "at_deg": Metric("deg", "joint angle of the smallest safety factor", priority=0),
        "rows": Metric("table", "angle_deg, max_disp_mm, safety_factor per pose", shape="table"),
    },
    accepts=("asm",),
    acceptance=[
        Case(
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
    ],
)
def positions(
    asm: AsmIn,
    joint: str,
    range_deg: AngleRange,
    steps: int,
    material: ProfileRef,
    fixtures: list[str],
    loads: list[dict],
) -> Any:
    """Static FE of an assembly part at each pose of a joint (planned).

    Args:
        asm: the assembly.
        joint: the joint swept.
        range_deg: first and last joint angle.
        steps: number of poses.
        material: material profile of the loaded part.
        fixtures: part-qualified faces held fixed (<part>/<selector>), on the loaded part.
        loads: part-qualified loads on that part, as fe.voxel_static.

    Notes:
        Each pose runs fe.voxel_static on the posed part alone: hold it on its own faces (joints and contacts
        between parts are not modelled).
    """
