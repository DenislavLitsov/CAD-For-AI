"""meta.doctor: the environment as numbers: Python, kernels, extras, external tools, CPUs, workspace, plugins."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result

_TABLES = ("kernels", "extras", "tools", "plugins")


@op(
    "meta.doctor",
    version="1.0.0",
    returns={
        "python": Metric("str", "Python version", volatile=True, priority=0),
        "platform": Metric("str", "operating system and machine", volatile=True),
        "version": Metric("str", "cad_for_ai version", volatile=True, priority=0),
        "kernels": Metric("table", "name, version of the geometry kernels", shape="table", volatile=True),
        "extras": Metric("table", "name, available, version, note of each extra", shape="table", volatile=True),
        "tools": Metric("table", "name, path, version, status of each registered tool", shape="table", volatile=True),
        "cpus": Metric("count", "CPUs this process may use (affinity)", volatile=True, priority=0),
        "workers": Metric("count", "pool workers the runner would start", volatile=True),
        "workspace": Metric("path", "the workspace root", volatile=True, priority=0),
        "workspace_default": Metric("bool", "the per-user default workspace is in use", volatile=True),
        "plugins": Metric("table", "name, origin, status, ops, error of each plugin", shape="table", volatile=True),
        "cache_mb": Metric("mb", "size of the workspace's .cadforai directory", volatile=True),
    },
    cost="fast",
    cacheable=False,
    deterministic=False,
    stability="stable",
    keywords=("environment", "install", "version", "dependencies", "diagnose", "setup", "health", "check"),
    validated_by=(
        "tests/ops/meta/test_doctor.py::test_doctor_reports_this_process",
        "tests/ops/meta/test_doctor.py::test_doctor_lists_registered_tools",
    ),
    examples=[
        Example(
            {},
            expect={"workspace_default": (False, 0)},
            note="Run inside an explicit project. Installed tools, versions and processor counts depend on the machine.",
        )
    ],
)
def doctor(ctx: Ctx) -> Result:
    """Report the environment: Python, kernels, extras, tools, CPUs, workspace and plugins.

    Notes:
        Every metric is a machine fact (volatile); tools come from the registered tool adapters.
    """
    from cad_for_ai.core import doctor as core_doctor

    report: dict[str, Any] = dict(core_doctor.collect(ctx.workspace))
    data = {key: report.get(key) for key in doctor_keys()}
    for key in _TABLES:
        table = data.get(key)
        if not isinstance(table, dict) or "rows" not in table:
            data[key] = {"cols": [], "rows": []}
    return Result(data=data, summary=_summary(data), method="environment")


def _summary(data: dict[str, Any]) -> str:
    """'python 3.14; extras 5/5; tools 0/1 ok (openscad missing)': what is installed, without the facts that differ
    between runs of one machine and CI lane (CPU counts and versions are in data)."""
    python = ".".join(str(data.get("python") or "?").split(".")[:2])
    extras = [row for row in data["extras"]["rows"] if isinstance(row, (list, tuple)) and len(row) >= 2]
    tools = [row for row in data["tools"]["rows"] if isinstance(row, (list, tuple)) and len(row) >= 4]
    lacking = [str(row[0]) for row in extras if not row[1]]
    broken = [f"{row[0]} {row[3]}" for row in tools if row[3] != "ok"]
    text = f"python {python}; extras {len(extras) - len(lacking)}/{len(extras)}"
    text += f" (missing {', '.join(lacking[:3])})" if lacking else ""
    text += f"; tools {len(tools) - len(broken)}/{len(tools)} ok"
    text += f" ({', '.join(broken[:3])})" if broken else ""
    return text[:160]


def doctor_keys() -> tuple[str, ...]:
    """The metric keys of meta.doctor in order."""
    return (
        "python",
        "platform",
        "version",
        "kernels",
        "extras",
        "tools",
        "cpus",
        "workers",
        "workspace",
        "workspace_default",
        "plugins",
        "cache_mb",
    )
