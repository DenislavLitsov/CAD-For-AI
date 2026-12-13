"""Fixtures of the MCP server tests: test ops (a slow op with progress and cancellation, an op reporting each
progress value twice, an op that writes a file) and a started AgentSession on the test workspace. This directory
belongs to WP-agent alone."""

from __future__ import annotations

import importlib.util
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Time

SLOW_CANCELLED = threading.Event()
SLOW_RUNNING = threading.Event()


@op("x.mcptest.slow", version="0.1.0", returns={"steps": Metric("count", "steps done")}, cacheable=False)
def slow(ctx: Ctx, steps: int = 20, pause_s: Time = 0.05) -> dict:
    """Work in steps, reporting progress and honouring cancellation (test op).

    Args:
        steps: number of steps.
        pause_s: time per step.
    """
    SLOW_RUNNING.set()
    for i in range(steps):
        try:
            ctx.progress(i / steps, f"{i}/{steps} step")
            ctx.check_cancel()
        except CadError as err:
            if err.code == "E_CANCELLED":
                SLOW_CANCELLED.set()
            raise
        time.sleep(pause_s)
    return {"steps": steps}


@op("x.mcptest.twice", version="0.1.0", returns={"steps": Metric("count", "steps done")}, cacheable=False)
def twice(ctx: Ctx, steps: int = 4, pause_s: Time = 0.15) -> dict:
    """Report every progress value twice, with two notes (test op).

    Args:
        steps: number of steps.
        pause_s: time per report.
    """
    for i in range(steps):
        ctx.progress(i / steps, f"{i}/{steps}")
        time.sleep(pause_s)
        ctx.progress(i / steps, f"{i}/{steps} again")
        time.sleep(pause_s)
    return {"steps": steps}


@op("x.mcptest.artifact", version="0.1.0", returns={"n": Metric("count", "values written")}, cacheable=False)
def artifact(ctx: Ctx, n: int = 3) -> Result:
    """Write a small JSON file under .cadforai/out (test op).

    Args:
        n: values written.
    """
    path = ctx.artifact("data", {"values": list(range(n))})
    return Result(data={"n": n}, files={"data": path})


@pytest.fixture
def needs_mcp() -> None:
    """Skip without the mcp package (the [mcp] extra)."""
    if importlib.util.find_spec("mcp") is None:
        pytest.skip("needs the mcp package (the mcp extra)")


@pytest.fixture
def agent(ws: Any) -> Iterator[Any]:
    """A started AgentSession on the test workspace (stdio transport); closed afterwards."""
    from cad_for_ai.serve.session import AgentSession

    SLOW_CANCELLED.clear()
    SLOW_RUNNING.clear()
    session = AgentSession(workspace=ws.root)
    session.start()
    yield session
    session.close()


@pytest.fixture
def slow_flags() -> Any:
    """The events x.mcptest.slow sets: running (it started) and cancelled (ctx.check_cancel raised E_CANCELLED)."""
    import types

    SLOW_CANCELLED.clear()
    SLOW_RUNNING.clear()
    return types.SimpleNamespace(running=SLOW_RUNNING, cancelled=SLOW_CANCELLED)
