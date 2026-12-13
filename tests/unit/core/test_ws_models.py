"""The model store of section 4.11: content-addressed objects, name@vN versions (v<N>, hash prefixes, latest), the
default names of produced models (a creating op with roles add_a and zone saves hinge1-add_a and hinge1-zone, a
modifying op saves a new version of its input's name), and W_VERSION_RACE (trust-critical, with a retry patch) when
another process advanced the name between the op's read and its save. Models are the kernel's mesh fixtures
(fixture:cube is a 10 mm cube, fixture:box 10 x 20 x 30)."""

from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest

from cad_for_ai import call
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef, PosLength
from cad_for_ai.core.workspace import ModelHandle, Workspace, sanitize_name
from cad_for_ai.kernel import guards
from cad_for_ai.testing import fixture_model


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry


def _cube(size: int = 10) -> object:
    model, _ = fixture_model("cube", size_mm=size)
    return model


def test_save_resolve_and_load(ws: Workspace) -> None:
    a, b = _cube(10), _cube(20)
    h1 = ws.save(a, "block", op="test.op@1.0.0", result="r:00000001")
    assert isinstance(h1, ModelHandle) and str(h1) == "block@v1"
    assert h1.hash == a.version_hash() and h1.kind == "mesh"
    assert ws.save(a, "block", op="test.op@1.0.0", result=None) == h1  # the same content keeps its version
    h2 = ws.save(b, "block", op="test.op@1.0.0", result="r:00000002")
    assert str(h2) == "block@v2"
    assert ws.resolve("block") == h2 == ws.resolve("block@latest")
    assert ws.resolve("block@v1") == h1
    assert ws.resolve(f"block@{h1.hash[:8]}") == h1
    assert ws.load("block@v1").version_hash() == h1.hash
    assert ws.load(h2).bbox()[1][0] == pytest.approx(10.0)  # the 20 mm cube is centred on the z axis
    record = ws.names()["block"][0]
    assert record == {
        "v": 1,
        "hash": h1.hash,
        "kind": "mesh",
        "op": "test.op@1.0.0",
        "parent": None,
        "result": "r:00000001",
        "time": record["time"],
    }
    rows = ws.models()
    assert [(r["name"], r["v"]) for r in rows] == [("block", 1), ("block", 2)]
    assert ws.models(kind="brep") == []
    stem = ws.object_stem(h1.hash)
    assert stem.parent.name == h1.hash[:2]
    assert sorted(p.name.split(".", 1)[1] for p in stem.parent.glob(h1.hash + ".*")) == ["meta.json", "npz"]


def test_resolve_errors(ws: Workspace) -> None:
    ws.save(_cube(), "block", op="t", result=None)
    with pytest.raises(CadError) as info:
        ws.resolve("blok")
    assert info.value.code == "E_REF_NOT_FOUND" and info.value.did_you_mean == ("block",)
    with pytest.raises(CadError) as info:
        ws.resolve("block@v7")
    assert info.value.code == "E_REF_NOT_FOUND" and info.value.allowed == ("v1",)
    with pytest.raises(CadError) as info:
        ws.resolve("block@0123abcd")
    assert info.value.code == "E_REF_NOT_FOUND"
    with pytest.raises(CadError) as info:
        ws.resolve("missing/part.stl")
    assert info.value.code == "E_REF_NOT_FOUND"
    with pytest.raises(CadError) as info:
        ws.resolve("$plate")
    assert info.value.code == "E_REF_SYNTAX"
    with pytest.raises(CadError) as info:
        ws.save(_cube(), "Bad Name", op="t", result=None)
    assert info.value.code == "E_REF_SYNTAX" and info.value.retry == {"name": "bad_name"}


def test_hash_refs_reach_unnamed_objects(ws: Workspace) -> None:
    """name@<hash> also finds a stored object no version of the name lists (assembly parts load this way)."""
    model = _cube(12)
    h = ws.store_object(model)
    assert ws.has_object(h)
    handle = ws.resolve(f"part@{h[:10]}")
    assert handle.hash == h and handle.version is None and str(handle) == f"part@{h[:8]}"
    assert ws.load(handle).version_hash() == h


def test_sanitized_default_names() -> None:
    assert sanitize_name("Hinge 1") == "hinge_1"
    assert sanitize_name("3mf part") == "m3mf_part"
    assert len(sanitize_name("x" * 100)) == 64


