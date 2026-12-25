"""Acceptance tests of design.run (sections 5.2 and 8.15).

Pipeline mechanics are tested with stand-in ops x.pipetest.* (testing.stub_op), so no other package's op runs;
the cache tests use this package's own cacheable ops (model.tag, model.intent on core fixtures).
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Length, MeshIn
from cad_for_ai.testing import call, envelope, fixture_model, stub_op


def _rows(res: Any) -> dict[str, dict[str, Any]]:
    table = res.data["steps"]
    return {row[0]: dict(zip(table["cols"], row)) for row in table["rows"]}


def test_dag_from_refs_needs_and_expression_names(ws: Any) -> None:
    """Edges come from $ refs ($base), expression names (=steps.mass.data.mass_g) and needs: whatever the file
    order, base runs before mass, mass before report, report before after; a cycle is E_PIPELINE_CYCLE."""
    order: list[str] = []
    lock = threading.Lock()

    def rec(name: str, value: dict[str, Any]) -> Any:
        def fn(**params: Any) -> dict[str, Any]:
            with lock:
                order.append(name)
            return value

        return fn

    with (
        stub_op("x.pipetest.base", fn=rec("base", {"area_mm2": 2400.0})),
        stub_op("x.pipetest.report", fn=rec("report", {"value_g": 1.0})),
        stub_op("x.pipetest.after", fn=rec("after", {"done": 1})) as after_calls,
        stub_op("x.pipetest.mass", fn=rec("mass", {"mass_g": 50.0})) as mass_calls,
    ):
        steps = {
            "after": {"op": "x.pipetest.after", "needs": ["report"]},
            "report": {"op": "x.pipetest.report", "with": {"m_g": "=steps.mass.data.mass_g * 2"}},
            "mass": {"op": "x.pipetest.mass", "with": {"area": "$base.data.area_mm2"}},
            "base": {"op": "x.pipetest.base"},
        }
        res = call("design.run", steps=steps)
    assert order.index("base") < order.index("mass") < order.index("report") < order.index("after")
    assert mass_calls[0]["area"] == pytest.approx(2400.0)
    assert after_calls == [{}]
    assert {row["status"] for row in _rows(res).values()} == {"ok"} and res.verdict is None
    cyclic = {
        "a": {"op": "x.pipetest.base", "with": {"x": "$b.data.v"}},
        "b": {"op": "x.pipetest.base", "with": {"y": "=steps.a.data.v + 1"}},
    }
    with stub_op("x.pipetest.base", returns={"v": 1}), pytest.raises(CadError) as info:
        call("design.run", steps=cyclic)
    assert info.value.code == "E_PIPELINE_CYCLE"
    assert "a -> b -> a" in info.value.msg or "b -> a -> b" in info.value.msg


def test_three_seeded_errors_one_envelope(ws: Any) -> None:
    """A bad step id (base-plate), an unknown op and a broken expression: three messages in one
    E_PIPELINE_INVALID, and nothing runs."""
    steps = {
        "base-plate": {"op": "x.pipetest.ok"},
        "mass": {"op": "x.pipetest.no_such_op"},
        "calc": {"op": "x.pipetest.ok", "with": {"v_mm": "=1 +"}},
    }
    with stub_op("x.pipetest.ok", returns={"v_mm": 1.0}) as calls:
        env = envelope("design.run", detail="full", steps=steps)
        with pytest.raises(CadError) as info:
            call("design.run", steps=steps)
    assert env["ok"] is False and env["error"]["code"] == "E_PIPELINE_INVALID"
    msg = info.value.msg
    assert msg.startswith("3 problem(s)")
    assert "'base-plate' must match [a-z][a-z0-9_]*" in msg
    assert "x.pipetest.no_such_op" in msg
    assert "syntax error" in msg and "steps.calc" in msg
    assert calls == []


def test_failed_step_skips_only_dependents(ws: Any) -> None:
    """b errors: its dependent c is skipped, the independent d runs. e fails an assertion: its dependent f still
    runs (outputs exist). Verdict fail; failed lists b's error and e's assertion."""

    def boom(**params: Any) -> Any:
        raise CadError("E_GEOM_OP_FAILED", "the cut failed", "use a smaller cutter")

    with (
        stub_op("x.pipetest.ok", returns={"v_mm": 1.0}) as ok_calls,
        stub_op("x.pipetest.boom", fn=boom),
    ):
        steps = {
            "a": {"op": "x.pipetest.ok"},
            "b": {"op": "x.pipetest.boom", "with": {"x": "$a.data.v_mm"}},
            "c": {"op": "x.pipetest.ok", "with": {"y": "$b.data.v_mm"}},
            "d": {"op": "x.pipetest.ok"},
            "e": {"op": "x.pipetest.ok", "assert": ["v_mm < 0"]},
            "f": {"op": "x.pipetest.ok", "with": {"z": "$e.data.v_mm"}},
        }
        res = call("design.run", steps=steps)
    rows = _rows(res)
    assert {k: v["status"] for k, v in rows.items()} == {
        "a": "ok",
        "b": "error",
        "c": "skipped",
        "d": "ok",
        "e": "fail",
        "f": "ok",
    }
    assert res.verdict == "fail"
    failed = res.data["failed"]
    assert {"step": "b", "error": "E_GEOM_OP_FAILED", "msg": "x.pipetest.boom: the cut failed"} in failed or any(
        f.get("step") == "b" and f.get("error") == "E_GEOM_OP_FAILED" for f in failed
    )
    # an mm metric's sides carry its unit suffix (lhs_mm, rhs_mm), so the renderer keeps the mm precision
    assert any(
        f.get("step") == "e" and f.get("assert") == "v_mm < 0" and f.get("lhs_mm") == 1.0 and f.get("rhs_mm") == 0
        for f in failed
    )
    assert len(ok_calls) == 4  # a, d, e, f


def test_foreach_list_in_index_order(ws: Any) -> None:
    """foreach expands load to load[0..2]; $load is the list of the items' outputs (result ids) in index order and
    $load.data.sf the list of their metrics: sf = 1000 / f = [2, 1, 4]."""
    with (
        stub_op("x.pipetest.load", fn=lambda **p: {"sf": 1000.0 / p["f_n"]}),
        stub_op("x.pipetest.collect", returns={"n": 3}) as collected,
    ):
        steps = {
            "load": {
                "op": "x.pipetest.load",
                "foreach": {"force_n": [500, 1000, 250]},
                "with": {"f_n": "=item.force_n"},
            },
            "collect": {
                "op": "x.pipetest.collect",
                "with": {"refs": "$load", "sf": "$load.data.sf", "one": "$load[1].data.sf"},
            },
        }
        res = call("design.run", steps=steps)
    rows = _rows(res)
    assert [k for k in rows if k.startswith("load")] == ["load[0]", "load[1]", "load[2]"]
    params = collected[0]
    assert params["sf"] == [pytest.approx(2.0), pytest.approx(1.0), pytest.approx(4.0)]
    assert params["one"] == pytest.approx(1.0)
    assert len(params["refs"]) == 3 and all(str(r).startswith("r:") for r in params["refs"])
    assert len(set(params["refs"])) == 3


def test_matrix_33_steps_and_saves(ws: Any) -> None:
    """matrix {r_mm: [1, 2, 3]} on an 11-step pipeline: 33 steps s<i>@0..2, $vars.r_mm reads each combination's
    value, and save: bracket saves bracket-0, bracket-1 and bracket-2."""
    cube, _ = fixture_model("cube")
    steps: dict[str, Any] = {"s0": {"op": "x.pipetest.first", "with": {"r_mm": "$vars.r_mm"}}}
    for i in range(1, 10):
        steps[f"s{i}"] = {"op": "x.pipetest.next", "with": {"prev": f"$s{i - 1}.data.v_mm"}}
    steps["s10"] = {"op": "x.pipetest.model", "with": {"r_mm": "$vars.r_mm", "v": "$s9.data.v_mm"}, "save": "bracket"}
    pipeline = {"cadforai": 1, "name": "bracket", "vars": {"r_mm": 0}, "matrix": {"r_mm": [1, 2, 3]}, "steps": steps}
    path = Path(ws.root) / "bracket.cadforai.json"
    path.write_text(json.dumps(pipeline), encoding="utf-8")
    with (
        stub_op("x.pipetest.first", fn=lambda **p: {"v_mm": float(p["r_mm"])}) as first,
        stub_op("x.pipetest.next", fn=lambda **p: {"v_mm": p["prev"] + 1}),
        stub_op("x.pipetest.model", fn=lambda **p: Result(data={"v_mm": p["v"]}, models={"out": cube})) as last,
    ):
        res = call("design.run", pipeline="bracket.cadforai.json")
    rows = _rows(res)
    assert len(rows) == 33
    assert {f"s{i}@{k}" for i in range(11) for k in range(3)} == set(rows)
    assert sorted(c["r_mm"] for c in first) == [1, 2, 3]
    assert sorted((c["r_mm"], c["v"]) for c in last) == [(1, 10.0), (2, 11.0), (3, 12.0)]
    for k in range(3):
        handle = ws.resolve(f"bracket-{k}")
        assert handle.name == f"bracket-{k}" and handle.version == 1
    assert {row["status"] for row in rows.values()} == {"ok"}


def test_baseline_last_compares_second_with_first(ws: Any) -> None:
    """Two fresh runs get two run ids; with baseline: last the second compares with the first: a.data.v_mm 10 ->
    20 is +100 %, and $baseline.a.data.v_mm (guarded by when: has_baseline) reads 10 in the second run."""
    steps = {
        "a": {"op": "x.pipetest.scale", "with": {"k": "$vars.k"}},
        "delta": {"op": "x.pipetest.take", "when": "has_baseline", "with": {"old_mm": "$baseline.a.data.v_mm"}},
    }
    pipeline = {"cadforai": 1, "name": "scaled", "vars": {"k": 1}, "baseline": "last", "steps": steps}
    (Path(ws.root) / "scaled.cadforai.json").write_text(json.dumps(pipeline), encoding="utf-8")
    with (
        stub_op("x.pipetest.scale", fn=lambda **p: {"v_mm": 10.0 * p["k"]}),
        stub_op("x.pipetest.take", returns={"ok": 1}) as taken,
    ):
        first = call("design.run", pipeline="scaled.cadforai.json")
        second = call("design.run", pipeline="scaled.cadforai.json", vars={"k": 2})
    assert first.data["run"] != second.data["run"]
    assert _rows(first)["delta"]["status"] == "skipped"
    assert "vs_baseline" not in first.data
    assert second.data["baseline"] == first.data["run"]
    table = second.data["vs_baseline"]
    assert table["cols"] == ["path", "a", "b", "delta_pct"]
    assert table["rows"][0] == ["a.data.v_mm", 10.0, 20.0, pytest.approx(100.0)]
    assert taken == [{"old_mm": 10.0}]
    run = json.loads(
        (Path(ws.root) / ".cadforai" / "runs" / second.data["run"].replace(":", "-") / "run.json").read_text()
    )
    assert run["baseline"] == first.data["run"] and run["steps"]["a"]["data"]["v_mm"] == 20.0


def _tag_steps(select: str = "faces(normal=+z)") -> dict[str, Any]:
    return {
        "lid": {"op": "model.tag", "with": {"model": "fixture:cube", "name": "lid", "select": select}},
        "wall": {
            "op": "model.intent",
            "with": {"model": "$lid", "kind": "min_wall", "targets": ["lid"], "params": {"min_mm": 0.8}},
        },
    }


def test_second_identical_run_all_cache_hits(ws: Any) -> None:
    """A second identical run serves every step from the cache in < 1 s (model.tag and model.intent are
    cacheable ops; the run itself is not)."""
    first = call("design.run", steps=_tag_steps())
    assert [r["cached"] for r in _rows(first).values()] == [False, False]
    t0 = time.perf_counter()
    second = call("design.run", steps=_tag_steps())
    elapsed = time.perf_counter() - t0
    assert [r["cached"] for r in _rows(second).values()] == [True, True]
    assert first.data["run"] != second.data["run"]
    assert elapsed < 1.0


def test_unit_literal_assertion_and_dry_run(ws: Any) -> None:
    """'min_gap_mm >= 0.35mm' reads the unit literal 0.35mm = 0.35 (and 350um = 0.35): 0.4 passes, 0.3 fails.
    A dry run lists every step's cache status without running it: after one run both steps are cached; a changed
    selector makes lid a miss and its dependent unknown."""
    for gap, status in ((0.4, "ok"), (0.3, "fail")):
        with stub_op("x.pipetest.gap", returns={"min_gap_mm": gap}):
            res = call(
                "design.run",
                steps={"g": {"op": "x.pipetest.gap", "assert": ["min_gap_mm >= 0.35mm", "min_gap_mm >= 350um"]}},
            )
        assert _rows(res)["g"]["status"] == status
    call("design.run", steps=_tag_steps())
    dry = call("design.run", steps=_tag_steps(), dry_run=True)
    assert {k: (v["status"], v["cached"]) for k, v in _rows(dry).items()} == {
        "lid": ("planned", True),
        "wall": ("planned", True),
    }
    assert "run" not in dry.data and dry.verdict is None
    changed = call("design.run", steps=_tag_steps("faces(normal=-z)"), dry_run=True)
    assert _rows(changed)["lid"]["cached"] is False
    assert _rows(changed)["wall"]["cached"] is None


def test_only_from_when_repeat_and_continue(ws: Any) -> None:
    """only runs the listed step and what it needs; from_step runs it and everything downstream; when false skips;
    repeat compares runs (equal outputs: deterministic); continue: false stops the steps not started yet."""
    with stub_op("x.pipetest.ok", returns={"v_mm": 1.0}) as calls:
        steps = {
            "a": {"op": "x.pipetest.ok"},
            "b": {"op": "x.pipetest.ok", "with": {"x": "$a.data.v_mm"}},
            "c": {"op": "x.pipetest.ok", "with": {"x": "$b.data.v_mm"}},
            "d": {"op": "x.pipetest.ok"},
        }
        only = call("design.run", steps=steps, only=["b"])
        assert {k: v["status"] for k, v in _rows(only).items()} == {
            "a": "ok",
            "b": "ok",
            "c": "skipped",
            "d": "skipped",
        }
        frm = call("design.run", steps=steps, from_step="b")
        assert {k: v["status"] for k, v in _rows(frm).items()} == {"a": "ok", "b": "ok", "c": "ok", "d": "skipped"}
        gated = call("design.run", steps={**steps, "d": {"op": "x.pipetest.ok", "when": "1 > 2"}})
        assert _rows(gated)["d"]["status"] == "skipped"
        rep = call("design.run", steps={"r": {"op": "x.pipetest.ok", "repeat": 3, "assert": ["deterministic"]}})
        assert _rows(rep)["r"]["status"] == "ok"
    assert len(calls) == 2 + 3 + 3 + 3
    counter = {"n": 0}

    def drift(**params: Any) -> dict[str, Any]:
        counter["n"] += 1
        return {"v_mm": float(counter["n"])}

    with stub_op("x.pipetest.drift", fn=drift):
        rep = envelope("design.run", steps={"r": {"op": "x.pipetest.drift", "repeat": 2, "assert": ["deterministic"]}})
    assert rep["data"]["steps"]["rows"][0][1] == "fail"
    assert any(w["code"] == "W_NONDETERMINISTIC" for w in rep.get("warn", []))

    def boom(**params: Any) -> Any:
        raise CadError("E_GEOM_OP_FAILED", "failed", "fix it")

    with stub_op("x.pipetest.boom", fn=boom), stub_op("x.pipetest.ok", returns={"v_mm": 1.0}):
        stopped = call(
            "design.run",
            steps={"x": {"op": "x.pipetest.boom", "continue": False}, "y": {"op": "x.pipetest.ok", "needs": ["x"]}},
            workers=1,
        )
    assert _rows(stopped)["y"]["status"] == "skipped"


def test_composite_registers_in_a_fresh_process(ws: Any) -> None:
    """A *.cadforai.json composite in the workspace's cadforai_plugins/ registers through the op loader in a fresh
    CLI process and runs: x.wstest.tagcount tags faces(normal=+z) of a 10 mm cube, matched = 1."""
    plugins = Path(ws.root) / "cadforai_plugins"
    plugins.mkdir()
    composite = {
        "cadforai": 1,
        "op": {"name": "x.wstest.tagcount", "version": "0.1.0", "summary": "Count the faces a selector tags on a cube"},
        "inputs": {"select": {"type": "str", "default": "faces(normal=+z)", "doc": "the selector"}},
        "steps": {
            "tagged": {"op": "model.tag", "with": {"model": "fixture:cube", "name": "t", "select": "$inputs.select"}}
        },
        "returns": {"matched": {"from": "$tagged.data.matched", "unit": "count"}},
    }
    (plugins / "tagcount.cadforai.json").write_text(json.dumps(composite), encoding="utf-8")
    env = dict(os.environ)
    env["CADFORAI_WORKSPACE"] = Path(ws.root).as_posix()
    out = subprocess.run(
        [sys.executable, "-m", "cad_for_ai", "x.wstest.tagcount"],
        cwd=ws.root,
        env=env,
        capture_output=True,
        timeout=600,
        check=False,
    )
    line = json.loads(out.stdout.decode("utf-8").strip().splitlines()[-1])
    assert line["ok"] is True, line
    assert line["op"] == "x.wstest.tagcount@0.1.0"
    assert line["data"]["matched"] == 1


def test_composite_failed_and_skipped_returns_are_null(ws: Any) -> None:
    """Keep the declared data keys even when every return depends on a failed step."""
    from cad_for_ai.core.registry import Registry, use_registry
    from cad_for_ai.pipeline.composite import load_composite

    def boom(**params: Any) -> Any:
        raise CadError("E_GEOM_OP_FAILED", "the cut failed", "use a smaller cutter")

    path = Path(ws.root) / "failed.cadforai.json"
    composite = {
        "cadforai": 1,
        "op": {"name": "x.pipetest.failed", "version": "0.1.0"},
        "steps": {
            "cut": {"op": "x.pipetest.boom"},
            "measure": {"op": "x.pipetest.read", "needs": ["cut"]},
        },
        "returns": {"width_mm": {"from": "$cut.data.width_mm"}, "gap_mm": {"from": "$measure.data.gap_mm"}},
    }
    path.write_text(json.dumps(composite), encoding="utf-8")
    with (
        use_registry(Registry(packages=(), plugins=False)) as reg,
        stub_op("x.pipetest.boom", fn=boom),
        stub_op("x.pipetest.read", returns={"gap_mm": 1}) as reads,
    ):
        reg.register(load_composite(path))
        env = envelope("x.pipetest.failed")
    assert not reads
    assert env["ok"] and env["verdict"] == "fail" and "E_GEOM_OP_FAILED" in env["summary"]
    assert env["data"] == {"width_mm": None, "gap_mm": None}
    warnings = [w["msg"] for w in env["warn"] if w["code"] == "W_OUTPUT_UNRESOLVED"]
    assert len(warnings) == 2
    assert any("width_mm" in msg and "$cut" in msg for msg in warnings)
    assert any("gap_mm" in msg and "$measure" in msg for msg in warnings)


def test_composite_has_the_verdict_of_its_run(ws: Any) -> None:
    """An operation made from a recipe passes on the assertions of the recipe and shows how many hold. Without any it
    has judged nothing."""
    from cad_for_ai.core.registry import Registry, use_registry
    from cad_for_ai.pipeline.composite import load_composite

    path = Path(ws.root) / "judged.cadforai.json"
    for rules, verdict, counted in (
        (["value_mm <= 5"], "pass", [1, 1]),
        (["value_mm <= 5", "value_mm >= 4"], "fail", [1, 2]),
        ([], None, None),
    ):
        composite = {
            "cadforai": 1,
            "op": {"name": "x.pipetest.judged", "version": "0.1.0"},
            "steps": {"length": {"op": "x.pipetest.read", "assert": rules}},
            "returns": {"length_mm": {"from": "$length.data.value_mm"}},
        }
        path.write_text(json.dumps(composite), encoding="utf-8")
        with (
            use_registry(Registry(packages=(), plugins=False)) as reg,
            stub_op("x.pipetest.read", returns={"value_mm": 3}),
        ):
            reg.register(load_composite(path))
            env = envelope("x.pipetest.judged")
        assert env["ok"] and env["data"] == {"length_mm": 3} and env.get("verdict") == verdict
        rows = [[row[0], *row[2:4]] for row in env.get("checks", {"rows": []})["rows"]]
        assert rows == ([["design.checks_passed", *counted]] if counted else [])


def test_composite_keeps_resolved_returns(ws: Any) -> None:
    """An absent metric only nulls that return. Inputs, indexed values and lists use pipeline resolution."""
    from cad_for_ai.core.registry import Registry, use_registry
    from cad_for_ai.pipeline.composite import load_composite

    path = Path(ws.root) / "partial.cadforai.json"
    composite = {
        "cadforai": 1,
        "op": {"name": "x.pipetest.partial", "version": "0.1.0"},
        "inputs": {"offset_mm": {"type": "float", "unit": "mm"}},
        "steps": {
            "length": {
                "op": "x.pipetest.read",
                "foreach": {"edge_mm": [1, 3]},
                "with": {"edge_mm": "=item.edge_mm"},
            },
        },
        "outputs": {"internal": "$length[0]"},
        "returns": {
            "offset_mm": {"from": "$inputs.offset_mm"},
            "lengths_mm": {"from": "$length.data.value_mm"},
            "last_mm": {"from": "$length[1].data.value_mm"},
            "absent_mm": {"from": "$length[0].data.absent_mm"},
        },
    }
    path.write_text(json.dumps(composite), encoding="utf-8")
    with (
        use_registry(Registry(packages=(), plugins=False)) as reg,
        stub_op("x.pipetest.read", fn=lambda **p: {"value_mm": p["edge_mm"]}),
    ):
        reg.register(load_composite(path))
        env = envelope("x.pipetest.partial", offset_mm=2)
    assert env["ok"], env
    assert env["data"] == {"offset_mm": 2, "lengths_mm": [1, 3], "last_mm": 3, "absent_mm": None}
    (warning,) = env["warn"]
    assert warning["code"] == "W_OUTPUT_UNRESOLVED" and "absent_mm" in warning["msg"]


def test_composite_return_requires_a_reference(ws: Any) -> None:
    """A missing dollar sign must not turn a misspelled return reference into a literal metric."""
    from cad_for_ai.pipeline.composite import load_composite

    path = Path(ws.root) / "typo.cadforai.json"
    composite = {
        "cadforai": 1,
        "op": {"name": "x.pipetest.typo", "version": "0.1.0"},
        "steps": {"read": {"op": "x.pipetest.read"}},
        "returns": {"width_mm": {"from": "read.data.width_mm"}},
    }
    path.write_text(json.dumps(composite), encoding="utf-8")
    with stub_op("x.pipetest.read", returns={"width_mm": 1}), pytest.raises(CadError) as info:
        load_composite(path)
    assert info.value.code == "E_PIPELINE_INVALID" and "returns.width_mm.from" in info.value.msg


def test_cached_save_step_moves_its_name(ws: Any) -> None:
    """save: names the step's out model of this run (5.2): runs with selectors +z, -z, then +z again (all of the
    third run's steps cached) leave the name cubey on the +z model, the one the third run's outputs name."""
    pipeline = {
        "cadforai": 1,
        "name": "cubey",
        "vars": {"sel": "faces(normal=+z)"},
        "steps": {
            "lid": {"op": "model.tag", "with": {"model": "fixture:cube", "name": "lid", "select": "$vars.sel"}},
        },
    }
    pipeline["steps"]["lid"]["save"] = "cubey"
    (Path(ws.root) / "cubey.cadforai.json").write_text(json.dumps(pipeline), encoding="utf-8")
    for sel in ("faces(normal=+z)", "faces(normal=-z)", "faces(normal=+z)"):
        res = call("design.run", pipeline="cubey.cadforai.json", vars={"sel": sel})
    assert _rows(res)["lid"]["cached"] is True
    assert ws.load("cubey").tags["lid"] == "faces(normal=+z)"


@op("x.runtest.warner", version="0.1.0", returns={"v_mm": Metric("mm", "a length read from a unitless file")})
def _warner(ctx: Ctx, v_mm: Length = 1.0) -> Result:
    """Return v_mm with the trust-critical warning a unitless file read gives (test op).

    Args:
        v_mm: the value returned.
    """
    ctx.warn("W_UNITS_ASSUMED", "part.stl has no units: read as mm")
    return Result(data={"v_mm": v_mm})


# --- steps that start from the same step -----------------------------------------------------------------------------

_PLATE = {"op": "part.primitive", "with": {"shape": "box", "size_mm": [60, 40, 5]}}  # 12000 mm3


def _hole(model: str, x: Any = 9, **step: Any) -> dict[str, Any]:
    given = {"model": model, "face": "plate.top", "at_mm": [[x, 0]], "diameter_mm": 4}
    return {"op": "part.hole", "with": given, **step}


def _run(steps: dict[str, Any], **more: Any) -> tuple[Any, list[str]]:
    """One run of a recipe: the reply and what W_VERSION_RACE says in it."""
    from cad_for_ai.core.execute import execute, in_process

    with in_process():
        env = execute("design.run", {"pipeline": {"cadforai": 1, "name": "variants", "steps": steps, **more}})
    assert env.ok, env.error
    said = [w["msg"] for w in env.warn if w["code"] == "W_VERSION_RACE"]
    assert ("version moved" in env.summary) == bool(said)
    return env, said


def _models(env: Any) -> dict[str, Any]:
    return {step: row["model"] for step, row in _rows(env).items()}


@pytest.mark.brep
@pytest.mark.parametrize("ordered", [False, True])
def test_two_steps_that_change_the_same_part(ws: Any, ordered: bool) -> None:
    """left and right both change $plate. Each saves a version of plate, and the name alone means the one that was saved
    last, whichever that is. The reply says so and which version each step made; also when nothing is computed anew."""
    pin = "fixture:box:x_mm=4,y_mm=6,z_mm=40,kernel=brep"  # stands on z = 0, the middle of the plate
    steps = {
        "plate": _PLATE,
        "left": {"op": "part.boolean", "with": {"a": "$plate", "b": pin, "op": "cut"}},
        "right": _hole("$plate", **({"needs": ["left"]} if ordered else {})),
        "size": {"op": "measure.volume", "with": {"model": "$left"}, "assert": ["volume_mm3 == 12000 - 4 * 6 * 2.5"]},
    }
    for first, again in ((1, False), (4, True)):
        env, said = _run(steps)
        assert env.verdict == "pass"  # each step has got the plate it asked for
        made = _models(env)
        assert made["plate"] == f"plate@v{first}" and made["size"] is None
        assert {made["left"], made["right"]} == {f"plate@v{first + 1}", f"plate@v{first + 2}"}
        assert all(row["cached"] is again for row in _rows(env).values())
        last = max(("left", "right"), key=lambda step: made[step])
        other = "left" if last == "right" else "right"
        assert last == "right" or not ordered
        assert str(ws.resolve("plate")) == made[last]
        (text,) = said
        assert f"plate alone now means {last} ({made[last]}), not {other} ({made[other]})" in text
        assert f"both start from plate@v{first}" in text and "save:" in text
    events = [json.loads(line) for line in (Path(ws.root) / ".cadforai" / "events.jsonl").read_text().splitlines()]
    saved = {e["v"]: e["race"] for e in events if e["ev"] == "model" and e["name"] == "plate" and e["v"] < 4}
    assert saved == {1: False, 2: False, 3: True}  # the viewer shows the second one as made beside the first
    planned = envelope("design.run", detail="full", steps=steps, dry_run=True)
    rows = [dict(zip(planned["data"]["steps"]["cols"], row)) for row in planned["data"]["steps"]["rows"]]
    assert "warn" not in planned and all(row["cached"] and row["model"] is None for row in rows)  # nothing is saved


@pytest.mark.brep
def test_a_foreach_on_one_part_makes_variants(ws: Any) -> None:
    """Three holes with foreach on $plate: three plates with one hole each, not one with three. Those who go on with the
    name are told; a chain, or one step with all places, makes the one with three."""
    holes = _hole("$plate", "$item.x", foreach={"x": [-12, 0, 12]})
    env, said = _run({"plate": _PLATE, "hole": holes})
    made = _models(env)
    assert sorted(made.values()) == ["plate@v1", "plate@v2", "plate@v3", "plate@v4"]
    (text,) = said
    last = next(step for step, model in made.items() if model == "plate@v4")
    assert f"plate alone now means {last} (plate@v4), not " in text and "all start from plate@v1" in text
    assert all(f"{step} ({model})" in text for step, model in made.items() if step != "plate")
    chain = {"plate": _PLATE, "a": _hole("$plate", -12), "b": _hole("$a", 0), "c": _hole("$b", 12)}
    env, said = _run(chain)
    assert not said and str(ws.resolve("plate")) == _models(env)["c"]
    volume = envelope("measure.volume", detail="full", model="plate")["data"]["volume_mm3"]
    assert volume == pytest.approx(12000 - 3 * math.pi * 4 * 5, rel=1e-6)


@pytest.mark.brep
def test_variants_with_names_of_their_own_or_put_together(ws: Any) -> None:
    """No warning where the name means everything that was done to the part: the variants have names of their own, or a
    later step unites them, in whatever order they were saved."""
    named = {"plate": _PLATE, "hole": _hole("$plate", "$item.x", foreach={"x": [-12, 12]}, save="holed")}
    env, said = _run(named)
    assert not said and _models(env) == {"plate": "plate@v1", "hole[0]": "holed-0@v1", "hole[1]": "holed-1@v1"}
    together = {
        "plate": _PLATE,
        "left": _hole("$plate", -12),
        "right": _hole("$plate", 12),
        "both": {"op": "part.boolean", "with": {"a": "$left", "b": ["$right"], "op": "intersect"}, "save": "plate"},
    }
    env, said = _run(together)
    assert not said and str(ws.resolve("plate")) == _models(env)["both"]
    # what goes on from one of them has the hole of this one, and the other is still missing
    env, said = _run({**together, "both": _hole("$left", 20), "more": _hole("$both", 25)})
    made = _models(env)
    (text,) = said
    assert f"more ({made['more']})" in text and f"right ({made['right']})" in text
    assert f"both start from {made['plate']}" in text
    assert made["left"] not in text and made["both"] not in text


@pytest.mark.brep
@pytest.mark.parametrize("look", ["print.zones", "print.support_blocker", "part.boolean", "arch.scale_for_print"])
def test_variants_that_are_only_looked_at(ws: Any, look: str) -> None:
    """A zone or a blocker for the slicer, the overlap with a pin and a scaled copy are made of each plate, all under names
    of their own. The plates themselves are in none of them, so the reply says which one the name means."""
    given = {
        "print.zones": {"source": "tags", "tags": ["plate.side[-x]"], "reach_mm": 3},
        "print.support_blocker": {"region": "plate.bottom"},
        "part.boolean": {"b": "fixture:box:x_mm=4,y_mm=60,z_mm=40,kernel=brep", "op": "intersect"},
        "arch.scale_for_print": {"scale_ratio": 0.5, "min_wall_mm": 1},
    }[look]
    steps = {"plate": _PLATE, "left": _hole("$plate", -12), "right": _hole("$plate", 12)}
    for name in ("left", "right"):
        part = "a" if look == "part.boolean" else "model"
        steps[f"see_{name}"] = {"op": look, "with": {part: f"${name}", **given}, "save": f"seen_{name}"}
    env, said = _run(steps)
    made = _models(env)
    assert made["see_left"].startswith("seen_left") and made["see_right"].startswith("seen_right")
    last, other = sorted(("left", "right"), key=lambda step: made[step], reverse=True)
    assert len(said) == 1 and said[0].startswith(f"plate alone now means {last} (plate@v3), not {other} (plate@v2): ")


def test_a_variant_that_is_made_twice(ws: Any) -> None:
    """a and c move the plate by the same way, b by another one. c is saved again as the newest version, and what a has done
    is in it: only b is missing."""

    def moved(x: float, *after: str) -> dict[str, Any]:
        return {"op": "model.transform", "with": {"model": "$plate", "translate_mm": [x, 0, 0]}, "needs": list(after)}

    plate = {"op": "mesh.primitive", "with": {"shape": "box", "size_mm": [60, 40, 5]}}
    env, said = _run({"plate": plate, "a": moved(5), "b": moved(-3, "a"), "c": moved(5, "b")})
    assert _models(env) == {"plate": "plate@v1", "a": "plate@v2", "b": "plate@v3", "c": "plate@v4"}
    (text,) = said
    assert text.startswith("plate alone now means c (plate@v4), not b (plate@v3): both start from plate@v1. ")


@pytest.mark.brep
def test_the_cases_of_a_matrix_are_variants(ws: Any) -> None:
    """Each case has a plate of its own size: they have no version in common, and the name means one of them."""
    plate = {"op": "part.primitive", "with": {"shape": "box", "size_mm": ["$vars.x_mm", 40, 5]}}
    more = {"vars": {"x_mm": 60}, "matrix": {"x_mm": [60, 70]}}
    env, said = _run({"plate": plate, "hole": _hole("$plate")}, **more)
    made = _models(env)
    (text,) = said
    last, other = sorted(("hole@0", "hole@1"), key=lambda step: made[step], reverse=True)
    assert f"plate alone now means {last} ({made[last]}), not {other} ({made[other]})" in text
    assert "start from" not in text
    # a matrix that only makes parts has changed none
    assert not _run({"plate": plate}, **more)[1]


@pytest.mark.brep
def test_a_matrix_that_names_its_parts(ws: Any) -> None:
    """The usual recipe with a matrix over one radius: plate and hole are the same in every case, and the last step of
    each has a name of its own. Without this name the three parts share one."""
    rounded = {"model": "$hole", "edges": "edges(parallel=z,convex)", "radius_mm": "$vars.r_mm"}
    steps = {
        "plate": _PLATE,
        "hole": _hole("$plate"),
        "round": {"op": "part.fillet", "with": rounded, "save": "bracket"},
    }
    more = {"vars": {"r_mm": 1}, "matrix": {"r_mm": [1, 2, 3]}}
    env, said = _run(steps, **more)
    assert not said and [_models(env)[f"round@{k}"] for k in range(3)] == [f"bracket-{k}@v1" for k in range(3)]
    del steps["round"]["save"]
    env, said = _run(steps, **more)
    made = _models(env)
    last, *others = sorted((f"round@{k}" for k in range(3)), key=lambda step: -int(made[step].partition("@v")[2]))
    (text,) = said
    assert f"plate alone now means {last} ({made[last]}), not " in text and "hole@" not in text
    assert all(f"{step} ({made[step]})" in text for step in others)


@pytest.mark.brep
def test_two_variants_are_finished_under_one_name(ws: Any) -> None:
    """The holes at x = -15 and 15 are in two plates, and both plates are saved as bracket: chance decides which one that
    is, and the reply says it."""
    corners = {"edges": "edges(parallel=z,convex)", "radius_mm": 3}
    steps = {"plate": _PLATE}
    for step, x in (("left", -15), ("right", 15)):
        steps[step] = _hole("$plate", x)
        steps[f"{step}_done"] = {"op": "part.fillet", "with": {"model": f"${step}", **corners}, "save": "bracket"}
    env, said = _run(steps)
    made = _models(env)
    last, other = sorted(("left_done", "right_done"), key=lambda step: made[step], reverse=True)
    (text,) = said
    assert text.startswith(f"bracket alone now means {last} (bracket@v2), not {other} (bracket@v1). ")
    assert text.endswith("for variants give each its own name with save:")
    steps["right_done"]["save"] = "bracket_right"  # as it says
    assert not _run(steps)[1]


@pytest.mark.brep
def test_a_recipe_that_names_its_part_runs_again(ws: Any) -> None:
    """The part gets its name with save: and is changed once more; then the recipe runs again with another number. The
    versions of the run before are no changes that are missing."""
    steps = {
        "plate": _PLATE,
        "pin": {"op": "part.primitive", "with": {"shape": "cylinder", "r_mm": 4, "h_mm": 30}},
        "body": {"op": "part.boolean", "with": {"a": "$plate", "b": "$pin", "op": "cut"}, "save": "body"},
        "hole": _hole("$body", 18),
    }
    for run, d_mm in enumerate((5, 6, 6)):
        steps["hole"]["with"]["diameter_mm"] = d_mm
        env, said = _run(steps)
        assert not said and _models(env)["hole"] == f"body@v{2 * run + 2}"
        volume = envelope("measure.volume", detail="full", model="body")["data"]["volume_mm3"]
        assert volume == pytest.approx(12000 - math.pi * (4**2 + (d_mm / 2) ** 2) * 5, rel=1e-6)


@pytest.mark.brep
def test_somebody_else_saves_the_part_of_a_recipe(ws: Any) -> None:
    """While the recipe works on its part lid, somebody else saves another one under this name. What he did is not in the
    result, and the many versions of the plate that the lid was made from do not hide it."""
    plate = call("part.primitive", shape="box", size_mm=[60, 40, 5], feature="plate").models["out"]
    for model in (*(fixture_model("box", x_mm=x)[0] for x in range(5, 11)), plate):
        ws.save(model, "plate", op="test", result=None)

    def save(**_: Any) -> dict[str, Any]:
        ws.save(fixture_model("cube")[0], "lid", op="somebody", result=None)
        return {"v_mm": 1.0}

    steps = {
        "first": _hole("plate", -12, save="lid"),
        "other": {"op": "x.pipetest.other", "needs": ["first"]},
        "second": _hole("$first", 0, needs=["other"]),
        "third": _hole("$second", 12),
    }
    with stub_op("x.pipetest.other", fn=save):
        env, said = _run(steps)
    assert _models(env) == {"first": "lid@v1", "other": None, "second": "lid@v3", "third": "lid@v4"}
    assert said == ["lid@v4 is made from v1: what changed up to v2 is not in it"]


@pytest.mark.brep
def test_a_step_that_is_named_without_the_dollar(ws: Any) -> None:
    """The step body cuts the plate and saves it as plate. The name body alone is a model of an earlier run then, with a
    volume of 1000: the reply says so, and what to write. A model that is really meant gives no warning."""
    ws.save(fixture_model("box", x_mm=10, y_mm=10, z_mm=10)[0], "body", op="test", result=None)
    pin = "fixture:box:x_mm=4,y_mm=6,z_mm=40,kernel=brep"

    def run(asked: str, volume: float, **step: Any) -> list[str]:
        cut = {"op": "part.boolean", "with": {"a": "$plate", "b": pin, "op": "cut"}, **step}
        size = {"op": "measure.volume", "with": {"model": asked}, "needs": ["body"]}
        env, said = _run({"plate": _PLATE, "body": cut, "size": size}, outputs={"v_mm3": "$size.data.volume_mm3"})
        assert env.data["outputs"]["v_mm3"] == pytest.approx(volume)
        return said

    (text,) = run("body", 1000)
    assert text.startswith(
        "size has read body@v1, which no step of this run has made: the step body has saved plate@v2. "
    )
    assert "Write $body for that" in text
    assert not run("$body", 12000 - 4 * 6 * 2.5)
    assert not run("body", 12000 - 4 * 6 * 2.5, save="body")
    # the step has chosen another name, so that body goes on meaning the stored one; or it starts from that one itself
    ws.save(fixture_model("box", x_mm=10, y_mm=10, z_mm=10)[0], "body", op="test", result=None)
    assert not run("body", 1000, save="cut_plate")
    moved = {"op": "model.transform", "with": {"model": "body", "translate_mm": [1, 0, 0]}, "save": "moved"}
    size = {"op": "measure.volume", "with": {"model": "body"}, "needs": ["body"]}
    assert not _run({"body": moved, "size": size})[1]


def test_one_pin_at_two_places(ws: Any) -> None:
    """A pin is put to the left and to the right, and both are cut from the plate: they are at x = -15 and 15, as asked, so
    there is nothing to say. Neither is there when each is cut from a part of its own. A pin that no step takes is told."""

    def box(*size: float) -> dict[str, Any]:
        return {"op": "mesh.primitive", "with": {"shape": "box", "size_mm": list(size)}}

    def cut(a: str, *b: str) -> dict[str, Any]:
        return {"op": "mesh.boolean", "with": {"a": a, "b": list(b), "op": "cut"}}

    pins = {
        "pin": box(4, 4, 30),
        "l": {"op": "model.transform", "with": {"model": "$pin", "translate_mm": [-15, 0, 0]}},
        "r": {"op": "model.transform", "with": {"model": "$pin", "translate_mm": [15, 0, 0]}},
    }
    env, said = _run({**pins, "plate": box(60, 40, 5), "out": cut("$plate", "$l", "$r")})
    assert not said and env.data["steps"]["rows"][-1][2].startswith("volume_mm3 11840")
    env, said = _run(
        {**pins, "plate": box(60, 40, 5), "lid": box(60, 40, 3), "a": cut("$plate", "$l"), "b": cut("$lid", "$r")}
    )
    assert not said and {"plate", "lid"} == {_models(env)[step].partition("@")[0] for step in ("a", "b")}
    env, said = _run({**pins, "plate": box(60, 40, 5), "out": cut("$plate", "$l")})
    (text,) = said
    assert text.startswith("pin alone now means ") and "l (pin@v" in text and "r (pin@v" in text


@pytest.mark.brep
def test_what_the_cases_of_a_matrix_go_into(ws: Any) -> None:
    """Every case puts its plate into an assembly of its own name: all plates can be found. As long as the assemblies share
    one name, only the last can, and a drawing shows a plate but does not hold it."""
    into = {
        "rig": {"op": "asm.create", "with": {"parts": {"base": "$hole"}}},
        "sheet": {"op": "draw.views", "with": {"model": "$hole", "views": ["top"]}},
    }
    more = {"vars": {"x_mm": 0}, "matrix": {"x_mm": [-12, 12]}}
    for step, named, told in (("rig", True, False), ("rig", False, True), ("sheet", True, True)):
        steps = {"plate": _PLATE, "hole": _hole("$plate", "$vars.x_mm"), step: {**into[step]}}
        if named:
            steps[step]["save"] = f"{step}_of"
        env, said = _run(steps, **more)
        names = {_models(env)[f"{step}@{k}"].partition("@")[0] for k in range(2)}
        assert len(names) == (2 if named else 1)
        assert [text.partition(" alone")[0] for text in said] == (["plate"] if told else []), (step, named)


@pytest.mark.brep
def test_a_recipe_says_where_the_exact_part_is(ws: Any) -> None:
    """The plate laid on the printer is a mesh and has the name. The warning of the step is quoted up to the version that is
    still exact."""
    env, said = _run(
        {"plate": _PLATE, "hole": _hole("$plate"), "laid": {"op": "print.place", "with": {"model": "$hole"}}}
    )
    assert not said and _models(env) == {"plate": "plate@v1", "hole": "plate@v2", "laid": "plate@v3"}
    (warning,) = [w["msg"] for w in env.warn if w["code"] == "W_AUTO_TESSELLATED"]
    assert warning.startswith("steps laid: ") and warning.endswith("; the exact part is plate@v2")


@pytest.mark.brep
def test_what_others_saved_in_between(ws: Any) -> None:
    """A step that names an older version itself, or that somebody else was faster than: what they did is not in the
    result, as in a call."""
    plate = call("part.primitive", shape="box", size_mm=[60, 40, 5], feature="plate").models["out"]
    ws.save(plate, "plate", op="test", result=None)
    for x in (-12, 0):
        _run({"hole": _hole("plate", x)})
    env, said = _run({"hole": _hole("plate@v1", 12)})
    assert _models(env)["hole"] == "plate@v4"
    assert said == ["plate@v4 is made from v1: what changed up to v3 is not in it"]


def test_a_composite_says_it_too(ws: Any, tmp_path: Path) -> None:
    """The steps of an operation made of steps are named in the same way."""
    from cad_for_ai.core.registry import Registry, use_registry
    from cad_for_ai.pipeline.composite import load_composite

    path = Path(ws.root) / "pair.cadforai.json"
    step = {"op": "mesh.fakeshift", "with": {"model": "$inputs.part", "x_mm": 1}}
    composite = {
        "cadforai": 1,
        "op": {"name": "x.pipetest.pair", "version": "0.1.0"},
        "inputs": {"part": {"type": "ref", "kinds": ["mesh"]}},
        "steps": {"near": step, "far": {**step, "with": {**step["with"], "x_mm": 9}}},
        "returns": {"x_mm": {"from": "$near.data.x_mm"}},
    }
    path.write_text(json.dumps(composite), encoding="utf-8")
    ws.save(fixture_model("cube")[0], "plate", op="test", result=None)
    with use_registry(Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")) as reg:

        @op("mesh.fakeshift", version="1.0.0", returns={"x_mm": Metric("mm", "the way")}, produces="mesh")
        def shift(ctx: Ctx, model: MeshIn, x_mm: Length) -> Result:
            """Move a part.

            Args:
                model: the part.
                x_mm: how far.
            """
            return Result(data={"x_mm": x_mm}, models={"out": ctx.load(model, "mesh").translate((x_mm, 0, 0))})

        reg.register(load_composite(path))
        env = envelope("x.pipetest.pair", part="plate@v1")
    (warning,) = env["warn"]
    assert warning["code"] == "W_VERSION_RACE" and "(version moved)" in env["summary"]
    assert "plate alone now means " in warning["msg"] and "near (plate@v" in warning["msg"]


def test_var_typo(ws: Any) -> None:
    """vars (cadforai run --set) must name a var the pipeline declares or reads: "sclae" is E_PARAM_RANGE with
    did_you_mean scale (it used to run the defaults and report success); a var only read through $vars.t is
    accepted when given; a pipeline passed as an object (a mapping, as --json and MCP callers send it) runs like
    JSON text."""
    pipe = {
        "cadforai": 1,
        "name": "scaled",
        "vars": {"scale": 1},
        "steps": {"a": {"op": "x.pipetest.ok", "with": {"k": "$vars.scale", "t": "$vars.t"}}},
    }
    with stub_op("x.pipetest.ok", fn=lambda **p: {"v_mm": float(p["k"] * p["t"])}) as calls:
        with pytest.raises(CadError) as info:
            call("design.run", pipeline=pipe, vars={"sclae": 2, "t": 1})
        assert info.value.code == "E_PARAM_RANGE" and info.value.param == "vars"
        assert info.value.did_you_mean == ("scale",) and calls == []
        res = call("design.run", pipeline=pipe, vars={"scale": 2, "t": 3})
        text = call("design.run", pipeline=json.dumps(pipe), vars={"scale": 2, "t": 3})
    assert calls[0] == {"k": 2, "t": 3}
    assert _rows(res)["a"]["status"] == _rows(text)["a"]["status"] == "ok"


def test_step_warnings(ws: Any) -> None:
    """A step's trust-critical warning (W_UNITS_ASSUMED) is repeated once on the run's envelope, naming the steps,
    and survives detail=summary (it used to stay inside the step summaries)."""
    steps = {"a": {"op": "x.runtest.warner"}, "b": {"op": "x.runtest.warner", "with": {"v_mm": 2.0}}}
    env = envelope("design.run", detail="summary", steps=steps)
    assert env["ok"] and "verdict" not in env
    assert "W_UNITS_ASSUMED" in [w if isinstance(w, str) else w["code"] for w in env["warn"]]
    full = envelope("design.run", detail="full", steps=steps)
    (warn,) = [w for w in full["warn"] if w["code"] == "W_UNITS_ASSUMED"]
    assert "steps a, b" in warn["msg"]


def test_a_recipe_does_not_report_what_a_step_resolved(ws: Any) -> None:
    """A blocker beside a tagged part and a part cut in two lose nothing: the steps mark their warnings as resolved, and
    the recipe does not repeat them, as the same calls outside a recipe do not. A face that is really cut away is still
    reported."""
    box = call("model.tag", model="fixture:box", name="lid", select="box.top").models["out"]
    box = call("model.intent", model=box, kind="no_seam", targets=["lid"], save_as="part").models["out"]
    steps = {
        "blocker": {"op": "print.support_blocker", "with": {"model": box, "region": "box.bottom"}},
        "halves": {"op": "mesh.split", "with": {"model": box, "plane": "plane:z=10"}},
    }
    env = envelope("design.run", steps=steps, detail="full")
    assert [row[1] for row in env["data"]["steps"]["rows"]] == ["ok", "ok"]
    assert "lost" not in env["summary"] and not env.get("warn")
    tool = call("mesh.primitive", shape="box", size_mm=[40, 40, 10]).models["out"]
    tool = call("model.transform", model=tool, translate_mm=[0, 0, 30], save_as="tool").models["out"]
    steps["lower"] = {"op": "mesh.boolean", "with": {"a": "$halves.models.above", "b": tool, "op": "cut"}}
    env = envelope("design.run", steps=steps, detail="full")
    assert env["summary"].endswith("(tag lost, intent lost)")
    assert [w["msg"].split(": ", 1)[0] for w in env["warn"]] == ["steps lower", "steps lower"]


def test_a_failed_step_says_which_of_two_files_it_read(
    ws: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The project's part.stl is damaged and the current directory holds another file of that name. The error alone
    would send an agent to the wrong one."""
    start = tmp_path / "start"
    start.mkdir()
    for folder in (Path(ws.root), start):
        (folder / "part.stl").write_text("solid damaged", encoding="utf-8")
    monkeypatch.chdir(start)
    env = envelope("design.run", steps={"a": {"op": "io.read", "with": {"path": "part.stl"}}})
    assert env["verdict"] == "fail"
    (warn,) = env["warn"]
    assert warn["code"] == "W_FILE_SHADOWED" and warn["msg"].startswith("steps a: read the project's part.stl")


