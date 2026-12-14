"""Bearing envelope dimensions and catalogue properties."""

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
def test_608(kernel: str) -> None:
    result = call("std.bearing", kernel=kernel, feature="wheel")
    model = result.models["out"]
    assert result.data == {"d_mm": 8, "outer_d_mm": 22, "width_mm": 7, "cr_n": 3320, "c0r_n": 1380, "mass_g": 11}
    assert {"wheel.outer", "wheel.face", "wheel.bore"} == {str(n).split("~")[0] for n in model.names.names()}
    assert np.asarray(model.bbox()) == pytest.approx(np.array([[-11, -11, 0], [11, 11, 7]]), abs=1e-5)
    if kernel == "mesh":
        volume = model.volume_mm3()
    else:
        import build123d as bd

        volume = bd.Solid(model.shape).volume
    assert volume == pytest.approx(math.pi * (11**2 - 4**2) * 7, rel=0.002)


def test_unknown_bearing() -> None:
    with pytest.raises(CadError) as err:
        call("std.bearing", designation="unknown", kernel="mesh")
    assert err.value.code == "E_PARAM_RANGE" and "608" in err.value.allowed
    assert err.value.param == "designation" and "608" in err.value.fix
