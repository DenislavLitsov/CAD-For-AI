"""Acceptance of part.mirror (section 8.4): mirroring a box off the plane doubles its volume, a symmetric half merges
into itself, image names and keep_original=false."""

from __future__ import annotations

import pytest

from cad_for_ai.kernel.select import select
from cad_for_ai.ops.part import mirror as _mirror  # noqa: F401 - registers part.mirror
from cad_for_ai.ops.part import primitive as _primitive  # noqa: F401 - registers part.primitive
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep

REL = 1e-6  # declared accuracy of part ops


def test_mirror_a_box_off_the_plane_doubles_the_volume() -> None:
    """The 10 x 20 x 30 box with its minimum at the origin (x 0..10) mirrored about yz touches its image along
    x = 0: one solid 20 x 20 x 30 = 12000 spanning x -10..10."""
    box = call("part.primitive", shape="box", size_mm=[10, 20, 30], align="min", feature="box").models["out"]
    res = call("part.mirror", model=box, plane="yz", feature="mir")
    assert res.data["volume_mm3"] == approx(12000.0, rel=REL)
    lo, hi = res.models["out"].bbox()
    assert lo[0] == pytest.approx(-10, abs=1e-6) and hi[0] == pytest.approx(10, abs=1e-6)


def test_half_model_mirrored_onto_itself_merges() -> None:
    """A box centred at the origin is its own mirror image about yz: V stays 6000 and every face keeps its name."""
    box = call("part.primitive", shape="box", size_mm=[10, 20, 30], feature="box").models["out"]
    res = call("part.mirror", model=box, plane="yz", feature="mir")
    assert res.data["volume_mm3"] == approx(6000.0, rel=REL)
    assert res.models["out"].names.names() == box.names.names()


def test_mirror_names_and_keep_original_false() -> None:
    """keep_original=false returns the image alone (x -10..0 for the box at x 0..10); its faces are
    <feature>.mirror[<original name>], the image of box.side[+x] facing -x."""
    box = call("part.primitive", shape="box", size_mm=[10, 20, 30], align="min", feature="box").models["out"]
    res = call("part.mirror", model=box, plane="yz", keep_original=False, feature="mir")
    model = res.models["out"]
    assert res.data["volume_mm3"] == approx(6000.0, rel=REL)
    assert "mir.mirror[box.side[+x]]" in model.names.names() and "box.side[+x]" not in model.names.names()
    face = model.face_props(model.names.ids("mir.mirror[box.side[+x]]")[0])
    assert face.normal == pytest.approx((-1, 0, 0), abs=1e-12)
    lo, hi = model.bbox()
    assert lo[0] == pytest.approx(-10, abs=1e-6) and hi[0] == pytest.approx(0, abs=1e-6)


def test_a_face_given_as_plane_gets_a_retry() -> None:
    """plane="box.side[+x]" is a face, not a plane: E_PARAM_TYPE with retry plane(box.side[+x]); the retry mirrors
    the box about x = 5, so the union is 20 x 20 x 30 = 12000."""
    from cad_for_ai.core.errors import CadError

    with pytest.raises(CadError) as err:
        call("part.mirror", model="fixture:box:kernel=brep", plane="box.side[+x]")
    assert err.value.code == "E_PARAM_TYPE" and err.value.retry == {"plane": "plane(box.side[+x])"}
    res = call("part.mirror", model="fixture:box:kernel=brep", **err.value.retry)
    assert res.data["volume_mm3"] == approx(12000.0, rel=REL)


def test_the_pieces_of_a_mirrored_face_are_numbered() -> None:
    """A groove cuts the top of a 60 x 20 x 10 box into 10 and 40 mm. The image alone has two faces mir.mirror[box.top]:
    they are ~1 and ~2 by their position in the image (x first), as they are when the image is united with the
    original. A tag on the short piece is on the short piece of the image."""
    box = call("part.primitive", shape="box", size_mm=[60, 20, 10], feature="box").models["out"]
    slot = call("part.primitive", shape="box", size_mm=[10, 30, 6], feature="slot").models["out"]
    slot = call("model.transform", model=slot, translate_mm=[-15, 0, 5]).models["out"]
    box = call("part.boolean", a=box, b=slot, op="cut").models["out"]
    short = min(box.names.ids("box.top"), key=lambda i: box.face_props(i).area_mm2)
    box = call("model.tag", model=box, name="short", select=box.names.name(short)).models["out"]
    alone = call("part.mirror", model=box, plane="plane:x=50", keep_original=False, feature="mir").models["out"]
    both = call("part.mirror", model=box, plane="plane:x=50", feature="mir").models["out"]
    for model in (alone, both):
        faces = [model.face_props(model.names.ids(f"mir.mirror[box.top]~{k}")[0]) for k in (1, 2)]
        assert [f.area_mm2 for f in faces] == approx([800.0, 200.0], rel=REL)
        assert [f.centroid_mm[0] for f in faces] == pytest.approx([90, 125], abs=1e-6)
    assert [alone.face_props(i).area_mm2 for i in select(alone, "short").ids] == approx([200.0], rel=REL)
    (kept,) = (both.face_props(i) for i in select(both, "short").ids)
    assert kept.area_mm2 == approx(200.0, rel=REL) and kept.centroid_mm[0] == pytest.approx(-25, abs=1e-6)
