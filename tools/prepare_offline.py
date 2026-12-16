"""Assemble or verify an offline Windows desktop kit, without installing or running its inputs."""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import json
import platform
import re
import shutil
import stat
import struct
import sys
import tempfile
import zipfile
from email.parser import BytesParser
from pathlib import Path

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.tags import sys_tags
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import Version

# Use the repository validators and the same inventory format as the installed launcher.
_TOOLS = Path(__file__).resolve().parent
sys.path[:0] = [str(_TOOLS), str(_TOOLS.parent / "launcher" / "src")]
try:
    from build_site import check_text
    from cadforai_launcher import manager, runtime
    from check_distribution import font_assets, member_name
finally:
    del sys.path[:2]

SUMS = "SHA256SUMS.txt"
START = "START-HERE.txt"
RELEASE = "release.json"
KIT = "offline"
ENGINE = "cad-for-ai"
LAUNCHER = "cadforai-launcher"
DESKTOP = re.compile(r"CAD_For_AI-([0-9]+\.[0-9]+\.[0-9]+)-win-(x64|arm64)\.zip")
SUPPORTED = set(sys_tags())


def local(path: Path) -> Path:
    return manager._local(path.absolute())


def checked_file(path: Path, limit: int = 1024**3) -> Path:
    path = local(path)
    if not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise ValueError("Missing or oversized local file")
    return path


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def verify_digest(path: Path, digest: str) -> None:
    require(
        bool(re.fullmatch(r"[a-fA-F0-9]{64}", digest)) and manager.file_hash(path) == digest.lower(),
        "Checksum mismatch",
    )


def verify_records(path: Path) -> None:
    """Validate embedded wheel hashes without importing an installed distribution."""
    with zipfile.ZipFile(path) as archive:
        members = [p for p in archive.infolist() if not p.is_dir()]
        names = {p.filename for p in members}
        require(len(names) == len(members), "Duplicate wheel entry")
        require(sum(p.file_size for p in members) <= 2 * 1024**3, "Wheel exceeds desktop extraction budget")
        (record,) = (p for p in members if p.filename.endswith(".dist-info/RECORD"))
        require(record.file_size <= 16 * 1024**2, "Oversized wheel inventory")
        raw = io.StringIO(archive.read(record).decode("utf-8"), newline="")
        rows = list(csv.reader(raw))
        require(len(rows) == len(names) and all(len(row) == 3 for row in rows), "Invalid wheel inventory")
        require({row[0] for row in rows} == names, "Wheel inventory and contents disagree")
        for name, digest, size in rows:
            if name == record.filename:
                continue
            algorithm, _, expected = digest.partition("=")
            require(algorithm in {"sha256", "sha384", "sha512"}, "Wheel record needs a strong hash")
            require(archive.getinfo(name).file_size == int(size), "Wheel record size mismatch")
            hasher = hashlib.new(algorithm)
            with archive.open(name) as stream:
                for chunk in iter(lambda: stream.read(1024**2), b""):
                    hasher.update(chunk)
            actual = base64.urlsafe_b64encode(hasher.digest()).rstrip(b"=").decode()
            require(actual == expected, "Wheel record checksum mismatch")


def wheel_info(path: Path, expected: str):
    name, version, _, tags = parse_wheel_filename(path.name)
    require(expected == name and not SUPPORTED.isdisjoint(tags), "Unexpected distribution or incompatible wheel tag")
    with zipfile.ZipFile(checked_file(path)) as wheel:
        (meta,) = (item for item in wheel.infolist() if item.filename.endswith(".dist-info/METADATA"))
        require(meta.file_size <= 8 * 1024**2, "Oversized wheel metadata")
        message = BytesParser().parsebytes(wheel.read(meta), headersonly=True)
    require(
        canonicalize_name(message.get("Name", "")) == name and Version(message.get("Version", "")) == version,
        "Wheel filename and package metadata disagree",
    )
    require(
        SpecifierSet(message.get("Requires-Python", "")).contains(platform.python_version()),
        "Incompatible Python version for " + name,
    )
    return version, message


