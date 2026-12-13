"""Acceptance of part.shell (section 8.4): the open-top shell t1 of the 10 x 20 x 30 box (1824), inner face names, a
closed shell and an outward shell, and walls that would meet."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.part import shell as _shell  # noqa: F401 - registers part.shell
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep

REL = 1e-6  # declared accuracy of part ops
BOX = "fixture:box:kernel=brep"  # 10 x 20 x 30 on z = 0


def test_open_top_shell_of_a_box() -> None:
    """Open top, walls 1 inward: 6000 - 8 x 18 x 29 = 6000 - 4176 = 1824.000; min_wall_mm 1."""
    res = call("part.shell", model=BOX, open_faces="box.top", thickness_mm=1)
    assert res.data["volume_mm3"] == approx(1824.0, rel=REL)
    assert res.data["min_wall_mm"] == 1.0


def test_inner_faces_are_named_after_their_faces() -> None:
    """The inner walls are sh.inner[<face>] (five: no inner top), the outer faces keep their names, and the rim left
    of the opened top keeps box.top (area 200 - 8 x 18 = 56)."""
    model = call("part.shell", model=BOX, open_faces="box.top", thickness_mm=1, feature="sh").models["out"]
    names = set(model.names.names())
    assert {f"sh.inner[box.{r}]" for r in ("bottom", "side[+x]", "side[-x]", "side[+y]", "side[-y]")} <= names
    assert "sh.inner[box.top]" not in names
    rim = model.face_props(model.names.ids("box.top")[0])
    assert rim.area_mm2 == approx(56.0, rel=REL)
    inner = model.face_props(model.names.ids("sh.inner[box.side[+x]]")[0])
    assert inner.normal == pytest.approx((-1, 0, 0), abs=1e-9) and inner.centroid_mm[0] == pytest.approx(4, abs=1e-9)


def test_closed_shell_and_outward_shell() -> None:
    """No open face: a closed solid with a void, 6000 - 8 x 18 x 28 = 1968; outward (the part grows, rounded joins):
    the box grown by 1 minus the box, A r + pi (a + b + c) r^2 + 4/3 pi r^3 = 2200 + 60 pi + 4/3 pi (Steiner)."""
    closed = call("part.shell", model=BOX, thickness_mm=1)
    assert closed.data["volume_mm3"] == approx(1968.0, rel=REL)
    grown = call("part.shell", model=BOX, thickness_mm=1, inward=False)
    assert grown.data["volume_mm3"] == approx(2200 + 60 * math.pi + 4 / 3 * math.pi, rel=REL)


def test_too_thick_shell_fails() -> None:
    """Walls 6 inward in a 10 mm wide box would meet: E_GEOM_OP_FAILED or E_GEOM_EMPTY naming thickness_mm (negative
    control); walls 4 still leave a 2 mm gap and work: 6000 - 2 x 12 x 26 = 5376 with the top open."""
    with pytest.raises(CadError) as err:
        call("part.shell", model=BOX, open_faces="box.top", thickness_mm=6)
    assert err.value.code in ("E_GEOM_OP_FAILED", "E_GEOM_EMPTY")
    ok = call("part.shell", model=BOX, open_faces="box.top", thickness_mm=4)
    assert ok.data["volume_mm3"] == approx(6000.0 - 2 * 12 * 26, rel=REL)


def test_outward_shell_with_an_open_face() -> None:
    """Open top, t 1, inward=false on the box: the walls grow outside (round joins) and stop at the top plane, so
    V = V_grown - V_above - V with V_grown = V + A t + pi (a + b + c) t^2 + 4/3 pi t^3 = 6000 + 2200 + 60 pi + 4/3 pi
    (Steiner) and V_above = 10 x 20 x 1 + pi/4 x 60 + 4 x pi/6 (slab, quarter cylinders along the top edges, eighth
    spheres at its corners): 2000 + (45 + 2/3) pi = 2143.466."""
    res = call("part.shell", model=BOX, open_faces="box.top", thickness_mm=1, inward=False)
    assert res.data["volume_mm3"] == approx(2000 + (45 + 2 / 3) * math.pi, rel=REL)
