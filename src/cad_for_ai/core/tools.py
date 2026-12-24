"""External programs (section 7.2, D22): every slicer, OpenSCAD, FreeCAD, gmsh, CalculiX, Blender, KiCad CLI or CAM
post-processor runs through one ToolAdapter contract.

Lookup, a version probe, an isolated workdir (plus a private data dir for slicers), argument lists only (never a
shell string), CPU affinity and the leased slot inherited, a timeout that kills the process tree, exit codes and
quirks as data, success judged from output files, and repeat-and-hash determinism.

An adapter subclass sets `name` (the config key tools.<name>.exe and the requirement "tool:<name>") and implements
`argv(job, workdir)` (write the inputs into workdir and return the arguments after the program) and
`collect(run, job)` (judge success from run.outputs; raise E_TOOL_FAILED / E_TOOL_NO_OUTPUT with `self.fail`).
Optional class attributes: `executables` (names looked up on PATH, default (name,)), `install_paths` (platform
install locations with %VAR% / $VAR expanded), `version_args` and `version_pattern` (the version probe),
`data_file` ("tools/<name>.json" or "quirks/<name>-<ver>.json": a path relative to the adapter's module, an
absolute path, or an area/name of core.resources). The data file's "exit_codes" map an exit code (signed or
unsigned 32-bit, as text) to {"code", "msg", "fix", "ok"} or to a message; "quirks" are free-form for the adapter.
This module imports the standard library only.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar, NoReturn

if TYPE_CHECKING:
    from cad_for_ai.core.config import Settings
    from cad_for_ai.core.ctx import Ctx

__all__ = ["ToolAdapter", "ToolRun", "describe_tools", "register_tool", "registered_tools", "run_tool"]

_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_VERSIONS: dict[tuple[str, int, int, str], str] = {}
_VERSIONS_LOCK = threading.Lock()
# Never handed to an external program: the pool's authkey and lease partition belong to cadforai processes only.
_PRIVATE_ENV = ("CADFORAI_WORKER_AUTHKEY", "CADFORAI_WORKER", "CADFORAI_LEASE_CPUS", "CADFORAI_LEASE_PER_SLOT")


@dataclass(frozen=True)
class ToolRun:
    """One finished run of an external program: exit code, wall time, its workdir, its log and the output files
    (relative POSIX name -> path: files the program created or changed in workdir). With run_tool(repeat >= 2),
    `digests` holds the normalised output digests of this run and `deterministic` whether every run matched."""

    returncode: int
    seconds: float
    workdir: Path
    log: Path
    outputs: Mapping[str, Path]
    digests: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    deterministic: bool | None = None


class ToolAdapter:
    """Base class of every external-program adapter; subclasses set `name` and implement `argv` and `collect`."""

    name: ClassVar[str]  # "orca"; config key tools.<name>.exe ("auto" -> find())
    # data/tools/<name>.json or data/quirks/<name>-<ver>.json: exit codes, quirks
    data_file: ClassVar[str | None] = None
    private_datadir: ClassVar[bool] = False  # run with an isolated config/data dir (slicers)
    executables: ClassVar[tuple[str, ...]] = ()  # names looked up on PATH; default (name,)
    install_paths: ClassVar[tuple[str, ...]] = ()  # e.g. "%PROGRAMFILES%/OrcaSlicer/orca-slicer.exe"
    version_args: ClassVar[tuple[str, ...]] = ("--version",)
    version_pattern: ClassVar[str] = r"(\d+(?:\.\d+)+)"

    def find(self, settings: Settings) -> Path | None:
        """The executable: config tools.<name>.exe, else PATH, else the platform's install directories."""
        from cad_for_ai.core import link

        tools = getattr(settings, "tools", None) or {}
        conf = tools.get(self.name) if isinstance(tools, Mapping) else None
        if link.restriction() and getattr(settings, "sources", {}).get(f"tools.{self.name}.exe") == "workspace":
            conf = None  # a settings object obtained before trust was revoked
        exe = conf.get("exe", "auto") if isinstance(conf, Mapping) else conf
        if isinstance(exe, str) and exe.strip() and exe.strip() != "auto":
            configured = Path(os.path.expandvars(os.path.expanduser(exe.strip())))
            if configured.is_file():
                return configured
            found = shutil.which(exe.strip())
            return Path(found) if found else None
        for candidate in self.executables or (self.name,):
            found = shutil.which(candidate)
            if found:
                return Path(found)
        for raw in self.install_paths:
            expanded = os.path.expandvars(os.path.expanduser(raw))
            if "%" in expanded or "$" in expanded:
                continue  # a variable this platform does not define
            path = Path(expanded)
            if path.is_file():
                return path
        return None

    def version(self, exe: Path) -> str:
        """The program's version from a probe (help text, or a cached probe output): the first match of
        version_pattern in the output of `exe *version_args`, "unknown" when there is none."""
        try:
            st = Path(exe).stat()
            key = (str(Path(exe).resolve()), st.st_size, st.st_mtime_ns, " ".join(self.version_args))
        except OSError:
            return "unknown"
        with _VERSIONS_LOCK:
            if key in _VERSIONS:
                return _VERSIONS[key]
        from cad_for_ai.runner.cpu import spawn_options

        text = ""
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            out = subprocess.run(
                [str(exe), *self.version_args],
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=30,
                check=False,
                **spawn_options(new_group=False),
            )
            text = (out.stdout or b"").decode("utf-8", "replace") + (out.stderr or b"").decode("utf-8", "replace")
        match = re.search(self.version_pattern, text)
        found = match.group(1) if match else "unknown"
        with _VERSIONS_LOCK:
            _VERSIONS[key] = found
        return found

    def argv(self, job: Any, workdir: Path) -> list[str]:
        """Write the job's inputs into `workdir` and return the argument list after the program (never a shell
        string)."""
        raise NotImplementedError("cad_for_ai.core.tools.ToolAdapter.argv: each adapter subclass implements it")

    def collect(self, run: ToolRun, job: Any) -> Mapping[str, Any]:
        """Judge success from the output files; decode exit codes from data_file; E_TOOL_FAILED / E_TOOL_NO_OUTPUT."""
        raise NotImplementedError("cad_for_ai.core.tools.ToolAdapter.collect: each adapter subclass implements it")

    # -- helpers for subclasses -------------------------------------------------------------------------------------
    def data(self, ctx: Ctx | None = None) -> Mapping[str, Any]:
        """The adapter's data file (exit codes, quirks), or {} without one; read through ctx.data when it is a
        resource, so the call records its digest as a cache dependency."""
        raw = self.data_file
        if not raw:
            return {}
        path = Path(raw)
        module = sys.modules.get(type(self).__module__)
        candidates = [path] if path.is_absolute() else []
        if not path.is_absolute() and getattr(module, "__file__", None):
            candidates.append(Path(module.__file__).resolve().parent / path)  # type: ignore[union-attr,arg-type]
        for candidate in candidates:
            if candidate.is_file():
                try:
                    data = json.loads(candidate.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    return {}
                if ctx is not None:
                    from cad_for_ai.core.reads import note

                    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode("utf-8")).hexdigest()
                    note(ctx.deps, f"tool_data:{self.name}", digest)
                return data if isinstance(data, Mapping) else {}
        rel = raw.replace("\\", "/")
        rel = rel.removeprefix("data/")
        area, _, name = rel.partition("/")
        name = name.removesuffix(".json")
        if not area or not name:
            return {}
        try:
            if ctx is not None:
                found = ctx.data(area, name)
            else:
                from cad_for_ai.core.resources import load_json

                found = load_json(area, name)
        except Exception:  # noqa: BLE001 - incl. a missing file or resources not landed: no exit-code table then
            return {}
        return found if isinstance(found, Mapping) else {}

    def decode_exit(self, returncode: int, data: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
        """The data file's entry for an exit code ({"code", "msg", "fix", "ok", "exit"}), else None. Windows exit codes
        above 2**31 also match their signed form (4294967272 is -24)."""
        table = (data if data is not None else self.data()).get("exit_codes") or {}
        if not isinstance(table, Mapping):
            return None
        keys = [str(returncode)]
        if returncode >= 2**31:
            keys.append(str(returncode - 2**32))
        elif returncode < 0:
            keys.append(str(returncode + 2**32))
        for key in keys:
            entry = table.get(key)
            if isinstance(entry, str):
                return {"msg": entry, "exit": returncode}
            if isinstance(entry, Mapping):
                return {**dict(entry), "exit": returncode}
        return None

    def normalize(self, name: str, content: bytes) -> bytes | None:
        """An output file's bytes with volatile parts (timestamps, temp paths) removed before determinism hashing;
        None leaves the output out of the comparison (a log only some runs write). The base class keeps the bytes
        unchanged."""
        return content

    def cached_version(self, exe: Path) -> str:
        """The program's version without starting it when that is costly (doctor, cache keys): adapters whose
        version() needs a probe run (slicers) return what an earlier probe found, else "unknown"; the base class
        calls version()."""
        return self.version(exe)

    def private_dir(self, workdir: Path) -> Path:
        """An isolated config/data directory inside the workdir (slicers pass it with --datadir)."""
        path = Path(workdir) / "_datadir"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def fail(
        self,
        run: ToolRun,
        msg: str | None = None,
        *,
        code: str = "E_TOOL_FAILED",
        fix: str | None = None,
        data: Mapping[str, Any] | None = None,
    ) -> NoReturn:
        """Raise the CadError of a failed run: the data file's decoded exit code when it has one, the log path, and
        `msg` (what the output files lacked)."""
        from cad_for_ai.core.errors import CadError

        decoded = self.decode_exit(run.returncode, data) or {}
        parts = [f"{self.name} exited with code {run.returncode}"]
        if decoded.get("msg"):
            parts.append(str(decoded["msg"]))
        if msg:
            parts.append(msg)
        raise CadError(
            str(decoded.get("code") or code),
            ": ".join(parts),
            fix or str(decoded.get("fix") or "") or f"read the {self.name} log named in log",
            log=_log_ref(run.log),
        )


# ---------------------------------------------------------------------------------------------------------------
# running


def _snapshot(root: Path) -> dict[str, tuple[int, int]]:
    out: dict[str, tuple[int, int]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != "_datadir"]
        for name in filenames:
            p = Path(dirpath) / name
            with contextlib.suppress(OSError):
                st = p.stat()
                out[p.relative_to(root).as_posix()] = (st.st_size, st.st_mtime_ns)
    return out


def _child_env(adapter: ToolAdapter, cpus: Sequence[int], workspace: Any) -> dict[str, str]:
    from cad_for_ai.core import link
    from cad_for_ai.runner.cpu import thread_env

    env = {k: v for k, v in os.environ.items() if k not in _PRIVATE_ENV}
    if workspace is not None:  # a program that uses the toolkit itself (a design script) works in the call's project
        folder, _ = link.assumed() or (None, "")
        link.hand_on(env, str(workspace.root), assumed=folder == workspace.root)
    env.update(thread_env(len(cpus) or 1))
    return env


def _workspace_of(ctx: Ctx) -> Any:
    return getattr(ctx, "_workspace", None)


def _log_ref(log: Path, workspace: Any = None) -> str:
    """How an error names a tool log: workspace-relative POSIX when it lies in the call's workspace (`workspace`,
    else the running call's: the copy under .cadforai/logs/), else the absolute POSIX path (a detached Ctx keeps
    the temp log)."""
    if workspace is None:
        from cad_for_ai.core.workspace import current

        workspace = current()
    return str(workspace.rel(log)) if workspace is not None else Path(log).as_posix()


def _keep_log(
    ctx: Ctx, adapter: ToolAdapter, index: int, argv: Sequence[str], rc: int | None, seconds: float, log: Path
) -> Path:
    """Copy a run's log to .cadforai/logs/<fs id of the call's result id>.txt (core.log.write_log; appended, one
    section per run) when the call has a workspace; else keep the temp log (deleted with the call's tmpdir).
    `rc` None: the run was killed (timeout or cancel)."""
    workspace = _workspace_of(ctx)
    if workspace is None:
        return log
    try:
        from cad_for_ai.core.log import write_log

        text = log.read_text(encoding="utf-8", errors="replace")
        ended = "killed" if rc is None else f"exit {rc}"
        head = f"== tool {adapter.name} run {index} {ended} after {seconds:.2f} s: {' '.join(argv)}\n"
        rid = (
            getattr(ctx, "rid", "")
            or "r:" + (getattr(ctx, "key", "") or hashlib.sha256(ctx.op.encode("utf-8")).hexdigest())[:8]
        )
        rel = write_log(rid, head + text, workspace=workspace)
        return Path(workspace.root) / rel
    except Exception:  # noqa: BLE001 - incl. NotImplementedError: the temp log stays the record
        return log


def _run_once(
    adapter: ToolAdapter,
    exe: Path,
    args: list[str],
    workdir: Path,
    log: Path,
    timeout_s: float,
    ctx: Ctx,
    index: int = 1,
) -> tuple[int, float]:
    """Run the program once with its output in `log`. A timeout or a cancel kills the process tree, keeps the log
    (.cadforai/logs/) and raises E_TIMEOUT / E_CANCELLED naming it."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.runner.cpu import allowed_cpus, kill_tree, pin_process, spawn_options

    cpus = tuple(getattr(ctx, "cpus", ()) or ())
    failure: CadError | None = None
    rc = 0
    with open(log, "wb") as out:
        t0 = time.monotonic()
        proc = subprocess.Popen(
            [str(exe), *args],
            cwd=workdir,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            env=_child_env(adapter, cpus, _workspace_of(ctx)),
            close_fds=True,
            **spawn_options(),
        )
        if cpus and set(cpus) < set(allowed_cpus()):
            pin_process(proc.pid, cpus)  # in a pool worker the child inherits the slot anyway
        while True:
            try:
                rc = proc.wait(timeout=0.1)
                break
            except subprocess.TimeoutExpired:
                pass
            elapsed = time.monotonic() - t0
            if elapsed > timeout_s:
                kill_tree(proc.pid, proc=proc)
                failure = CadError(
                    "E_TIMEOUT",
                    f"{adapter.name} did not finish within {timeout_s:.3g} s; its process tree was killed",
                    "raise timeout_s, or run it as a job (--job)",
                    retry={"timeout_s": max(1.0, timeout_s) * 4},
                )
                break
            try:
                ctx.check_cancel()
            except CadError as err:
                kill_tree(proc.pid, proc=proc)
                failure = err
                break
    seconds = time.monotonic() - t0
    if failure is not None:
        kept = _keep_log(ctx, adapter, index, [exe.name, *args], None, seconds, log)
        failure.log = _log_ref(kept, _workspace_of(ctx))
        raise failure
    return int(rc), seconds


def _note_program(ctx: Ctx, adapter: ToolAdapter) -> None:
    """The program a registered adapter runs is a cache dependency of the call: another version may answer
    differently."""
    from cad_for_ai.core.execute import _program_digest
    from cad_for_ai.core.reads import note
    from cad_for_ai.core.registry import active

    if active().extension("tool", adapter.name) is not None:
        note(ctx.deps, f"tool:{adapter.name}", _program_digest(adapter.name, ctx._settings))


def run_tool(
    adapter: ToolAdapter, job: Any, *, ctx: Ctx, timeout_s: float, repeat: int = 1
) -> tuple[Mapping[str, Any], ToolRun]:
    """Run an adapter: isolated temp workdir (+ private data dir); the child inherits the worker's CPU affinity and
    leased slot; stdout and stderr captured to .cadforai/logs/; the timeout kills the process tree (taskkill /T /F |
    os.killpg); repeat >= 2 hashes the normalised outputs and reports determinism (W_NONDETERMINISTIC).

    Returns the first run's collect() result and ToolRun (with digests and deterministic when repeat >= 2). The
    workdir is the call's tmpdir: copy outputs you keep (ctx.out_path) before the op returns."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.extensions import SlicerAdapter

    if isinstance(adapter, SlicerAdapter):
        adapter.check_programs(getattr(job, "job", job), ctx.settings)
    exe = adapter.find(ctx.settings)
    if exe is None:
        raise CadError(
            "E_TOOL_MISSING",
            f"{ctx.op} needs the external program of tool '{adapter.name}', which was not found",
            f"install it, or set tools.{adapter.name}.exe in cadforai.json; cadforai doctor lists the tools found",
        )
    adapter.data(ctx)  # the data file (exit codes, quirks) becomes a cache dependency of the call
    _note_program(ctx, adapter)
    deadline = time.monotonic() + max(0.0, float(timeout_s))
    base = ctx.tmpdir()
    runs: list[ToolRun] = []
    results: list[Mapping[str, Any]] = []
    for i in range(1, max(1, int(repeat)) + 1):
        workdir = base / f"run{i}"
        workdir.mkdir(parents=True, exist_ok=True)
        if adapter.private_datadir:
            adapter.private_dir(workdir)
        raw_args = adapter.argv(job, workdir)
        if isinstance(raw_args, (str, bytes)) or not isinstance(raw_args, Sequence):
            raise CadError(
                "E_INTERNAL",
                f"tool adapter {adapter.name}: argv() must return a list of arguments, not {type(raw_args).__name__}",
                "report it: adapters return argument lists, never shell strings",
            )
        args = [os.fspath(a) if isinstance(a, os.PathLike) else str(a) for a in raw_args]
        before = _snapshot(workdir)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise CadError(
                "E_TIMEOUT",
                f"{adapter.name}: no time left for run {i} of {repeat}",
                "raise timeout_s",
                retry={"timeout_s": max(1.0, float(timeout_s)) * 4},
            )
        log = base / f"run{i}.log"
        rc, seconds = _run_once(adapter, exe, args, workdir, log, remaining, ctx, i)
        after = _snapshot(workdir)
        outputs = {name: workdir / name for name, stamp in sorted(after.items()) if before.get(name) != stamp}
        kept = _keep_log(ctx, adapter, i, [exe.name, *args], rc, seconds, log)
        run = ToolRun(rc, seconds, workdir, kept, MappingProxyType(outputs))
        results.append(adapter.collect(run, job))
        runs.append(run)
    first = runs[0]
    if len(runs) >= 2:
        digests: list[dict[str, str]] = []
        for run in runs:
            found: dict[str, str] = {}
            for name, path in run.outputs.items():
                if not path.is_file():
                    continue
                content = adapter.normalize(name, path.read_bytes())
                if content is not None:  # None: the adapter leaves this output out of the comparison
                    found[name] = hashlib.sha256(content).hexdigest()
            digests.append(found)
        names = sorted(set().union(*digests))
        differing = [n for n in names if len({d.get(n) for d in digests}) > 1]
        deterministic = not differing
        if not deterministic:
            shown = ", ".join(differing[:5]) + (" ..." if len(differing) > 5 else "")
            ctx.warn(
                "W_NONDETERMINISTIC",
                f"{adapter.name}: {len(differing)} output(s) differ across {len(runs)} runs: {shown}",
                outputs=differing,
            )
        first = dataclasses.replace(first, digests=MappingProxyType(digests[0]), deterministic=deterministic)
    return results[0], first


# ---------------------------------------------------------------------------------------------------------------
# registration


def register_tool(adapter: type[ToolAdapter]) -> type[ToolAdapter]:
    """Class decorator: register an adapter under adapter.name (meta.doctor lists every registered tool)."""
    from cad_for_ai.core.extensions import extension_owner, record_extension

    if not (isinstance(adapter, type) and issubclass(adapter, ToolAdapter)):
        raise TypeError(f"register_tool: {adapter!r} is not a ToolAdapter subclass")
    name = getattr(adapter, "name", None)
    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise ValueError(f"register_tool: {adapter.__name__}.name must match [a-z][a-z0-9_]*")
    module = adapter.__module__
    owner = extension_owner("tool", name)
    if owner is not None and owner != module:
        raise ValueError(f"register_tool: tool {name!r} is already registered by {owner!r}")
    record_extension("tool", name, adapter, module=module)
    return adapter


def registered_tools() -> dict[str, type[ToolAdapter]]:
    """Every registered adapter by name (the manifest's index imports owners that this process has not loaded)."""
    from cad_for_ai.core.registry import active

    reg = active()
    out: dict[str, type[ToolAdapter]] = {}
    for name in reg.extension_keys("tool"):
        found = reg.extension("tool", name)
        if isinstance(found, type) and issubclass(found, ToolAdapter):
            out[name] = found
    return dict(sorted(out.items()))


def describe_tools(settings: Settings | None = None) -> list[dict[str, Any]]:
    """name, found, path (POSIX) and version of every registered tool (cadforai doctor, meta.doctor)."""
    if settings is None:
        try:
            from cad_for_ai.core.config import load_settings

            settings = load_settings()
        except Exception:  # noqa: BLE001 - incl. NotImplementedError before config lands
            from cad_for_ai.core.config import Settings as _Settings

            settings = _Settings()
    rows = []
    for name, cls in registered_tools().items():
        try:
            adapter = cls()
            exe = adapter.find(settings)
            version = adapter.cached_version(exe) if exe is not None else None
        except Exception as exc:  # noqa: BLE001 - one broken adapter must not hide the others
            rows.append({"name": name, "found": False, "path": None, "version": None, "error": str(exc)[:120]})
            continue
        rows.append(
            {
                "name": name,
                "found": exe is not None,
                "path": exe.as_posix() if exe is not None else None,
                "version": version,
            }
        )
    return rows
