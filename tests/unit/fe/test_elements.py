"""Unit tests of lib/fe/elements.py: the Wilson incompatible-mode hexahedron on cube voxels."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.lib.fe.assemble import assemble
from cad_for_ai.lib.fe.elements import CORNERS, hex_ops
from cad_for_ai.lib.fe.grid import FeGrid, build_mesh, exposed_quads
from cad_for_ai.lib.fe.materials import isotropic_d
from cad_for_ai.lib.fe.recover import element_stresses, nodal_stresses
from cad_for_ai.lib.fe.solve import solve

E, NU = 2000.0, 0.3


def _block(shape: tuple[int, int, int], v: float = 1.0, occ: np.ndarray | None = None) -> object:
    grid = FeGrid(origin_mm=np.zeros(3), voxel_mm=v, occ=np.ones(shape, dtype=bool) if occ is None else occ)
    return build_mesh(grid)


def test_rigid_body_modes_are_the_null_space() -> None:
    """A free element has exactly 6 zero-energy modes: 3 translations and 3 rotations (K u = 0 to round-off)."""
    ke = hex_ops(isotropic_d(E, NU)).ke
    ev = np.linalg.eigvalsh(ke)
    assert int(np.sum(np.abs(ev) < 1e-9 * ev.max())) == 6
    xyz = CORNERS.astype(float) - 0.5
    for a in range(3):
        u = np.zeros(24)
        u[a::3] = 1.0
        assert np.abs(ke @ u).max() < 1e-10 * ev.max()
        w = np.zeros(3)
        w[a] = 1.0
        rot = np.cross(w, xyz).reshape(-1)
        assert np.abs(ke @ rot).max() < 1e-10 * ev.max()


def test_patch_test_is_exact() -> None:
    """Patch test on an irregular patch (a 4 x 3 x 3 block with a notch): the boundary nodes follow a general linear
    field u = A x + c; solving for the interior nodes reproduces the field to 1e-10 and every element's stress is
    D eps (A) everywhere (eps = sym(A) with engineering shears)."""
    occ = np.ones((4, 3, 3), dtype=bool)
    occ[3, 2, 2] = False
    fem = _block((4, 3, 3), occ=occ)
    ops = hex_ops(isotropic_d(E, NU))
    k = assemble(fem.conn, fem.elem_mat, [ops.ke], fem.n_nodes, 1.0)
    a = np.array([[1e-3, 2e-4, -3e-4], [5e-4, -2e-3, 1e-4], [-4e-4, 3e-4, 1.5e-3]])
    c = np.array([0.01, -0.02, 0.03])
    exact = (fem.node_xyz @ a.T + c).reshape(-1)
    q = exposed_quads(fem)
    boundary = np.unique(q.nodes.reshape(-1))
    fixed = np.zeros(fem.dofs, dtype=bool)
    for i in range(3):
        fixed[3 * boundary + i] = True
    assert (~fixed).sum() > 0  # interior nodes exist
    # u = exact + w with w = 0 on the boundary: K w = -K exact on the free DOFs
    sol = solve(k, -(k @ exact), fixed)
    u = exact + sol.u
    assert np.abs(u - exact).max() <= 1e-10 * np.abs(exact).max()
    cen, cor = element_stresses(fem, [ops], u)
    eps = np.array([a[0, 0], a[1, 1], a[2, 2], a[1, 2] + a[2, 1], a[0, 2] + a[2, 0], a[0, 1] + a[1, 0]])
    sigma = isotropic_d(E, NU) @ eps
    assert np.abs(cen - sigma).max() <= 1e-9 * np.abs(sigma).max()
    assert np.abs(cor - sigma).max() <= 1e-9 * np.abs(sigma).max()


def test_pure_bending_is_exact_with_one_element_through_the_thickness() -> None:
    """A beam 6 x 1 x 1 elements (h = 1 mm, nu = 0) clamped at x = 0 under an end couple from the traction
    sigma_xx = s z' (z' from the mid-plane, s = 6 MPa/mm). Consistent nodal forces of the bilinear end face:
    int N_i s z' dA = +-s / 24 at z' = +-1/2, so M = s I with I = b t^3 / 12 = 1/12 mm4. The exact solution
    u_x = kappa x z', u_z = -kappa x^2 / 2 with kappa = M / (E I) = s / E has linear stresses, which the incompatible
    modes represent exactly: tip deflection -kappa L^2 / 2 (L = 6) to 1e-9 and the top-face nodal stress
    sigma_xx = E kappa / 2 = s / 2."""
    nu = 0.0
    fem = _block((6, 1, 1))
    ops = hex_ops(isotropic_d(E, nu))
    k = assemble(fem.conn, fem.elem_mat, [ops.ke], fem.n_nodes, 1.0)
    x = fem.node_xyz
    fixed = np.zeros(fem.dofs, dtype=bool)
    at0 = np.flatnonzero(x[:, 0] < 1e-12)
    for i in range(3):
        fixed[3 * at0 + i] = True
    s = 6.0
    f = np.zeros(fem.dofs)
    end = np.flatnonzero(np.abs(x[:, 0] - 6.0) < 1e-12)
    for n in end:
        f[3 * n] = s * (x[n, 2] - 0.5) / 12.0
    kappa = s / E
    sol = solve(k, f, fixed)
    assert sol.u[3 * end + 2] == pytest.approx(np.full(len(end), -kappa * 6.0**2 / 2.0), rel=1e-9)
    _, cor = element_stresses(fem, [ops], sol.u)
    nod = nodal_stresses(fem, cor)
    top = np.flatnonzero(np.abs(x[:, 2] - 1.0) < 1e-12)
    assert nod[top, 0] == pytest.approx(np.full(len(top), s / 2.0), rel=1e-9)


def test_stiffness_scales_with_the_voxel_edge() -> None:
    """K(h) = h K(1): a cube of edge h under uniaxial traction shows the strain sigma / E for every h."""
    ops = hex_ops(isotropic_d(E, 0.0))
    for h in (0.5, 2.0):
        fem = _block((1, 1, 1), v=h)
        k = assemble(fem.conn, fem.elem_mat, [ops.ke], fem.n_nodes, h)
        x = fem.node_xyz
        fixed = np.zeros(fem.dofs, dtype=bool)
        fixed[3 * np.flatnonzero(x[:, 0] < 1e-12)] = True  # rollers on x = 0
        fixed[3 * np.flatnonzero(x[:, 1] < 1e-12) + 1] = True
        fixed[3 * np.flatnonzero(x[:, 2] < 1e-12) + 2] = True
        f = np.zeros(fem.dofs)
        f[3 * np.flatnonzero(np.abs(x[:, 0] - h) < 1e-12)] = 10.0 * h * h / 4.0  # 10 MPa
        sol = solve(k, f, fixed)
        assert sol.u[3 * np.flatnonzero(np.abs(x[:, 0] - h) < 1e-12)] == pytest.approx(np.full(4, 10.0 / E * h))
