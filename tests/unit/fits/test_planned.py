"""Acceptance case for the geometric tolerance chain."""

import pytest

from cad_for_ai.core.op import acceptance
from cad_for_ai.ops.fit import planned  # noqa: F401 - register interface


def test_position_allowance_is_radial() -> None:
    (case,) = acceptance("fit.gdt_stack")
    a, b, position = case.params["chain"]
    radius = position["position_d_mm"] / 2
    nominal = a["nominal_mm"] + b["nominal_mm"]
    lo = nominal - a["minus_mm"] - b["minus_mm"] - radius
    hi = nominal + a["plus_mm"] + b["plus_mm"] + radius
    assert case.expect["min_mm"][0] == pytest.approx(lo)
    assert case.expect["max_mm"][0] == pytest.approx(hi)
    assert case.expect["range_mm"][0] == pytest.approx(hi - lo)
