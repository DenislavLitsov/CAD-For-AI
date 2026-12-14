"""Small-deflection prismatic Euler-Bernoulli beams with a point or uniform load."""

from __future__ import annotations

from math import degrees
from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Force, Length, LineLoad, PosLength, ProfileRef, SecondMoment, Stress
from cad_for_ai.lib.calc.common import material_value, positive
from cad_for_ai.lib.calc.sections import dimensions, properties

# Magnitudes relative to FL^3/EI, FL, F, FL^2/EI. F includes the whole line load.
_FACTORS = {
    "cantilever_end": (1 / 3, 1, 1, 1 / 2),
    "cantilever_udl": (1 / 8, 1 / 2, 1, 1 / 6),
    "simple_center": (1 / 48, 1 / 4, 1 / 2, 1 / 16),
    "simple_udl": (5 / 384, 1 / 8, 1 / 2, 1 / 24),
    "fixed_center": (1 / 192, 1 / 8, 1 / 2, 0),
    "fixed_udl": (1 / 384, 1 / 12, 1 / 2, 0),
}


@op(
    "calc.beam",
    version="1.0.0",
    cost="instant",
    stability="stable",
    returns={
        "max_deflection_mm": Metric("mm", "peak displacement magnitude", priority=0),
        "max_moment_nmm": Metric("nmm", "largest absolute bending moment"),
        "max_stress_mpa": Metric("mpa", "peak bending stress", priority=0),
        "max_shear_n": Metric("n", "largest shear force"),
        "end_slope_deg": Metric("deg", "free end or support rotation"),
    },
    errors=("E_PARAM_RANGE", "E_PARAM_MISSING", "E_PARAM_CONFLICT", "E_PROFILE_INVALID"),
    exclusive=[("load_n", "w_n_per_mm"), ("e_mpa", "material"), ("i_mm4", "section")],
    keywords=("beam deflection", "cantilever", "uniform load", "three point bending", "Euler Bernoulli"),
    validated_by=(
        "tests/ops/calc/test_sections.py::test_beam_cases",
        "tests/ops/calc/test_sections.py::test_cantilever",
    ),
    examples=[
        Example(
            {
                "case": "cantilever_end",
                "length_mm": 100,
                "e_mpa": 2000,
                "load_n": 10,
                "section": {"shape": "rect", "b_mm": 10, "h_mm": 10},
            },
            expect={"max_deflection_mm": (2, 1e-8), "max_stress_mpa": (6, 1e-8)},
        )
    ],
)
def beam(
    ctx: Ctx,
    case: Literal["cantilever_end", "cantilever_udl", "simple_center", "simple_udl", "fixed_center", "fixed_udl"],
    length_mm: PosLength,
    load_n: Force | None = None,
    w_n_per_mm: LineLoad | None = None,
    e_mpa: Stress | None = None,
    material: ProfileRef | None = None,
    i_mm4: SecondMoment | None = None,
    c_mm: Length | None = None,
    section: dict | None = None,
) -> Result:
    """Compute elastic beam bending, shear and slope with small deflections.

    Args:
        case: supports and load pattern.
        length_mm: span.
        load_n: point force.
        w_n_per_mm: uniform line load for udl cases.
        e_mpa: Young's modulus.
        material: profile instead of e_mpa.
        i_mm4: bending second moment.
        c_mm: extreme fiber distance with i_mm4.
        section: calc.section inputs for x bending instead of i_mm4,c_mm.
    """
    udl = case.endswith("_udl")
    if (udl and load_n is not None) or (not udl and w_n_per_mm is not None):
        raise CadError(
            "E_PARAM_CONFLICT",
            f"wrong load type for {case}",
            "use w_n_per_mm for udl and load_n for point loads",
            param="load_n" if udl else "w_n_per_mm",
        )
    load = w_n_per_mm if udl else load_n
    if load is None:
        key = "w_n_per_mm" if udl else "load_n"
        raise CadError("E_PARAM_MISSING", f"{case} needs {key}", f"pass {key}", param=key)
    force = abs(load) * (length_mm if udl else 1.0)
    if section is None:
        inertia = positive("i_mm4", i_mm4)
        section_mod = inertia / positive("c_mm", c_mm)
    else:
        if c_mm is not None:
            raise CadError("E_PARAM_CONFLICT", "section already defines c_mm", "omit c_mm", param="c_mm")
        shape = section.get("shape")
        if "dims" in section and set(section) - {"shape", "dims"}:
            raise CadError(
                "E_PARAM_UNKNOWN", "extra section fields", "put all dimensions in section.dims", param="section"
            )
        if shape == "angle":
            raise CadError(
                "E_PARAM_RANGE",
                "angle bending couples both axes",
                "use principal-axis i_mm4 and c_mm for a load aligned to that axis",
                param="section",
            )
        dims = section.get("dims", {k: v for k, v in section.items() if k != "shape"})
        props = properties(shape, dimensions(ctx, shape, dims, "section.dims" if "dims" in section else "section"))
        inertia, section_mod = props["ixx_mm4"], props["zx_mm3"]
    e = positive("e_mpa", material_value(ctx, material, "e_mpa", e_mpa))
    defl, moment, shear, slope = _FACTORS[case]
    rotation = force * length_mm**2 / (e * inertia)
    m = moment * force * length_mm
    y = defl * rotation * length_mm
    if y > length_mm / 10:
        ctx.warn("W_ESTIMATE", "Deflection exceeds 10% of span. Verify with a large-deflection model.")
    return Result(
        data={
            "max_deflection_mm": y,
            "max_moment_nmm": m,
            "max_stress_mpa": m / section_mod,
            "max_shear_n": shear * force,
            "end_slope_deg": degrees(slope * rotation),
        },
        method="analytic",
        accuracy={"rel": 1e-10},
    )
