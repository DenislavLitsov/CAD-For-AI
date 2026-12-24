"""The result cache through the execution path (section 4.12, acceptance 8.1 Cache): an identical call returns the
same id with cached=true; touching an input file keeps the key, changing one byte changes it; editing a fake op
module's source changes its result id; editing a table read through ctx.table, editing a nested op and deleting a
produced file each turn a hit into a miss; cache=false runs get distinct ids; nondeterministic hits warn
W_CACHED_NONDETERMINISTIC. The fake ops live in module files loaded like workspace plugins (origin
file:<path>#<sha8>, digest = the file's sha256); ops defined in test functions (origin local) never use the cache."""

from __future__ import annotations

import json
import os
import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest

from cad_for_ai import call
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.result import Result
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.plugins import loader
from cad_for_ai.testing import stub_op

_LOADED: set[Path] = set()


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry
    for path in _LOADED:
        loader.forget_file(path)
    _LOADED.clear()


def _load(path: Path) -> None:
    _LOADED.add(path)
    record = loader.load_file(path)
    assert record.status == "ok", record


def _plugin(folder: Path, stem: str, source: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{stem}.py"
    path.write_text(textwrap.dedent(source), encoding="utf-8")
    _load(path)
    return path


HEADER = """
from __future__ import annotations

from pathlib import Path

from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import FileIn, Length, ProfileRef
"""

SCALE = (
    HEADER
    + '''
@op("x.fakecache.scale", version="1.0.0", returns={"y_mm": Metric("mm", "twice the value")})
def scale(value_mm: Length = 1.0) -> dict:
    """Double a length.

    Args:
        value_mm: the length.
    """
    return {"y_mm": 2 * value_mm}
'''
)


def test_identical_calls_hit_and_an_edited_op_module_gets_a_new_id(reg: Registry, ws: Workspace) -> None:
    path = _plugin(ws.root / "cadforai_plugins", "fakecache", SCALE)
    first = call("x.fakecache.scale", value_mm=2)
    assert first.ok, first.error
    assert first.meta.get("cached") is False
    second = call("x.fakecache.scale", value_mm="0.2 cm")
    assert second.id == first.id and second.meta["cached"] is True
    assert second.meta["converted"] == ["value_mm: 0.2 cm -> 2"]  # this call's conversions, not the stored ones
    assert json.loads(second.to_json("summary"))["meta"] == {"cached": True}  # at every detail level
    assert json.loads(str(call("x.fakecache.scale", value_mm=2, fields=["y_mm"])))["meta"] == {"cached": True}
    other = call("x.fakecache.scale", value_mm=3)
    assert other.id != first.id and other.meta.get("cached") is False
    path.write_text(path.read_text(encoding="utf-8") + "\n# edited without a version bump\n", encoding="utf-8")
    _load(path)
    edited = call("x.fakecache.scale", value_mm=2)
    assert edited.ok and edited.id != first.id and edited.meta.get("cached") is False
    assert edited.data == first.data


def test_cache_distinguishes_implicit_and_explicit_profiles(reg: Registry, ws: Workspace) -> None:
    """A tool can choose a process-specific material only when the user omitted the profile."""
    from cad_for_ai.core.execute import cache_status

    _plugin(
        ws.root / "cadforai_plugins",
        "fakeprofile",
        HEADER
        + '''
@op("x.fakecache.profile", version="1.0.0", returns={"defaulted": Metric("bool", "used configured default")})
def profile(ctx, material: ProfileRef | None = None) -> dict:
    """Check whether the profile came from the workspace.

    Args:
        material: the selected material.
    """
    return {"defaulted": "material" in ctx.defaulted}
''',
    )
    op_name = "x.fakecache.profile"
    explicit = {"material": "material:pla"}
    implicit = call(op_name)
    assert implicit.ok and implicit.data == {"defaulted": True}
    assert cache_status(op_name, {})[0] is True
    assert cache_status(op_name, explicit)[0] is False
    chosen = call(op_name, **explicit)
    assert chosen.ok and chosen.data == {"defaulted": False}
    assert implicit.id != chosen.id
    for params, original in ((explicit, chosen), ({}, implicit)):
        hit = call(op_name, **params)
        assert hit.meta["cached"] and hit.id == original.id and hit.data == original.data


def test_cache_false_runs_get_distinct_ids(reg: Registry, ws: Workspace) -> None:
    _plugin(ws.root / "cadforai_plugins", "fakecache", SCALE)
    ids = {call("x.fakecache.scale", value_mm=2, cache=False).id for _ in range(3)}
    assert len(ids) == 3
    cached = call("x.fakecache.scale", value_mm=2)
    assert cached.id not in ids and cached.meta.get("cached") is False  # fresh runs never wrote the cache
    counter = json.loads((ws.state / "workspace.json").read_text(encoding="utf-8"))["run_counter"]
    assert counter == 3


COUNT = (
    HEADER
    + '''
@op("x.fakecache.count", version="1.0.0", returns={"n": Metric("count", "bytes")})
def count(ctx, path: FileIn) -> dict:
    """Count a file's bytes.

    Args:
        path: the file.
    """
    return {"n": len(Path(ctx.workspace.file_path(path)).read_bytes())}
'''
)


def test_touching_an_input_keeps_the_key_and_a_changed_byte_changes_it(reg: Registry, ws: Workspace) -> None:
    _plugin(ws.root / "cadforai_plugins", "fakecount", COUNT)
    data = ws.root / "data.bin"
    data.write_bytes(b"abcdef")
    first = call("x.fakecache.count", path="data.bin")
    assert first.data == {"n": 6}
    st = data.stat()
    os.utime(data, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))  # touched: same bytes, new mtime
    touched = call("x.fakecache.count", path="data.bin")
    assert touched.id == first.id and touched.meta["cached"] is True
    data.write_bytes(b"abcdeX")  # one byte changed, same size
    changed = call("x.fakecache.count", path="data.bin")
    assert changed.id != first.id and changed.meta.get("cached") is False


