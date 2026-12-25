"""A pool worker process: `python -m cad_for_ai.runner.worker <address> --name NAME [--wide]` (section 5.3).

It connects back to the parent over multiprocessing.connection with the authkey from its environment
(CADFORAI_WORKER_AUTHKEY, removed from the environment at once so ops and tools never see it), keeps kernels loaded
between tasks, leases a CPU slot and pins itself to it before each task, runs the op through core.execute and
answers with progress, result or error messages. Its descriptor 1 and sys.stdout point at stderr, so prints from
ops, OCCT or plugins never reach a result stream; the parent starts it with stdout redirected to stderr as well.

Messages are JSON arrays sent with send_bytes (no pickles cross the connection; geometry travels as workspace refs):
- parent -> worker: ["run", task_id, op, params, opts, context], ["cancel", task_id], ["stop"]; `opts` holds the
  CallOptions fields, `context` the caller's cwd, session layer, pipeline default layers, file plugins, the hard
  timeout and whether the op is exclusive (threads="all": it leases every slot);
- worker -> parent: ["hello", name, pid, startup], ["progress", task_id, frac, note]*, then
  ["result", task_id, full_envelope_json, since_full_json | null] or ["error", task_id, error_dict].
When the connection breaks (the parent died) the worker exits at once.

The protocol helpers (encode/decode, options and context conversion) live here and are shared with pool.py and
jobs.py.
"""

from __future__ import annotations

import os
import sys

# Captured before anything heavy is imported: the thread variables the parent set at creation, and whether numpy
# had loaded (it must not have, so BLAS reads these variables when it does).
_STARTUP: dict[str, object] = {
    "pid": os.getpid(),
    "numpy_loaded": "numpy" in sys.modules,
    "env": {
        k: os.environ.get(k)
        for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS")
    },
}

import argparse
import contextlib
import dataclasses
import enum
import json
import math
import queue
import re
import threading
import time
import traceback
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from cad_for_ai.core.execute import CallOptions

__all__ = [
    "AUTHKEY_ENV",
    "NAME_ENV",
    "PRELOAD_ENV",
    "address_text",
    "apply_context",
    "decode",
    "encode",
    "main",
    "options_from_dict",
    "options_to_dict",
    "parse_address",
    "startup_info",
    "task_context",
    "to_json_value",
]

AUTHKEY_ENV = "CADFORAI_WORKER_AUTHKEY"
NAME_ENV = "CADFORAI_WORKER"
PRELOAD_ENV = "CADFORAI_WORKER_PRELOAD"


def startup_info() -> dict[str, Any]:
    """What this worker process saw at start-up: pid, thread variables, and whether numpy had loaded."""
    return {"pid": _STARTUP["pid"], "numpy_loaded": _STARTUP["numpy_loaded"], "env": dict(_STARTUP["env"])}  # type: ignore[call-overload]


# ---------------------------------------------------------------------------------------------------------------
# protocol helpers (shared with pool.py and jobs.py)


def to_json_value(value: Any, path: str = "params") -> Any:
    """A JSON-safe copy of a call parameter (tuples to lists, paths to POSIX strings, numpy to lists, enums to
    values). In-memory models and other objects raise E_PARAM_TYPE: parallel calls and jobs pass models as
    workspace refs."""
    from cad_for_ai.core.errors import CadError

    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value
    if isinstance(value, enum.Enum):
        return to_json_value(value.value, path)
    if isinstance(value, PurePath):
        return value.as_posix()
    if isinstance(value, Mapping):
        return {str(k): to_json_value(v, f"{path}.{k}") for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_json_value(v, f"{path}[{i}]") for i, v in enumerate(value)]
    mod = type(value).__module__
    if (mod == "numpy" or mod.startswith("numpy.")) and hasattr(value, "tolist"):
        return to_json_value(value.tolist(), path)
    if hasattr(value, "version_hash") or hasattr(value, "kind"):
        raise CadError(
            "E_PARAM_TYPE",
            f"{path} is an in-memory {type(value).__name__}; parallel calls and jobs take models as refs",
            "save it first (cad.save(model, name)) and pass the name, e.g. model=bracket@v3",
            param=path.split(".", 1)[1].split("[", 1)[0] if "." in path else None,
        )
    raise CadError(
        "E_PARAM_TYPE",
        f"{path} is a {type(value).__name__}, which cannot cross to a worker process",
        "pass JSON values (numbers, strings, lists, objects) or refs",
    )