def test_candidates(ws: Any) -> None:
    """Whole-file validation names every problem in candidates rows (never cut by the 120-token error rule): a
    misspelt param whose value is a $ reference (materal), save on an op that produces no model (reported at
    steps.<id>.save, once), and a defaults key no step's op takes."""
    pipe = {
        "cadforai": 1,
        "name": "bad",
        "vars": {"m": "material:pla"},
        "defaults": {"materal": "material:petg"},
        "steps": {
            "tag": {
                "op": "model.tag",
                "with": {"model": "fixture:cube", "name": "lid", "select": "all", "modle": "$vars.m"},
            },
            "info": {"op": "check.regress", "save": "nothing"},
        },
    }
    with pytest.raises(CadError) as info:
        call("design.run", pipeline=pipe)
    err = info.value
    assert err.code == "E_PIPELINE_INVALID" and err.msg.startswith("3 problem(s)")
    rows = {(c["at"], c["problem"].split(" (")[0]) for c in err.candidates}
    assert rows == {
        ("steps.tag.with", "unknown param 'modle'"),
        ("steps.info.save", "check.regress produces no model; drop save"),
        ("defaults.materal", "no step's op takes this parameter"),
    }


def test_a_run_passes_only_on_what_it_checked(ws: Any) -> None:
    """Steps that only build or measure say nothing about the part, so such a run has no verdict. An assertion or a
    step with a verdict of its own does, and the reply counts how many were evaluated and how many hold."""
    plate = {"op": "mesh.primitive", "with": {"shape": "box", "size_mm": [10, 10, 10]}}
    plain = envelope("design.run", steps={"plate": plate})
    assert plain["ok"] and "verdict" not in plain and "checks" not in plain
    assert plain["summary"] == "1 steps: 1 ok, nothing checked"
    solid = {"plate": plate, "solid": {"op": "check.solid", "with": {"model": "$plate"}}}
    exact = {"plate": {**plate, "assert": ["volume_mm3 == 1000", "area_mm2 == 600"]}}
    heavy = {"mass": {"op": "measure.mass", "with": {"model": "$plate"}, "assert": ["mass_g <= 1"]}}
    for steps, held, judged, verdict in (
        (solid, 1, 1, "pass"),
        (exact, 2, 2, "pass"),
        ({**solid, **heavy}, 1, 2, "fail"),
        ({**solid, "late": {"op": "measure.mass", "with": {"model": "no_such_part"}}}, 1, 1, "fail"),
    ):
        env = envelope("design.run", steps=steps)
        assert env["verdict"] == verdict and env["summary"].startswith(verdict.upper())
        (row,) = env["checks"]["rows"]
        assert row[0] == "design.checks_passed" and row[2:4] == [held, judged]
        assert row[1] == ("pass" if held == judged else "fail")
    with stub_op("x.pipetest.near", fn=lambda **p: Result(data={"v_mm": 1.0}, verdict="warn")):
        near = envelope("design.run", steps={**solid, "near": {"op": "x.pipetest.near"}})
    assert near["verdict"] == "warn" and near["checks"]["rows"][0][1:4] == ["warn", 1, 2]


