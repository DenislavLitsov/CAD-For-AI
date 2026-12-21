"""Isoparametric ten-node tetrahedral elements in N, mm, MPa and seconds.

Quadratic interpolation uses corner functions L_i (2 L_i - 1) and edge
functions 4 L_i L_j. A symmetric four-point rule integrates the stiffness
of every straight-sided element exactly. Curved Jacobians are evaluated at
each quadrature point. The consistent mass uses a reference-element Gram
matrix and the integrated volume of each cell.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.fe.tetra import EDGES, Tetrahedra

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx

_U = (5 - math.sqrt(5)) / 20
QUADRATURE = np.full((4, 4), _U) + np.eye(4) * (1 - 4 * _U)
_CHUNK = 384


def _basis(bary: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Shape functions and gradients in reference coordinates at an array of points."""
    linear = np.vstack([-np.ones(3), np.eye(3)])
    i, j = EDGES.T
    shape = np.column_stack([bary * (2 * bary - 1), 4 * bary[:, i] * bary[:, j]])
    corner = (4 * bary - 1)[:, :, None] * linear
    side = 4 * (bary[:, i, None] * linear[j] + bary[:, j, None] * linear[i])
    return shape, np.concatenate([corner, side], axis=1)


def _mass_gram() -> np.ndarray:
    """Integrate products of basis functions on a unit-volume tetrahedron."""
    x, w = np.polynomial.legendre.leggauss(4)
    a, b, c = (v.ravel() for v in np.meshgrid(*[(x + 1) / 2] * 3, indexing="ij"))
    wt = np.einsum("i,j,k->ijk", w, w, w).ravel() * 0.75 * (1 - a) ** 2 * (1 - b)
    l = np.column_stack([a, (1 - a) * b, (1 - a) * (1 - b) * c, (1 - a) * (1 - b) * (1 - c)])
    shape, _ = _basis(l)
    return (shape.T * wt) @ shape


def _blocks(ctx: Ctx, grid: Tetrahedra):
    _, ref = _basis(QUADRATURE)
    for start in range(0, len(grid.cells), _CHUNK):
        ctx.check_cancel()
        block = slice(start, start + _CHUNK)
        xyz = grid.xyz[grid.cells[block]]
        # Subtract a cell-local origin before forming derivatives to avoid
        # cancellation on models located far from the assembly origin.
        jac = (xyz - xyz[:, :1]).transpose(0, 2, 1)[:, None] @ ref
        det = np.linalg.det(jac)
        if not np.all(np.isfinite(det)) or np.any(det * det[:, :1] <= 0):
            raise CadError(
                "E_GEOM_OP_FAILED",
                "an element has a singular or inverted Jacobian",
                "decrease size_mm to resolve the boundary or simplify the model",
            )
        grad = ref @ np.linalg.inv(jac)
        yield block, grad, np.abs(det) / 24


def _strain(grad: np.ndarray) -> np.ndarray:
    """Engineering strain order xx, yy, zz, yz, xz, xy."""
    b = np.zeros((*grad.shape[:2], 6, 30))
    for k in range(3):
        b[:, :, k, k::3] = grad[:, :, :, k]
    for k, (i, j) in enumerate(((1, 2), (0, 2), (0, 1)), 3):
        b[:, :, k, i::3] = grad[:, :, :, j]
        b[:, :, k, j::3] = grad[:, :, :, i]
    return b


def displacement_ids(grid: Tetrahedra) -> np.ndarray:
    return (grid.cells[:, :, None] * 3 + np.arange(3)).reshape(len(grid.cells), 30)


def _scatter(indices: np.ndarray, values: np.ndarray, n: int) -> Any:
    from scipy.sparse import coo_matrix

    ids = indices.astype(np.int32)
    rows = np.broadcast_to(ids[:, :, None], values.shape).ravel()
    cols = np.broadcast_to(ids[:, None, :], values.shape).ravel()
    matrix = coo_matrix((values.ravel(), (rows, cols)), shape=(n, n)).tocsr()
    matrix.eliminate_zeros()
    return (matrix + matrix.T) * 0.5


