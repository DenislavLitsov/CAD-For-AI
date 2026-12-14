"""Materials of the voxel FE (section 8.14): elastic matrices from a material profile.

Model mode uses one isotropic matrix. Printed mode uses a transversely different (orthotropic) bead material in
Huber's form: E1 = E along the bead, E2 = e_across_ratio x E across it in the layer, E3 = e_z_ratio x E along z;
nu_ij = nu sqrt(E_i / E_j) and G_ij = sqrt(E_i E_j) / (2 (1 + nu)), which is symmetric, positive definite for
nu < 0.5 and isotropic when the ratios are 1. The matrix is rotated about z to each of the 12 bead-direction bins of
gcode.voxelize (bin b holds bead angles in [15 b, 15 b + 15) deg; its matrix uses the bin centre 15 b + 7.5 deg, so
the angle error is at most 7.5 deg).

Voigt order xx, yy, zz, yz, xz, xy with engineering shear strains (sigma = D eps, gamma = 2 eps_ij).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError

__all__ = [
    "DIR_BINS",
    "FeMaterial",
    "bin_angle_deg",
    "isotropic_d",
    "material_from_profile",
    "orthotropic_d",
    "rotate_d",
    "rotation_z",
]

DIR_BINS = 12  # bead-direction bins of gcode.voxelize: 15 deg each over 0..180 deg
_VOIGT = ((0, 0), (1, 1), (2, 2), (1, 2), (0, 2), (0, 1))


@dataclass(frozen=True)
class FeMaterial:
    """Elastic and strength data of one material profile (MPa)."""

    ref: str
    e_mpa: float
    poisson_ratio: float
    yield_mpa: float
    uts_mpa: float
    e_z_ratio: float = 1.0
    e_across_ratio: float = 1.0
    bond_strength_ratio: float | None = None  # None: no interlayer term (not an FDM material)
    uncertainty_ratio: float = 0.0
    assumed: tuple[str, ...] = ()  # keys filled with defaults (reported as W_ESTIMATE)

    @property
    def bond_mpa(self) -> float | None:
        """Interlayer tensile strength: bond_strength_ratio x uts (None without FDM data)."""
        if self.bond_strength_ratio is None:
            return None
        return self.bond_strength_ratio * self.uts_mpa


def _get(profile: Any, key: str) -> Any:
    try:
        return profile[key]
    except (KeyError, TypeError, CadError):
        return None


def material_from_profile(profile: Any, ref: str = "") -> FeMaterial:
    """FeMaterial of a material Profile (or a mapping of its keys); E and a strength are required.

    poisson_ratio defaults to 0.35 and the yield stress to the tensile strength (W_ESTIMATE by the caller, listed in
    `assumed`); the FDM factors come from the profile's fdm block (1.0 and no interlayer term without it)."""
    data = profile if isinstance(profile, Mapping) else None
    get = (lambda k: _nested(data, k)) if data is not None else (lambda k: _get(profile, k))
    e = get("e_mpa")
    if e is None or not float(e) > 0:
        raise CadError(
            "E_PROFILE_INVALID",
            f"material {ref or '?'} has no e_mpa (Young's modulus) for the FE",
            "pass a material profile with e_mpa, poisson_ratio and yield_mpa (or uts_mpa)",
            param="material",
        )
    assumed: list[str] = []
    nu = get("poisson_ratio")
    if nu is None:
        nu = 0.35
        assumed.append("poisson_ratio")
    nu = float(nu)
    if not -0.99 < nu < 0.499:
        raise CadError(
            "E_PROFILE_INVALID",
            f"material {ref or '?'}: poisson_ratio {nu} is outside (-1, 0.5)",
            "use a Poisson ratio below 0.5",
            param="material",
        )
    yld = get("yield_mpa")
    uts = get("uts_mpa")
    if yld is None and uts is None:
        raise CadError(
            "E_PROFILE_INVALID",
            f"material {ref or '?'} has neither yield_mpa nor uts_mpa",
            "pass a material profile with yield_mpa or uts_mpa",
            param="material",
        )
    if yld is None:
        yld = uts
        assumed.append("yield_mpa")
    if uts is None:
        uts = yld
        assumed.append("uts_mpa")
    ez = get("fdm.e_z_ratio")
    ea = get("fdm.e_across_ratio")
    bond = get("fdm.bond_strength_ratio")
    unc = get("uncertainty_ratio")
    return FeMaterial(
        ref=ref,
        e_mpa=float(e),
        poisson_ratio=nu,
        yield_mpa=float(yld),
        uts_mpa=float(uts),
        e_z_ratio=float(ez) if ez is not None else 1.0,
        e_across_ratio=float(ea) if ea is not None else 1.0,
        bond_strength_ratio=float(bond) if bond is not None else None,
        uncertainty_ratio=float(unc) if unc is not None else 0.0,
        assumed=tuple(assumed),
    )


