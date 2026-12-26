"""The Python API of section 4.1: cad.call never raises, call options, sessions, the ops proxy with real signatures,
show of results, the workspace, models and jobs, save of kernel models and foreign objects ("name@vN"), load, and
the testing helpers call and envelope. Fake ops live in a temporary registry; every test has its own workspace."""

from __future__ import annotations

import inspect
import json
from collections.abc import Iterator
from pathlib import Path

import pytest

import cad_for_ai as cad
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.execute import set_session
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.types import Length, PosLength
from cad_for_ai.testing import call as tcall
from cad_for_ai.testing import envelope


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):

        @op(
            "calc.fakeadd",
            version="1.1.0",
            returns={"sum_mm": Metric("mm", "a + b", priority=0), "big": Metric("count", "list", "list", priority=2)},
        )
        def add(a_mm: Length, b_mm: Length = 1.0) -> dict:
            """Add two lengths.

            Args:
                a_mm: first length.
                b_mm: second length.
            """
            return {"sum_mm": a_mm + b_mm, "big": list(range(20))}

        @op("calc.fakefail", version="1.0.0", returns={"x_mm": Metric("mm", "x")})
        def fail(ctx: Ctx, x_mm: PosLength = 1.0) -> dict:
            """Always fails.

            Args:
                x_mm: ignored.
            """
            raise CadError("E_GEOM_EMPTY", "nothing left", "check the inputs")

        yield registry
    set_session(None, {})


def test_call_never_raises_and_carries_options(reg: Registry) -> None:
    env = cad.call("calc.fakeadd", a_mm="1 in", b_mm=0.6)
    assert env.ok
    assert env.op == "calc.fakeadd@1.1.0"
    assert env.data["sum_mm"] == 26
    assert env.meta["converted"] == ["a_mm: 1 in -> 25.4"]
    assert env.unwrap().data["sum_mm"] == pytest.approx(26.0)
    assert json.loads(env.to_json("summary")) == {
        "ok": True,
        "op": "calc.fakeadd@1.1.0",
        "id": env.id,
        "summary": "sum_mm 26",
    }
    failed = cad.call("calc.fakefail")
    assert not failed.ok and failed.error.code == "E_GEOM_EMPTY"
    with pytest.raises(CadError):
        failed.unwrap()
    summary = cad.call("calc.fakeadd", a_mm=1, detail="summary")
    assert str(summary) == summary.to_json("summary")
    projected = cad.call("calc.fakeadd", a_mm=1, fields=["sum_mm"])
    assert json.loads(str(projected)) == {
        "ok": True,
        "op": "calc.fakeadd@1.1.0",
        "id": projected.id,
        "data": {"sum_mm": 2},
    }
    assert cad.call("calc.fakeadd", a_mm=1, timeout_s=5).ok
    assert cad.call("calc.fakeadd", a_mm=1, budget_tokens=20).ok


def test_session_sets_defaults(reg: Registry, tmp_path: Path) -> None:
    sess = cad.session(tmp_path, b_mm=10)
    assert sess.workspace == tmp_path.resolve()
    assert dict(sess.defaults) == {"b_mm": 10}
    assert cad.call("calc.fakeadd", a_mm=1).data["sum_mm"] == 11
    assert cad.call("calc.fakeadd", a_mm=1, b_mm=2).data["sum_mm"] == 3


def test_ops_proxy_carries_the_real_signature(reg: Registry) -> None:
    assert "calc" in dir(cad.ops)
    assert "fakeadd" in dir(cad.ops.calc)
    fn = cad.ops.calc.fakeadd
    params = inspect.signature(fn).parameters
    assert list(params)[:2] == ["a_mm", "b_mm"]
    assert params["b_mm"].default == 1.0
    assert "detail" in params and params["detail"].kind is inspect.Parameter.KEYWORD_ONLY
    assert fn.__doc__.startswith("Add two lengths.")
    assert fn(a_mm=2, b_mm=3).data["sum_mm"] == 5
    with pytest.raises(AttributeError):
        cad.ops.calc.nothing  # noqa: B018
    assert isinstance(cad.ops, cad.OpsProxy)


def test_show_reads_stored_digits_and_zero_based_indices(reg: Registry) -> None:
    env = cad.call("calc.fakeadd", a_mm=0.23456789012345)
    exact = env.unwrap().data["sum_mm"]
    assert env.data["sum_mm"] != exact
    for query in [(env.id, "data.sum_mm"), (env.id + ".data.sum_mm",)]:
        assert json.loads(cad.show(*query)["text"]) == exact
    assert json.loads(cad.show(env.id)["text"])["data"]["sum_mm"] == exact
    assert json.loads(cad.show(env.id, "data.big.12")["text"]) == 12
    for path in ("data.big.-1", "data.big.20", "data.big.x", "data.big." + "1" * 10000, "op.2", "metrics", "key"):
        with pytest.raises(CadError, match="E_REF_NOT_FOUND"):
            cad.show(env.id, path)