def test_creating_op_roles_save_base_role_names(reg: Registry, ws: Workspace) -> None:
    """A creating op (no input model) with roles add_a and zone: the out model takes the feature id hinge1 (op short
    name "hinge", n = 1), the other roles <base>-<role> (4.11)."""

    @op("print.hinge", version="1.0.0", returns={"n": Metric("count", "roles")}, produces="mesh")
    def hinge(ctx: Ctx, size_mm: PosLength = 10.0) -> Result:
        """A fake hinge generator.

        Args:
            size_mm: cube size.
        """
        cube = _cube(int(size_mm))
        return Result(data={"n": 3}, models={"out": cube, "add_a": _cube(4), "zone": _cube(6)})

    env = call("print.hinge")
    assert env.ok, env.error
    assert env.models == {"out": "hinge1@v1", "add_a": "hinge1-add_a@v1", "zone": "hinge1-zone@v1"}
    assert sorted(ws.names()) == ["hinge1", "hinge1-add_a", "hinge1-zone"]
    assert ws.names()["hinge1-zone"][0]["result"] == env.id
    env = call("print.hinge", save_as="lid")
    assert env.models == {"out": "lid@v1", "add_a": "lid-add_a@v1", "zone": "lid-zone@v1"}


def test_modifying_op_saves_a_new_version_of_its_input(reg: Registry, ws: Workspace) -> None:
    saved: list[str] = []

    @op("mesh.fakegrow", version="1.0.0", returns={"x_mm": Metric("mm", "new max x")}, produces="mesh")
    def grow(ctx: Ctx, model: ModelRef, by_mm: PosLength = 1.0) -> Result:
        """Translate a model along x.

        Args:
            model: the model.
            by_mm: shift along x.
        """
        moved = ctx.load(model, "mesh").translate((by_mm, 0.0, 0.0))
        saved.append(ctx.save(moved))  # ctx.save returns the ref of the version it wrote
        return Result(data={"x_mm": moved.bbox()[1][0]})

    ws.save(_cube(), "plate", op="t", result=None)
    env = call("mesh.fakegrow", model="plate", by_mm=2)
    assert env.ok, env.error
    assert env.models == {"out": "plate@v2"} and saved == ["plate@v2"]
    assert env.data == {"x_mm": 7}
    entry = ws.names()["plate"][1]
    assert entry["parent"] == ws.resolve("plate@v1").hash and entry["op"] == "mesh.fakegrow@1.0.0"
    env = call("mesh.fakegrow", model="fixture:box", by_mm=1)
    assert env.models == {"out": "box@v1"}  # an input without a workspace name gives its fixture name


_ADVANCE = """
import sys
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.kernel.fixtures import get_fixture
model, _ = get_fixture("cube", size_mm=30)
print(Workspace(sys.argv[1]).save(model, "cube", op="other.process@1.0.0", result=None))
"""


def _advance(root: Path) -> str:
    """Another process saves a new version of `cube`."""
    out = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(_ADVANCE), str(root)],
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    return out.stdout.strip()


def test_version_race_at_workspace_level(ws: Workspace) -> None:
    first = ws.save(_cube(10), "cube", op="t", result=None)
    assert _advance(ws.root) == "cube@v2"
    with guards.collect_warnings() as warned:
        saved = ws.save(_cube(14), "cube", op="t", result=None, parent=first.hash)
    assert str(saved) == "cube@v3"  # the save still succeeds
    assert [w["code"] for w in warned] == ["W_VERSION_RACE"]
    assert warned[0]["retry"] == {"model": "cube@v1"}
    assert '{"model":"cube@v1"}' in warned[0]["msg"]  # rendered warnings show code and msg only
    with guards.collect_warnings() as warned:
        ws.save(_cube(16), "cube", op="t", result=None, parent=saved.hash)
    assert warned == []  # parent = latest: no race


