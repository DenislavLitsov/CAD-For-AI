"""Unit tests of lib/prep: rotations, placement, oriented rectangles, shelf packing and orientation scoring."""

from __future__ import annotations

import math

import manifold3d
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.layers import LayerPlan
from cad_for_ai.lib.prep import arrange, orient, place
from cad_for_ai.testing import approx


def test_euler_round_trip_and_rotation_to() -> None:
    """R = Rz(c) Ry(b) Rx(a) (model.transform's rotate_deg) and euler_xyz invert each other; rotation_to takes the
    source direction onto the target (opposite directions: a half turn)."""
    for angles in ((10.0, 20.0, 30.0), (0.0, 0.0, 90.0), (180.0, 0.0, 0.0), (-35.0, 60.0, -120.0)):
        r = place.euler_matrix(angles)
        assert place.euler_matrix(place.euler_xyz(r)) == approx(r, abs=1e-12)
    for src in ((1, 0, 0), (0, 0, 1), (0, 0, -1), (1, 2, 3)):
        r = place.rotation_to(src, (0, 0, -1))
        d = np.asarray(src, dtype=float) / np.linalg.norm(src)
        assert r @ d == approx(np.array([0.0, 0.0, -1.0]), abs=1e-12)
        assert np.linalg.det(r) == approx(1.0)


def test_plate_matrix_and_fit() -> None:
    """A 300 x 40 x 10 bar on a 250 x 250 bed: extents 300 x 40 do not fit as placed and the smallest 1 deg turn that
    fits is 42 deg (300 cos 42 + 40 sin 42 = 249.7 <= 250); at 45 deg the extents are (300 + 40)/sqrt(2) = 240.416
    and it fits, centred on (125, 125): x from 125 - 120.208 to 125 + 120.208."""
    bar = np.array([[x, y, z] for x in (0, 300) for y in (0, 40) for z in (0, 10)], dtype=float)
    p0 = place.place_points(bar, (250, 250, 250), 0.0)
    assert not p0.fits and not p0.extents_fit and p0.turn_deg == approx(42.0)
    p45 = place.place_points(bar, (250, 250, 250), 45.0)
    half = 340.0 / math.sqrt(2.0) / 2.0
    assert p45.fits and p45.bbox_min[0] == approx(125.0 - half) and p45.bbox_max[1] == approx(125.0 + half)
    assert p45.bbox_min[2] == 0.0 and p45.bbox_max[2] == approx(10.0)
    off = place.place_points(bar, (250, 250, 250), 45.0, (10.0, 125.0))
    assert off.extents_fit and not off.on_bed and not off.fits and off.overshoot_mm == approx(half - 10.0)
    tall = place.place_points(bar, (250, 250, 5), 45.0)
    assert not tall.height_fits and tall.overshoot_mm == approx(5.0)
    with pytest.raises(CadError) as info:
        place.bed_size((0, 250, 250))
    assert info.value.code == "E_PROFILE_INVALID"


def test_min_area_rect_of_a_turned_rectangle() -> None:
    """A 30 x 10 rectangle turned 30 deg: its minimum-area rectangle is 30 x 10 again, reached by turning back
    -30 deg (in (-45, 45]); an axis-aligned rectangle keeps turn 0 (the smallest turn wins ties)."""
    rect = np.array([[0, 0], [30, 0], [30, 10], [0, 10]], dtype=float)
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    turned = rect @ np.array([[c, s], [-s, c]])
    a, w, d = arrange.min_area_rect(turned)
    assert a == approx(-30.0, abs=1e-9) and w == approx(30.0) and d == approx(10.0)
    a0, w0, d0 = arrange.min_area_rect(rect)
    assert a0 == 0.0 and (w0, d0) == (approx(30.0), approx(10.0))
    square = np.array([[0, 0], [10, 0], [10, 10], [0, 10], [5, 5]], dtype=float)
    assert len(arrange.convex_hull(square)) == 4