def test_show_long_table_preserves_all_pages_and_can_read_an_individual_cell(ws) -> None:
    rid = "r:feedff01"
    rows = [[i, [i / 317, i / 11, 1e-14 * i]] for i in range(400)]
    table = {"cols": ["i", "force_n"], "rows": rows}
    ws.store_result(rid, {"ok": True, "op": "test.values", "id": rid, "data": {"applied": table}})
    first = cad.show(rid, "data.applied")
    assert first["pages"] > 2 and len(first["text"]) == 4000
    parts = [cad.show(rid, "data.applied", i)["text"] for i in range(first["pages"])]
    assert json.loads("".join(parts)) == table
    last = cad.show(rid, "data.applied.rows.399.1.2")
    assert last["pages"] == 1 and json.loads(last["text"]) == rows[399][1][2]
    named = cad.show(rid, "data.applied.rows.399.force_n.2")
    assert named["text"] == last["text"]
    for path in ("rows.400.force_n", "rows.0.wrong", "rows.1.force_n.3", "rows.force_n.1"):
        with pytest.raises(CadError, match="E_REF_NOT_FOUND"):
            cad.show(rid, "data.applied." + path)


def test_show_pages_the_full_result(reg: Registry) -> None:
    env = cad.call("calc.fakeadd", a_mm=1)
    page = cad.show(env.id)
    assert page["pages"] == 1 and page["page"] == 0
    full = json.loads(page["text"])
    assert full["data"]["big"] == list(range(20))  # priority 2 metrics appear at full detail
    assert json.loads(cad.show(env.id, "data.sum_mm")["text"]) == 2
    with pytest.raises(CadError):
        cad.show(env.id, "data.nothing")
    with pytest.raises(CadError):
        cad.show(env.id, page=3)
    report = cad.show("ws")
    assert (report["ref"], report["pages"]) == ("ws", 1)
    info = json.loads(report["text"])
    assert set(info) == {"root", "default", "models", "versions", "results", "cache_mb", "jobs_running"}
    assert info["results"] >= 1 and info["models"] == 0  # the call above stored its result, no model yet
    assert json.loads(cad.show("ws", "results")["text"]) == info["results"]
    with pytest.raises(CadError) as err:
        cad.show("ws", "nothing")
    assert err.value.code == "E_REF_NOT_FOUND"
    with pytest.raises(CadError) as err:
        cad.show("j:0123abcd")
    assert err.value.code == "E_REF_NOT_FOUND"  # no such job in this workspace


def test_save_load_and_show_models(reg: Registry) -> None:
    """cad.save returns "name@vN" (4.1) for a kernel Model and for foreign objects. Closed forms: the 10 mm cube
    fixture has volume 10^3 = 1000 mm3; manifold3d's 10 x 20 x 30 box 6000 mm3; trimesh's 1 x 2 x 3 box 6 mm3."""
    import manifold3d
    import trimesh

    from cad_for_ai.testing import fixture_model

    cube, exact = fixture_model("cube", size_mm=10)
    assert exact["volume_mm3"] == 1000
    assert cad.save(cube, "cube_copy") == "cube_copy@v1"
    assert cad.save(cube, "cube_copy") == "cube_copy@v1"  # the latest version's content again: no new version
    assert cad.load("cube_copy").volume_mm3() == pytest.approx(1000.0, rel=1e-9)

    box = manifold3d.Manifold.cube((10, 20, 30))
    assert cad.save(box, "box", tags={"base": "faces(min=z)"}) == "box@v1"
    loaded = cad.load("box@v1")
    assert loaded.kind == "mesh" and loaded.volume_mm3() == pytest.approx(6000.0, rel=1e-9)
    assert dict(loaded.tags) == {"base": "faces(min=z)"}
    assert "box.top" in loaded.names.names() and "box.side[+x]" in loaded.names.names()
    shown = cad.show("box")
    assert (shown["ref"], shown["name"], shown["version"], shown["kind"]) == ("box@v1", "box", 1, "mesh")
    assert shown["hash"] == loaded.version_hash()
    assert cad.show("box", "tags") == {"ref": "box@v1", "tags": {"base": "faces(min=z)"}}
    assert cad.show("box", "intents") == {"ref": "box@v1", "intents": []}

    closed = trimesh.creation.box(extents=(1, 2, 3))
    assert cad.save(closed, "tbox", feature="block") == "tbox@v1"
    tbox = cad.load("tbox")
    assert tbox.kind == "mesh" and tbox.volume_mm3() == pytest.approx(6.0, rel=1e-9)
    assert "block.top" in tbox.names.names()
    open_tri = trimesh.Trimesh(vertices=[[0, 0, 0], [1, 0, 0], [0, 1, 0]], faces=[[0, 1, 2]], process=False)
    assert cad.save(open_tri, "tri") == "tri@v1"
    assert cad.load("tri").kind == "surface"  # an open triangle set is not a solid

    # the box, the same a second time over half of it, and one of 1 mm3 beside them that is inside out: 9 + 1 mm3
    small = trimesh.creation.box(extents=(1, 1, 1)).apply_translation((9, 0, 0))
    small.invert()
    heap = trimesh.util.concatenate([closed, closed.copy().apply_translation((0.5, 0, 0)), small])
    with pytest.warns(
        match="heap: 1 body is inside out, turned round: 1 mm3 at .* 2 bodies overlap, united: 6 .* 6 mm3"
    ):
        cad.save(heap, "heap")
    assert cad.load("heap").kind == "mesh" and cad.load("heap").volume_mm3() == pytest.approx(10.0, rel=1e-9)

    info = json.loads(cad.show("ws")["text"])
    assert (info["models"], info["versions"]) == (5, 5)