LOOKUP = (
    HEADER
    + '''
@op("x.fakecache.lookup", version="1.0.0", returns={"pitch_mm": Metric("mm", "pitch")})
def lookup(ctx, size: str = "M3") -> dict:
    """Read one row of a std table.

    Args:
        size: thread size.
    """
    return {"pitch_mm": ctx.table("fake_pitches", size)["pitch_mm"]}
'''
)


def _table(ws: Workspace, pitch: float) -> None:
    folder = ws.root / "cadforai_profiles" / "std"
    folder.mkdir(parents=True, exist_ok=True)
    rows = {"cols": ["size", "pitch_mm"], "rows": [["M3", pitch], ["M4", 0.7]]}
    (folder / "fake_pitches.json").write_text(json.dumps(rows), encoding="utf-8")


def test_editing_a_table_read_through_ctx_table_turns_a_hit_into_a_miss(reg: Registry, ws: Workspace) -> None:
    _plugin(ws.root / "cadforai_plugins", "fakelookup", LOOKUP)
    _table(ws, 0.5)
    first = call("x.fakecache.lookup")
    assert first.data == {"pitch_mm": 0.5}
    assert list(ws.result(first.id)["deps"]) == ["table:fake_pitches"]  # recorded with its digest
    assert call("x.fakecache.lookup").meta["cached"] is True
    _table(ws, 0.55)
    edited = call("x.fakecache.lookup")
    assert edited.meta.get("cached") is False
    assert edited.data == {"pitch_mm": 0.55}
    assert edited.id != first.id and ws.result(first.id)["data"] == {"pitch_mm": 0.5}  # an id stands for one answer
    again = call("x.fakecache.lookup")
    assert again.meta["cached"] is True and again.id == edited.id


ARTIFACT = (
    HEADER
    + '''
@op("x.fakecache.report", version="1.0.0", returns={"n": Metric("count", "rows")})
def report(ctx, rows: int = 3) -> Result:
    """Write a report file.

    Args:
        rows: number of rows.
    """
    rel = ctx.artifact("report", {"rows": list(range(rows))})
    return Result(data={"n": rows}, files={"report": rel})
'''
)


def test_deleting_a_produced_file_turns_a_hit_into_a_miss(reg: Registry, ws: Workspace) -> None:
    _plugin(ws.root / "cadforai_plugins", "fakereport", ARTIFACT)
    first = call("x.fakecache.report")
    produced = ws.root / first.files["report"]
    assert produced.is_file()
    assert call("x.fakecache.report").meta["cached"] is True
    produced.unlink()
    again = call("x.fakecache.report")
    assert again.meta.get("cached") is False and again.id == first.id
    assert produced.is_file()  # produced again
    produced.write_text("{}", encoding="utf-8")  # changed content also invalidates
    assert call("x.fakecache.report").meta.get("cached") is False


PARENT = (
    HEADER
    + '''
@op("x.fakecache.parent", version="1.0.0", returns={"y_mm": Metric("mm", "leaf value + 1")})
def parent(ctx, value_mm: Length = 1.0) -> dict:
    """Call a nested op.

    Args:
        value_mm: the value handed to the leaf.
    """
    return {"y_mm": ctx.call("x.fakecache.leaf", value_mm=value_mm).data["y_mm"] + 1}
'''
)

LEAF = (
    HEADER
    + '''
@op("x.fakecache.leaf", version="1.0.0", returns={"y_mm": Metric("mm", "value x factor")})
def leaf(value_mm: Length = 1.0) -> dict:
    """Multiply by a factor.

    Args:
        value_mm: the value.
    """
    return {"y_mm": FACTOR * value_mm}

FACTOR = 2
'''
)


