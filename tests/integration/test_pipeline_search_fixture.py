"""Integration (after the merge): design.search and design.sweep drive real ops of other packages (mesh.primitive,
model.transform, measure.clearance; sections 8.5 and 8.10) through the pipeline engine and the core pool."""

from __future__ import annotations

import json
from typing import Any

import pytest

from cad_for_ai.testing import call

pytestmark = pytest.mark.integration

# Two 10 mm cubes centred on the origin; the second moves by 10 mm + clearance_mm along x, so the gap between them
# is exactly clearance_mm (the cubes' facing sides are parallel planes).
_GAP = json.dumps(
    {
        "cadforai": 1,
        "name": "gapfit",
        "vars": {"clearance_mm": 0.5},
        "steps": {
            "a": {"op": "mesh.primitive", "with": {"shape": "box", "size_mm": [10, 10, 10]}},
            "b": {"op": "mesh.primitive", "with": {"shape": "box", "size_mm": [10, 10, 10]}},
            "moved": {
                "op": "model.transform",
                "with": {"model": "$b", "translate_mm": ["=10 + vars.clearance_mm", 0, 0]},
            },
            "fit": {"op": "measure.clearance", "with": {"a": "$a", "b": "$moved"}},
        },
    }
)


def test_search_smallest_clearance_on_real_ops(ws: Any) -> None:
    """min_gap_mm = clearance_mm exactly, so min_gap >= 0.35 holds from 0.35 on: bisection over [0.1, 1.0] to
    tol 0.01 takes 2 + ceil(log2(0.9 / 0.01)) = 9 <= 12 runs and ends in [0.35, 0.36]."""
    res = call(
        "design.search",
        pipeline=_GAP,
        var="clearance_mm",
        range=(0.1, 1.0),
        constraint="min_gap_mm >= 0.35mm",
        tol=0.01,
    )
    assert res.data["converged"] is True
    assert 0.35 - 1e-6 <= res.data["best"] <= 0.36 + 1e-6
    assert len(res.data["evaluations"]["rows"]) <= 12


def test_sweep_gap_table_on_real_ops(ws: Any) -> None:
    """A sweep over clearance_mm in {0.2, 0.4} reads fit.min_gap_mm = 0.2 and 0.4 (the moved distance)."""
    res = call("design.sweep", pipeline=_GAP, grid={"clearance_mm": [0.2, 0.4]}, metrics=["fit.min_gap_mm"])
    rows = res.data["rows"]["rows"]
    assert [r[0] for r in rows] == [0.2, 0.4]
    assert rows[0][1] == pytest.approx(0.2, abs=1e-6) and rows[1][1] == pytest.approx(0.4, abs=1e-6)
