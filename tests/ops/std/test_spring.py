"""Check pitch, envelope and free dimensions for round wire springs."""

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
@pytest.mark.parametrize("compression", [0, 4])
def test_guide_and_pocket_screen(kernel, compression):
    params = {
        "wire_d_mm": 1,
        "mean_d_mm": 10,
        "free_length_mm": 18,
        "active_coils": 6,
        "ends": "open",
        "compression_mm": compression,
        "kernel": kernel,
    }
    result = call("std.spring", **params, guide_d_mm=8, pocket_d_mm=11.2, min_radial_gap_mm=0.25)
    assert result.verdict == "fail"
    assert [c.status for c in result.checks] == ["pass", "fail"]
    assert result.data["guide_gap_mm"] == pytest.approx(0.5)
    assert result.data["pocket_gap_mm"] == pytest.approx(0.1)
    assert result.data["active_gap_mm"] == pytest.approx((18 - compression - 7) / 6)
    assert result.models["out"].bbox()[1][0] == pytest.approx(5.5, abs=0.01)
    assert call("std.spring", **params, guide_d_mm=9.4).verdict == "fail"


def test_guide_missing_with_limit():
    with pytest.raises(CadError) as err:
        call("std.spring", wire_d_mm=1, mean_d_mm=10, free_length_mm=18, active_coils=6, min_radial_gap_mm=0.25)
    assert err.value.code == "E_PARAM_MISSING"


def test_decimal_pocket_clearance_at_the_requested_limit():
    result = call(
        "std.spring",
        wire_d_mm=1,
        mean_d_mm=10,
        free_length_mm=18,
        active_coils=6,
        pocket_d_mm=11.2,
        min_radial_gap_mm=0.1,
    )
    assert result.verdict == "warn" and result.checks[0].status == "near"


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
@pytest.mark.parametrize("ends,extra,dead", [("closed_ground", 2, 2), ("closed", 3, 2), ("open", 1, 0)])
def test_geometry(kernel, ends, extra, dead) -> None:
    result = call(
        "std.spring", wire_d_mm=1, mean_d_mm=10, free_length_mm=20, active_coils=4.5, ends=ends, kernel=kernel
    )
    coils = 4.5 + dead
    assert {k: result.data[k] for k in ("solid_length_mm", "pitch_mm", "total_coils")} == pytest.approx(
        {"pitch_mm": (20 - extra) / 4.5, "solid_length_mm": 4.5 + extra, "total_coils": coils}
    )
    m = result.models["out"]
    assert result.data["outer_d_mm"] == 11 and result.data["inner_d_mm"] == 9
    assert result.data["travel_mm"] + result.data["solid_length_mm"] == 20
    assert result.data["active_pitch_mm"] == pytest.approx((20 - extra - (0.002 if dead else 0)) / 4.5)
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


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
@pytest.mark.parametrize("d,D,L,n", [(0.25, 1.5, 2.0625, 2.25), (1, 6, 9, 4.75), (1, 7, 5.51, 3.5)])
def test_small_ground_spring_has_trimmed_bounds(kernel, d, D, L, n):
    args = {"wire_d_mm": d, "mean_d_mm": D, "free_length_mm": L, "active_coils": n, "ends": "closed_ground"}
    spring = call("std.spring", kernel=kernel, **args)
    mesh = spring.models["out"]
    low, high = mesh.bbox()
    assert low[2] == pytest.approx(0, abs=1e-4)
    assert high[2] == pytest.approx(L, abs=1e-4)
    assert spring.data["active_pitch_mm"] > d
    assert spring.data["travel_mm"] == pytest.approx(L - d * (n + 2), abs=1e-9)
    mechanical = call("calc.spring", g_mpa=79300, **args)
    assert spring.data["solid_length_mm"] == pytest.approx(d * (n + 2))
    assert mechanical.data["solid_length_mm"] == pytest.approx(spring.data["solid_length_mm"])


@pytest.mark.parametrize(
    "d,D,n,L", [(1, 1, 1, 5), (1, 10, 0, 20), (1, 10, 10, 12), (1, 10, 10, 8), (1, 10, 10000, 30000)]
)
def test_invalid(d, D, n, L) -> None:
    with pytest.raises(CadError) as err:
        call("std.spring", wire_d_mm=d, mean_d_mm=D, free_length_mm=L, active_coils=n)
    assert err.value.code in ("E_PARAM_RANGE", "E_TOO_LARGE")
