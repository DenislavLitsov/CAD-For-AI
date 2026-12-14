"""The worker pool (section 5.3): `python -m cad_for_ai.runner.worker` processes on disjoint CPU slots.

Workers are started with subprocess.Popen (never multiprocessing's spawn, so no `__main__` is re-imported and a
script needs no `if __name__ == "__main__"` guard) and connect back over multiprocessing.connection (a named pipe on
Windows, a Unix socket elsewhere) with a random authkey passed in their environment. Their environment sets
OMP/OPENBLAS/MKL/NUMEXPR_NUM_THREADS to cpus_per_worker (a wide worker: every allowed CPU) and
PYTHONIOENCODING=utf-8 at creation, and their stdout goes to stderr.

Worker connection messages (JSON arrays, see runner/worker.py): parent -> worker ("run", task_id, op, params, opts,
context) and ("cancel", task_id); worker -> parent ("progress", task_id, frac, note)*, then ("result", task_id,
envelope_json, since_json) or ("error", task_id, error_json). Geometry crosses processes only as workspace refs and
hashes, never pickled objects: in-memory models in params give E_PARAM_TYPE.

Scheduling: highest `priority` first (pipelines pass the critical-path length), then submission order; tasks wait in
order behind a blocked head, so a waiting exclusive op is never overtaken. threads="all" ops wait until every
worker is idle and run alone in a "wide" worker started on demand. With a memory budget, sum(mem_mb) of the running
tasks stays <= mem_budget_mb (a task larger than the budget runs alone). Timeouts start when a task is dispatched:
the worker's cooperative deadline fires first; a grace period later the parent kills the worker's process tree,
answers E_TIMEOUT and starts a new worker. Pool.cancel sends "cancel" (the op stops at its next ctx.progress /
ctx.check_cancel with E_CANCELLED); after 5 s the process tree is killed and the worker replaced.
"""

from __future__ import annotations

import atexit
import contextlib
import dataclasses
import hashlib
import itertools
import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import Future, InvalidStateError
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.execute import CallOptions
    from cad_for_ai.core.result import Envelope, Result

__all__ = ["MessageTag", "Pool", "get_pool", "shutdown_pool"]

MessageTag = Literal["run", "cancel", "progress", "result", "error"]

CANCEL_GRACE_S = 5.0  # Pool.cancel: kill the process tree when the op has not stopped by then
START_TIMEOUT_S = 60.0  # a worker that has not said hello by then is killed
MAX_START_FAILURES = 3  # consecutive start failures before queued tasks fail with E_INTERNAL


def _grace(timeout_s: float) -> float:
    """How long after its deadline a task's worker is killed (the cooperative E_TIMEOUT comes first)."""
    return min(2.0, max(0.5, 0.1 * timeout_s))


@dataclass(eq=False)
class _Task:
    id: str
    op: str
    label: str  # "op@version" when the parent knows the op, else the name as given
    params: dict[str, Any]
    opts: CallOptions
    context: dict[str, Any]
    future: Future[Envelope]
    on_progress: Callable[[float, str], None] | None
    priority: float
    seq: int
    mem_mb: int
    exclusive: bool
    timeout_s: float | None
    worker: _Proc | None = None
    started: float | None = None
    cancel_at: float | None = None
    running: bool = False  # future.set_running_or_notify_cancel() succeeded
    done: bool = False


@dataclass(eq=False)
class _Proc:
    name: str
    wide: bool
    spawned: float
    proc: subprocess.Popen[bytes] | None = None
    conn: Any = None
    info: dict[str, Any] = field(default_factory=dict)
    task: _Task | None = None
    dead: bool = False


def _settings() -> Any:
    from cad_for_ai.core import config

    try:
        return config.load_settings()
    except Exception:  # noqa: BLE001 - incl. NotImplementedError before config lands: package defaults + env
        settings = config.Settings()
        raw = os.environ.get("CADFORAI_WORKERS", "").strip()
        if raw.isdigit() and int(raw) >= 1:
            settings = dataclasses.replace(settings, workers=int(raw))
        return settings


def _timeouts() -> dict[str, float]:
    found = getattr(_settings(), "timeouts_s", None) or {}
    out = {"instant": 10.0, "fast": 60.0, "slow": 600.0, "heavy": 3600.0}
    out.update({str(k): float(v) for k, v in dict(found).items()})
    return out


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)