def test_outputs_and_null_verdict(ws: Any) -> None:
    """An output whose reference cannot be resolved is null with W_OUTPUT_UNRESOLVED naming it; a run in which no
    step ran (every step skipped by when) has no verdict (nothing was checked); a step error keeps the op's fix."""
    with stub_op("x.pipetest.ok", returns={"v_mm": 1.5}):
        env = envelope(
            "design.run",
            detail="full",
            pipeline={
                "cadforai": 1,
                "name": "outs",
                "steps": {"a": {"op": "x.pipetest.ok"}},
                "outputs": {"good": "$a.data.v_mm", "typo": "$a.data.vv_mm"},
            },
        )
        assert env["data"]["outputs"] == {"good": 1.5, "typo": None}
        (warn,) = env["warn"]
        assert warn["code"] == "W_OUTPUT_UNRESOLVED" and "outputs.typo" in warn["msg"]
        skipped = call(
            "design.run",
            steps={"a": {"op": "x.pipetest.ok", "when": "1 > 2"}, "b": {"op": "x.pipetest.ok", "with": {"x": "$a"}}},
        )
    assert skipped.verdict is None and skipped.summary.startswith("2 steps: 2 skipped")

    def boom(**params: Any) -> Any:
        raise CadError("E_GEOM_OP_FAILED", "the cut failed", "use a smaller cutter", param="x")

    with stub_op("x.pipetest.boom", fn=boom):
        res = call("design.run", steps={"a": {"op": "x.pipetest.boom"}})
    (failed,) = res.data["failed"]
    assert failed["fix"] == "use a smaller cutter" and failed["param"] == "x"


