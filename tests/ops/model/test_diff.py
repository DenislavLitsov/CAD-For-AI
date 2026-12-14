"""model.diff acceptance: a hole moved by 5 mm, a box made wider on one side, identical
models, an added hole, and faces without common names paired by fingerprint."""

from __future__ import annotations

import math

import manifold3d as m3d
import pytest

import cad_for_ai
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.ops.model import diff as _diff  # noqa: F401 - registers model.diff
from cad_for_ai.testing import approx, call, envelope


def _rows(res: object, key: str) -> dict[str, float]:
    return {r[0]: r[1] for r in res.data[key]["rows"]}  # type: ignore[attr-defined]


def _box(name: str, feature: str, x_mm: float, dx: float = 0.0) -> str:
    solid = m3d.Manifold.cube((x_mm, 20, 30)).translate((dx, 0, 0))
    cad_for_ai.save(MeshModel.from_manifold(solid, feature=feature, roles_by_normal=True), name)
    return name


@pytest.mark.brep
def test_moved_hole_is_listed() -> None:
    """The bracket with its d10 hole at x = 15 and rebuilt with the hole at x = 20: hole.wall[0] (paired by name)
    has its axis moved by 20 - 15 = 5.000; the plate's end faces keep their plane and area (a moved hole of the
    same size) but their trim moved: changed by 0 mm2; volume, area and size are unchanged; the other 8 faces too."""
    from cad_for_ai.kernel.fixtures import build_bracket

    cad_for_ai.save(build_bracket(), "brk")
    cad_for_ai.save(build_bracket(hole_x_mm=20.0), "brk2")
    res = call("model.diff", a="brk", b="brk2")
    assert _rows(res, "faces_moved") == {"hole.wall[0]": approx(5.0, abs=1e-9)}
    assert _rows(res, "faces_changed") == {"plate.end": approx(0.0, abs=1e-6), "plate.start": approx(0.0, abs=1e-6)}
    assert res.data["unchanged"] == 8 and res.data["faces_added"] == [] and res.data["faces_removed"] == []
    assert res.data["d_volume_mm3"] == 0.0 and res.data["d_bbox_mm"] == [0.0, 0.0, 0.0]
    assert res.method == "exact_brep" and "largest move 5.000 mm (hole.wall[0])" in res.summary


def test_wider_box_moves_one_side() -> None:
    """A 10 x 20 x 30 box from the origin made 12 wide: its +x side moves by 2.000; the -x side stays; the two y
    sides grow by 2 x 30 = 60 mm2 and top and bottom by 2 x 20 = 40 mm2 on their own planes (changed);
    d_volume = 2 x 20 x 30 = 1200, d_area = 2 (60 + 40) = 200, d_bbox = (2, 0, 0)."""
    res = call("model.diff", a=_box("narrow", "box", 10.0), b=_box("wide", "box", 12.0))
    assert _rows(res, "faces_moved") == {"box.side[+x]": approx(2.0)}
    changed = _rows(res, "faces_changed")
    assert changed == {
        "box.side[+y]": approx(60.0),
        "box.side[-y]": approx(60.0),
        "box.top": approx(40.0),
        "box.bottom": approx(40.0),
    }
    assert res.data["unchanged"] == 1  # box.side[-x]
    assert res.data["d_volume_mm3"] == approx(1200.0) and res.data["d_area_mm2"] == approx(200.0)
    assert res.data["d_bbox_mm"] == approx([2.0, 0.0, 0.0]) and res.method == "exact_mesh"


def test_identical_models_are_unchanged() -> None:
    """A model against itself: every face unchanged, nothing moved, added or removed, all deltas 0."""
    res = call("model.diff", a="fixture:box", b="fixture:box")
    assert res.data["unchanged"] == 6 and res.data["faces_moved"]["rows"] == []
    assert res.data["faces_changed"]["rows"] == [] and res.data["d_volume_mm3"] == 0.0
    env = envelope("model.diff", a="fixture:plate_holes", b="fixture:plate_holes")
    assert env["data"]["unchanged"] == 10 and env["summary"].startswith("faces: 0 moved, 0 changed, 0 added")


