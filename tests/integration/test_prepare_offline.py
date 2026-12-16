"""Verify offline bundle assembly with inert local files. No system installer or wheel is executed."""

import base64
import hashlib
import importlib
import json
import struct
import sys
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def wheel(
    folder: Path, name: str, version: str = "1.0", headers: str = "", extra: dict | None = None, broken: bool = False
):
    base = f"{name}-{version}"
    info = base + ".dist-info"
    files = {
        info
        + "/METADATA": f"Metadata-Version: 2.2\nName: {name.replace('_', '-')}\nVersion: {version}\n{headers}\n".encode(),
        info + "/WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        name + "/__init__.py": b"raise AssertionError('Do not execute the fixture')",
    }
    if name == "cad_for_ai":
        docs = name + "/data/docs/"
        static = name + "/viewer/static/"
        files.update(
            {
                docs + "reference/topics.json": b'{"guide":"agent-guide.md"}',
                docs + "reference/catalog.json": b"{}",
                docs + "agent-guide.md": b"Measure a part.",
                static + "index.html": b'<link href="/assets/view.css"><script src="/assets/view.js"></script>',
                static + "assets/view.css": b"main {}",
                static + "assets/view.js": b"// fixture",
            }
        )
    if name == "cadforai_launcher":
        files[name + "/manager.py"] = b"# Fixture"
        files[info + "/entry_points.txt"] = b"[console_scripts]\ncadforai-engine = cadforai_launcher.manager:main\n"
    files.update(extra or {})
    path = folder / (base + "-py3-none-any.whl")
    with zipfile.ZipFile(path, "w") as archive:
        records = []
        for key, body in files.items():
            digest = base64.urlsafe_b64encode(hashlib.sha256(body).digest()).rstrip(b"=").decode()
            archive.writestr(key, b"x" * len(body) if broken and key.endswith(".py") else body)
            records.append(f"{key},sha256={digest},{len(body)}")
        record = info + "/RECORD"
        archive.writestr(record, "\n".join([*records, record + ",,"]) + "\n")
    return path


def _app_archive(version: str, fault: str = "") -> bytes:
    app = {"version": version, "name": "cad-for-ai-desktop", "main": "out/main/main.js"}
    files = {}
    data = bytearray()
    if version == "0.1.0":
        paths = ["package.json", "out/main/offline.js"]
    else:
        paths = json.loads(
            (Path(__file__).resolve().parents[2] / "viewer/desktop/scripts/package-files.json").read_bytes()
        )
    for path in paths:
        helper = path == "out/main/windowSize.js"
        if helper and fault == "missing":
            continue
        parts = path.split("/")
        tree = files
        for folder in parts[:-1]:
            tree = tree.setdefault(folder, {"files": {}})["files"]
        body = json.dumps(app).encode() if path == "package.json" else path.encode()
        item = {"size": len(body), "offset": str(len(data)), "integrity": {"hash": sha(body)}}
        if helper and fault == "offset":
            item["offset"] = "-4"
        if helper and fault == "unpacked":
            item["unpacked"] = True
        if helper and fault == "link":
            item["link"] = "out/main/main.js"
        tree[parts[-1]] = item
        data.extend(b"x" * len(body) if helper and fault == "bytes" else body)
    index = json.dumps({"files": files}).encode()
    block = len(index) + 8 + int(fault == "header") * len(data)
    return struct.pack("<IIII", 4, block, len(index) + 4, len(index)) + index + data


def native(folder: Path, version: str = "0.1.0", fault: str = ""):
    desktop = folder / f"CAD_For_AI-{version}-win-x64.zip"
    installer = desktop.with_suffix(".exe")
    installer.write_bytes(b"MZ...NullsoftInst")
    # Minimal headers identify the expected CPU and packaged app. These bytes cannot execute.
    header = b"MZ".ljust(60, b"\0") + struct.pack("<I", 64) + b"PE\0\0" + struct.pack("<H", 0x8664)
    with zipfile.ZipFile(desktop, "w") as package:
        package.writestr("CAD for AI.exe", header)
        package.writestr("resources/app.asar", _app_archive(version, fault))
        for key in ["legal/LICENSE", "legal/NOTICE", "SETUP.md"]:
            package.writestr("resources/" + key, b"fixture")
    for path in [desktop, installer]:
        path.with_suffix(path.suffix + ".sha256").write_text(
            sha(path.read_bytes()) + "  " + path.name + "\n", encoding="ascii"
        )
    return desktop, installer


