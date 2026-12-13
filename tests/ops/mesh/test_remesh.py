"""Acceptance tests of mesh.remesh (section 8.5, beta)."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call, fixture_model


def test_edges_within_length_and_shape_kept() -> None:
    """Remeshing fixture:cube at edge 2: every edge (diagonals included) <= 2 mm, the geometry unchanged (V 1000.000,
    bbox the same) and the six face names kept; the triangle count grows from 12."""
    res = call("mesh.remesh", model="fixture:cube", edge_mm=2)
    out = res.models["out"]
    assert res.data["max_edge_mm"] <= 2.0 and res.data["tris"] > 12
    verts, tris, _ = out.arrays()
    t = tris.astype(np.int64)
    e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    assert np.linalg.norm(verts[e[:, 0]] - verts[e[:, 1]], axis=1).max() <= 2.0
    assert out.volume_mm3() == approx(1000.0)
    assert np.asarray(out.bbox()) == approx(np.array([[-5.0, -5.0, 0.0], [5.0, 5.0, 10.0]]), abs=1e-12)
    assert len(out.names.names()) == 6


def test_size_guard_before_refining() -> None:
    """Negative control: edge_mm 0.01 on the 10 mm cube would split each face triangle (longest edge 14.14) into
    ceil(14.14 / 0.01)^2 = 1415^2 pieces, 12 x 2.0e6 = 2.4e7 triangles (an earlier run made 5.7e7 and a 1.6 GB file):
    E_TOO_LARGE on edge_mm before any work, with a retry edge whose estimate fits settings.max_tris (5e6) while 5 %
    less would not (the smallest edge that fits, to 3 digits)."""
    from cad_for_ai.lib.meshops import smooth as sm

    with pytest.raises(CadError) as info:
        call("mesh.remesh", model="fixture:cube", edge_mm=0.01)
    assert info.value.code == "E_TOO_LARGE" and info.value.param == "edge_mm"
    edge = info.value.retry["edge_mm"]
    cube, _ = fixture_model("cube")
    assert sm.refine_estimate(cube, 0.01) == 12 * 1415**2
    assert sm.refine_estimate(cube, edge) <= 5_000_000 < sm.refine_estimate(cube, edge * 0.95)
