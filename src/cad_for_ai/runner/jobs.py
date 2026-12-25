"""Detached jobs (section 5.3): any call can run as a job (--job, MCP wait_s); heavy ops and design.run with more than
4 steps run as jobs by default from MCP. Runner process: `python -m cad_for_ai.runner.jobs <fs id>`;
jobs/j-<hex>/spec.json, status.json (rewritten atomically) and result.json live in the workspace.

Files of one job (`<workspace>/.cadforai/jobs/j-<hex>/`), each with one writer:
- spec.json: op, params, call options and the caller's context (cwd, session, pipeline defaults, file plugins);
- launch.json: the runner's pid and whether it is detached (written by start_job);
- status.json: JobStatus, rewritten atomically by the runner (progress throttled to 4 writes a second); a progress
  note "k/n rest" sets done=k, of=n, current=rest;
- result.json: the full-precision envelope; runner.log: the runner's stdout and stderr; cancel: the cancel flag.

Windows: the runner starts with CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB; when the
parent's job object forbids breakaway it is started again without it, with detached=false and W_JOB_NOT_DETACHED
(the job may end with its parent). POSIX: start_new_session=True.
"""

from __future__ import annotations

import contextlib
import hashlib
import itertools
import json
import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from cad_for_ai.core.execute import CallOptions
    from cad_for_ai.core.result import Envelope

__all__ = ["JobStatus", "cancel", "job_dir", "list_jobs", "main", "start_job", "status", "wait"]

_COUNTER = itertools.count(1)
_FINAL = ("done", "failed", "cancelled")
_NOT_DETACHED_MSG = "the job runner could not leave the parent's job object; the job ends with its parent"


@dataclass
class JobStatus:
    """The status.json of a job (pid, warn and error are additions to section 5.3's fields)."""

    id: str
    state: Literal["queued", "running", "done", "failed", "cancelled"]
    op: str
    done: int = 0
    of: int = 1
    current: str | None = None
    progress: float = 0.0
    started: float | None = None
    updated: float | None = None
    result: str | None = None  # "r:..."
    detached: bool = True
    pid: int | None = None  # the runner process
    warn: list[dict[str, Any]] = field(default_factory=list)  # W_JOB_NOT_DETACHED
    error: dict[str, Any] | None = None  # the error of a failed or cancelled job


# ---------------------------------------------------------------------------------------------------------------
# files


def _workspace_root(explicit: Path | None = None) -> Path:
    """The workspace of section 4.11 (core.workspace; a minimal discovery until it lands)."""
    if explicit is None:
        from cad_for_ai.core.execute import session_state

        explicit = session_state()[0]
    try:
        from cad_for_ai.core.workspace import Workspace

        return Path(Workspace.find(explicit=explicit).root)
    except NotImplementedError:
        pass
    if explicit is not None:
        return Path(explicit).resolve()
    env = os.environ.get("CADFORAI_WORKSPACE", "").strip()
    if env:
        return Path(env).resolve()
    here = Path.cwd().resolve()
    for d in (here, *here.parents):
        if (d / ".cadforai").is_dir() or (d / "cadforai.json").is_file():
            return d
    return here


