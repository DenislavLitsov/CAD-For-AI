"""Quadratic tetrahedron partition of unity, affine fields and reference mass integration."""

import numpy as np
import pytest

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.lib.fe import quadratic as fem
from cad_for_ai.lib.fe.materials import isotropic_d
from cad_for_ai.lib.fe.tetra import generate


def test_partition_and_mass():
    basis, grad = fem._basis(fem.QUADRATURE)
    assert np.allclose(basis.sum(axis=1), 1)
    assert np.allclose(grad.sum(axis=1), 0)
    gram = fem._mass_gram()
    assert gram.sum() == pytest.approx(1)
    assert np.allclose(gram, gram.T) and np.linalg.eigvalsh(gram).min() > 0
    assert np.allclose(gram.sum(axis=1), [-0.05] * 4 + [0.2] * 6)


def test_constant_strain_patch():
    ctx = Ctx(op="fe.tet_static")
    grid = generate(ctx, "fixture:cube", 4.0)
    d = isotropic_d(2000, 0.3)
    k, vol = fem.stiffness(ctx, grid, d)
    assert vol.sum() == pytest.approx(1000)
    assert np.allclose((k - k.T).data, 0)
    u = grid.xyz * np.array([0.001, -0.0003, -0.0003])
    s = fem.stresses(ctx, grid, d, u.ravel())
    assert np.allclose(s, [2, 0, 0, 0, 0, 0], atol=1e-8)
    assert u.ravel() @ k @ u.ravel() == pytest.approx(2)
    for axis in np.eye(3):
        rigid = np.cross(grid.xyz, axis) + axis
        assert np.linalg.norm(k @ rigid.ravel()) < 1e-8


def test_integrate_faces():
    ctx = Ctx(op="fe.thermal")
    grid = generate(ctx, "fixture:box:kernel=mesh", 5.0)
    faces = grid.select(ctx, "box.top")
    weights, vectors = fem.boundary_weights(grid, faces)
    assert weights.sum() == pytest.approx(200)
    assert np.allclose(weights[:, :3], 0, atol=1e-10)
    assert vectors.sum(axis=(0, 1)) == pytest.approx([0, 0, 200])
    _, all_normals = fem.boundary_weights(grid, np.arange(len(grid.faces)))
    assert np.allclose(all_normals.sum(axis=(0, 1)), 0, atol=1e-9)
