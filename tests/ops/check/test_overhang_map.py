"""Reconstruct the projected area of steep regions independently from the CSV."""

import math

import numpy as np
import pytest

from cad_for_ai import call
from cad_for_ai.core.execute import in_process


@pytest.mark.parametrize(
    ("fixture", "projected"),
    [
        ("fixture:chamfer_block:angle_deg=40,segments=64", 32 * math.sin(2 * math.pi / 64) * 75),
        ("fixture:sphere:r_mm=10", 50 * math.pi),
        ("fixture:chamfer_block:angle_deg=45,segments=12", 0),
        ("fixture:cube", 0),
    ],
)
def test_overhang_csv_reproduces_total(ws, fixture, projected):
    with in_process():
        result = call("check.fdm", model=fixture, overhang_file=True, cache=False)
    data = result.unwrap().data
    path = ws.root / result.files["overhang"]
    assert path.read_text().splitlines()[0] == "layer,z_mm,ax_mm,ay_mm,bx_mm,by_mm,cx_mm,cy_mm"
    assert data["overhang_mm2"] == pytest.approx(projected, rel=0.02)
    if not projected:
        assert len(path.read_text().splitlines()) == 1 and result.unwrap().raw["overhang"].shape == (0, 8)
        return
    rows = np.loadtxt(path, delimiter=",", skiprows=1, ndmin=2)
    assert np.array_equal(rows, result.unwrap().raw["overhang"])
    assert len(rows) > 0 and np.isfinite(rows).all()
    assert min(rows[:, 0]) >= 1 and max(rows[:, 0]) <= data["layers"]
    xy = rows[:, 2:].reshape(-1, 3, 2)
    x, y = xy[:, :, 0], xy[:, :, 1]
    signed = np.sum(x * np.roll(y, -1, axis=1) - np.roll(x, -1, axis=1) * y, axis=1) / 2
    assert np.abs(signed).sum() == pytest.approx(data["overhang_mm2"], abs=1e-6)
    if "chamfer" in fixture:
        # Keep the hole in the annular projection. No triangle may cap the middle.
        assert np.min(np.linalg.norm(xy.mean(axis=1), axis=1)) > 4.9


def test_overhang_map_is_opt_in(ws):
    with in_process():
        a = call("check.fdm", model="fixture:sphere")
        b = call("check.fdm", model="fixture:sphere", overhang_file=True)
    assert a.ok and b.ok and a.data == b.data and a.verdict == b.verdict
    assert "overhang" not in a.files