def job_dir(jid: str, workspace: Path | None = None) -> Path:
    """<workspace>/.cadforai/jobs/j-<hex> of job `jid` ("j:<hex>" or "j-<hex>")."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.paths import fs_id

    try:
        name = fs_id(jid)
    except ValueError:
        raise CadError(
            "E_REF_SYNTAX", f"{jid!r} is not a job id", "pass the j:<hex> id that --job printed", param="job"
        ) from None
    if not name.startswith("j-"):
        raise CadError("E_REF_SYNTAX", f"{jid!r} is not a job id", "pass the j:<hex> id that --job printed")
    return _workspace_root(workspace) / ".cadforai" / "jobs" / name


def _write_json(path: Path, data: Any) -> None:
    """Atomic write (temp file + os.replace); a Windows PermissionError is retried with backoff (10 ms doubling up to
    1 s, 8 tries)."""
    text = json.dumps(data, separators=(",", ":"), ensure_ascii=True, default=str)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    delay = 0.01
    for attempt in range(8):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 7:
                with contextlib.suppress(OSError):
                    tmp.unlink()
                raise
            time.sleep(delay)
            delay = min(delay * 2, 1.0)


def _read_json(path: Path) -> Any:
    delay = 0.01
    for attempt in range(8):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (PermissionError, ValueError):
            if attempt == 7:
                return None
            time.sleep(delay)
            delay = min(delay * 2, 1.0)
    return None


def _status_from(data: Mapping[str, Any]) -> JobStatus:
    known = {f.name for f in fields(JobStatus)}
    values = {k: v for k, v in data.items() if k in known}
    values.setdefault("state", "queued")
    values.setdefault("op", "")
    values["warn"] = list(values.get("warn") or [])
    return JobStatus(**values)


def _child_env(root: Path, *, assumed: bool) -> dict[str, str]:
    from cad_for_ai.core import link
    from cad_for_ai.runner.lease import LEASE_CPUS_ENV, LEASE_PER_SLOT_ENV
    from cad_for_ai.runner.pool import _child_pythonpath
    from cad_for_ai.runner.worker import AUTHKEY_ENV, NAME_ENV

    drop = (AUTHKEY_ENV, NAME_ENV, LEASE_CPUS_ENV, LEASE_PER_SLOT_ENV)
    env = {k: v for k, v in os.environ.items() if k not in drop}
    link.hand_on(env, root.as_posix(), assumed=assumed)
    env["PYTHONIOENCODING"] = "utf-8"
    pythonpath = _child_pythonpath()
    if pythonpath:
        env["PYTHONPATH"] = pythonpath
    return env


_BREAKAWAY = 0x01000000  # CREATE_BREAKAWAY_FROM_JOB


def _popen(argv: list[str], **kwargs: Any) -> subprocess.Popen[bytes]:
    return subprocess.Popen(argv, **kwargs)


def _spawn_runner(
    argv: list[str], *, cwd: str, env: Mapping[str, str], log: Path
) -> tuple[subprocess.Popen[bytes], bool]:
    """Start the runner; (process, detached). A runner that could not break away gets --not-detached."""
    with open(log, "ab") as out:
        common: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": out,
            "stderr": subprocess.STDOUT,
            "cwd": cwd,
            "env": dict(env),
            "close_fds": True,
        }
        if sys.platform == "win32":
            base = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            try:
                return _popen(argv, creationflags=base | _BREAKAWAY, **common), True
            except OSError as exc:
                # ERROR_ACCESS_DENIED: the parent's job object does not allow breakaway
                if not isinstance(exc, PermissionError) and getattr(exc, "winerror", None) != 5:
                    raise
            return _popen([*argv, "--not-detached"], creationflags=base, **common), False
        return _popen(argv, start_new_session=True, **common), True


def start_job(op: str, params: Mapping[str, Any], opts: CallOptions) -> str:
    """Start a detached job and return "j:<8 hex>". Windows creationflags CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    | CREATE_BREAKAWAY_FROM_JOB (no console windows for its workers); when the parent's job object forbids breakaway,
    retried without it, with detached=false and W_JOB_NOT_DETACHED (the job ends with its parent). POSIX:
    start_new_session=True. Raises CadError for params that cannot be stored (in-memory models)."""
    from cad_for_ai.core.paths import fs_id
    from cad_for_ai.runner.cpu import reap_detached
    from cad_for_ai.runner.pool import _child_launch
    from cad_for_ai.runner.worker import options_to_dict, task_context, to_json_value

    stored = to_json_value(dict(params))
    context = task_context(opts)
    root = Path(context["root"])
    argv, cwd = _child_launch("cad_for_ai.runner.jobs")
    seed = f"{op}|{json.dumps(stored, sort_keys=True, default=str)}|{time.time_ns()}|{os.getpid()}|{next(_COUNTER)}"
    jid = "j:" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:8]
    d = root / ".cadforai" / "jobs" / fs_id(jid)
    d.mkdir(parents=True, exist_ok=False)
    opts_data = options_to_dict(opts)
    opts_data.update(parallel=False, job=False, workspace=root.as_posix(), restricted=context["restricted"])
    now = time.time()
    _write_json(
        d / "spec.json",
        {"id": jid, "op": str(op), "params": stored, "opts": opts_data, "context": context, "created": now},
    )
    _write_json(d / "status.json", asdict(JobStatus(id=jid, state="queued", op=str(op), updated=now)))
    argv.append(fs_id(jid))
    env = _child_env(root, assumed=context["assumed"] is not None)
    proc, detached = _spawn_runner(argv, cwd=cwd, env=env, log=d / "runner.log")
    reap_detached(proc)
    warn = [] if detached else [{"code": "W_JOB_NOT_DETACHED", "msg": _NOT_DETACHED_MSG}]
    _write_json(d / "launch.json", {"pid": proc.pid, "detached": detached, "warn": warn, "started": now})
    return jid


# ---------------------------------------------------------------------------------------------------------------
# status, wait, cancel, list


def status(jid: str, *, workspace: Path | None = None) -> JobStatus:
    """The current status of job `jid` (in `workspace`, else the session's or discovered one); unknown ->
    E_REF_NOT_FOUND. A queued or running job whose runner process is gone without a result is reported as failed."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.runner.cpu import pid_alive

    d = job_dir(jid, workspace)
    data = _read_json(d / "status.json")
    if not isinstance(data, Mapping):
        raise CadError(
            "E_REF_NOT_FOUND",
            f"no job {jid} in this workspace",
            "list the jobs with: cadforai job ls",
            param="job",
        )
    st = _status_from(data)
    launch = _read_json(d / "launch.json")
    if isinstance(launch, Mapping):
        if st.pid is None:
            st.pid = launch.get("pid")
        if launch.get("detached") is False:
            st.detached = False
            if not any(w.get("code") == "W_JOB_NOT_DETACHED" for w in st.warn):
                st.warn = [*st.warn, *list(launch.get("warn") or [])]
    if st.state not in _FINAL:
        full = _read_json(d / "result.json")
        if isinstance(full, Mapping):
            st.state = _final_state(full)
            st.result = str(full.get("id") or "") or None
        elif st.pid is not None and not pid_alive(st.pid):
            # one more look: the runner may have finished between the two reads
            again = _read_json(d / "status.json")
            if isinstance(again, Mapping) and again.get("state") in _FINAL:
                return status(jid, workspace=workspace)
            st.state = "failed"
            st.error = {
                "code": "E_INTERNAL",
                "msg": f"the job runner exited without a result (see {_rel_log(d)})",
                "fix": "run the call again; read the runner log",
            }
    return st


def _rel_log(d: Path) -> str:
    return f".cadforai/jobs/{d.name}/runner.log"


def _final_state(full: Mapping[str, Any]) -> Literal["done", "failed", "cancelled"]:
    if full.get("ok"):
        return "done"
    code = (full.get("error") or {}).get("code") if isinstance(full.get("error"), Mapping) else None
    return "cancelled" if code == "E_CANCELLED" else "failed"


def _job_opts(d: Path) -> CallOptions:
    """The job's call options; their workspace is the job's own root (<root>/.cadforai/jobs/j-<hex>), so the final
    envelope's model refs load from it."""
    from cad_for_ai.runner.worker import options_from_dict

    spec = _read_json(d / "spec.json")
    data = dict(spec["opts"]) if isinstance(spec, Mapping) and isinstance(spec.get("opts"), Mapping) else {}
    return options_from_dict(data, workspace=d.parent.parent.parent)


def _final_envelope(jid: str, st: JobStatus, workspace: Path | None = None) -> Envelope:
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.runner.pool import envelope_from_full, error_full

    d = job_dir(jid, workspace)
    opts = _job_opts(d)
    full = _read_json(d / "result.json")
    if isinstance(full, Mapping):
        return envelope_from_full(full, opts)
    spec = _read_json(d / "spec.json") or {}
    op = str(spec.get("op") or st.op)
    if st.state == "cancelled":
        err = CadError("E_CANCELLED", f"{op}: job {jid} was cancelled", "run the call again")
    else:
        info = st.error or {}
        err = CadError(
            str(info.get("code") or "E_INTERNAL"),
            str(info.get("msg") or f"job {jid} ended without a result"),
            str(info.get("fix") or "run the call again"),
            log=_rel_log(d),
        )
    return envelope_from_full(error_full(op, op, dict(spec.get("params") or {}), err), opts)


def wait(jid: str, timeout_s: float, *, workspace: Path | None = None) -> JobStatus | Envelope:
    """The final envelope when the job ends within timeout_s (an ok=False envelope for a failed or cancelled job),
    else its status (e.g. running, done 4 of 9)."""
    from cad_for_ai.core import execute

    deadline = time.monotonic() + max(0.0, float(timeout_s))
    delay = 0.05
    while True:
        st = status(jid, workspace=workspace)
        if st.state in _FINAL:
            env = _final_envelope(jid, st, workspace)
            execute.go_on_from(env)
            return env
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return st
        time.sleep(min(delay, remaining))
        delay = min(delay * 1.5, 0.5)


def cancel(jid: str, *, workspace: Path | None = None) -> JobStatus:
    """Cancel a job (its running task stops at the next check_cancel) and return its status. When the runner has not
    stopped within 5 s its process tree is killed and the job is marked cancelled."""
    from cad_for_ai.runner.cpu import kill_tree, pid_alive

    d = job_dir(jid, workspace)
    st = status(jid, workspace=workspace)
    if st.state in _FINAL:
        return st
    (d / "cancel").write_text(str(time.time()), encoding="utf-8")
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        st = status(jid, workspace=workspace)
        if st.state in _FINAL:
            return st
        time.sleep(0.1)
    if st.pid is not None and pid_alive(st.pid):
        kill_tree(st.pid)
    st = status(jid, workspace=workspace)
    if st.state not in ("done",):
        st.state = "cancelled"
        st.updated = time.time()
        st.error = {"code": "E_CANCELLED", "msg": f"job {jid} was cancelled", "fix": "run the call again"}
        _write_json(d / "status.json", asdict(st))
    return st


def list_jobs() -> list[JobStatus]:
    """Every job of the workspace, newest first."""
    root = _workspace_root() / ".cadforai" / "jobs"
    if not root.is_dir():
        return []
    out: list[tuple[float, JobStatus]] = []
    for d in root.iterdir():
        if not (d.is_dir() and re.match(r"^j-[0-9a-f]{8,64}$", d.name)):
            continue
        try:
            st = status("j:" + d.name[2:])
        except Exception:  # noqa: BLE001, S112 - one unreadable job must not hide the others
            continue
        created = (_read_json(d / "spec.json") or {}).get("created")
        key = float(created) if isinstance(created, (int, float)) else (st.started or st.updated or 0.0)
        out.append((key, st))
    out.sort(key=lambda row: row[0], reverse=True)
    return [st for _, st in out]


# ---------------------------------------------------------------------------------------------------------------
# the runner process


class _Runner:
    def __init__(self, d: Path, spec: Mapping[str, Any], detached: bool) -> None:
        self.d = d
        self.spec = spec
        self.lock = threading.Lock()
        warn = [] if detached else [{"code": "W_JOB_NOT_DETACHED", "msg": _NOT_DETACHED_MSG}]
        now = time.time()
        self.status = JobStatus(
            id=str(spec.get("id")),
            state="running",
            op=str(spec.get("op")),
            started=now,
            updated=now,
            detached=detached,
            pid=os.getpid(),
            warn=warn,
        )
        self.last_write = 0.0
        self.cancel = threading.Event()

    def write(self, force: bool = False) -> None:
        with self.lock:
            now = time.time()
            if not force and now - self.last_write < 0.25:
                return
            self.last_write = now
            self.status.updated = now
            with contextlib.suppress(OSError):
                _write_json(self.d / "status.json", asdict(self.status))

    def progress(self, frac: float, note: str = "") -> None:
        with self.lock:
            self.status.progress = max(0.0, min(1.0, float(frac)))
            match = re.match(r"^\s*(\d+)\s*/\s*(\d+)\s*(.*)$", note or "")
            if match:
                self.status.done, self.status.of = int(match.group(1)), max(1, int(match.group(2)))
                self.status.current = match.group(3).strip() or None
            else:
                self.status.current = note or None
        self.write()

    def watch_cancel(self) -> None:
        flag = self.d / "cancel"
        while not self.cancel.is_set():
            if flag.exists():
                self.cancel.set()
                return
            time.sleep(0.2)

    def run(self) -> int:
        from cad_for_ai.core.execute import execute
        from cad_for_ai.runner import task_hooks
        from cad_for_ai.runner.worker import apply_context, options_from_dict

        self.write(force=True)
        threading.Thread(target=self.watch_cancel, name="cadforai-job-cancel", daemon=True).start()
        opts = options_from_dict(dict(self.spec.get("opts") or {}), parallel=False, job=False)
        with (
            apply_context(dict(self.spec.get("context") or {})),
            task_hooks(on_progress=self.progress, cancel=self.cancel),
        ):
            env = execute(str(self.spec.get("op")), dict(self.spec.get("params") or {}), opts)
        full = dict(env.full or json.loads(env.to_json("full")))
        if self.status.warn:
            known = {str(w.get("code")) for w in full.get("warn") or ()}
            full["warn"] = [*(full.get("warn") or []), *[w for w in self.status.warn if w["code"] not in known]]
        _write_json(self.d / "result.json", full)
        with self.lock:
            self.status.state = _final_state(full)
            self.status.result = str(full.get("id") or "") or None
            if self.status.state == "done":
                self.status.progress = 1.0
                self.status.done = self.status.of
            elif isinstance(full.get("error"), Mapping):
                self.status.error = dict(full["error"])
        self.write(force=True)
        return 0


def main(argv: Sequence[str] | None = None) -> int:
    """The job runner process: run the job stored under the fs id in argv and record its status and result."""
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("usage: python -m cad_for_ai.runner.jobs j-<hex> [--not-detached]", file=sys.stderr)
        return 2
    with contextlib.suppress(OSError):
        os.dup2(2, 1)  # nothing reaches a stdout stream (both already go to runner.log)
    if sys.stderr is not None:
        sys.stdout = sys.stderr
    d = job_dir(args[0])
    spec = _read_json(d / "spec.json")
    if not isinstance(spec, Mapping):
        print(f"cadforai job runner: no spec.json in {d}", file=sys.stderr)
        return 3
    launch = _read_json(d / "launch.json")
    detached = "--not-detached" not in args
    if isinstance(launch, Mapping) and launch.get("detached") is False:
        detached = False
    from cad_for_ai.core import execute

    execute.RUNNER_PROCESS = True
    os.environ["CADFORAI_VIA"] = "job"
    runner = _Runner(d, spec, detached)
    try:
        return runner.run()
    except BaseException as exc:  # noqa: BLE001 - the failure is recorded in status.json for wait/status
        import traceback

        traceback.print_exc()
        with runner.lock:
            runner.status.state = "failed"
            runner.status.error = {
                "code": "E_INTERNAL",
                "msg": f"the job runner failed: {type(exc).__name__}: {exc}"[:200],
                "fix": "read the runner log",
                "log": _rel_log(d),
            }
        runner.write(force=True)
        return 1


if __name__ == "__main__":
    # run with -m: later imports of cad_for_ai.runner.jobs must get this module, not a second copy
    sys.modules.setdefault("cad_for_ai.runner.jobs", sys.modules[__name__])
    raise SystemExit(main())
