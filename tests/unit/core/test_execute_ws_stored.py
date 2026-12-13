"""Stored results, call options and failures of the execution path (sections 4.1, 4.4, 4.12, 4.13, 5.1):

- the produced models of stored results (cache hits) load from the call's own workspace, never from a same-named
  model of the session's or discovered workspace (Envelope.model, Result.models);
- the cache key covers settings.unitless_files: a 10-unit STL cube is 10 mm read in mm and 254 mm read in inches
  (25.4 mm per inch), and a changed setting never serves the old result;
- a cache hit reports its own meta.ms; a tool whose version cannot be probed is keyed by its executable;
- malformed call options are usage errors (E_PARAM_TYPE / E_PARAM_RANGE naming the option), never internal ones;
- settings.budget_tokens is the default budget of str(env);
- an op calling sys.exit gives an E_INTERNAL envelope with a log; execute never raises;
- since= with a malformed id is E_REF_SYNTAX; name@v0 is not "removed by ws.gc".

Cacheable fake ops live in plugin files (origin file:, as in a workspace); ops defined in a test function never use
the cache. fixture:cube is a 10 mm cube."""

from __future__ import annotations

import json
import struct
import sys
import textwrap
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from cad_for_ai import call
from cad_for_ai.core import execute as execute_mod
from cad_for_ai.core.config import Settings
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.execute import CallOptions, execute
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.testing import fixture_model

PLUGIN = '''
from __future__ import annotations

import time

from cad_for_ai.kernel.fixtures import get_fixture
from cad_for_ai.plugin import Ctx, MeshIn, Metric, PosLength, Result, op


@op("x.fakestored.cube", version="1.0.0", returns={"size_mm": Metric("mm", "edge")}, produces="mesh")
def cube(size_mm: PosLength = 10.0) -> Result:
    """Make a cube.

    Args:
        size_mm: the edge.
    """
    model, _ = get_fixture("cube", size_mm=size_mm)
    return Result(data={"size_mm": size_mm}, models={"out": model})


@op("x.fakestored.edge", version="1.0.0", returns={"edge_mm": Metric("mm", "x extent")})
def edge(ctx: Ctx, model: MeshIn) -> dict:
    """The x extent of a mesh.

    Args:
        model: the mesh.
    """
    lo, hi = ctx.load(model, "mesh").bbox()
    return {"edge_mm": float(hi[0] - lo[0])}


@op("x.fakestored.nap", version="1.0.0", returns={"slept_s": Metric("s", "seconds slept")})
def nap(seconds: float = 0.1) -> dict:
    """Sleep, then report.

    Args:
        seconds: how long.
    """
    time.sleep(seconds)
    return {"slept_s": seconds}
'''


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    from cad_for_ai.plugins.loader import forget_file, load_file

    path = tmp_path / "plug" / "fakestored.py"
    path.parent.mkdir()
    path.write_text(textwrap.dedent(PLUGIN), encoding="utf-8")
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        record = load_file(path)
        assert record.status == "ok", record
        yield registry
    forget_file(path)


def _cube_stl(path: Path, size: float) -> Path:
    """A binary STL of an axis-aligned cube with edge `size` and no units (12 triangles)."""
    v = [(x, y, z) for x in (0, size) for y in (0, size) for z in (0, size)]
    faces = [
        (0, 2, 3), (0, 3, 1), (4, 5, 7), (4, 7, 6), (0, 1, 5), (0, 5, 4),
        (2, 6, 7), (2, 7, 3), (0, 4, 6), (0, 6, 2), (1, 3, 7), (1, 7, 5),
    ]  # fmt: skip
    data = bytearray(b"\0" * 80) + struct.pack("<I", len(faces))
    for a, b, c in faces:
        data += struct.pack("<3f", 0, 0, 0)
        for i in (a, c, b):
            data += struct.pack("<3f", *v[i])
        data += b"\0\0"
    path.write_bytes(bytes(data))
    return path