@pytest.fixture
def bundle(monkeypatch, tmp_path):
    tmp_path = tmp_path.resolve()
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools"))
    tool = importlib.import_module("prepare_offline")
    # Test the Windows archive reader on every CI platform using pure Python wheel tags.
    monkeypatch.setattr(tool, "host_arch", lambda: "x64")
    source = tmp_path / "reviewed dependencies"
    source.mkdir()
    wheel(source, "cad_for_ai", "0.1.0")
    launcher = wheel(source, "cadforai_launcher")
    wheel(source, "mcp", headers='Provides-Extra: host\nRequires-Dist: support>=1; extra == "host"')
    wheel(source, "support")
    wheel(source, "unrelated")
    digest = tool.manager.create_lock(source, "0.1.0")["sha256"]
    headers = (
        'Provides-Extra: mcp\nRequires-Dist: mcp[host]; extra == "mcp"\nRequires-Dist: unused; python_version < "2.7"'
    )
    engine = wheel(tmp_path, "cad_for_ai", "0.2.0", headers=headers)
    desktop, installer = native(tmp_path)
    return tool, {
        "engine": engine,
        "launcher": launcher,
        "wheelhouse": source,
        "desktop": desktop,
        "installer": installer,
        "dest": tmp_path / "private build",
        "wheelhouse_sha256": digest,
    }


def test_current_desktop_verifies_all_modules_without_launching_an_installer(bundle, tmp_path):
    tool, _ = bundle
    files = native(tmp_path, "0.1.3")
    assert tool.desktop_info(*files) == "0.1.3"


@pytest.mark.parametrize("fault", ["missing", "bytes", "unpacked", "offset", "link", "header"])
def test_incomplete_desktop_is_rejected_even_with_matching_archive_digests(bundle, tmp_path, fault):
    tool, _ = bundle
    files = native(tmp_path, "0.1.3", fault)
    with pytest.raises(ValueError, match="header" if fault == "header" else "windowSize"):
        tool.desktop_info(*files)


def _python_tree(source: Path) -> Path:
    """Tiny fake interpreter files for the offline packer. Never execute them."""
    header = bytearray(256)
    header[:2] = b"MZ"
    header[60:64] = (96).to_bytes(4, "little")
    header[96:102] = b"PE\0\0\x64\x86"
    abi = f"{sys.version_info.major}{sys.version_info.minor}"
    for path in [
        "LICENSE.txt",
        "Lib/os.py",
        "Lib/encodings/__init__.py",
        "Lib/ensurepip/__init__.py",
        "Lib/ensurepip/_bundled/pip-1.0-py3-none-any.whl",
        "Lib/venv/__init__.py",
        "Lib/venv/scripts/nt/venvlauncher.exe",
        f"python{abi}.dll",
        "Lib/site-packages/personal.py",
        "Lib/__pycache__/cached.pyc",
        "Scripts/installer.exe",
    ]:
        target = source / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(path, encoding="utf-8")
    (source / "include").mkdir()
    (source / "include/patchlevel.h").write_text(
        f'#define PY_VERSION "3.{sys.version_info.minor}.10"\n', encoding="ascii"
    )
    (source / "python.exe").write_bytes(header)
    return source


def test_standalone_runtime_checks_files_and_platform_without_running_them(bundle, tmp_path):
    tool, _ = bundle
    src = _python_tree(tmp_path / "source")
    target = tmp_path / "staged"
    python = f"3.{sys.version_info.minor}"
    contents = tool.runtime.inventory(src, python, "x64", destination=target)
    assert contents == tool.runtime.inventory(target, python, "x64")
    assert not (target / "Scripts").exists()
    assert not (target / "Lib/site-packages").exists()
    assert not (target / "Lib/__pycache__").exists()
    with pytest.raises(ValueError, match="architecture"):
        tool.runtime.inventory(target, python, "arm64")
    for path in ("Lib/sitecustomize.py", "Lib/extra.pth", "Lib/usercustomize.py", "other.exe"):
        extra = target / path
        extra.touch()
        with pytest.raises(ValueError):
            tool.runtime.inventory(target, python, "x64")
        extra.unlink()
    (target / "LICENSE.txt").unlink()
    with pytest.raises(ValueError, match="Incomplete"):
        tool.runtime.inventory(target, python, "x64")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows CPython runtime kit")
def test_optional_runtime_covered_by_release_and_launcher_checksums(bundle, tmp_path):
    tool, args = bundle
    args["launcher"] = wheel(tmp_path, "cadforai_launcher", "0.1.4")
    args["python_runtime"] = _python_tree(tmp_path / "clean runtime")
    result = tool.build(**args)
    dest = args["dest"]
    assert result["runtime"] == f"3.{sys.version_info.minor}.10"
    assert result == tool.finish(dest, sha256=result["sha256"])
    assert "no separate Python" in (dest / tool.START).read_text(encoding="utf-8")
    assert "offline/python-runtime/python.exe" in (dest / tool.SUMS).read_text(encoding="utf-8")
    folder = dest / "offline"
    tool.manager._verify_lock(folder, folder, "0.2.0", result["manifest_sha256"])
    (folder / "python-runtime" / "Lib" / "os.py").write_text("different", encoding="utf-8")
    with pytest.raises(ValueError, match="manifest"):
        tool.manager._verify_lock(folder, folder, "0.2.0", result["manifest_sha256"])
    with pytest.raises(ValueError, match="Manifest"):
        tool.finish(dest, sha256=result["sha256"])