def test_version_race_through_an_op(reg: Registry, ws: Workspace) -> None:
    """The op reads cube (v1); another process saves cube v2 while it runs; the op's save becomes v3 and warns."""

    @op("mesh.fakeslowgrow", version="1.0.0", returns={"x_mm": Metric("mm", "max x")}, produces="mesh")
    def slow(ctx: Ctx, model: ModelRef) -> Result:
        """Translate after another process moved the name.

        Args:
            model: the model.
        """
        loaded = ctx.load(model, "mesh")
        _advance(ctx.workspace.root)
        moved = loaded.translate((5.0, 0.0, 0.0))
        return Result(data={"x_mm": moved.bbox()[1][0]}, models={"out": moved})

    ws.save(_cube(10), "cube", op="t", result=None)
    env = call("mesh.fakeslowgrow", model="cube")
    assert env.ok, env.error
    assert env.models == {"out": "cube@v3"}
    assert env.data == {"x_mm": 10}  # computed from v1 (the version read), not from the v2 saved meanwhile
    assert [w["code"] for w in env.warn] == ["W_VERSION_RACE"]
    assert env.summary.endswith("(version moved)")
    rendered = json.loads(env.to_json("summary"))
    assert rendered["warn"] == ["W_VERSION_RACE"]  # trust-critical: kept at every detail level
    stored = ws.result(env.id)
    assert stored["warn"][0]["retry"] == {"model": "cube@v1"}
    assert ws.names()["cube"][2]["parent"] == ws.resolve("cube@v1").hash


def test_pinned_versions_feed_the_op(reg: Registry, ws: Workspace) -> None:
    """Step 5 pins the version a bare name resolved to: ctx.load reads it even when the name moves meanwhile."""
    seen: list[float] = []

    @op("measure.fakesize", version="1.0.0", returns={"x_mm": Metric("mm", "size")})
    def size(ctx: Ctx, model: ModelRef) -> dict:
        """Read a model's size after the name moved.

        Args:
            model: the model.
        """
        ctx.workspace.save(_cube(40), "cube", op="t", result=None)
        lo, hi = ctx.load(model).bbox()
        seen.append(hi[0] - lo[0])
        return {"x_mm": hi[0] - lo[0]}

    ws.save(_cube(10), "cube", op="t", result=None)
    assert call("measure.fakesize", model="cube").data == {"x_mm": 10}
    assert seen == [10.0]
    assert str(ws.resolve("cube")) == "cube@v2"


def test_index_store(ws: Workspace) -> None:
    index = ws.index("slices")
    assert index.get("plate") is None and list(index.keys()) == []
    index.put("plate", {"rid": "r:0123abcd", "printer": "printer:fdm_generic_0.4"})
    index.put("lid", 3)
    assert ws.index("slices").get("plate")["rid"] == "r:0123abcd"
    assert list(index.keys()) == ["lid", "plate"]
    assert index.delete("lid") and not index.delete("lid")
    assert index.items() == [("plate", {"rid": "r:0123abcd", "printer": "printer:fdm_generic_0.4"})]
    with pytest.raises(CadError):
        ws.index("Bad Name")
    with pytest.raises(CadError):
        index.put("x", object())


def test_an_assembly_loads_its_parts_from_the_workspace_it_was_loaded_from(tmp_path: Path, ws: Workspace) -> None:
    """An assembly saved in workspace A and loaded from A while workspace B is the current one (a session or job of
    another workspace, Envelope.model of a call with workspace=A) places its parts from A: Workspace.load_object
    binds the assembly to A, and evolve copies keep the binding. Without the binding the part would be looked up in
    B, where it does not exist (E_MODEL_LOAD)."""
    import numpy as np

    from cad_for_ai.core.workspace import using
    from cad_for_ai.kernel.asm import AsmModel, PartRef

    other = Workspace.find(explicit=tmp_path / "other")
    lid = other.save(_cube(10), "lid", op="t", result=None)
    asm = AsmModel(parts={"lid": PartRef(lid.hash, str(lid))}, placements={"lid": np.eye(4)})
    other.save(asm, "box", op="t", result=None)
    assert "lid" not in ws.names()  # the current workspace (CADFORAI_WORKSPACE) has no part named lid
    loaded = other.load("box")
    with using(ws):
        assert loaded.part_model("lid").version_hash() == lid.hash
        assert loaded.evolve(meta={"note": "copy"}).part_model("lid").version_hash() == lid.hash
    unbound = AsmModel(parts={"lid": PartRef(lid.hash, str(lid))}, placements={"lid": np.eye(4)})
    with using(ws), pytest.raises(CadError) as info:
        unbound.part_model("lid")  # an unbound assembly looks in the current workspace
    assert info.value.code == "E_MODEL_LOAD"
