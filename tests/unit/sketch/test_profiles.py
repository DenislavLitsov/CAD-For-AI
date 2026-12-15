"""Unit tests of lib/sketch/profiles.py: half-edge loops, nesting, offsets, fillets, booleans, hatching and the
analysis helpers."""

from __future__ import annotations

import math

from cad_for_ai.lib.sketch.entities import JOIN_MM, Prim, entity_prims, normalise_entities
from cad_for_ai.lib.sketch.profiles import (
    boolean_regions,
    build_graph,
    hatch_segments,
    min_feature,
    nest,
    offset_regions,
    regions_of,
    section_entities,
    self_intersections,
    summarise,
)
from cad_for_ai.testing import approx


def _square(a: float, cx: float = 0.0, cy: float = 0.0, ccw: bool = True) -> list[dict]:
    h = a / 2
    pts = [[cx - h, cy - h], [cx + h, cy - h], [cx + h, cy + h], [cx - h, cy + h]]
    return [{"type": "polyline", "pts": pts if ccw else pts[::-1], "closed": True}]


def test_graph_faces_branches_and_dangling() -> None:
    """A 10 x 10 square split by its vertical midline (branch points at (0, -5) and (0, 5)) has two faces of 50;
    a dangling line attached at a corner is an open chain (one open end) and lies on no face."""
    ents = normalise_entities(
        [
            *_square(10),
            {"type": "line", "p0": [0, -5], "p1": [0, 5]},
            {"type": "line", "p0": [5, 5], "p1": [8, 8]},
        ]
    )
    # the polyline's vertices are at the corners only: split it so the midline meets vertices
    ents[0]["pts"] = [[-5, -5], [0, -5], [5, -5], [5, 5], [0, 5], [-5, 5]]
    prims = [p for e in ents for p in entity_prims(e)]
    g = build_graph(prims)
    areas = sorted(round(sum(p.green() for p in lp), 9) for lp in g.loops)
    assert areas == [50.0, 50.0]
    assert sorted(g.branch_points) == [(0.0, -5.0), (0.0, 5.0), (5.0, 5.0)]
    assert g.open_ends == [(8.0, 8.0)] and g.dangling == ["e2"]


def test_even_odd_nesting() -> None:
    """Concentric squares 30, 20 and 10 (drawn in mixed orientations): even-odd gives the 30 with the 20 as a hole
    (500) and the 10 as a separate region (100); outer loops end up counter-clockwise, holes clockwise."""
    ents = normalise_entities([*_square(30), *_square(20, ccw=False), *_square(10)])
    regions, _g = regions_of(ents)
    assert [round(r.area(), 9) for r in regions] == [500.0, 100.0]
    big = regions[0]
    assert sum(p.green() for p in big.outer) > 0 and sum(p.green() for p in big.holes[0]) < 0
    s = summarise(ents)
    assert (s.profiles, s.holes, s.loops) == (2, 1, 3)


def test_close_crossings_in_a_profile_with_a_hole() -> None:
    """The last edge nearly retraces the first. Two intersecting edges each cut them twice, and
    merging either pair of crossings can fill a whole 11 2/3 mm² face. A 25 mm² triangle sharing one
    corner keeps even degree there, and an independent circular hole removes pi r²."""
    pts = [[0, 0], [20, 0], [0, 20], [10, -5], [-10, 10], [15, 1.5 * JOIN_MM]]
    ents = normalise_entities(
        [
            {"type": "polyline", "pts": pts, "closed": True},
            {"type": "polyline", "pts": [[0, 20], [-5, 25], [5, 25]], "closed": True},
            {"type": "circle", "c": [10, 5], "r": 0.4},
        ]
    )
    s = summarise(ents)
    assert s.graph.even_odd and s.holes == 1
    assert len(s.graph.crossings) == 5
    assert self_intersections([p for e in ents for p in entity_prims(e)]) == s.graph.crossings
    assert s.area_mm2 == approx(166.6666705444441 + 25 - math.pi * 0.4**2, abs=1e-9)


def test_repeated_outlines_with_import_noise_still_count_once() -> None:
    """Duplicated DXF linework within the endpoint tolerance remains one square."""
    gap = 0.1 * JOIN_MM
    ents = normalise_entities([*_square(10), *_square(10, cx=gap, cy=gap, ccw=False)])
    s = summarise(ents)
    assert s.profiles == 1
    assert s.area_mm2 == approx(100.0)


