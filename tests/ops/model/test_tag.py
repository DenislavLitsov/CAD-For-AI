"""Acceptance tests of model.tag (sections 2.6 and 8.15) on core fixtures."""

from __future__ import annotations

from typing import Any

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.select import select
from cad_for_ai.testing import call


def test_tag_top_face_of_box(ws: Any) -> None:
    """fixture:box (10 x 20 x 30): faces(normal=+z) is the one face box.top; the tag stores the selector, and the
    saved version resolves the tag to that face (area 10 x 20 = 200 mm2)."""
    res = call("model.tag", model="fixture:box", name="lid", select="faces(normal=+z)")
    assert res.data == {"matched": 1, "names": ["box.top"]}
    ref = res.models["out"]
    model = ws.load(ref) if isinstance(ref, str) else ref
    assert model.tags["lid"] == "faces(normal=+z)"
    sel = select(model, "lid")
    assert sel.names == ("box.top",)
    assert model.face_props(sel.ids[0]).area_mm2 == pytest.approx(200.0)


def test_tag_survives_translation(ws: Any) -> None:
    """A second tag on the tagged version keeps the first (kernel.carry unites the input's tags), and both resolve:
    lid -> box.top, sides -> the four box.side faces."""
    first = call("model.tag", model="fixture:box", name="lid", select="faces(normal=+z)")
    second = call(
        "model.tag",
        model=first.models["out"],
        name="sides",
        select="faces(normal=+x)+faces(normal=-x)+faces(normal=+y)+faces(normal=-y)",
    )
    assert second.data["matched"] == 4
    model = second.models["out"]
    model = ws.load(model) if isinstance(model, str) else model
    assert set(model.tags) == {"lid", "sides"}
    assert select(model, "lid").names == ("box.top",)
    assert len(select(model, "sides").ids) == 4


def test_errors(ws: Any) -> None:
    """Negative controls: a name that is not [a-z][a-z0-9_]* is E_PARAM_TYPE; a tag already on the model is
    E_PARAM_CONFLICT with a retry name; a selector matching nothing is E_REF_NOT_FOUND."""
    with pytest.raises(CadError) as info:
        call("model.tag", model="fixture:box", name="Lid.top", select="faces(normal=+z)")
    assert info.value.code == "E_PARAM_TYPE"
    tagged = call("model.tag", model="fixture:box", name="lid", select="faces(normal=+z)")
    with pytest.raises(CadError) as info:
        call("model.tag", model=tagged.models["out"], name="lid", select="faces(normal=-z)")
    assert info.value.code == "E_PARAM_CONFLICT" and info.value.retry == {"name": "lid_2"}
    with pytest.raises(CadError) as info:
        call("model.tag", model="fixture:box", name="holes", select="faces(type=cyl)")
    assert info.value.code == "E_REF_NOT_FOUND"


def test_point_selector_stores_a_fingerprint(ws: Any) -> None:
    """A selector by position (near=) stores the faces' fingerprints ("fp:" + JSON), which still select box.top."""
    res = call("model.tag", model="fixture:box", name="spot", select="face(near=(0,0,30))")
    model = res.models["out"]
    model = ws.load(model) if isinstance(model, str) else model
    assert model.tags["spot"].startswith("fp:")
    assert select(model, "spot").names == ("box.top",)
