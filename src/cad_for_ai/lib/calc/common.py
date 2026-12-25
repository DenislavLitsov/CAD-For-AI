"""Bounds and profile lookup shared by the engineering calculators."""

from __future__ import annotations

import math
from collections.abc import Iterator
from contextlib import contextmanager

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError


@contextmanager
def numeric_range() -> Iterator[None]:
    """Keep out-of-range engineering inputs from becoming internal errors or null measurements."""
    try:
        yield
    except (OverflowError, ZeroDivisionError):
        raise CadError(
            "E_PARAM_RANGE",
            "The supplied values exceed the numeric range of this calculation.",
            "Verify the input units, dimensions and load magnitudes.",
        ) from None


def check_finite(*values: float | None) -> None:
    if any(v is not None and not math.isfinite(v) for v in values):
        raise OverflowError


def require(condition: bool, param: str, constraint: str) -> None:
    if not condition:
        raise CadError("E_PARAM_RANGE", f"{param} must be {constraint}", f"use {param} {constraint}", param=param)


def shown(key: str, value: float) -> str:
    """The number as the reply prints it under `key`, for warnings and summaries that repeat it."""
    from cad_for_ai.core.render import round_value
    from cad_for_ai.core.units import format_number

    return format_number(round_value(key, float(value)))


def positive(name: str, value: float | None) -> float:
    if value is None:
        raise CadError("E_PARAM_MISSING", f"missing {name}", f"pass {name}", param=name)
    require(0 < value < math.inf, name, "> 0 and finite")
    return value


def material_value(ctx: Ctx, material: str | None, key: str, explicit: float | None = None) -> float:
    """Explicit parameters win. For isotropic materials G = E/(2(1 + nu))."""
    if explicit is not None:
        return explicit
    if material is None:
        raise CadError("E_PARAM_MISSING", f"missing {key} or material", f"pass {key} or material", param=key)
    if not material.startswith("material:"):
        raise CadError(
            "E_PROFILE_INVALID",
            f"{material!r} is not a material",
            "use a material profile or pass " + key,
            param="material",
        )
    profile = ctx.profile(material)
    value = profile.get(key)
    if value is None and key == "g_mpa":
        e, nu = profile.get("e_mpa"), profile.get("poisson_ratio")
        if isinstance(e, (int, float)) and isinstance(nu, (int, float)) and -1 < nu < 0.5:
            value = e / (2 * (1 + nu))
    if type(value) not in (int, float) or not math.isfinite(value) or (key.endswith("_mpa") and value <= 0):
        raise CadError(
            "E_PROFILE_INVALID",
            f"{material} lacks a usable {key}",
            f"pass {key} directly or use another material",
            param="material",
        )
    return value