def test_show_of_a_recorded_job(reg: Registry) -> None:
    """show("j:ID") is the job's status; path "result" its final envelope (a failed job: its error). The job files
    of 5.3 are written directly, so no runner process starts."""
    from cad_for_ai.core.workspace import Workspace

    root = Workspace.find().root
    jobs = root / ".cadforai" / "jobs" / "j-0123abcd"
    jobs.mkdir(parents=True)
    status = {
        "id": "j:0123abcd",
        "state": "failed",
        "op": "calc.fakefail",
        "error": {"code": "E_GEOM_EMPTY", "msg": "nothing left", "fix": "check the inputs"},
    }
    (jobs / "status.json").write_text(json.dumps(status), encoding="utf-8")
    shown = cad.show("j:0123abcd")
    assert (shown["id"], shown["state"], shown["op"]) == ("j:0123abcd", "failed", "calc.fakefail")
    final = cad.show("j:0123abcd", "result")
    assert final["ok"] is False and final["error"]["code"] == "E_GEOM_EMPTY"
    with pytest.raises(CadError) as err:
        cad.show("j:0123abcd", "log")
    assert err.value.code == "E_PARAM_TYPE" and err.value.allowed == ("result",)


def test_save_and_load_errors(reg: Registry) -> None:
    from cad_for_ai.testing import fixture_model

    cube, _ = fixture_model("cube")
    cases = [
        ((object(), "thing"), {}, "E_PARAM_TYPE"),
        ((cube, "Bad Name"), {}, "E_REF_SYNTAX"),
        ((cube, "thing"), {"tags": {"Bad": "all"}}, "E_PARAM_TYPE"),
        ((cube, "thing"), {"tags": {"mount": "faces(("}}, "E_REF_SYNTAX"),
        ((cube, "thing"), {"feature": "Bad"}, "E_PARAM_TYPE"),
    ]
    for args, kwargs, code in cases:
        with pytest.raises(CadError) as err:
            cad.save(*args, **kwargs)
        assert err.value.code == code, (args, kwargs)
    with pytest.raises(CadError) as err:
        cad.save(cube, "Bad Name")
    assert err.value.retry == {"name": "bad_name"}
    with pytest.raises(CadError):
        cad.load("Bad Ref")
    with pytest.raises(CadError) as err:
        cad.show("nothing_here")
    assert err.value.code == "E_REF_NOT_FOUND"
    cad.save(cube, "cube_copy")
    with pytest.raises(CadError) as err:
        cad.show("cube_copy", "colour")
    assert err.value.code == "E_PARAM_TYPE" and "tags" in err.value.allowed


def test_testing_call_and_envelope(reg: Registry) -> None:
    assert tcall("calc.fakeadd", a_mm=1).data["sum_mm"] == 2.0
    with pytest.raises(CadError) as info:
        tcall("calc.fakefail")
    assert info.value.code == "E_GEOM_EMPTY"
    env = envelope("calc.fakeadd", a_mm=1)
    assert env["data"] == {"sum_mm": 2}
    assert env["more"] == ["data.big"]
    assert envelope("calc.fakeadd", detail="summary", a_mm=1)["summary"] == "sum_mm 2"
