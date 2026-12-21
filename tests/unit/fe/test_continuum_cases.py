"""Continuum solver examples and independent beam comparisons."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.core.registry import active
from cad_for_ai.ops.fe import continuum
from cad_for_ai.ops.fe import voxel_static as _voxel_static  # noqa: F401 - registers fe.voxel_static
from cad_for_ai.testing import call, fixture_model

CONTRACTS = {
    "fe.tet_static": continuum.tet_static,
    "fe.modal": continuum.modal,
    "fe.thermal": continuum.thermal,
    "fe.buckling": continuum.buckling,
    "fe.positions": continuum.positions,
}


@pytest.mark.parametrize("name", sorted(CONTRACTS))
def test_analytic_case_can_be_replayed(name: str) -> None:
    spec = active().get(name)
    assert spec.stability == "stable"
    (case,) = CONTRACTS[name].__cadforai_acceptance__
    assert case.expect and case.derivation
    assert spec.examples[0].params == case.params


def test_case_values_follow_their_derivations() -> None:
    """The expected numbers: tet_static F L^3/(3 E I) = 2.0 (E 2000); modal 1.875^2/(2 pi) sqrt(E I/(rho A L^4))
    = 417.7 Hz; thermal k A dT / L = 16.7 W (k 167); buckling pi^2 E I / (2 L)^2 = 16278 N (d20, L 500)."""
    e_i = 2000.0 * 10**4 / 12
    assert 10 * 100**3 / (3 * e_i) == pytest.approx(
        continuum.tet_static.__cadforai_acceptance__[0].expect["max_disp_mm"][0]
    )
    f1 = 1.875**2 / (2 * math.pi) * math.sqrt(210e9 * (0.010 * 0.005**3 / 12) / (7850 * 5e-5 * 0.1**4))
    assert f1 == pytest.approx(continuum.modal.__cadforai_acceptance__[0].expect["freqs_hz[0]"][0], rel=1e-3)
    assert 167 * 1e-4 * 100 / 0.1 == pytest.approx(
        continuum.thermal.__cadforai_acceptance__[0].expect["heat_flow_w"][0]
    )
    pcr = math.pi**2 * 210000 * (math.pi * 20**4 / 64) / (2 * 500) ** 2
    assert pcr == pytest.approx(continuum.buckling.__cadforai_acceptance__[0].expect["critical_load_n"][0], rel=1e-4)


def test_tet_static_case_agrees_with_the_voxel_solver() -> None:
    """The fe.tet_static case solved by fe.voxel_static (4 voxels through the thickness) gives 2.0 mm within 3 %."""
    (case,) = continuum.tet_static.__cadforai_acceptance__
    res = call("fe.voxel_static", voxel_mm=2.5, **case.params)
    assert res.data["max_disp_mm"] == pytest.approx(2.0, rel=0.03)


def test_spin_beam_fixture_keeps_the_beam_in_place() -> None:
    """fixture:fe_spin_beam: turning the joint by 90 deg maps the square beam onto itself (same bounding box)."""
    asm, exact = fixture_model("fe_spin_beam")
    assert exact["second_moment_mm4"] == pytest.approx(10**4 / 12)
    beam = asm.part_model("beam")
    for angle in ("0deg", "90deg"):
        m4 = asm.pose({"spin": angle})["beam"]
        (lo, hi) = beam.transform(np.asarray(m4)).bbox()
        assert lo == pytest.approx((0.0, -5.0, 0.0), abs=1e-9) and hi == pytest.approx((100.0, 5.0, 10.0), abs=1e-9)


def test_positions_case_holds_the_part_it_loads() -> None:
    """The fe.positions case holds and loads the beam itself (each pose solves the posed part alone): its pose 0 is
    the cantilever F L^3 / (3 E I) = 2.000 mm (asa E 2000) that fe.voxel_static reproduces within 3 % on the
    assembly's part-qualified refs."""
    (case,) = continuum.positions.__cadforai_acceptance__
    assert all(str(f).startswith("beam/") for f in case.params["fixtures"])
    res = call(
        "fe.voxel_static",
        model=case.params["asm"],
        material=case.params["material"],
        voxel_mm=2.5,
        fixtures=case.params["fixtures"],
        loads=case.params["loads"],
    )
    assert res.data["max_disp_mm"] == pytest.approx(case.expect["rows[0][1]"][0], rel=0.03)
