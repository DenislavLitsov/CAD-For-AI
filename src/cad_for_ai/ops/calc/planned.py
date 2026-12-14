"""Reserved calculator interfaces and their analytic acceptance cases."""

from __future__ import annotations

from typing import Any, Literal

from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.types import Force, PosLength, ProfileRef, Rpm, Stress


@interface(
    "calc.weld",
    version="1.0.0",
    returns={
        "throat_mm": Metric("mm", "effective throat of the weld", priority=0),
        "shear_stress_mpa": Metric("mpa", "average shear stress on the throat area", priority=0),
    },
    acceptance=[
        Case(
            {"kind": "fillet", "leg_mm": 5, "length_mm": 100, "load_n": 10000},
            {"throat_mm": (3.53553390593, 1e-4), "shear_stress_mpa": (28.2842712475, 1e-4)},
            "equal legs give throat a = 5 / sqrt(2) mm and shear stress 10000 / (100 a) MPa",
        )
    ],
)
def weld(kind: Literal["fillet", "butt"], leg_mm: PosLength, length_mm: PosLength, load_n: Force) -> Any:
    """Calculate the throat and mean shear stress of a straight weld (planned).

    Args:
        kind: equal-leg fillet or full-penetration butt weld.
        leg_mm: fillet leg or joined thickness for a butt weld.
        length_mm: effective loaded length.
        load_n: total shear force.
    """


@interface(
    "calc.fatigue",
    version="1.0.0",
    returns={"safety_factor": Metric("factor", "fatigue safety factor under proportional loading", priority=0)},
    acceptance=[
        Case(
            {"sigma_a_mpa": 100, "sigma_m_mpa": 100, "se_mpa": 200, "uts_mpa": 400},
            {"safety_factor": (4 / 3, 1e-6)},
            "Goodman with proportional loading gives 1/n = 100/200 + 100/400 = 3/4",
        )
    ],
)
def fatigue(
    sigma_a_mpa: Stress,
    sigma_m_mpa: Stress,
    se_mpa: Stress,
    uts_mpa: Stress,
    yield_mpa: Stress | None = None,
    criterion: Literal["goodman", "gerber", "soderberg"] = "goodman",
) -> Any:
    """Estimate a fatigue safety factor from alternating and mean stresses (planned).

    Args:
        sigma_a_mpa: alternating stress amplitude.
        sigma_m_mpa: mean stress.
        se_mpa: endurance limit.
        uts_mpa: ultimate tensile strength.
        yield_mpa: yield strength, required for Soderberg.
        criterion: mean-stress correction.
    """


@interface(
    "calc.bearing_life",
    version="1.0.0",
    returns={
        "l10_rev": Metric("count", "basic rating life in revolutions", priority=0),
        "l10_h": Metric("h", "basic rating life at the given constant speed", priority=0),
    },
    acceptance=[
        Case(
            {"c_n": 10000, "p_n": 2000, "speed_rpm": 1000},
            {"l10_rev": (125000000, 1e-6), "l10_h": (2083.333333333, 1e-5)},
            "ball bearing life = (10000/2000)^3 million revolutions, divided by 60 x 1000 rev/h",
        )
    ],
)
def bearing_life(c_n: Force, p_n: Force, speed_rpm: Rpm, kind: Literal["ball", "roller"] = "ball") -> Any:
    """Estimate the basic L10 rating life of a rolling bearing (planned).

    Args:
        c_n: basic dynamic load rating.
        p_n: equivalent dynamic bearing load.
        speed_rpm: constant rotational speed.
        kind: ball or roller bearing, determining the life exponent.
    """


@interface(
    "calc.pin",
    version="1.0.0",
    returns={
        "shear_stress_mpa": Metric("mpa", "mean shear stress across the pin sections", priority=0),
        "bearing_stress_mpa": Metric(
            "mpa", "mean bearing stress on the projected contact area when thickness is known"
        ),
        "utilisation_ratio": Metric("ratio", "stress relative to the material limit when material is given"),
    },
    acceptance=[
        Case(
            {"d_mm": 5, "load_n": 100},
            {"shear_stress_mpa": (5.09295817894, 1e-6)},
            "single shear, 4 F / (pi d^2) = 400 / (25 pi) MPa",
        )
    ],
)
def pin(
    d_mm: PosLength,
    load_n: Force,
    shear_planes: int = 1,
    thickness_mm: PosLength | None = None,
    material: ProfileRef | None = None,
) -> Any:
    """Estimate shear and bearing stress on a loaded pin (planned).

    Args:
        d_mm: pin diameter.
        load_n: total transverse load.
        shear_planes: number of equally loaded shear sections.
        thickness_mm: effective contact thickness for the bearing stress.
        material: material profile for the utilisation check.
    """
