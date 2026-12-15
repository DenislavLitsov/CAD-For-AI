"""Metamorphic tests of the sketch package (section 12.1): areas are invariant under rigid motions and mirroring,
scale with the square of the size, and offsets of convex outlines follow Steiner's formula A + P d + pi d^2."""

from __future__ import annotations

import math

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from cad_for_ai.lib.sketch.entities import JOIN_MM, normalise_entities, transform_entities
from cad_for_ai.lib.sketch.profiles import offset_regions, regions_of, summarise
from cad_for_ai.testing import approx

coord = st.floats(min_value=-50, max_value=50, allow_nan=False, allow_infinity=False)
size = st.floats(min_value=0.5, max_value=40, allow_nan=False, allow_infinity=False)


def _shape(w: float, h: float, r: float) -> list[dict]:
    """A w x h rounded rectangle (corner r <= min / 2) with a circular hole of radius min / 4 at its centre."""
    from cad_for_ai.lib.sketch.entities import rect_entities

    hole = {"id": "e9", "type": "circle", "c": [0.0, 0.0], "r": min(w, h) / 4}
    return normalise_entities([*rect_entities(w, h, r=r), hole])


@settings(max_examples=40, deadline=None)
@given(w=size, h=size, k=st.floats(0, 0.5), angle=st.floats(-360, 360), dx=coord, dy=coord)
def test_rigid_motion_keeps_area(w: float, h: float, k: float, angle: float, dx: float, dy: float) -> None:
    """Rotating and moving a sketch keeps its exact area and perimeter."""
    ents = _shape(w, h, k * min(w, h))
    base = summarise(ents)
    moved = summarise(transform_entities(ents, angle_deg=angle, offset=(dx, dy)))
    assert moved.area_mm2 == approx(base.area_mm2, rel=1e-9)
    assert moved.perimeter_mm == approx(base.perimeter_mm, rel=1e-9)


@settings(max_examples=40, deadline=None)
@given(w=size, h=size, k=st.floats(0, 0.5), s=st.floats(0.1, 10))
def test_scaling_law(w: float, h: float, k: float, s: float) -> None:
    """Scaling by s multiplies areas by s^2 and lengths by s, for outlines whose pieces stay longer than the join
    tolerance at both sizes: end points closer than JOIN_MM (1e-6 mm, the chaining tolerance of 8.3 and
    kernel.sketch) are one vertex, so a corner arc shorter than that is no outline piece (its chord closes the
    loop) and the law holds only to about JOIN_MM there."""
    r = k * min(w, h)
    assume(r == 0.0 or r * min(s, 1.0) > 10 * JOIN_MM)
    ents = _shape(w, h, r)
    base = summarise(ents)
    scaled = summarise(transform_entities(ents, scale=s))
    assert scaled.area_mm2 == approx(base.area_mm2 * s * s, rel=1e-9)
    assert scaled.perimeter_mm == approx(base.perimeter_mm * s, rel=1e-9)


@settings(max_examples=30, deadline=None)
@given(gap=st.floats(0.0, 0.9 * JOIN_MM), dx=st.floats(-1e4, 1e4), dy=st.floats(-1e4, 1e4))
def test_gaps_below_the_join_tolerance_keep_area_under_motion(gap: float, dx: float, dy: float) -> None:
    """A 10 x 10 square drawn as four lines whose ends miss each other by less than JOIN_MM still closes; its area
    is 100 within the gap's own effect (4 corners x gap x 10 mm) wherever the square lies: the gaps are closed by
    straight segments, so Green's sum does not pick up a term proportional to the distance from the origin."""
    sq = [
        {"type": "line", "p0": [gap, 0.0], "p1": [10.0, 0.0]},
        {"type": "line", "p0": [10.0, gap], "p1": [10.0, 10.0]},
        {"type": "line", "p0": [10.0 - gap, 10.0], "p1": [0.0, 10.0]},
        {"type": "line", "p0": [0.0, 10.0 - gap], "p1": [0.0, 0.0]},
    ]
    base = summarise(normalise_entities(sq))
    moved = summarise(transform_entities(normalise_entities(sq), offset=(dx, dy)))
    assert base.loops == moved.loops == 1
    assert base.area_mm2 == approx(100.0, abs=4 * gap * 10 + 1e-9)
    assert moved.area_mm2 == approx(base.area_mm2, abs=1e-9 * (1 + abs(dx) + abs(dy)))


@settings(max_examples=30, deadline=None)
@given(
    pts=st.lists(st.tuples(coord, coord), min_size=3, max_size=8, unique=True),
)
def test_mirror_and_orientation(pts: list[tuple[float, float]]) -> None:
    """A simple polygon, its mirror image (x -> -x) and its reversed point order enclose the same area (the
    orientation of the input never matters)."""
    from shapely.geometry import Polygon

    poly = Polygon(pts)
    if not poly.is_valid or poly.area < 1e-3:
        return
    ents = normalise_entities([{"type": "polyline", "pts": [list(p) for p in pts], "closed": True}])
    mirrored = normalise_entities([{"type": "polyline", "pts": [[-x, y] for x, y in pts], "closed": True}])
    reverse = normalise_entities([{"type": "polyline", "pts": [list(p) for p in pts[::-1]], "closed": True}])
    a = summarise(ents).area_mm2
    assert a == approx(poly.area, rel=1e-9)
    assert summarise(mirrored).area_mm2 == approx(a, rel=1e-9)
    assert summarise(reverse).area_mm2 == approx(a, rel=1e-9)


