"""Unit tests of lib/printcheck/cluster.py: spot clustering, findings, section keys and anchors."""

from __future__ import annotations

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.lib.printcheck import cluster
from cad_for_ai.lib.printcheck.cluster import Spot


def test_spots_within_two_mm_merge() -> None:
    """Spots 1.5 mm apart chain into one place (worst = the largest, size summed); a spot 5 mm away stays alone.
    Places are sorted by summed size."""
    spots = [Spot(0, 0, 0, 1.0), Spot(1.5, 0, 0, 3.0), Spot(3.0, 0, 0, 1.0), Spot(10, 0, 0, 4.0)]
    places = cluster.cluster_spots(spots)
    assert [p.count for p in places] == [3, 1]
    assert places[0].size_sum == 5.0 and places[0].size_max == 3.0 and places[0].at == (1.5, 0.0, 0.0)
    assert places[0].extent == (0.0, 0.0, 0.0, 3.0, 0.0, 0.0)
    assert cluster.cluster_spots([]) == []


def test_findings_from_places() -> None:
    """One finding per place with at, count, summed size and the ref a callback gives."""
    places = cluster.cluster_spots([Spot(0, 0, 1, 2.0), Spot(0.5, 0, 1, 1.0)])
    (f,) = cluster.findings_from(places, "X_TEST", "warn", namer=None, unit="mm2", hint="h", ref=lambda p: "a.b")
    assert (f.code, f.sev, f.at, f.count, f.size, f.ref, f.z_mm) == ("X_TEST", "warn", (0.0, 0.0, 1.0), 2, 3.0, "a.b",
                                                                     (1.0, 1.0))  # fmt: skip


def test_section_key_ignores_start_vertex_and_noise() -> None:
    """The same square listed from another vertex, or moved by 1e-9 mm, has the same key; a larger square does not."""
    a = m3d.CrossSection([[(0, 0), (10, 0), (10, 10), (0, 10)]])
    b = m3d.CrossSection([[(10, 10), (0, 10), (0, 0), (10, 0)]])
    c = m3d.CrossSection([[(0, 0), (10 + 1e-9, 0), (10, 10), (0, 10)]])
    d = m3d.CrossSection([[(0, 0), (11, 0), (11, 11), (0, 11)]])
    assert cluster.section_key(a) == cluster.section_key(b) == cluster.section_key(c) != cluster.section_key(d)


def test_centroid_and_piece_table() -> None:
    """A 10 x 10 square with a 2 x 2 square 10 away: two pieces, largest first, centroids exact."""
    cs = m3d.CrossSection.square((10, 10)) + m3d.CrossSection.square((2, 2)).translate((20, 0))
    table = cluster.piece_table(cs)
    assert [round(t["area"], 9) for t in table] == [100.0, 4.0]
    assert table[0]["c"] == pytest.approx((5.0, 5.0)) and table[1]["c"] == pytest.approx((21.0, 1.0))


def test_anchor_stays_inside_rings() -> None:
    """A square's anchor is its centroid; an annulus' centroid (its centre) lies in the hole, so its anchor is a point
    of the ring itself."""
    square = m3d.CrossSection.square((4, 4), center=True)
    assert cluster.anchor(square) == pytest.approx((0.0, 0.0))
    ring = m3d.CrossSection.circle(10.0, 64) - m3d.CrossSection.circle(8.0, 64)
    x, y = cluster.anchor(ring)
    assert 8.0 <= float(np.hypot(x, y)) <= 10.0


def test_surface_samples_cover_triangles() -> None:
    """Every triangle gets at least its centroid; a right triangle with legs 10 at 1 mm spacing gets n (n + 1) / 2
    points with n = ceil(longest edge / spacing) = ceil(14.142) = 15, so 120."""
    verts = np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0]], dtype=float)
    pts, owner = cluster.surface_samples(verts, np.array([[0, 1, 2]]), 1.0)
    assert len(pts) == 15 * 16 // 2 and (owner == 0).all()
    pts, _ = cluster.surface_samples(verts, np.array([[0, 1, 2]]), 100.0)
    assert len(pts) == 1 and pts[0].tolist() == pytest.approx([10 / 3, 10 / 3, 0.0])


def test_face_names_are_looked_up_on_demand(monkeypatch) -> None:
    """The surface is sampled once, when a first name is asked for: a check that finds nothing does not pay for it."""
    from cad_for_ai.testing import fixture_model

    sampled = []
    real = cluster.surface_samples
    monkeypatch.setattr(cluster, "surface_samples", lambda *args: sampled.append(1) or real(*args))
    cube, _ = fixture_model("cube")
    namer = cluster.LabelNamer(cube)
    assert namer.names(np.zeros((0, 3))) == [] and not sampled
    assert namer.names(np.array([[1.0, 2.0, 10.0], [5.0, 1.0, 4.0]])) == ["cube.top", "cube.side[+x]"]
    assert namer.name((1.0, 2.0, 0.0)) == "cube.bottom" and len(sampled) == 1
