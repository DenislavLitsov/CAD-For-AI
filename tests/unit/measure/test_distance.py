"""lib/measure/distance.py: exact closest points (point-segment, point-triangle, segment-segment, triangle-triangle),
soups with solid semantics, farthest pairs, exact 2D geometry of lines, arcs and circles, directions and angles."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.measure import distance as d


def _brute_triangle(p: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray, n: int = 400) -> float:
    """Distance from p to a triangle by dense barycentric sampling (an upper bound converging to the exact value)."""
    u, v = np.meshgrid(np.linspace(0, 1, n), np.linspace(0, 1, n))
    keep = u + v <= 1
    q = a + np.outer(u[keep], b - a) + np.outer(v[keep], c - a)
    return float(np.linalg.norm(q - p, axis=1).min())


def test_closest_on_triangles_matches_sampling() -> None:
    """Points in every Voronoi region of a triangle: exact distance <= sampled distance <= exact + grid step."""
    rng = np.random.default_rng(3)
    a, b, c = np.array([0.0, 0.0, 0.0]), np.array([4.0, 0.0, 0.0]), np.array([1.0, 3.0, 0.5])
    pts = rng.uniform(-3, 6, size=(40, 3))
    q = d.closest_on_triangles(pts, np.repeat([a], 40, 0), np.repeat([b], 40, 0), np.repeat([c], 40, 0))
    exact = np.linalg.norm(q - pts, axis=1)
    for p, e in zip(pts, exact):
        s = _brute_triangle(p, a, b, c)
        assert e <= s + 1e-12 and s - e <= 0.02


def test_segment_segment_closed_forms() -> None:
    """Skew segments (0,0,0)-(10,0,0) and (5,-5,3)-(5,5,3): the common normal gives 3 at (5,0,0), (5,0,3);
    moved to x = 12 the nearest points are the end (10,0,0) and (12,0,3): sqrt(4 + 9); parallel segments 2 apart:
    2; a point-like segment works too."""
    p1, q1 = np.array([[0.0, 0, 0]]), np.array([[10.0, 0, 0]])
    c1, c2 = d.segment_segment(p1, q1, np.array([[5.0, -5, 3]]), np.array([[5.0, 5, 3]]))
    assert c1[0] == pytest.approx([5, 0, 0]) and c2[0] == pytest.approx([5, 0, 3])
    c1, c2 = d.segment_segment(p1, q1, np.array([[12.0, -5, 3]]), np.array([[12.0, 5, 3]]))
    assert float(np.linalg.norm(c1 - c2)) == pytest.approx(math.sqrt(13.0), rel=1e-12)
    c1, c2 = d.segment_segment(p1, q1, np.array([[2.0, 2, 0]]), np.array([[8.0, 2, 0]]))
    assert float(np.linalg.norm(c1 - c2)) == pytest.approx(2.0, rel=1e-12)
    c1, c2 = d.segment_segment(np.array([[3.0, 4, 0]]), np.array([[3.0, 4, 0]]), p1, q1)
    assert float(np.linalg.norm(c1 - c2)) == pytest.approx(4.0, rel=1e-12)


def test_tri_tri_intersecting_and_apart() -> None:
    """Two triangles crossing each other: 0; one lifted 2 above a parallel one: 2."""
    ta = np.array([[[0.0, 0, 0], [4, 0, 0], [0, 4, 0]]])
    tb = np.array([[[1.0, 1, -1], [1, 1, 1], [3, -2, 0.5]]])
    dist, pa, pb = d.tri_tri(ta, tb)
    assert dist[0] == pytest.approx(0.0, abs=1e-12) and pa[0] == pytest.approx(pb[0])
    dist, _pa, _pb = d.tri_tri(ta, ta + [0.5, 0.5, 2.0])
    assert dist[0] == pytest.approx(2.0, rel=1e-12)


def test_soup_min_solid_semantics_and_farthest() -> None:
    """A point inside a solid soup is at distance 0; outside, the exact surface distance; farthest pair of two
    point sets: |a - b| maximal (corners of two unit squares 3 apart: sqrt(4^2 + 1))."""
    from cad_for_ai.kernel.fixtures import get_fixture

    cube = get_fixture("cube")[0]
    item = d.Item(model=cube, kind="body", ids=(0,), names=("",))
    soup, method = d.item_soup(item, d.Tess())
    assert method == "exact_mesh" and soup.inside is not None
    probe = d.Soup(points=np.array([[0.0, 0.0, 5.0]]), point_ref=np.zeros(1, np.int64), refs=["p"])
    assert d.soup_min(soup, probe)[0] == 0.0
    probe.points = np.array([[0.0, 0.0, 12.5]])
    dist, pa, _pb, _ra, _rb = d.soup_min(soup, probe)
    assert dist == pytest.approx(2.5, rel=1e-12) and pa == pytest.approx([0, 0, 10])
    sq = np.array([[0.0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]])
    far, i, j = d.farthest_pair(sq, sq + [3.0, 0, 0])
    assert far == pytest.approx(math.sqrt(17.0), rel=1e-12)
    assert abs(sq[i][0] - (sq[j][0] + 3.0)) == pytest.approx(4.0)


def test_prims_2d_exact() -> None:
    """Circles r 3 at (0,0) and r 2 at (10,0): 10 - 5 = 5; intersecting circles: 0; concentric r 3 and r 1: 2;
    a segment y = 5 from x -1 to 1 and the circle r 3: 2; the quarter arc r 3 from 90 to 180 deg and the point
    (3, 3): the nearest arc point is its end (0, 3), distance 3; maximum distance of the two circles: 10 + 5."""
    c1 = d.Prim2("arc", c=(0.0, 0.0), r=3.0, a0=0.0, sweep=2 * math.pi, ref="e1")
    c2 = d.Prim2("arc", c=(10.0, 0.0), r=2.0, a0=0.0, sweep=2 * math.pi, ref="e2")
    dist, a, b = d.prim_min(c1, c2)
    assert dist == pytest.approx(5.0, rel=1e-12) and a == pytest.approx([3, 0]) and b == pytest.approx([8, 0])
    assert d.prim_min(c1, d.Prim2("arc", c=(4.0, 0.0), r=2.0, sweep=2 * math.pi))[0] == 0.0
    assert d.prim_min(c1, d.Prim2("arc", c=(0.0, 0.0), r=1.0, sweep=2 * math.pi))[0] == pytest.approx(2.0)
    seg = d.Prim2("seg", p0=(-1.0, 5.0), p1=(1.0, 5.0))
    assert d.prim_min(seg, c1)[0] == pytest.approx(2.0, rel=1e-12)
    quarter = d.Prim2("arc", c=(0.0, 0.0), r=3.0, a0=math.pi / 2, sweep=math.pi / 2)
    dist, a, _b = d.prim_min(quarter, d.Prim2("pt", p0=(3.0, 3.0)))
    assert dist == pytest.approx(3.0, rel=1e-12) and a == pytest.approx([0, 3], abs=1e-12)
    assert d.prim_max(c1, c2)[0] == pytest.approx(15.0, rel=1e-12)


def test_sketch_prims_from_entities() -> None:
    """Entity dicts become exact primitives: an arc from 350 to 10 deg sweeps 20 deg, a closed polyline closes."""
    arc = d.sketch_prims({"type": "arc", "c": [0, 0], "r": 2, "a0_deg": 350, "a1_deg": 10}, "e0")[0]
    assert arc.sweep == pytest.approx(math.radians(20.0)) and arc.length() == pytest.approx(2 * math.radians(20))
    poly = d.sketch_prims({"type": "polyline", "pts": [[0, 0], [1, 0], [1, 1]], "closed": True}, "e1")
    assert len(poly) == 3 and sum(p.length() for p in poly) == pytest.approx(2 + math.sqrt(2))
    assert d.sketch_prims({"type": "text", "at": [0, 0], "s": "x"}, "e2") == []


def test_angle_conventions() -> None:
    """Oriented pairs (normals, Dir3) give 0..180, lines 0..90; a cone (half angle 45, outward normal component
    -sin 45 along its opening +z) is at 45 deg to -z and 135 deg to +z; a cylinder only against its axis."""
    n_up = d.Direction(np.array([0.0, 0.0, 1.0]), True, "normal", "top")
    n_dn = d.Direction(np.array([0.0, 0.0, -1.0]), True, "dir", "-z")
    line = d.Direction(np.array([0.0, 0.0, 1.0]), False, "line", "axis")
    assert d.angle_between(n_up, n_dn) == pytest.approx(180.0)
    assert d.angle_between(line, n_dn) == pytest.approx(0.0)
    s = math.sin(math.radians(45.0))
    cone = d.Direction(np.array([0.0, 0.0, 1.0]), False, "cone", "chamfer", axial=-s)
    assert d.angle_between(cone, n_dn) == pytest.approx(45.0)
    assert d.angle_between(n_up, cone) == pytest.approx(135.0)
    cyl = d.Direction(np.array([0.0, 0.0, 1.0]), False, "cyl", "wall", axial=0.0)
    assert d.angle_between(cyl, n_up) == pytest.approx(90.0)
    with pytest.raises(CadError) as info:
        d.angle_between(cyl, d.Direction(np.array([1.0, 0, 0]), True, "dir", "+x"))
    assert info.value.code == "E_PARAM_TYPE"
    assert d.as_direction("+y") == pytest.approx([0, 1, 0])
    assert d.as_direction([0, 0, 2]) == pytest.approx([0, 0, 1])
    with pytest.raises(CadError):
        d.as_direction([0, 0, 0])
    assert d.direction_text(np.array([0.0, 0.0, -1.0])) == "-z"
