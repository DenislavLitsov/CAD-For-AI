"""Known rigid motions, symmetric ambiguity and outliers."""

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.pointcloud import PointCloudModel
from cad_for_ai.ops.scan import register as _registration  # noqa:F401
from cad_for_ai.testing import call, fixture_model

BOX = "fixture:box:x_mm=20,y_mm=10,z_mm=5"


def test_moved_cloud(ws):
    cloud = fixture_model("box_cloud", dx_mm=1, dy_mm=2, dz_mm=3, rz_deg=5)[0]
    h = cloud.version_hash()
    r = call("scan.register", cloud=cloud, model=BOX)
    d = r.data
    moved = r.models["out"]
    assert d["converged"] and d["rms_mm"] < 1e-8 and d["max_mm"] < 1e-7
    assert d["initial_choices"] == 4 and r.verdict == "warn"
    assert np.asarray(moved.bbox()) == pytest.approx(np.array([[-10, -5, 0], [10, 5, 5]]), abs=1e-8)
    theta = math.radians(5)
    inv = np.array([[math.cos(theta), math.sin(theta), 0], [-math.sin(theta), math.cos(theta), 0], [0, 0, 1]])
    m = np.asarray(d["transform"])
    assert np.linalg.det(m[:3, :3]) == pytest.approx(1)
    assert m[:3, :3] == pytest.approx(inv, abs=1e-8)
    assert m[:3, 3] == pytest.approx(-inv @ [1, 2, 3], abs=1e-8)
    assert cloud.version_hash() == h
    with np.load(ws.root / r.files["residuals"], allow_pickle=False) as data:
        assert data["points_mm"] == pytest.approx(moved.points)
        assert np.all(data["distance_mm"] < 1e-7)


def test_identity():
    source = fixture_model("box_cloud", step_mm=2)[0]
    exact = call("scan.register", cloud=source, model=BOX, init="none")
    assert exact.data["converged"] and exact.data["initial_choices"] == 1
    assert np.asarray(exact.data["transform"]) == pytest.approx(np.eye(4), abs=1e-9)
    shifted = source.evolve(points=source.points + [0.4, 0.15, -0.3])
    small = call("scan.register", cloud=shifted, model=BOX, init="none", max_iterations=1)
    assert not small.data["converged"] and small.verdict == "warn"
    fit = call("scan.register", cloud=shifted, model=BOX, init="none", tol_mm=1e-6)
    assert fit.data["converged"] and fit.data["rms_mm"] < 1e-5


def test_trim_reports_all_distances():
    pts = fixture_model("box_cloud", step_mm=1.0)[0].points
    cloud = PointCloudModel(points=np.vstack([pts, [100, 100, 100]]))
    d = call("scan.register", cloud=cloud, model=BOX, init="none", trim_ratio=0.1).data
    assert d["rms_mm"] > 1 and d["max_mm"] > 100 and d["inlier_rms_mm"] < 1e-6
    assert d["points"] == len(cloud) > d["fit_points"]


@pytest.mark.parametrize(
    "opts",
    [
        {"trim_ratio": 0.5},
        {"max_iterations": 0},
        {"cloud": PointCloudModel(points=np.array([[0, 0, 0], [1, 1, 1], [2, 2, 2]]))},
    ],
)
def test_bad_scan(opts):
    with pytest.raises(CadError) as err:
        call("scan.register", model=BOX, **{"cloud": "fixture:box_cloud", **opts})
    assert err.value.code in {"E_PARAM_RANGE", "E_MODEL_INVALID"}
