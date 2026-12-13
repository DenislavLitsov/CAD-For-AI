"""lib/measure/sections.py: Green's theorem integrals of polygons, exact circular segments, section properties of
kernel.sections.Section2D values and the section as flat entities."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.lib.measure import sections as s


def test_loop_integrals_rectangle_and_triangle() -> None:
    """Rectangle [0,20] x [0,10]: A 200, int x 2000, int y 1000, int x^2 = 10 x 20^3 / 3, int y^2 = 20 x 10^3 / 3,
    int xy = 20^2 10^2 / 4; a clockwise loop flips every sign. Right triangle (0,0),(3,0),(0,6): A 9, int x dA = 9."""
    rect = np.array([[0.0, 0.0], [20.0, 0.0], [20.0, 10.0], [0.0, 10.0]])
    got = s.loop_integrals(rect)
    assert got == pytest.approx([200.0, 2000.0, 1000.0, 10 * 8000 / 3, 20 * 1000 / 3, 400 * 100 / 4], rel=1e-12)
    assert s.loop_integrals(rect[::-1]) == pytest.approx(-got, rel=1e-12)
    tri = s.loop_integrals(np.array([[0.0, 0.0], [3.0, 0.0], [0.0, 6.0]]))
    assert tri[0] == pytest.approx(9.0) and tri[1] == pytest.approx(9.0)


def test_sector_and_arc_segments_give_the_disk() -> None:
    """A full sector of r 5 about (2, -1) has A = 25 pi and int x dA = 2 A; a 24-gon on the circle plus the exact
    segment of every chord gives the disk: A = pi r^2, central second moment pi r^4 / 4, perimeter 2 pi r."""
    full = s.sector_integrals((2.0, -1.0), 5.0, 0.0, 2 * math.pi)
    assert full[0] == pytest.approx(25 * math.pi, rel=1e-12) and full[1] == pytest.approx(50 * math.pi, rel=1e-12)
    r, c, n = 5.0, np.array([2.0, -1.0]), 24
    ang = 2 * math.pi * np.arange(n) / n
    poly = c + r * np.column_stack([np.cos(ang), np.sin(ang)])
    total = s.loop_integrals(poly)
    perim = float(np.linalg.norm(np.roll(poly, -1, axis=0) - poly, axis=1).sum())
    for k in range(n):
        extra, dl = s.arc_segment_integrals(c, r, poly[k], poly[(k + 1) % n])
        total = total + extra
        perim += dl
    a = math.pi * r * r
    assert total[0] == pytest.approx(a, rel=1e-12)
    ixx = total[4] - a * c[1] ** 2
    assert ixx == pytest.approx(math.pi * r**4 / 4, rel=1e-12)
    assert perim == pytest.approx(2 * math.pi * r, rel=1e-12)


def _section(loops: list[np.ndarray], arcs: list[dict] | None = None, z: float = 0.0) -> object:
    from cad_for_ai.kernel.sections import Section2D

    plane = ((0.0, 0.0, z), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    area = sum(s.loop_integrals(lp)[0] for lp in loops)
    return Section2D(plane=plane, loops=loops, arcs=arcs or [], area_mm2=area)


def test_section_props_rectangle_with_offset_hole() -> None:
    """Rectangle 20 x 10 centred at (5, 0) minus a 2 x 2 square hole at (9, 0): A = 196; centroid x =
    (200 x 5 - 4 x 9) / 196; ixx = 20 x 10^3 / 12 - 2 x 2^3 / 12 (both on y = 0); principal i1 <= i2; width 10."""
    outer = np.array([[-5.0, -5.0], [15.0, -5.0], [15.0, 5.0], [-5.0, 5.0]])
    hole = np.array([[8.0, -1.0], [8.0, 1.0], [10.0, 1.0], [10.0, -1.0]])  # clockwise
    p = s.section_props(_section([outer, hole], z=3.0))
    assert p.area_mm2 == pytest.approx(196.0) and (p.regions, p.holes) == (1, 1)
    cx = (200 * 5 - 4 * 9) / 196
    assert p.centroid_mm == pytest.approx([cx, 0.0, 3.0], rel=1e-12)
    assert p.ixx_mm4 == pytest.approx(20 * 1000 / 12 - 16 / 12, rel=1e-12)
    iyy = (10 * 8000 / 12 + 200 * (5 - cx) ** 2) - (2 * 8 / 12 + 4 * (9 - cx) ** 2)
    assert p.iyy_mm4 == pytest.approx(iyy, rel=1e-12)
    assert p.i1_mm4 <= p.i2_mm4 and p.j_mm4 == pytest.approx(p.ixx_mm4 + p.iyy_mm4)
    assert p.min_width_mm == pytest.approx(10.0) and p.perimeter_mm == pytest.approx(68.0)


def test_section_entities_round_trip() -> None:
    """A section loop with an exact arc span becomes an arc entity plus a polyline; the flat model's region (arcs
    at the flat's 0.01 mm sagitta) has the section's area within the sagitta's bound."""
    from cad_for_ai.kernel.flat import FlatModel

    # half disk r 4: the arc from 0 to 180 deg (CCW) closed by the diameter
    n = 36
    ang = np.linspace(0.0, math.pi, n + 1)
    loop = np.column_stack([4 * np.cos(ang), 4 * np.sin(ang)])
    arcs = [{"loop": 0, "span": [0, n], "c": [0.0, 0.0], "r": 4.0, "a0_deg": 0.0, "a1_deg": 180.0}]
    sec = _section([loop], arcs)
    p = s.section_props(sec)
    assert p.area_mm2 == pytest.approx(8 * math.pi, rel=1e-12)
    assert p.perimeter_mm == pytest.approx(4 * math.pi + 8, rel=1e-12)
    ents = s.section_entities(sec)
    assert [e["type"] for e in ents] == ["arc", "polyline"]
    region = FlatModel(layers={"SECTION": ents}).regions("SECTION")
    assert region.area == pytest.approx(8 * math.pi, abs=0.01 * 4 * math.pi)
