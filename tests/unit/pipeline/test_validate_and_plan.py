"""Unit tests of whole-file validation (pipeline/validate) and planning (pipeline/plan)."""

from __future__ import annotations

from typing import Any

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.pipeline.plan import combinations, expand, select
from cad_for_ai.pipeline.validate import build_pipeline
from cad_for_ai.testing import stub_op


def _doc(steps: dict[str, Any], **top: Any) -> dict[str, Any]:
    return {"cadforai": 1, "name": "p", "steps": steps, **top}


def test_every_problem_in_one_error() -> None:
    """Schema, id, reserved id, unknown op, unknown $ref, unknown var, broken expression, bad needs and an unknown
    step option are all listed in one E_PIPELINE_INVALID."""
    steps = {
        "base-plate": {"op": "x.vtest.ok"},
        "vars": {"op": "x.vtest.ok"},
        "a": {"op": "x.vtest.nope"},
        "b": {"op": "x.vtest.ok", "with": {"x": "$zzz.data.v", "y": "$vars.missing"}},
        "c": {"op": "x.vtest.ok", "with": {"z": "=1 +"}, "needs": ["ghost"]},
        "d": {"op": "x.vtest.ok", "colour": "red"},
    }
    with stub_op("x.vtest.ok", returns={"v": 1}), pytest.raises(CadError) as info:
        build_pipeline(_doc(steps, vars={"t_mm": 1}))
    msg = info.value.msg
    assert info.value.code == "E_PIPELINE_INVALID"
    for part in (
        "'base-plate' must match",
        "'vars' is reserved",
        "x.vtest.nope",
        "$zzz.data.v: no step 'zzz'",
        "$vars.missing: no var 'missing'",
        "syntax error",
        "steps.c.needs: no step 'ghost'",
        "steps.d.colour: unknown key",
    ):
        assert part in msg, part


def test_dependencies_and_cycles() -> None:
    """Dependencies come from $ refs, expression names (also in when and assert) and needs; a cycle alone is
    E_PIPELINE_CYCLE naming the loop."""
    steps = {
        "a": {"op": "x.vtest.ok"},
        "b": {"op": "x.vtest.ok", "with": {"x": "$a.data.v"}},
        "c": {"op": "x.vtest.ok", "with": {"y": "=steps.b.data.v * 2"}, "when": "steps.a.data.v > 0"},
        "d": {"op": "x.vtest.ok", "needs": ["c"], "assert": ["v <= steps.a.data.v"]},
        "e": {"op": "x.vtest.ok", "with": {"old": "$baseline.a.data.v"}},
    }
    with stub_op("x.vtest.ok", returns={"v": 1}):
        p = build_pipeline(_doc(steps))
        assert {k: sorted(s.deps) for k, s in p.steps.items()} == {
            "a": [],
            "b": ["a"],
            "c": ["a", "b"],
            "d": ["a", "c"],
            "e": ["a"],
        }
        assert p.order() == ["a", "b", "c", "e", "d"] or p.order()[:3] == ["a", "b", "c"]
        with pytest.raises(CadError) as info:
            build_pipeline(_doc({"a": {"op": "x.vtest.ok", "needs": ["b"]}, "b": {"op": "x.vtest.ok", "needs": ["a"]}}))
    assert info.value.code == "E_PIPELINE_CYCLE" and "a -> b -> a" in info.value.msg


def test_literal_params_checked_against_the_op() -> None:
    """Literal params are coerced against the op's signature (here model.tag): an unknown param and a missing
    required one are problems; params given by $ refs are not missing."""
    with pytest.raises(CadError) as info:
        build_pipeline(_doc({"t": {"op": "model.tag", "with": {"model": "fixture:cube", "nam": "x", "select": "all"}}}))
    assert "unknown param 'nam'" in info.value.msg and "missing required param 'name'" in info.value.msg
    with stub_op("x.vtest.ok", returns={"v": 1}):
        p = build_pipeline(
            _doc(
                {
                    "src": {"op": "x.vtest.ok"},
                    "t": {"op": "model.tag", "with": {"model": "$src", "name": "lid", "select": "faces(normal=+z)"}},
                }
            )
        )
    assert p.steps["t"].deps == {"src"}


def test_matrix_and_foreach_expansion() -> None:
    """matrix {r: [1, 2], t: [6, 8]} -> 4 combinations in row-major order (t fastest); foreach [a, b] -> s[0], s[1];
    node ids s[i]@k; dependencies stay within a combination and take every item of a foreach step."""
    assert combinations({"r": [1, 2], "t": [6, 8]}) == [
        {"r": 1, "t": 6},
        {"r": 1, "t": 8},
        {"r": 2, "t": 6},
        {"r": 2, "t": 8},
    ]
    assert combinations(None) == [{}]
    steps = {
        "s": {"op": "x.vtest.ok", "foreach": {"f": [1, 2]}, "with": {"x": "=item.f"}},
        "u": {"op": "x.vtest.ok", "with": {"all": "$s"}},
    }
    with stub_op("x.vtest.ok", returns={"v": 1}):
        p = build_pipeline(_doc(steps, vars={"r": 0}, matrix={"r": [1, 2]}))
    nodes = {n.id: n for n in expand(p, p.vars)}
    assert sorted(nodes) == ["s[0]@0", "s[0]@1", "s[1]@0", "s[1]@1", "u@0", "u@1"]
    assert nodes["u@1"].deps == ["s[0]@1", "s[1]@1"]
    assert nodes["s[1]@1"].item == {"f": 2} and nodes["s[1]@1"].vars["r"] == 2
    assert nodes["s[0]@0"].priority > nodes["u@0"].priority


def test_select_only_and_from() -> None:
    """only = the listed steps and their upstream; from = the step, its downstream and their upstream."""
    steps = {
        "a": {"op": "x.vtest.ok"},
        "b": {"op": "x.vtest.ok", "needs": ["a"]},
        "c": {"op": "x.vtest.ok", "needs": ["b"]},
        "d": {"op": "x.vtest.ok"},
    }
    with stub_op("x.vtest.ok", returns={"v": 1}):
        p = build_pipeline(_doc(steps))
    nodes = expand(p, {})
    assert select(nodes, ["b"], None) == {"a", "b"}
    assert select(nodes, None, "b") == {"a", "b", "c"}
    assert select(nodes, None, None) == {"a", "b", "c", "d"}
