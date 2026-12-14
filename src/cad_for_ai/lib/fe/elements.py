"""8-node hexahedra with Wilson's incompatible modes for cube voxels (section 8.14).

Standard trilinear hexahedra lock in bending (a cantilever with 2 elements through the thickness is 13 % too stiff);
the three incompatible modes 1 - xi^2, 1 - eta^2, 1 - zeta^2 per displacement component restore the linear stress
of pure bending. The 9 internal unknowns are condensed out: K = Kuu - Kua Kaa^-1 Kau. On a cube the Jacobian is
constant, so the element passes the patch test exactly, and 2 x 2 x 2 Gauss points integrate every product exactly.

All voxels are equal cubes, so one 24 x 24 matrix per material serves every element: K(h) = h K(1). Strains at a
point are E(p) u_e with E(p) = Bu(p) - Ba(p) Kaa^-1 Kau (the condensed modes recovered); stresses D E(p) u_e / h.

Local corner c (0..7) sits at grid offset (c & 1, c >> 1 & 1, c >> 2 & 1); element DOF 3 c + i is component i of
corner c. Voigt order xx, yy, zz, yz, xz, xy with engineering shear strains.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

__all__ = ["CORNERS", "HexOps", "b_matrices", "hex_ops"]

CORNERS = np.array([[c & 1, (c >> 1) & 1, (c >> 2) & 1] for c in range(8)], dtype=np.int64)
_SIGN = 2.0 * CORNERS - 1.0  # natural coordinates of the corners
_GAUSS = 1.0 / np.sqrt(3.0)


@dataclass(frozen=True)
class HexOps:
    """Element operators of one material for a unit cube (scale by the voxel edge h).

    ke: 24 x 24 condensed stiffness (multiply by h); strain_centroid: 6 x 24 (divide by h); strain_corners: 8 x 6 x 24
    (divide by h); d: the 6 x 6 elasticity matrix."""

    d: np.ndarray
    ke: np.ndarray
    strain_centroid: np.ndarray
    strain_corners: np.ndarray


def b_matrices(xi: float, eta: float, zeta: float) -> tuple[np.ndarray, np.ndarray]:
    """(Bu 6 x 24, Ba 6 x 9) of the unit cube at natural point (xi, eta, zeta); d(xi)/dx = 2."""
    sx, sy, sz = _SIGN[:, 0], _SIGN[:, 1], _SIGN[:, 2]
    # dN/dxi etc. of N_c = (1 + sx xi)(1 + sy eta)(1 + sz zeta) / 8, times dxi/dx = 2 for a unit cube
    dx = 2.0 * sx * (1 + sy * eta) * (1 + sz * zeta) / 8.0
    dy = 2.0 * sy * (1 + sx * xi) * (1 + sz * zeta) / 8.0
    dz = 2.0 * sz * (1 + sx * xi) * (1 + sy * eta) / 8.0
    bu = np.zeros((6, 24))
    bu[0, 0::3] = dx
    bu[1, 1::3] = dy
    bu[2, 2::3] = dz
    bu[3, 1::3] = dz
    bu[3, 2::3] = dy
    bu[4, 0::3] = dz
    bu[4, 2::3] = dx
    bu[5, 0::3] = dy
    bu[5, 1::3] = dx
    # incompatible modes P1 = 1 - xi^2, P2 = 1 - eta^2, P3 = 1 - zeta^2; unknown 3 k + i: mode k, component i
    g = np.zeros((3, 3))  # g[k, j] = dP_k / dx_j
    g[0, 0] = 2.0 * (-2.0 * xi)
    g[1, 1] = 2.0 * (-2.0 * eta)
    g[2, 2] = 2.0 * (-2.0 * zeta)
    ba = np.zeros((6, 9))
    for k in range(3):
        gx, gy, gz = g[k]
        c = 3 * k
        ba[0, c + 0] = gx
        ba[1, c + 1] = gy
        ba[2, c + 2] = gz
        ba[3, c + 1] = gz
        ba[3, c + 2] = gy
        ba[4, c + 0] = gz
        ba[4, c + 2] = gx
        ba[5, c + 0] = gy
        ba[5, c + 1] = gx
    return bu, ba


def hex_ops(d: np.ndarray) -> HexOps:
    """Condensed Wilson element of a unit cube for the elasticity matrix d (exact 2 x 2 x 2 Gauss integration)."""
    d = np.asarray(d, dtype=np.float64)
    kuu = np.zeros((24, 24))
    kua = np.zeros((24, 9))
    kaa = np.zeros((9, 9))
    w = 1.0 / 8.0  # det J of the unit cube (h / 2)^3 with weights 1
    for xi in (-_GAUSS, _GAUSS):
        for eta in (-_GAUSS, _GAUSS):
            for zeta in (-_GAUSS, _GAUSS):
                bu, ba = b_matrices(xi, eta, zeta)
                dbu = d @ bu
                kuu += bu.T @ dbu * w
                kua += dbu.T @ ba * w
                kaa += ba.T @ (d @ ba) * w
    kaa_inv_kau = np.linalg.solve(kaa, kua.T)  # 9 x 24
    ke = kuu - kua @ kaa_inv_kau
    ke = 0.5 * (ke + ke.T)
    bu0, _ = b_matrices(0.0, 0.0, 0.0)
    corners = np.zeros((8, 6, 24))
    for c in range(8):
        bu, ba = b_matrices(*_SIGN[c])
        corners[c] = bu - ba @ kaa_inv_kau
    return HexOps(d=d, ke=ke, strain_centroid=bu0, strain_corners=corners)
