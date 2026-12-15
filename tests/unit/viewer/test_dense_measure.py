"""Dense mesh face pairs must use a bounded, exact nearest-point search."""

from pathlib import Path

import numpy as np
import pytest

from cad_for_ai.lib.measure import distance
from cad_for_ai.testing import fixture_model
from cad_for_ai.viewer.inspection import _mesh_witness, inspect_model


def test_parallel_and_identical_face_witnesses(tmp_path: Path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("A dense face pair must not generate the full list of candidate pairs.")

    monkeypatch.setattr(distance, "soup_min", forbidden)
    model, _ = fixture_model("cylinder", segments=512)

    def gap(a, b):
        return inspect_model(model, "measure", {"refs": ["cylinder." + a, "cylinder." + b]}, tmp_path)

    same = gap("wall", "wall")
    assert same["distance_mm"] == 0 and same["point_a_mm"] == same["point_b_mm"]
    assert np.linalg.norm(same["point_a_mm"][:2]) == pytest.approx(5)
    assert gap("top", "wall")["distance_mm"] == pytest.approx(0)
    opposed = gap("top", "bottom")
    assert opposed["distance_mm"] == pytest.approx(np.subtract(*model.bbox())[-1] * -1)
    assert opposed["angle_deg"] == pytest.approx(180)


@pytest.mark.parametrize("sizes,offset", [((1, 83), 4), ((89, 2), 8), ((11, 17), 0), ((83, 97), 5), ((100, 100), 0.4)])
def test_tree_gap_agrees_with_all_triangle_pairs(sizes, offset):
    rng = np.random.default_rng(42)
    a = rng.uniform(-1, 1, size=(sizes[0], 3, 3))
    b = rng.uniform(-1, 1, size=(sizes[1], 3, 3)) + [0, 0, offset]
    d, x, y = _mesh_witness(a, b)
    # Exhaustive reference handles interior crossings, edge-edge and vertex-triangle minima.
    exhaustive, _, _ = distance.tri_tri(np.repeat(a, len(b), axis=0), np.tile(b, (len(a), 1, 1)))
    assert d == pytest.approx(exhaustive.min(), abs=1e-10)
    assert np.linalg.norm(x - y) == pytest.approx(d, abs=1e-10)
    for point, face in ((x, a), (y, b)):
        nearest = distance.closest_on_triangles(np.repeat(point[None, :], len(face), axis=0), *face.transpose(1, 0, 2))
        assert np.linalg.norm(nearest - point, axis=1).min() < 1e-9
