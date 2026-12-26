"""Unit tests of lib/printcheck/solid.py: triangle counts, bodies and shells."""

from __future__ import annotations

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.lib.printcheck import solid


def _arrays(m: m3d.Manifold) -> tuple[np.ndarray, np.ndarray]:
    mesh = m.to_mesh()
    return np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts)


def _arrays64(m: m3d.Manifold) -> tuple[np.ndarray, np.ndarray]:
    mesh = m.to_mesh64()
    return np.asarray(mesh.vert_properties)[:, :3], np.ascontiguousarray(np.asarray(mesh.tri_verts, dtype=np.uint64))


def test_cube_counts() -> None:
    """A cube: 12 triangles, 18 edges each shared by 2 triangles, no problems, 1 body, watertight and oriented."""
    v, t = _arrays(m3d.Manifold.cube((10, 10, 10)))
    stats = solid.triangle_stats(v, t)
    assert stats["tris"] == 12 and stats["bodies"] == 1
    assert stats["open_edges"] == stats["nonmanifold_edges"] == stats["duplicate_tris"] == 0
    assert stats["watertight"] and stats["oriented"]


def test_duplicated_face_and_open_face() -> None:
    """Two triangles of one face duplicated: duplicate_tris 2 and the face's 5 edges (4 sides and its diagonal) each
    shared by 3 or 4 triangles; dropping them instead opens 4 edges (the face's border)."""
    v, t = _arrays(m3d.Manifold.cube((10, 10, 10)))
    stats = solid.triangle_stats(v, np.vstack([t, t[:2]]))
    assert stats["duplicate_tris"] == 2 and stats["nonmanifold_edges"] == 5 and not stats["watertight"]
    open_stats = solid.triangle_stats(v, t[2:])
    assert open_stats["open_edges"] == 4 and not open_stats["watertight"]


def test_bodies_that_touch_are_looked_at_one_by_one() -> None:
    """Two cubes with a common face: as a heap of triangles its 4 border edges are used by 4 triangles and 2 triangles lie
    on 2 others (or cross their diagonal); told apart by shell nothing is wrong with them. The skin of a hollow ball is two
    groups of triangles: which one is a cavity is up to kernel.bodies."""
    a = m3d.Manifold.cube((1, 1, 1))
    (va, ta), (vb, tb) = _arrays(a), _arrays(a.translate((1, 0, 0)))
    verts, tris = np.vstack([va, vb]), np.vstack([ta, tb + len(va)])
    assert solid.triangle_stats(verts, tris)["nonmanifold_edges"] >= 4
    stats = solid.triangle_stats(verts, tris, np.repeat([0, 1], 12))
    assert stats["nonmanifold_edges"] == stats["duplicate_tris"] == 0
    assert stats["watertight"] and stats["bodies"] == 2
    shell = m3d.Manifold.sphere(10.0, 48) - m3d.Manifold.sphere(8.0, 48)
    assert solid.triangle_stats(*_arrays(shell))["bodies"] == 2


def test_a_needle_sends_no_ray() -> None:
    """The union of two tilted boxes whose corners a file holds with 9 digits: their long sides miss each other by 1e-8 mm,
    which leaves triangles 1e-9 to 1e-7 mm high between them, but no thin wall. A skin of 0.005 mm over a pocket is one,
    seen from above and from below."""
    from cad_for_ai.kernel.mesh import MeshModel

    turn = m3d.Manifold.cube((10, 20, 30)).rotate((13, 27, 41))
    boxes = []
    for x in (0.0, 5.0):
        verts, tris = _arrays64(m3d.Manifold.cube((10, 20, 30)).translate((x, 0, 0)).rotate((13, 27, 41)))
        rounded = np.array([[float(f"{c:.9g}") for c in p] for p in verts])
        boxes.append(m3d.Manifold(m3d.Mesh64(rounded, tris)))
    both = MeshModel.from_manifold(boxes[0] + boxes[1], feature="boxes")
    assert both.volume_mm3() == pytest.approx(1.5 * turn.volume(), rel=1e-6) and both.tris() > 20
    assert solid.slivers(both)[0] == 0
    skin = m3d.Manifold.cube((10, 10, 10)) - m3d.Manifold.cube((6, 6, 7)).translate((2, 2, 2.995))
    assert solid.slivers(MeshModel.from_manifold(skin, feature="skin"))[0] == 2
