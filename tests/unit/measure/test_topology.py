"""lib/measure/topology.py: components, Euler characteristic and genus of triangle and B-rep surfaces, voids, open
edges, boundary loops, mesh edge dihedral angles and convexity, summaries of every model kind."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.lib.measure import topology as tp


def _open_top_cube() -> tuple[np.ndarray, np.ndarray]:
    """A unit cube without its top: 5 faces x 2 triangles."""
    v = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], dtype=float)
    quads = [(0, 3, 2, 1), (1, 2, 6, 5), (0, 4, 7, 3), (3, 7, 6, 2), (0, 1, 5, 4)]
    t = []
    for a, b, c, d in quads:
        t += [(a, b, c), (a, c, d)]
    return v, np.array(t)


def test_components() -> None:
    """Nodes 0-1-2 and 3-4 joined, 5 alone: three components numbered by their smallest node."""
    labels = tp.components(6, np.array([[2, 1], [0, 1], [4, 3]]))
    assert labels.tolist() == [0, 0, 0, 1, 1, 2]
    assert tp.components(3, np.zeros((0, 2))).tolist() == [0, 1, 2]
    # a long path converges (pointer jumping)
    n = 5000
    path = np.column_stack([np.arange(n - 1, 0, -1), np.arange(n - 2, -1, -1)])
    assert set(tp.components(n, path).tolist()) == {0}


def test_open_top_cube_counts() -> None:
    """Open-top cube with 2 triangles per face: V 8, E 17 (12 cube edges + 5 diagonals), F 10, chi = 1; the 4
    edges of the missing top are open and form 1 boundary loop; genus = (2 - 1 - 1) / 2 = 0."""
    v, t = _open_top_cube()
    s = tp.tri_surface_topology(v, t)
    assert (s["vertices"], s["edges"], s["faces"], s["euler"]) == (8, 17, 10, 1)
    assert (s["open_edges"], s["boundary_loops"], s["shells"], s["genus"]) == (4, 1, 1, 0)
    assert s["nonmanifold_edges"] == 0


def test_mesh_genus_voids_bodies() -> None:
    """Torus genus 1 (chi 0); plate with 2 holes genus 2 (chi -2); hollow sphere: 2 shells, chi 4, genus 0,
    1 void, 1 body; two boxes: 2 bodies, 2 shells, no void."""
    from cad_for_ai.kernel.fixtures import get_fixture

    torus = tp.mesh_topology(get_fixture("torus")[0])
    assert (torus["genus"], torus["euler"], torus["voids"]) == (1, 0, 0)
    plate = tp.mesh_topology(get_fixture("plate_holes", n=2)[0])
    assert (plate["genus"], plate["euler"]) == (2, -2)
    hollow = tp.mesh_topology(get_fixture("hollow_sphere")[0])
    assert (hollow["shells"], hollow["euler"], hollow["genus"], hollow["voids"], hollow["bodies"]) == (2, 4, 0, 1, 1)
    two = tp.mesh_topology(get_fixture("two_boxes")[0])
    assert (two["bodies"], two["shells"], two["voids"]) == (2, 2, 0)


def test_surface_topology_and_voids() -> None:
    """A watertight, oriented surface of a hollow sphere: 2 shells, the inner one (negative volume) is a void."""
    from cad_for_ai.kernel.fixtures import get_fixture

    s = tp.surface_topology(get_fixture("hollow_sphere")[0].to_surface())
    assert (s["shells"], s["voids"], s["bodies"]) == (2, 1, 1)
    from cad_for_ai.kernel.surface import SurfaceModel

    v, t = _open_top_cube()
    open_cube = tp.surface_topology(SurfaceModel(verts=v, tris=t))
    assert open_cube["open_edges"] == 4 and open_cube["voids"] == 0


def test_boundary_loops() -> None:
    """The boundary of a 2-triangle square is one loop of its 4 corners; of the open-top cube the 4 top edges."""
    sq = np.array([[0, 1, 2], [0, 2, 3]])
    loops = tp.boundary_loops(sq, 4)
    assert len(loops) == 1 and loops[0].tolist() == [0, 1, 2, 3, 0]
    _v, t = _open_top_cube()
    loops = tp.boundary_loops(t, 8)
    assert len(loops) == 1 and sorted(set(loops[0].tolist())) == [4, 5, 6, 7]


def test_mesh_edge_props_convex_and_concave() -> None:
    """Cube edges: dihedral 90, convex. An L-shaped extrusion has one inside corner: dihedral 90, concave."""
    import manifold3d

    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.mesh import MeshModel

    props = tp.mesh_edge_props(get_fixture("cube")[0])
    assert len(props) == 12 and all(d == pytest.approx(90.0) and c is True for d, c in props.values())
    pts = [(0, 0), (20, 0), (20, 5), (5, 5), (5, 20), (0, 20)]
    solid = manifold3d.Manifold.extrude(manifold3d.CrossSection([pts]), 10.0)
    model = MeshModel.from_manifold(solid, feature="l", role="side")
    from cad_for_ai.kernel.segment import segment

    seg = segment(model, feature="l")
    props = tp.mesh_edge_props(seg)
    concave = [k for k, (d, c) in props.items() if c is False]
    convex = [k for k, (d, c) in props.items() if c is True]
    assert len(concave) == 1 and len(convex) == 17
    assert all(props[k][0] == pytest.approx(90.0) for k in props)


@pytest.mark.brep
def test_brep_topology_counts() -> None:
    """Bracket: 11 faces, 27 edges (seam once), 18 vertices, 13 wires: chi = 18 - 27 + 22 - 13 = 0, genus 1;
    torus: V 1, E 2, F 1, W 1, chi 0, genus 1; hollow sphere: 2 shells, genus 0, 1 void."""
    from cad_for_ai.kernel.fixtures import get_fixture

    b = tp.brep_topology(get_fixture("bracket")[0].solid())
    assert (b["faces"], b["edges"], b["vertices"], b["wires"], b["euler"], b["genus"]) == (11, 27, 18, 13, 0, 1)
    assert b["open_edges"] == 0 and b["voids"] == 0
    t = tp.brep_topology(get_fixture("torus", kernel="brep")[0].solid())
    assert (t["euler"], t["genus"]) == (0, 1)
    h = tp.brep_topology(get_fixture("hollow_sphere", kernel="brep")[0].solid())
    assert (h["shells"], h["genus"], h["voids"]) == (2, 0, 1)
    assert tp.face_type_counts(get_fixture("bracket")[0]) == {"cyl": 5, "plane": 6}


def test_summary_of_kinds_and_units() -> None:
    """summary_of gives the keys that apply to each kind; units_text names an assumed source."""
    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.pointcloud import PointCloudModel
    from cad_for_ai.kernel.sketch import SketchModel

    cube = get_fixture("cube")[0]
    data, method, _acc = tp.summary_of(cube)
    assert data["volume_mm3"] == pytest.approx(1000.0) and method == "exact_mesh"
    cloud = PointCloudModel(points=np.array([[0.0, 0.0, 0.0], [1.0, 2.0, 3.0]]))
    data, method, _acc = tp.summary_of(cloud)
    assert data["points"] == 2 and data["size_mm"] == [1.0, 2.0, 3.0] and "volume_mm3" not in data
    sk = SketchModel(entities=[{"id": "e0", "type": "circle", "c": [0, 0], "r": 5}])
    data, method, _acc = tp.summary_of(sk)
    assert data["area_mm2"] == pytest.approx(25 * np.pi, rel=1e-12) and data["bodies"] == 1
    assumed = cube.evolve(meta={"units_source": "assumed"})
    assert tp.units_text(assumed) == "mm (assumed)" and tp.units_assumed(assumed)
    assert tp.fmt("mass_g", 50.06937357) == "50.069"
