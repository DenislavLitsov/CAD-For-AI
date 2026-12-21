"""Sample residuals, closed tangents and agreement between fitted and extruded curves."""

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.testing import call


def test_line():
    res = call("sketch.spline_fit", points_mm=[[0, 1], [1, 3], [1, 3], [2, 5], [3, 7]], plane="plane:z=12")
    assert res.data == pytest.approx({"control_points": 2, "length_mm": math.sqrt(45), "max_dev_mm": 0})
    model = res.models["out"]
    assert model.entities[0]["type"] == "line" and model.plane[0][2] == 12


def _ring():
    return [[10 * math.cos(t), 10 * math.sin(t)] for t in np.linspace(0, math.tau, 33)]


def test_closed(tmp_path):
    result = call("sketch.spline_fit", points_mm=_ring(), closed=True, tol_mm=0.01, plane="xz")
    assert result.data["length_mm"] == pytest.approx(20 * math.pi, rel=0.001)
    assert 0 < result.data["max_dev_mm"] <= 0.01
    model = result.models["out"]
    model.save(tmp_path / "ring")
    restored = SketchModel.load(tmp_path / "ring")
    assert restored.version_hash() == model.version_hash()
    assert restored.profiles()[0].area_mm2 == pytest.approx(math.pi * 100, rel=0.003)
    entity = restored.entities[0]
    poles = np.asarray(entity["cubic_poles_mm"])
    times = np.asarray(entity["cubic_knots"])
    assert np.allclose(poles[0], poles[-1])
    assert np.allclose((poles[1] - poles[0]) / (times[1] - times[0]), (poles[-1] - poles[-2]) / (times[-1] - times[-2]))


def test_error_bound():
    samples = [[i / 5, 3 * math.sin(i / 15)] for i in range(90)]
    loose = call("sketch.spline_fit", points_mm=samples, tol_mm=0.05)
    tight = call("sketch.spline_fit", points_mm=samples, tol_mm=0.001)
    assert loose.data["control_points"] < tight.data["control_points"]
    for result, tol in [(loose, 0.05), (tight, 0.001)]:
        from scipy.spatial import cKDTree

        e = result.models["out"].entities[0]
        p = np.asarray(e["cubic_poles_mm"])
        tt = np.linspace(0, 1, 4001)[:, None]
        points = np.concatenate(
            [
                (1 - tt) ** 3 * a + 3 * (1 - tt) ** 2 * tt * b + 3 * (1 - tt) * tt**2 * c + tt**3 * d
                for a, b, c, d in (p[i : i + 4] for i in range(0, len(p) - 1, 3))
            ]
        )
        closest = cKDTree(points).query(samples)[0].max()
        assert 0 < result.data["max_dev_mm"] <= tol
        assert result.data["max_dev_mm"] == pytest.approx(closest, abs=0.00015)


@pytest.mark.brep
def test_exact_cubics_survive_the_profile_boundary():
    from cad_for_ai.kernel.sketch import _b3d_edges

    result = call("sketch.spline_fit", points_mm=_ring(), closed=True, tol_mm=0.01, plane="xz")
    model = result.models["out"]
    (curve,) = _b3d_edges(model.entities[0])
    assert curve.is_closed and curve.length == pytest.approx(result.data["length_mm"], rel=1e-8)
    pad = call("part.extrude", profile=model, distance_mm=5)
    assert pad.data["volume_mm3"] == pytest.approx(500 * math.pi, rel=0.001)


@pytest.mark.parametrize(
    ("points", "closed"),
    [([], False), ([[1, 0], [1, 0]], False), ([[0, 0], [1, 1], [0, 0]], False), ([[0, 0], [1, 1], [2, 2]], True)],
)
def test_bad_samples(points, closed):
    with pytest.raises(CadError) as err:
        call("sketch.spline_fit", points_mm=points, closed=closed)
    assert err.value.code in {"E_PARAM_RANGE", "E_PARAM_TYPE"}
