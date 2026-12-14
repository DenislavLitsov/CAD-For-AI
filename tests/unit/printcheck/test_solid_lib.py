"""Unit tests of lib/printcheck/solid.py: triangle counts, bodies and shells."""

from __future__ import annotations

import manifold3d as m3d
import numpy as np

from cad_for_ai.lib.printcheck import solid


def _arrays(m: m3d.Manifold) -> tuple[np.ndarray, np.ndarray]:
    mesh = m.to_mesh()
    return np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts)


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


def test_hollow_and_separate_bodies() -> None:
    """A hollow sphere (outer shell and an inner, inverted one) is one body; two separate cubes are two; a cube and
    a cube floating inside a hollow one are two bodies with a void."""
    shell = m3d.Manifold.sphere(10.0, 48) - m3d.Manifold.sphere(8.0, 48)
    assert solid.triangle_stats(*_arrays(shell))["bodies"] == 1
    two = m3d.Manifold.cube((1, 1, 1)) + m3d.Manifold.cube((1, 1, 1)).translate((5, 0, 0))
    assert solid.triangle_stats(*_arrays(two))["bodies"] == 2
    nested = shell + m3d.Manifold.cube((2, 2, 2), center=True)
    assert solid.triangle_stats(*_arrays(nested))["bodies"] == 2
