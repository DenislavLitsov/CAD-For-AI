"""The output mesh is usable as a solid and the paired OBJ has real quadrilateral faces."""

import math
from collections import Counter

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.mesh import rebuild as _rebuild  # noqa: F401
from cad_for_ai.testing import call, fixture_model


def _check_topology(ws, res):
    lines = (ws.root / res.files["topology"]).read_text("ascii").splitlines()
    points = [line for line in lines if line.startswith("v ")]
    faces = [[int(n) for n in line.split()[1:]] for line in lines if line.startswith("f ")]
    edges = Counter()
    for loop in faces:
        assert len(set(loop)) == len(loop) and len(loop) in (3, 4)
        assert all(1 <= n <= len(points) for n in loop)
        for i, vertex in enumerate(loop):
            edges[loop[i - 1], vertex] += 1
    assert all(n == 1 and edges[b, a] == 1 for (a, b), n in edges.items())
    assert sum(len(f) == 4 for f in faces) == res.data["quads"]
    assert sum(len(f) - 2 for f in faces) == res.data["tris"]


def test_sphere(ws):
    original, _ = fixture_model("sphere")
    result = call("mesh.retopology", model=original, edge_mm=1)
    data = result.data
    assert data["area_mm2"] == pytest.approx(400 * math.pi, rel=0.005)
    assert 0 < data["max_dev_mm"] <= 0.05
    assert data["tris"] < original.tris()
    assert data["quads"] > 0.35 * data["tris"]
    v, t, _ = result.models["out"].arrays()
    lengths = np.linalg.norm(v[t[:, 0]] - v[t[:, 1]], axis=1)
    assert np.median(lengths) == pytest.approx(1, rel=0.15)
    assert np.quantile(lengths, 0.1) > 0.65
    _check_topology(ws, result)


@pytest.mark.parametrize("quads", [True, False])
def test_sharp_boundaries(ws, quads):
    source, _ = fixture_model("cube")
    result = call("mesh.retopology", model=source, edge_mm=2, quads=quads)
    mesh = result.models["out"]
    assert mesh.tris() > source.tris() and mesh.bodies() == 1
    assert mesh.volume_mm3() == pytest.approx(1000)
    assert result.data["area_mm2"] == pytest.approx(600)
    assert result.data["max_dev_mm"] < 1e-8
    assert mesh.names.names() == source.names.names()
    assert result.data["quads"] == (150 if quads else 0)
    _check_topology(ws, result)


def test_budget():
    with pytest.raises(CadError) as err:
        call("mesh.retopology", model="fixture:cube", edge_mm=0.00001)
    assert err.value.code == "E_TOO_LARGE" and err.value.param == "edge_mm"
