"""Vectorised assembly of the global stiffness matrix (section 8.14 "Solver").

Every element of material m adds h x Ke[m] (24 x 24, lib/fe/elements.py) to the rows and columns of its 8 nodes.
The node-pair pattern is found once (np.unique of the 64 node pairs of every element). For one local pair (a, b)
every element hits a different node pair (the node at corner a fixes the element), so each of the 64 local pairs
adds its 3 x 3 blocks with one fancy-indexed in-place add into a block-sparse matrix (BSR, 3 x 3 blocks), converted
to CSR at the end. No Python loop runs over elements.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np

__all__ = ["assemble", "element_matvec"]


def assemble(conn: np.ndarray, elem_mat: np.ndarray, kes: Sequence[np.ndarray], n_nodes: int, h: float) -> Any:
    """Global stiffness (scipy.sparse CSR, 3 n_nodes square) of elements `conn` (n_el, 8) with material index
    `elem_mat` into `kes` (unit-cube matrices) and voxel edge h (mm): K = sum_e h Ke[m(e)]."""
    from scipy.sparse import bsr_matrix

    conn = np.asarray(conn, dtype=np.int64)
    n = int(n_nodes)
    mats = np.asarray(elem_mat, dtype=np.int64)
    kes_arr = np.stack([np.asarray(k, dtype=np.float64) * float(h) for k in kes])  # (n_mat, 24, 24)
    # blocks[m, a, b] = 3 x 3 block of local corners a, b
    blocks = np.ascontiguousarray(kes_arr.reshape(len(kes_arr), 8, 3, 8, 3).transpose(0, 1, 3, 2, 4))
    keys = (conn[:, :, None] * n + conn[:, None, :]).reshape(len(conn), 64)
    pattern, inv = np.unique(keys, return_inverse=True)
    inv = inv.reshape(len(conn), 64)
    del keys
    data = np.zeros((len(pattern), 3, 3))
    single = len(kes_arr) == 1
    for a in range(8):
        for b in range(8):
            pos = inv[:, 8 * a + b]
            if single:
                data[pos] += blocks[0, a, b]
            else:
                data[pos] += blocks[mats, a, b]
    rows = pattern // n
    cols = pattern % n
    indptr = np.zeros(n + 1, dtype=np.int64)
    np.cumsum(np.bincount(rows, minlength=n), out=indptr[1:])
    out = bsr_matrix((data, cols, indptr), shape=(3 * n, 3 * n)).tocsr()
    out.sort_indices()
    return out


def element_matvec(conn: np.ndarray, elem_mat: np.ndarray, kes: Sequence[np.ndarray], h: float, x: np.ndarray) -> Any:
    """K @ x element by element (an independent check of the assembly): sum_e h Ke[m(e)] x_e at the nodes."""
    conn = np.asarray(conn, dtype=np.int64)
    dofs = (3 * conn[:, :, None] + np.arange(3)[None, None, :]).reshape(len(conn), 24)
    xe = np.asarray(x, dtype=np.float64)[dofs]
    ye = np.zeros_like(xe)
    for m, ke in enumerate(kes):
        sel = np.asarray(elem_mat) == m
        if sel.any():
            ye[sel] = xe[sel] @ (np.asarray(ke) * float(h)).T
    return np.bincount(dofs.reshape(-1), weights=ye.reshape(-1), minlength=len(x))
