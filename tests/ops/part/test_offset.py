"""Acceptance of part.offset (section 8.4): growing a box follows Steiner's formula, shrinking keeps sharp edges,
names of offset faces and joins, and an offset that would close the part."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.part import offset as _offset  # noqa: F401 - registers part.offset
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep

REL = 1e-6  # declared accuracy of part ops
BOX = "fixture:box:kernel=brep"  # 10 x 20 x 30


def test_grow_a_box_follows_steiner() -> None:
    """+1: V + A r + pi (a + b + c) r^2 + 4/3 pi r^3 = 6000 + 2200 + 60 pi + 4/3 pi = 8392.684 (Steiner's formula for
    a convex body)."""
    res = call("part.offset", model=BOX, distance_mm=1)
    assert res.data["volume_mm3"] == approx(8200 + 60 * math.pi + 4 / 3 * math.pi, rel=REL)


def test_shrink_a_box_keeps_sharp_edges() -> None:
    """-1: the box 8 x 18 x 28 = 4032."""
    res = call("part.offset", model=BOX, distance_mm=-1)
    assert res.data["volume_mm3"] == approx(4032.0, rel=REL)


def test_offset_names_and_collapse() -> None:
    """Offset faces keep their names; the rounded joins are of.blend[<edge>] (12 cylinders, r 1) and
    of.blend[<vertex>] (8 sphere patches); -6 would close the 10 mm side: E_GEOM_OP_FAILED or E_GEOM_EMPTY."""
    model = call("part.offset", model=BOX, distance_mm=1, feature="of").models["out"]
    names = model.names.names()
    assert {"box.top", "box.side[+x]"} <= set(names)
    edges = [n for n in names if n.startswith("of.blend[") and n.count("^") == 1]
    corners = [n for n in names if n.startswith("of.blend[") and n.count("^") == 2]
    assert len(edges) == 12 and len(corners) == 8
    cyl = model.face_props(model.names.ids("of.blend[box.side[+x]^box.top]")[0])
    assert cyl.type == "cyl" and cyl.radius_mm == pytest.approx(1.0)
    top = model.face_props(model.names.ids("box.top")[0])
    assert top.centroid_mm[2] == pytest.approx(31, abs=1e-9)
    with pytest.raises(CadError) as err:
        call("part.offset", model=BOX, distance_mm=-6)
    assert err.value.code in ("E_GEOM_OP_FAILED", "E_GEOM_EMPTY")
