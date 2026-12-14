"""The chamfer belongs to the top outside edge."""

import math

import pytest

from cad_for_ai.testing import call


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
def test_washer(kernel: str) -> None:
    plain = call("std.washer", kernel=kernel)
    beveled = call("std.washer", kernel=kernel, standard="ISO7090")
    assert plain.data == beveled.data == {"d1_mm": 6.4, "d2_mm": 12, "h_mm": 1.6}
    volumes = []
    for result in (plain, beveled):
        model = result.models["out"]
        if kernel == "mesh":
            volumes.append(model.volume_mm3())
        else:
            import build123d as bd

            volumes.append(bd.Solid(model.shape).volume)
    assert volumes[0] == pytest.approx(math.pi * (6**2 - 3.2**2) * 1.6, rel=0.002)
    assert 0 < volumes[1] < volumes[0]
