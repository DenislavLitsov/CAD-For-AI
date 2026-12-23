"""ws.info: the workspace in numbers: root, models, versions, stored results, cache size, running jobs."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result


@op(
    "ws.info",
    version="1.0.0",
    returns={
        "root": Metric("path", "the workspace root", priority=0, volatile=True),
        "default": Metric("bool", "the per-user default workspace (no usable folder was named, found or shown)"),
        "models": Metric("count", "model names", priority=0),
        "versions": Metric("count", "stored model versions"),
        "results": Metric("count", "stored results", volatile=True),
        "cache_mb": Metric("mb", "size of .cadforai/", volatile=True),
        "jobs_running": Metric("count", "jobs queued or running"),
    },
    cost="instant",
    cacheable=False,
    stability="stable",
    keywords=("workspace", "project", "folder", "where", "storage", "disk", "jobs"),
    validated_by=("tests/ops/ws/test_info.py::test_info_counts_models_and_versions",),
    examples=[
        Example(
            {},
            setup=({"op": "mesh.primitive", "params": {"shape": "box", "size_mm": [10, 20, 30], "save_as": "block"}},),
            expect={"models": (1, 0), "versions": (1, 0), "default": (False, 0)},
            note="In a fresh explicit project, save one block and check the workspace totals.",
        )
    ],
)
def info(ctx: Ctx) -> Result:
    """Describe the workspace: root, models, versions, stored results, cache size, running jobs.

    Notes:
        Unnamed, it is the project at or above the start folder, the start folder itself (never a home or system
        folder), the viewer's project, or the per-user default.
    """
    report = ctx.workspace.info()
    data = {
        "root": report["root"],
        "default": bool(report["default"]),
        "models": int(report["models"]),
        "versions": int(report["versions"]),
        "results": int(report["results"]),
        "cache_mb": float(report["cache_mb"]),
        "jobs_running": int(report["jobs_running"]),
    }
    where = "per-user default workspace" if data["default"] else "workspace"
    summary = f"{where}: {data['models']} models, {data['versions']} versions, {data['jobs_running']} jobs running"
    return Result(data=data, summary=summary, method="workspace")
