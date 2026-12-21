"""Approximate proof load and torque-preload relation for a single metric fastener."""

from __future__ import annotations

import math
import re
from typing import Annotated

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import Force, PosLength, Torque, Unit
from cad_for_ai.lib.calc.common import check_finite, numeric_range, positive, require


def _row(ctx: Ctx, table: str, key: str, param: str) -> dict:
    try:
        row = ctx.table(table, key)
    except CadError as err:
        if err.code != "E_REF_NOT_FOUND" or err.allowed is None:
            raise
        raise CadError(
            "E_PARAM_RANGE",
            f"unknown {param} {key!r}",
            f"use a {param} in {table}",
            param=param,
            allowed=err.allowed,
            did_you_mean=err.did_you_mean,
        ) from err
    if not isinstance(row, dict):
        raise CadError("E_SCHEMA_INVALID", f"bad {table} record for {key}", "check the table override")
    return row


def _number(row: dict, key: str, source: str) -> float:
    v = row.get(key)
    if type(v) not in (int, float) or not 0 < v < math.inf:
        raise CadError("E_SCHEMA_INVALID", f"{source} requires a positive {key}", "check the table override")
    return v


@op(
    "calc.bolt",
    version="1.3.0",
    cost="instant",
    stability="stable",
    returns={
        "stress_area_mm2": Metric("mm2", "nominal tensile area"),
        "preload_n": Metric("n", "initial tension", priority=0),
        "torque_nmm": Metric("nmm", "tightening torque"),
        "proof_load_n": Metric("n", "tensile proof load"),
        "proof_stress_mpa": Metric("mpa", "proof stress taken from the selected grade and diameter band"),
        "axial_stress_mpa": Metric("mpa", "preload plus the assigned axial load divided by tensile area"),
        "proof_margin_n": Metric("n", "proof load less preload and the assigned additional tension"),
        "utilisation_ratio": Metric("ratio", "preload plus axial load / proof", priority=0),
        "preload_range_n": Metric("n", "least and greatest preload across torque and nut factor ranges", "vec2"),
        "torque_range_nmm": Metric("nmm", "applied torque range or torque needed for a target preload", "vec2"),
        "worst_utilisation_ratio": Metric("ratio", "greatest tension / proof across supplied ranges", priority=0),
        "min_proof_margin_n": Metric("n", "smallest axial proof margin across supplied ranges"),
        "preload_margin_n": Metric("n", "lowest initial preload minus the requested minimum", priority=0),
    },
    keywords=("metric screw", "nut factor", "bolt preload", "bolt tensile proof load", "tightening torque", "fastener"),
    errors=("E_PARAM_MISSING", "E_PARAM_RANGE", "E_PARAM_CONFLICT", "E_SCHEMA_INVALID"),
    exclusive=[("preload_n", "torque_nmm")],
    validated_by=(
        "tests/ops/calc/test_mechanical.py::test_bolt",
        "tests/ops/calc/test_mechanical.py::test_bolt_table_override",
        "tests/ops/calc/test_reference_models.py::test_bolt_at_proof_limit",
        "tests/ops/calc/test_mechanical_envelopes.py::test_nut_factor_range_matches_actual_fastener_and_independent_cases",
        "tests/ops/calc/test_design_limits.py::test_torque_and_friction_extrema",
    ),
    examples=[
        Example(
            {"size": "M6", "torque_nmm": 10000},
            expect={"preload_n": (8333.333, 0.01), "stress_area_mm2": (20.12, 0.01)},
        ),
        Example(
            {"size": "M8", "preload_n": 12000, "load_n": 10000, "grade": "8.8"},
            expect={"torque_nmm": (19200, 1e-6), "proof_stress_mpa": (580, 0)},
            note="The assigned bolt tension exceeds the proof load. Inspect the negative proof margin.",
        ),
        Example(
            {"size": "M6", "torque_nmm": 9000, "k_factor_range": [0.12, 0.25]},
            expect={"preload_n": (7500, 1e-8), "preload_range_n[0]": (6000, 1e-8), "preload_range_n[1]": (12500, 1e-8)},
            note="At fixed torque the low nut factor can exceed proof despite an acceptable nominal load.",
        ),
        Example(
            {
                "size": "M6",
                "torque_nmm": 6000,
                "torque_range_nmm": [5400, 6600],
                "k_factor_range": [0.15, 0.25],
                "min_preload_n": 4000,
            },
            expect={"preload_range_n[0]": (3600, 1e-8), "preload_margin_n": (-400, 1e-8)},
            note="The nominal preload is enough, but the low torque and high nut factor miss the target.",
        ),
    ],
)
def bolt(
    ctx: Ctx,
    size: str,
    pitch_mm: PosLength | None = None,
    grade: str = "8.8",
    torque_nmm: Torque | None = None,
    preload_n: Force | None = None,
    k_factor: float = 0.2,
    load_n: Force = 0,
    k_factor_range: tuple[float, float] | None = None,
    torque_range_nmm: Annotated[tuple[float, float], Unit("nmm")] | None = None,
    min_preload_n: Force | None = None,
) -> Result:
    """Estimate metric bolt preload and axial proof utilisation with T = K F d.

    Args:
        size: metric thread, e.g. M6 or M6x1.
        pitch_mm: optional pitch, defaults to coarse.
        grade: property class in bolt_grades.
        torque_nmm: applied torque.
        preload_n: target preload instead of torque.
        k_factor: nut factor for these surfaces.
        load_n: additional axial tension assigned to the bolt.
        k_factor_range: optional low and high nut factors enclosing k_factor.
        torque_range_nmm: independent applied torque bounds enclosing torque_nmm. Omit for target preload.
        min_preload_n: optional minimum initial bolt tension required across all supplied ranges.

    Notes:
        Static axial estimate. It omits torsion, joint stiffness, preload loss and fatigue.
        Check actual torque and friction for the joint. The initial preload is not the residual clamp force.
    """
    positive("k_factor", k_factor)
    if k_factor_range is not None:
        low, high = k_factor_range
        require(0 < low <= k_factor <= high < math.inf, "k_factor_range", "0 < low <= k_factor <= high")
    require(load_n >= 0, "load_n", ">= 0")
    if min_preload_n is not None:
        require(min_preload_n >= 0, "min_preload_n", ">= 0")
    if torque_range_nmm is not None:
        if torque_nmm is None:
            raise CadError(
                "E_PARAM_CONFLICT",
                "Torque range requires torque_nmm.",
                "Specify applied torque instead of preload_n.",
                param="torque_range_nmm",
            )
        require(
            0 <= torque_range_nmm[0] <= torque_nmm <= torque_range_nmm[1],
            "torque_range_nmm",
            "0 <= minimum <= torque_nmm <= maximum",
        )
    if torque_nmm is None and preload_n is None:
        raise CadError(
            "E_PARAM_MISSING", "missing torque_nmm or preload_n", "give a torque or target preload", param="torque_nmm"
        )
    size = size.strip().upper()
    split = re.fullmatch(r"(M\d+(?:\.\d+)?)\s*[X×]\s*(\d+(?:\.\d+)?)", size)
    if split:
        if pitch_mm is not None:
            raise CadError("E_PARAM_CONFLICT", "size already includes pitch", "omit pitch_mm", param="pitch_mm")
        size = split.group(1)
        pitch_mm = float(split.group(2))
    thread = _row(ctx, "iso261", size, "size")
    d = _number(thread, "d_mm", "iso261")
    coarse = _number(thread, "pitch_mm", "iso261")
    pitch = coarse if pitch_mm is None else pitch_mm
    if pitch != coarse:
        fine = thread.get("fine_mm", [])
        if not isinstance(fine, list) or any(type(v) not in (float, int) or not 0 < v < math.inf for v in fine):
            raise CadError("E_SCHEMA_INVALID", "invalid iso261 fine_mm", "use a list of fine pitches")
        if pitch not in fine:
            raise CadError(
                "E_PARAM_RANGE",
                f"{size} does not list pitch {pitch:g} mm",
                "use a listed pitch",
                param="pitch_mm",
                allowed=[coarse, *fine],
            )
    if pitch >= d:
        raise CadError("E_SCHEMA_INVALID", f"{size} pitch must be smaller than its diameter", "check iso261")
    grade = grade.strip()
    if grade == "8.8" and d > 16:
        grade = "8.8>16"
    if grade == "8.8>16" and d <= 16:
        raise CadError("E_PARAM_RANGE", "8.8>16 is for larger bolts", "use 8.8", param="grade", retry={"grade": "8.8"})
    if grade == "9.8" and d > 16:
        raise CadError("E_PARAM_RANGE", "9.8 is limited to 16 mm", "use a supported grade", param="grade")
    proof = _number(_row(ctx, "bolt_grades", grade, "grade"), "proof_mpa", "bolt_grades")
    # Tensile diameter is the mean of ISO basic pitch and root diameters.
    fixed_torque = torque_nmm is not None
    bounds = {}
    with numeric_range():
        area = math.pi * (d - 13 * math.sqrt(3) / 24 * pitch) ** 2 / 4
        capacity = area * proof
        if torque_nmm is not None:
            require(torque_nmm >= 0, "torque_nmm", ">= 0")
            preload = torque_nmm / (k_factor * d)
        else:
            require(preload_n is not None and preload_n >= 0, "preload_n", ">= 0")
            preload = preload_n
            torque_nmm = k_factor * d * preload
        tension = preload + load_n
        usage = tension / capacity
        check_finite(area, capacity, k_factor * d, torque_nmm, preload, usage, tension / area)
        minimum = preload
        if k_factor_range is not None or torque_range_nmm is not None:
            low, high = k_factor_range or (k_factor, k_factor)
            check_finite(low * d, high * d)
            if fixed_torque:
                # F = T/(Kd) increases with T and decreases with K.
                torques = list(torque_range_nmm or (torque_nmm, torque_nmm))
                minimum, maximum = torques[0] / (high * d), torques[1] / (low * d)
            else:
                minimum = maximum = preload
                torques = [low * d * preload, high * d * preload]
            worst = (maximum + load_n) / capacity
            check_finite(minimum, maximum, *torques, worst, capacity - (maximum + load_n))
            bounds = {
                "preload_range_n": [minimum, maximum],
                "torque_range_nmm": torques,
                "worst_utilisation_ratio": worst,
                "min_proof_margin_n": capacity - (maximum + load_n),
            }
    checks = [Check("calc.utilisation_ratio", usage, 1, unit="ratio")]
    if bounds:
        checks.append(Check("calc.worst_utilisation_ratio", bounds["worst_utilisation_ratio"], 1, unit="ratio"))
    if min_preload_n is not None:
        bounds["preload_margin_n"] = minimum - min_preload_n
        checks.append(Check("calc.preload_margin_n", bounds["preload_margin_n"], 0, ">=", "n"))
    return Result(
        data={
            "stress_area_mm2": area,
            "preload_n": preload,
            "torque_nmm": torque_nmm,
            "proof_load_n": capacity,
            "proof_stress_mpa": proof,
            "axial_stress_mpa": tension / area,
            "proof_margin_n": capacity - tension,
            "utilisation_ratio": usage,
            **bounds,
        },
        checks=checks,
        method="estimate",
    )