def test_models_of_cache_hits_load_from_the_calls_workspace(reg: Registry, ws: Workspace, tmp_path: Path) -> None:
    """The ws fixture's workspace B (CADFORAI_WORKSPACE, what discovery finds) holds "box", a 99 mm cube. The call
    runs with workspace=A and saves its 10 mm cube as box@v1 there; fresh and cached envelopes give A's cube."""
    big, _ = fixture_model("cube", size_mm=99)
    ws.save(big, "box", op="test", result=None)
    a = tmp_path / "a"
    first = call("x.fakestored.cube", size_mm=10, save_as="box", workspace=str(a))
    again = call("x.fakestored.cube", size_mm=10, save_as="box", workspace=str(a))
    assert again.meta["cached"] is True and again.models == {"out": "box@v1"}
    a_box = Workspace.find(explicit=a).resolve("box")
    for env in (first, again):
        lo, hi = env.model().bbox()
        assert hi[0] - lo[0] == pytest.approx(10.0)
        assert env.model().version_hash() == a_box.hash
    assert again.unwrap().models["out"].version_hash() == a_box.hash  # Result.models loads on access
    assert ws.resolve("box").hash != a_box.hash


def test_the_unit_of_unitless_files_is_part_of_the_key(reg: Registry, ws: Workspace) -> None:
    """A 10-unit STL cube: 10 mm with unitless_files "mm" (the default), 10 x 25.4 = 254 mm with "in"."""
    _cube_stl(ws.root / "part.stl", 10.0)
    first = call("x.fakestored.edge", model="part.stl")
    assert first.data == {"edge_mm": 10}
    assert call("x.fakestored.edge", model="part.stl").meta["cached"] is True
    (ws.root / "cadforai.json").write_text(json.dumps({"settings": {"unitless_files": "in"}}), encoding="utf-8")
    inches = call("x.fakestored.edge", model="part.stl")
    assert inches.meta.get("cached") is False and inches.id != first.id
    assert inches.data == {"edge_mm": 254}
    assert "read as in" in inches.warn[0]["msg"]


def test_a_reader_outside_a_call_sees_the_workspace_settings(reg: Registry, ws: Workspace, tmp_path: Path) -> None:
    """A registered reader honours ctx.settings.unitless_files (as WP-io's unitless readers do). With "in" in
    cadforai.json, a load outside any call (cad.load, Envelope.model) reads 10 units as 254 mm, and the import it
    indexes is the one a later op call reuses: 254 mm again, from one reader run."""
    from cad_for_ai.plugins.loader import forget_file, load_file

    (ws.root / "cadforai.json").write_text(json.dumps({"settings": {"unitless_files": "in"}}), encoding="utf-8")
    reader = tmp_path / "plug" / "fakereader.py"
    reader.write_text(
        textwrap.dedent(
            """
            from __future__ import annotations

            from pathlib import Path

            from cad_for_ai.kernel.stl import read_stl
            from cad_for_ai.plugin import Ctx, reader

            SCALE = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "ft": 304.8}
            SEEN: list = []


            @reader("fakestl", exts=[".fakestl"], produces=["mesh"], units="none")
            def read(path: Path, *, units: str | None, ctx: Ctx, **opts: object) -> object:
                unit = units or ctx.settings.unitless_files
                SEEN.append(unit)
                return read_stl(path, scale=SCALE[unit])
            """
        ),
        encoding="utf-8",
    )
    assert load_file(reader).status == "ok"
    try:
        _cube_stl(ws.root / "part.fakestl", 10.0)
        model = ws.load("part.fakestl")
        lo, hi = model.bbox()
        assert hi[0] - lo[0] == pytest.approx(254.0)
        env = call("x.fakestored.edge", model="part.fakestl")
        assert env.data == {"edge_mm": 254}
        assert sys.modules["cadforai_ws_plugins.fakereader"].SEEN == ["in"]
    finally:
        forget_file(reader)


def test_a_cache_hit_reports_its_own_time(reg: Registry, ws: Workspace) -> None:
    """meta.ms at detail=full: the first run sleeps 1 s (>= 1000 ms); the hit does not sleep, so it is far below."""
    first = json.loads(str(call("x.fakestored.nap", seconds=1.0, detail="full")))
    assert first["meta"]["ms"] >= 1000
    hit = json.loads(str(call("x.fakestored.nap", seconds=1.0, detail="full")))
    assert hit["meta"]["cached"] is True and hit["meta"]["ms"] < 1000


