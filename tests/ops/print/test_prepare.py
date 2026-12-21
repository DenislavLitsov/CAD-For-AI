"""Bed-fit proofs, registration dowels and slicer-only support exclusion meshes."""

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, fixture_model

BAR = "fixture:box:x_mm=400,y_mm=40,z_mm=10"


def test_two_halves():
    result = call("print.split_for_bed", model=BAR, feature="seam")
    assert result.data["parts"] == 2
    assert result.data["volume_mm3"] == pytest.approx(160000)
    assert result.data["cuts"]["rows"] == [["seam.cut[1]", "x", 0]]
    assert result.data["pins"]["rows"] == []
    assert set(result.models) == {"part1", "part2"}
    for i, part in enumerate(result.models.values()):
        assert part.volume_mm3() == pytest.approx(80000)
        assert part.bbox()[0][0] == pytest.approx(-200 + 200 * i)
        assert "seam.cut[1]" in part.names.names()
        assert call("print.place", model=part).data["fits_bed"]


def test_dowel():
    result = call("print.split_for_bed", model=BAR, joint="dowel", dowel_mm=4, clearance_mm=0.2)
    assert result.data["parts"] == 2 and len(result.data["pins"]["rows"]) == 2
    a, b = result.models["part1"], result.models["part2"]
    for row in result.data["pins"]["rows"]:
        pin, left, right, axis, point, dia, length, depth, gap = row
        assert [left, right, axis] == ["part1", "part2", "x"]
        assert dia == 4 and gap == 0.2 and point[0] == 0 and 0 < length < 2 * depth
        actual = result.models[pin]
        assert np.subtract(*actual.bbox()[::-1]) == pytest.approx([dia, dia, length])
        fitted = actual.manifold.translate((0, 0, -length / 2)).rotate((0, 90, 0)).translate(point)
        assert all((part.manifold ^ fitted).volume() == pytest.approx(0, abs=1e-8) for part in (a, b))
    # Two 48-sided bores across two halves, depth 6 mm per half.
    removed = 2 * 12 * 24 * 2.2**2 * math.sin(math.tau / 48)
    assert result.data["socket_volume_mm3"] == pytest.approx(removed)
    assert result.data["volume_mm3"] + removed == pytest.approx(result.data["input_volume_mm3"])


@pytest.mark.parametrize(
    ("size", "n", "cuts"), [((400, 400, 10), 4, 2), ((100, 40, 510), 3, 2), ((221, 40, 10), 1, 0), ((40, 60, 10), 1, 0)]
)
def test_grid(size, n, cuts):
    result = call("print.split_for_bed", model="fixture:box:x_mm={},y_mm={},z_mm={}".format(*size))
    assert result.data["parts"] == n and len(result.data["cuts"]["rows"]) == cuts
    assert result.data["volume_mm3"] == pytest.approx(math.prod(size))
    for key, angle, extents, volume in result.data["pieces"]["rows"]:
        piece = result.models[key]
        assert call("print.place", model=piece, rotate_deg=angle).data["fits_bed"]
        assert np.all(np.asarray(extents) <= np.array([220, 220, 250]) + 1e-6)
        assert volume == pytest.approx(piece.volume_mm3())


def test_unsafe_joint():
    with pytest.raises(CadError, match="dowel location"):
        call("print.split_for_bed", model="fixture:box:x_mm=400,y_mm=10,z_mm=2", joint="dowel")
    with pytest.raises(CadError, match="clearance"):
        call("print.split_for_bed", model=BAR, joint="dowel", dowel_mm=2, clearance_mm=1)
    with pytest.raises(CadError) as err:
        call("print.split_for_bed", model="fixture:box:x_mm=100000,y_mm=10,z_mm=2")
    assert err.value.code == "E_TOO_LARGE"


def test_blockers():
    result = call("print.support_blocker", model="fixture:cube", region="cube.top+cube.bottom")
    assert result.data == pytest.approx({"zones": 2, "volume_mm3": 200})
    assert sorted(m.bbox()[0][2] for m in result.models.values()) == pytest.approx([-0.5, 9.5])
    for zone in result.models.values():
        assert zone.meta["zone"]["role"] == "modifier"
        assert zone.meta["zone"]["settings"] == {"enable_support": False}
    a, _ = fixture_model("cube")
    bodies = a.evolve(manifold=a.manifold + a.translate((24, 0, 0)).manifold)
    both = call("print.support_blocker", model=bodies, region="all")
    assert both.data == pytest.approx({"zones": 2, "volume_mm3": 2000})


def test_qualified_region():
    result = call("print.support_blocker", model="fixture:cube", region="fixture:cube::cube.top")
    assert result.data["zones"] == 1 and result.models["zone_1"].bbox()[0][2] == pytest.approx(9.5)
    with pytest.raises(CadError) as err:
        call("print.support_blocker", model="fixture:cube", region="fixture:box::all")
    assert err.value.code == "E_PARAM_RANGE"
    with pytest.raises(CadError):
        call("print.support_blocker", model="fixture:cube", region="edges(all)")