def test_plugins_list_refused_where_plugin_files_are_off(ws: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """A pipeline's plugins: list imports workspace files: where plugin files are off (CADFORAI_ALLOW_PLUGINS=0, as
    an HTTP server sets it) it is refused with E_SCRIPTS_DISABLED naming the pipeline, before the file is imported.
    Control: with plugin files on, the same file is imported, and its import error is E_PLUGIN."""
    from cad_for_ai.plugins.loader import forget_file

    extra = Path(ws.root) / "extra"
    extra.mkdir()
    plugin = extra / "pipeboom.py"
    plugin.write_text('raise RuntimeError("imported")\n', encoding="utf-8")
    pipeline = {
        "cadforai": 1,
        "name": "plug",
        "plugins": ["extra/pipeboom.py"],
        "steps": {"a": {"op": "x.pipetest.ok"}},
    }
    try:
        with stub_op("x.pipetest.ok", returns={"v_mm": 1.5}):
            with monkeypatch.context() as patched:
                patched.setenv("CADFORAI_ALLOW_PLUGINS", "0")
                with pytest.raises(CadError) as refused:
                    call("design.run", pipeline=pipeline)
            with pytest.raises(CadError) as imported:
                call("design.run", pipeline=pipeline)
    finally:
        forget_file(plugin)
    assert refused.value.code == "E_SCRIPTS_DISABLED" and refused.value.param == "pipeline"
    assert "extra/pipeboom.py" in refused.value.msg
    assert imported.value.code == "E_PLUGIN"
