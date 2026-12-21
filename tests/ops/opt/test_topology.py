"""Independently verify the connected projection and the work of its loads."""

import numpy as np
import pytest
from scipy.ndimage import label

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import acceptance
from cad_for_ai.ops.opt import optimize as _opt  # noqa:F401
from cad_for_ai.testing import call, envelope


def _solve(**overrides):
    defaults = {**acceptance("opt.topology")[0].params, "iterations": 8, "voxel_mm": 5.0}
    return call("opt.topology", **{**defaults, **overrides})


def test_volume_budget(ws):
    r = _solve(iterations=20)
    model = r.models["out"]
    d = r.data
    assert d["cells"] == 160 and d["preserved_cells"] == 16 and d["kept_cells"] == 64
    assert d["volume_ratio"] == pytest.approx(0.4)
    assert model.volume_mm3() == pytest.approx(8000)
    assert envelope("check.solid", model=model)["verdict"] == "pass"
    assert 0 < d["initial_compliance_j"] < d["compliance_j"]
    assert d["selected_iteration"] <= d["iterations"] == len(d["history"]["rows"])
    with np.load(ws.root / r.files["distribution"]) as result:
        kept = result["kept"]
        assert kept.sum() == d["kept_cells"] and kept[result["protected"]].all()
        shape = np.zeros((20, 4, 2), dtype=bool)
        shape[tuple(result["cells"][kept].T)] = True
        assert label(shape)[1] == 1
        assert shape[0].all() and shape[-1].all()
        assert np.isfinite(result["displacement_mm"]).all()
    # Resolve the original named faces on the newly reconstructed solid.
    again = call(
        "fe.voxel_static",
        model=model,
        fixtures=["box.side[-x]"],
        loads=[{"at": "box.side[+x]", "force_n": [0, 0, -100]}],
        material="material:steel_generic",
        voxel_mm=5.0,
    )
    assert 2 * again.data["strain_energy_nmm"] / 1000 == pytest.approx(d["compliance_j"], rel=1e-6)


def test_load_direction_and_projection(ws):
    def distribution(force, iterations):
        r = _solve(loads=[{"at": "box.side[+x]", "force_n": force}], iterations=iterations)
        with np.load(ws.root / r.files["distribution"]) as field:
            return r.data, field["kept"]

    a, bend = distribution([0, 0, -100], 10)
    b, axial = distribution([100, 0, 0], 10)
    assert not np.array_equal(bend, axial)
    assert b["compliance_j"] < a["compliance_j"]
    c, _ = distribution([0, 0, -100], 20)
    assert c["compliance_j"] <= a["compliance_j"] + 1e-10
    assert not _solve(iterations=1).data["converged"]


def test_full_volume():
    full = _solve(volume_ratio=1)
    assert full.data["iterations"] == full.data["selected_iteration"] == 0
    assert full.data["converged"]
    assert full.data["initial_compliance_j"] == pytest.approx(full.data["compliance_j"])
    doubled = _solve(volume_ratio=1, loads=[{"faces": "box.side[+x]", "force_n": [0, 0, -200]}])
    assert doubled.data["compliance_j"] == pytest.approx(4 * full.data["compliance_j"])


@pytest.mark.parametrize(
    "overrides,code",
    [
        ({"iterations": 0}, "E_PARAM_RANGE"),
        ({"volume_ratio": 0.04}, "E_PARAM_RANGE"),
        ({"volume_ratio": 0.15}, "E_PARAM_RANGE"),
        ({"voxel_mm": 0.2}, "E_TOO_LARGE"),
        ({"voxel_mm": 14}, "E_PARAM_RANGE"),
        ({"fixtures": []}, "E_PARAM_MISSING"),
        ({"loads": []}, "E_PARAM_MISSING"),
        ({"loads": [{"at": "box.top", "faces": "box.bottom", "force_n": [1, 2, 3]}]}, "E_PARAM_CONFLICT"),
        ({"loads": [{"faces": "box.side[-x]", "force_n": [1, 2, 3]}]}, "E_PARAM_CONFLICT"),
    ],
)
def test_topology_inputs(overrides, code):
    with pytest.raises(CadError) as caught:
        _solve(**overrides)
    assert caught.value.code == code