@settings(max_examples=30, deadline=None)
@given(w=size, h=size, k=st.floats(0, 0.5), d=st.floats(0.01, 5))
def test_steiner_offset(w: float, h: float, k: float, d: float) -> None:
    """A convex outline offset outward by d with round joins: A + P d + pi d^2 (Steiner), exactly (true arcs)."""
    from cad_for_ai.lib.sketch.entities import rect_entities

    ents = normalise_entities(rect_entities(w, h, r=k * min(w, h)))
    regions, _g = regions_of(ents)
    a, p = regions[0].area(), regions[0].perimeter()
    out, exact = offset_regions(regions, d)
    assert exact
    assert sum(r.area() for r in out) == approx(a + p * d + math.pi * d * d, rel=1e-9)


@pytest.mark.parametrize(
    "gap",
    [0.5 * JOIN_MM, math.nextafter(JOIN_MM, 0), JOIN_MM, math.nextafter(JOIN_MM, math.inf), 1.5 * JOIN_MM, 2 * JOIN_MM],
)
def test_nearly_retraced_edges_keep_distinct_crossings(gap: float) -> None:
    """The sketch must retain the kernel's even-odd area on both sides of the endpoint tolerance,
    including after reversal, breaking it into unordered lines, scaling and rigid motion."""
    import numpy as np

    from cad_for_ai.kernel import guards

    pts = [[0, 0], [20, 0], [0, 20], [10, -5], [-10, 10], [15, gap]]
    ref = guards.section([np.asarray(pts, dtype=float)], fill="even_odd").area()
    lines = [{"type": "line", "p0": pts[i], "p1": pts[i - 1]} for i in (0, 2, 4, 1, 3, 5)]
    for outline in (
        [{"type": "polyline", "pts": pts, "closed": True}],
        [{"type": "polyline", "pts": pts[::-1], "closed": True}],
        lines,
    ):
        entities = normalise_entities(outline)
        for scale, moved in (
            (1, entities),
            (0.2, transform_entities(entities, scale=0.2, angle_deg=17, offset=(20, -14))),
            (10, transform_entities(entities, scale=10, angle_deg=-87, offset=(20, -14))),
        ):
            s = summarise(moved)
            assert s.graph.even_odd and len(s.graph.crossings) == 5
            assert s.area_mm2 == approx(ref * scale**2, rel=1e-10)


def _overlapping_sides(pts: list[tuple[float, float]]) -> bool:
    """Two sides of the closed polygon on one line and overlapping (a doubled side: the even-odd fill cancels it,
    sketch profiles keep it once)."""
    sides = [(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]
    for i, (a, b) in enumerate(sides):
        for c, d in sides[i + 1 :]:
            ux, uy = b[0] - a[0], b[1] - a[1]
            ln = math.hypot(ux, uy)
            if all(abs((p[0] - a[0]) * uy - (p[1] - a[1]) * ux) / ln <= JOIN_MM for p in (c, d)):
                t = sorted(((p[0] - a[0]) * ux + (p[1] - a[1]) * uy) / ln for p in (c, d))
                if min(ln, t[1]) - max(0.0, t[0]) > JOIN_MM:
                    return True
    return False


@settings(max_examples=40, deadline=None)
@given(pts=st.lists(st.tuples(coord, coord), min_size=3, max_size=8, unique=True))
def test_any_polygon_area_is_the_even_odd_fill(pts: list[tuple[float, float]]) -> None:
    """Any closed polygon, crossing itself or not, encloses what mesh.extrude fills: the even-odd CrossSection of
    the kernel (manifold3d, an independent implementation) has the same area as the sketch's profiles, whichever
    way the polygon is given (polyline entity, lines, reversed); only doubled sides differ by design (kept once)."""
    import numpy as np

    from cad_for_ai.kernel import guards

    assume(min(math.dist(p, q) for i, p in enumerate(pts) for q in pts[i + 1 :]) > 1e-3)  # distinct corners
    assume(not _overlapping_sides(pts))
    ref = guards.section([np.asarray(pts, dtype=float)], fill="even_odd").area()
    poly = normalise_entities([{"type": "polyline", "pts": [list(p) for p in pts], "closed": True}])
    lines = normalise_entities(
        [{"type": "line", "p0": list(pts[i]), "p1": list(pts[(i + 1) % len(pts)])} for i in range(len(pts))][::-1]
    )
    tol = 1e-6 * (1.0 + max(abs(v) for p in pts for v in p)) ** 2
    assert summarise(poly).area_mm2 == approx(ref, abs=tol)
    assert summarise(lines).area_mm2 == approx(ref, abs=tol)
