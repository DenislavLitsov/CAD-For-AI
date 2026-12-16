"""Build tiny wheels in private temporary folders, without importing or building the CAD project."""

from __future__ import annotations

import base64
import hashlib
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
manager = importlib.import_module("cadforai_launcher.manager")
launcher = importlib.import_module("cadforai_launcher")
sys.path.pop(0)


def wheel(folder: Path, version: str, *, name="cad_for_ai", requires="", valid=True, nested="") -> Path:
    base = f"{name}-{version}"
    metadata = f"{base}.dist-info"
    files = {
        f"{metadata}/METADATA": f"Metadata-Version: 2.1\nName: {name.replace('_', '-')}\nVersion: {version}\n{requires}\n",
        f"{metadata}/WHEEL": "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        f"{name}/__init__.py": f"VERSION = {version!r}\n",
    }
    if nested:
        files[nested] = "test: int\n"
    if name == "cad_for_ai":
        files[f"{metadata}/entry_points.txt"] = "[console_scripts]\ncadforai = cad_for_ai:main\n"
        files[f"{name}/__init__.py"] += f"""
import json, os, sys
def main():
    if sys.argv[1:] == ["view", "--self-test"]:
        assert not os.environ.get("CADFORAI_USER_TEST_SETTING")
        assert os.environ["CADFORAI_ALLOW_PLUGINS"] == "0"
        assert os.environ["CADFORAI_ALLOW_SCRIPTS"] == "0"
        assert os.path.samefile(os.environ["HOME"], os.getcwd())
        assert sys.prefix != sys.base_prefix
        print(json.dumps({{"ok": {valid!r}, "engine": VERSION, "protocol": 1}}))
        return 0
    print(VERSION)
"""
    target = folder / f"{base}-py3-none-any.whl"
    with ZipFile(target, "w") as archive:
        rows = []
        for path, content in files.items():
            body = content.encode()
            digest = base64.urlsafe_b64encode(hashlib.sha256(body).digest()).rstrip(b"=").decode()
            archive.writestr(path, body)
            rows.append(f"{path},sha256={digest},{len(body)}")
        rows.append(f"{metadata}/RECORD,,")
        archive.writestr(f"{metadata}/RECORD", "\n".join(rows) + "\n")
    return target


class ManagerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.root = self.work / "Desktop test"
        self.engine = self.root / "engine"
        self.pointer = self.engine / "current.json"
        self.wheels = self.work / "Offline wheels"
        self.wheels.mkdir()

    def cli(self, action, *options, status=0):
        with redirect_stdout(StringIO()) as stdout:
            code = manager.main([action, "--desktop-root", str(self.root), *options])
        self.assertEqual(code, status, stdout.getvalue())
        reply = json.loads(stdout.getvalue())
        self.assertEqual(reply["ok"], code == 0)
        return reply

    def install(self, version, *options, status=0):
        return self.cli("install", "--version", version, "--wheelhouse", str(self.wheels), *options, status=status)

    def test_dry_run_and_status_are_read_only(self):
        wheel(self.wheels, "1.0.0")
        with patch.object(manager.subprocess, "run", side_effect=AssertionError):
            self.assertFalse(self.cli("status")["available"])
            self.cli("check", status=3)
            self.cli("rollback", "--dry-run", status=3)
            plan = self.install("1.0.0", "--dry-run")
            self.assertEqual(plan["version"], "1.0.0")
            self.assertTrue(plan["dry_run"])
            self.assertFalse(self.root.exists())

    def test_locked_install_rejects_replaced_wheels_and_manifest_before_execution(self):
        cad = wheel(self.wheels, "1.0.0")
        with self.assertRaisesRegex(ValueError, "launcher"):
            manager.create_lock(self.wheels, "1.0.0")
        wheel(self.wheels, "0.1.0", name="cadforai_launcher")
        digest = manager.create_lock(self.wheels, "1.0.0")["sha256"]
        with self.assertRaises(FileExistsError):
            manager.create_lock(self.wheels, "1.0.0")
        with patch.object(manager, "_prepare", side_effect=AssertionError):
            self.install("1.0.0", "--dry-run", "--lock-sha256", digest)
            self.install("1.0.0", "--lock-sha256", "0" * 64, status=3)
            with ZipFile(cad, "a") as archive:
                archive.writestr("added.txt", "modified after review")
            self.install("1.0.0", "--lock-sha256", digest, status=3)
            self.assertFalse(self.pointer.exists())
            self.assertFalse((self.engine / "1.0.0").exists())

    def test_locked_install_is_unambiguous(self):
        wheel(self.wheels, "1.0.0")
        wheel(self.wheels, "0.1.0", name="cadforai_launcher")
        wheel(self.wheels, "1.0", name="tool")
        wheel(self.wheels, "2.0", name="tool")
        with self.assertRaisesRegex(ValueError, "one wheel"):
            manager.create_lock(self.wheels, "1.0.0")

    def test_invalid_inputs(self):
        for version in ["..", "../outside", "1.0/..", "1.2.3.", "v0.1.0", "1.2:bad", "1.2\\dir", "1.2+"]:
            with self.subTest(version=version):
                self.install(version, "--dry-run", status=3)
        self.install("1.0.0", "--dry-run", status=3)
        for path in (Path("relative"), Path(self.work.anchor), self.work / ".." / "outside"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                manager.inspect(path)
        self.assertFalse(self.root.exists())

    def test_external_dependencies_are_rejected(self):
        wheel(self.wheels, "1.0.0")
        wheel(self.wheels, "0.1", name="dependency", requires="Requires-Dist: other @ https://example.invalid/x.whl\n")
        with patch.object(manager.subprocess, "run", side_effect=AssertionError):
            error = self.install("1.0.0", status=3)
        self.assertIn("Direct dependency URLs", error["error"])
        self.assertFalse(self.pointer.exists())
        self.assertFalse((self.engine / "1.0.0").exists())

    def test_preserve_existing_and_locked_files(self):
        marker = self.engine / "1.0" / "existing"
        marker.parent.mkdir(parents=True)
        marker.write_text("unchanged", encoding="utf-8")
        self.install("1.0", status=3)
        self.assertEqual(marker.read_text(encoding="utf-8"), "unchanged")
        with manager._exclusive(self.engine):
            self.install("1.1", status=3)
        self.assertFalse(self.pointer.exists())

    def test_invalid_pointers_never_execute(self):
        self.engine.mkdir(parents=True)
        for previous, argv in (("../outside", [str(manager._command(self.engine, "1.0"))]), ("1.1", [sys.executable])):
            body = json.dumps({"cadforai": 1, "version": "1.0", "previous": previous, "argv": argv})
            self.pointer.write_text(body, encoding="utf-8")
            with patch.object(manager.subprocess, "run", side_effect=AssertionError):
                self.cli("rollback", status=3)
                self.cli("check", status=3)
            self.assertEqual(self.pointer.read_text(encoding="utf-8"), body)

    def test_failed_probe_and_atomic_publication(self):
        wheel(self.wheels, "1.0.0")
        with patch.object(manager, "_prepare"), patch.object(manager, "_probe", side_effect=ValueError("self-test")):
            self.install("1.0.0", status=3)
        self.assertFalse(self.pointer.exists())
        self.assertFalse((self.engine / "1.0.0").exists())
        with (
            patch.object(manager, "_prepare"),
            patch.object(manager, "_probe"),
            patch.object(manager.os, "replace", side_effect=PermissionError),
        ):
            self.install("1.0.0", status=3)
        self.assertEqual(list(self.engine.iterdir()), [])

    def test_self_test_must_acknowledge_the_exact_version(self):
        executable = self.work / "stub"
        executable.touch()
        for reply in (b"{}", b'{"ok":true}', b'{"ok":true,"engine":"1.0"}', b'{"ok":false,"engine":"2.0"}'):
            with (
                self.subTest(reply=reply),
                patch.object(manager, "_execute", return_value=reply),
                self.assertRaises(ValueError),
            ):
                manager._probe(self.work, executable, "2.0")

    def test_self_test_requires_the_desktop_protocol(self):
        executable = self.work / "stub"
        executable.touch()
        for protocol in (None, True, 2, "1"):
            reply = json.dumps({"ok": True, "engine": "2.0", "protocol": protocol}).encode()
            with patch.object(manager, "_execute", return_value=reply), self.assertRaisesRegex(ValueError, "protocol"):
                manager._probe(self.work, executable, "2.0")

    def test_candidate_self_test_must_use_the_new_engine_and_read_back_the_correct_volume(self):
        executable = self.work / "stub"
        executable.touch()
        reply = {"ok": True, "engine": "2.0", "protocol": 1, "mcp_probe": 1}
        proof = {
            "ok": True,
            "engine": "2.0",
            "step": "complete",
            "target": "engine",
            "transport": "stdio",
            "tools": 7,
            "verified_tools": 7,
            "operation": "measure.summary",
            "watertight": True,
            "stored": True,
            "size_mm": [10, 10, 10],
            "volume_mm3": 1000,
            "pipeline": "pass",
        }
        with patch.object(manager, "_execute", side_effect=[json.dumps(reply), json.dumps(proof)]) as run:
            self.assertTrue(manager._probe(self.work, executable, "2.0", with_mcp=True))
            self.assertEqual(run.call_args.args[1], [str(executable), "connect", "self-test", "--engine-only"])
        for key, wrong in (
            *((name, None) for name in proof),
            ("engine", "1.0"),
            ("target", "launcher"),
            ("volume_mm3", 999),
            ("tools", 6),
            ("stored", 1),
            ("size_mm", [12, 10, 10]),
            ("verified_tools", 6),
            ("pipeline", "fail"),
        ):
            bad = {**proof, key: wrong}
            with (
                self.subTest(field=key, wrong=wrong),
                patch.object(manager, "_execute", side_effect=[json.dumps(reply), json.dumps(bad)]),
                self.assertRaisesRegex(ValueError, "MCP self-test"),
            ):
                manager._probe(self.work, executable, "2.0", with_mcp=True)

    def test_older_kits_and_viewer_only_installs_do_not_claim_mcp_verification(self):
        command = self.work / "engine"
        command.touch()
        viewer = {"ok": True, "engine": "2.0", "protocol": 1}
        for with_mcp, info in [(True, viewer), (False, {**viewer, "mcp_probe": 1})]:
            with patch.object(manager, "_execute", return_value=json.dumps(info)) as run:
                self.assertFalse(manager._probe(self.work, command, "2.0", with_mcp=with_mcp))
                self.assertEqual(run.call_count, 1)
        for invalid in [True, None, "1", 2]:
            with (
                patch.object(manager, "_execute", return_value=json.dumps({**viewer, "mcp_probe": invalid})),
                self.assertRaisesRegex(ValueError, "MCP self-test protocol"),
            ):
                manager._probe(self.work, command, "2.0", with_mcp=True)

    def test_bad_mcp_proof_rejects_an_upgrade_and_restores_an_interrupted_repair(self):
        self._installed()
        original = self.pointer.read_bytes()
        installed = manager._command(self.engine, "3.0")

        def prepare(work, env, wheel, with_mcp):
            self.assertTrue(with_mcp)
            command = manager._command(self.engine, env.parent.name)
            command.parent.mkdir(parents=True)
            command.write_bytes(b"candidate")

        def execute(work, argv, stage, timeout):
            self.assertEqual(self.pointer.read_bytes(), original)
            self.assertEqual(Path(argv[0]).read_bytes(), b"candidate")
            if argv[1] == "view":
                version = Path(argv[0]).parents[2].name
                return json.dumps({"ok": True, "engine": version, "protocol": 1, "mcp_probe": 1}).encode()
            self.assertEqual(argv[1:], ["connect", "self-test", "--engine-only"])
            return b'{"ok":false,"error":{"msg":"private path"}}'

        wheel(self.wheels, "4.0")
        with (
            patch.object(manager, "_prepare", side_effect=prepare),
            patch.object(manager, "_execute", side_effect=execute),
        ):
            result = self.install("4.0", "--with-mcp", status=3)
            self.assertIn("MCP self-test", result["error"])
            self.assertFalse((self.engine / "4.0").exists())
            self.assertEqual(self.pointer.read_bytes(), original)
            installed.write_bytes(b"damaged")
            args = [*self.repair_kit(), "--with-mcp"]
            approval = self.cli("repair", *args, "--dry-run")["approve_sha256"]
            repair = self.cli("repair", *args, "--approve", approval, status=3)
            self.assertIn("MCP self-test", repair["error"])
            self.assertNotIn("private path", str(result) + str(repair))
            self.assertEqual(installed.read_bytes(), b"damaged")
            self.assertEqual(self.pointer.read_bytes(), original)
            self.assertFalse((self.engine / launcher.REPAIR_MARKER).exists())
            self.assertEqual(manager._command(self.engine, "2.0").read_bytes(), b"2.0")

    def _installed(self):
        def prepare(work, env, wheel, with_mcp):
            command = manager._command(self.engine, env.parent.name)
            command.parent.mkdir(parents=True)
            command.write_bytes(env.parent.name.encode())
            (env / "pyvenv.cfg").write_bytes(b"test")

        with patch.object(manager, "_prepare", side_effect=prepare), patch.object(manager, "_probe"):
            for version in ("1.0", "2.0", "3.0"):
                wheel(self.wheels, version)
                self.install(version)
        return self.cli("cleanup", "--dry-run")["candidates"][0]["approve_sha256"]

    def repair_kit(self, version="3.0", *, nested=""):
        folder = self.work / ("Repair wheels " + version)
        folder.mkdir()
        wheel(folder, version, nested=nested)
        wheel(folder, "0.1.2", name="cadforai_launcher")
        digest = manager.create_lock(folder, version)["sha256"]
        return ["--version", version, "--wheelhouse", str(folder), "--lock-sha256", digest]

    def test_repair_rebuilds_missing_command_preserving_rollback_and_backup(self):
        self._installed()
        command = manager._command(self.engine, "3.0")
        command.unlink()
        args = self.repair_kit()
        original = json.loads(self.pointer.read_bytes())
        with (
            patch.object(manager, "_probe", side_effect=AssertionError),
            patch.object(manager, "_prepare", side_effect=AssertionError),
        ):
            review = self.cli("repair", *args, "--dry-run", "--with-mcp")
            self.assertTrue(review["changed"])
            self.assertEqual(review["previous"], "2.0")
            self.assertFalse((self.engine / launcher.REPAIR_MARKER).exists())
            self.assertFalse(command.exists())
            self.cli("repair", *args, "--approve", review["approve_sha256"], status=3)

        def prepare(work, env, wheel, with_mcp):
            self.assertTrue(with_mcp)
            self.assertEqual(env, self.engine / "3.0" / "venv")
            self.assertTrue(self.cli("status")["repair_pending"])
            self.assertFalse(self.cli("status")["available"])
            command.parent.mkdir(parents=True)
            command.write_bytes(b"new")

        with patch.object(manager, "_prepare", side_effect=prepare), patch.object(manager, "_probe") as probe:
            applied = self.cli("repair", *args, "--with-mcp", "--approve", review["approve_sha256"])
            self.assertEqual(probe.call_args.args[1:], (command, "3.0"))
            self.assertEqual(probe.call_args.kwargs, {"with_mcp": True})
            self.assertEqual(command.read_bytes(), b"new")
            self.assertEqual((self.engine / applied["backup"] / "original/venv/pyvenv.cfg").read_bytes(), b"test")
            updated = json.loads(self.pointer.read_bytes())
            for key in ("version", "previous", "previous_sha256", "argv"):
                self.assertEqual(updated[key], original[key])
            self.assertNotEqual(updated["sha256"], original["sha256"])
            self.assertFalse(self.cli("repair", *args, "--dry-run")["changed"])
            self.assertEqual(self.cli("rollback")["version"], "2.0")
            self.assertEqual(self.cli("rollback")["version"], "3.0")

    def test_repair_rejects_another_version_stale_approval_projects_and_unowned_directories(self):
        self._installed()
        args = self.repair_kit()
        pointer = self.pointer.read_bytes()
        folder = self.engine / "3.0"
        with patch.object(manager, "_prepare", side_effect=AssertionError):
            self.cli("repair", *self.repair_kit("2.0"), "--dry-run", status=3)
            self.cli("repair", *args[:-1], "0" * 64, "--dry-run", status=3)
            review = self.cli("repair", *args, "--dry-run")
            command = manager._command(self.engine, "3.0")
            command.write_bytes(b"changed")
            self.cli("repair", *args, "--approve", review["approve_sha256"], status=3)
            project = folder / "venv/.cadforai"
            project.mkdir()
            self.cli("repair", *args, "--dry-run", status=3)
            project.rmdir()
            touched = folder / "unrelated"
            touched.write_bytes(b"mine")
            self.cli("repair", *args, "--dry-run", status=3)
            touched.unlink()
            receipt = folder / ".cadforai-managed.json"
            receipt.write_bytes((self.engine / "2.0/.cadforai-managed.json").read_bytes())
            self.cli("repair", *args, "--dry-run", status=3)
            receipt.unlink()
            self.cli("repair", *args, "--dry-run", status=3)
            self.assertEqual(self.pointer.read_bytes(), pointer)
            self.assertEqual(command.read_bytes(), b"changed")
            self.assertFalse(list(self.engine.glob(".repair*")))

    def test_failed_repair_preserves_selection_and_both_environments(self):
        self._installed()
        args = self.repair_kit()
        before = self.pointer.read_bytes()
        command = manager._command(self.engine, "3.0")
        command.write_bytes(b"broken")
        token = self.cli("repair", *args, "--dry-run")["approve_sha256"]

        def prepare(*_):
            command.parent.mkdir(parents=True)
            command.write_bytes(b"failed replacement")

        with (
            patch.object(manager, "_prepare", side_effect=prepare),
            patch.object(manager, "_probe", side_effect=ValueError("self test failed")),
        ):
            self.cli("repair", *args, "--approve", token, status=3)
        self.assertEqual(self.pointer.read_bytes(), before)
        self.assertEqual(command.read_bytes(), b"broken")
        (backup,) = self.engine.glob(".repair-backup-*")
        self.assertEqual(
            (backup / "failed" / command.relative_to(self.engine / "3.0")).read_bytes(), b"failed replacement"
        )
        self.assertFalse((self.engine / launcher.REPAIR_MARKER).exists())

    def test_interrupted_repair_keeps_recovery_record_and_blocks_changes(self):
        self._installed()
        args = self.repair_kit()
        token = self.cli("repair", *args, "--dry-run")["approve_sha256"]
        rename = Path.rename

        def locked(path, dest):
            if path.name == "original":
                raise PermissionError("locked")
            return rename(path, dest)

        with patch.object(manager, "_prepare", side_effect=OSError()), patch.object(Path, "rename", locked):
            self.cli("repair", *args, "--approve", token, status=3)
        marker = json.loads((self.engine / launcher.REPAIR_MARKER).read_bytes())
        self.assertEqual(marker["selection"], json.loads(self.pointer.read_bytes()))
        self.assertTrue((self.engine / marker["backup"] / "original/venv/pyvenv.cfg").is_file())
        self.assertTrue(self.cli("status")["repair_pending"])
        self.assertFalse(self.cli("status")["available"])
        with patch.object(manager, "_probe", side_effect=AssertionError):
            self.cli("rollback", status=3)
            self.cli("check", status=3)
            self.cli("repair", *args, "--dry-run", status=3)

    @unittest.skipUnless(os.name == "nt", "requires a Windows venv without lib64 symlinks")
    def test_real_offline_repair_saves_the_installed_copy(self):
        self.root = self.work / "Шарнір Δ"
        self.engine = self.root / "engine"
        self.pointer = self.engine / "current.json"
        nested = "cad_for_ai/" + "deep-package-folder/" * 9 + "type_stub.pyi"
        args = self.repair_kit("1.0", nested=nested)
        self.addCleanup(shutil.rmtree, manager._filesystem_path(self.root), ignore_errors=True)
        self.cli("install", *args)
        relative = Path("1.0/venv/Lib/site-packages") / nested
        self.assertGreater(len(str(self.engine / relative)), 260)
        long_file = manager._filesystem_path(self.engine) / relative
        self.assertTrue(long_file.is_file())
        self.assertFalse(self.cli("repair", *args, "--dry-run")["changed"])
        command = manager._command(self.engine, "1.0")
        command.write_bytes(b"damaged executable")
        review = self.cli("repair", *args, "--dry-run")
        applied = self.cli("repair", *args, "--approve", review["approve_sha256"])
        self.assertIsNone(applied["previous"])
        self.assertTrue(self.cli("check")["available"])
        self.assertTrue(long_file.is_file())
        backup = self.engine / applied["backup"] / "original"
        self.assertEqual((backup / command.relative_to(self.engine / "1.0")).read_bytes(), b"damaged executable")

    def test_internal_long_paths_never_accept_external_prefixes(self):
        for path in (Path("relative"), self.work / ".." / "outside", Path("//server/share/offline")):
            with self.assertRaises(ValueError):
                manager._filesystem_path(path)
        if os.name == "nt":
            with self.assertRaises(ValueError):
                manager._filesystem_path(Path("\\\\?\\" + str(self.work)))

    def test_cleanup_review_one_version_and_restore(self):
        token = self._installed()
        project = self.root / "project" / ".cadforai" / "names.json"
        project.parent.mkdir(parents=True)
        project.write_bytes(b"project")
        settings = self.root / "settings.json"
        settings.write_bytes(b"settings")
        (self.engine / "0.5").mkdir()
        pointer = self.pointer.read_bytes()
        candidate = self.engine / "1.0"
        with patch.object(manager, "_probe", side_effect=AssertionError):
            preview = self.cli("cleanup", "--dry-run")
            self.assertEqual(preview["skipped"][0]["version"], "0.5")
            self.assertEqual([x["version"] for x in preview["candidates"]], ["1.0"])
            self.assertEqual((preview["current"], preview["previous"]), ("3.0", "2.0"))
            self.cli("cleanup", "--approve", token, status=3)
            for version in ("3.0", "2.0", "0.5", "../1.0"):
                self.cli("cleanup", "--version", version, "--approve", token, status=3)
            self.cli("cleanup", "--version", "1.0", "--approve", "0" * 64, status=3)
            self.assertTrue(candidate.is_dir())
            self.assertFalse((self.engine / ".quarantine").exists())
        with patch.object(manager, "_probe") as probe:
            result = self.cli("cleanup", "--version", "1.0", "--approve", token)
            self.assertEqual([call.args[2] for call in probe.call_args_list], ["3.0", "2.0"])
            self.assertEqual(result["moved"], "1.0")
            self.assertFalse(candidate.exists())
            undo = self.cli("cleanup", "--restore", "--dry-run")["candidates"][0]["approve_sha256"]
            self.assertNotEqual(token, undo)
            self.cli("cleanup", "--restore", "--version", "1.0", "--approve", token, status=3)
            self.cli("cleanup", "--restore", "--version", "1.0", "--approve", undo)
        self.assertTrue(candidate.is_dir())
        self.assertEqual(self.pointer.read_bytes(), pointer)
        self.assertEqual((project.read_bytes(), settings.read_bytes()), (b"project", b"settings"))

    def test_cleanup_detects_changed_selection_contents_and_failed_rollback_probe(self):
        token = self._installed()
        args = ("cleanup", "--version", "1.0", "--approve", token)
        with manager._exclusive(self.engine):
            self.cli(*args, status=3)
        with patch.object(manager, "_probe", side_effect=[None, ValueError("unusable rollback")]):
            self.cli(*args, status=3)
        with patch.object(manager, "_probe"):
            self.cli("rollback")
        with patch.object(manager, "_probe", side_effect=AssertionError):
            self.cli(*args, status=3)
            fresh = self.cli("cleanup", "--dry-run")["candidates"][0]["approve_sha256"]
            self.assertNotEqual(fresh, token)
            config = self.engine / "1.0" / "venv" / "pyvenv.cfg"
            config.write_bytes(b"user")
            self.cli(*args[:-1], fresh, status=3)
            self.assertEqual(config.read_bytes(), b"user")
            self.assertEqual(self.cli("cleanup", "--dry-run")["candidates"], [])
            manager._command(self.engine, "3.0").write_bytes(b"broken rollback")
            self.cli("cleanup", "--dry-run", status=3)

    def test_cleanup_rechecks_after_probes_and_preserves_links(self):
        token = self._installed()
        source = self.engine / "1.0" / "venv"
        extra = source / "drawing.stl"
        with patch.object(manager, "_probe", side_effect=lambda *args: extra.write_bytes(b"user file")):
            self.cli("cleanup", "--version", "1.0", "--approve", token, status=3)
        self.assertEqual(extra.read_bytes(), b"user file")
        link = source / "linked"
        try:
            link.symlink_to(extra)
        except OSError:
            link.hardlink_to(extra)
        reason = self.cli("cleanup", "--dry-run")["skipped"][0]["reason"]
        self.assertTrue("Linked" in reason or "shared" in reason)
        self.assertEqual(link.read_bytes(), b"user file")

    def test_launcher_receipt_and_protocol_mismatch(self):
        self._installed()
        folder = self.root / "launcher"
        exe = folder / "venv" / manager.BIN
        exe.mkdir(parents=True)
        data = {"wheel": "0" * 64}
        for key, name in (("command", "cadforai"), ("manager", "cadforai-engine")):
            path = exe / (name + manager.EXE)
            path.write_bytes(key.encode())
            data[key] = launcher.file_hash(path)
        (folder / "receipt.json").write_text(json.dumps(data), encoding="utf-8")
        state = self.cli("status")
        self.assertEqual((state["viewer_protocol"], state["launcher_wheel_sha256"]), (1, data["wheel"]))
        path.write_bytes(b"unexpected manager")
        self.cli("status", status=3)
        self.cli("cleanup", "--dry-run", status=3)
        record = json.loads(self.pointer.read_bytes())
        record["viewer_protocol"] = 2
        self.pointer.write_text(json.dumps(record), encoding="utf-8")
        with self.assertRaises(ValueError):
            launcher.engine_argv(folder / "venv")

    def test_concurrent_selection_change_preserves_the_newer_record(self):
        self.engine.mkdir(parents=True)
        current = json.dumps({"cadforai": 1, "version": "2.0", "argv": [str(manager._command(self.engine, "2.0"))]})
        self.pointer.write_text(current, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed"):
            manager._activate(self.engine, "1.0", {})
        self.assertEqual(self.pointer.read_text(encoding="utf-8"), current)
        self.assertEqual(list(self.engine.iterdir()), [self.pointer])

    def test_install_check_rollback_and_failure(self):
        wheel(self.wheels, "1.0.0", requires="Provides-Extra: mcp\nRequires-Dist: local-helper==1.0; extra == 'mcp'\n")
        wheel(self.wheels, "1.0", name="local_helper")
        wheel(self.wheels, "1.1.0.dev1+test")
        wheel(self.wheels, "1.2.0", valid=False)
        with patch.dict(
            os.environ, {"CADFORAI_USER_TEST_SETTING": "must not leak", "PIP_TARGET": str(self.work / "outside")}
        ):
            self.install("1.0.0", "--with-mcp")
        self.assertFalse((self.work / "outside").exists())
        self.assertTrue(any((self.engine / "1.0.0").rglob("local_helper/__init__.py")))
        self.assertEqual(self.cli("check")["version"], "1.0.0")
        self.cli("rollback", status=3)
        self.install("1.1.0.dev1+test")
        self.assertEqual(self.cli("status")["previous"], "1.0.0")
        argv = launcher.engine_argv(self.root / "launcher" / "venv")
        output = subprocess.check_output([*argv, "--version"], text=True, timeout=30)
        self.assertEqual(output.strip(), "1.1.0.dev1+test")
        current = self.pointer.read_bytes()
        self.cli("rollback", "--dry-run")
        self.assertEqual(self.pointer.read_bytes(), current)
        self.install("1.2.0", status=3)
        self.assertFalse((self.engine / "1.2.0").exists())
        self.assertEqual(self.pointer.read_bytes(), current)
        self.cli("rollback")
        state = self.cli("check")
        self.assertEqual((state["version"], state["previous"]), ("1.0.0", "1.1.0.dev1+test"))
        self.assertTrue(state["previous_available"])
        previous = manager._command(self.engine, state["previous"])
        previous.write_bytes(b"changed")
        self.assertFalse(self.cli("status")["previous_available"])
        self.cli("rollback", status=3)
        current = manager._command(self.engine, state["version"])
        current.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            launcher.engine_argv(self.root / "launcher" / "venv")
        self.cli("check", status=3)
