"""lib/measure/features.py: the thread rule, angular spans, caliper widths, mesh links and the graph recognisers on
mesh models."""

from __future__ import annotations

import math

import manifold3d as m3d
import numpy as np

from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.measure import features as lf
from cad_for_ai.testing import approx, fixture_model


def test_thread_match() -> None:
    """Tap drills D - P of the ISO 261 coarse series: 5.0 -> M6 (6 - 1.0), 6.8 -> M8 (8 - 1.25), 2.5 -> M3
    (3 - 0.5); 5.5 (a clearance hole) matches nothing."""
    assert [lf.thread_match(d) for d in (5.0, 6.8, 2.5, 5.5)] == ["M6", "M8", "M3", None]


def test_span_of_bands() -> None:
    """A closed band of facets covers 360 deg whatever its segment count; half a band covers 180."""
    for n in (8, 36):
        ang = np.linspace(0.0, 2.0 * math.pi, n + 1)
        ring = np.column_stack([np.cos(ang), np.sin(ang), np.zeros(n + 1)])
        tris = np.stack([ring[:-1], ring[1:], ring[1:] + [0, 0, 1.0]], axis=1)
        assert lf._span_deg(tris, np.array([0, 0, 1.0]), np.zeros(3)) == approx(360.0)
        assert lf._span_deg(tris[: n // 2], np.array([0, 0, 1.0]), np.zeros(3)) == approx(180.0)


def test_min_caliper() -> None:
    """The smallest width of a 20 x 10 rectangle is 10; of a unit equilateral triangle its height sqrt 3 / 2."""
    rect = np.array([[0, 0], [20, 0], [20, 10], [0, 10.0]])
    assert lf._min_caliper(rect) == approx(10.0)
    tri = np.array([[0, 0], [1, 0], [0.5, math.sqrt(3) / 2]])
    assert lf._min_caliper(tri) == approx(math.sqrt(3) / 2)


def test_mesh_links_convexity() -> None:
    """The mesh box: 12 links between its six faces, all convex at 90 deg; a pocket's floor links to its walls by
    concave links."""
    model, _ = fixture_model("box")
    graph = lf.mesh_graph(model)
    links = [d["link"] for _, _, d in graph.g.edges(data=True)]
    assert len(links) == 12 and all(lk.convex is True and lk.dihedral == approx(90.0) for lk in links)
    block = MeshModel.from_manifold(m3d.Manifold.cube((20, 20, 10)), feature="block", roles_by_normal=True)
    cutter = MeshModel.from_manifold(
        m3d.Manifold.cube((10, 10, 10)).translate((5, 5, 5)), feature="pocket", roles_by_normal=True
    )
    pocketed = lf.mesh_graph(block.boolean(cutter, "cut", feature="cut1"))
    floor_id = next(i for i, f in pocketed.faces.items() if f.name == "pocket.bottom")
    assert all(lk.convex is False for _, lk in pocketed.links(floor_id))


def test_recognize_mesh_plate_and_pocket() -> None:
    """The mesh plate with four d5 holes: four holes, nothing else; the pocketed block: one pocket 5 deep, 10 wide."""
    plate, _ = fixture_model("plate_holes")
    found = lf.recognize(lf.mesh_graph(plate))
    assert len(found.holes) == 4 and not (found.fillets or found.pockets or found.slots or found.ribs)
    block = MeshModel.from_manifold(m3d.Manifold.cube((20, 20, 10)), feature="block", roles_by_normal=True)
    cutter = MeshModel.from_manifold(
        m3d.Manifold.cube((10, 10, 10)).translate((5, 5, 5)), feature="pocket", roles_by_normal=True
    )
    got = lf.recognize(lf.mesh_graph(block.boolean(cutter, "cut", feature="cut1")))
    assert len(got.pockets) == 1 and got.pockets[0]["depth_mm"] == approx(5.0)
    assert got.pockets[0]["min_width_mm"] == approx(10.0)
