"""Acceptance tests of sketch.slot (ARCHITECTURE.md 8.3)."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call


def test_slot_area() -> None:
    """Slot 30 x 10 (overall length 30): A = (30 - 10) x 10 + pi 5^2 = 278.540, P = 2 x 20 + 10 pi; keys s0 a0 s1
    a1; length < width is E_PARAM_RANGE (retry length_mm = width_mm)."""
    res = call("sketch.slot", length_mm=30, width_mm=10)
    assert res.data["area_mm2"] == approx(200 + 25 * math.pi, rel=1e-12)
    assert round(res.data["area_mm2"], 3) == 278.540
    assert res.data["perimeter_mm"] == approx(40 + 10 * math.pi, rel=1e-12)
    assert [e["key"] for e in res.models["out"].entities] == ["s0", "a0", "s1", "a1"]
    lo, hi = res.models["out"].bbox()  # SketchModel.bbox reads arcs at 0.01 mm sagitta: extents within 2 x 0.01
    assert hi[0] - lo[0] == approx(30.0, abs=0.02) and hi[1] - lo[1] == approx(10.0, abs=0.02)
    with pytest.raises(CadError) as err:
        call("sketch.slot", length_mm=8, width_mm=10)
    assert err.value.retry == {"length_mm": 10.0}


def test_rotated() -> None:
    """Rotated 90 deg about (5, 5): the same area; the length runs along y (extent 30 in y, 10 in x, read by
    SketchModel.bbox at 0.01 mm sagitta, so within 0.02)."""
    res = call("sketch.slot", length_mm=30, width_mm=10, angle_deg=90, center_mm=[5, 5])
    assert res.data["area_mm2"] == approx(200 + 25 * math.pi, rel=1e-12)
    lo, hi = res.models["out"].bbox()
    assert hi[1] - lo[1] == approx(30.0, abs=0.02) and hi[0] - lo[0] == approx(10.0, abs=0.02)
    ends = [e for e in res.models["out"].entities if e["type"] == "arc"]
    assert sorted(round(e["c"][1], 9) for e in ends) == [-5.0, 15.0] and all(e["c"][0] == approx(5.0) for e in ends)
