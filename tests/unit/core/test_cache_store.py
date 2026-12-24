"""The cache store of section 4.12 (acceptance 8.1 Cache): cache.sqlite in WAL mode with busy_timeout 5000 ms, safe
for three processes writing at once; verified hits (a changed dependency digest, a missing output object or a
changed output file drops the entry); LRU eviction that keeps objects referenced by names.json; cache keys over
code digests, params, inputs, profiles, geometry settings and kernel versions; file digests memoised by path, size
and mtime_ns."""

from __future__ import annotations

import dataclasses
import json
import os
import sqlite3
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from cad_for_ai.core.cache import cache_key, dep_digest, file_digest, kernel_versions
from cad_for_ai.core.op import Metric, build_spec
from cad_for_ai.core.resources import recording
from cad_for_ai.core.types import Length
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.testing import fixture_model, table


def _spec(**changes: object) -> object:
    def probe(value_mm: Length = 1.0) -> dict:
        """A probe.

        Args:
            value_mm: a value.
        """
        return {}

    spec = build_spec(probe, "calc.fakeprobe", version="1.0.0", returns={"x_mm": Metric("mm", "x")})
    return dataclasses.replace(spec, **changes)  # type: ignore[type-var]


SETTINGS = {"tess_tol_mm": 0.01, "tess_angle_deg": 2.0, "max_tris": 5_000_000, "seed": 0}


def test_cache_key_components() -> None:
    spec = _spec()
    base = cache_key(spec, {"value_mm": 1.0}, inputs=["a" * 64], profiles=["p"], settings=SETTINGS)
    assert len(base) == 64 and base == cache_key(
        spec, {"value_mm": 1.0}, inputs=["a" * 64], profiles=["p"], settings={**SETTINGS, "currency": "EUR"}
    )  # only the geometry settings and unitless_files count
    variants = [
        cache_key(_spec(code_digest="0" * 64), {"value_mm": 1.0}, inputs=["a" * 64], profiles=["p"], settings=SETTINGS),
        cache_key(_spec(version="1.0.1"), {"value_mm": 1.0}, inputs=["a" * 64], profiles=["p"], settings=SETTINGS),
        cache_key(spec, {"value_mm": 2.0}, inputs=["a" * 64], profiles=["p"], settings=SETTINGS),
        cache_key(spec, {"value_mm": 1.0}, inputs=["b" * 64], profiles=["p"], settings=SETTINGS),
        cache_key(spec, {"value_mm": 1.0}, inputs=["a" * 64], profiles=["q"], settings=SETTINGS),
        cache_key(spec, {"value_mm": 1.0}, inputs=["a" * 64], profiles=["p"], settings={**SETTINGS, "seed": 1}),
        cache_key(
            spec, {"value_mm": 1.0}, inputs=["a" * 64], profiles=["p"], settings={**SETTINGS, "unitless_files": "in"}
        ),
        cache_key(
            spec, {"value_mm": 1.0}, inputs=["a" * 64], profiles=["p"], settings=SETTINGS, extra={"tool:orca": "2.4.2"}
        ),
    ]
    assert len({base, *variants}) == 9
    assert set(kernel_versions()) == {"manifold3d", "OCP", "build123d"}
    assert kernel_versions()["manifold3d"]


def test_file_digest_is_memoised_by_size_and_mtime(tmp_path: Path) -> None:
    path = tmp_path / "part.stl"
    path.write_bytes(b"solid a")
    first = file_digest(path)
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 3_000_000_000))
    assert file_digest(path) == first  # touched: same bytes, same digest
    path.write_bytes(b"solid b")
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))  # returning to a previous timestamp must not revive it
    assert file_digest(path) != first


def test_put_get_and_verified_hits(ws: Workspace) -> None:
    cache = ws.cache
    assert cache.get("k" * 64) is None  # no cache.sqlite yet: a miss, nothing created
    assert not (ws.state / "cache.sqlite").exists()
    model, _ = fixture_model("cube")
    handle = ws.save(model, "cube", op="t", result="r:0000aaaa")
    out = ws.out_path("r:0000aaaa", "report", "json")
    out.write_text("{}", encoding="utf-8")
    ws.store_result("r:0000aaaa", {"key": "k" * 64, "ok": True, "op": "t@1.0.0", "id": "r:0000aaaa"})
    outputs = {f"model:{handle.hash}": handle.hash, f"file:{ws.rel(out)}": file_digest(out)}
    cache.put("k" * 64, "r:0000aaaa", op="t@1.0.0", size=100, deterministic=False, deps={}, outputs=outputs)
    hit = cache.get("k" * 64)
    assert hit is not None and hit.rid == "r:0000aaaa" and not hit.deterministic
    assert dict(hit.outputs) == outputs
    con = sqlite3.connect(str(ws.state / "cache.sqlite"))
    assert con.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    con.close()
    out.write_text('{"changed": true}', encoding="utf-8")
    assert cache.get("k" * 64) is None  # a changed output file drops the entry
    assert cache.stats()["entries"] == 0