def stiffness(ctx: Ctx, grid: Tetrahedra, elasticity: np.ndarray | None = None) -> tuple[Any, np.ndarray]:
    """Elasticity in N/mm, or scalar conductivity for unit conductivity in W/(mm K)."""
    dofs = 3 if elasticity is not None else 1
    blocks = np.empty((len(grid.cells), 10 * dofs, 10 * dofs))
    volumes = np.empty(len(grid.cells))
    for block, grad, weight in _blocks(ctx, grid):
        if elasticity is not None:
            b = _strain(grad)
            local = b.transpose(0, 1, 3, 2) @ (elasticity @ b)
        else:
            local = grad @ grad.transpose(0, 1, 3, 2)
        blocks[block] = np.sum(local * weight[:, :, None, None], axis=1)
        volumes[block] = weight.sum(axis=1)
    ids = displacement_ids(grid) if elasticity is not None else grid.cells
    return _scatter(ids, blocks, dofs * len(grid.xyz)), volumes


def mass(grid: Tetrahedra, volumes: np.ndarray, density: float) -> Any:
    from scipy.sparse import kron

    # 1 g/cm³ = 1e-9 N s²/mm⁴.
    elements = volumes[:, None, None] * (density * 1e-9) * _mass_gram()
    scalar = _scatter(grid.cells, elements, len(grid.xyz))
    return kron(scalar, np.eye(3), format="csr")


def stresses(ctx: Ctx, grid: Tetrahedra, elasticity: np.ndarray, u: np.ndarray) -> np.ndarray:
    fields = np.empty((len(grid.cells), 4, 6))
    ids = displacement_ids(grid)
    for block, grad, _ in _blocks(ctx, grid):
        fields[block] = (elasticity @ (_strain(grad) @ u[ids[block]][:, None, :, None]))[:, :, :, 0]
    return fields


def geometric(ctx: Ctx, grid: Tetrahedra, stress: np.ndarray) -> Any:
    """Initial-stress stiffness. Compression gives negative geometric stiffness."""
    from scipy.sparse import kron

    blocks = np.empty((len(grid.cells), 10, 10))
    for block, grad, weight in _blocks(ctx, grid):
        sigma = stress[block][:, :, [[0, 5, 4], [5, 1, 3], [4, 3, 2]]]
        blocks[block] = np.sum((grad @ sigma @ grad.transpose(0, 1, 3, 2)) * weight[:, :, None, None], axis=1)
    scalar = _scatter(grid.cells, blocks, len(grid.xyz))
    return kron(scalar, np.eye(3), format="csr")


def boundary_weights(grid: Tetrahedra, selected: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Integrate six face functions against dA and outward n dA. Includes midside loads."""
    bary = (np.ones((3, 3)) + np.eye(3) * 3) / 6
    lin = np.array([[-1, -1], [1, 0], [0, 1]])
    i, j = np.array([[0, 1], [1, 2], [2, 0]]).T
    shape = np.column_stack([bary * (2 * bary - 1), 4 * bary[:, i] * bary[:, j]])
    grad = np.concatenate(
        [(4 * bary - 1)[:, :, None] * lin, 4 * (bary[:, i, None] * lin[j] + bary[:, j, None] * lin[i])], axis=1
    )
    p = grid.xyz[grid.faces[selected]]
    axes = (p - p[:, :1]).transpose(0, 2, 1)[:, None] @ grad
    cross = np.cross(axes[:, :, :, 0], axes[:, :, :, 1]) / 6
    sense = np.sign(np.einsum("eqi,ei->eq", cross, grid.normal[selected]))
    if np.any(sense * sense[:, :1] <= 0):
        raise CadError("E_GEOM_OP_FAILED", "folded element face", "reduce size_mm near the loaded face")
    scalar = np.linalg.norm(cross, axis=2) @ shape
    vector = np.einsum("eqi,eq,qk->eki", cross, sense, shape)
    return scalar, vector