def test_build_and_verify_reproducibly(bundle, tmp_path, monkeypatch, capsys):
    tool, args = bundle
    dest = args["dest"]
    result = tool.build(**args)
    assert result["ok"] and result["engine"] == "0.2.0" and result["wheels"] == 4
    assert result == tool.finish(dest, sha256=result["sha256"])
    assert result == tool.build(**{**args, "dest": dest.with_name("second copy")})
    inventory = json.loads((dest / "offline" / "cadforai-install.json").read_bytes())
    assert sorted(row["file"].split("-")[0] for row in inventory["wheels"]) == [
        "cad_for_ai",
        "cadforai_launcher",
        "mcp",
        "support",
    ]
    assert result["manifest_sha256"] in (dest / "START-HERE.txt").read_text(encoding="utf-8")
    legacy = tool.instructions(result)
    assert "Open Engine setup and expand" in legacy and "Test local MCP" not in legacy
    for version in ("0.1.1", "0.1.10"):
        guided = tool.instructions({**result, "desktop_version": version})
        assert "Set up from offline kit" in guided and "Test local MCP" in guided
        assert "Copy test request" in guided and guided.count(result["manifest_sha256"]) == 1
    for file in ("START-HERE.txt", "release.json", "SHA256SUMS.txt"):
        assert str(tmp_path).encode() not in (dest / file).read_bytes()
    with pytest.raises(ValueError, match="preserved"):
        tool.build(**args)
    monkeypatch.setattr(sys, "argv", ["prepare_offline", "check", str(dest), "--sha256", result["sha256"]])
    assert tool.main() == 0
    assert json.loads(capsys.readouterr().out) == result


@pytest.mark.parametrize("target", ["ledger", "guide", "unexpected", "desktop", "installer", "manifest", "dependency"])
def test_verification_rejects_changes_without_repairing_them(bundle, target):
    tool, args = bundle
    folder = args["dest"]
    report = tool.build(**args)
    changed = {
        "ledger": folder / "SHA256SUMS.txt",
        "guide": folder / "START-HERE.txt",
        "unexpected": folder / "offline" / "sensitive.txt",
        "installer": folder / args["installer"].name,
        "desktop": folder / args["desktop"].name,
        "manifest": folder / "offline" / "cadforai-install.json",
        "dependency": next((folder / "offline").glob("support-*.whl")),
    }[target]
    changed.write_bytes(b"changed")
    with pytest.raises((ValueError, zipfile.BadZipFile)):
        tool.finish(folder, sha256=report["sha256"])
    assert changed.read_bytes() == b"changed"


@pytest.mark.parametrize("mode", ["complete", "missing", "extra", "empty"])
def test_vite_worker_inventory(bundle, mode):
    tool, args = bundle
    files = {
        "cad_for_ai/viewer/static/assets/view.js": b"new Worker(new URL(\x60/assets/pick.worker-De8_5.js\x60,import.meta.url))"
    }
    if mode != "missing":
        files["cad_for_ai/viewer/static/assets/pick.worker-De8_5.js"] = (
            b"" if mode == "empty" else b"self.onmessage = () => {}"
        )
    if mode == "extra":
        files["cad_for_ai/viewer/static/assets/stale.worker-Q.js"] = b"// stale"
    wheel(args["engine"].parent, "cad_for_ai", "0.2.0", headers="Provides-Extra: mcp", extra=files)
    if mode == "complete":
        assert tool.build(**args)["ok"]
    else:
        with pytest.raises(ValueError, match="Viewer asset list"):
            tool.build(**args)


@pytest.mark.parametrize(
    "fault", ["digest", "replaced", "missing", "duplicate", "version", "url", "python", "private", "record", "cpu"]
)
def test_incompatible_source_stops_before_destination_appears(bundle, fault, monkeypatch):
    tool, args = bundle
    source = args["wheelhouse"]
    if fault == "digest":
        args["wheelhouse_sha256"] = "0" * 64
    elif fault == "replaced":
        wheel(source, "support", extra={"support/added.py": b"change"})
    elif fault == "missing":
        next(source.glob("support-*.whl")).unlink()
    elif fault == "duplicate":
        wheel(source, "support", "2.0")
    elif fault == "version":
        next(source.glob("support-*.whl")).rename(source / "support-0.4-py3-none-any.whl")
    elif fault == "url":
        wheel(source, "support", headers="Requires-Dist: hidden @ https://example.invalid/something.whl")
    elif fault == "python":
        wheel(source, "support", headers="Requires-Python: <3")
    elif fault == "private":
        wheel(
            args["engine"].parent,
            "cad_for_ai",
            "0.2.0",
            headers="Provides-Extra: mcp",
            extra={"cad_for_ai/data/docs/design/secret.md": b"local"},
        )
    elif fault == "record":
        wheel(args["engine"].parent, "cad_for_ai", "0.2.0", headers="Provides-Extra: mcp", broken=True)
    else:
        monkeypatch.setattr(tool, "host_arch", lambda: "arm64")
    with pytest.raises(ValueError):
        tool.build(**args)
    assert not args["dest"].exists()
    assert not list(args["dest"].parent.glob(".offline-*"))