def wheels(engine: Path, launcher: Path, source: Path) -> dict[str, Path]:
    """Take the complete matching dependency graph, excluding obsolete releases and unrelated files."""
    available = {ENGINE: checked_file(engine), LAUNCHER: checked_file(launcher)}
    for path in local(source).glob("*.whl"):
        name, _, _, tags = parse_wheel_filename(path.name)
        if name in {ENGINE, LAUNCHER} or SUPPORTED.isdisjoint(tags):
            continue
        require(name not in available, "Keep one compatible wheel per dependency: " + name)
        available[name] = path

    selected = {}
    seen = set()
    pending = [(ENGINE, ""), (ENGINE, "mcp"), (LAUNCHER, "")]
    while pending:
        name, extra = pending.pop()
        if (name, extra) in seen:
            continue
        seen.add((name, extra))
        require(name in available, "Missing compatible wheel for " + name)
        file = available[name]
        _, meta = wheel_info(file, name)
        selected[name] = file
        if extra:
            require(
                extra in {canonicalize_name(e) for e in meta.get_all("Provides-Extra", [])},
                "Missing extra " + extra + " in " + name,
            )
        for raw in meta.get_all("Requires-Dist", []):
            requirement = Requirement(raw)
            require(not requirement.url, "Direct dependencies cannot be used offline")
            if requirement.marker and not requirement.marker.evaluate({"extra": extra}):
                continue
            require(name != LAUNCHER, "Desktop launcher must have no runtime dependencies")
            dependency = canonicalize_name(requirement.name)
            require(dependency in available, "Missing compatible wheel for " + dependency)
            version = parse_wheel_filename(available[dependency].name)[1]
            require(requirement.specifier.contains(version, prereleases=True), "Incompatible version of " + dependency)
            pending.append((dependency, ""))
            pending.extend((dependency, canonicalize_name(e)) for e in requirement.extras)
    return selected


def public_files(archive: zipfile.ZipFile) -> set[str]:
    names = set()
    for entry in archive.infolist():
        name = member_name(entry.filename, sdist=False)
        require(not stat.S_ISLNK(entry.external_attr >> 16) and name not in names, "Linked or duplicate archive file")
        if not entry.is_dir():
            names.add(name)
    return names


def check_engine(engine: Path, launcher: Path) -> int:
    """Check the embedded public inventory independently of the current checkout's release."""
    docs = "cad_for_ai/data/docs/"
    static = "cad_for_ai/viewer/static/"
    with zipfile.ZipFile(engine) as package:
        names = public_files(package)
        require(
            all(name.startswith(("cad_for_ai/", engine.name.split("-py3-")[0] + ".dist-info/")) for name in names),
            "Unexpected top-level engine file",
        )
        require(package.getinfo(docs + "reference/topics.json").file_size <= 8 * 1024**2, "Oversized topic index")
        topics = json.loads(package.read(docs + "reference/topics.json"))
        require(isinstance(topics, dict), "Invalid topic inventory")
        expected = {docs + page for page in [*topics.values(), "reference/topics.json", "reference/catalog.json"]}
        require(
            docs + "agent-guide.md" in expected and {n for n in names if n.startswith(docs)} == expected,
            "Incomplete public documentation",
        )
        for name in expected:
            require(package.getinfo(name).file_size <= 8 * 1024**2, "Oversized documentation page")
            check_text(name, package.read(name).decode())
        require(package.getinfo(static + "index.html").file_size <= 1024**2, "Oversized viewer index")
        html = package.read(static + "index.html").decode()
        assets = set(re.findall(r'(?:src|href)="/(assets/[\w.-]+)"', html))
        require(
            all(any(a.endswith(ext) for a in assets) for ext in (".js", ".css"))
            and all(static + a in names for a in assets),
            "Missing viewer assets",
        )
        # Match check_distribution.py even when checking an older, self-contained release.
        # Vite emits worker URLs in the JavaScript entry, outside the asset links in index.html.
        for asset in tuple(assets):
            if asset.endswith(".css"):
                require(package.getinfo(static + asset).file_size <= 1024**2, "Oversized viewer stylesheet")
                assets.update(font_assets(package.read(static + asset).decode("utf8")))
            if asset.endswith(".js"):
                require(package.getinfo(static + asset).file_size <= 8 * 1024**2, "Oversized viewer script")
                script = package.read(static + asset).decode("utf8")
                assets.update(re.findall(r"""["'\x60]/(assets/[\w.-]+\.worker-[\w-]+\.js)["'\x60]""", script))
        require(
            {name for name in names if name.startswith(static)}
            == {static + "index.html", *(static + a for a in assets)}
            and all(0 < package.getinfo(static + a).file_size <= 8 * 1024**2 for a in assets),
            "Viewer asset list does not match its entry point",
        )
        fonts = [static + a for a in assets if a.endswith(".woff2")]
        require(sum(package.getinfo(key).file_size for key in fonts) <= 400_000, "Oversized viewer fonts")
        for key in fonts:
            with package.open(key) as font:
                require(font.read(4) == b"wOF2", "Invalid viewer font")
    with zipfile.ZipFile(launcher) as package:
        entries = public_files(package)
        require(
            {"cadforai_launcher/manager.py", "cadforai_launcher/__init__.py"} <= entries
            and all(
                name.startswith(("cadforai_launcher/", launcher.name.split("-py3-")[0] + ".dist-info/"))
                for name in entries
            ),
            "Unexpected launcher contents",
        )
        (scripts,) = (name for name in entries if name.endswith(".dist-info/entry_points.txt"))
        require(
            b"cadforai-engine = cadforai_launcher.manager:main" in package.read(scripts),
            "Missing managed installation command",
        )
    return len(topics)


