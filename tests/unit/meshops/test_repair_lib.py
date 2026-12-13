"""Unit tests of lib/meshops/repair.py: welding, degenerate and duplicate removal, orientation, hole filling."""

from __future__ import annotations

import math

import numpy as np

from cad_for_ai.lib.meshops import repair as rp
from cad_for_ai.testing import approx, fixture_model


def _signed_volume(v: np.ndarray, t: np.ndarray) -> float:
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def test_weld_clean_counts_degenerate_and_duplicate_triangles() -> None:
    """Two triangles of the unit square given with 6 separate vertices weld to 4 vertices; a triangle with a repeated
    vertex and one of zero area (collinear) are degenerate (2); the same triangle again in another vertex order is a
    duplicate (1); 2 triangles stay."""
    v = np.array(
        [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 0, 0], [1, 1, 0], [0, 1, 0], [2, 0, 0], [3, 0, 0], [4, 0, 0]],
        dtype=float,
    )
    t = np.array([[0, 1, 2], [3, 4, 5], [0, 0, 1], [6, 7, 8], [2, 0, 1]])
    wv, wt, keep, degenerate, duplicates = rp.weld_clean(v, t, 1e-9)
    assert degenerate == 2 and duplicates == 1
    assert list(keep) == [0, 1] and len(wt) == 2
    assert len(np.unique(wt)) == 4 and np.unique(wv[np.unique(wt)], axis=0).shape == (4, 3)


def test_orient_fixes_a_flipped_triangle_and_detects_a_moebius_strip() -> None:
    """A square of two triangles with one reversed: orient flips exactly one of them so the shared edge is used once
    each way. A Moebius strip (8 quads with a half twist) cannot be oriented: ok is False (negative control)."""
    t = np.array([[0, 1, 2], [0, 3, 2]])
    out, flipped, ok = rp.orient(t)
    assert ok and int(flipped.sum()) == 1
    he = {(int(a), int(b)) for tri in out for a, b in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0]))}
    assert (0, 2) in he and (2, 0) in he  # the shared edge, once in each direction
    n = 8  # Moebius strip: vertex pairs (top k, bottom k) joined with a swap at the end
    tris = []
    for k in range(n):
        a, b = 2 * k, 2 * k + 1
        c, d = (2 * (k + 1), 2 * (k + 1) + 1) if k < n - 1 else (1, 0)
        tris += [[a, b, c], [b, d, c]]
    _, _, ok = rp.orient(np.array(tris))
    assert not ok


def test_fill_loops_closes_the_open_top_of_a_cube() -> None:
    """fixture:cube's surface without its two top triangles has one boundary loop (the 4 top corners); ear clipping
    fills it with 2 triangles and the result encloses 10^3 = 1000; max_hole_mm below the loop diagonal 10 sqrt 2 leaves
    it open (negative control)."""
    cube, _ = fixture_model("cube")
    surf = cube.to_surface()
    v, t, labels = np.asarray(surf.verts), np.asarray(surf.tris, dtype=np.int64), np.asarray(surf.labels)
    top = cube.names.ids("cube.top")[0]
    t = t[labels != top]
    v2, t2, filled, left, neighbour = rp.fill_loops(v, t, None)
    assert (filled, left) == (1, 0) and len(t2) == 12 and len(neighbour) == 2
    out, _, ok = rp.orient(t2)
    vol = _signed_volume(v2, out)
    assert ok and abs(vol) == approx(1000.0)
    _, t3, filled, left, _ = rp.fill_loops(v, t, 10 * math.sqrt(2) - 0.01)
    assert (filled, left) == (0, 1) and len(t3) == 10


def test_repair_reports_and_keeps_names() -> None:
    """repair() of the cube surface missing its top face: one hole filled, nothing else touched, V 1000, the fill
    named <feature>.fill and the five other face names kept."""
    cube, _ = fixture_model("cube")
    surf = cube.to_surface()
    labels = np.asarray(surf.labels)
    top = cube.names.ids("cube.top")[0]
    keep = labels != top
    open_surf = surf.evolve(tris=np.asarray(surf.tris)[keep], labels=labels[keep])
    out, rep = rp.repair(open_surf, feature="fix")
    assert (rep.holes_filled, rep.holes_left, rep.faces_removed, rep.duplicates_removed) == (1, 0, 0, 0)
    assert rep.voxel is False and out.volume_mm3() == approx(1000.0)
    assert "fix.fill" in out.names.names() and "cube.side[-y]" in out.names.names()


def test_closed_core_peels_dangling_triangles() -> None:
    """The 12 triangles of a closed cube plus one fin triangle on a top edge (that edge is used 3 times): peeling
    every triangle with an edge used once removes the fin and keeps the cube; an open strip of two triangles peels
    away completely; a closed tetrahedron keeps all four."""
    surf, _ = fixture_model("mesh_open_cube", missing_tris=0, fin=True)
    t = np.asarray(surf.tris, dtype=np.int64)
    core = rp.closed_core(t)
    assert core.sum() == 12 and not core[-1]  # the fixture appends the fin last
    strip = np.array([[0, 1, 2], [0, 2, 3]])
    assert not rp.closed_core(strip).any()
    tet = np.array([[0, 2, 1], [0, 1, 3], [1, 2, 3], [0, 3, 2]])
    assert rp.closed_core(tet).all()
