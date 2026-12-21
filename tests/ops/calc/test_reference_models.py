"""Independent field equations, force balances and limiting cases for the mechanical calculators."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope


@pytest.mark.parametrize(
    ("op", "params"),
    [
        ("calc.gear_pair", {"teeth_1": 20, "teeth_2": 30, "module_mm": 1e-205, "width_mm": 1e-225, "torque_nmm": 1000}),
        ("calc.bolt", {"size": "M6", "torque_nmm": 1e308, "k_factor": 1e-20}),
        (
            "calc.snap_fit",
            {"length_mm": 1e-210, "thickness_mm": 1, "width_mm": 10, "strain_limit_pct": 5, "e_mpa": 2000},
        ),
        (
            "calc.plate",
            {"case": "ss_rect_uniform", "a_mm": 1e180, "b_mm": 1e180, "t_mm": 2, "pressure_mpa": 0.01, "e_mpa": 70000},
        ),
    ],
)
def test_extreme_inputs_return_range_errors(op, params):
    result = envelope(op, **params)
    assert not result["ok"] and result["error"]["code"] == "E_PARAM_RANGE"
    assert result["error"]["fix"]


@pytest.mark.parametrize("aspect", [1.0, 1.1, 1.5, 2.4, 2.5, 3.75, 5.2])
@pytest.mark.parametrize("nu", [-0.5, 0, 0.3, 0.49])
def test_supported_rectangle_against_navier(aspect, nu):
    # Independent double sine expansion of the uniform load on [0,a] x [0,b].
    # Evaluate displacement and second derivatives at the centre, with 201
    # odd modes per direction. The implementation uses a single Lévy series.
    a, b, t, q, e = 100.0, 100.0 * aspect, 2.0, 0.01, 70000.0
    d = e * t**3 / (12 * (1 - nu**2))
    n = np.arange(1, 402, 2)
    kx = (n[:, None] * math.pi / a) ** 2
    ky = (n[None, :] * math.pi / b) ** 2
    sine = np.sin(n * math.pi / 2)
    force = 16 * q / (math.pi**2 * np.outer(n, n))
    contributions = force * np.outer(sine, sine) / (d * (kx + ky) ** 2)
    deflection = np.sum(contributions)
    stress = 6 * d * np.sum((kx + nu * ky) * contributions) / t**2
    for x, y, p in [(a, b, q), (b, a, -q)]:
        result = call(
            "calc.plate", case="ss_rect_uniform", a_mm=x, b_mm=y, t_mm=t, pressure_mpa=p, e_mpa=e, poisson_ratio=nu
        )
        assert result.data["solution"] == "levy"
        assert result.data["max_deflection_mm"] == pytest.approx(deflection, abs=1e-9)
        assert result.data["max_stress_mpa"] == pytest.approx(stress, abs=5e-6)


@pytest.mark.parametrize("simple", [False, True])
@pytest.mark.parametrize("nu", [-0.99, -0.5, -1 / 3, 0, 0.3, 0.49])
def test_circular_stress_from_edge_conditions(simple, nu):
    # Solve w = Ar^4 + Br^2 + C. Enforce w(R)=0 and zero radial
    # moment or zero slope. Both moments vary linearly with r^2.
    r, t, q, e = 65, 2.5, 0.015, 110000
    d = e * t**3 / (12 * (1 - nu**2))
    a = q / (64 * d)
    b = -a * r**2 * (12 + 4 * nu) / (2 + 2 * nu) if simple else -2 * a * r**2
    c = -a * r**4 - b * r**2
    moments = []
    for radius in (0, r):
        radial = 12 * a * radius**2 + 2 * b
        hoop = 4 * a * radius**2 + 2 * b
        moments.extend((d * (radial + nu * hoop), d * (hoop + nu * radial)))
    peak = max(abs(m) for m in moments) * 6 / t**2
    result = call(
        "calc.plate",
        case="ss_circ_uniform" if simple else "fixed_circ_uniform",
        a_mm=r,
        t_mm=t,
        pressure_mpa=q,
        e_mpa=e,
        poisson_ratio=nu,
    )
    assert result.data["solution"] == "kirchhoff"
    assert result.data["max_deflection_mm"] == pytest.approx(c, rel=1e-10)
    assert result.data["max_stress_mpa"] == pytest.approx(peak, rel=1e-10)


def test_plate_strip_limit_solver_selection_and_warning():
    options = {"a_mm": 100, "b_mm": 1e6, "t_mm": 2, "pressure_mpa": 0.01, "e_mpa": 70000}
    plate = call("calc.plate", case="ss_rect_uniform", **options)
    # Unit-width strip with flexural rigidity E*t^3/(12*(1-nu^2)).
    d = 70000 * 2**3 / (12 * (1 - 0.3**2))
    assert plate.data["max_deflection_mm"] == pytest.approx(5 * 0.01 * 100**4 / (384 * d))
    assert plate.data["max_stress_mpa"] == pytest.approx(6 * 0.01 * 100**2 / (8 * 2**2))
    fixed = call("calc.plate", case="fixed_rect_uniform", **options)
    assert fixed.data["solution"] == "roark"
    assert fixed.data["max_deflection_mm"] == pytest.approx(0.01 * 100**4 / (384 * d), rel=0.002)
    assert fixed.data["max_stress_mpa"] == pytest.approx(6 * 0.01 * 100**2 / (12 * 2**2), rel=0.002)
    for case, solver in [("fixed_rect_uniform", "levy"), ("ss_circ_uniform", "levy"), ("fixed_circ_uniform", "table")]:
        with pytest.raises(CadError) as error:
            call("calc.plate", case=case, solver=solver, **options)
        assert error.value.param == "solver"
    for overrides in ({"pressure_mpa": 1}, {"t_mm": 15}, {"poisson_ratio": -0.6}):
        reply = envelope("calc.plate", case="ss_rect_uniform", **(options | overrides))
        assert any(w["code"] == "W_ESTIMATE" for w in reply["warn"])


@pytest.mark.parametrize("diameter,pitch,proof", [(6, 1, 580), (6, 0.75, 580), (16, 2, 580), (18, 2.5, 600)])
def test_bolt_at_proof_limit(diameter, pitch, proof):
    height = pitch * math.sqrt(3) / 2
    pitch_d = diameter - 3 * height / 4
    root_d = diameter - 17 * height / 12
    area = math.pi * ((pitch_d + root_d) / 4) ** 2
    limit = proof * area
    # Distribute a known total between initial preload and added tension.
    for factor in (0.125, 0.25, 0.31):
        for error in (-0.01, 0.01):
            params = {"size": f"M{diameter}", "pitch_mm": pitch, "k_factor": factor, "load_n": limit / 4 + error}
            response = call("calc.bolt", preload_n=0.75 * limit, **params)
            data = response.data
            assert data["proof_load_n"] == pytest.approx(limit)
            assert data["proof_margin_n"] == pytest.approx(-error, abs=1e-8)
            assert data["proof_stress_mpa"] == proof
            assert data["axial_stress_mpa"] == pytest.approx(proof + error / area)
            assert response.verdict == ("fail" if error > 0 else "pass")
            torque = factor * 0.75 * limit * diameter
            back = call("calc.bolt", torque_nmm=torque, **params)
            assert back.data["preload_n"] == pytest.approx(0.75 * limit)
            assert back.verdict == response.verdict


@pytest.mark.parametrize("teeth", [(12, 14), (17, 75), (20, 30), (38, 100), (401, 600)])
@pytest.mark.parametrize("angle", [14.5, 20, 25, 30])
def test_base_pitch_and_contact_path(teeth, angle):
    # Each gear contributes the tangent from the base circle to the outer
    # circle. Remove the centre distance projected onto the line of action.
    m = 1.25
    a = math.radians(angle)
    r1, r2 = [m * z / 2 for z in teeth]
    tangent = sum(math.sqrt((r + m) ** 2 - (r * math.cos(a)) ** 2) for r in (r1, r2))
    travel = tangent - (r1 + r2) * math.sin(a)
    expected = travel / (math.pi * m * math.cos(a))
    for z1, z2 in (teeth, teeth[::-1]):
        data = call("calc.gear_pair", module_mm=m, teeth_1=z1, teeth_2=z2, pressure_deg=angle, width_mm=10).data
        assert data["contact_ratio"] == pytest.approx(expected, rel=1e-11)
        assert data["undercut_risk"] == (min(teeth) < 2 / math.sin(a) ** 2)
        assert data["gear_stresses_mpa"] is None and data["tangential_force_n"] is None


def test_stresses_follow_the_gear_order_and_load_sign():
    for teeth, torque, y in [((20, 30), 1000, [0.322, 0.359]), ((30, 20), -1500, [0.359, 0.322])]:
        data = call(
            "calc.gear_pair", module_mm=2, teeth_1=teeth[0], teeth_2=teeth[1], width_mm=10, torque_nmm=torque
        ).data
        assert data["tangential_force_n"] == pytest.approx(50)
        assert data["gear_stresses_mpa"] == pytest.approx([50 / (20 * k) for k in y])
        assert data["lewis_stress_mpa"] == max(data["gear_stresses_mpa"])
    # The ideal threshold is exactly 8 teeth at 30 degrees.
    for teeth, expected in [(7, True), (8, False), (9, False)]:
        data = call("calc.gear_pair", module_mm=2, teeth_1=teeth, teeth_2=20, width_mm=10, pressure_deg=30).data
        assert data["undercut_risk"] is expected
    for angle, expected in [(30 - 1e-8, True), (30 + 1e-8, False)]:
        data = call("calc.gear_pair", module_mm=2, teeth_1=8, teeth_2=20, width_mm=10, pressure_deg=angle).data
        assert data["undercut_risk"] is expected


@pytest.mark.parametrize("mu", [0, 0.1, 0.3, 0.7])
def test_snap_ramp_against_force_balance(mu):
    params = {
        "length_mm": 20,
        "width_mm": 5,
        "thickness_mm": 2,
        "e_mpa": 2400,
        "strain_limit_pct": 2,
        "deflection_mm": 1.34,
        "friction_ratio": mu,
    }
    normal = 2400 * 0.01 * (5 * 2**2 / 6) / 20
    lock = 90 - math.degrees(math.atan(mu))
    for angle in [0, 20, lock - 0.001, lock, min(90, lock + 0.001)]:
        result = call("calc.snap_fit", angle_deg=angle, return_angle_deg=angle, **params)
        row = result.data
        assert row["entry_locked"] == row["release_locked"] == (angle >= lock)
        assert row["remaining_deflection_mm"] == pytest.approx(1.34)
        assert row["deflection_force_n"] == pytest.approx(normal)
        if angle >= lock:
            assert row["mating_force_n"] is None and row["separation_force_n"] is None
            assert result.verdict == "fail"
        else:
            assert row["mating_force_n"] == pytest.approx(normal * math.tan(math.radians(angle) + math.atan(mu)))
            assert result.verdict == "pass"
    outside = envelope("calc.snap_fit", **(params | {"deflection_mm": 20}))
    assert any(item["code"] == "W_ESTIMATE" for item in outside["warn"])
    assert outside["verdict"] == "fail"
    thick = envelope("calc.snap_fit", **(params | {"thickness_mm": 20, "deflection_mm": 0.001}))
    assert thick["ok"] and thick["verdict"] == "incomplete"