def test_offset_exact_and_fallback() -> None:
    """A d10 circle grown by 1 stays one true circle of r 6; a 10 x 10 square with a 2 x 2 hole grown by 1.5 closes
    the hole completely (it is nowhere wider than 3), so the hole is dropped and the rest stays exact: 13^2 -
    (4 - pi) 1.5^2 with true corner arcs; two 10 x 10 squares 1 apart grown by 1 merge into one 23 x 12 outline,
    which the exact path cannot build, so shapely takes over (exact False): 23 x 12 - (4 - pi) less the 4 notches
    left between the two grown corners on each side of the gap, each int_0^1/2 (1 - sqrt(1 - u^2)) du = 1/2 -
    sqrt 3 / 8 - pi / 12, within the polyline error (0.01 mm x 70 mm of outline)."""
    circle, _ = regions_of(normalise_entities([{"type": "circle", "c": [0, 0], "r": 5}]))
    grown, exact = offset_regions(circle, 1.0)
    assert exact and len(grown[0].outer) == 1 and grown[0].outer[0].r == 6.0
    holed, _ = regions_of(normalise_entities([*_square(10), *_square(2)]))
    out, exact = offset_regions(holed, 1.5)
    assert exact and len(out) == 1 and out[0].holes == []
    assert out[0].area() == approx(169 - (4 - math.pi) * 2.25, rel=1e-12)
    pair, _ = regions_of(normalise_entities([*_square(10), *_square(10, cx=11)]))
    merged, exact = offset_regions(pair, 1.0)
    assert not exact and len(merged) == 1
    notch = 0.5 - math.sqrt(3) / 8 - math.pi / 12
    assert merged[0].area() == approx(23 * 12 - (4 - math.pi) - 4 * notch, abs=0.01 * 70)


def test_boolean_snapping_keeps_arcs() -> None:
    """A 10 x 10 square minus a r 3 circle centred on its corner (5, 5): a quarter disc is removed (100 - 9 pi / 4)
    and the result has one true arc of r 3."""
    sq, _ = regions_of(normalise_entities(_square(10)))
    c, _ = regions_of(normalise_entities([{"type": "circle", "c": [5, 5], "r": 3}]))
    out, exact = boolean_regions(sq, c, "cut")
    assert exact and sum(r.area() for r in out) == approx(100 - 9 * math.pi / 4, rel=1e-12)
    arcs = [p for p in out[0].outer if p.kind == "arc"]
    assert len(arcs) == 1 and arcs[0].r == 3.0 and abs(arcs[0].sweep) == approx(math.pi / 2)


def test_hatch_min_feature_and_crossings() -> None:
    """Hatching a 10 x 10 square at 0 deg every 2 mm on the grid y = 2k gives lines y = -4, -2, 0, 2, 4 of length
    10; the narrowest feature of a 40 x 20 rectangle is 20 and of a U with a 4 mm slot is 4; collinear overlapping
    lines count as one crossing."""
    sq, _ = regions_of(normalise_entities(_square(10)))
    lines = hatch_segments(sq, 2.0, 0.0)
    assert sorted(round(p[1], 9) for p, _q in lines) == [-4.0, -2.0, 0.0, 2.0, 4.0]
    assert all(math.dist(p, q) == approx(10.0) for p, q in lines)
    rect, _ = regions_of(
        normalise_entities([{"type": "polyline", "pts": [[0, 0], [40, 0], [40, 20], [0, 20]], "closed": True}])
    )
    assert min_feature(rect) == approx(20.0)
    u_pts = [[0, 0], [12, 0], [12, 10], [8, 10], [8, 2], [4, 2], [4, 10], [0, 10]]
    u, _ = regions_of(normalise_entities([{"type": "polyline", "pts": u_pts, "closed": True}]))
    assert min_feature(u) == approx(2.0)  # the 2 mm floor under the 4 mm slot is the narrowest
    a = Prim("line", (0.0, 0.0), (10.0, 0.0))
    b = Prim("line", (5.0, 0.0), (15.0, 0.0))
    assert self_intersections([a, b]) == [approx((7.5, 0.0))]


def test_section_entities() -> None:
    """A section loop of a square with a semicircular end: the span on the arc becomes one arc entity (normalised
    counter-clockwise from a clockwise traversal), the straight runs lines or polylines; a loop without arcs is one
    closed polyline."""
    import numpy as np

    k = 8
    ang = np.linspace(math.pi / 2, -math.pi / 2, k + 1)  # clockwise half circle from (10, 5) to (10, -5)
    arc_pts = np.column_stack([10 + 5 * np.cos(ang), 5 * np.sin(ang)])
    loop = np.vstack([[[0.0, -5.0], [0.0, 5.0]], arc_pts[:-1], [[10.0, -5.0]]])
    arcs = [{"loop": 0, "span": [2, 2 + k], "c": [10.0, 0.0], "r": 5.0, "a0_deg": 90.0, "a1_deg": -90.0}]
    ents = section_entities([loop], arcs)
    kinds = [e["type"] for e in ents]
    assert kinds.count("arc") == 1
    arc = next(e for e in ents if e["type"] == "arc")
    assert (arc["a0_deg"], arc["a1_deg"]) == (-90.0, 90.0)
    plain = section_entities([np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0]])], [])
    assert plain[0]["type"] == "polyline" and plain[0]["closed"] is True
    reg, _g = regions_of(ents)
    assert reg[0].area() == approx(100 + 25 * math.pi / 2, rel=1e-9)  # 10 x 10 plus the half disc of r 5
    assert nest([list(reg[0].outer)])[0].area() == approx(reg[0].area())


