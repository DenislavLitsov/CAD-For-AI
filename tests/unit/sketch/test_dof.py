"""Unit tests of lib/sketch/dof.py: rank, null space, redundant rows and minimal conflicting sets."""

from __future__ import annotations

import numpy as np

from cad_for_ai.lib.sketch.dof import minimal_conflict, null_space, rank, redundant_rows


def test_rank_and_null_space() -> None:
    """J = [[1, 0, 0], [0, 1, 0], [1, 1, 0]] has rank 2 (row 3 = row 1 + row 2); its null space is the z axis; an
    empty J (no constraints) leaves every unknown free."""
    jac = np.array([[1.0, 0, 0], [0, 1.0, 0], [1.0, 1.0, 0]])
    assert rank(jac) == 2
    ns = null_space(jac)
    assert ns.shape == (1, 3) and abs(abs(ns[0, 2]) - 1.0) < 1e-12
    assert null_space(np.zeros((0, 4))).shape == (4, 4)
    assert rank(np.zeros((0, 4))) == 0
    assert rank(np.array([[1.0, 0], [0, 1e-12]])) == 1  # below 1e-9 x the largest singular value


def test_redundant_rows() -> None:
    """Pivoted QR on the row-normalised J^T: of three rows where row 3 = row 1 + row 2, exactly one is dependent;
    a zero row is always redundant; independent rows give none."""
    jac = np.array([[1.0, 0, 0], [0, 2.0, 0], [3.0, 3.0, 0], [0, 0, 0]])
    red = redundant_rows(jac)
    assert 3 in red and len(red) == 2
    assert redundant_rows(np.eye(3)) == []


def test_minimal_conflict() -> None:
    """Greedy removal keeps only what the conflict needs: with c1 and c3 contradicting, c0 and c2 go."""
    pairs = {("c1", "c3")}

    def inconsistent(ids: list[str]) -> bool:
        return any(a in ids and b in ids for a, b in pairs)

    assert minimal_conflict(["c0", "c1", "c2", "c3"], inconsistent) == ["c1", "c3"]


def test_minimal_conflict_time_budget() -> None:
    """With a time budget the greedy removal stops when the clock passes it: ids not tried yet stay in, so the set
    returned is still inconsistent though maybe not minimal (a fake clock reading 0, 1, 2, ... s, budget 2.5 s:
    removals of c0 (dropped) and c1 (needed) are tried at 1 and 2 s, then time is up and c2 onwards stay)."""
    ticks = iter(range(100))

    def clock() -> float:
        return float(next(ticks))

    def inconsistent(ids: list[str]) -> bool:
        return "c1" in ids and "c3" in ids  # c1 and c3 contradict each other

    ids = [f"c{k}" for k in range(6)]
    assert minimal_conflict(ids, inconsistent, budget_s=2.5, clock=clock) == ["c1", "c2", "c3", "c4", "c5"]
    assert minimal_conflict(ids, inconsistent) == ["c1", "c3"]
