"""ws.gc: free disk space: evict the result cache to its size limit, then remove unreferenced model objects."""

from __future__ import annotations

import contextlib
import os
from typing import Annotated, Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Range, Unit


@op(
    "ws.gc",
    version="1.0.0",
    returns={
        "freed_mb": Metric("mb", "disk space freed: evicted cache outputs, objects, files of checks", priority=0),
        "objects_removed": Metric("count", "model objects removed (by eviction and by the object GC)", priority=0),
        "versions_removed": Metric("count", "model versions whose objects were removed"),
        "cache_entries_evicted": Metric("count", "result-cache entries evicted (least recently used)"),
    },
    cost="fast",
    cacheable=False,
    stability="stable",
    errors=("E_PARAM_RANGE", "E_WS_NOT_NAMED", "E_PARAM_CONFLICT"),
    keywords=("garbage", "clean", "cleanup", "disk", "space", "delete", "prune", "cache", "free"),
    validated_by=(
        "tests/ops/ws/test_gc.py::test_gc_keeps_the_newest_versions",
        "tests/ops/ws/test_gc.py::test_gc_counts_what_eviction_frees",
        "tests/ops/ws/test_gc.py::test_gc_rejects_keeping_nothing",
        "tests/unit/core/test_folder_notes.py::test_the_cleanup_needs_a_named_folder",
    ),
    examples=[
        Example(
            {"keep_versions": 5},
            expect={"versions_removed": (0, 0), "objects_removed": (0, 0), "cache_entries_evicted": (0, 0)},
            note="Use a new empty workspace to verify the no-op case. This operation can delete history in a populated project.",
        )
    ],
)
def gc(
    ctx: Ctx,
    keep_versions: Annotated[int, Range(ge=1)] = 5,
    max_cache_gb: Annotated[float, Unit("gb"), Range(ge=0)] | None = None,
) -> Result:
    """Free disk space: evict old cache entries, then remove objects no kept version uses.

    Args:
        keep_versions: newest versions kept per model name.
        max_cache_gb: cache size limit; default settings.cache_gb.

    Notes:
        Kept: the newest keep_versions of every name, parts of kept assemblies, models of results named by
        baselines and indexes, and anything used or written in the last minute. Evicting an entry deletes its
        produced files and unnamed models. The files that checks have exported go too; freed_mb counts all of it.
        What is removed is gone for good, so the folder must be named (--ws, workspace=, cad_session, cad.session
        or CADFORAI_WORKSPACE). In a folder found in another way, such as the project of the viewer, the call is
        refused.
    """
    from cad_for_ai.core.execute import JUDGES
    from cad_for_ai.core.workspace import GC_GRACE_S, need_named_folder

    if ctx.inside(*JUDGES):
        raise CadError(
            "E_PARAM_CONFLICT",
            "ws.gc deletes versions for good, and a check leaves the project as it is",
            "run ws.gc by itself",
        )
    ws = ctx.workspace
    need_named_folder(ws, "ws.gc")
    limit = float(max_cache_gb) if max_cache_gb is not None else float(getattr(ctx.settings, "cache_gb", 2.0))
    over = float(ws.cache.stats().get("size_mb", 0.0)) * 1e6 > limit * 1e9
    before = _outputs(ws) if over else (0, 0)
    evicted = ws.cache.evict(limit, grace_s=GC_GRACE_S)
    after = _outputs(ws) if evicted else before
    freed = ws.gc(keep_versions=int(keep_versions))
    data = {
        "freed_mb": float(freed.get("freed_mb", 0.0)) + max(0, before[0] - after[0]) / 1e6,
        "objects_removed": int(freed.get("objects_removed", 0)) + max(0, before[1] - after[1]),
        "versions_removed": int(freed.get("versions_removed", 0)),
        "cache_entries_evicted": int(evicted),
    }
    summary = (
        f"freed {data['freed_mb']:.3f} MB: {data['objects_removed']} objects, {data['versions_removed']} versions,"
        f" {data['cache_entries_evicted']} cache entries"
    )
    return Result(data=data, summary=summary, method="workspace")


def _outputs(ws: Any) -> tuple[int, int]:
    """(bytes, objects) of what cache eviction may delete: the produced files (.cadforai/out) and the model objects
    (.cadforai/objects, one *.meta.json each)."""
    size = objects = 0
    for sub in ("out", "objects"):
        for folder, _dirs, files in os.walk(ws.state / sub):
            for name in files:
                with contextlib.suppress(OSError):
                    size += os.path.getsize(os.path.join(folder, name))
                objects += name.endswith(".meta.json")
    return size, objects
