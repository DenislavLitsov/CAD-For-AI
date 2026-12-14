"""Runner issues fixed by the core steward: pool tasks and jobs keep the caller's file-read confinement
(impl-agent/C1), a caller's own progress and cancel hooks without becoming a runner task (impl-agent/C2), and a
process-wide switch for plugin files (fix-agent/C1)."""

from __future__ import annotations

import textwrap
import threading
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import Future
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.config import load_settings
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.execute import CallOptions, execute
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.result import Envelope
from cad_for_ai.core.workspace import confined, reads_confined
from cad_for_ai.plugins.loader import files_allowed, load_file, load_plugins
from cad_for_ai.runner import task_hooks
from cad_for_ai.runner.worker import apply_context, options_to_dict, task_context

R = {"n": Metric("count", "a count")}

HEAVY = textwrap.dedent(
    '''
    """A heavy op for the hook test."""

    from __future__ import annotations

    from cad_for_ai.plugin import Ctx, Metric, op


    @op("x.stewardhook.work", version="1.0.0", cost="heavy", returns={"n": Metric("count", "a count")})
    def work(ctx: Ctx, n: int = 1) -> dict:
        """Report progress once.

        Args:
            n: a number.
        """
        ctx.progress(0.5, "half")
        return {"n": n}
    '''
)


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry


def test_tasks_carry_the_confinement_of_their_caller() -> None:
    """task_context records whether reads are confined (an MCP server's calls); apply_context, which pool workers
    and job runners enter around each task, confines them again (impl-agent/C1)."""
    assert task_context()["confined"] is False
    with confined():
        context = task_context()
    assert context["confined"] is True
    with apply_context(context):
        assert reads_confined()
    assert not reads_confined()


class _Recorder:
    """Pool.submit's contract, recording the hooks it gets; runs the call in a thread."""

    def __init__(self) -> None:
        self.progress: list[Callable[[float, str], None] | None] = []
        self.opts: list[CallOptions] = []

    def submit(
        self,
        op_name: str,
        params: Mapping[str, Any],
        opts: CallOptions,
        *,
        on_progress: Callable[[float, str], None] | None = None,
    ) -> Future[Envelope]:
        self.progress.append(on_progress)
        self.opts.append(opts)
        fut: Future[Envelope] = Future()

        def work() -> None:  # as a worker runs a task: inside runner.task_hooks, so the call stays in-process
            with task_hooks(on_progress=on_progress, cancel=threading.Event()):
                fut.set_result(execute(op_name, params, opts))

        threading.Thread(target=work, daemon=True).start()
        return fut

    def cancel(self, fut: Future[Envelope]) -> bool:
        return True


def test_hooks_reach_the_op_and_keep_pool_dispatch(
    reg: Registry, runner_ws: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CallOptions(progress_hook=, cancel_event=) (impl-agent/C2): an in-process op reports progress to the hook
    and stops at its next cancellation point once the event is set; a heavy op still goes to the pool, which gets
    the hook as on_progress and options without the hooks (they are never serialised)."""

    @op("measure.hookfake", version="1.0.0", returns=R)
    def hookfake(ctx: Ctx) -> dict:
        """Report progress twice.

        Args:
        """
        ctx.progress(0.25, "quarter")
        ctx.progress(0.75, "three quarters")
        return {"n": 1}

    seen: list[tuple[float, str]] = []
    env = execute("measure.hookfake", {}, CallOptions(progress_hook=lambda f, note: seen.append((f, note))))
    assert env.ok and seen == [(0.25, "quarter"), (0.75, "three quarters")]
    stop = threading.Event()
    stop.set()
    cancelled = execute("measure.hookfake", {}, CallOptions(cancel_event=stop))
    assert cancelled.error is not None and cancelled.error.code == "E_CANCELLED"
    path = tmp_path / "stewardhook.py"
    path.write_text(HEAVY, encoding="utf-8")
    assert load_file(path).status == "ok"
    recorder = _Recorder()
    monkeypatch.setattr("cad_for_ai.runner.pool.get_pool", lambda: recorder)

    def hook(frac: float, note: str) -> None:
        seen.append((frac, note))

    env = execute("x.stewardhook.work", {"n": 3}, CallOptions(progress_hook=hook, workspace=runner_ws))
    assert env.ok, env.error
    assert recorder.progress == [hook]
    assert recorder.opts[0].progress_hook is None and recorder.opts[0].cancel_event is None
    assert "progress_hook" not in options_to_dict(CallOptions(progress_hook=hook))


def test_plugin_files_can_be_forbidden_for_a_process(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """CADFORAI_ALLOW_PLUGINS=0 is a layer of settings.allow_plugins and forbids plugin files in the whole process:
    load_plugins skips every file source and load_file refuses (fix-agent/C1)."""
    path = tmp_path / "stewardoff.py"
    path.write_text("raise RuntimeError('never imported')\n", encoding="utf-8")
    monkeypatch.setenv("CADFORAI_ALLOW_PLUGINS", "0")
    assert load_settings(tmp_path).allow_plugins is False
    assert not files_allowed()
    record = load_file(path)
    assert record.status == "broken" and "E_SCRIPTS_DISABLED" in str(record.error)
    assert not [r for r in load_plugins(extra_paths=[str(path)]) if r.name == "stewardoff"]
    monkeypatch.setenv("CADFORAI_ALLOW_PLUGINS", "yes")
    assert load_settings(tmp_path).allow_plugins is True and files_allowed()
