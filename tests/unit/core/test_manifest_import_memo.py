"""Batch disk updates during cold discovery without sharing memo writes across contexts."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from cad_for_ai.core import op, paths
from cad_for_ai.core.registry import Registry


@pytest.fixture
def memo(tmp_path, monkeypatch):
    root = tmp_path / "cache"
    monkeypatch.setattr(paths, "cache_dir", lambda: root)
    monkeypatch.setattr(op, "_PERSISTED", {})
    monkeypatch.setattr(op, "_LIB_IMPORTS", {})
    return root / "lib-imports.json"


def _entries(path: Path) -> dict:
    return json.loads(path.read_bytes())["entries"]


def _source(folder: Path, name: str) -> Path:
    source = folder / (name + ".py")
    source.write_text("from cad_for_ai import script\n", encoding="utf-8")
    return source


def test_manifest_publishes_all_entries_once(memo, tmp_path, monkeypatch):
    registry = Registry(packages=("cad_for_ai.ops.fit",), plugins=False, cache_dir=tmp_path / "catalog")
    real_entry = registry._entry_dict
    real_write = op._write_imports
    writes = []
    sources = []

    def build_entry(spec):
        # A previous test may have computed the spec's lazy digest already.
        source = _source(tmp_path, spec.name)
        sources.append(source)
        assert op._lib_imports(source) == ("cad_for_ai.script",)
        return real_entry(spec)

    def publish(path, updates):
        writes.append(path)
        real_write(path, updates)

    monkeypatch.setattr(registry, "_entry_dict", build_entry)
    monkeypatch.setattr(op, "_write_imports", publish)
    before = registry.manifest()
    assert len(sources) >= 2
    assert writes == [memo]
    entries = _entries(memo)
    assert all(entries[op._memo_text(op._stat_key(p))] == ["cad_for_ai.script"] for p in sources)
    again = Registry(packages=("cad_for_ai.ops.fit",), plugins=False, cache_dir=tmp_path / "catalog")
    assert again.manifest() == before
    assert writes == [memo]


def test_source_reload_and_deletion_during_batch(memo, tmp_path):
    source = _source(tmp_path, "changing")
    removed = _source(tmp_path, "gone")
    with op._batch_import_memo():
        assert op._lib_imports(source) == ("cad_for_ai.script",)
        op._lib_imports(removed)
        assert not memo.exists()
        source.write_text("import cad_for_ai.pipeline.regress\n", encoding="utf-8")
        removed.unlink()
        assert op._lib_imports(source) == ("cad_for_ai.pipeline.regress",)
    assert _entries(memo) == {op._memo_text(op._stat_key(source)): ["cad_for_ai.pipeline.regress"]}


def test_pending_imports_stay_with_their_cache(memo, tmp_path, monkeypatch):
    other = tmp_path / "worker"
    with op._batch_import_memo():
        op._lib_imports(_source(tmp_path, "old"))
        monkeypatch.setattr(paths, "cache_dir", lambda: other)
        current = _source(tmp_path, "current")
        op._lib_imports(current)
    assert not memo.exists()
    assert _entries(other / memo.name) == {op._memo_text(op._stat_key(current)): ["cad_for_ai.script"]}


def test_concurrent_writes_are_merged_and_scope_exits_after_error(memo, tmp_path):
    main = _source(tmp_path, "main")
    peer = _source(tmp_path, "peer")
    later = _source(tmp_path, "later")
    with pytest.raises(RuntimeError, match="abort"), op._batch_import_memo():
        op._lib_imports(main)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(op._lib_imports, peer).result(timeout=5)
        assert _entries(memo) == {op._memo_text(op._stat_key(peer)): ["cad_for_ai.script"]}
        raise RuntimeError("abort")
    op._lib_imports(later)
    assert _entries(memo) == {op._memo_text(op._stat_key(p)): ["cad_for_ai.script"] for p in (main, peer, later)}