def test_sharp_joint_within_the_join_tolerance_is_no_crossing() -> None:
    """Two pieces meeting at a sharp V whose end points differ by 5e-8 mm (below JOIN_MM, one vertex of the loop:
    spline pieces of a stroked glyph meet like this) touch only at their shared vertex: no self-intersection. The
    same two segments extended 1 mm past the vertex cross there (negative control): one crossing at (0, 0)."""
    v = Prim("line", (-3.0, 2.0), (0.0, 0.0))
    w = Prim("line", (5e-8, 0.0), (3.0, 2.0))
    assert self_intersections([v, w]) == []
    v2 = Prim("line", (-3.0, 2.0), (1.5, -1.0))
    w2 = Prim("line", (-1.5, -1.0), (3.0, 2.0))
    assert self_intersections([v2, w2]) == [approx((0.0, 0.0), abs=1e-12)]


def test_closed_polyline_keeps_a_narrow_tip() -> None:
    """The closing side passes within JOIN_MM of (0, 0) without touching it. The tip contributes d/2 mm2."""
    d = 3.2689067878772855e-6
    for sign in (-1, 1):
        points = [[0, -1], [0, 0], [sign, 0], [-sign * d, 3]]
        for ring in (points, points[::-1]):
            ents = normalise_entities([{"type": "polyline", "pts": ring, "closed": True}])
            summary = summarise(ents)
            assert summary.area_mm2 == approx((3 + d) / 2, rel=1e-12)
            assert summary.perimeter_mm == approx(2 + math.hypot(1 + d, 3) + math.hypot(d, 4), rel=1e-12)
            assert summary.loops == 1 and summary.open_ends == 0
            assert summary.graph.crossings == self_intersections(entity_prims(ents[0])) == []


def test_closed_polyline_keeps_distinct_corners_of_a_short_side() -> None:
    """Two vertices of an explicit ring separated by less than JOIN_MM are not a branch point."""
    points = [[0, 0], [10, 0], [10, 1], [9.9999998, 1.0000003], [0, 1]]
    ents = normalise_entities([{"type": "polyline", "pts": points, "closed": True}])
    summary = summarise(ents)
    assert summary.graph.branch_points == []
    assert len(summary.regions[0].outer) == 5
    assert summary.area_mm2 == approx(10 + 5 * 3e-7, rel=1e-12)


def test_end_on_a_side_is_the_lines_only_meeting() -> None:
    """A closed polygon whose corner (0, 0) lies 6e-8 mm off another side (from (1, 0) to (-1, 1.19e-7): within
    JOIN_MM, so a touch) while its next side leaves that corner at slope 1/17 (computed crossing 1.0e-6 mm further
    on): two lines meet once, at the touching corner, so the drawing stays even-odd. Its three faces are the
    triangle (-1, 0) (0, -2) (0, 0) of area 1, the triangle (0, -1) (1, 0) (0, 0) of 0.5 and the quad (0, 0)
    (17, 1) (0, -1) (1, 0) of 17 / 2 - 0.5 = 8; even-odd fills 1 + 8 = 9 (the 0.5 triangle is inside two sides),
    as manifold3d's CrossSection fills it (hypothesis found 9.5: a doubled sliver piece made the parity ambiguous
    and every face was filled)."""
    pts = [(-1.0, 1.192092896e-07), (0.0, -2.0), (0.0, 0.0), (17.0, 1.0), (0.0, -1.0), (1.0, 0.0)]
    ents = normalise_entities([{"type": "polyline", "pts": [list(q) for q in pts], "closed": True}])
    regions, g = regions_of(ents)
    assert g.even_odd and sorted(round(reg.area(), 6) for reg in regions) == [1.0, 8.0]
    assert summarise(ents).area_mm2 == approx(9.0, abs=1e-6)


def _xor_area(*shapes: object) -> float:
    """Area of the even-odd fill of shapely shapes (their symmetric difference) at 2048 segments per quarter circle:
    an independent reference within 1e-4 mm2 for radii up to 10 mm."""
    out = shapes[0]
    for shape in shapes[1:]:
        out = out.symmetric_difference(shape)  # type: ignore[attr-defined]
    return float(out.area)  # type: ignore[attr-defined]