def test_bed_rect_is_the_smallest_that_fits() -> None:
    """A 200 x 150 triangle with its corner cut by 5: the smallest rectangle lies along the 250 mm slanted side (area 250
    x 120 less the cut), which only a 260 mm bed takes; a 220 mm bed takes 200 x 150 as given. A 300 x 40 bar fits a 250
    mm bed from 42 deg on, inside a margin of 2.5 mm from 44 deg on, and not at all without other turns. A plate 1e-7 mm
    longer than the bed fits like in bed_fit, and pack accepts it."""
    corner = np.array([[5, 0], [200, 0], [0, 150], [0, 5]], dtype=float)
    a, w, d = arrange.min_area_rect(corner)
    assert w == approx(250.0) and d < 120.0 and a == approx(math.degrees(math.atan2(150, 200)))
    assert arrange.bed_rect(corner, 260.0, 260.0) == (a, w, d)
    assert arrange.bed_rect(corner, 220.0, 220.0) == (0.0, 200.0, 150.0)
    assert arrange.bed_rect(corner, 150.0, 200.0) == (0.0, 200.0, 150.0)  # turned 90 deg by the packer
    assert arrange.bed_rect(corner, 150.0, 200.0, rotate=False) is None
    assert arrange.bed_rect(corner, 252.0, 252.0, 1.0) == (a, w, d)  # the slanted side also fits inside the margin
    assert arrange.bed_rect(corner, 252.0, 252.0, 5.0) == (0.0, 200.0, 150.0)  # there it would need the whole bed
    bar = np.array([[0, 0], [300, 0], [300, 40], [0, 40]], dtype=float)
    for gap, turn in ((0.0, 42.0), (5.0, 44.0), (20.0, 42.0)):
        rect = arrange.bed_rect(bar, 250.0, 250.0, gap)
        c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        assert rect == approx((turn, 300 * c + 40 * s, 300 * s + 40 * c))
    assert arrange.bed_rect(bar, 250.0, 250.0, rotate=False) is None and arrange.bed_rect(bar, 230.0, 230.0) is None
    noisy = np.array([[0, 0], [220 + 1e-7, 0], [220 + 1e-7, 50], [0, 50]], dtype=float)
    turn, w, d = arrange.bed_rect(noisy, 220.0, 220.0, 5.0)
    (spot,) = arrange.pack([arrange.Item(0, w, d, turn)], 220.0, 220.0, 5.0)
    assert (spot.rotation_deg, spot.x, spot.y) == (0.0, approx(110.0), approx(110.0))


def test_shelf_packing() -> None:
    """Shelves: four 50 x 50 rects on 220 x 220 with gap 5 fill one shelf (4 x 50 + 3 x 5 = 215 <= 220), centred:
    x = 110 - 107.5 + 25 + 55 k; a 150 x 100 rect three times needs two plates (two shelves of 100 + 5 + 100 = 205
    on the first); a 30 x 200 rect with rotate goes in turned 90 deg (the lower shelf)."""
    items = [arrange.Item(i, 50.0, 50.0, 0.0) for i in range(4)]
    out = arrange.pack(items, 220.0, 220.0, 5.0)
    assert {p.plate for p in out} == {0}
    assert [p.x for p in out] == approx([27.5, 82.5, 137.5, 192.5])
    assert all(p.y == approx(110.0) for p in out)
    big = [arrange.Item(i, 150.0, 100.0, 0.0) for i in range(3)]
    out = arrange.pack(big, 220.0, 220.0, 5.0)
    assert [p.plate for p in out] == [0, 0, 1]
    assert abs(out[0].y - out[1].y) == approx(105.0)
    tall = arrange.pack([arrange.Item(0, 30.0, 200.0, 0.0)], 220.0, 220.0, 5.0)
    assert tall[0].rotation_deg == 90.0 and tall[0].width == 200.0
    fixed = arrange.pack([arrange.Item(0, 30.0, 200.0, 0.0)], 220.0, 220.0, 5.0, rotate=False)
    assert fixed[0].rotation_deg == 0.0
    with pytest.raises(ValueError):
        arrange.pack([arrange.Item(0, 300.0, 10.0, 0.0)], 220.0, 220.0, 5.0)


