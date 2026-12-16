"""Test the source with the standard library, or the real console script from a temporary installation."""

from __future__ import annotations

import ast
import importlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
launcher = importlib.import_module("cadforai_launcher")

sys.path.pop(0)
INSTALLED = os.getenv("CADFORAI_TEST_LAUNCHER")


class LauncherTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.temp = Path(work.name).resolve()
        self.env = os.environ.copy()
        for key in ("XDG_DATA_HOME", "XDG_STATE_HOME", "LOCALAPPDATA"):
            self.env[key] = str(self.temp / "different user folder")
        self.env["LAUNCHER_TEST_VALUE"] = "passed exactly"
        if INSTALLED:
            command = Path(INSTALLED).resolve(strict=True)
            self.prefix = command.parents[1]
            if not self.prefix.is_relative_to(self.temp.parent) or self.prefix.parts[-3:] != (
                "desktop",
                "launcher",
                "venv",
            ):
                self.fail("Use only a temporary installation under desktop/launcher/venv")
            self.command = [str(command)]
        else:
            self.prefix = self.temp / "desktop" / "launcher" / "venv"
            self.prefix.mkdir(parents=True)
            code = (
                f"import sys; sys.path.insert(0, {str(SRC)!r}); import cadforai_launcher; "
                f"sys.prefix = {str(self.prefix)!r}; raise SystemExit(cadforai_launcher.main())"
            )
            self.command = [sys.executable, "-I", "-c", code]
        self.record = self.prefix.parent.parent / "engine" / "current.json"
        if self.record.parent.exists() or self.record.parent.is_symlink():
            self.fail("Refusing to modify a pre-existing engine directory")
        self.record.parent.mkdir()
        self.addCleanup(self.record.parent.rmdir)
        self.addCleanup(self.record.unlink, missing_ok=True)

    def engine(self, source: str) -> None:
        script = self.temp / "fake engine's copy.py"
        script.write_text(source, encoding="utf-8")
        self.record.write_text(
            json.dumps(
                {
                    "cadforai": 1,
                    "version": "0.1.1",
                    "previous": "0.1.0",
                    "argv": [sys.executable, str(script), "--fixed"],
                }
            ),
            encoding="utf-8",
        )

    def invoke(self, *args, data=b""):
        return subprocess.run(
            [*self.command, *args],
            input=data,
            capture_output=True,
            check=False,
            cwd=self.temp,
            env=self.env,
            timeout=30,
        )

    def test_missing_engine(self):
        started = time.monotonic()
        result = self.invoke("serve", "mcp")
        elapsed = time.monotonic() - started
        self.assertEqual((result.returncode, result.stdout), (3, b""))
        self.assertEqual(result.stderr.decode().strip(), launcher.MISSING)
        self.assertLess(elapsed, 1.0)

    def test_stdio_startup_error_matches_only_the_first_request_id(self):
        for token, method in ((0, "initialize"), ("test α", "tools/list"), (-14, "tools/call")):
            request = {"jsonrpc": "2.0", "id": token, "method": method, "params": {"private": "do-not-copy"}}
            line = (json.dumps(request) + "\r\n").encode()
            result = self.invoke("serve", "mcp", "--transport", "stdio", data=line + line)
            self.assertEqual(result.returncode, 3)
            reply = json.loads(result.stdout)
            self.assertEqual(reply["jsonrpc"], "2.0")
            self.assertEqual(reply["id"], token)
            self.assertEqual(reply["error"], {"code": 41001, "message": launcher.MISSING, "data": {"action": "setup"}})
            self.assertNotIn(b"do-not-copy", result.stdout + result.stderr)
            self.assertNotIn(str(self.temp).encode(), result.stdout + result.stderr)
        self.record.write_bytes(b"corrupt")
        result = self.invoke("serve", "mcp", data=line)
        self.assertEqual(json.loads(result.stdout)["error"]["data"], {"action": "repair"})
        for args in (["serve", "jsonl"], ["serve", "mcp", "--transport=http"], ["serve", "mcp", "--help"], []):
            self.assertEqual(self.invoke(*args, data=line).stdout, b"")

    def test_invalid_or_incomplete_frames_do_not_elicit_responses(self):
        from cadforai_launcher import response

        valid = {"jsonrpc": "2.0", "method": "initialize", "id": 0}
        frames = [
            b"not-json\n",
            b"[]\n",
            b"\xff\n",
            b"{}\n",
            json.dumps(valid).encode(),
            b'{"jsonrpc":"2.0","method":"initialize","id":0,"id":1}\n',
            b'{"jsonrpc":"2.0","method":"initialize","id":0,"params":NaN}\n',
            b'{"jsonrpc":"2.0","method":"initialize"}\n',
            b"[" * 4000 + b"]" * 4000 + b"\n",
        ]
        for bad in [{"id": x} for x in (None, True, 1.5, 2**53, "a" * 257, {})] + [
            {"method": False},
            {"jsonrpc": "1.0"},
            {"result": {}},
            {"error": {}},
            {"params": "a" * 262144},
        ]:
            frames.append((json.dumps({**valid, **bad}) + "\n").encode())
        for frame in frames:
            self.assertIsNone(response.reply(frame, "message", "setup"))
        self.assertFalse(response.stdio(["serve", "mcp", "--transport", "streamable-http"]))

    def test_missing_engine_does_not_wait_forever_for_input(self):
        with subprocess.Popen(
            [*self.command, "serve", "mcp"],
            cwd=self.temp,
            env=self.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as process:
            try:
                process.stdin.write(b'{"jsonrpc":')
                process.stdin.flush()
                self.assertEqual(process.wait(timeout=4), 3)
                self.assertFalse(process.stdout.read())
            finally:
                if process.poll() is None:
                    process.kill()

    def test_interrupted_repair_blocks_dispatch(self):
        self.engine("raise AssertionError()")
        marker = self.record.parent / launcher.REPAIR_MARKER
        marker.write_bytes(b"{}")
        self.addCleanup(marker.unlink)
        result = self.invoke("serve", "mcp")
        self.assertEqual((result.returncode, result.stdout), (3, b""))
        self.assertEqual(result.stderr.decode().strip(), launcher.INVALID)

    def test_corrupt_record_fails_without_executing_a_command(self):
        for raw in (
            b"{",
            b"[]",
            b'{"cadforai":true,"argv":["something"]}',
            b'{"cadforai":2,"argv":[]}',
            b'{"cadforai":1,"argv":["relative"]}',
            b'{"cadforai":1,"argv":[42]}',
            b'{"cadforai":1,"argv":["/absolute",null]}',
            b'{"cadforai":1,"argv":["/absolute","\\u0000"]}',
            b" " * (launcher.MAX_RECORD_BYTES + 1),
        ):
            with self.subTest(sample=raw[:64]):
                self.record.write_bytes(raw)
                with self.assertRaises(ValueError):
                    launcher.engine_argv(self.prefix)
        result = self.invoke()
        self.assertEqual((result.returncode, result.stdout), (3, b""))
        self.assertEqual(result.stderr.decode().strip(), launcher.INVALID)

    def test_passthrough(self):
        self.engine(
            "import json, os, sys\n"
            "print(json.dumps([sys.argv[1:], os.environ['LAUNCHER_TEST_VALUE'], os.getcwd()]), file=sys.stderr)\n"
            "sys.stdout.buffer.write(sys.stdin.buffer.read())\n"
            "raise SystemExit(37)\n"
        )
        args = ["serve", "mcp", "space space", "Müller", 'a"b', "arg\\", "", "&", "|", "$NO_VARIABLE", "%PATH%"]
        blob = bytes(range(256)) * 40960
        result = self.invoke(*args, data=blob)
        self.assertEqual(result.returncode, 37, result.stderr.decode(errors="replace"))
        self.assertEqual(len(result.stdout), 10 * 1024 * 1024)
        self.assertEqual(result.stdout, blob)
        forwarded, value, cwd = json.loads(result.stderr)
        self.assertEqual(forwarded, ["--fixed", *args])
        self.assertEqual(value, "passed exactly")
        self.assertTrue(self.temp.samefile(cwd))

    def test_refresh_on_each_launch(self):
        self.engine("print('first')")
        self.assertEqual(self.invoke().stdout.strip(), b"first")
        newer = self.temp / "second.py"
        newer.write_text("print('new')", encoding="utf-8")
        self.record.write_text(json.dumps({"cadforai": 1, "argv": [sys.executable, str(newer)]}), encoding="utf-8")
        self.assertEqual(self.invoke().stdout.strip(), b"new")

    def test_engine_and_launcher_have_the_same_name(self):
        executable = "Scripts/cadforai.exe" if os.name == "nt" else "bin/cadforai"
        other = self.temp / "engine" / executable
        other.parent.mkdir(parents=True)
        other.touch()
        prefix = self.temp / "desktop-test" / "launcher" / "venv"
        own_path = prefix / executable
        own_path.parent.mkdir(parents=True)
        own_path.touch()
        record = prefix.parent.parent / "engine" / "current.json"
        record.parent.mkdir()
        with patch.object(sys, "argv", ["cadforai"]):
            record.write_text(json.dumps({"cadforai": 1, "argv": [str(other)]}), encoding="utf-8")
            self.assertEqual(launcher.engine_argv(prefix), [str(other)])
            record.write_text(json.dumps({"cadforai": 1, "argv": [str(own_path)]}), encoding="utf-8")
            with self.assertRaises(ValueError):
                launcher.engine_argv(prefix)

    def test_posix_process_replacement(self):
        argv = ["/opt/cad/engine", "serve", "mcp"]
        with patch.object(os, "name", "posix"), patch.object(os, "execv") as replace:
            launcher._run(argv)
        replace.assert_called_once_with(argv[0], argv)

    def test_shutdown_follows_launcher(self):
        self.engine(
            "import os, time\nfrom pathlib import Path\nPath('pid').write_text(str(os.getpid()))\ntime.sleep(8)"
        )
        child = subprocess.Popen(
            self.command, cwd=self.temp, env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE
        )
        try:
            until = time.monotonic() + 5
            pidfile = self.temp / "pid"
            while not (pidfile.exists() and pidfile.stat().st_size):
                if child.poll() is not None:
                    self.fail(child.stderr.read().decode(errors="replace"))
                self.assertLess(time.monotonic(), until, "engine never reported its process id")
                time.sleep(0.01)
            pid = int(pidfile.read_text())
            if os.name == "nt":
                import _winapi

                handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, pid)
                self.addCleanup(_winapi.CloseHandle, handle)
            else:
                self.assertEqual(child.pid, pid)
            child.kill()
            child.wait(timeout=2)
            if os.name == "nt":
                self.assertEqual(_winapi.WaitForSingleObject(handle, 2000), _winapi.WAIT_OBJECT_0)
        finally:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=3)
            child.stderr.close()

    def test_code_integrity_message(self):
        self.engine("raise AssertionError()")
        error = OSError("blocked")
        error.winerror = 577
        from io import StringIO

        with (
            patch.object(sys, "prefix", str(self.prefix)),
            patch.object(launcher, "_run", side_effect=error),
            patch.object(sys, "stdout", StringIO()) as out,
            patch.object(sys, "stderr", StringIO()) as err,
        ):
            self.assertEqual(launcher.main(), 3)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue().strip(), launcher.BLOCKED)

    def test_only_standard_library(self):
        for path in (SRC / "cadforai_launcher").glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    names = [entry.name for entry in node.names]
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    names = [node.module]
                else:
                    continue
                for name in names:
                    self.assertIn(name.split(".")[0], sys.stdlib_module_names)