def _result_of(full: Mapping[str, Any]) -> Result:
    """The full-precision Result of a stored envelope (Result.raw stays in the worker)."""
    from cad_for_ai.core.result import Check, Finding, Result

    def tupled(d: Mapping[str, Any], names: Iterable[str]) -> dict[str, Any]:
        return {k: (tuple(v) if isinstance(v, list) else v) for k, v in d.items() if k in names}

    check_fields = {f.name for f in dataclasses.fields(Check)}
    finding_fields = {f.name for f in dataclasses.fields(Finding)}
    return Result(
        data=dict(full.get("data") or {}),
        checks=[Check(**tupled(c, check_fields)) for c in full.get("checks") or () if isinstance(c, Mapping)],
        findings=[Finding(**tupled(f, finding_fields)) for f in full.get("findings") or () if isinstance(f, Mapping)],
        verdict=full.get("verdict"),
        models=dict(full.get("models") or {}),
        files=dict(full.get("files") or {}),
        method=full.get("method"),
        accuracy=dict(full.get("accuracy") or {}),
        summary=full.get("summary"),
    )


def envelope_from_full(full: Mapping[str, Any], opts: CallOptions, since: Mapping[str, Any] | None = None) -> Envelope:
    """An Envelope (with a full-precision Result) from a full envelope a worker or job runner produced."""
    from cad_for_ai.core import execute

    full = dict(full)
    result = _result_of(full) if full.get("ok") else None
    builder = getattr(execute, "_envelope_from_full", None)
    if callable(builder):
        with contextlib.suppress(TypeError):
            return builder(full, result, opts, since)  # type: ignore[no-any-return]
    from cad_for_ai.core.errors import ErrorInfo
    from cad_for_ai.core.render import render_dict
    from cad_for_ai.core.result import Envelope

    view = render_dict(full, detail="full")
    return Envelope(
        ok=bool(full.get("ok")),
        op=str(full.get("op", "")),
        id=str(full.get("id", "")),
        summary=str(full.get("summary") or ""),
        verdict=full.get("verdict"),
        data=dict(view.get("data", {})),
        checks=list(result.checks) if result is not None else [],
        findings=list(result.findings) if result is not None else [],
        models=dict(full.get("models") or {}),
        files=dict(full.get("files") or {}),
        warn=[dict(w) for w in full.get("warn") or ()],
        meta=dict(full.get("meta") or {}),
        error=ErrorInfo.from_dict(full["error"]) if full.get("error") else None,
        result=result,
        full=full,
        render_options={
            "detail": opts.detail,
            "budget_tokens": opts.budget_tokens,
            "fields": tuple(opts.fields),
            "since": since,
        },
    )


def error_full(label: str, op: str, params: Mapping[str, Any], err: CadError) -> dict[str, Any]:
    """The full envelope of an error the runner itself reports (timeout, cancel, a dead worker)."""
    from cad_for_ai.core.render import ENVELOPE_VERSION

    text = f"{op}|{_canonical(params)}|{err.code}"
    return {
        "ok": False,
        "op": label,
        "id": "r:" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:8],
        "error": err.to_dict(),
        "meta": {"v": ENVELOPE_VERSION},
    }


def _remember(env: Envelope, root: str | None) -> None:
    """Make a worker's result visible to this process's since= and cad.show (core.execute keeps recent results)."""
    from cad_for_ai.core import execute

    remember = getattr(execute, "_remember", None)
    if callable(remember) and env.ok and env.full and root:
        with contextlib.suppress(Exception):
            remember(env.full, env.result, Path(root))


def _stdout_target() -> Any:
    """Where a child's stdout goes: this process's stderr."""
    with contextlib.suppress(AttributeError, OSError, ValueError):
        fd = sys.stderr.fileno()
        os.fstat(fd)
        return fd
    with contextlib.suppress(OSError):
        os.fstat(2)
        return 2
    return subprocess.DEVNULL


def _child_launch(module: str) -> tuple[list[str], str]:
    """Bootstrap in a private directory. Only apply_context enters a task's project folder."""
    from cad_for_ai.core.paths import cache_dir
    from cad_for_ai.serve.keyfile import owner_only, private_dir

    directory = cache_dir() / "run"
    if directory.is_symlink() or not owner_only(private_dir(directory)):
        raise PermissionError("runner startup directory must be private")
    # -P prevents Python from prepending cwd to sys.path. Keep user sites and checkout PYTHONPATH.
    flags = ["-P"] if sys.version_info >= (3, 11) else []
    return [sys.executable, *flags, "-m", module], str(directory)


