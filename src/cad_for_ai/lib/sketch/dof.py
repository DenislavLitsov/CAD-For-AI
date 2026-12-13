"""Degrees of freedom of a constrained sketch (section 8.3): the rank of the constraint Jacobian J by SVD (tolerance
1e-9 x the largest singular value), dof = unknowns - rank, the motion each named point keeps in the null space,
redundant constraint rows by QR with column pivoting on J^T, and minimal conflicting sets by greedy removal."""

from __future__ import annotations

from collections.abc import Callable, Sequence

import numpy as np

__all__ = ["RANK_RTOL", "minimal_conflict", "null_space", "rank", "redundant_rows"]

RANK_RTOL = 1e-9


def _svd(jac: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(singular values, V^T) of jac (m x n); empty values for m == 0."""
    if jac.size == 0:
        return np.zeros(0), np.zeros((0, jac.shape[1]))
    _u, s, vt = np.linalg.svd(jac, full_matrices=True)
    return s, vt


def rank(jac: np.ndarray) -> int:
    """Numerical rank: singular values above RANK_RTOL x the largest."""
    s, _vt = _svd(jac)
    if s.size == 0 or s[0] == 0:
        return 0
    return int(np.count_nonzero(s > RANK_RTOL * s[0]))


def null_space(jac: np.ndarray) -> np.ndarray:
    """An orthonormal basis of the null space of jac as rows (dof x n)."""
    n = jac.shape[1]
    if jac.size == 0:
        return np.eye(n)
    s, vt = _svd(jac)
    r = int(np.count_nonzero(s > RANK_RTOL * s[0])) if s.size and s[0] > 0 else 0
    return vt[r:]


def redundant_rows(jac: np.ndarray) -> list[int]:
    """Rows of jac that depend linearly on the others: QR with column pivoting on jac^T (rows of equal norm, so the
    first of several dependent rows is kept), the pivots past the rank."""
    m = jac.shape[0]
    if m == 0:
        return []
    from scipy.linalg import qr

    norms = np.linalg.norm(jac, axis=1)
    zero = [i for i in range(m) if norms[i] <= 0.0]
    live = [i for i in range(m) if norms[i] > 0.0]
    if not live:
        return sorted(zero)
    scaled = jac[live] / norms[live][:, None]
    _q, r_mat, piv = qr(scaled.T, mode="economic", pivoting=True)
    diag = np.abs(np.diag(r_mat))
    k = int(np.count_nonzero(diag > RANK_RTOL * diag[0])) if diag.size and diag[0] > 0 else 0
    dependent = [live[int(i)] for i in piv[k:]]
    return sorted(dependent + zero)


def minimal_conflict(
    ids: Sequence[str],
    inconsistent: Callable[[list[str]], bool],
    budget_s: float | None = None,
    clock: Callable[[], float] | None = None,
) -> list[str]:
    """A minimal subset of `ids` that is still inconsistent: drop each id in turn and keep it dropped while the
    rest stays inconsistent (greedy removal; every id left is needed for the conflict). With budget_s, the ids not
    tried when the time is up stay in (the set is still inconsistent, only perhaps not minimal)."""
    import time

    now = clock or time.monotonic
    end = None if budget_s is None else now() + budget_s
    keep = list(ids)
    for cid in list(ids):
        if end is not None and now() > end:
            break
        trial = [c for c in keep if c != cid]
        if trial and inconsistent(trial):
            keep = trial
    return keep
