"""Geometry and static Lewis stress of an ideal spur pair."""

from __future__ import annotations

import math
from typing import Annotated

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import Angle, PosLength, Ratio, Torque, Unit
from cad_for_ai.lib.calc.common import check_finite, numeric_range, require
from cad_for_ai.lib.calc.gears import contact_ratio, lewis_factor


@op(
    "calc.gear_pair",
    version="1.3.0",
    cost="instant",
    stability="stable",
    returns={
        "center_distance_mm": Metric("mm", "shaft spacing", priority=0),
        "ratio": Metric("factor", "teeth_2 / teeth_1"),
        "coupling_ratio": Metric("ratio", "signed output angle divided by input angle for parallel joint axes"),
        "contact_ratio": Metric("ratio", "transverse contact ratio", priority=0),
        "base_pitch_mm": Metric("mm", "motion along the line of action per tooth"),
        "contact_path_mm": Metric("mm", "ideal length of the path of contact"),
        "pitch_d1_mm": Metric("mm", "gear one pitch diameter"),
        "pitch_d2_mm": Metric("mm", "gear two pitch diameter"),
        "lewis_stress_mpa": Metric("mpa", "larger tooth bending stress, null without torque"),
        "tangential_force_n": Metric("n", "pitch line force magnitude, null without torque"),
        "radial_force_n": Metric("n", "separating force magnitude, null without torque"),
        "normal_force_n": Metric("n", "force magnitude along the line of action, null without torque"),
        "gear_stresses_mpa": Metric(
            "mpa", "Lewis stresses of gear one and gear two in input order, null without torque", "vec2"
        ),
        "undercut_risk": Metric("bool", "one or both gears are below the ideal full-depth tooth count threshold"),
        "torque_limits_nmm": Metric("nmm", "input torque magnitudes at each supplied Lewis bending limit", "vec2"),
        "limiting_gear": Metric("count", "gear 1 or 2 limiting input torque, first in a tie"),
        "torque_margin_nmm": Metric("nmm", "lower input torque limit minus applied magnitude", priority=0),
        "contact_margin_ratio": Metric("ratio", "contact ratio minus requested minimum"),
    },
    keywords=(
        "involute",
        "spur gears",
        "pinion",
        "speed ratio",
        "Lewis form factor",
        "base pitch",
        "gear centre distance",
        "gear center distance",
        "shaft spacing",
    ),
    errors=("E_PARAM_RANGE", "E_PARAM_CONFLICT"),
    validated_by=(
        "tests/ops/calc/test_mechanical.py::test_spur_pair",
        "tests/ops/calc/test_reference_models.py::test_base_pitch_and_contact_path",
        "tests/ops/calc/test_mechanical_envelopes.py::test_gear_envelope_drives_the_actual_pair",
        "tests/ops/calc/test_design_limits.py::test_gear_stress_limits_use_input_torque",
    ),
    examples=[
        Example(
            {"module_mm": 2, "teeth_1": 20, "teeth_2": 40, "width_mm": 10, "torque_nmm": 1000},
            expect={
                "center_distance_mm": (60, 1e-8),
                "contact_ratio": (1.6352, 0.0001),
                "coupling_ratio": (-0.5, 1e-10),
                "tangential_force_n": (50, 1e-10),
            },
        ),
        Example(
            {
                "module_mm": 2,
                "teeth_1": 20,
                "teeth_2": 30,
                "width_mm": 10,
                "torque_nmm": -1500,
                "stress_limits_mpa": [20, 10],
                "min_contact_ratio": 1.2,
            },
            expect={"limiting_gear": (2, 0), "torque_limits_nmm[1]": (1436, 1e-8), "torque_margin_nmm": (-64, 1e-8)},
            note="The weaker wheel limits the pair even though it has the lower nominal tooth stress.",
        ),
    ],
)
def gear_pair(
    ctx: Ctx,
    module_mm: PosLength,
    teeth_1: int,
    teeth_2: int,
    width_mm: PosLength,
    pressure_deg: Angle = 20,
    torque_nmm: Torque | None = None,
    stress_limits_mpa: Annotated[tuple[float, float], Unit("mpa")] | None = None,
    min_contact_ratio: Ratio | None = None,
) -> Result:
    """Estimate unshifted full-depth spur gear geometry and optional tooth stress.

    Args:
        module_mm: transverse module.
        teeth_1: driving gear teeth.
        teeth_2: driven gear teeth.
        width_mm: effective face width.
        pressure_deg: pressure angle.
        torque_nmm: gear one torque, requires 20 degrees and 12+ teeth.
        stress_limits_mpa: positive nominal tooth bending limits for gears one and two, in order. Supply torque_nmm.
        min_contact_ratio: optional positive minimum transverse contact ratio.

    Notes:
        Static Lewis bending only. Actual tooth shape, dynamic loads and fatigue require separate checks.
        Both torque limits refer to the input shaft. Undercut risk makes a requested screen incomplete.
        Use coupling_ratio with asm.create when both joint axes point in the same direction.
    """
    require(teeth_1 >= 3, "teeth_1", ">= 3")
    require(teeth_2 >= 3, "teeth_2", ">= 3")
    require(0 < pressure_deg < 90, "pressure_deg", "between 0 and 90 degrees (exclusive)")
    if stress_limits_mpa is not None:
        if torque_nmm is None:
            raise CadError(
                "E_PARAM_CONFLICT", "Stress limits need a torque.", "Supply torque_nmm.", param="stress_limits_mpa"
            )
        require(min(stress_limits_mpa) > 0, "stress_limits_mpa", "two positive bending limits")
    angle = math.radians(pressure_deg)
    with numeric_range():
        d1, d2 = module_mm * teeth_1, module_mm * teeth_2
        center = (d1 + d2) / 2
        ratio = teeth_2 / teeth_1
        contact = contact_ratio(teeth_1, teeth_2, angle)
        coupling = -teeth_1 / teeth_2
        base_pitch = math.pi * module_mm * math.cos(angle)
        path = contact * base_pitch
        check_finite(d1, d2, center, ratio, coupling, contact, base_pitch, path)
    small = min(teeth_1, teeth_2)
    stress = tangential = radial = normal = stresses = None
    checks = []
    limits = {}
    if min_contact_ratio is not None:
        require(min_contact_ratio > 0, "min_contact_ratio", "> 0")
        limits["contact_margin_ratio"] = contact - min_contact_ratio
        checks.append(Check("calc.contact_ratio", contact, min_contact_ratio, ">=", "ratio"))
    if torque_nmm is not None:
        if not math.isclose(pressure_deg, 20, rel_tol=1e-10) or small < 12:
            raise CadError(
                "E_PARAM_CONFLICT",
                "Lewis stress needs 20 degree teeth with at least 12 per gear",
                "omit torque_nmm for geometry only",
                param="torque_nmm",
            )
        with numeric_range():
            tangential = 2 * abs(torque_nmm) / d1
            radial = tangential * math.tan(angle)
            normal = math.hypot(tangential, radial)
            stresses = [tangential / (width_mm * module_mm * lewis_factor(n)) for n in (teeth_1, teeth_2)]
            check_finite(width_mm * module_mm, tangential, radial, normal, *stresses)
            if stress_limits_mpa is not None:
                # Both teeth see the same pitch-line force. Convert both limiting
                # forces back through the input radius, including for a reduction.
                torques = [
                    s * width_mm * module_mm * lewis_factor(n) * d1 / 2
                    for s, n in zip(stress_limits_mpa, (teeth_1, teeth_2))
                ]
                check_finite(*torques)
                limits.update(
                    torque_limits_nmm=torques,
                    limiting_gear=torques.index(min(torques)) + 1,
                    torque_margin_nmm=min(torques) - abs(torque_nmm),
                )
                checks.append(Check("calc.torque_margin_nmm", limits["torque_margin_nmm"], 0, ">=", "nmm"))
        stress = max(stresses)
    # sin(30 degrees) can round just below 1/2, putting eight teeth on the
    # wrong side of an exact equality. Ignore only arithmetic noise at 2.
    undercut = small * math.sin(angle) ** 2 < 2 - 4 * math.ulp(2.0)
    if undercut:
        ctx.warn("W_ESTIMATE", "Undercutting is possible. Ideal contact and Lewis stress ignore the cut root.")
    return Result(
        data={
            "center_distance_mm": center,
            "ratio": ratio,
            "coupling_ratio": coupling,
            "contact_ratio": contact,
            "base_pitch_mm": base_pitch,
            "contact_path_mm": path,
            "pitch_d1_mm": d1,
            "pitch_d2_mm": d2,
            "lewis_stress_mpa": stress,
            "tangential_force_n": tangential,
            "radial_force_n": radial,
            "normal_force_n": normal,
            "gear_stresses_mpa": stresses,
            "undercut_risk": undercut,
            **limits,
        },
        checks=checks,
        verdict="incomplete" if checks and undercut else None,
        method="estimate" if stress is not None else "analytic",
    )