def test_noding_fills_even_odd() -> None:
    """A 50 x 50 square holding two r 10 circles with centres 10 apart: even-odd fills the square outside both
    circles and the lens inside both (inside 3 outlines), not the crescents (inside 2): 2500 - 2 pi r^2 + 2 lens,
    lens = 2 r^2 acos(d / 2r) - (d / 2) sqrt(4 r^2 - d^2); two regions, the square's hole being the circles' union
    outline (clockwise); the circles cross at (0, +-sqrt(75))."""
    r, d = 10.0, 10.0
    lens = 2 * r * r * math.acos(d / (2 * r)) - d / 2 * math.sqrt(4 * r * r - d * d)
    ents = normalise_entities(
        [*_square(50), {"type": "circle", "c": [-5, 0], "r": r}, {"type": "circle", "c": [5, 0], "r": r}]
    )
    regions, g = regions_of(ents)
    assert sum(reg.area() for reg in regions) == approx(2500 - 2 * math.pi * r * r + 2 * lens, rel=1e-12)
    assert len(regions) == 2 and len(regions[0].holes) == 1 and g.even_odd
    assert sum(p.green() for p in regions[0].holes[0]) < 0
    assert sorted(g.crossings) == [approx((0.0, -math.sqrt(75))), approx((0.0, math.sqrt(75)))]


def test_tangent_circles_order_edges_around_the_touch_point() -> None:
    """A 20 x 10 rectangle with a r 5 circle at its centre touching both long sides, and a r 10 circle about (5, 5)
    touching the bottom side at (5, -5) and crossing the top and right sides: at a touch point an arc and a line
    leave along the same tangent, and the arc curving right must come clockwise of the line also when it leaves
    along -x (angle pi, not -pi); the even-odd area then matches shapely's symmetric difference."""
    from shapely.geometry import Point, box

    ents = normalise_entities(
        [*_square(20), {"type": "circle", "c": [5, 5], "r": 10}, {"type": "circle", "c": [0, 0], "r": 5}]
    )
    ents[0]["pts"] = [[-10, -5], [10, -5], [10, 5], [-10, 5]]
    ref = _xor_area(box(-10, -5, 10, 5), Point(5, 5).buffer(10, quad_segs=2048), Point(0, 0).buffer(5, quad_segs=2048))
    assert summarise(ents).area_mm2 == approx(ref, abs=1e-4)


def test_crossing_next_to_a_tangency_uses_ray_parity() -> None:
    """A r 10 circle about (5, 0) touches the 10 x 20 rectangle's long sides at (5, +-10), and a r 5 circle about
    (0, -9.958) crosses the bottom side 1.7e-4 mm from that touch point, where the big circle is 1.5e-9 mm above
    the side: ends merged within JOIN_MM make the walk order there inconsistent, so parity comes from counting
    crossings of a ray (every vertex has even degree); the area matches shapely's symmetric difference and the
    fill stays even-odd."""
    from shapely.geometry import Point, box

    cy = -9.958435762174618
    rect = [{"type": "polyline", "pts": [[0, -10], [10, -10], [10, 10], [0, 10]], "closed": True}]
    ents = normalise_entities(
        [*rect, {"type": "circle", "c": [5, 0], "r": 10}, {"type": "circle", "c": [0, cy], "r": 5}]
    )
    ref = _xor_area(box(0, -10, 10, 10), Point(5, 0).buffer(10, quad_segs=2048), Point(0, cy).buffer(5, quad_segs=2048))
    regions, g = regions_of(ents)
    assert sum(reg.area() for reg in regions) == approx(ref, abs=1e-4) and g.even_odd


def test_branches_fill_the_faces_of_the_drawing() -> None:
    """A 10 x 10 square crossed by a line from the middle of its bottom side to the middle of its top side (each end
    touching a side: T-junctions of odd degree) has no consistent even-odd parity: both halves are filled (100), the
    fill is marked not even-odd, and the two touches are reported (negative control: the square alone is 100 with
    no crossing)."""
    ents = normalise_entities([*_square(10), {"type": "line", "p0": [0, -5], "p1": [0, 5]}])
    regions, g = regions_of(ents)
    assert [round(r.area(), 9) for r in regions] == [50.0, 50.0] and not g.even_odd
    assert sorted(g.crossings) == [(0.0, -5.0), (0.0, 5.0)]
    plain, g0 = regions_of(normalise_entities(_square(10)))
    assert plain[0].area() == approx(100.0) and g0.crossings == [] and g0.even_odd