def encode(msg: Sequence[Any]) -> bytes:
    """One protocol message as compact ASCII JSON bytes."""
    return json.dumps(list(msg), separators=(",", ":"), ensure_ascii=True, allow_nan=True).encode("ascii")


def decode(data: bytes) -> list[Any]:
    """The JSON array of one protocol message."""
    out = json.loads(data.decode("utf-8"))
    if not isinstance(out, list) or not out:
        raise ValueError("protocol message is not a non-empty JSON array")
    return out


def address_text(address: Any) -> str:
    """A listener address as one argv word: "host:port" for TCP, the pipe or socket path otherwise."""
    if isinstance(address, tuple):
        return f"{address[0]}:{address[1]}"
    return str(address)


def parse_address(text: str) -> Any:
    """The inverse of address_text."""
    match = re.match(r"^(\d{1,3}(?:\.\d{1,3}){3}|localhost):(\d+)$", text)
    if match:
        return (match.group(1), int(match.group(2)))
    return text


# CallOptions fields that hold in-process objects (a callable, an Event): never sent to a worker or job.
_LOCAL_OPTIONS = ("progress_hook", "cancel_event")


def options_to_dict(opts: CallOptions) -> dict[str, Any]:
    """The CallOptions fields as JSON values (the in-process hooks are left out)."""
    out: dict[str, Any] = {}
    for f in dataclasses.fields(opts):
        if f.name in _LOCAL_OPTIONS:
            continue
        value = getattr(opts, f.name)
        if isinstance(value, PurePath):
            value = value.as_posix()
        elif isinstance(value, tuple):
            value = list(value)
        out[f.name] = value
    return out


def options_from_dict(data: Mapping[str, Any], **overrides: Any) -> CallOptions:
    """CallOptions from options_to_dict output; unknown keys are ignored, `overrides` win."""
    from cad_for_ai.core.execute import CallOptions

    values: dict[str, Any] = {}
    for f in dataclasses.fields(CallOptions):
        if f.name in overrides:
            values[f.name] = overrides[f.name]
            continue
        if f.name not in data:
            continue
        value = data[f.name]
        default = f.default if f.default is not dataclasses.MISSING else None
        if f.name == "workspace" and value is not None:
            value = Path(value)
        elif isinstance(default, tuple) and isinstance(value, list):
            value = tuple(value)
        values[f.name] = value
    return CallOptions(**values)


def task_context(opts: CallOptions | None = None) -> dict[str, Any]:
    """The caller's context a worker or job runner needs to run a call exactly as in-process: the cwd, the session
    layer (workspace and defaults), the pipeline default layers, the file plugins loaded in this process,
    whether file reads are confined to the workspace (core.workspace.confined(): an MCP server's calls, section 6;
    core issue impl-agent/C1), the calls around this one, whether the code of one of them makes it, and the names that
    only a check among them sees (core.workspace.with_names)."""
    from cad_for_ai.core import execute, link
    from cad_for_ai.core.workspace import private_names, reads_confined, visible_copies

    workspace, defaults = execute.session_state()
    opts = opts or execute.CallOptions()
    ws, resolved = execute.resolve_call(opts)
    assumed = execute.assumed_folder(ws, execute.folder_named(opts))
    try:
        from cad_for_ai.plugins.loader import loaded_files

        plugins = [p.as_posix() for p in loaded_files(include_workspace=not resolved.restricted)]
    except ImportError:
        plugins = []
    return {
        "cwd": Path.cwd().as_posix(),
        "session": {
            "workspace": Path(workspace).as_posix() if workspace is not None else None,
            "defaults": to_json_value(defaults, "session"),
        },
        "pipeline": [to_json_value(dict(layer), "pipeline") for layer in execute.pipeline_layers()],
        "plugins": plugins,
        "root": ws.root.as_posix(),
        "restricted": bool(resolved.restricted),
        "assumed": [assumed[0].as_posix(), assumed[1]] if assumed else None,
        "confined": bool(reads_confined()),
        "names": {folder: dict(names) for folder, names in private_names().items()},
        "copies": visible_copies(),
        "around": list(execute.calls_around()),
        "op_code": execute._OP_CODE.get(),
        "call": link.call_id.get(),
    }


