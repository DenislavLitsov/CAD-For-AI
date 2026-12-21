"""Heat retention, vertical transfer and threshold crossings on analytically timed prints."""

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.gcode.thermal import _integrate
from cad_for_ai.testing import call, fixture_model

SQUARE = "fixture:gcode_square_loop:side_mm=20,feed_mm_s=20"


def test_layer_time(ws):
    path, exact = fixture_model("gcode_square_loop", side_mm=20, feed_mm_s=20)
    result = call("gcode.thermal_history", toolpath=path)
    data = result.data
    rows = data["layers"]["rows"]
    assert len(rows) == 5 and [r[0] for r in rows] == list(range(5))
    assert data["layer_time_min_s"] == pytest.approx(exact["loop_time_s"] + 0.02)
    assert data["layer_time_max_s"] == pytest.approx(rows[0][2])
    assert sum(row[2] for row in rows) == pytest.approx(path.header["time_feed_s"])
    assert data["voxels"] == call("gcode.voxelize", toolpath=path, voxel_mm=0.5).data["voxels"]
    with np.load(ws.root / result.files["thermal"], allow_pickle=False) as history:
        assert history["indices"].shape == (data["voxels"], 3)
        assert np.all(history["printed_fraction"] > 0)
        assert np.all((history["final_degc"] >= 25) & (history["final_degc"] <= 210))


def test_reheat(ws):
    params = {"toolpath": SQUARE, "voxel_mm": 0.2, "cooling_s": 2}
    result = call("gcode.thermal_history", **params)
    assert 0 < result.data["reheat_count"] <= result.data["cooled_count"] <= result.data["voxels"]
    assert sum(row[-1] for row in result.data["layers"]["rows"]) == result.data["reheat_count"]
    with np.load(ws.root / result.files["thermal"]) as history:
        reheat = history["first_reheat_s"]
        rows = np.isfinite(reheat)
        assert rows.sum() == result.data["reheat_count"]
        assert np.all(history["first_cooling_s"][rows] < reheat[rows])
    assert call("gcode.thermal_history", **params, diffusion_s=10000).data["reheat_count"] == 0
    assert call("gcode.thermal_history", toolpath=SQUARE, cooling_s=200).data["cooled_count"] == 0


def test_conduction():
    # A two-cell backward Euler contact conserves the sum and reduces
    # their temperature difference by 1/(1+2*rate*dt), then both cells cool.
    t = np.array([25.0, 205.0, 25.0, 25.0])
    c = np.array([1.0, 1.0, 0.0, 1.0])
    out = _integrate(t, c, np.ones(3, bool), 0.25, 2, 8, 25)
    decay = math.exp(-0.25 / 8)
    assert out == pytest.approx([25 + 45 * decay, 25 + 135 * decay, 25, 25])
    isolated = _integrate(t, c, np.zeros(3, bool), 1, 2, 1, 25)
    assert isolated[1] == pytest.approx(25 + 180 / math.e)
    assert isolated[0] == 25


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"ambient_degc": 65}, "E_PARAM_RANGE"),
        ({"glass_degc": 210}, "E_PARAM_RANGE"),
        ({"cooling_s": 0}, "E_PARAM_RANGE"),
        ({"voxel_mm": 0.00001}, "E_TOO_LARGE"),
        ({"voxel_mm": 1}, "E_GEOM_EMPTY"),
    ],
)
def test_limits(overrides, code):
    with pytest.raises(CadError) as err:
        call("gcode.thermal_history", toolpath=SQUARE, **overrides)
    assert err.value.code == code
