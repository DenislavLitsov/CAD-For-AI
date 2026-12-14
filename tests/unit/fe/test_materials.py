"""Unit tests of lib/fe/materials.py: isotropic and Huber orthotropic matrices, rotation to bead bins, profiles."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.fe.materials import (
    bin_angle_deg,
    isotropic_d,
    material_from_profile,
    orthotropic_d,
    rotate_d,
    rotation_z,
)


def test_isotropic_uniaxial_compliance() -> None:
    """Uniaxial stress s along x: eps_xx = s / E, eps_yy = eps_zz = -nu s / E (inverse of D)."""
    e, nu = 3500.0, 0.36
    s = np.linalg.inv(isotropic_d(e, nu))
    assert s[0, 0] == pytest.approx(1 / e)
    assert s[1, 0] == pytest.approx(-nu / e)
    assert s[5, 5] == pytest.approx(2 * (1 + nu) / e)


def test_orthotropic_with_unit_ratios_is_isotropic() -> None:
    """Huber's form with E1 = E2 = E3 reduces to the isotropic matrix."""
    assert orthotropic_d(2000, 2000, 2000, 0.3) == pytest.approx(isotropic_d(2000, 0.3), rel=1e-12)


def test_huber_moduli_along_the_axes() -> None:
    """The compliance of Huber's material: 1/E_i on the diagonal, -nu / sqrt(E_i E_j) off it,
    shear 2 (1 + nu) / sqrt(E_i E_j)."""
    e1, e2, e3, nu = 3500.0, 3150.0, 2625.0, 0.36
    s = np.linalg.inv(orthotropic_d(e1, e2, e3, nu))
    assert [1 / s[i, i] for i in range(3)] == pytest.approx([e1, e2, e3])
    assert s[0, 2] == pytest.approx(-nu / math.sqrt(e1 * e3))
    assert 1 / s[5, 5] == pytest.approx(math.sqrt(e1 * e2) / (2 * (1 + nu)))


def test_rotation_by_90_deg_swaps_along_and_across() -> None:
    """Beads turned 90 deg about z: the modulus along x becomes E2 and along y E1; z is unchanged."""
    d = orthotropic_d(3500.0, 3150.0, 2625.0, 0.36)
    s = np.linalg.inv(rotate_d(d, rotation_z(90.0)))
    assert 1 / s[0, 0] == pytest.approx(3150.0)
    assert 1 / s[1, 1] == pytest.approx(3500.0)
    assert 1 / s[2, 2] == pytest.approx(2625.0)


def test_off_axis_modulus_follows_the_transformation_formula() -> None:
    """1/E_x(t) = c^4/E1 + s^4/E2 + (1/G12 - 2 nu12/E1) s^2 c^2 for beads at angle t (classical laminate rule)."""
    e1, e2, e3, nu = 3500.0, 3150.0, 2625.0, 0.36
    d = orthotropic_d(e1, e2, e3, nu)
    t = math.radians(30.0)
    c, s_ = math.cos(t), math.sin(t)
    g12 = math.sqrt(e1 * e2) / (2 * (1 + nu))
    nu12 = nu * math.sqrt(e1 / e2)
    inv_ex = c**4 / e1 + s_**4 / e2 + (1 / g12 - 2 * nu12 / e1) * s_**2 * c**2
    s = np.linalg.inv(rotate_d(d, rotation_z(30.0)))
    assert s[0, 0] == pytest.approx(inv_ex, rel=1e-12)


def test_isotropic_matrix_is_rotation_invariant() -> None:
    """Any rotation leaves an isotropic matrix unchanged."""
    d = isotropic_d(2000, 0.3)
    assert rotate_d(d, rotation_z(37.0)) == pytest.approx(d, abs=1e-9)


def test_bin_centres() -> None:
    """Bin b of gcode.voxelize covers [15 b, 15 b + 15) deg: its centre is 15 b + 7.5."""
    assert [bin_angle_deg(b) for b in (0, 6, 11)] == [7.5, 97.5, 172.5]


def test_material_from_a_profile_mapping() -> None:
    """Keys of a material profile (dotted fdm keys included); missing poisson_ratio and yield are assumed."""
    m = material_from_profile(
        {"e_mpa": 3500, "uts_mpa": 60, "fdm": {"e_z_ratio": 0.75, "e_across_ratio": 0.9, "bond_strength_ratio": 0.5}},
        ref="material:x",
    )
    assert m.e_z_ratio == 0.75 and m.e_across_ratio == 0.9 and m.bond_mpa == pytest.approx(30.0)
    assert m.yield_mpa == 60.0 and set(m.assumed) == {"poisson_ratio", "yield_mpa"}
    steel = material_from_profile({"e_mpa": 210000, "poisson_ratio": 0.3, "yield_mpa": 250})
    assert steel.bond_mpa is None and steel.e_z_ratio == 1.0


def test_material_without_modulus_is_invalid() -> None:
    """No e_mpa: E_PROFILE_INVALID naming the parameter."""
    with pytest.raises(CadError) as info:
        material_from_profile({"density_g_cm3": 1.0, "yield_mpa": 10}, ref="material:foam")
    assert info.value.code == "E_PROFILE_INVALID" and info.value.param == "material"
