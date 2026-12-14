"""Elastic radial compatibility of concentric cylinders with open ends."""

from __future__ import annotations

from math import pi

from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import NonNegLength, PosLength, Ratio, Stress
from cad_for_ai.lib.calc.common import positive, require


@op(
    "calc.press_fit",
    version="1.0.0",
    cost="instant",
    stability="stable",
    returns={
        "pressure_mpa": Metric("mpa", "interface pressure", priority=0),
        "hub_hoop_stress_mpa": Metric("mpa", "tensile stress at bore"),
        "holding_force_n": Metric("n", "axial friction limit", priority=0),
        "holding_torque_nmm": Metric("nmm", "torsional friction limit"),
    },
    keywords=("shrink fit", "shaft interference", "push out force", "Lame equations", "friction torque"),
    errors=("E_PARAM_RANGE",),
    validated_by=("tests/ops/calc/test_mechanical.py::test_press_fit",),
    examples=[
        Example(
            {
                "shaft_d_mm": 20,
                "hub_od_mm": 40,
                "interference_mm": 0.02,
                "length_mm": 10,
                "e_shaft_mpa": 210000,
                "e_hub_mpa": 210000,
            },
            expect={"pressure_mpa": (78.75, 1e-8)},
        )
    ],
)
def press_fit(
    shaft_d_mm: PosLength,
    hub_od_mm: PosLength,
    interference_mm: PosLength,
    length_mm: PosLength,
    e_shaft_mpa: Stress,
    e_hub_mpa: Stress,
    poisson_shaft_ratio: Ratio = 0.3,
    poisson_hub_ratio: Ratio = 0.3,
    friction_ratio: Ratio = 0.15,
    shaft_id_mm: NonNegLength = 0,
) -> Result:
    """Calculate elastic press-fit pressure and separate axial and torque limits.

    Args:
        shaft_d_mm: nominal contact diameter.
        hub_od_mm: hub outside diameter.
        interference_mm: diametral interference.
        length_mm: contact length.
        e_shaft_mpa: shaft Young's modulus.
        e_hub_mpa: hub Young's modulus.
        poisson_shaft_ratio: shaft Poisson ratio.
        poisson_hub_ratio: hub Poisson ratio.
        friction_ratio: static friction coefficient.
        shaft_id_mm: shaft bore, zero for solid.
    """
    d = shaft_d_mm
    require(shaft_id_mm < d, "shaft_id_mm", "< shaft_d_mm")
    require(hub_od_mm > d, "hub_od_mm", "> shaft_d_mm")
    require(interference_mm < d, "interference_mm", "< shaft_d_mm")
    require(friction_ratio >= 0, "friction_ratio", ">= 0")
    require(-1 < poisson_shaft_ratio < 0.5, "poisson_shaft_ratio", "between -1 and 0.5 (exclusive)")
    require(-1 < poisson_hub_ratio < 0.5, "poisson_hub_ratio", "between -1 and 0.5 (exclusive)")
    hub = (hub_od_mm**2 + d * d) / ((hub_od_mm - d) * (hub_od_mm + d))
    shaft = (d * d + shaft_id_mm**2) / ((d - shaft_id_mm) * (d + shaft_id_mm))
    compliance = (hub + poisson_hub_ratio) / positive("e_hub_mpa", e_hub_mpa) + (
        shaft - poisson_shaft_ratio
    ) / positive("e_shaft_mpa", e_shaft_mpa)
    p = interference_mm / (d * compliance)
    force = friction_ratio * p * pi * d * length_mm
    return Result(
        data={
            "pressure_mpa": p,
            "hub_hoop_stress_mpa": p * hub,
            "holding_force_n": force,
            "holding_torque_nmm": force * d / 2,
        },
        method="analytic",
        accuracy={"rel": 1e-10},
    )
