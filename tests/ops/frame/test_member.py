"""Analytic bar sections, saw settings and material density."""

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope

pytestmark = pytest.mark.brep
SQUARE = "square_tube_20x20x2"


def member(path, profile=SQUARE, **extra):
    return call("frame.member", profile=profile, material="material:steel_generic", path_mm=path, **extra)


def test_member():
    r = member([[0, 0, 0], [1000, 0, 0]])
    assert r.data["area_mm2"] == 144
    assert r.data["length_mm"] == 1000
    assert r.data["mass_g"] == pytest.approx(1130.4)
    assert r.data["cut_angles_deg"] == [0, 0]
    m = r.models["out"]
    assert m.bbox()[1] == pytest.approx([1000, 10, 10])
    assert call("measure.mass", model=m, material="material:steel_generic").data["mass_g"] == pytest.approx(1130.4)


@pytest.mark.parametrize(
    "stock,area",
    [
        (SQUARE, 144),
        ("rect30x20", 600),
        ("round16", 64 * math.pi),
        ("tube20x2", 36 * math.pi),
        ("angle20x20x3", 111),
        ("channel25x40x3", 252),
        ("i30x60x3x4", 396),
    ],
)
def test_spatial_miters(stock, area):
    r = member([[0, 0, 0], [100, 0, 0], [100, 150, 0], [100, 150, 90]], stock)
    assert r.data["volume_mm3"] == pytest.approx(area * 340, rel=1e-7)
    assert r.data["mass_g"] == pytest.approx(area * 340 * 7.85 / 1000)
    assert r.data["cut_angles_deg"] == pytest.approx([0, 45, 45, 45, 45, 0])
    assert [row[1] for row in r.data["cuts"]["rows"]] == [100, 150, 90]
    assert envelope("check.solid", model=r.models["out"])["verdict"] == "pass"


def test_roll_and_oblique():
    a = member([[1, 2, 3], [1, 2, 103]], "rect_tube_30x10x2")
    b = member([[1, 2, 3], [1, 2, 103]], "rect_tube_30x10x2", roll_deg=90)
    assert a.models["out"].bbox()[1] == pytest.approx((16, 7, 103))
    assert b.models["out"].bbox()[1] == pytest.approx((6, 17, 103))
    oblique = member([[0, 0, 0], [100, 0, 0], [150, 50, 0]])
    assert oblique.data["cut_angles_deg"] == pytest.approx([0, 22.5, 22.5, 0])


@pytest.mark.parametrize(
    "change",
    [
        {"path_mm": [[0, 0, 0]]},
        {"path_mm": [[0, 0, 0], [0, 0, 0]]},
        {"path_mm": [[0, 0, 0], [30, 0, 0], [1, 0, 0]]},
        {"profile": "square_tube_20x20x12"},
        {"profile": "square_tube_20x30x2"},
        {"material": "printer:fdm_generic_0.4"},
    ],
)
def test_invalid(change):
    with pytest.raises(CadError) as err:
        call(
            "frame.member",
            **{"path_mm": [[0, 0, 0], [100, 0, 0]], "profile": SQUARE, "material": "material:steel_generic", **change},
        )
    assert err.value.code != "E_INTERNAL"
