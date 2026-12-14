"""A saved assembly with a part-local wall intent can be checked after reload."""

import pytest

from cad_for_ai.testing import envelope

pytestmark = pytest.mark.integration


def test_lifted_wall_intent() -> None:
    lid = envelope(
        "model.intent", model="fixture:cube", kind="min_wall", targets=["cube.top"], params={"min_mm": 1.0}, id="wall"
    )
    assert lid["ok"], lid
    asm = envelope("asm.create", parts={"lid": lid["models"]["out"], "body": "fixture:box"})
    assert asm["ok"], asm
    result = envelope("check.intent", model=asm["models"]["out"], detail="full")
    assert result["ok"], result
    table = result["data"]["intents"]
    (row,) = [dict(zip(table["cols"], r)) for r in table["rows"]]
    assert row["intent"] == "wall" and row["status"] == "pass", row
