"""Acceptance tests of print.orient (section 8.6)."""

from __future__ import annotations

import math

import manifold3d
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.testing import approx, call


def _rows(res: object) -> list[dict]:
    table = res.data["rows"]  # type: ignore[attr-defined]
    return [dict(zip(table["cols"], row)) for row in table["rows"]]


def _chamfered_cube() -> MeshModel:
    """A 20 mm cube with one bottom edge (along y at x = 0, z = 0) chamfered 5 mm at 45 deg: the (x, z) profile
    (5,0) (20,0) (20,20) (0,20) (0,5) extruded 20 along y. V = 8000 - 12.5 x 20 = 7750."""
    profile = manifold3d.CrossSection([[(5.0, 0.0), (20.0, 0.0), (20.0, 20.0), (0.0, 20.0), (0.0, 5.0)]])
    solid = manifold3d.Manifold.extrude(profile, 20.0).rotate((90.0, 0.0, 0.0)).translate((0.0, 20.0, 0.0))
    mesh = MeshModel.from_manifold(solid, feature="block", roles_by_normal=True)
    assert mesh.volume_mm3() == approx(7750.0)
    lo, hi = mesh.bbox()
    assert lo == approx((0.0, 0.0, 0.0), abs=1e-9) and hi == approx((20.0, 20.0, 20.0))
    return mesh


def test_chamfered_cube_has_no_overhang() -> None:
    """A cube with a 45 deg chamfer: in every candidate orientation (axis directions and the chamfer face down) every
    face is at 45 deg or steeper, and exact layer offsets of dz tan 45 = dz cover the chamfer's step of exactly dz per
    layer, so overhang_mm2 and support_est_mm3 are 0 in every row (no false alarm at the limit); the best row too."""
    rows = _rows(call("print.orient", model=_chamfered_cube(), top_k=10))
    assert len(rows) == 7  # six axis directions plus the chamfer face
    assert all(r["overhang_mm2"] == 0.0 and r["support_est_mm3"] == 0.0 for r in rows)
    assert rows[0]["overhang_mm2"] == 0.0


def test_t_bar_lies_flat() -> None:
    """A T profile (stem 10 x 30, bar 40 x 10 on top) extruded 10 mm: standing up (profile in xz, the default
    orientation built here) the bar's two arms overhang 2 x 15 x 10 = 300 mm2 at z = 30; the best orientation lays
    the T on its face (height 10, no overhang, no support)."""
    profile = manifold3d.CrossSection(
        [[(15.0, 0.0), (25.0, 0.0), (25.0, 30.0), (40.0, 30.0), (40.0, 40.0), (0.0, 40.0), (0.0, 30.0), (15.0, 30.0)]]
    )
    solid = manifold3d.Manifold.extrude(profile, 10.0).rotate((90.0, 0.0, 0.0)).translate((0.0, 10.0, 0.0))
    t_bar = MeshModel.from_manifold(solid, feature="tee", roles_by_normal=True)
    rows = _rows(call("print.orient", model=t_bar, top_k=6))
    best = rows[0]
    assert best["overhang_mm2"] == 0.0 and best["support_est_mm3"] == 0.0 and best["height_mm"] == approx(10.0)
    upright = next(r for r in rows if r["rotation_deg"] == [0, 0, 0])
    assert upright["overhang_mm2"] == approx(300.0, abs=1e-6)
    assert upright["support_est_mm3"] == approx(300.0 * 30.0, abs=1e-3)


def test_support_estimate_of_a_ledge() -> None:
    """A 10 x 10 x 30 stem with a 30 x 10 x 5 ledge on top: upright, the ledge underside x 10..30 (200 mm2) hangs 30
    mm over the bed: support_est_mm3 = 200 x 30 = 6000, overhang_mm2 = 200, bed contact 100, height 35. Its best
    orientation (the L on its side) needs no support."""
    stem = manifold3d.Manifold.cube((10.0, 10.0, 30.0))
    ledge = manifold3d.Manifold.cube((30.0, 10.0, 5.0)).translate((0.0, 0.0, 30.0))
    model = MeshModel.from_manifold(stem + ledge, feature="ledge", roles_by_normal=True)
    rows = _rows(call("print.orient", model=model, top_k=6))
    upright = next(r for r in rows if r["rotation_deg"] == [0, 0, 0])
    assert upright["overhang_mm2"] == approx(200.0, abs=1e-6)
    assert upright["support_est_mm3"] == approx(6000.0, abs=1e-3)
    assert upright["bed_contact_mm2"] == approx(100.0, abs=1e-6) and upright["height_mm"] == approx(35.0)
    assert rows[0]["support_est_mm3"] == 0.0


def test_face_down_rotation_is_exact() -> None:
    """A wedge: the (x, z) profile (0,0) (20,0) (0, 20 tan 60) extruded 10 along y; its 40 mm flank's outward normal
    is (sin 60, 0, cos 60). Laid on the flank (a candidate of its own) the turn is the smallest rotation taking that
    normal to -z, 120 deg about +y = model.transform rotate_deg [180, 60, 180], exact to 1e-9 deg (the face lies flat);
    the height is the triangle's over its hypotenuse, 20 sin 60; the bed contact (the section 1e-3 mm over the bed)
    is 10 x (40 - 1e-3 (cot 60 + cot 30))."""
    h = 20.0 * math.tan(math.radians(60.0))
    profile = manifold3d.CrossSection([[(0.0, 0.0), (20.0, 0.0), (0.0, h)]])
    solid = manifold3d.Manifold.extrude(profile, 10.0).rotate((90.0, 0.0, 0.0)).translate((0.0, 10.0, 0.0))
    wedge = MeshModel.from_manifold(solid, feature="wedge", roles_by_normal=True)
    rows = _rows(call("print.orient", model=wedge, top_k=10))
    cot = 1.0 / math.tan(math.radians(60.0)) + 1.0 / math.tan(math.radians(30.0))
    (flank,) = [r for r in rows if r["bed_contact_mm2"] == approx(10.0 * (40.0 - 1e-3 * cot), abs=1e-6)]
    assert flank["rotation_deg"] == approx([180.0, 60.0, 180.0], abs=1e-9)
    assert flank["height_mm"] == approx(20.0 * math.sin(math.radians(60.0)), abs=1e-9)


def test_faces_candidates_and_errors() -> None:
    """candidates=faces scores the planar directions only (6 for a box); top_k < 1 is E_PARAM_RANGE with a retry."""
    rows = _rows(call("print.orient", model="fixture:box:x_mm=30,y_mm=20,z_mm=10", candidates="faces", top_k=6))
    assert len(rows) == 6
    assert rows[0]["height_mm"] == approx(10.0)  # the largest face down first among equals: lowest height
    with pytest.raises(CadError) as info:
        call("print.orient", model="fixture:cube", top_k=0)
    assert info.value.code == "E_PARAM_RANGE" and info.value.retry == {"top_k": 3}
