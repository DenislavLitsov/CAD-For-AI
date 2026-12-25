"""Acceptance tests of design.run (sections 5.2 and 8.15).

Pipeline mechanics are tested with stand-in ops x.pipetest.* (testing.stub_op), so no other package's op runs;
the cache tests use this package's own cacheable ops (model.tag, model.intent on core fixtures).
"""

from __future__ import annotations

import json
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
from cad_for_ai.core.types import Length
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
