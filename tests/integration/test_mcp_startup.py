"""Launcher and MCPB delivery paths, with no installed AI client or owner settings."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import zipfile
from io import BytesIO
from pathlib import Path

import pytest

from cad_for_ai.viewer.connect_targets import desktop_bundle

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.integration


@pytest.fixture(params=["launcher", "extension"])
def unconfigured(tmp_path, request):
    if request.param == "extension":
        node = shutil.which("node")
        if not node:
            pytest.skip("needs Node.js for the desktop extension")
        with zipfile.ZipFile(BytesIO(desktop_bundle(""))) as archive:
            script = tmp_path / "extension.js"
            script.write_bytes(archive.read("server/index.js"))
        return [node, str(script)]
    src = ROOT / "launcher" / "src"
    if not src.is_dir():
        pytest.skip("standalone launcher source is not available")
    prefix = tmp_path / "test desktop" / "launcher" / "venv"
    prefix.mkdir(parents=True)
    command = (
        f"import sys; sys.path.insert(0, {str(src)!r}); import cadforai_launcher; "
        f"sys.prefix = {str(prefix)!r}; raise SystemExit(cadforai_launcher.main())"
    )
    return [sys.executable, "-I", "-c", command, "serve", "mcp"]


def run(cmd, cwd, frame, executable=""):
    return subprocess.run(
        cmd,
        cwd=cwd,
        env={**os.environ, "CADFORAI_COMMAND": executable},
        input=frame,
        capture_output=True,
        timeout=10,
        check=False,
    )


@pytest.mark.parametrize("token", [0, "client Ω", -31])
def test_failure_answers_a_direct_request_without_echoing_arguments(tmp_path, unconfigured, token):
    item = {
        "jsonrpc": "2.0",
        "id": token,
        "method": "tools/list",
        "params": {"_meta": {"private": "do-not-share", "payload": "x" * 18000}},
    }
    message = (json.dumps(item) + "\r\n").encode()
    failed = run(unconfigured, tmp_path, message + message)
    assert failed.returncode == 3 and b"do-not-share" not in failed.stderr + failed.stdout
    assert str(tmp_path).encode() not in failed.stderr + failed.stdout
    envelope = json.loads(failed.stdout)
    assert set(envelope) == {"jsonrpc", "id", "error"}
    assert envelope["id"] == token and envelope["jsonrpc"] == "2.0"
    assert envelope["error"]["code"] == 41001
    assert envelope["error"]["data"] == {"action": "setup"}
    assert envelope["error"]["message"] == failed.stderr.decode("utf8").strip()


def test_no_error_response_for_a_notification_a_broken_frame_or_an_unsafe_id(tmp_path, unconfigured):
    for frame in (
        b"not-json\n",
        b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n',
        b'{"jsonrpc":"2.0","method":"initialize","id":true}\n',
        b'{"jsonrpc":"2.0","method":"initialize","id":9007199254740993}\n',
        b'{"jsonrpc":"2.0","method":"initialize","id":1}',
        b'{"jsonrpc":"2.0","id":1,"result":{}}\n',
        b'{"jsonrpc":"2.0","method":"initialize","id":1,"params":"' + b"x" * 262144 + b'"}\n',
    ):
        result = run(unconfigured, tmp_path, frame)
        assert result.returncode == 3 and result.stderr and not result.stdout


def test_discovery_fallback_answers_only_the_following_initialize(tmp_path, unconfigured):
    discover = b'{"jsonrpc":"2.0","method":"server/discover","id":23}\n'
    initialize = b'{"jsonrpc":"2.0","method":"initialize","id":41}\n'
    for data, expected in [(initialize + initialize, [23, 41]), (discover + initialize, [23])]:
        result = run(unconfigured, tmp_path, discover + data)
        assert result.returncode == 3
        replies = [json.loads(line) for line in result.stdout.splitlines()]
        assert [item["id"] for item in replies] == expected
        assert all(item["error"]["code"] == 41001 for item in replies)


def test_stalled_client_cannot_keep_a_failed_launcher_running(tmp_path, unconfigured):
    with subprocess.Popen(
        unconfigured,
        cwd=tmp_path,
        env={**os.environ, "CADFORAI_COMMAND": ""},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as process:
        try:
            process.stdin.write(b'{"jsonrpc":"2.0"')
            process.stdin.flush()
            assert process.wait(timeout=5) == 3
            assert process.stdout.read() == b""
        finally:
            if process.poll() is None:
                process.kill()


def test_missing_extension_executable_reports_repair_without_a_local_path(tmp_path, unconfigured):
    if len(unconfigured) != 2:
        # A broken managed selection is the equivalent launcher failure.
        pointer = tmp_path / "test desktop" / "engine" / "current.json"
        pointer.parent.mkdir()
        pointer.write_bytes(b"not-json")
    result = run(
        unconfigured,
        tmp_path,
        b'{"jsonrpc":"2.0","method":"initialize","id":1}\n',
        str(tmp_path / "do-not-share" / "missing.exe"),
    )
    assert result.returncode == 3 and b"do-not-share" not in result.stderr + result.stdout
    assert json.loads(result.stdout)["error"]["data"] == {"action": "repair"}


@pytest.mark.mcp
def test_the_sdk_recognises_a_setup_error_instead_of_a_disconnection(tmp_path, unconfigured):
    pytest.importorskip("mcp")
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    try:
        from mcp.shared.exceptions import MCPError
    except ImportError:
        from mcp.shared.exceptions import McpError as MCPError

    server = StdioServerParameters(
        command=unconfigured[0],
        args=unconfigured[1:],
        cwd=str(tmp_path),
        env={**os.environ, "CADFORAI_COMMAND": ""},
    )

    async def verify():
        with anyio.fail_after(15):
            async with stdio_client(server) as channels, ClientSession(*channels) as client:
                with pytest.raises(MCPError) as caught:
                    await client.initialize()
                assert caught.value.error.code == 41001
                assert caught.value.error.data == {"action": "setup"}

    anyio.run(verify)


@pytest.mark.mcp
def test_current_sdk_shows_the_setup_error_when_listing_tools(tmp_path, unconfigured):
    sdk = pytest.importorskip("mcp")
    if not hasattr(sdk, "Client"):
        pytest.skip("direct client negotiation requires MCP SDK 2.x")
    import anyio
    from mcp.client.stdio import StdioServerParameters
    from mcp.shared.exceptions import MCPError

    server = StdioServerParameters(
        command=unconfigured[0],
        args=unconfigured[1:],
        cwd=str(tmp_path),
        env={**os.environ, "CADFORAI_COMMAND": ""},
    )

    async def verify():
        with anyio.fail_after(15):
            with pytest.raises(Exception) as caught:
                async with sdk.Client(server, mode="auto") as client:
                    await client.list_tools()
            error = caught.value
            # Failure on context entry can be wrapped by nested AnyIO task groups.
            while hasattr(error, "exceptions"):
                (error,) = error.exceptions
            assert isinstance(error, MCPError)
            assert error.error.code == 41001
            assert error.error.data == {"action": "setup"}

    anyio.run(verify)
