"""Opt-in management of isolated CAD engines from trusted local wheels."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from email.parser import BytesParser
from pathlib import Path, PurePosixPath
from typing import Any

from . import MAX_RECORD_BYTES, REPAIR_MARKER, VIEWER_PROTOCOL, compatible, file_hash

_VERSION = re.compile(
    r"[0-9]+(?:\.[0-9]+){1,3}(?:(?:a|b|rc)[0-9]+)?(?:\.post[0-9]+)?(?:\.dev[0-9]+)?(?:\+[0-9a-z]+(?:\.[0-9a-z]+)*)?"
)
BIN = "Scripts" if os.name == "nt" else "bin"
EXE = ".exe" if os.name == "nt" else ""
LOCK_NAME = "cadforai-install.json"


def _version(value: Any) -> str:
    if not isinstance(value, str) or len(value) > 96 or not _VERSION.fullmatch(value):
        raise ValueError("Expected a numeric CAD version such as 0.1.1 or 0.2.0.dev1")
    return value


def _local(path: Path) -> Path:
    """Reject relative, network, traversal and redirected destinations, including a dangling symlink."""
    if (
        not path.is_absolute()
        or ".." in path.parts
        or path.anchor == str(path)
        or str(path).startswith(("\\\\", "//"))
        or path.is_symlink()
        or path.resolve() != path
    ):
        raise ValueError("Use an absolute local path without links or parent traversal")
    return path


def _filesystem_path(directory: Path) -> Path:
    """Use extended Windows paths inside an already validated local installation.

    Only the package installer and file traversal need this form. Keep public command
    names and activation records in the same canonical spelling as earlier versions.
    """
    local = _local(directory)
    if os.name == "nt":
        if not re.fullmatch(r"[a-zA-Z]:", local.drive):
            raise ValueError("Expected a local drive for the managed installation")
        return Path("\\\\?\\" + str(local))
    return local


def _command(engine: Path, version: str) -> Path:
    return _local(engine / _version(version) / "venv" / BIN / ("cadforai" + EXE))


def _read(engine: Path) -> dict[str, Any]:
    path = _local(engine / "current.json")
    if not path.exists():
        return {}
    if not path.is_file() or path.stat().st_size > MAX_RECORD_BYTES:
        raise ValueError("Invalid engine record")
    state = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(state, dict) or type(state.get("cadforai")) is not int or state["cadforai"] != 1:
        raise ValueError("Unknown engine record schema")
    if not compatible(state):
        raise ValueError("Incompatible viewer protocol in engine record")
    current = _version(state.get("version"))
    command = _command(engine, current)
    if state.get("argv") not in ([str(command)], [command.as_posix()]):
        raise ValueError("Engine command does not belong to the selected installation")
    if state.get("previous") is not None and _version(state["previous"]) == current:
        raise ValueError("Previous version equals the current version")
    return state


@contextlib.contextmanager
def _exclusive(engine: Path):
    engine.mkdir(parents=True, mode=0o700, exist_ok=True)
    lock = _local(engine / ".install.lock")
    try:
        lock.touch(mode=0o600, exist_ok=False)
    except FileExistsError as exc:
        raise ValueError("Another engine installation or rollback holds the lock") from exc
    try:
        if os.path.lexists(engine / REPAIR_MARKER):
            raise ValueError("An interrupted repair needs recovery before another engine change")
        yield
    finally:
        lock.unlink(missing_ok=True)


def _activate(engine: Path, version: str, original: dict) -> None:
    if _read(engine) != original:
        raise ValueError("The engine selection changed during validation")
    command = _command(engine, version)
    repairing = original.get("version") == version
    record = {
        "cadforai": 1,
        "viewer_protocol": VIEWER_PROTOCOL,
        "version": version,
        "previous": original.get("previous" if repairing else "version"),
        "set_at": time.time(),
        "argv": [str(command)],
        "sha256": file_hash(command),
        "previous_sha256": original.get("previous_sha256" if repairing else "sha256"),
    }
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=engine, delete=False) as pending:
        path = Path(pending.name)
        try:
            json.dump(record, pending, allow_nan=False)
            pending.flush()
            os.fsync(pending.fileno())
        except BaseException:
            pending.close()
            path.unlink(missing_ok=True)
            raise
    try:
        if _read(engine) != original:
            raise ValueError("The engine selection changed during validation")
        os.replace(path, engine / "current.json")
    finally:
        path.unlink(missing_ok=True)


def _metadata(wheel: Path) -> tuple[str, str]:
    """The resolver must see only local wheel candidates, including transitive dependencies."""
    with zipfile.ZipFile(wheel) as archive:
        members = archive.infolist()
        if any(
            "\\" in f.filename
            or PurePosixPath(f.filename).is_absolute()
            or ".." in PurePosixPath(f.filename).parts
            or ":" in f.filename
            for f in members
        ):
            raise ValueError("Unsafe path in wheel")
        meta = [f for f in members if f.filename.endswith(".dist-info/METADATA")]
        if len(meta) != 1 or meta[0].file_size > 8 * 1024 * 1024:
            raise ValueError("Invalid wheel metadata")
        message = BytesParser().parsebytes(archive.read(meta[0]), headersonly=True)
    if any("@" in str(dep) or "://" in str(dep) for dep in message.get_all("Requires-Dist", [])):
        raise ValueError("Direct dependency URLs are not permitted in an offline wheelhouse")
    return str(message.get("Name", "")).lower().replace("_", "-"), str(message.get("Version", ""))


def _wheelhouse(folder: Path, version: str, stage: Path | None) -> Path:
    if not _local(folder).is_dir():
        raise ValueError("Supply a local directory containing the engine wheel and its dependencies")
    if stage is not None:
        stage.mkdir()
    selected = None
    for candidate in sorted(folder.glob("*.whl")):
        if not _local(candidate).is_file():
            raise ValueError("Expected regular wheel files")
        # Work only on private copies. A folder index, source package or newly added file cannot
        # introduce a dependency after verification. A dry run only reads the originals.
        wheel = candidate if stage is None else Path(shutil.copyfile(candidate, stage / candidate.name))
        name, found = _metadata(wheel)
        if name == "cad-for-ai" and found == version:
            if selected is not None:
                raise ValueError("Multiple CAD wheels match this version")
            if not wheel.name.startswith(f"cad_for_ai-{version}-"):
                raise ValueError("CAD wheel filename and metadata disagree")
            selected = wheel
    if selected is None:
        raise ValueError("No matching cad-for-ai wheel in the offline wheelhouse")
    return selected


def _inventory(folder: Path, version: str, *, runtime_root: Path | None = None) -> dict:
    """Describe exactly one platform's trusted offline wheels. Never import or execute a wheel."""
    _version(version)
    _wheelhouse(folder, version, None)
    files = []
    seen = set()
    launcher = None
    for path in sorted(folder.glob("*.whl"), key=lambda p: p.name):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.+!-]*\.whl", path.name):
            raise ValueError("Unexpected wheel filename")
        name, release = _metadata(path)
        if not name or not release or name in seen:
            raise ValueError("Keep exactly one wheel per distribution in a locked wheelhouse")
        seen.add(name)
        if name == "cadforai-launcher":
            if not path.name.startswith(f"cadforai_launcher-{_version(release)}-"):
                raise ValueError("Launcher wheel filename and metadata disagree")
            launcher = path.name
        files.append({"file": path.name, "size": path.stat().st_size, "sha256": file_hash(path)})
    if not launcher:
        raise ValueError("Add the cadforai-launcher wheel to the offline wheelhouse")
    machine = platform.machine().lower()
    result = {
        "cadforai": 1,
        "version": version,
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
        "platform": sys.platform,
        "arch": {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(machine, machine),
        "launcher": launcher,
        "wheels": files,
    }
    from . import runtime

    optional = (runtime_root or folder) / runtime.FOLDER
    if os.path.lexists(optional):
        if sys.platform != "win32":
            raise ValueError("The included Python runtime requires Windows")
        result["runtime"] = runtime.inventory(optional, result["python"], result["arch"])
    return result


def create_lock(wheelhouse: Path, version: str) -> dict:
    record = _inventory(wheelhouse, version)
    path = _local(wheelhouse / LOCK_NAME)
    data = (json.dumps(record, sort_keys=True, indent=2) + "\n").encode()
    if len(data) > 1024**2:
        raise ValueError("Oversized installation manifest")
    with path.open("xb") as target:
        target.write(data)
    return {
        "ok": True,
        "action": "lock",
        "version": version,
        "file": LOCK_NAME,
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": sum(row["size"] for row in record["wheels"] + record.get("runtime", {}).get("files", [])),
    }


def _verify_lock(wheelhouse: Path, copies: Path, version: str, digest: str) -> None:
    path = _local(wheelhouse / LOCK_NAME)
    if not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise ValueError("Missing or invalid installation manifest")
    raw = path.read_bytes()
    if not re.fullmatch(r"[a-fA-F0-9]{64}", digest) or hashlib.sha256(raw).hexdigest() != digest.lower():
        raise ValueError("The installation manifest checksum does not match")
    if json.loads(raw) != _inventory(copies, version, runtime_root=wheelhouse):
        raise ValueError("The offline wheels or Python platform differ from the installation manifest")


def _environment(work: Path) -> dict[str, str]:
    """Keep package installers, app configuration, caches and viewer diagnostics inside this operation."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "SYSTEMROOT",
            "WINDIR",
            "COMSPEC",
            "PATH",
            "PATHEXT",
            "SYSTEMDRIVE",
            "LANG",
            "LC_ALL",
        }
    }
    for key in (
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "XDG_DATA_HOME",
        "XDG_STATE_HOME",
        "XDG_CONFIG_HOME",
        "XDG_CACHE_HOME",
        "TMP",
        "TEMP",
        "TMPDIR",
    ):
        env[key] = str(work)
    return {
        **env,
        "PIP_CONFIG_FILE": os.devnull,
        "CADFORAI_DAEMON": "off",
        "CADFORAI_ALLOW_PLUGINS": "0",
        "CADFORAI_ALLOW_SCRIPTS": "0",
        "CADFORAI_WORKSPACE": str(work),
    }


def _execute(work: Path, argv: list[str], stage: str, timeout: int) -> bytes:
    try:
        proc = subprocess.run(
            argv,
            cwd=work,
            env=_environment(work),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"{stage} timed out") from exc
    if proc.returncode:
        # Viewer output and pip diagnostics can contain local paths or server credentials.
        raise ValueError(f"{stage} failed with status {proc.returncode}")
    return proc.stdout


def _prepare(work: Path, env: Path, wheel: Path, with_mcp: bool) -> None:
    _execute(work, [sys.executable, "-I", "-m", "venv", "--copies", str(env)], "Creating the engine environment", 180)
    python = _local(env / BIN / ("python" + EXE))
    if not python.is_file() or not (env / "pyvenv.cfg").is_file():
        raise ValueError("Missing versioned Python environment")
    pip = [
        str(python),
        "-I",
        "-X",
        "utf8",
        "-m",
        "pip",
        "--isolated",
        "--disable-pip-version-check",
        "--no-input",
        "--no-cache-dir",
    ]
    _execute(
        work,
        [
            *pip,
            "install",
            "--require-virtualenv",
            *(["--prefix", str(_filesystem_path(env))] if os.name == "nt" else []),
            "--no-index",
            "--only-binary=:all:",
            "--find-links",
            str(wheel.parent),
            str(wheel) + ("[mcp]" if with_mcp else ""),
        ],
        "Offline installation (check wheel compatibility and local dependencies)",
        1200,
    )
    _execute(work, [*pip, "check"], "Installed dependency check", 90)


def _probe(work: Path, command: Path, version: str, *, with_mcp: bool = False) -> bool:
    """Verify the candidate before activation. Return true only for a complete MCP proof."""
    if not command.is_file():
        raise ValueError("Selected CAD executable is missing")
    output = _execute(work, [str(command), "view", "--self-test"], "Viewer self-test", 60)
    result = json.loads(output)
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise ValueError("Viewer self-test did not report success")
    if result.get("engine") != version:
        raise ValueError("Viewer self-test reported a different engine version")
    if type(result.get("protocol")) is not int or result["protocol"] != VIEWER_PROTOCOL:
        raise ValueError("Viewer self-test did not confirm the desktop protocol")
    if not with_mcp or "mcp_probe" not in result:
        # Earlier kits did not implement the direct probe. They keep the
        # existing viewer check and must not report successful MCP verification.
        return False
    if type(result["mcp_probe"]) is not int or result["mcp_probe"] != 1:
        raise ValueError("Unrecognized MCP self-test protocol")
    output = _execute(work, [str(command), "connect", "self-test", "--engine-only"], "MCP self-test", 125)
    proof = json.loads(output)
    if not (
        isinstance(proof, dict)
        and proof.get("ok") is True
        and proof.get("engine") == version
        and proof.get("step") == "complete"
        and proof.get("target") == "engine"
        and proof.get("transport") == "stdio"
        and type(proof.get("tools")) is int
        and proof["tools"] >= 7
        and proof.get("verified_tools") == 7
        and proof.get("operation") == "measure.summary"
        and proof.get("watertight") is True
        and proof.get("stored") is True
        and proof.get("size_mm") == [10, 10, 10]
        and proof.get("volume_mm3") == 1000
        and proof.get("pipeline") == "pass"
    ):
        raise ValueError("MCP self-test did not confirm the candidate engine and its measured cube")
    return True


def _launcher_receipt(root: Path) -> str | None:
    """Verify both console wrappers if the desktop shell installed the launcher."""
    launcher = root / "launcher"
    receipt = _local(launcher / "receipt.json")
    if not receipt.exists():
        return None
    if not receipt.is_file() or receipt.stat().st_size > 1024:
        raise ValueError("Invalid launcher receipt")
    data = json.loads(receipt.read_bytes())
    wheel = data.get("wheel") if isinstance(data, dict) else None
    if not isinstance(wheel, str) or not re.fullmatch(r"[a-f0-9]{64}", wheel):
        raise ValueError("Invalid launcher receipt")
    for key, name in (("command", "cadforai"), ("manager", "cadforai-engine")):
        path = _local(launcher / "venv" / BIN / (name + EXE))
        if not path.is_file() or file_hash(path) != data.get(key):
            raise ValueError("Desktop launcher files changed since setup")
    return wheel


def inspect(root: Path, *, check: bool = False) -> dict:
    engine = _local(_local(root) / "engine")
    record = _read(engine)
    current = record.get("version")
    previous = record.get("previous")
    launcher = _launcher_receipt(root)

    def available(version: str | None, key: str) -> bool:
        if not version:
            return False
        file = _command(engine, version)
        return file.is_file() and (record.get(key) is None or file_hash(file) == record[key])

    recovering = os.path.lexists(engine / REPAIR_MARKER)
    if check:
        if recovering:
            raise ValueError("Finish the pending repair or recovery before checking the engine")
        if current is None:
            raise ValueError("No engine is selected")
        if not available(current, "sha256"):
            raise ValueError("Selected CAD executable is missing or changed")
        with tempfile.TemporaryDirectory(prefix="cad-test-") as work:
            _probe(Path(work), _command(engine, current), current)
    return {
        "ok": True,
        "action": "check" if check else "status",
        "viewer_protocol": VIEWER_PROTOCOL if check else record.get("viewer_protocol"),
        "launcher_wheel_sha256": launcher,
        "version": current,
        "available": not recovering and available(current, "sha256"),
        "repair_pending": recovering,
        "previous": previous,
        "previous_available": available(previous, "previous_sha256"),
    }


def change(
    root: Path,
    *,
    version: str | None = None,
    wheelhouse: Path | None = None,
    dry_run: bool = False,
    with_mcp: bool = False,
    lock_sha256: str | None = None,
) -> dict:
    """Install a new version, or roll back when no version or wheelhouse was specified."""
    engine = _local(_local(root) / "engine")
    _launcher_receipt(root)
    installing = version is not None
    if installing != (wheelhouse is not None) or (not installing and (with_mcp or lock_sha256 is not None)):
        raise ValueError("An installation requires a version and a wheelhouse")
    if installing:
        _version(version)
    with contextlib.nullcontext() if dry_run else _exclusive(engine):
        original = _read(engine)
        if not installing:
            version = original.get("previous")
            if version is None:
                raise ValueError("No previous engine version is recorded")
        assert version is not None
        command = _command(engine, version)
        target = _local(engine / version)
        if installing and target.exists():
            raise ValueError("Version directory already exists. Choose a new version or use rollback.")
        if not installing and not command.is_file():
            raise ValueError("Previous CAD executable is missing")
        if (
            not installing
            and original.get("previous_sha256") is not None
            and file_hash(command) != original["previous_sha256"]
        ):
            raise ValueError("Previous CAD executable changed since activation")
        summary = {
            "ok": True,
            "action": "install" if installing else "rollback",
            "dry_run": dry_run,
            "version": version,
            "previous": original.get("version"),
        }
        if dry_run:
            if wheelhouse is not None:
                _wheelhouse(wheelhouse, version, None)
                if lock_sha256 is not None:
                    _verify_lock(wheelhouse, wheelhouse, version, lock_sha256)
            return summary
        created = False
        try:
            with tempfile.TemporaryDirectory(prefix="cad-engine-") as temp:
                work = Path(temp)
                if wheelhouse is not None:
                    wheel = _wheelhouse(wheelhouse, version, work / "wheels")
                    if lock_sha256 is not None:
                        _verify_lock(wheelhouse, wheel.parent, version, lock_sha256)
                    target.mkdir(mode=0o700)
                    created = True
                    # Console scripts embed the absolute venv path. Build at its final location,
                    # then only the small selection record needs to be replaced atomically.
                    _prepare(work, target / "venv", wheel, with_mcp)
                verified = _probe(work, _command(engine, version), version, with_mcp=with_mcp)
                if with_mcp:
                    summary["mcp_verified"] = verified is True
                if created:
                    from .cleanup import record_install

                    record_install(target)
            _activate(engine, version, original)
            return summary
        except BaseException:
            # Remove only a directory this attempt created. Never remove an active or existing environment.
            if created and _local(target) == target and _read(engine).get("version") != version:
                shutil.rmtree(_filesystem_path(target))
            raise


def main(args: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, prog="cadforai-engine")
    commands = parser.add_subparsers(dest="action", required=True)
    prepare = commands.add_parser("lock", help="Record a complete trusted wheelhouse for offline desktop setup")
    prepare.add_argument("--wheelhouse", type=Path, required=True)
    prepare.add_argument("--version", required=True)
    for action in ("install", "rollback", "status", "check", "cleanup", "repair"):
        sub = commands.add_parser(action)
        sub.add_argument(
            "--desktop-root", "--root", type=Path, required=True, help="Absolute desktop installation root"
        )
        if action in ("install", "rollback"):
            sub.add_argument("--dry-run", action="store_true", help="Inspect inputs without creating or changing files")
        if action == "cleanup":
            sub.add_argument("--version", help="Exact obsolete engine version to review or move")
            sub.add_argument(
                "--restore", action="store_true", help="Move a quarantined version back without activation"
            )
            choice = sub.add_mutually_exclusive_group(required=True)
            choice.add_argument("--dry-run", action="store_true", help="List eligible versions and review digests")
            choice.add_argument("--approve", help="Approve one reviewed move using its approve_sha256")
        if action == "repair":
            choice = sub.add_mutually_exclusive_group(required=True)
            choice.add_argument("--dry-run", action="store_true", help="Review the active installation and repair kit")
            choice.add_argument("--approve", help="Approve the exact reviewed repair using its approve_sha256")
        if action in ("install", "repair"):
            sub.add_argument(
                "--wheelhouse", type=Path, required=True, help="Absolute directory of trusted local wheels"
            )
            sub.add_argument("--version", required=True, help="Exact cad-for-ai wheel version")
            sub.add_argument("--with-mcp", action="store_true", help="Also install the mcp extra from local wheels")
            sub.add_argument(
                "--lock-sha256",
                required=action == "repair",
                help="Require a verified cadforai-install.json and matching wheel set",
            )
    options = vars(parser.parse_args(args))
    action = options.pop("action")
    try:
        if action == "lock":
            result = create_lock(**options)
        elif action == "cleanup":
            from .cleanup import cleanup

            result = cleanup(options.pop("desktop_root"), **options)
        elif action == "repair":
            from .repair import repair

            result = repair(options.pop("desktop_root"), **options)
        else:
            root = options.pop("desktop_root")
            result = (
                inspect(root, check=action == "check") if action in ("status", "check") else change(root, **options)
            )
    except (ValueError, RecursionError, zipfile.BadZipFile, OSError) as exc:
        error = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        print(json.dumps({"ok": False, "action": action, "error": error}))
        return 3
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
