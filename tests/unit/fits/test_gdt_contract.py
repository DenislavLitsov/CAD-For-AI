"""Acceptance case for the geometric tolerance chain."""

import pytest

from cad_for_ai.core.op import acceptance
from cad_for_ai.ops.fit import gdt  # noqa: F401 - register the operation
from cad_for_ai.testing import call


def test_position_allowance_is_radial() -> None:
    (case,) = acceptance("fit.gdt_stack")
    a, b, position = case.params["chain"]
    radius = position["position_d_mm"] / 2
    nominal = a["nominal_mm"] + b["nominal_mm"]
    lo = nominal - a["minus_mm"] - b["minus_mm"] - radius
    hi = nominal + a["plus_mm"] + b["plus_mm"] + radius
    actual = call("fit.gdt_stack", **case.params).data
    assert (actual["min_mm"], actual["max_mm"], actual["range_mm"]) == pytest.approx((lo, hi, hi - lo))
    assert case.expect["min_mm"][0] == pytest.approx(lo)
    assert case.expect["max_mm"][0] == pytest.approx(hi)
    assert case.expect["range_mm"][0] == pytest.approx(hi - lo)
