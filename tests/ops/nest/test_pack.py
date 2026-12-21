"""Independently replay placements and inspect the resulting cut contours."""

import itertools
import math

import pytest
from shapely import affinity
from shapely.geometry import Polygon

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call

ANGLE = "fixture:right_wedge:a_mm=50,b_mm=50,t_mm=3"
SQUARE = "fixture:box:x_mm=50,y_mm=50,z_mm=3"


def test_rect():
    r = call("nest.rect", parts=[SQUARE] * 5, sheet_mm=[100, 100])
    assert (r.data["placed"], r.data["sheets"]) == (5, 2)
    assert r.data["utilisation_ratio"] == pytest.approx(0.625)
    assert r.models["out"].regions("SHEET_1").area == pytest.approx(10000)
    assert r.models["out"].regions("SHEET_2").area == pytest.approx(2500)
    rotated = call("nest.rect", parts=["fixture:box:x_mm=30,y_mm=60,z_mm=1"], sheet_mm=[70, 40], gap_mm=5)
    assert rotated.data["min_edge_mm"] == 5 and rotated.data["min_gap_mm"] is None
    assert rotated.data["placements"]["rows"][0][2] == 90
    assert call("nest.rect", parts=[ANGLE] * 8, sheet_mm=[100, 100]).data["sheets"] == 2


@pytest.mark.parametrize("gap,size", [(0, 100), (2, 120), (3, 120)])
def test_true_shape(gap, size):
    from cad_for_ai.ops.nest import layout as _layout  # noqa:F401

    r = call("nest.true_shape", parts=[ANGLE] * 8, sheet_mm=[size, size], gap_mm=gap)
    assert r.data["sheets"] == 1 and r.data["placed"] == 8
    assert r.data["utilisation_ratio"] == pytest.approx(10000 / size**2)
    assert r.models["out"].regions("SHEET_1").area == pytest.approx(10000)
    shapes = []
    for j, (index, sheet, angle, offset, area) in enumerate(r.data["placements"]["rows"]):
        assert index == j and sheet == 1 and angle % 90 == 0 and area == pytest.approx(1250)
        origin = Polygon([(0, 0), (50, 0), (0, 50)])
        poly = affinity.translate(affinity.rotate(origin, angle, origin=(0, 0)), *offset)
        assert min(poly.bounds[:2]) >= gap - 1e-7 and max(poly.bounds[2:]) <= size - gap + 1e-7
        shapes.append(poly)
    for a, b in itertools.combinations(shapes, 2):
        assert a.intersection(b).area < 1e-7
        assert a.distance(b) >= gap - 1e-7
    if gap == 0:
        limited = call("nest.true_shape", parts=[ANGLE] * 8, sheet_mm=[100, 100], rotations=1)
        assert limited.data["sheets"] > 1


def test_cutouts_and_flats():
    r = call("nest.true_shape", parts=["fixture:sketch_plate", "fixture:flat_square"], sheet_mm=[160, 80], gap_mm=4)
    shape = r.models["out"].regions("SHEET_1")
    assert shape.area == pytest.approx(4900 - 25 * math.pi, abs=0.3)
    assert r.data["min_gap_mm"] >= 4 - 1e-8
    assert sum(len(part.interiors) for part in shape.geoms) == 1


@pytest.mark.brep
def test_bent_material():
    result = call("nest.rect", parts=["fixture:part_sheet_l"] * 2, sheet_mm=[100, 100], gap_mm=2)
    assert result.models["out"].regions("SHEET_1").area == pytest.approx(20 * (42 + 1.5 * math.pi))


@pytest.mark.parametrize("op", ["nest.rect", "nest.true_shape"])
@pytest.mark.parametrize(
    "params", [{"parts": []}, {"sheet_mm": [0, 60]}, {"sheet_mm": [30, 50]}, {"gap_mm": 26}, {"gap_mm": -1}]
)
def test_bad_stock(op, params):
    with pytest.raises(CadError) as err:
        call(op, **{"parts": [SQUARE], "sheet_mm": [100, 100], **params})
    assert err.value.code == "E_PARAM_RANGE"