def _ledge() -> manifold3d.Manifold:
    """A 10 x 10 x 30 stem (x 0..10) with a 30 x 10 x 5 ledge on top reaching x = 30 (z 30..35)."""
    stem = manifold3d.Manifold.cube((10.0, 10.0, 30.0))
    ledge = manifold3d.Manifold.cube((30.0, 10.0, 5.0)).translate((0.0, 0.0, 30.0))
    return stem + ledge


def test_score_of_a_ledge() -> None:
    """Upright: the ledge's underside x 10..30 (200 mm2) is horizontal, so overhang_mm2 = 200 exactly (the steep new
    area counted in full) and its support column reaches the bed: 200 x 30 = 6000 mm3; bed contact 100; height 35.
    Laid on its -y side the L profile is on the bed: nothing overhangs."""
    plan = LayerPlan(0.2, 0.2)
    row = orient.score(_ledge(), np.eye(3), plan.tops, 45.0, down="-z")
    assert row.overhang_mm2 == approx(200.0, abs=1e-6)
    assert row.support_est_mm3 == approx(6000.0, abs=1e-3)
    assert row.bed_contact_mm2 == approx(100.0, abs=1e-6) and row.height_mm == approx(35.0)
    assert row.islands == 0
    side = orient.score(_ledge(), place.rotation_to((0, -1, 0), (0, 0, -1)), plan.tops, 45.0)
    assert side.overhang_mm2 == 0.0 and side.support_est_mm3 == 0.0 and side.height_mm == approx(10.0)


def test_support_lands_on_the_part_and_islands() -> None:
    """A 10 mm cube with a second 10 mm cube floating 5 mm above it (z 15..25): the upper cube's first layer is an
    island (no material below) and its 100 mm2 underside needs support down to the lower cube's top at z 10:
    100 x (15 - 10) = 500 mm3 (layer tops at multiples of 0.2 mm)."""
    lower = manifold3d.Manifold.cube((10.0, 10.0, 10.0))
    upper = manifold3d.Manifold.cube((10.0, 10.0, 10.0)).translate((0.0, 0.0, 15.0))
    row = orient.score(lower + upper, np.eye(3), LayerPlan(0.2, 0.2).tops, 45.0)
    assert row.islands == 1
    assert row.overhang_mm2 == approx(100.0, abs=1e-6)
    assert row.support_est_mm3 == approx(500.0, abs=1e-3)


def test_candidates_and_rank() -> None:
    """auto: six axis directions (the identity first) plus face directions not among them; faces: planar directions
    only; rank sorts by support first and keeps the candidate order on ties."""
    m = _ledge()
    mesh = m.to_mesh64()
    verts = np.asarray(mesh.vert_properties)[:, :3]
    tris = np.asarray(mesh.tri_verts)
    auto = orient.candidates(verts, tris, "auto")
    assert [c[0] for c in auto[:6]] == ["-z", "+z", "-x", "+x", "-y", "+y"]
    assert auto[0][1] == approx(np.eye(3))
    assert len(auto) == 6  # every planar face of the box-made ledge is axis-aligned
    faces = orient.candidates(verts, tris, "faces")
    assert len(faces) == 6 and all(c[0] == "face" for c in faces)
    plan = LayerPlan(0.2, 0.2)
    rows = [orient.score(m, r, plan.tops, 45.0, down=d) for d, r in auto]
    ranked = orient.rank(rows)
    assert ranked[0].support_est_mm3 == 0.0
    assert [r.down for r in ranked].index("-z") > 0