def test_hits_recheck_dependencies(ws: Workspace) -> None:
    rows = {"cols": ["size", "d_mm"], "rows": [["M3", 2.5]]}
    deps: dict[str, str] = {}
    with table("fake_drills", rows), recording(deps):
        from cad_for_ai.core.resources import load_json

        load_json("std", "fake_drills")
        recorded = dict(deps)
        assert set(recorded) == {"table:fake_drills"}
        ws.store_result("r:0000bbbb", {"key": "b" * 64, "ok": True, "op": "t@1.0.0", "id": "r:0000bbbb"})
        ws.cache.put("b" * 64, "r:0000bbbb", op="t@1.0.0", size=1, deterministic=True, deps=recorded, outputs={})
        assert ws.cache.get("b" * 64) is not None
    assert dep_digest("table:fake_drills", ws) == "absent"  # the overlay is gone: the table no longer resolves
    assert ws.cache.get("b" * 64) is None
    assert dep_digest("op:calc.nothing@1.0.0", ws) is None
    assert dep_digest("unknown:x", ws) is None


def test_the_files_of_an_outdated_answer_stay_until_they_are_evicted(ws: Workspace) -> None:
    """The run after a changed dependency has an id of its own, so the earlier result keeps its file. The file is
    still counted in the cache and goes with the least recently used entries."""
    from cad_for_ai.core.cache import file_dep

    rid = "r:0000eeee"
    table_file = ws.root / "sizes.txt"
    table_file.write_text("10", encoding="utf-8")
    out = ws.out_path(rid, "report", "json")
    out.write_text("{}", encoding="utf-8")
    ws.store_result(rid, {"key": "e" * 64, "ok": True, "op": "t@1.0.0", "id": rid})
    outputs = {f"file:{ws.rel(out)}": file_digest(out)}
    deps = dict([file_dep(table_file)])
    ws.cache.put("e" * 64, rid, op="t@1.0.0", size=1_000_000, deterministic=True, deps=deps, outputs=outputs)
    table_file.write_text("20", encoding="utf-8")
    assert ws.cache.get("e" * 64) is None and out.is_file()
    assert ws.cache.stats() == {"entries": 1, "size_mb": 1.0}
    table_file.write_text("10", encoding="utf-8")
    assert ws.cache.get("e" * 64) is None  # it is not served again
    assert ws.cache.evict(max_gb=0.0) == 1 and not out.exists()


def test_missing_objects_and_results_drop_entries(ws: Workspace) -> None:
    model, _ = fixture_model("cube")
    h = ws.store_object(model)
    ws.store_result("r:0000cccc", {"ok": True, "id": "r:0000cccc"})
    ws.cache.put("c" * 64, "r:0000cccc", op="t", size=1, deterministic=True, deps={}, outputs={f"model:{h}": h})
    assert ws.cache.get("c" * 64) is not None
    for f in ws.object_stem(h).parent.glob(h + ".*"):
        f.unlink()
    assert ws.cache.get("c" * 64) is None
    ws.cache.put("d" * 64, "r:0000dddd", op="t", size=1, deterministic=True, deps={}, outputs={})
    assert ws.cache.get("d" * 64) is None  # its stored result does not exist


def test_output_versions_accept_only_pinned_local_names(ws: Workspace, monkeypatch) -> None:
    model, _ = fixture_model("cube")
    handle = ws.save(model, "kept", op="example", result=None)
    rid = "r:0000cccc"
    ws.store_result(rid, {"ok": True, "id": rid})
    assert ws.cache.invalid(rid, {}, {f"version:{handle}": handle.hash}) is None
    for ref in ("kept@v2", "missing@v1"):
        assert ws.cache.invalid(rid, {}, {f"version:{ref}": handle.hash}) is not None
    monkeypatch.setattr(Workspace, "resolve", lambda *args: pytest.fail("invalid output reached the resolver"))
    for ref in ("kept", "kept@latest", "kept@v0", "folder/body.stl", "fixture:cube", "r:0000cccc"):
        assert ws.cache.invalid(rid, {}, {f"version:{ref}": handle.hash}) is not None


def test_lru_eviction_keeps_named_objects(ws: Workspace) -> None:
    named, _ = fixture_model("cube", size_mm=10)
    unnamed, _ = fixture_model("cube", size_mm=12)
    keep = ws.save(named, "kept", op="t", result=None)
    loose = ws.store_object(unnamed)
    files = []
    for i, (key, outputs) in enumerate(
        [
            ("1" * 64, {f"model:{keep.hash}": keep.hash}),
            ("2" * 64, {f"model:{loose}": loose}),
            ("3" * 64, {}),
        ]
    ):
        rid = f"r:{i:08x}"
        out = ws.out_path(rid, "f", "bin")
        out.write_bytes(b"x" * 10)
        files.append(out)
        ws.store_result(rid, {"ok": True, "id": rid})
        outputs = {**outputs, f"file:{ws.rel(out)}": file_digest(out)}
        ws.cache.put(key, rid, op="t", size=1_000_000, deterministic=True, deps={}, outputs=outputs)
    assert ws.cache.get("3" * 64) is not None  # the newest use: evicted last
    assert ws.cache.stats() == {"entries": 3, "size_mb": 3.0}
    assert ws.cache.evict(max_gb=0.0015) == 2  # 3 MB -> under 1.5 MB: the two least recently used go
    assert ws.has_object(keep.hash)  # named by names.json: kept
    assert not ws.has_object(loose)  # unnamed: removed with its entry
    assert [f.exists() for f in files] == [False, False, True]
    assert ws.cache.get("3" * 64) is not None
    assert ws.cache.evict(max_gb=10) == 0
    with pytest.raises(Exception):  # noqa: B017 - a negative size is a parameter error
        ws.cache.evict(max_gb=-1)