@pytest.mark.brep
def test_added_and_removed_faces() -> None:
    """The bracket with a second d10 hole at (-15, 0): hole.wall[1] is added, the end faces lose 25 pi mm2 each and
    the volume drops by 25 pi x 8 = 628.319 mm3; the other way round the hole is removed and the volume grows."""
    from cad_for_ai.kernel.fixtures import build_bracket

    cad_for_ai.save(build_bracket(), "one")
    cad_for_ai.save(build_bracket(holes=[(15.0, 0.0), (-15.0, 0.0)]), "two")
    res = call("model.diff", a="one", b="two")
    assert res.data["faces_added"] == ["hole.wall[1]"] and res.data["faces_removed"] == []
    assert res.data["d_volume_mm3"] == approx(-25.0 * math.pi * 8.0, rel=1e-9)
    assert _rows(res, "faces_changed") == {"plate.end": approx(-25 * math.pi), "plate.start": approx(-25 * math.pi)}
    back = call("model.diff", a="two", b="one")
    assert back.data["faces_removed"] == ["hole.wall[1]"] and back.data["d_volume_mm3"] == approx(200.0 * math.pi)


def test_unnamed_faces_match_by_fingerprint() -> None:
    """Two boxes whose faces share no name (features first and second), the second moved by 0.5 along x: every
    face pairs by fingerprint (cost 0.4 x 0.5 / 37.4 at most, confidence > 0.99): nothing added or removed, the x
    sides moved by 0.5, the others slid along their own planes (changed by 0 mm2)."""
    res = call("model.diff", a=_box("first", "first", 10.0), b=_box("second", "second", 10.0, dx=0.5))
    assert res.data["faces_added"] == [] and res.data["faces_removed"] == []
    assert _rows(res, "faces_moved") == {"second.side[+x]": approx(0.5), "second.side[-x]": approx(0.5)}
    assert len(res.data["faces_changed"]["rows"]) == 4 and res.data["unchanged"] == 0


@pytest.mark.brep
def test_small_volume_change_is_reported() -> None:
    """A B-rep 100 mm cube and the same cube with a 1 x 1 x 5 blind pocket from the top: volumes are exact
    (BRepGProp), so d_volume = -1 x 1 x 5 = -5.000 mm3 is reported (only float noise, 1e-9 x size^3 = 0.0052 mm3
    for size = 100 sqrt 3, is zeroed: abs_mm3); the area grows by the four 1 x 5 walls, +20.000 mm2 (the floor
    replaces the 1 mm2 cut from the top). A 2 x 2 x 1 pocket: -4.000 mm3."""
    from build123d import Align, Box, Pos

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.fixtures import _normal_roles

    mn = (Align.MIN, Align.MIN, Align.MIN)
    cube = Box(100, 100, 100, align=mn)
    cad_for_ai.save(BrepModel.from_shape(cube, feature="blk", roles=_normal_roles()), "blk")
    for name, size, volume, area in (("pit", (1, 1, 5), -5.0, 20.0), ("dish", (2, 2, 1), -4.0, 8.0)):
        cut = cube - Pos(50, 50, 100 - size[2]) * Box(*size, align=mn)
        cad_for_ai.save(BrepModel.from_shape(cut, feature="blk", roles=_normal_roles()), name)
        res = call("model.diff", a="blk", b=name)
        assert res.accuracy["abs_mm3"] == approx(0.0052, rel=0.01) and res.method == "exact_brep"
        assert res.data["d_volume_mm3"] == approx(volume, abs=res.accuracy["abs_mm3"])
        assert res.data["d_area_mm2"] == approx(area, abs=res.accuracy["abs_mm2"])
