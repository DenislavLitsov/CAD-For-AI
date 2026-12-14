"""Integration (after the merge): the other packages' callers of WP-measure-b's ops, written against their
documented signatures: check.intent compiles min_wall, min_radius, symmetry and draft intents to measure.thickness,
measure.curvature, measure.symmetry and measure.draft, and check.cnc reads the holes table of measure.features."""

from __future__ import annotations

from typing import Any

import pytest

from cad_for_ai.testing import envelope

pytestmark = pytest.mark.integration


def _ok(env: dict[str, Any]) -> dict[str, Any]:
    assert env["ok"], env.get("error")
    return env


def _rows(env: dict[str, Any], key: str) -> list[dict[str, Any]]:
    table = env["data"][key]
    return [dict(zip(table["cols"], r)) for r in table["rows"]]


def test_intents_compile_to_measure_b_ops(ws: Any) -> None:
    """The mesh tube 20/16 with a min_wall intent (1.5 mm: the 72-gon wall is 1.998, pass), a min_radius intent on
    its bore (concave radius 8 >= 5, pass) and a symmetry intent about its mid-height plane z = 10 (pass); the
    10 x 20 x 30 box with a draft intent on its +x side (0 deg < 1, fail). Each row names the op that evaluated it."""
    ref = "fixture:tube"
    for kind, targets, params in (
        ("min_wall", ["all"], {"min_mm": 1.5}),
        ("min_radius", ["tube.inner"], {"min_mm": 5.0}),
        ("symmetry", ["all"], {"plane": "plane:z=10", "tol_mm": 0.01}),
    ):
        ref = _ok(envelope("model.intent", model=ref, kind=kind, targets=targets, params=params))["models"]["out"]
    env = _ok(envelope("check.intent", model=ref, detail="full"))
    rows = {r["op"]: r for r in _rows(env, "intents")}
    assert {"measure.thickness", "measure.curvature", "measure.symmetry"} <= set(rows)
    assert all(rows[op]["status"] == "pass" for op in ("measure.thickness", "measure.curvature", "measure.symmetry"))
    box = _ok(
        envelope("model.intent", model="fixture:box", kind="draft", targets=["box.side[+x]"], params={"min_deg": 1.0})
    )["models"]["out"]
    drafted = _ok(envelope("check.intent", model=box, detail="full"))
    (row,) = _rows(drafted, "intents")
    assert row["op"] == "measure.draft" and row["status"] == "fail"


def test_check_cnc_reads_feature_holes(ws: Any) -> None:
    """check.cnc on the plate with four d5 holes 5 deep: measure.features supplies the holes, none deeper than
    10 x d, so deep_holes is 0 (null would mean measure.features was missing)."""
    env = _ok(envelope("check.cnc", model="fixture:plate_holes", detail="full"))
    assert env["data"]["deep_holes"] == 0