def test_eviction_spares_the_entries_named_in_keep_and_recent_ones(ws: Workspace) -> None:
    for i, key in enumerate(("1" * 64, "2" * 64, "3" * 64)):
        rid = f"r:{i:08x}"
        ws.store_result(rid, {"ok": True, "id": rid})
        ws.cache.put(key, rid, op="t", size=1_000_000, deterministic=True, deps={}, outputs={})
    assert ws.cache.evict(max_gb=0.0, grace_s=3600) == 0  # all three were used within the hour
    assert ws.cache.evict(max_gb=0.0, keep=("2" * 64,)) == 2
    assert ws.cache.stats() == {"entries": 1, "size_mb": 1.0} and ws.cache.get("2" * 64) is not None


PRODUCE = """
from __future__ import annotations

from cad_for_ai.plugin import Ctx, Metric, Result, op


@op("x.fakebounded.write", version="1.0.0", returns={"n": Metric("count", "bytes written")})
def write(ctx: Ctx, n: int = 1) -> Result:
    \"\"\"Write an out file of 200 kB.

    Args:
        n: a label.
    \"\"\"
    path = ctx.out_path(f"blob{n}", "bin")
    path.write_bytes(b"x" * 200_000)
    return Result(data={"n": 200_000}, files={"blob": ctx.workspace.rel(path)})
"""


def test_the_runtime_keeps_the_cache_under_settings_cache_gb(
    ws: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """settings.cache_gb = 0.0005 (500 kB): after each store the least recently used entries beyond the limit go
    (here without the runtime's one-minute throttle and five-minute grace); the entry just written always stays."""
    from cad_for_ai import call
    from cad_for_ai.core import execute as execute_mod
    from cad_for_ai.core.registry import Registry, use_registry
    from cad_for_ai.plugins.loader import forget_file, load_file

    monkeypatch.setattr(execute_mod, "_EVICT_EVERY_S", 0.0)
    monkeypatch.setattr(execute_mod, "_EVICT_GRACE_S", 0.0)
    (ws.root / "cadforai.json").write_text(json.dumps({"settings": {"cache_gb": 0.0005}}), encoding="utf-8")
    plugin = tmp_path / "plug" / "fakebounded.py"
    plugin.parent.mkdir()
    plugin.write_text(textwrap.dedent(PRODUCE), encoding="utf-8")
    with use_registry(Registry(packages=(), plugins=False, cache_dir=tmp_path / "manifests")):
        assert load_file(plugin).status == "ok"
        try:
            envs = [call("x.fakebounded.write", n=i) for i in range(5)]
        finally:
            forget_file(plugin)
    assert all(env.ok for env in envs)
    stats = ws.cache.stats()
    assert 1 <= stats["entries"] <= 2 and stats["size_mb"] <= 0.5
    assert ws.cache.get(_key_of(ws, envs[-1].id)) is not None
    assert not (ws.root / envs[0].files["blob"]).exists()  # evicted with its entry
    assert (ws.root / envs[-1].files["blob"]).is_file()


def _key_of(ws: Workspace, rid: str) -> str:
    return str(ws.result(rid)["key"])


_WRITER = """
import sys
from cad_for_ai.core.cache import Cache
root, tag = sys.argv[1], sys.argv[2]
cache = Cache(root)
for i in range(40):
    key = f"{tag}{i:063d}"[:64]
    cache.put(key, "r:" + "0" * 8, op="t", size=1, deterministic=True, deps={"op:x@1.0.0": tag}, outputs={})
print("ok")
"""


def test_three_processes_write_cache_sqlite_at_once(ws: Workspace) -> None:
    ws.ensure()
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", textwrap.dedent(_WRITER), str(ws.root), tag],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for tag in ("a", "b", "c")
    ]
    try:
        outs = [p.communicate(timeout=120) for p in procs]
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
    assert [p.returncode for p in procs] == [0, 0, 0], [o[1][-400:] for o in outs]
    assert [o[0].strip() for o in outs] == ["ok", "ok", "ok"]
    con = sqlite3.connect(str(ws.state / "cache.sqlite"))
    try:
        assert con.execute("SELECT COUNT(*) FROM entries").fetchone()[0] == 120
        tags = {json.loads(d)["op:x@1.0.0"] for (d,) in con.execute("SELECT deps FROM entries")}
        assert tags == {"a", "b", "c"}
    finally:
        con.close()
