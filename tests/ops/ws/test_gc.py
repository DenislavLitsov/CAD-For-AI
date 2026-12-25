"""Acceptance tests of ws.gc (section 8.16): the newest keep_versions of a name survive, older objects go, and the
freed space equals the bytes of the removed object files plus the produced files that cache eviction deletes.

Objects younger than the grace period (core.workspace.GC_GRACE_S) are never collected, so the test ages the object
files of the workspace by an hour first, as if they had been written earlier; the eviction test sets the grace
period to zero.
"""

from __future__ import annotations

import json
import os
import textwrap
import time
from pathlib import Path
from typing import Any

import manifold3d as m3d
import pytest

import cad_for_ai as cad
from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.testing import call


def _box(size: float) -> MeshModel:
    return MeshModel.from_manifold(m3d.Manifold.cube((size, size, 2.0)), feature="plate", roles_by_normal=True)


def _age(root: Path) -> None:
    old = time.time() - 3600.0
    for f in (root / ".cadforai" / "objects").rglob("*"):
        if f.is_file():
            os.utime(f, (old, old))


def test_gc_keeps_the_newest_versions(ws: Any) -> None:
    """Seven versions of "plate", keep 5: the objects of v1 and v2 go (2 objects, 2 versions), freed_mb is the sum
    of their files' sizes / 1e6, and v3..v7 remain."""
    root = Path(ws.root)
    models = [_box(10.0 + i) for i in range(7)]
    for m in models:
        cad.save(m, "plate")
    _age(root)
    gone = [m.version_hash() for m in models[:2]]
    size = sum(f.stat().st_size for h in gone for f in (root / ".cadforai" / "objects").rglob(h + "*"))
    data = call("ws.gc", keep_versions=5).data
    assert (data["objects_removed"], data["versions_removed"]) == (2, 2)
    assert data["freed_mb"] == pytest.approx(size / 1e6, abs=1e-6)
    left = call("ws.models", name="plate").data["rows"]["rows"]
    assert [r[1] for r in left] == [3, 4, 5, 6, 7]
    again = call("ws.gc", keep_versions=5).data
    assert again["objects_removed"] == 0 and again["freed_mb"] == 0


def test_gc_keeps_young_objects(ws: Any) -> None:
    """Objects written within the grace period are kept even when they fall outside keep_versions; a cache far
    below its default limit (settings.cache_gb) loses no entry."""
    for i in range(3):
        cad.save(_box(5.0 + i), "plate")
    data = call("ws.gc", keep_versions=1).data
    assert data["objects_removed"] == 0
    assert data["cache_entries_evicted"] == 0 and data["freed_mb"] == 0


WRITER = textwrap.dedent(
    '''
    from cad_for_ai.plugin import Ctx, Metric, Result, op


    @op("x.gcprobe.write", version="0.1.0", returns={"n": Metric("count", "bytes written")})
    def write(ctx: Ctx, n: int = 5000) -> Result:
        """Write a produced file of n bytes (test plugin, cached like any file plugin op).

        Args:
            n: bytes written.
        """
        path = ctx.artifact("blob", b"x" * n, "bin")
        return Result(data={"n": n}, files={"blob": path})
    '''
)


def test_gc_counts_what_eviction_frees(ws: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """A cached call that produced a 5000-byte file is evicted by max_cache_gb = 0 (grace period 0): its file is
    deleted with the entry, and freed_mb counts it, 5000 / 1e6 = 0.005 MB (no object to collect)."""
    from cad_for_ai.core import workspace as wsmod
    from cad_for_ai.plugins.loader import load_plugins

    root = Path(ws.root)
    (root / "cadforai_plugins").mkdir()
    (root / "cadforai_plugins" / "gcprobe.py").write_text(WRITER, encoding="utf-8")
    load_plugins(workspace=root)
    env = cad.call("x.gcprobe.write", n=5000)
    produced = root / env.files["blob"]
    assert produced.stat().st_size == 5000
    monkeypatch.setattr(wsmod, "GC_GRACE_S", 0.0)
    data = call("ws.gc", max_cache_gb=0).data
    assert data["cache_entries_evicted"] == 1
    assert not produced.exists()
    assert data["freed_mb"] == pytest.approx(5000 / 1e6, abs=1e-9)
    assert data["objects_removed"] == 0


def test_gc_clears_away_the_files_of_checks(ws: Any) -> None:
    """A stored case exports the plate: at every new version check.regress leaves a file of its own. ws.gc removes those
    that no check has used in the last minute and counts them; the newest one and the user's own export stay."""
    root = Path(ws.root)
    case = {"id": "R-1", "op": "io.write", "with": {"model": "plate", "path": "plate.stl"}, "assert": ["tris == 12"]}
    (root / "checks.cadforai.json").write_text(json.dumps({"cadforai": 1, "cases": [case]}), encoding="utf-8")
    old = time.time() - 120.0
    size = 0
    for i in range(3):
        cad.save(_box(10.0 + i), "plate")
        if not i:
            call("io.write", model="plate", path="plate.stl")
            own = (root / "plate.stl").read_bytes()
        assert call("check.regress").verdict == "pass"
        folders = sorted((root / ".cadforai" / "out").glob("check-*"), key=os.path.getmtime)
        assert len(folders) == i + 1
        if i < 2:
            size += sum(f.stat().st_size for f in folders[-1].rglob("*") if f.is_file())
            os.utime(folders[-1], (old + i, old + i))
    data = call("ws.gc").data
    assert size > 2 * 684 and data["freed_mb"] == pytest.approx(size / 1e6, abs=1e-9)
    assert [*(root / ".cadforai" / "out").glob("check-*")] == folders[-1:]
    assert (root / "plate.stl").read_bytes() == own
    assert (data["objects_removed"], data["versions_removed"]) == (0, 0)


def test_gc_rejects_keeping_nothing() -> None:
    """keep_versions = 0 would delete every model: E_PARAM_RANGE on keep_versions."""
    with pytest.raises(CadError) as info:
        call("ws.gc", keep_versions=0)
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "keep_versions"
