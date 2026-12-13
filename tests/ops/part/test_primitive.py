"""Acceptance of part.primitive (section 8.4): exact volumes and areas of the five primitives, the roles of 2.6, and
the align option."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.part import primitive as _primitive  # noqa: F401 - registers part.primitive
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep

REL = 1e-6  # declared accuracy of part ops (BRepGProp on exact geometry)


def test_box_volume_area_and_roles() -> None:
    """A 10 x 20 x 30 box: V = 6000, A = 2 (200 + 600 + 300) = 2200, six faces named top bottom side[+x|-x|+y|-y]
    under the feature id; centred at the origin by default."""
    res = call("part.primitive", shape="box", size_mm=[10, 20, 30], feature="blk")
    assert res.data["volume_mm3"] == approx(6000.0, rel=REL)
    assert res.data["area_mm2"] == approx(2200.0, rel=REL)
    assert res.data["faces"] == 6
    model = res.models["out"]
    assert model.names.names() == [
        "blk.bottom",
        "blk.side[+x]",
        "blk.side[+y]",
        "blk.side[-x]",
        "blk.side[-y]",
        "blk.top",
    ]
    (x0, y0, z0), (x1, y1, z1) = model.bbox()
    assert (x0, y0, z0) == pytest.approx((-5, -10, -15), abs=1e-6)
    assert (x1, y1, z1) == pytest.approx((5, 10, 15), abs=1e-6)
    top = model.face_props(model.names.ids("blk.top")[0])
    assert top.normal == pytest.approx((0, 0, 1))


@pytest.mark.parametrize(
    ("params", "volume", "area", "names"),
    [
        (
            {"shape": "cylinder", "r_mm": 5, "h_mm": 20},
            math.pi * 25 * 20,
            2 * math.pi * 25 + 2 * math.pi * 5 * 20,
            ["s.bottom", "s.top", "s.wall"],
        ),
        (
            {"shape": "cone", "r_mm": 10, "r2_mm": 5, "h_mm": 12},
            math.pi * 12 / 3 * (100 + 50 + 25),
            math.pi * (100 + 25) + math.pi * 15 * 13,
            ["s.bottom", "s.top", "s.wall"],
        ),
        (
            {"shape": "cone", "r_mm": 10, "h_mm": 20},
            math.pi * 20 / 3 * 100,
            math.pi * 100 + math.pi * 10 * math.sqrt(500),
            ["s.bottom", "s.wall"],
        ),
        ({"shape": "sphere", "r_mm": 10}, 4 / 3 * math.pi * 1000, 4 * math.pi * 100, ["s.surface"]),
        (
            {"shape": "torus", "r_mm": 20, "minor_r_mm": 5},
            2 * math.pi**2 * 20 * 25,
            4 * math.pi**2 * 20 * 5,
            ["s.surface"],
        ),
    ],
)
def test_round_primitives_match_closed_forms(params: dict, volume: float, area: float, names: list[str]) -> None:
    """Cylinder pi r^2 h, A = 2 pi r^2 + 2 pi r h; frustum pi h/3 (r1^2 + r1 r2 + r2^2), A = pi (r1^2 + r2^2) +
    pi (r1 + r2) s with slant s = sqrt(h^2 + (r1 - r2)^2) = 13; cone pi r^2 h / 3, A = pi r^2 + pi r sqrt(h^2 + r^2);
    sphere 4/3 pi r^3, 4 pi r^2; torus 2 pi^2 R r^2, 4 pi^2 R r."""
    res = call("part.primitive", feature="s", **params)
    assert res.data["volume_mm3"] == approx(volume, rel=REL)
    assert res.data["area_mm2"] == approx(area, rel=REL)
    assert res.models["out"].names.names() == names


def test_align_min_puts_the_box_corner_at_the_origin() -> None:
    """align=min: the bounding-box minimum at the origin (box 0..10, 0..20, 0..30; sphere r 3 in 0..6)."""
    box = call("part.primitive", shape="box", size_mm=[10, 20, 30], align="min").models["out"]
    lo, hi = box.bbox()
    assert lo == pytest.approx((0, 0, 0), abs=1e-6) and hi == pytest.approx((10, 20, 30), abs=1e-6)
    ball = call("part.primitive", shape="sphere", r_mm=3, align="min").models["out"]
    lo, hi = ball.bbox()
    assert lo == pytest.approx((0, 0, 0), abs=1e-6) and hi == pytest.approx((6, 6, 6), abs=1e-6)


def test_missing_and_bad_sizes_are_coded() -> None:
    """A box without size_mm is E_PARAM_MISSING naming size_mm; a torus with minor >= major and a cone with r2 = r
    (a cylinder) are E_PARAM_RANGE."""
    with pytest.raises(CadError) as err:
        call("part.primitive", shape="box")
    assert err.value.code == "E_PARAM_MISSING" and err.value.param == "size_mm"
    with pytest.raises(CadError) as err:
        call("part.primitive", shape="torus", r_mm=5, minor_r_mm=5)
    assert err.value.code == "E_PARAM_RANGE" and err.value.param == "minor_r_mm"
    with pytest.raises(CadError) as err:
        call("part.primitive", shape="cone", r_mm=5, r2_mm=5, h_mm=3)
    assert err.value.code == "E_PARAM_RANGE"


def test_sizes_the_shape_does_not_use_conflict() -> None:
    """size_mm on a cylinder, r_mm on a box and h_mm on a sphere are E_PARAM_CONFLICT naming the parameter, with the
    parameters the shape takes in allowed."""
    for params, name in (
        ({"shape": "cylinder", "r_mm": 5, "h_mm": 10, "size_mm": [1, 2, 3]}, "size_mm"),
        ({"shape": "box", "size_mm": [10, 20, 30], "r_mm": 4}, "r_mm"),
        ({"shape": "sphere", "r_mm": 5, "h_mm": 3}, "h_mm"),
    ):
        with pytest.raises(CadError) as err:
            call("part.primitive", **params)
        assert err.value.code == "E_PARAM_CONFLICT" and err.value.param == name
    assert err.value.allowed == ("r_mm",) or list(err.value.allowed) == ["r_mm"]