def _nested(data: Mapping[str, Any], key: str) -> Any:
    cur: Any = data
    for part in key.split("."):
        if not isinstance(cur, Mapping) or part not in cur:
            return None
        cur = cur[part]
    return cur


def isotropic_d(e_mpa: float, nu: float) -> np.ndarray:
    """6 x 6 isotropic elasticity matrix (MPa)."""
    lam = e_mpa * nu / ((1.0 + nu) * (1.0 - 2.0 * nu))
    mu = e_mpa / (2.0 * (1.0 + nu))
    d = np.zeros((6, 6))
    d[:3, :3] = lam
    d[[0, 1, 2], [0, 1, 2]] = lam + 2.0 * mu
    d[[3, 4, 5], [3, 4, 5]] = mu
    return d


def orthotropic_d(e1: float, e2: float, e3: float, nu: float) -> np.ndarray:
    """6 x 6 elasticity matrix of Huber's orthotropic material in its own axes (1 bead, 2 across, 3 z)."""
    e = np.array([e1, e2, e3], dtype=np.float64)
    s = np.zeros((6, 6))
    for i in range(3):
        for j in range(3):
            s[i, j] = 1.0 / e[i] if i == j else -nu / math.sqrt(e[i] * e[j])
    g23 = math.sqrt(e[1] * e[2]) / (2.0 * (1.0 + nu))
    g13 = math.sqrt(e[0] * e[2]) / (2.0 * (1.0 + nu))
    g12 = math.sqrt(e[0] * e[1]) / (2.0 * (1.0 + nu))
    s[3, 3], s[4, 4], s[5, 5] = 1.0 / g23, 1.0 / g13, 1.0 / g12
    d = np.linalg.inv(s)
    return 0.5 * (d + d.T)


def _to_tensor(d: np.ndarray) -> np.ndarray:
    c = np.zeros((3, 3, 3, 3))
    for a, (i, j) in enumerate(_VOIGT):
        for b, (k, m) in enumerate(_VOIGT):
            v = d[a, b]
            c[i, j, k, m] = c[j, i, k, m] = c[i, j, m, k] = c[j, i, m, k] = v
    return c


def _to_voigt(c: np.ndarray) -> np.ndarray:
    d = np.zeros((6, 6))
    for a, (i, j) in enumerate(_VOIGT):
        for b, (k, m) in enumerate(_VOIGT):
            d[a, b] = c[i, j, k, m]
    return d


def rotation_z(angle_deg: float) -> np.ndarray:
    """3 x 3 rotation about z: columns are the material axes (bead, across, z) in model coordinates."""
    t = math.radians(angle_deg)
    c, s = math.cos(t), math.sin(t)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


def rotate_d(d: np.ndarray, q: np.ndarray) -> np.ndarray:
    """The matrix of a material given in axes q (x_model = q @ x_material) expressed in model axes."""
    c = _to_tensor(d)
    cr = np.einsum("ia,jb,kc,ld,abcd->ijkl", q, q, q, q, c, optimize=True)
    out = _to_voigt(cr)
    return 0.5 * (out + out.T)


def bin_angle_deg(b: int) -> float:
    """The bead angle used for direction bin b: its centre, 15 b + 7.5 deg."""
    return (int(b) + 0.5) * 180.0 / DIR_BINS