def host_arch() -> str:
    require(sys.platform == "win32", "Prepare the Windows package on its matching Windows host")
    cpu = platform.machine().lower()
    return {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(cpu, cpu)


def _app_file(data: bytes, start: int, files: dict, name: str) -> bytes:
    """Verify one reviewed in-archive file without extracting or executing application code."""
    problem = f"Missing or invalid desktop file {name}"
    item = {"files": files}
    for part in name.split("/"):
        entries = item.get("files")
        require(isinstance(entries, dict) and isinstance(entries.get(part), dict), problem)
        item = entries[part]
        require("link" not in item and not item.get("unpacked"), problem)
    position, size, integrity = item.get("offset"), item.get("size"), item.get("integrity")
    require(isinstance(position, str) and position.isascii() and position.isdecimal() and len(position) <= 8, problem)
    offset = start + int(position)
    require(type(size) is int and size > 0 and offset + size <= len(data), problem)
    body = data[offset : offset + size]
    require(isinstance(integrity, dict) and integrity.get("hash") == hashlib.sha256(body).hexdigest(), problem)
    return body


def desktop_info(desktop: Path, installer: Path) -> str:
    match = DESKTOP.fullmatch(desktop.name)
    if not match or installer.name != desktop.with_suffix(".exe").name or match[2] != host_arch():
        raise ValueError("Choose matching portable and installer packages for this computer")
    for path in (desktop, installer):
        checked_file(path)
        side = checked_file(path.with_suffix(path.suffix + ".sha256"), 256)
        require(
            side.read_text("ascii") == manager.file_hash(path) + "  " + path.name + "\n", "Desktop checksum mismatch"
        )
    with installer.open("rb") as stream:
        stub = stream.read(1024**2)
        require(stub.startswith(b"MZ") and b"NullsoftInst" in stub, "Expected a Windows NSIS package")
    with zipfile.ZipFile(desktop) as archive:
        names = public_files(archive)
        required = {
            "resources/app.asar",
            "resources/SETUP.md",
            "resources/legal/LICENSE",
            "resources/legal/NOTICE",
            "CAD for AI.exe",
        }
        require(required <= names, "Missing desktop resources")
        with archive.open("CAD for AI.exe") as stream:
            header = stream.read(4096)
        position = struct.unpack_from("<I", header, 60)[0]
        machine = {"x64": 0x8664, "arm64": 0xAA64}[match[2]]
        require(
            header[:2] == b"MZ" and header[position : position + 6] == b"PE\0\0" + struct.pack("<H", machine),
            "Desktop executable does not match the host architecture",
        )
        # Inspect the packaged app metadata in place. No renderer or installation executable runs.
        require(archive.getinfo("resources/app.asar").file_size < 8 * 1024**2, "Oversized application archive")
        data = archive.read("resources/app.asar")
        require(len(data) >= 16, "Incomplete desktop header")
        _, block, _, length = struct.unpack_from("<IIII", data)
        start = 8 + block
        require(16 + length <= start < len(data), "Invalid desktop header")
        index = json.loads(data[16 : 16 + length])
        require(isinstance(index, dict) and isinstance(index.get("files"), dict), "Invalid desktop file index")
        files = index["files"]
        app = json.loads(_app_file(data, start, files, "package.json"))
        require(
            isinstance(app, dict) and app.get("name") == "cad-for-ai-desktop" and app.get("version") == match[1],
            "Unexpected desktop version",
        )
        if Version(match[1]) >= Version("0.1.3"):
            require(app.get("main") == "out/main/main.js", "Unexpected desktop entry point")
            allowlist = _TOOLS.parent / "viewer/desktop/scripts/package-files.json"
            for name in json.loads(allowlist.read_bytes()):
                _app_file(data, start, files, name)
        else:
            # Earlier kits only committed to the offline setup entry point.
            require("offline.js" in files["out"]["files"]["main"]["files"], "Missing offline setup")
    return match[1]


def instructions(record: dict) -> str:
    # Checks authenticate these exact guide bytes too. Retain the original
    # steps for a kit produced with the 0.1.0 desktop shell.
    guided = Version(record["desktop_version"]) >= Version("0.1.1")
    open_setup = "Open Engine setup and expand Install or upgrade from an offline package."
    check_client = ""
    if guided:
        open_setup = """Choose Set up from offline kit. If you have an engine already,
   open Engine setup and expand Install or upgrade from an offline package."""
        check_client = """6. Optional. Open Connect an AI and choose Test local MCP. The local
   check should verify a 10 mm cube and 1,000 cubic millimetres. To check a
   configured AI client, use Copy test request and paste it into that client.

"""
    requirements = f"""You need Python {record["python"]} for Windows
   {record["arch"]} with venv and ensurepip and at least 3 GB of free space."""
    selection = f"""For first setup, choose your trusted
   Python {record["python"]} executable (python.exe) when prompted."""
    if record.get("runtime"):
        requirements = f"""This kit includes Python {record["runtime"]}.
   Allow at least 3 GB of free space. You need no separate Python install."""
        selection = """After entering the checksum below, select
   Check requirements. Review the included Python version. A fresh setup
   copies it into private app storage without registering it on this PC."""
    return f"""CAD for AI for Windows {record["arch"]}  |  Engine {record["engine"]}

Start here

1. Keep this folder together on a local disk. {requirements}
   Confirm that you trust the sender. This local build is unsigned.
   If your computer blocks the app, ask your administrator for help.

2. Extract {record["desktop"]} to a new folder.
   Open CAD for AI.exe inside it. Alternatively, for a per-user installation
   use {record["installer"]}. Choose only one.

3. {open_setup}
   Choose the folder named offline. {selection}

4. Ask the sender to confirm this SHA-256 separately. A value from this
   folder alone does not prove who supplied it. If the values differ, stop.
   For cadforai-install.json, paste these 64 characters into the app:

   {record["manifest_sha256"]}

5. Select Review installation, check the details and choose Install and test.
   Keep the app open until setup finishes. Then try the sample gearbox or
   open your own model. Existing projects and AI clients need a restart
   to use a changed engine. Your AI client settings stay unchanged.

{check_client}For help use File > Check Engine or File > Engine Setup and Recovery.
After an upgrade, Restore engine tests the previous version before switching.
"""


def metadata(folder: Path) -> dict:
    kit = local(folder / KIT)
    (engine,) = kit.glob("cad_for_ai-*.whl")
    (launcher,) = kit.glob("cadforai_launcher-*.whl")
    (desktop,) = folder.glob("*.zip")
    (installer,) = folder.glob("*.exe")
    desktop_version = desktop_info(desktop, installer)
    selected = wheels(engine, launcher, kit)
    manifest = checked_file(kit / manager.LOCK_NAME, 1024**2)
    inventory = json.loads(manifest.read_bytes())
    expected = {manifest, *selected.values()}
    if "runtime" in inventory:
        expected.add(kit / runtime.FOLDER)
        require(parse_wheel_filename(launcher.name)[1] >= Version("0.1.4"), "Update the launcher for runtime support")
    require(set(kit.iterdir()) == expected, "Unexpected file in the offline package")
    version = str(parse_wheel_filename(engine.name)[1])
    require(inventory == manager._inventory(kit, version), "Manifest does not match these wheels or this host")
    for path in selected.values():
        verify_records(path)
    return {
        "cadforai": 1,
        "engine": version,
        "launcher": str(parse_wheel_filename(launcher.name)[1]),
        "python": inventory["python"],
        "platform": inventory["platform"],
        "arch": inventory["arch"],
        "desktop_version": desktop_version,
        "desktop": desktop.name,
        "installer": installer.name,
        "wheels": len(selected),
        "topics": check_engine(engine, launcher),
        "manifest_sha256": manager.file_hash(manifest),
        **({"runtime": inventory["runtime"]["version"]} if "runtime" in inventory else {}),
    }


def files(folder: Path, record: dict) -> list[Path]:
    names = {
        KIT,
        START,
        RELEASE,
        record["desktop"],
        record["installer"],
        record["desktop"] + ".sha256",
        record["installer"] + ".sha256",
    }
    require({p.name for p in folder.iterdir()} == names | {SUMS}, "Unexpected or missing bundle files")
    paths = [checked_file(folder / n) for n in names - {KIT}]
    for path in (folder / KIT).iterdir():
        if path.name == runtime.FOLDER and record.get("runtime"):
            paths.extend(p for p in path.rglob("*") if p.is_file())
        else:
            paths.append(checked_file(path))
    return sorted(paths)


def checksums(folder: Path, record: dict) -> bytes:
    return "".join(
        manager.file_hash(p) + "  " + p.relative_to(folder).as_posix() + "\n" for p in files(folder, record)
    ).encode()


def finish(folder: Path, *, writing: bool = False, sha256: str | None = None) -> dict:
    sums = folder / SUMS
    if not writing:
        checked_file(sums, 1024**2)
        if sha256 is not None:
            verify_digest(sums, sha256)
    record = metadata(folder)
    for filename, body in [
        (RELEASE, json.dumps(record, indent=2, sort_keys=True) + "\n"),
        (START, instructions(record)),
    ]:
        target = folder / filename
        if writing:
            target.write_bytes(body.encode())
        else:
            require(checked_file(target, 1024**2).read_bytes() == body.encode(), "Changed release information")
    if writing:
        sums.touch(exist_ok=False)
        sums.write_bytes(checksums(folder, record))
    else:
        require(sums.read_bytes() == checksums(folder, record), "Bundle checksum mismatch")
    return {"ok": True, **record, "sha256": manager.file_hash(sums)}


def build(
    engine: Path,
    launcher: Path,
    wheelhouse: Path,
    desktop: Path,
    installer: Path,
    dest: Path,
    wheelhouse_sha256: str | None = None,
    python_runtime: Path | None = None,
) -> dict:
    dest = local(dest)
    require(not dest.exists(), "Choose a new destination. Existing folders are preserved.")
    selected = wheels(engine, launcher, wheelhouse)
    desktop_info(desktop, installer)
    approved = {}
    if wheelhouse_sha256 is not None:
        source = checked_file(wheelhouse / manager.LOCK_NAME, 1024**2)
        verify_digest(source, wheelhouse_sha256)
        approved = {r["file"]: r["sha256"] for r in json.loads(source.read_bytes())["wheels"]}
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".offline-") as work:
        staging = Path(work) / "ready"
        kit = staging / KIT
        kit.mkdir(parents=True)
        for name, path in selected.items():
            copy = Path(shutil.copyfile(checked_file(path), kit / path.name))
            if wheelhouse_sha256 is not None and name not in {ENGINE, LAUNCHER}:
                verify_digest(copy, approved.get(path.name, ""))
        for path in (desktop, installer):
            for src in (path, path.with_suffix(path.suffix + ".sha256")):
                shutil.copyfile(checked_file(src), staging / src.name)
        if python_runtime:
            runtime.inventory(
                local(python_runtime),
                f"{sys.version_info.major}.{sys.version_info.minor}",
                host_arch(),
                destination=kit / runtime.FOLDER,
            )
        manager.create_lock(kit, str(parse_wheel_filename(engine.name)[1]))
        report = finish(staging, writing=True)
        staging.rename(dest)
        return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    prepare = commands.add_parser("build", help="Assemble a new folder from reviewed local inputs")
    for key in ["engine", "launcher", "wheelhouse", "desktop", "installer", "dest"]:
        prepare.add_argument("--" + key, type=Path, required=True)
    prepare.add_argument("--wheelhouse-sha256", help="Trusted SHA-256 of an existing dependency manifest")
    prepare.add_argument("--python-runtime", type=Path, help="Reviewed, clean standalone Windows CPython directory")
    check = commands.add_parser("check", help="Verify the complete folder without running it")
    check.add_argument("folder", type=Path)
    check.add_argument("--sha256", help="Trusted SHA-256 of SHA256SUMS.txt")
    args = vars(parser.parse_args())
    try:
        if args.pop("action") == "build":
            result = build(**args)
        else:
            result = finish(local(args["folder"]), sha256=args["sha256"])
    except (ValueError, TypeError, KeyError, OSError, zipfile.BadZipFile, struct.error, RuntimeError, csv.Error) as exc:
        # Never copy file paths, wheel contents or raw package metadata into automation logs.
        safe = (
            str(exc)
            if type(exc) is ValueError and re.fullmatch(r"[A-Za-z0-9 .:-]{1,140}", str(exc))
            else type(exc).__name__
        )
        print(json.dumps({"ok": False, "error": safe}))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
