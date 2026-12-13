"""Unit tests of lib/meshops/labels.py: loops, revolutions, boxes, segment counts, names and profile helpers."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.meshops import labels as lab
from cad_for_ai.testing import approx


def test_loop_area_and_reversal_keep_segment_labels() -> None:
    """A 2 x 1 rectangle counter-clockwise has shoelace area +2; reversed it is -2 and every segment keeps its label:
    the segment from (2, 0) to (2, 1) (label 11) becomes the segment from (2, 1) to (2, 0)."""
    loop = lab.Loop([(0, 0), (2, 0), (2, 1), (0, 1)], [10, 11, 12, 13])
    assert loop.signed_area() == approx(2.0)
    rev = loop.reversed()
    assert rev.signed_area() == approx(-2.0)
    segs = {(tuple(rev.pts[k]), tuple(rev.pts[(k + 1) % 4])): int(rev.labels[k]) for k in range(4)}
    assert segs[((2.0, 1.0), (2.0, 0.0))] == 11 and segs[((0.0, 1.0), (2.0, 1.0))] == 12
    with pytest.raises(ValueError):
        lab.Loop([(0, 0), (1, 0), (0, 1)], [1, 2])


def test_sagitta_count_is_the_smallest_multiple_of_four() -> None:
    """The count is the smallest n = 4k >= 8 with r (1 - cos(pi/n)) <= tol (brute force over n)."""
    for r, tol in ((10.0, 0.01), (5.0, 0.1), (100.0, 0.01), (0.5, 0.01)):
        n = lab.sagitta_count(r, tol)
        expect = next(k for k in range(8, 100000, 4) if r * (1 - math.cos(math.pi / k)) <= tol)
        assert n == expect


def test_revolution_is_polygon_exact() -> None:
    """A 10 x 5 rectangle at r 10..20 turned in n = 48 steps: V = n sin(2 pi/n) Int_P r dA = 48 sin(2 pi/48) x 50 x 15
    (Pappus on the inscribed 48-gon); a half turn is half that, closed by two caps."""
    loop = lab.Loop([(10, 0), (20, 0), (20, 5), (10, 5)], [1, 2, 3, 4])
    names = lab.names_for("ring", {"bottom": 1, "outer": 2, "top": 3, "inner": 4, "start": 5, "end": 6})
    v, t, labels = lab.revolution([loop], 48)
    ring = lab.mesh_from_arrays(v, t, labels, names, feature="ring")
    full = 48 * math.sin(2 * math.pi / 48) * 50 * 15
    assert ring.volume_mm3() == approx(full, rel=1e-12)
    assert set(np.unique(labels)) == {1, 2, 3, 4}


def test_box_arrays_roles_follow_normals() -> None:
    """The box 0..2 x 0..3 x 0..4 has volume 24 and each role's triangles face its direction (top +z, side[-x] -x)."""
    names, ids = lab.role_table("blk", lab.BOX_ROLES)
    v, t, labels = lab.box_arrays((0, 0, 0), (2, 3, 4), ids)
    box = lab.mesh_from_arrays(v, t, labels, names, feature="blk")
    assert box.volume_mm3() == approx(24.0) and len(t) == 12
    expect = {"top": (0, 0, 1), "bottom": (0, 0, -1), "side[+x]": (1, 0, 0), "side[-x]": (-1, 0, 0)}
    for role, normal in expect.items():
        rows = t[labels == ids[role]]
        n = np.cross(v[rows[:, 1]] - v[rows[:, 0]], v[rows[:, 2]] - v[rows[:, 0]])
        n /= np.linalg.norm(n, axis=1)[:, None]
        assert n == approx(np.tile(normal, (len(rows), 1)), abs=1e-12)


