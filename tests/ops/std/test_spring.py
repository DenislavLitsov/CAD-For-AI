"""Check pitch, envelope and free dimensions for round wire springs."""

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
@pytest.mark.parametrize("ends,extra,dead", [("closed_ground", 2, 2), ("closed", 3, 2), ("open", 1, 0)])
def test_geometry(kernel, ends, extra, dead) -> None:
    result = call(
        "std.spring", wire_d_mm=1, mean_d_mm=10, free_length_mm=20, active_coils=4.5, ends=ends, kernel=kernel
    )
    coils = 4.5 + dead
    assert result.data == pytest.approx(
        {"pitch_mm": (20 - extra) / 4.5, "solid_length_mm": 4.5 + extra, "total_coils": coils}
    )
    m = result.models["out"]
    low, high = m.bbox()
    assert low == pytest.approx((-5.5, -5.5, 0), abs=0.01)
    assert high == pytest.approx((5.5, 5.5, 20), abs=0.01)
    if kernel == "brep":
        import build123d as bd
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps

        solid = bd.Solid(m.shape)
        assert solid.is_valid
        # Trimming a periodic spline requires adaptive integration.
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(m.shape, props, 1e-8)
        volume = props.Mass()
    else:
        assert len(m.body_manifolds()) == 1
        volume = m.volume_mm3()
    expected = math.pi * 10 * coils * math.pi / 4
    if ends == "closed_ground":
        # Integrate the circular segment below the grinding plane over the first
        # half turn. Integral of the segment area from 0 to wire radius r is 2r^3/3.
        expected -= 2 * math.pi * 10 / 1.001 * (2 * 0.5**3 / 3)
    assert volume == pytest.approx(expected, rel=0.03 if kernel == "mesh" else 0.0005)


@pytest.mark.parametrize(
    "d,D,n,L", [(1, 1, 1, 5), (1, 10, 0, 20), (1, 10, 10, 12), (1, 10, 10, 8), (1, 10, 10000, 30000)]
)
def test_invalid(d, D, n, L) -> None:
    with pytest.raises(CadError) as err:
        call("std.spring", wire_d_mm=d, mean_d_mm=D, free_length_mm=L, active_coils=n)
    assert err.value.code in ("E_PARAM_RANGE", "E_TOO_LARGE")