def test_editing_a_nested_op_turns_the_callers_hit_into_a_miss(reg: Registry, ws: Workspace) -> None:
    folder = ws.root / "cadforai_plugins"
    _plugin(folder, "fakeparent", PARENT)
    leaf = _plugin(folder, "fakeleaf", LEAF)
    first = call("x.fakecache.parent", value_mm=3)
    assert first.data == {"y_mm": 7}
    deps = ws.result(first.id)["deps"]
    assert set(deps) == {"op:x.fakecache.leaf@1.0.0"}
    assert call("x.fakecache.parent", value_mm=3).meta["cached"] is True
    # Force an equal-size change within the same bytecode-cache timestamp.
    before = leaf.stat()
    leaf.write_bytes(leaf.read_bytes().replace(b"FACTOR = 2", b"FACTOR = 3"))
    os.utime(leaf, ns=(before.st_atime_ns, before.st_mtime_ns))
    _load(leaf)
    edited = call("x.fakecache.parent", value_mm=3)
    assert edited.meta.get("cached") is False
    assert edited.data == {"y_mm": 10}


def test_a_stubbed_nested_op_is_never_cached(reg: Registry, ws: Workspace) -> None:
    """A result that depends on a stub (testing.stub_op) cannot be validated later, so it is not cached."""
    _plugin(ws.root / "cadforai_plugins", "fakeparent", PARENT)
    with stub_op("x.fakecache.leaf", returns={"y_mm": 4.0}):
        assert call("x.fakecache.parent").data == {"y_mm": 5}
    with stub_op("x.fakecache.leaf", returns={"y_mm": 9.0}):
        again = call("x.fakecache.parent")
    assert again.data == {"y_mm": 10} and again.meta.get("cached") is False


NONDET = (
    HEADER
    + '''
@op("x.fakecache.slicer", version="1.0.0", returns={"time_s": Metric("s", "print time")}, deterministic=False)
def slicer(layers: int = 10) -> dict:
    """A nondeterministic op.

    Args:
        layers: layer count.
    """
    return {"time_s": 60.0 * layers}
'''
)


def test_nondeterministic_hits_warn(reg: Registry, ws: Workspace) -> None:
    _plugin(ws.root / "cadforai_plugins", "fakeslicer", NONDET)
    first = call("x.fakecache.slicer")
    assert first.warn == []
    hit = call("x.fakecache.slicer")
    assert hit.meta["cached"] is True
    assert [w["code"] for w in hit.warn] == ["W_CACHED_NONDETERMINISTIC"]
    assert hit.summary.endswith("(cached, nondeterministic)")
    assert json.loads(hit.to_json("summary"))["warn"] == ["W_CACHED_NONDETERMINISTIC"]
    fresh = call("x.fakecache.slicer", cache=False)
    assert fresh.warn == [] and fresh.id != first.id


PROFILED = (
    HEADER
    + '''
@op("x.fakecache.nozzle", version="1.0.0", returns={"nozzle_mm": Metric("mm", "nozzle")})
def nozzle(ctx, printer: ProfileRef = "printer:shop_fdm") -> dict:
    """Read a printer profile.

    Args:
        printer: printer profile.
    """
    return {"nozzle_mm": ctx.profile(printer)["nozzle_mm"]}
'''
)


def test_profile_digests_are_part_of_the_key(reg: Registry, ws: Workspace) -> None:
    _plugin(ws.root / "cadforai_plugins", "fakenozzle", PROFILED)
    folder = ws.root / "cadforai_profiles" / "printer"
    folder.mkdir(parents=True)
    profile = folder / "shop_fdm.json"
    profile.write_text(json.dumps({"inherits": "fdm_generic_0.4", "nozzle_mm": 0.5}), encoding="utf-8")
    first = call("x.fakecache.nozzle", printer="printer:shop_fdm")  # config defaults would pick fdm_generic_0.4
    assert first.data == {"nozzle_mm": 0.5}
    assert call("x.fakecache.nozzle", printer="printer:shop_fdm").meta["cached"] is True
    profile.write_text(json.dumps({"inherits": "fdm_generic_0.4", "nozzle_mm": 0.8}), encoding="utf-8")
    edited = call("x.fakecache.nozzle", printer="printer:shop_fdm")
    assert edited.id != first.id and edited.data == {"nozzle_mm": 0.8}


def test_local_ops_keep_ids_but_never_use_the_cache(reg: Registry, ws: Workspace) -> None:
    """Deviation (impl notes): ops defined in scripts, notebooks and test functions (origin local) run every time;
    their ids stay deterministic, so since= and byte identity still hold."""
    runs: list[int] = []

    @op("calc.fakelocal", version="1.0.0", returns={"x_mm": Metric("mm", "x")})
    def local(ctx: Ctx) -> Result:
        """A local op.

        Args:
        """
        runs.append(1)
        return Result(data={"x_mm": 1.0})

    a = call("calc.fakelocal")
    b = call("calc.fakelocal")
    assert a.id == b.id and b.meta.get("cached") is False and len(runs) == 2
    assert a.to_json() == b.to_json()
    assert ws.cache.stats()["entries"] == 0
