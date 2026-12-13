"""Running op calls for orchestrating ops (design.run, design.sweep, design.search, report.card; section 8.15).

Every call goes through core.execute.execute with parallel=True: a cache hit returns at once in this process, a miss
runs in a pool worker when the core can reproduce the op there, else in this process (stubs, local ops, test
overlays, in_process() blocks, runner tasks). Calls run on threads (`run_parallel`), each in a copy of the caller's
context (pipeline default layers, in_process(), the session); at most `workers` at once. `available_workers` is the
worker count the core pool plans (settings.workers, CPU affinity / cpus_per_worker, CADFORAI_MAX_WORKERS).

`probe` answers a dry run: whether the cache holds a valid entry for a call, without running it. The core has no
public probe (core issue impl-pipeline/PIPE-1), so it mirrors execute's steps 3-6 with the core's helpers and
answers None when they are not available.
"""

from __future__ import annotations

import contextvars
import os
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.core.result import Envelope

__all__ = ["available_workers", "call_op", "probe", "run_parallel"]

T = TypeVar("T")
R = TypeVar("R")


def available_workers(ctx: Ctx, requested: int | None = None) -> int:
    """Worker processes the core pool would run for this call: an explicit `requested` count, else
    settings.workers ("auto": the CPUs of the call // cpus_per_worker), capped by CADFORAI_MAX_WORKERS."""
    settings = ctx.settings
    if requested is not None and requested >= 1:
        n = int(requested)
    else:
        workers = getattr(settings, "workers", "auto")
        per = max(1, int(getattr(settings, "cpus_per_worker", 2) or 2))
        if isinstance(workers, int) and not isinstance(workers, bool) and workers >= 1:
            n = workers
        else:
            n = max(1, len(ctx.cpus) // per)
    raw = os.environ.get("CADFORAI_MAX_WORKERS", "").strip()
    try:
        cap = int(raw)
    except ValueError:
        cap = 0
    if cap >= 1:
        n = min(n, cap)
    return max(1, n)


def call_op(
    ctx: Ctx,
    op: str,
    params: Mapping[str, Any],
    *,
    step_id: str | None = None,
    timeout_s: float | None = None,
    cache: bool | None = None,
) -> Envelope:
    """One call through core.execute (never raises); in the caller's workspace, bounded by its remaining time."""
    from cad_for_ai.core.execute import CallOptions, execute

    parent = ctx.opts if ctx.opts is not None else None
    use_cache = bool(getattr(parent, "cache", True)) if cache is None else bool(cache)
    remaining = ctx.remaining_s()
    limit = timeout_s
    if remaining is not None:
        limit = remaining if limit is None else min(limit, remaining)
    if limit is not None and limit <= 0:
        limit = 0.001
    opts = CallOptions(
        cache=use_cache,
        timeout_s=limit,
        parallel=True,
        workspace=Path(ctx.workspace.root),
        step_id=step_id,
    )
    return execute(op, dict(params), opts)


def run_parallel(
    ctx: Ctx,
    fn: Callable[[T], R],
    items: Sequence[T],
    workers: int,
    *,
    priority: Callable[[T], float] | None = None,
) -> list[R]:
    """fn(item) for every item on at most `workers` threads (each in a copy of the caller's context), highest
    priority first; results in item order. The caller's cancellation and timeout stop new submissions."""
    items = list(items)
    if not items:
        return []
    base = contextvars.copy_context()
    order = sorted(range(len(items)), key=lambda i: -(priority(items[i]) if priority is not None else 0.0))
    results: dict[int, R] = {}
    if workers <= 1 or len(items) == 1:
        for i in order:
            ctx.check_cancel()
            results[i] = base.copy().run(fn, items[i])
        return [results[i] for i in range(len(items))]
    pending = list(order)
    running: dict[Future[R], int] = {}
    with ThreadPoolExecutor(max_workers=min(workers, len(items)), thread_name_prefix="cadforai-pipe") as pool:
        try:
            while pending or running:
                while pending and len(running) < workers:
                    ctx.check_cancel()
                    i = pending.pop(0)
                    running[pool.submit(base.copy().run, fn, items[i])] = i
                done, _ = wait(list(running), timeout=0.1, return_when=FIRST_COMPLETED)
                for fut in done:
                    results[running.pop(fut)] = fut.result()
                if not done:
                    ctx.check_cancel()
        except BaseException:
            for fut in running:
                fut.cancel()
            raise
    return [results[i] for i in range(len(items))]


def probe(ctx: Ctx, op: str, params: Mapping[str, Any], *, step_id: str | None = None) -> dict[str, Any] | None:
    """The stored full envelope of a valid cache entry for this call, {} when there is none (a miss), None when it
    cannot be told (an uncacheable op, a parameter problem, or core helpers missing)."""
    try:
        from cad_for_ai.core import execute as ex
        from cad_for_ai.core import schema, workspace
        from cad_for_ai.core.cache import KEY_SETTINGS, cache_key
        from cad_for_ai.core.registry import active
    except ImportError:  # pragma: no cover - the core always has them
        return None
    ws = ctx.workspace
    settings = ctx.settings
    try:
        spec = active().get(op)
        opts = ex.CallOptions(cache=True, workspace=Path(ws.root), step_id=step_id)
        if not ex._cacheable(spec, opts):
            return None
        token = schema.CURRENCY.set(str(getattr(settings, "currency", "USD") or "USD"))
        try:
            with workspace.using(ws):
                typed, _ = schema.coerce(spec, dict(params), ex._defaults(settings))
                feature = typed.pop("feature", None)
                save_as = typed.pop("save_as", None)
                resolved = ex._resolve_refs(spec, typed, ws)
                key_params = {**resolved.key_params, "__feature": feature, "__save_as": save_as, "__step": step_id}
                key = cache_key(
                    spec,
                    key_params,
                    inputs=resolved.inputs,
                    profiles=resolved.profiles,
                    settings={k: getattr(settings, k, None) for k in KEY_SETTINGS},
                    extra=ex._tool_extra(spec, settings),
                )
                found = ex._cache_lookup(spec, key, opts, ws)
        finally:
            schema.CURRENCY.reset(token)
    except Exception:  # noqa: BLE001 - a dry run never fails on a probe: the status is unknown
        return None
    return dict(found[0]) if found is not None else {}
