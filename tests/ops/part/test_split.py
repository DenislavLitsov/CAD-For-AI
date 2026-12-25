"""Acceptance of part.split (section 8.4): split the box at mid height (above / below by the plane normal, cut faces
named <feature>.cut), keep one side, a plane of another orientation, and a plane that misses."""

from __future__ import annotations

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.select import select
from cad_for_ai.ops.part import split as _split  # noqa: F401 - registers part.split
from cad_for_ai.testing import approx, call, envelope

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


def test_a_model_far_from_the_origin_is_split_where_it_lies() -> None:
    """The 10 x 20 x 30 box centred at (1000, 0, 0) (z -15..15) split by plane:z=10: above 10 x 20 x 5 = 1000,
    below 10 x 20 x 25 = 5000 (the cutting half-space follows the model, not the plane's origin); the envelope's
    summary lists both sides (a map metric has no generated summary)."""
    import build123d as bd

    from cad_for_ai.kernel.brep import BrepModel

    far = BrepModel.from_shape((bd.Pos(1000, 0, 0) * bd.Box(10, 20, 30)).wrapped, feature="far")
    res = call("part.split", model=far, plane="plane:z=10", feature="sp")
    assert res.data["volumes_mm3"]["above"] == approx(1000.0, rel=REL)
    assert res.data["volumes_mm3"]["below"] == approx(5000.0, rel=REL)
    env = envelope("part.split", model=BOX, plane="plane:z=10", detail="summary")
    assert env["summary"] == "above 4000 mm3, below 2000 mm3"


def test_what_one_half_keeps_is_not_lost() -> None:
    """A tag on the top and a rule for the bottom of the box, split at z = 10: each half keeps the one of its faces, so
    the summary does not say that anything is lost; the warnings are marked as resolved and say which half has them.
    With keep=above the bottom is thrown away with its rule: then it is lost, and the summary says so."""
    box = call("model.tag", model=BOX, name="lid", select="box.top").models["out"]
    box = call("model.intent", model=box, kind="no_seam", targets=["box.bottom"], id="seam").models["out"]
    both = envelope("part.split", model=box, plane="plane:z=10")
    assert both["summary"] == "above 4000 mm3, below 2000 mm3"
    assert [(w["code"], w["msg"].split(" (resolved")[0]) for w in both["warn"]] == [
        ("W_TAG_LOST", "part.split: tag lid only on above"),
        ("W_INTENT_LOST", "part.split: intent seam only on below"),
    ]
    halves = call("part.split", model=box, plane="plane:z=10").models
    assert dict(halves["above"].tags) == {"lid": "box.top"} and not halves["above"].intents
    assert not halves["below"].tags and [i.targets for i in halves["below"].intents] == [("box.bottom",)]
    one = envelope("part.split", model=box, plane="plane:z=10", keep="above")
    assert one["summary"].endswith("(intent lost)")
    assert [w["msg"] for w in one["warn"]] == ["part.split: intent seam removed (target box.bottom gone)"]


def test_a_face_on_both_halves_keeps_its_tag_on_both() -> None:
    """A tag on the side face goes with both parts of this face; nothing is said, since nothing is missing."""
    box = call("model.tag", model=BOX, name="left", select="faces(normal=-x)").models["out"]
    env = envelope("part.split", model=box, plane="plane:z=10")
    assert "warn" not in env or not env["warn"]
    for side, height in (("above", 20), ("below", 10)):
        half = call("part.split", model=box, plane="plane:z=10").models[side]
        (face,) = (half.face_props(i) for i in select(half, "left").ids)
        assert face.area_mm2 == approx(20 * height, rel=REL) and face.normal == approx((-1, 0, 0), abs=1e-9)
