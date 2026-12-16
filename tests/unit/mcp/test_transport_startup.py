"""Interruption, native library loading and dependency errors in a local stdio server."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import textwrap

import pytest


@pytest.mark.parametrize("fail", [False, True])
def test_private_input_does_not_consume_global_stdin_and_restores_it(tmp_path, fail):
    # Exercise descriptor 0 in a separate process, never in the pytest worker.
    code = textwrap.dedent("""
        import os, sys
        from cad_for_ai.mcp import compat

        original = os.get_inheritable(0)
        try:
            with compat._isolated_stdin() as stream:
                assert stream.fileno() > 2
                assert not os.get_inheritable(stream.fileno())
                assert os.read(0, 1) == b''
                if sys.argv[1] == 'fail':
                    raise RuntimeError('client closed')
                assert stream.readline().rstrip() == 'MCP ' + chr(0x03a9) + 'x'*9000
        except RuntimeError as err:
            assert str(err) == 'client closed' and sys.argv[1] == 'fail'
        assert stream.closed and os.get_inheritable(0) == original
        if sys.argv[1] == 'fail':
            assert os.read(0, 3) == b'end'
        print('restored')
    """)
    result = subprocess.run(
        [sys.executable, "-c", code, "fail" if fail else "normal"],
        cwd=tmp_path,
        check=False,
        input=b"end" if fail else ("MCP Ω" + "x" * 9000 + "\n").encode(),
        capture_output=True,
        timeout=15,
    )
    assert result.returncode == 0 and result.stdout.strip() == b"restored", result.stderr


def test_legacy_windows_stream_is_used_only_for_real_stdin():
    from cad_for_ai.mcp import compat

    old = type("FastMCP", (), {})()
    modern = type("MCPServer", (), {})()
    primary = type("Primary", (), {"fileno": lambda self: 0})()
    alternate = type("Alternate", (), {"fileno": lambda self: 5})()
    assert compat._needs_private_stdin(old, "win32", primary)
    assert not compat._needs_private_stdin(modern, "win32", primary)
    assert not compat._needs_private_stdin(old, "linux", primary)
    assert not compat._needs_private_stdin(old, "win32", alternate)
    assert not compat._needs_private_stdin(old, "win32", io.StringIO())


@pytest.mark.parametrize("failure", ["missing", "incompatible", "invalid", "unexpected"])
def test_failed_server_setup_closes_session_and_protects_details(ws, monkeypatch, failure):
    from cad_for_ai.cli import format as formatting
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.mcp import dependency, server
    from cad_for_ai.serve.session import AgentSession

    closed, output = [], []
    original = AgentSession.close

    def close(session):
        closed.append(session)
        original(session)

    def fail(*args, **kwargs):
        if failure == "invalid":
            raise CadError("E_PARAM_RANGE", "invalid exposed operation", "check the operation")
        if failure == "unexpected":
            raise ValueError("unexpected failure")
        raise ImportError("private path or client token")

    monkeypatch.setattr(AgentSession, "close", close)
    monkeypatch.setattr(dependency, "installed", lambda: failure != "missing")
    monkeypatch.setattr(server, "build_server", fail)
    monkeypatch.setattr(formatting, "write_line", output.append)
    if failure == "unexpected":
        with pytest.raises(ValueError):
            server.serve(workspace=str(ws.root), stdout=io.StringIO())
    else:
        status = server.serve(workspace=str(ws.root), stdout=io.StringIO())
        assert len(output) == 1 and "private path" not in output[0]
        error = json.loads(output[0])["error"]
        if failure == "invalid":
            assert status == 2 and error["code"] == "E_PARAM_RANGE"
        else:
            assert status == 4 and error["code"] == "E_DEP_MISSING"
            assert ("installed" in error["msg"]) == (failure == "incompatible")
    assert len(closed) == 1


def test_dropped_std_io_is_a_normal_shutdown_without_cli_output(ws, monkeypatch):
    anyio = pytest.importorskip("anyio")
    from cad_for_ai.cli import format as formatting
    from cad_for_ai.mcp import compat, server

    if sys.version_info < (3, 11):
        from exceptiongroup import ExceptionGroup as Errors
    else:
        from builtins import ExceptionGroup as Errors

    closed = Errors("transport", [anyio.ClosedResourceError(), Errors("channel", [BrokenPipeError()])])
    assert server._client_gone(closed)
    assert not server._client_gone(Errors("other", [closed, ValueError()]))
    output = []

    def disconnect(*args):
        raise closed

    monkeypatch.setattr(server, "build_server", lambda *args, **kwargs: object())
    monkeypatch.setattr(compat, "run_stdio", disconnect)
    monkeypatch.setattr(formatting, "write_line", output.append)
    assert server.serve(workspace=str(ws.root), stdout=io.StringIO()) == 0
    assert not output


def test_sdk_version_ignores_local_or_invalid_metadata(monkeypatch):
    from cad_for_ai.mcp import dependency

    for version in (None, "2", "2.3.0+workstation", "0.9.4\nprivate", "broken", "1.2.34567890"):
        monkeypatch.setattr(dependency, "version", lambda _, v=version: v)
        assert dependency.sdk_version() is None

    def missing(_):
        raise dependency.PackageNotFoundError("mcp")

    monkeypatch.setattr(dependency, "version", missing)
    assert dependency.sdk_version() is None
