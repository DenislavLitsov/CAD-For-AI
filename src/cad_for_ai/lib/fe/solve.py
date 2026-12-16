"""Linear solve of K u = f with fixed DOFs (section 8.14 "Solver").

Fixed DOFs are held at zero by projection: the CG operator is P K P + (I - P) with P zeroing them, so K itself is
never sliced and the reactions are K u at the fixed DOFs. The preconditioner is Jacobi (the inverse diagonal);
iteration stops when the recurrence residual reaches rtol |f| (rtol 1e-8), the true residual being within 1e-6 (on a
slender part round-off floors it near 1e-7: a 100 x 20 x 2 plate on 124k DOFs reached 4e-8 and stalled there), or
after max(5000, 150 n^(1/3)) iterations (that plate took 2810).
Small systems (<= DIRECT_MAX_DOFS free DOFs) use a sparse LU factorisation instead, which is exact to round-off (the
patch test). Memory is estimated before assembly: about 1 KB per DOF (the CSR matrix of a voxel mesh has up to 81
entries per row).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError

__all__ = [
    "BYTES_PER_DOF",
    "DIRECT_MAX_DOFS",
    "Equilibrium",
    "Solution",
    "check_size",
    "equilibrium",
    "max_iterations",
    "memory_mb",
    "reactions",
    "solve",
]

BYTES_PER_DOF = 1024
DIRECT_MAX_DOFS = 6000
RTOL = 1e-8
ACCEPT_RTOL = 1e-6  # the true residual a converged recurrence must reach (round-off floor of slender parts)


@dataclass(frozen=True)
class Solution:
    """Displacements (3 n_nodes), iterations (0 for the direct solve), convergence and the final relative residual."""

    u: np.ndarray
    iterations: int
    converged: bool
    residual_rel: float
    method: str


@dataclass(frozen=True)
class Equilibrium:
    """Nodal force resultants in N and moments about the grid centre in N mm."""

    origin: np.ndarray
    applied: np.ndarray
    reaction: np.ndarray
    applied_moment: np.ndarray
    reaction_moment: np.ndarray
    force_scale: float
    span: float
    force_error: float
    moment_error: float

    @property
    def worst(self) -> float:
        if not (np.isfinite(self.force_error) and np.isfinite(self.moment_error)):
            return float("inf")
        return max(self.force_error, self.moment_error)


def equilibrium(
    node_xyz: np.ndarray,
    f: np.ndarray,
    reactions: np.ndarray,
    *,
    frame: tuple[np.ndarray, float] | None = None,
) -> Equilibrium:
    """Check translation and rotation without dividing by the resultant of an opposing load pair."""
    from cad_for_ai.lib.fe.boundaries import grid_frame

    origin, length = grid_frame(node_xyz) if frame is None else frame

    def resultant(vector: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
        # Work only on loaded or constrained nodes, including loads on held DOFs.
        rows = vector.reshape(-1, 3)
        mask = np.any(rows != 0, axis=1)
        values = rows[mask]
        moments = np.cross(node_xyz[mask] - origin, values)
        return values.sum(axis=0), moments.sum(axis=0), float(np.linalg.norm(values, axis=1).sum())

    force, moment, scale = resultant(f)
    reaction, reaction_moment, _ = resultant(reactions)
    if not (scale > 0 and length > 0):
        raise CadError("E_FE_EQUILIBRIUM", "No equilibrium reference scale.", "Check the loads and grid size.")
    return Equilibrium(
        origin,
        force,
        reaction,
        moment,
        reaction_moment,
        scale,
        length,
        float(np.linalg.norm(force + reaction)) / scale,
        float(np.linalg.norm(moment + reaction_moment)) / scale / length,
    )


def memory_mb(dofs: int) -> float:
    """Estimated memory of the solve in MB (about 1 KB per DOF)."""
    return dofs * BYTES_PER_DOF / 1e6


def check_size(
    dofs: int, max_dofs: int, voxel_mm: float, retry_voxel_mm: float, *, estimated: bool = False, slack: float = 1.0
) -> None:
    """E_TOO_LARGE above slack x the DOF cap (slack > 1 for a rough estimate), naming the cap itself, the memory
    estimate, the remedies and a voxel that fits (the caller computes it from the DOF estimate, aiming at 90 % of
    the cap)."""
    if dofs > float(slack) * int(max_dofs):
        about = "about " if estimated else ""
        raise CadError(
            "E_TOO_LARGE",
            f"{about}{dofs} DOFs at voxel_mm {voxel_mm:g} exceed max_dofs {int(max_dofs)} "
            f"(about {memory_mb(dofs):.0f} MB)",
            "use a coarser voxel_mm (or raise max_dofs if memory allows: about 1 KB per DOF)",
            param="voxel_mm",
            retry={"voxel_mm": float(retry_voxel_mm)},
        )


def max_iterations(n_dofs: int) -> int:
    """The CG iteration cap: max(5000, 150 n^(1/3))."""
    return max(5000, int(150 * float(n_dofs) ** (1.0 / 3.0)))


def solve(
    k: Any,
    f: np.ndarray,
    fixed: np.ndarray,
    *,
    rtol: float = RTOL,
    max_iter: int | None = None,
    direct_max_dofs: int = DIRECT_MAX_DOFS,
    progress: Callable[[float, str], None] | None = None,
    x0: np.ndarray | None = None,
) -> Solution:
    """Solve K u = f with u[fixed] = 0 (fixed: bool mask over the DOFs)."""
    n = k.shape[0]
    fixed = np.asarray(fixed, dtype=bool)
    free = ~fixed
    f = np.asarray(f, dtype=np.float64).copy()
    f[fixed] = 0.0
    n_free = int(free.sum())
    if n_free == 0:
        return Solution(np.zeros(n), 0, True, 0.0, "none")
    if n_free <= direct_max_dofs:
        from scipy.sparse.linalg import splu

        idx = np.flatnonzero(free)
        kff = k[idx][:, idx].tocsc()
        u = np.zeros(n)
        u[idx] = splu(kff).solve(f[idx])
        r = f[idx] - kff @ u[idx]
        fn = float(np.linalg.norm(f[idx])) or 1.0
        return Solution(u, 0, True, float(np.linalg.norm(r)) / fn, "direct")
    return _pcg(k, f, free, rtol=rtol, max_iter=max_iter, progress=progress, x0=x0)


def _pcg(
    k: Any,
    f: np.ndarray,
    free: np.ndarray,
    *,
    rtol: float,
    max_iter: int | None,
    progress: Callable[[float, str], None] | None,
    x0: np.ndarray | None,
) -> Solution:
    """Plain Jacobi-preconditioned CG on the recurrence residual (replacing it by b - K x every few iterations
    breaks the Krylov recurrence: on a slender plate the residual then stalls and grows). Converged when the
    recurrence reaches rtol and the true residual is within ACCEPT_RTOL (round-off floors the true residual of
    slender parts near 1e-7 whatever the iterations)."""
    n = k.shape[0]
    mask = free.astype(np.float64)
    diag = k.diagonal()
    with np.errstate(divide="ignore"):
        minv = np.where(free & (diag > 0), 1.0 / np.where(diag > 0, diag, 1.0), 0.0)
    b = f * mask
    bnorm = float(np.linalg.norm(b))
    if bnorm == 0.0:
        return Solution(np.zeros(n), 0, True, 0.0, "pcg")
    x = np.zeros(n) if x0 is None else np.asarray(x0, dtype=np.float64) * mask
    r = b - (k @ x) * mask if x0 is not None else b.copy()
    z = minv * r
    p = z.copy()
    rz = float(r @ z)
    limit = max_iter if max_iter is not None else max_iterations(n)
    tol = rtol * bnorm
    it = 0
    rn = float(np.linalg.norm(r))
    while it < limit:
        if rn <= tol:
            break
        q = (k @ p) * mask
        pq = float(p @ q)
        if pq <= 0.0:
            break
        alpha = rz / pq
        x += alpha * p
        r -= alpha * q
        it += 1
        if progress is not None and it % 50 == 0:
            progress(min(0.85, 0.3 + 0.55 * it / limit), f"cg {it}")
        rn = float(np.linalg.norm(r))
        z = minv * r
        rz_new = float(r @ z)
        p = z + (rz_new / rz) * p if rz != 0 else z
        rz = rz_new
    res = float(np.linalg.norm(b - (k @ x) * mask)) / bnorm
    return Solution(x, it, rn <= tol and res <= max(ACCEPT_RTOL, rtol), res, "pcg")


def reactions(k: Any, u: np.ndarray, f: np.ndarray, fixed: np.ndarray) -> np.ndarray:
    """Reaction forces at the fixed DOFs: (K u - f) there, zero elsewhere (3 n_nodes)."""
    out = np.asarray(k @ u, dtype=np.float64) - np.asarray(f, dtype=np.float64)
    out[~np.asarray(fixed, dtype=bool)] = 0.0
    return out