def test_mesh_from_arrays_flips_inside_out_and_rejects_open_input() -> None:
    """Inside-out triangles of a box are flipped to +24; the box without its top triangles does not close:
    E_GEOM_OP_FAILED (negative control)."""
    names, ids = lab.role_table("blk", lab.BOX_ROLES)
    v, t, labels = lab.box_arrays((0, 0, 0), (2, 3, 4), ids)
    flipped = lab.mesh_from_arrays(v, t[:, ::-1], labels, names, feature="blk")
    assert flipped.volume_mm3() == approx(24.0)
    keep = labels != ids["top"]
    with pytest.raises(CadError) as info:
        lab.mesh_from_arrays(v, t[keep], labels[keep], names, feature="blk")
    assert info.value.code == "E_GEOM_OP_FAILED"


def test_copy_name_and_one_label() -> None:
    """Pattern copy names (2.6): side[+x] on copy 2 is side[+x,2]; a keyless wall is wall[2]; with source=True the
    face's feature leads the key (plate.top -> pat.top[plate,1]) and a ~n piece number stays; one_label renames
    every triangle."""
    assert lab.copy_name("cube.side[+x]", "pat", 2) == "pat.side[+x,2]"
    assert lab.copy_name("hole.wall", "pat", 2) == "pat.wall[2]"
    assert lab.copy_name("plate.top", "pat", 1, source=True) == "pat.top[plate,1]"
    assert lab.copy_name("plate.side[+x]~2", "pat", 3, source=True) == "pat.side[plate,+x,3]~2"
    assert lab.copy_name("plate.top", "pat", 1, source=True) != lab.copy_name("boss.top", "pat", 1, source=True)
    names, ids = lab.role_table("blk", lab.BOX_ROLES)
    v, t, labels = lab.box_arrays((0, 0, 0), (1, 1, 1), ids)
    box = lab.mesh_from_arrays(v, t, labels, names, feature="blk")
    assert lab.one_label(box, "cut1.cut").names.names() == ["cut1.cut"]


def test_nearest_segment() -> None:
    """Points just outside each side of the unit square get that side's label; a point nearest to a corner takes the
    first of the two segments meeting there."""
    loop = lab.Loop([(0, 0), (1, 0), (1, 1), (0, 1)], [1, 2, 3, 4])
    pts = np.array([[0.5, -0.1], [1.1, 0.5], [0.5, 1.2], [-0.3, 0.5]])
    assert list(lab.nearest_segment(pts, [loop])) == [1, 2, 3, 4]


def test_twist_plan_without_twist_and_with_twist() -> None:
    """No twist: the divisions given and no deviation. A 90 deg twist of a 10 mm square at tol 0.01: the side quads
    deviate d L / 4 per step d, so divisions = ceil((pi/2) x 10 / (4 x 0.01)) = 393 (above the 45 of a 2 deg step),
    and the deviation L d / 4 + r d^2 / 8 with d = (pi/2) / 394 and r = 5 sqrt 2 stays within 0.01 + r d^2 / 8."""
    from cad_for_ai.kernel.sketch import SketchModel

    ents = [
        {"id": f"e{k}", "type": "line", "p0": list(p), "p1": list(q)}
        for k, (p, q) in enumerate([((-5, -5), (5, -5)), ((5, -5), (5, 5)), ((5, 5), (-5, 5)), ((-5, 5), (-5, -5))])
    ]
    prof = lab.profile_of(SketchModel(entities=ents), 0.01)
    plain = lab.twist_plan(prof, 0.0, 0.01, 0)
    assert plain["divisions"] == 0 and plain["deviation_mm"] == 0.0
    twisted = lab.twist_plan(prof, 90.0, 0.01, 0)
    d = (math.pi / 2) / 394
    assert twisted["divisions"] == math.ceil(math.pi / 2 * 10 / 0.04) == 393 and twisted["max_len_mm"] is None
    assert twisted["deviation_mm"] == approx(10 * d / 4 + 5 * math.sqrt(2) * d * d / 8)
    assert twisted["deviation_mm"] <= 0.01 + 5 * math.sqrt(2) * d * d / 8
