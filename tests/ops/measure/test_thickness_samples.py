"""The optional point map reproduces the numeric wall result from the source mesh."""

import numpy as np
import pytest

from cad_for_ai import call
from cad_for_ai.core.execute import in_process


@pytest.mark.parametrize("method", ["ray", "sphere", "layer"])
def test_wall_samples_reproduce_the_check(ws, method):
    with in_process():
        result = call(
            "measure.thickness",
            model="fixture:tube",
            method=method,
            samples=2000,
            limit_mm=2.5,
            sample_file=True,
            cache=False,
        )
    direct = result.unwrap()
    values = np.loadtxt(ws.root / result.files["samples"], delimiter=",", skiprows=1, ndmin=2)
    assert np.array_equal(values, direct.raw["samples"])
    assert np.isfinite(values).all() and len(values) > 0 and values.shape[1] == 6
    assert min(values[:, 3]) == pytest.approx(direct.data["min_mm"])
    assert max(values[:, 3]) == pytest.approx(direct.data["max_mm"])
    assert values[values[:, 3] < 2.5, 4].sum() == pytest.approx(direct.data["thin_area_mm2"])
    if method == "ray":
        assert direct.data["min_mm"] == pytest.approx(1.998096443, abs=1e-6)


def test_large_arrays_are_opt_in(ws):
    with in_process():
        default = call("measure.thickness", model="fixture:cube", samples=2000)
        mapped = call("measure.thickness", model="fixture:cube", samples=2000, sample_file=True)
        again = call("measure.thickness", model="fixture:cube", samples=2000, sample_file=True)
    assert "samples" not in default.files
    assert default.data == mapped.data == again.data
    assert (ws.root / again.files["samples"]).is_file()
