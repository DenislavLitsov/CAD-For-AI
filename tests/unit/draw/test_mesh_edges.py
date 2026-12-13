"""Unit tests of lib/draw/mesh_edges.py: feature and silhouette edges, visibility, joins."""

from __future__ import annotations

import numpy as np

from cad_for_ai.lib.draw.hlr import view_frame
from cad_for_ai.lib.draw.mesh_edges import _edges, _join_collinear, _weld, mesh_view_edges
from cad_for_ai.testing import approx, fixture_model


def test_cube_feature_edges() -> None:
    """A cube's 12 triangles share 18 edges: the 12 box edges are features (90 deg), the 6 face diagonals are not
    (coplanar triangles); each box edge's mean facet normal bisects its two faces: |n| = 1 with two components of
    1 / sqrt 2, pointing out of the cube (away from its centre)."""
    model, _ = fixture_model("cube")
    v, t, _l = model.arrays()
    v, t = _weld(np.asarray(v, dtype=float), np.asarray(t, dtype=np.int64))
    edges, normals = _edges(v, t, np.array([0.0, 1.0, 0.0]))
    assert len(edges) == 12 == len(normals)
    assert np.sort(np.abs(normals), axis=1) == approx(np.tile([0.0, 2**-0.5, 2**-0.5], (12, 1)))
    centre = v.mean(axis=0)
    mids = (v[edges[:, 0]] + v[edges[:, 1]]) / 2
    assert np.all(np.einsum("ij,ij->i", mids - centre, normals) > 0)


def test_cylinder_silhouettes() -> None:
    """A 64-gon prism (r 10, h 20) seen from the front: its top and bottom polygons are feature edges and its two
    extreme vertical edges (x = +-10, a vertex at angle 0) are silhouettes; the visible outline is 20 x 20 and the
    back halves of the polygons are hidden under the front halves, so nothing hidden remains."""
    model, _ = fixture_model("prism", n=64, r_mm=10, h_mm=20)
    f, r, u = view_frame("front")
    vis, hid, hlen = mesh_view_edges(model, f, r, u)
    pts = np.array([p for e in vis for p in (e["p0"], e["p1"])])
    assert pts[:, 0].min() == approx(-10.0) and pts[:, 0].max() == approx(10.0)
    assert pts[:, 1].min() == approx(0.0) and pts[:, 1].max() == approx(20.0)
    assert hid == [] and hlen == 0
    verticals = [e for e in vis if abs(e["p0"][0] - e["p1"][0]) < 1e-9]
    assert sorted(round(e["p0"][0], 9) for e in verticals) == [-10.0, 10.0]


def test_join_collinear() -> None:
    """Three touching collinear segments become one; a corner is not joined."""
    segs = [(np.array([0.0, 0.0]), np.array([1.0, 0.0])), (np.array([1.0, 0.0]), np.array([3.0, 0.0]))]
    segs.append((np.array([3.0, 0.0]), np.array([4.0, 0.0])))
    segs.append((np.array([4.0, 0.0]), np.array([4.0, 2.0])))
    out = _join_collinear(segs, 1e-9)
    assert len(out) == 2
    lengths = sorted(float(np.linalg.norm(b - a)) for a, b in out)
    assert lengths == approx([2.0, 4.0])
