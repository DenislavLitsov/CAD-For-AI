"""Unit tests of lib/fe/assemble.py and lib/fe/solve.py: the assembled matrix against an element-by-element product,
symmetry, direct versus CG solves, reactions and the DOF cap."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.fe.assemble import assemble, element_matvec
from cad_for_ai.lib.fe.elements import hex_ops
from cad_for_ai.lib.fe.grid import FeGrid, build_mesh
from cad_for_ai.lib.fe.materials import orthotropic_d, rotate_d, rotation_z
from cad_for_ai.lib.fe.solve import check_size, max_iterations, memory_mb, reactions, solve


def _cantilever(shape: tuple[int, int, int], mats: int = 1) -> tuple[object, list[np.ndarray], object]:
    occ = np.ones(shape, dtype=bool)
    mat = np.zeros(shape, dtype=np.uint8)
    if mats > 1:
        mat[..., 1::2] = 1
    fem = build_mesh(FeGrid(origin_mm=np.zeros(3), voxel_mm=1.0, occ=occ, mat=mat))
    base = orthotropic_d(3500.0, 3150.0, 2625.0, 0.36)
    kes = [hex_ops(rotate_d(base, rotation_z(7.5 + 90.0 * m))).ke for m in range(mats)]
    k = assemble(fem.conn, fem.elem_mat, kes, fem.n_nodes, 1.0)
    return fem, kes, k


def test_assembly_matches_the_element_by_element_product() -> None:
    """K x from the CSR matrix equals sum_e h Ke x_e (two materials), and K is symmetric."""
    fem, kes, k = _cantilever((6, 3, 4), mats=2)
    x = np.random.default_rng(1).normal(size=fem.dofs)
    ref = element_matvec(fem.conn, fem.elem_mat, kes, 1.0, x)
    assert k @ x == pytest.approx(ref, rel=1e-12, abs=1e-9)
    assert abs(k - k.T).max() <= 1e-9 * abs(k).max()


def _fixed_end(fem: object) -> tuple[np.ndarray, np.ndarray]:
    x = fem.node_xyz  # type: ignore[attr-defined]
    fixed = np.zeros(fem.dofs, dtype=bool)  # type: ignore[attr-defined]
    at0 = np.flatnonzero(x[:, 0] < 1e-12)
    for i in range(3):
        fixed[3 * at0 + i] = True
    f = np.zeros(fem.dofs)  # type: ignore[attr-defined]
    end = np.flatnonzero(np.abs(x[:, 0] - x[:, 0].max()) < 1e-12)
    f[3 * end + 2] = -1.0 / len(end)
    return fixed, f


def test_cg_agrees_with_the_direct_solve() -> None:
    """Jacobi-preconditioned CG (rtol 1e-8) and sparse LU give the same displacements within 1e-6 relative."""
    fem, _, k = _cantilever((24, 4, 4))
    fixed, f = _fixed_end(fem)
    direct = solve(k, f, fixed)
    cg = solve(k, f, fixed, direct_max_dofs=0)
    assert direct.method == "direct" and cg.method == "pcg" and cg.converged and cg.iterations > 0
    scale = np.abs(direct.u).max()
    assert np.abs(cg.u - direct.u).max() <= 1e-6 * scale


def test_reactions_balance_the_load() -> None:
    """Sum of reactions + sum of loads = 0 in every direction (to the solve's tolerance)."""
    fem, _, k = _cantilever((24, 4, 4))
    fixed, f = _fixed_end(fem)
    sol = solve(k, f, fixed, direct_max_dofs=0)
    r = reactions(k, sol.u, f, fixed)
    total = r.reshape(-1, 3).sum(axis=0) + f.reshape(-1, 3).sum(axis=0)
    assert np.linalg.norm(total) <= 1e-6 * np.linalg.norm(f.reshape(-1, 3).sum(axis=0))
    assert np.all(r[~fixed] == 0)


def test_unconverged_cg_reports_it() -> None:
    """With max_iter 3 CG stops early and says so (the op turns this into E_FE_NOT_CONVERGED)."""
    fem, _, k = _cantilever((24, 4, 4))
    fixed, f = _fixed_end(fem)
    sol = solve(k, f, fixed, direct_max_dofs=0, max_iter=3)
    assert not sol.converged and sol.iterations == 3 and sol.residual_rel > 1e-8


def test_dof_cap_and_memory_estimate() -> None:
    """About 1 KB per DOF; above max_dofs E_TOO_LARGE naming the real cap (not a multiple of it) with the retry
    voxel the caller computed from the DOF estimate."""
    assert memory_mb(1_000_000) == pytest.approx(1024.0)
    check_size(1000, 1000, 0.5, 0.6)
    with pytest.raises(CadError) as info:
        check_size(8000, 1000, 0.5, 1.07)
    assert info.value.code == "E_TOO_LARGE" and info.value.param == "voxel_mm"
    assert "exceed max_dofs 1000 " in info.value.msg and "crop" not in info.value.fix
    assert info.value.retry == {"voxel_mm": 1.07}


def test_cg_iteration_cap_grows_with_the_system() -> None:
    """The cap is max(5000, 150 n^(1/3)): 5000 up to 37k DOFs, 150 x 100 = 15000 at 1e6 DOFs."""
    assert max_iterations(36663) == 5000 and max_iterations(1_000_000) == pytest.approx(15000, abs=1)
