"""Audit where fixtures and loads act on the solved voxel grid."""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.fe.loads import Target


def validate_snaps(targets: Sequence[Target], param: str, limit: float) -> float | None:
    """Reject unintended load arms and constraints before assembling the stiffness matrix."""
    largest = None
    for i, t in enumerate(targets):
        if t.snap_mm is None:
            continue
        if not math.isfinite(t.snap_mm) or t.snap_mm > limit + 1e-12:
            raise CadError(
                "E_REF_NOT_FOUND",
                f"{param}[{i}] ({t.ref}): surface node is {t.snap_mm:.8g} mm away, snap limit {limit:.8g} mm",
                "Check the coordinate frame and units. Select a face or a point on the part, or refine voxel_mm.",
                param=param,
            )
        largest = t.snap_mm if largest is None else max(largest, t.snap_mm)
    return largest


def grid_frame(coords: np.ndarray) -> tuple[np.ndarray, float]:
    """Common moment origin for the solve and the per-source resultants."""
    low = coords.min(axis=0)
    span = coords.max(axis=0) - low
    return low + span / 2, float(span.max())


def _resultant(positions: np.ndarray, forces: np.ndarray, origin: np.ndarray) -> tuple[list[float], list[float]]:
    moment = np.cross(positions - origin, forces).sum(axis=0)
    return forces.sum(axis=0).tolist(), moment.tolist()


def _location(t: Target, coords: np.ndarray) -> list[float] | None:
    return coords[t.nodes[0]].tolist() if t.snap_mm is not None and len(t.nodes) == 1 else None


def applied_row(
    index: int, ref: str, t: Target, coords: np.ndarray, f: np.ndarray, origin: np.ndarray, held: float | None
) -> list:
    """Include components on constrained nodes. They are taken directly by the supports."""
    force, moment = _resultant(coords[t.nodes], f.reshape(-1, 3)[t.nodes], origin)
    return [index, ref, len(t.nodes), force, moment, held, t.snap_mm, _location(t, coords)]


def load_table(rows: list[list]) -> dict:
    return {
        "cols": ["index", "ref", "nodes", "force_n", "moment_nmm", "held_ratio", "snap_mm", "node_mm"],
        "rows": rows,
    }


def supports(
    targets: Sequence[tuple[Target, str]],
    refs: Sequence[str],
    coords: np.ndarray,
    reactions: np.ndarray,
    origin: np.ndarray,
) -> tuple[dict, int]:
    """Count each constrained displacement component once.

    Intersecting fixtures may both constrain one component of the same node.
    Its total reaction is known but its division between fixtures is not.
    Keep such components in a single explicit shared row. Other directions
    at the same node are independent and can still be attributed.
    """
    owner = np.full((len(coords), 3), -1, dtype=np.int32)
    for i, (t, dofs) in enumerate(targets):
        for ch in dofs:
            axis = "xyz".index(ch)
            seen = owner[t.nodes, axis]
            owner[t.nodes, axis] = np.where(seen == -1, i, -2)
    forces = reactions.reshape(-1, 3)
    rows = []
    for i, ((t, dofs), ref) in enumerate(zip(targets, refs, strict=True)):
        local = owner[t.nodes]
        mask = local == i
        axes = ["xyz".index(ch) for ch in dofs]
        shared = int((local[:, axes] == -2).sum())
        force, moment = _resultant(coords[t.nodes], np.where(mask, forces[t.nodes], 0.0), origin)
        rows.append([i, ref, dofs, int(mask.sum()), shared, force, moment, t.snap_mm, _location(t, coords)])
    ambiguous = owner == -2
    count = int(ambiguous.sum())
    if count:
        nodes = np.flatnonzero(ambiguous.any(axis=1))
        force, moment = _resultant(coords[nodes], np.where(ambiguous[nodes], forces[nodes], 0.0), origin)
        axes = "".join(ch for i, ch in enumerate("xyz") if ambiguous[:, i].any())
        rows.append([None, None, axes, count, 0, force, moment, None, None])
    return {
        "cols": ["index", "ref", "dofs", "counted_dofs", "shared_dofs", "force_n", "moment_nmm", "snap_mm", "node_mm"],
        "rows": rows,
    }, count
