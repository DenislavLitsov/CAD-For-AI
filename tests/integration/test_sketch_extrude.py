"""Integration (run after merge): sketches extruded by WP-part and WP-mesh. Volumes follow the sketch's exact
profile; side faces should be named by the sketch's edge keys (ARCHITECTURE.md 2.6 "extrude: side[<sketch edge
id>]", the 5.2 pipeline example "plate.side[n|e|s|w]"): sketch.rect keys its edges n e s w and its corner arcs
ne nw se sw in each entity's "key", because SketchModel ids must be e<k> (core issue impl-sketch/C1)."""

from __future__ import annotations

import math

import pytest

pytestmark = pytest.mark.integration


def test_mesh_extrude_of_rect(ws: object) -> None:
    """mesh.extrude of the 60 x 40 sketch.rect by 8: volume 60 x 40 x 8 = 19200 (full precision)."""
    from cad_for_ai.api import call

    base = call("sketch.rect", w_mm=60, h_mm=40)
    ext = call("mesh.extrude", profile=base.models["out"], height_mm=8, feature="plate")
    assert ext.ok, ext.error
    assert ext.unwrap().data["volume_mm3"] == pytest.approx(19200.0, rel=1e-9)


@pytest.mark.xfail(strict=True, reason="core issue impl-sketch/C1")
def test_mesh_extrude_side_keys(ws: object) -> None:
    """The extruded sides are named by the rectangle's keys: plate.side[n], [e], [s], [w]."""
    from cad_for_ai.api import call

    base = call("sketch.rect", w_mm=60, h_mm=40)
    ext = call("mesh.extrude", profile=base.models["out"], height_mm=8, feature="plate")
    names = set(ext.model().names.names())
    assert {"plate.side[n]", "plate.side[e]", "plate.side[s]", "plate.side[w]"} <= names


@pytest.mark.brep
def test_part_extrude_of_rounded_rect(ws: object) -> None:
    """part.extrude of a 60 x 40 rectangle with r 2 corners by 8: the exact volume (2400 - 4 (4 - pi)) 8."""
    from cad_for_ai.api import call

    base = call("sketch.rect", w_mm=60, h_mm=40, corner_r_mm=2)
    ext = call("part.extrude", profile=base.models["out"], distance_mm=8, feature="plate")
    assert ext.ok, ext.error
    assert ext.unwrap().data["volume_mm3"] == pytest.approx((2400 - 4 * (4 - math.pi)) * 8, rel=1e-9)


@pytest.mark.brep
@pytest.mark.xfail(strict=True, reason="core issue impl-sketch/C1")
def test_part_extrude_side_keys(ws: object) -> None:
    """The B-rep sides carry the keys too: plate.side[n] and the corner blend side plate.side[ne]."""
    from cad_for_ai.api import call

    base = call("sketch.rect", w_mm=60, h_mm=40, corner_r_mm=2)
    ext = call("part.extrude", profile=base.models["out"], distance_mm=8, feature="plate")
    names = set(ext.model().names.names())
    assert {"plate.side[n]", "plate.side[ne]", "plate.start", "plate.end"} <= names


def test_slot_extrude(ws: object) -> None:
    """A slot sketch extruded by 5 through mesh.extrude: ((30 - 10) 10 + pi 25) x 5 = 1392.699, within the mesh
    discretisation of the arcs at tess_tol_mm (relative 1e-3)."""
    from cad_for_ai.api import call

    slot = call("sketch.slot", length_mm=30, width_mm=10)
    ext = call("mesh.extrude", profile=slot.models["out"], height_mm=5)
    assert ext.ok, ext.error
    assert ext.unwrap().data["volume_mm3"] == pytest.approx((200 + 25 * math.pi) * 5, rel=1e-3)
