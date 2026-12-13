"""Acceptance of part.split (section 8.4): split the box at mid height (above / below by the plane normal, cut faces
named <feature>.cut), keep one side, a plane of another orientation, and a plane that misses."""

from __future__ import annotations

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.part import split as _split  # noqa: F401 - registers part.split
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep

REL = 1e-6  # declared accuracy of part ops
BOX = "fixture:box:kernel=brep"  # 10 x 20 x 30, z 0..30, x -5..5


def test_split_a_box_at_mid_height() -> None:
    """plane:z=10 (normal +z): above 10 x 20 x 20 = 4000, below 10 x 20 x 10 = 2000, models above and below (no
    out); each has a cut face sp.cut of 200 at z = 10 and keeps box.top / box.bottom on its side."""
    res = call("part.split", model=BOX, plane="plane:z=10", feature="sp")
    assert res.data["volumes_mm3"]["above"] == approx(4000.0, rel=REL)
    assert res.data["volumes_mm3"]["below"] == approx(2000.0, rel=REL)
    assert set(res.models) == {"above", "below"}
    above, below = res.models["above"], res.models["below"]
    cut = above.face_props(above.names.ids("sp.cut")[0])
    assert cut.area_mm2 == approx(200.0, rel=REL) and cut.centroid_mm[2] == pytest.approx(10, abs=1e-9)
    assert "box.top" in above.names.names() and "box.top" not in below.names.names()
    assert "box.bottom" in below.names.names() and "sp.cut" in below.names.names()


def test_keep_one_side_and_tilted_plane() -> None:
    """keep=above returns models.out only; plane:x=2 (normal +x): above is x 2..5 (3 x 20 x 30 = 1800), below 4200."""
    res = call("part.split", model=BOX, plane="plane:z=10", keep="above")
    assert set(res.models) == {"out"} and set(res.data["volumes_mm3"]) == {"above"}
    side = call("part.split", model=BOX, plane="plane:x=2")
    assert side.data["volumes_mm3"]["above"] == approx(1800.0, rel=REL)
    assert side.data["volumes_mm3"]["below"] == approx(4200.0, rel=REL)


def test_plane_missing_the_model_fails() -> None:
    """plane:z=50 lies above the box: nothing above (E_GEOM_EMPTY naming plane); keep=below then returns the whole
    box (6000)."""
    with pytest.raises(CadError) as err:
        call("part.split", model=BOX, plane="plane:z=50")
    assert err.value.code == "E_GEOM_EMPTY" and err.value.param == "plane"
    below = call("part.split", model=BOX, plane="plane:z=50", keep="below")
    assert below.data["volumes_mm3"]["below"] == approx(6000.0, rel=REL)
