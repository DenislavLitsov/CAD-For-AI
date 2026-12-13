"""Test ops of the warm-server tests (this directory belongs to WP-agent alone): a slow op with progress and
cancellation, and the text of a workspace plugin that prints to stdout."""

from __future__ import annotations

import textwrap
import time

import pytest

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.types import Time


@op("x.servetest.slow", version="0.1.0", returns={"steps": Metric("count", "steps done")}, cacheable=False)
def slow(ctx: Ctx, steps: int = 20, pause_s: Time = 0.02) -> dict:
    """Work in steps with progress and cancellation points (test op).

    Args:
        steps: number of steps.
        pause_s: time per step.
    """
    for i in range(steps):
        ctx.progress(i / steps, f"{i}/{steps} step")
        ctx.check_cancel()
        time.sleep(pause_s)
    return {"steps": steps}


NOISY_PLUGIN = textwrap.dedent(
    '''
    from cad_for_ai.plugin import Metric, op


    @op("x.loud.speak", version="0.1.0", returns={"lines": Metric("count", "lines printed")}, cacheable=False)
    def speak(lines: int = 2) -> dict:
        """Print to stdout through Python and to descriptor 1 (test plugin).

        Args:
            lines: lines printed.
        """
        import os

        for i in range(lines):
            print("noise", i)
        os.write(1, b"raw noise\\n")
        return {"lines": lines}
    '''
)


@pytest.fixture
def noisy_plugin_text() -> str:
    """The source of a workspace plugin whose op prints to stdout (x.loud.speak)."""
    return NOISY_PLUGIN