def _child_pythonpath() -> str | None:
    """PYTHONPATH for a child: the source tree first when cad_for_ai runs from a checkout (never site-packages,
    which would shadow the standard library)."""
    import cad_for_ai

    root = Path(cad_for_ai.__file__).resolve().parent.parent
    parts = {p.lower() for p in root.parts}
    current = os.environ.get("PYTHONPATH", "")
    if "site-packages" in parts or "dist-packages" in parts:
        return current or None
    entries = [str(root), *[p for p in current.split(os.pathsep) if p and p != str(root)]]
    return os.pathsep.join(entries)


class Pool:
    """A pool of worker processes on disjoint CPU slots (plan_workers), with progress, cancel and timeouts."""

    def __init__(
        self,
        n_workers: int,
        *,
        cpus_per_worker: int,
        preload: Iterable[str] = (),
        mem_budget_mb: int | None = None,
    ) -> None:
        """Workers are subprocess.Popen instances running cad_for_ai.runner.worker from a private directory that
        talk to the parent over multiprocessing.connection with an authkey; no __main__ re-import happens, so a script
        calling cad.call(..., parallel=True) needs no `if __name__ == "__main__"` guard. The child environment sets
        OMP/OPENBLAS/MKL/NUMEXPR_NUM_THREADS to cpus_per_worker and PYTHONIOENCODING=utf-8 at creation, and its stdout
        goes to stderr. threads="all" ops run in a "wide" worker started on demand with the thread variables set to
        len(allowed_cpus()), while the other workers are idle. `preload`: modules workers import up front.

        The worker count is min(n_workers, CPU slots, CADFORAI_MAX_WORKERS); the workers start at once."""
        from multiprocessing.connection import Listener

        from cad_for_ai.runner.cpu import max_workers_cap, slots_of
        from cad_for_ai.runner.lease import partition

        self.cpus: list[int] = partition()[0]
        self.cpus_per_worker = max(1, int(cpus_per_worker))
        slots = slots_of(self.cpus, self.cpus_per_worker)
        n = max(1, min(int(n_workers), max(1, len(slots))))
        cap = max_workers_cap()
        if cap is not None:
            n = min(n, cap)
        self.n_workers = n
        self.preload = tuple(str(m) for m in preload)
        self.mem_budget_mb = int(mem_budget_mb) if mem_budget_mb is not None else None
        self._authkey = os.urandom(32)
        self._listener = Listener(authkey=self._authkey)
        self._address = self._listener.address
        self._cond = threading.Condition()
        self._queue: list[_Task] = []
        self._procs: list[_Proc] = []
        self._wide: _Proc | None = None
        self._by_future: dict[int, _Task] = {}
        self._closed = False
        self._stopped = False
        self._failures = 0
        self._broken: str | None = None
        self._task_ids = itertools.count(1)
        self._names = itertools.count(1)
        self._seq = itertools.count()
        self._timeouts = _timeouts()
        self._accept_thread = threading.Thread(target=self._accept_loop, name="cadforai-pool-accept", daemon=True)
        self._accept_thread.start()
        self._manager = threading.Thread(target=self._manage, name="cadforai-pool-manager", daemon=True)
        self._manager.start()
        for _ in range(self.n_workers):
            self._spawn(wide=False)

    # -- public ---------------------------------------------------------------------------------------------------
    @property
    def closed(self) -> bool:
        """True after shutdown()."""
        return self._closed

    def workers(self) -> list[dict[str, Any]]:
        """One row per live worker: name, pid, wide, state (starting, idle, busy) and its start-up report."""
        with self._cond:
            rows = []
            for rec in self._all():
                if rec.dead:
                    continue
                state = "starting" if rec.conn is None else ("busy" if rec.task is not None else "idle")
                rows.append(
                    {
                        "name": rec.name,
                        "pid": rec.proc.pid if rec.proc is not None else None,
                        "wide": rec.wide,
                        "state": state,
                        "info": dict(rec.info),
                    }
                )
            return rows

    def wait_ready(self, timeout_s: float = 60.0) -> bool:
        """Block until every normal worker has connected; False on timeout or when workers cannot start."""
        deadline = time.monotonic() + timeout_s
        with self._cond:
            while True:
                live = [p for p in self._procs if not p.dead]
                if self._broken is not None:
                    return False
                if len(live) >= self.n_workers and all(p.conn is not None for p in live):
                    return True
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._cond.wait(min(remaining, 0.1))

    def submit(
        self,
        op: str,
        params: Mapping[str, Any],
        opts: CallOptions,
        *,
        on_progress: Callable[[float, str], None] | None = None,
        priority: float = 0.0,
    ) -> Future[Envelope]:
        """Queue one call. Before each task the worker leases a CPU slot and pins itself to it. Scheduling: critical
        path first (higher `priority` first, then submission order); sum(mem_mb) <= mem_budget_mb (RAM from psutil,
        GlobalMemoryStatusEx, /proc/meminfo or sysctl; unknown -> no memory gate). Timeout: kill the worker's process
        tree (taskkill /T /F | os.killpg), respawn, E_TIMEOUT. The future always resolves to an Envelope (ok=False on
        errors), never to an exception."""
        from cad_for_ai.core.errors import CadError
        from cad_for_ai.runner.worker import task_context, to_json_value

        if self._closed:
            raise RuntimeError("cannot submit to a pool after shutdown")
        fut: Future[Envelope] = Future()
        spec = self._spec(op)
        label = f"{spec.name}@{spec.version}" if spec is not None else str(op)
        timeout = opts.timeout_s
        if timeout is None:
            timeout = self._timeouts.get(spec.cost if spec is not None else "slow", 600.0)
        task = _Task(
            id=f"t{next(self._task_ids)}",
            op=str(op),
            label=label,
            params={},
            opts=opts,
            context={},
            future=fut,
            on_progress=on_progress,
            priority=float(priority),
            seq=next(self._seq),
            mem_mb=int(getattr(spec, "mem_mb", 0) or 0),
            exclusive=getattr(spec, "threads", 1) == "all",
            timeout_s=float(timeout) if timeout is not None else None,
        )
        try:
            task.params = to_json_value(dict(params))
            task.context = task_context(opts)
        except CadError as err:
            self._resolve(task, envelope_from_full(error_full(label, str(op), {}, err), opts))
            return fut
        with self._cond:
            if self._broken is not None:
                broken = self._broken
            else:
                broken = None
                self._by_future[id(fut)] = task
                self._insert(task)
                self._cond.notify_all()
        if broken is not None:
            err = CadError("E_INTERNAL", f"the worker processes do not start: {broken}", "run cadforai doctor")
            self._resolve(task, envelope_from_full(error_full(label, str(op), task.params, err), opts))
        return fut

    def cancel(self, fut: Future[Envelope]) -> bool:
        """Send "cancel": the task raises E_CANCELLED at its next ctx.progress / ctx.check_cancel (manifold work is
        aborted through its ExecutionContext); after 5 s the worker's process tree is killed and respawned. A queued
        task is answered with E_CANCELLED at once. False when the future is unknown or already done."""
        from cad_for_ai.core.errors import CadError

        with self._cond:
            task = self._by_future.get(id(fut))
            if task is None or task.done:
                return False
            rec = task.worker
            if rec is None:
                with contextlib.suppress(ValueError):
                    self._queue.remove(task)
            else:
                task.cancel_at = time.monotonic() + CANCEL_GRACE_S
                self._cond.notify_all()
        if rec is None:
            err = CadError("E_CANCELLED", f"{task.op}: cancelled before it started", "run the call again")
            self._resolve(task, envelope_from_full(error_full(task.label, task.op, task.params, err), task.opts))
            return True
        with contextlib.suppress(OSError, ValueError, AttributeError):
            from cad_for_ai.runner.worker import encode

            rec.conn.send_bytes(encode(["cancel", task.id]))
        return True

    def map(self, calls: Sequence[tuple[str, Mapping[str, Any]]], opts: CallOptions) -> list[Envelope]:
        """Run calls in parallel; envelopes in input order."""
        futures = [self.submit(op, params, opts) for op, params in calls]
        return [f.result() for f in futures]

    def shutdown(self, wait: bool = True) -> None:
        """Stop every worker (killing their process trees when wait is False). Queued tasks are answered with
        E_CANCELLED; with wait, running tasks finish first."""
        from cad_for_ai.core.errors import CadError
        from cad_for_ai.runner.cpu import kill_tree
        from cad_for_ai.runner.worker import encode

        with self._cond:
            already = self._closed
            self._closed = True
            queued = list(self._queue)
            self._queue.clear()
            self._cond.notify_all()
        for task in queued:
            err = CadError("E_CANCELLED", f"{task.op}: the worker pool was shut down", "run the call again")
            self._resolve(task, envelope_from_full(error_full(task.label, task.op, task.params, err), task.opts))
        if wait and not already:
            with self._cond:
                while any(p.task is not None for p in self._all() if not p.dead):
                    self._cond.wait(0.1)
        with self._cond:
            procs = [p for p in self._all() if p.proc is not None]
            for p in procs:
                p.dead = True
        for p in procs:
            if p.conn is not None:
                with contextlib.suppress(OSError, ValueError):
                    p.conn.send_bytes(encode(["stop"]))
        for p in procs:
            assert p.proc is not None
            stopped = False
            if wait:
                with contextlib.suppress(subprocess.TimeoutExpired):
                    p.proc.wait(timeout=5.0)
                    stopped = True
            if not stopped:
                kill_tree(p.proc.pid, proc=p.proc)
            with contextlib.suppress(OSError, AttributeError):
                if p.conn is not None:
                    p.conn.close()
            task = p.task
            p.task = None
            if task is not None:
                err = CadError("E_CANCELLED", f"{task.op}: the worker pool was shut down", "run the call again")
                self._resolve(task, envelope_from_full(error_full(task.label, task.op, task.params, err), task.opts))
        self._stopped = True
        self._close_listener()
        with self._cond:
            self._cond.notify_all()

    # -- internals ------------------------------------------------------------------------------------------------
    def _all(self) -> list[_Proc]:
        return [*self._procs, *([self._wide] if self._wide is not None else [])]

    def _spec(self, op: str) -> Any:
        from cad_for_ai.core.errors import CadError
        from cad_for_ai.core.registry import active

        try:
            return active().get(op)
        except CadError:
            return None  # the worker reports the error itself
        except Exception:  # noqa: BLE001 - a broken registry must not stop the call from being reported by the worker
            return None

    def _insert(self, task: _Task) -> None:
        key = (-task.priority, task.seq)
        i = len(self._queue)
        while i > 0 and (-self._queue[i - 1].priority, self._queue[i - 1].seq) > key:
            i -= 1
        self._queue.insert(i, task)

    def _resolve(self, task: _Task, env: Envelope) -> None:
        with self._cond:
            if task.done:
                return
            task.done = True
            self._by_future.pop(id(task.future), None)
            self._cond.notify_all()
        _remember(env, task.context.get("root"))
        if not task.running and not task.future.set_running_or_notify_cancel():
            return  # the caller cancelled the future itself
        with contextlib.suppress(InvalidStateError):
            task.future.set_result(env)

    def _close_listener(self) -> None:
        from multiprocessing.connection import Client

        def wake() -> None:
            with contextlib.suppress(Exception):
                Client(self._address, authkey=self._authkey).close()

        waker = threading.Thread(target=wake, daemon=True)
        waker.start()
        waker.join(2.0)
        with contextlib.suppress(OSError):
            self._listener.close()

    def _spawn(self, wide: bool) -> _Proc | None:
        from cad_for_ai.runner.cpu import spawn_options, thread_env
        from cad_for_ai.runner.lease import LEASE_CPUS_ENV, LEASE_PER_SLOT_ENV
        from cad_for_ai.runner.worker import AUTHKEY_ENV, NAME_ENV, PRELOAD_ENV, address_text

        name = f"{'wide' if wide else 'w'}{next(self._names)}"
        rec = _Proc(name=name, wide=wide, spawned=time.monotonic())
        with self._cond:
            if self._closed:
                return None
            if wide:
                self._wide = rec
            else:
                self._procs.append(rec)
        env = {k: v for k, v in os.environ.items() if k not in (AUTHKEY_ENV, NAME_ENV)}
        env.update(thread_env(len(self.cpus) if wide else self.cpus_per_worker))
        env["PYTHONIOENCODING"] = "utf-8"
        env[AUTHKEY_ENV] = self._authkey.hex()
        env[NAME_ENV] = name
        env[LEASE_CPUS_ENV] = ",".join(str(c) for c in self.cpus)
        env[LEASE_PER_SLOT_ENV] = str(self.cpus_per_worker)
        if self.preload:
            env[PRELOAD_ENV] = ",".join(self.preload)
        pythonpath = _child_pythonpath()
        if pythonpath:
            env["PYTHONPATH"] = pythonpath
        try:
            cmd, cwd = _child_launch("cad_for_ai.runner.worker")
            cmd.extend([address_text(self._address), "--name", name])
            if wide:
                cmd.append("--wide")
            rec.proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=_stdout_target(),
                cwd=cwd,
                env=env,
                close_fds=True,
                **spawn_options(),
            )
        except OSError as exc:
            with self._cond:
                rec.dead = True
                self._forget(rec)
                self._start_failed(f"cannot start {sys.executable}: {exc}")
            return None
        return rec

    def _forget(self, rec: _Proc) -> None:
        if rec in self._procs:
            self._procs.remove(rec)
        if self._wide is rec:
            self._wide = None

    def _start_failed(self, reason: str) -> None:
        """Count a worker that never connected (called under the lock)."""
        self._failures += 1
        if self._failures >= MAX_START_FAILURES and self._broken is None:
            self._broken = reason
        self._cond.notify_all()

    def _accept_loop(self) -> None:
        from cad_for_ai.runner.worker import decode

        while True:
            try:
                conn = self._listener.accept()
            except Exception:  # noqa: BLE001 - a failed handshake (wrong authkey) or a closed listener
                if self._closed:
                    return
                time.sleep(0.05)
                continue
            if self._closed:
                with contextlib.suppress(OSError):
                    conn.close()
                return
            try:
                if not conn.poll(START_TIMEOUT_S):
                    raise ValueError("no hello")
                msg = decode(conn.recv_bytes())
                if msg[0] != "hello" or len(msg) < 3:
                    raise ValueError("bad hello")
            except (OSError, EOFError, ValueError):
                with contextlib.suppress(OSError):
                    conn.close()
                continue
            name = str(msg[1])
            with self._cond:
                rec = next((p for p in self._all() if p.name == name), None)
                if rec is not None and not rec.dead:
                    rec.conn = conn
                    rec.info = dict(msg[3]) if len(msg) > 3 and isinstance(msg[3], dict) else {}
                    rec.info["pid"] = msg[2]
                    self._failures = 0
                    self._cond.notify_all()
            if rec is None or rec.dead:
                with contextlib.suppress(OSError):
                    conn.close()
                continue
            reader = threading.Thread(target=self._read_loop, args=(rec,), name=f"cadforai-pool-{name}", daemon=True)
            reader.start()

    def _read_loop(self, rec: _Proc) -> None:
        from cad_for_ai.runner.worker import decode

        conn = rec.conn
        while True:
            try:
                data = conn.recv_bytes()
            except (EOFError, OSError):
                break
            try:
                msg = decode(data)
            except ValueError:
                continue
            kind = msg[0]
            if kind == "progress" and len(msg) >= 4:
                self._progress(rec, str(msg[1]), msg[2], msg[3])
            elif kind in ("result", "error") and len(msg) >= 3:
                self._task_message(rec, msg)
        self._proc_exited(rec)

    def _progress(self, rec: _Proc, task_id: str, frac: Any, note: Any) -> None:
        with self._cond:
            task = rec.task
        if task is None or task.id != task_id or task.done or task.on_progress is None:
            return
        try:
            task.on_progress(float(frac), str(note))
        except Exception as exc:  # noqa: BLE001 - a broken progress callback must not stop the pool
            print(f"cadforai pool: on_progress callback failed: {exc}", file=sys.stderr)

    def _task_message(self, rec: _Proc, msg: list[Any]) -> None:
        from cad_for_ai.core.errors import CadError, ErrorInfo

        with self._cond:
            task = rec.task
            if task is None or task.id != str(msg[1]):
                return
            rec.task = None
            task.worker = None
            self._cond.notify_all()
        try:
            if msg[0] == "result":
                full = json.loads(msg[2])
                since = json.loads(msg[3]) if len(msg) > 3 and isinstance(msg[3], str) else None
                env = envelope_from_full(full, task.opts, since)
            else:
                info = ErrorInfo.from_dict(msg[2] if isinstance(msg[2], Mapping) else {"code": "E_INTERNAL"})
                env = envelope_from_full(error_full(task.label, task.op, task.params, info.to_error()), task.opts)
        except (ValueError, TypeError, KeyError) as exc:
            err = CadError("E_INTERNAL", f"{task.op}: unreadable worker answer: {exc}", "report it")
            env = envelope_from_full(error_full(task.label, task.op, task.params, err), task.opts)
        self._resolve(task, env)

    def _proc_exited(self, rec: _Proc) -> None:
        from cad_for_ai.core.errors import CadError

        with self._cond:
            if rec.dead:  # stopped or killed on purpose: the killer answers the task
                return
            rec.dead = True
            task, rec.task = rec.task, None
            self._forget(rec)
            respawn = not self._closed and not rec.wide
            self._cond.notify_all()
        code = None
        if rec.proc is not None:
            with contextlib.suppress(subprocess.TimeoutExpired):
                code = rec.proc.wait(timeout=5.0)
        if task is not None:
            err = CadError(
                "E_INTERNAL",
                f"{task.op}: the worker process exited (code {code}) while running it",
                "report it with the stderr output; a new worker was started",
            )
            self._resolve(task, envelope_from_full(error_full(task.label, task.op, task.params, err), task.opts))
        if respawn:
            self._spawn(wide=False)

    def _kill(self, rec: _Proc, why: str, task: _Task | None) -> None:
        from cad_for_ai.core.errors import CadError
        from cad_for_ai.runner.cpu import kill_tree

        if rec.proc is not None:
            kill_tree(rec.proc.pid, proc=rec.proc)
        with contextlib.suppress(OSError, AttributeError):
            if rec.conn is not None:
                rec.conn.close()
        with self._cond:
            self._forget(rec)
            if why == "start":
                self._start_failed(f"a worker did not connect within {START_TIMEOUT_S:g} s")
            respawn = not self._closed and not rec.wide
            self._cond.notify_all()
        if task is not None:
            if why == "timeout":
                timeout = task.timeout_s or 0.0
                err = CadError(
                    "E_TIMEOUT",
                    f"{task.op}: timed out after {timeout:g} s; its worker was stopped",
                    "raise timeout_s, or run it as a job (--job)",
                    retry={"timeout_s": max(1.0, timeout) * 4},
                )
            else:
                err = CadError("E_CANCELLED", f"{task.op}: cancelled", "run the call again")
            self._resolve(task, envelope_from_full(error_full(task.label, task.op, task.params, err), task.opts))
        if respawn:
            self._spawn(wide=False)

    def _send_run(self, rec: _Proc, task: _Task) -> None:
        from cad_for_ai.runner.worker import encode, options_to_dict

        context = {**task.context, "timeout_s": task.timeout_s, "exclusive": task.exclusive}
        msg = ["run", task.id, task.op, task.params, options_to_dict(task.opts), context]
        try:
            rec.conn.send_bytes(encode(msg))
        except (OSError, ValueError, AttributeError):
            with self._cond:  # the worker died before the task reached it: queue the task again
                if rec.task is task:
                    rec.task = None
                    task.worker = None
                    task.started = None
                    if not task.done:
                        self._queue.insert(0, task)
                self._cond.notify_all()

    def _schedule(self, now: float) -> tuple[list[tuple[_Proc, _Task]], bool]:
        """Assign queued tasks to idle workers (under the lock); returns the sends and whether a wide worker is
        needed."""
        sends: list[tuple[_Proc, _Task]] = []
        busy = [p for p in self._all() if not p.dead and p.task is not None]
        if any(p.task is not None and p.task.exclusive for p in busy):
            return sends, False
        running_mem = sum(p.task.mem_mb for p in busy if p.task is not None)
        while self._queue:
            task = self._queue[0]
            if task.exclusive:
                if busy or sends:
                    break
                wide = self._wide
                if wide is None or wide.dead:
                    return sends, True
                if wide.conn is None:
                    break
                target = wide
            else:
                idle = [p for p in self._procs if not p.dead and p.conn is not None and p.task is None]
                if not idle:
                    break
                budget = self.mem_budget_mb
                if budget is not None and running_mem > 0 and running_mem + task.mem_mb > budget:
                    break
                target = idle[0]
            self._queue.pop(0)
            if not task.running:
                if not task.future.set_running_or_notify_cancel():
                    task.done = True
                    self._by_future.pop(id(task.future), None)
                    continue
                task.running = True
            target.task = task
            task.worker = target
            task.started = now
            running_mem += task.mem_mb
            sends.append((target, task))
            if task.exclusive:
                break
        return sends, False

    def _manage(self) -> None:
        from cad_for_ai.core.errors import CadError

        while True:
            kills: list[tuple[_Proc, str, _Task | None]] = []
            sends: list[tuple[_Proc, _Task]] = []
            failed: list[_Task] = []
            need_wide = False
            respawns = 0
            with self._cond:
                if self._stopped:
                    return
                now = time.monotonic()
                for rec in self._all():
                    if rec.dead:
                        continue
                    if rec.conn is None:
                        if rec.proc is not None and rec.proc.poll() is not None:
                            rec.dead = True
                            self._forget(rec)
                            self._start_failed(f"a worker exited at start-up with code {rec.proc.returncode}")
                            if not self._closed and not rec.wide and self._broken is None:
                                respawns += 1
                        elif now - rec.spawned > START_TIMEOUT_S:
                            rec.dead = True
                            kills.append((rec, "start", None))
                        continue
                    task = rec.task
                    if task is None:
                        continue
                    if (
                        task.timeout_s is not None
                        and task.started is not None
                        and now > task.started + task.timeout_s + _grace(task.timeout_s)
                    ):
                        rec.dead, rec.task, task.worker = True, None, None
                        kills.append((rec, "timeout", task))
                    elif task.cancel_at is not None and now > task.cancel_at:
                        rec.dead, rec.task, task.worker = True, None, None
                        kills.append((rec, "cancel", task))
                if self._broken is not None and self._queue:
                    failed = list(self._queue)
                    self._queue.clear()
                elif not self._closed:
                    sends, need_wide = self._schedule(now)
                if not (kills or sends or failed or need_wide or respawns):
                    self._cond.wait(0.05)
                    continue
            for rec, task in sends:
                self._send_run(rec, task)
            for rec, why, task in kills:
                self._kill(rec, why, task)
            for task in failed:
                err = CadError(
                    "E_INTERNAL", f"the worker processes do not start: {self._broken}", "run cadforai doctor"
                )
                self._resolve(task, envelope_from_full(error_full(task.label, task.op, task.params, err), task.opts))
            for _ in range(respawns):
                self._spawn(wide=False)
            if need_wide:
                self._spawn(wide=True)