def test_a_tool_without_a_version_is_keyed_by_its_executable(tmp_path: Path) -> None:
    """When the version probe finds nothing, the executable's size and mtime_ns key the call: replacing the
    program changes the key's tool entry."""
    from cad_for_ai.core.extensions import forget_extension
    from cad_for_ai.core.tools import ToolAdapter, register_tool

    exe = tmp_path / "faketool.bin"
    exe.write_bytes(b"version one")

    class NoVersion(ToolAdapter):
        name = "fakenoversion"

        def find(self, settings: Any) -> Path | None:
            return exe

        def version(self, exe: Path) -> str:
            return "unknown"

    register_tool(NoVersion)
    try:
        spec = SimpleNamespace(requires=("tool:fakenoversion",))
        before = execute_mod._tool_extra(spec, Settings())["tool:fakenoversion"]  # type: ignore[arg-type]
        assert before.startswith("unknown:11:")
        exe.write_bytes(b"version two, rebuilt")
        after = execute_mod._tool_extra(spec, Settings())["tool:fakenoversion"]  # type: ignore[arg-type]
        assert after.startswith("unknown:20:") and after != before
    finally:
        forget_extension("tool", "fakenoversion")


@pytest.mark.parametrize(
    ("option", "value", "code"),
    [
        ("timeout_s", "abc", "E_PARAM_TYPE"),
        ("timeout_s", 0, "E_PARAM_RANGE"),
        ("timeout_s", float("nan"), "E_PARAM_RANGE"),
        ("budget_tokens", "abc", "E_PARAM_TYPE"),
        ("budget_tokens", 0, "E_PARAM_RANGE"),
        ("detail", "bogus", "E_PARAM_RANGE"),
        ("fields", 7, "E_PARAM_TYPE"),
        ("cache", "no", "E_PARAM_TYPE"),
        ("since", 5, "E_PARAM_TYPE"),
    ],
)
def test_malformed_call_options_are_usage_errors(
    reg: Registry, ws: Workspace, option: str, value: Any, code: str
) -> None:
    env = execute("x.fakestored.nap", {"seconds": 0.0}, CallOptions(**{option: value}))
    assert not env.ok and env.error.code == code and env.error.param == option
    json.loads(str(env))  # the error envelope renders (with the default detail and budget)


def test_settings_budget_tokens_is_the_default_budget(reg: Registry, ws: Workspace) -> None:
    """str(env) renders within settings.budget_tokens when the call names no budget: with 40 in cadforai.json the
    envelope is the one budget_tokens=40 gives (the metrics move to "more"), not the one of the package default
    600 (all thirty metrics in data)."""

    @op("calc.fakemany", version="1.0.0", returns={f"m{i:02d}_mm": Metric("mm", f"metric {i}") for i in range(30)})
    def many() -> dict:
        """Thirty metrics.

        Args:
        """
        return {f"m{i:02d}_mm": float(i) for i in range(30)}

    default = str(call("calc.fakemany"))
    (ws.root / "cadforai.json").write_text(json.dumps({"settings": {"budget_tokens": 40}}), encoding="utf-8")
    from_settings = str(call("calc.fakemany"))
    explicit = str(call("calc.fakemany", budget_tokens=40))
    assert from_settings == explicit != default
    assert len(json.loads(default)["data"]) == 30 and json.loads(from_settings).get("more")


def test_an_op_calling_sys_exit_gives_an_internal_error(reg: Registry, ws: Workspace) -> None:
    @op("calc.fakequit", version="1.0.0", returns={"n": Metric("count", "never")})
    def quit_op(code: int = 3) -> dict:
        """Call sys.exit (a plugin or library may).

        Args:
            code: the exit code.
        """
        sys.exit(code)

    for code in (0, 3):
        env = execute("calc.fakequit", {"code": code})
        assert not env.ok and env.error.code == "E_INTERNAL" and "sys.exit" in env.error.msg
        assert env.error.log and (ws.root / env.error.log).is_file()


def test_malformed_since_ids_and_versions_that_never_existed(reg: Registry, ws: Workspace) -> None:
    env = call("x.fakestored.nap", seconds=0.0, since="r:zz")
    assert env.error.code == "E_REF_SYNTAX" and env.error.param == "since"
    env = call("x.fakestored.nap", seconds=0.0, since="r:0123abcd")
    assert env.error.code == "E_REF_NOT_FOUND"
    for size in (1, 2):
        cube, _ = fixture_model("cube", size_mm=size)
        ws.save(cube, "bracket", op="test", result=None)
    with pytest.raises(CadError) as info:
        ws.resolve("bracket@v0")
    assert "does not exist" in info.value.msg and "gc" not in info.value.msg
    assert ws.gc(keep_versions=1, grace_s=0.0)["versions_removed"] == 1
    with pytest.raises(CadError) as info:
        ws.resolve("bracket@v1")
    assert "removed by ws.gc" in info.value.msg
