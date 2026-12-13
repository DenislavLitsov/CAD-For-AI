"""Acceptance tests of sketch.fillet (ARCHITECTURE.md 8.3)."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call


def test_all_corners() -> None:
    """Every corner of the 40 x 20 rectangle rounded with r 2: 800 - 4 (4 - pi) r^2 / 4 x 4 = 796.566 (each corner
    loses a square r^2 minus a quarter circle), 4 fillets, the extrusion keys n e s w kept on the trimmed sides."""
    res = call("sketch.fillet", sketch="fixture:sketch_rect", radius_mm=2)
    assert res.data["filleted"] == 4
    assert res.data["area_mm2"] == approx(800 - 4 * (4 - math.pi), rel=1e-12)
    keys = sorted(e["key"] for e in res.models["out"].entities if "key" in e)
    assert keys == ["e", "n", "s", "w"]


def test_one_vertex() -> None:
    """Only the corner at the end of the north edge (e0.p1, the north-west corner): 800 - (4 - pi) = 799.142."""
    res = call("sketch.fillet", sketch="fixture:sketch_rect", radius_mm=2, vertices=["e0.p1"])
    assert res.data["filleted"] == 1
    assert res.data["area_mm2"] == approx(800 - (4 - math.pi), rel=1e-12)


def test_too_big() -> None:
    """r 11 does not fit on the 20 mm sides (two 90 deg corners need 2 r <= 20): E_GEOM_OP_FAILED with the retry
    radius_mm 10 (negative control); r 10 fits."""
    with pytest.raises(CadError) as err:
        call("sketch.fillet", sketch="fixture:sketch_rect", radius_mm=11)
    assert err.value.code == "E_GEOM_OP_FAILED" and err.value.retry == {"radius_mm": 10.0}
    ok = call("sketch.fillet", sketch="fixture:sketch_rect", radius_mm=10)
    assert ok.data["area_mm2"] == approx(800 - 4 * (4 - math.pi) * 25, rel=1e-12)
    with pytest.raises(CadError) as err:
        call("sketch.fillet", sketch="fixture:sketch_rect", radius_mm=1, vertices=["e9.p0"])
    assert err.value.code == "E_REF_NOT_FOUND"