# ---------------------------------------------------------------------------------------------------------------
# the process-wide pool

_POOL: Pool | None = None
_POOL_LOCK = threading.Lock()
_ATEXIT = False


def _mem_budget(value: Any) -> int | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
        return int(value)
    if value == "auto":
        from cad_for_ai.runner.cpu import memory_mb

        mem = memory_mb()
        if mem is None:
            return None
        return max(512, int(mem[1] * 0.8))
    return None


def get_pool() -> Pool:
    """The process-wide pool, created lazily from settings.workers and settings.cpus_per_worker (workers "auto":
    one per CPU slot of the affinity, capped by CADFORAI_MAX_WORKERS) and settings.mem_budget_mb ("auto": 80 % of
    the available RAM). It is shut down when the interpreter exits."""
    global _POOL, _ATEXIT
    with _POOL_LOCK:
        if _POOL is not None and not _POOL.closed:
            return _POOL
        from cad_for_ai.runner.cpu import plan_workers
        from cad_for_ai.runner.lease import partition

        settings = _settings()
        per = max(1, int(getattr(settings, "cpus_per_worker", 2) or 2))
        workers = getattr(settings, "workers", "auto")
        plan = plan_workers(partition()[0], workers if isinstance(workers, int) else "auto", per)
        _POOL = Pool(max(1, len(plan)), cpus_per_worker=per, mem_budget_mb=_mem_budget(settings.mem_budget_mb))
        if not _ATEXIT:
            atexit.register(shutdown_pool)
            _ATEXIT = True
        return _POOL


def shutdown_pool(wait: bool = False) -> None:
    """Shut the process-wide pool down (kills its workers unless wait); the next get_pool() starts a new one."""
    global _POOL
    with _POOL_LOCK:
        pool, _POOL = _POOL, None
    if pool is not None:
        pool.shutdown(wait=wait)