@contextlib.contextmanager
def apply_context(context: Mapping[str, Any]) -> Iterator[None]:
    """Run the block in a task context made by task_context(): cwd, session layer, pipeline layers, plugins, and
    the confinement of file reads (entered first, so plugin files and every ref of the task read confined)."""
    from cad_for_ai.core import execute, link
    from cad_for_ai.core.workspace import confined, copies_from, with_names

    old_cwd = os.getcwd()
    old_session = execute.session_state()
    with contextlib.ExitStack() as stack:
        stack.callback(link.call_id.reset, link.call_id.set(context.get("call")))
        stack.enter_context(link.policy(bool(context.get("restricted"))))
        assumed = context.get("assumed")
        stack.enter_context(link.assume((Path(assumed[0]), str(assumed[1])) if assumed else None))
        if context.get("confined"):
            stack.enter_context(confined())
        stack.enter_context(with_names(dict(context.get("names") or {}), copies_from(context.get("copies"))))
        stack.enter_context(execute.inside(context.get("around") or ()))
        stack.callback(execute._OP_CODE.reset, execute._OP_CODE.set(bool(context.get("op_code"))))
        cwd = context.get("cwd")
        if isinstance(cwd, str) and os.path.isdir(cwd):
            os.chdir(cwd)
            stack.callback(os.chdir, old_cwd)
        session = context.get("session") or {}
        if session:
            ws = session.get("workspace")
            execute.set_session(Path(ws) if ws else None, dict(session.get("defaults") or {}))
            stack.callback(execute.set_session, old_session[0], old_session[1])
        for layer in context.get("pipeline") or ():
            stack.enter_context(execute.pipeline_defaults(dict(layer)))
        plugins = [Path(p) for p in context.get("plugins") or ()]
        if context.get("restricted"):
            from cad_for_ai.core.registry import active
            from cad_for_ai.plugins.loader import forget_file, loaded_files

            old = set(loaded_files()) - set(plugins)
            for path in old:
                forget_file(path)
            if old:
                active().reload()
        if plugins:
            from cad_for_ai.plugins.loader import load_file

            for path in plugins:
                load_file(path)
        yield


# ---------------------------------------------------------------------------------------------------------------
# the worker process


def _redirect_stdout() -> None:
    """Descriptor 1 and sys.stdout to stderr: nothing an op prints can reach a stdout stream."""
    with contextlib.suppress(OSError, ValueError):
        sys.stdout.flush()
    with contextlib.suppress(OSError):
        os.fstat(2)
        os.dup2(2, 1)
    if sys.stderr is not None:
        sys.stdout = sys.stderr
        reconfigure = getattr(sys.stderr, "reconfigure", None)
        if callable(reconfigure):
            with contextlib.suppress(Exception):
                reconfigure(encoding="utf-8", errors="backslashreplace")


class _Worker:
    def __init__(self, conn: Any, name: str, wide: bool) -> None:
        self.conn = conn
        self.name = name
        self.wide = wide
        self.send_lock = threading.Lock()
        self.tasks: queue.Queue[list[Any] | None] = queue.Queue()
        self.state_lock = threading.Lock()
        self.current: tuple[str, threading.Event] | None = None
        self.cancelled: set[str] = set()

    def send(self, msg: Sequence[Any]) -> None:
        data = encode(msg)
        with self.send_lock:
            self.conn.send_bytes(data)

    def read_loop(self) -> None:
        while True:
            try:
                msg = decode(self.conn.recv_bytes())
            except (EOFError, OSError):
                os._exit(0)  # the parent is gone: nobody is left to report to
            except ValueError:
                continue
            kind = msg[0]
            if kind == "run":
                self.tasks.put(msg)
            elif kind == "cancel" and len(msg) > 1:
                with self.state_lock:
                    if self.current is not None and self.current[0] == msg[1]:
                        self.current[1].set()
                    else:
                        self.cancelled.add(str(msg[1]))
            elif kind == "stop":
                self.tasks.put(None)

    def serve(self) -> int:
        reader = threading.Thread(target=self.read_loop, name="cadforai-worker-reader", daemon=True)
        reader.start()
        while True:
            msg = self.tasks.get()
            if msg is None:
                return 0
            self.run_task(msg)

    def run_task(self, msg: list[Any]) -> None:
        from cad_for_ai.core.errors import CadError, wrap

        padded = [*msg, None, None, None, None, None, None][:6]
        _, task_id, op, params, opts_data, context = padded
        task_id = str(task_id)
        context = dict(context or {})
        cancel = threading.Event()
        with self.state_lock:
            if task_id in self.cancelled:
                self.cancelled.discard(task_id)
                cancel.set()
            self.current = (task_id, cancel)
        try:
            if cancel.is_set():
                raise CadError("E_CANCELLED", f"{op}: cancelled before it started", "run the call again")
            self._run(task_id, str(op), dict(params or {}), dict(opts_data or {}), context, cancel)
        except BaseException as exc:
            err = wrap(exc, op=str(op)) if not isinstance(exc, CadError) else exc
            if err.code == "E_INTERNAL":
                traceback.print_exc(file=sys.stderr)
            with contextlib.suppress(OSError, ValueError):
                self.send(["error", task_id, err.to_dict()])
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
        finally:
            with self.state_lock:
                self.current = None

    def _run(
        self,
        task_id: str,
        op: str,
        params: dict[str, Any],
        opts_data: dict[str, Any],
        context: dict[str, Any],
        cancel: threading.Event,
    ) -> None:
        from cad_for_ai.core.execute import execute
        from cad_for_ai.runner import task_hooks
        from cad_for_ai.runner.cpu import pin_current_process
        from cad_for_ai.runner.lease import CpuLease, assume_held

        t0 = time.monotonic()
        timeout = context.get("timeout_s")
        timeout = float(timeout) if isinstance(timeout, (int, float)) and timeout > 0 else None
        lease = CpuLease()
        n = len(lease.slots) if context.get("exclusive") else 1
        cpus = lease.acquire(n, timeout_s=timeout, cancel=cancel)
        try:
            if cpus:
                pin_current_process(cpus)
            remaining = None if timeout is None else max(0.001, timeout - (time.monotonic() - t0))
            opts = options_from_dict(
                {**opts_data, "workspace": context.get("root") or opts_data.get("workspace")},
                timeout_s=remaining,
                parallel=False,
                job=False,
            )
            last = [0.0, None]

            def progress(frac: float, note: str = "") -> None:
                now = time.monotonic()
                if now - last[0] < 0.01 and note == last[1] and frac < 1.0:
                    return  # a flood of identical notes: forward at most one per 10 ms
                last[0], last[1] = now, note
                with contextlib.suppress(OSError, ValueError):
                    self.send(["progress", task_id, float(frac) if math.isfinite(frac) else 0.0, str(note)])

            with apply_context(context), assume_held(cpus), task_hooks(on_progress=progress, cancel=cancel):
                env = execute(op, params, opts)
            full = env.full or json.loads(env.to_json("full"))
            since = (env.render_options or {}).get("since")
            self.send(
                [
                    "result",
                    task_id,
                    json.dumps(full, separators=(",", ":"), ensure_ascii=True, default=str),
                    json.dumps(since, separators=(",", ":"), ensure_ascii=True, default=str)
                    if isinstance(since, Mapping)
                    else None,
                ]
            )
        finally:
            lease.release()


def _preload(modules: Sequence[str]) -> None:
    import importlib

    for name in modules:
        if not name:
            continue
        try:
            importlib.import_module(name)
        except Exception as exc:  # noqa: BLE001 - a failed preload only costs time later; the op reports it
            print(f"cadforai worker: preload of {name} failed: {exc}", file=sys.stderr)


def main(argv: Sequence[str] | None = None) -> int:
    """Serve tasks from the parent at the address in argv until told to stop; returns the exit code."""
    parser = argparse.ArgumentParser(prog="python -m cad_for_ai.runner.worker", add_help=True)
    parser.add_argument("address")
    parser.add_argument("--name", default=os.environ.get(NAME_ENV, "w"))
    parser.add_argument("--wide", action="store_true")
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    key = os.environ.pop(AUTHKEY_ENV, "")
    try:
        authkey = bytes.fromhex(key)
    except ValueError:
        authkey = b""
    if not authkey:
        print("cadforai worker: no authkey in the environment; started by hand?", file=sys.stderr)
        return 2
    _redirect_stdout()
    from multiprocessing.connection import Client

    try:
        conn = Client(parse_address(args.address), authkey=authkey)
    except (OSError, EOFError) as exc:
        print(f"cadforai worker: cannot reach the pool at {args.address}: {exc}", file=sys.stderr)
        return 3
    from cad_for_ai.core import execute

    execute.RUNNER_PROCESS = True
    os.environ["CADFORAI_VIA"] = "worker"
    worker = _Worker(conn, args.name, args.wide)
    worker.send(["hello", args.name, os.getpid(), startup_info()])
    _preload([m.strip() for m in os.environ.get(PRELOAD_ENV, "").split(",")])
    try:
        return worker.serve()
    finally:
        with contextlib.suppress(OSError):
            conn.close()


if __name__ == "__main__":
    # run with -m: later imports of cad_for_ai.runner.worker must get this module, not a second copy
    sys.modules.setdefault("cad_for_ai.runner.worker", sys.modules[__name__])
    raise SystemExit(main())
