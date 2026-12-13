"""The command line (section 5.1, acceptance 8.1 CLI): `cadforai <op> k=v` equals cad.call, exit codes follow 5.1,
`--json -` works from PowerShell through a subprocess with stdin, output is ASCII, an op that prints leaves exactly
one JSON line on stdout, and `import cad_for_ai` takes < 0.3 s."""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

import cad_for_ai as cad
from cad_for_ai.cli.format import error_envelope, exit_code
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.registry import Registry

Cli = Callable[..., tuple[int, bytes, str]]


def _one_line(out: bytes) -> dict:
    lines = out.decode("ascii").splitlines()
    assert len(lines) == 1, lines
    return json.loads(lines[0])


def _no_meta(env: dict) -> dict:
    return {k: v for k, v in env.items() if k != "meta"}


def test_cli_op_equals_cad_call(cli: Cli, cli_plugin: Path, reg: Registry) -> None:
    """The same op and params in another process print the bytes str(cad.call(...)) renders (meta aside)."""
    code, out, err = cli("x.clitest.echo", "value_mm=0.25 in", "label=bracket", "--plugin", str(cli_plugin))
    assert code == 0, err
    in_process = cad.call("x.clitest.echo", value_mm="0.25 in", label="bracket")
    assert _no_meta(_one_line(out)) == _no_meta(json.loads(str(in_process)))
    assert _one_line(out)["data"] == {"length_mm": 6.35, "label": "bracket"}
    assert _one_line(out)["meta"]["converted"] == ["value_mm: 0.25 in -> 6.35"]


def test_exit_codes_follow_section_5_1(cli: Cli, cli_plugin: Path, reg: Registry) -> None:
    """0 pass/warn/none, 1 fail or incomplete, 2 usage, 3 model, 4 missing, 5 tool, 6 limits, 7 planned, 10 internal
    (the exits registered for the core codes of 4.8)."""
    expected = {
        "E_PARAM_RANGE": 2,
        "E_REF_NOT_FOUND": 3,
        "E_DEP_MISSING": 4,
        "E_TOOL_FAILED": 5,
        "E_TIMEOUT": 6,
        "E_NOT_IMPLEMENTED": 7,
        "E_INTERNAL": 10,
        "E_X_UNKNOWN_CODE": 10,
    }
    for code, exit_ in expected.items():
        env = cad.call("x.clitest.fail", code=code)
        assert exit_code(env) == exit_, code
    assert exit_code(cad.call("x.clitest.verdict", value=0, limit=0)) == 0
    assert exit_code(cad.call("x.clitest.verdict", value=3, limit=1)) == 1
    assert exit_code(cad.call("x.clitest.echo")) == 0
    assert exit_code(error_envelope("cli", CadError("E_PARAM_UNKNOWN", "x", "y"))) == 2
    runs = {
        ("x.clitest.verdict", "value=0", "limit=0"): 0,
        ("x.clitest.verdict", "value=3", "limit=1"): 1,
        ("x.clitest.echo", "value_mm"): 2,  # not k=v
        ("x.clitest.echo", "nope=1"): 2,  # unknown param
        ("x.clitest.fail", "code=E_REF_NOT_FOUND"): 3,
        ("x.clitest.fail", "code=E_TIMEOUT"): 6,
        ("x.clitest.fail", "code=E_NOT_IMPLEMENTED"): 7,
        ("x.clitest.nope",): 2,
        ("nosuchcommand",): 2,
    }
    for args, exit_ in runs.items():
        code, out, err = cli(*args, "--plugin", str(cli_plugin))
        assert code == exit_, (args, out, err)
        env = _one_line(out)
        assert env["ok"] is (exit_ in (0, 1))


@pytest.mark.skipif(sys.platform != "win32", reason="PowerShell quoting is the Windows case")
def test_json_params_from_stdin_under_powershell(cli_plugin: Path, cli_ws: Path) -> None:
    """A PowerShell here-string piped into `--json -`: the documented way around PowerShell quoting."""
    shell = shutil.which("powershell") or shutil.which("pwsh")
    if shell is None:
        pytest.skip("no PowerShell")
    script = (
        "$p = @'\n"
        '{"value_mm": "2 cm", "label": "say \\"hi\\" & bye | ok"}\n'
        "'@\n"
        f"$p | & '{sys.executable}' -m cad_for_ai x.clitest.echo --json - --plugin '{cli_plugin}'\n"
        "exit $LASTEXITCODE\n"
    )
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")  # no quoting layer in between
    proc = subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        capture_output=True,
        timeout=180,
        check=False,
        cwd=cli_ws,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    env = json.loads(proc.stdout.decode("ascii").strip().splitlines()[-1])
    assert env["ok"] and env["data"] == {"length_mm": 20, "label": 'say "hi" & bye | ok'}


def test_json_stdin_encodings_and_output_is_ascii(cli: Cli, cli_plugin: Path) -> None:
    """UTF-8, UTF-8 with BOM and UTF-16 with BOM all read; non-ASCII labels come back as JSON escapes only."""
    label = chr(0xB5) + "m " + chr(0xFC) + "ber " + chr(0x2713)  # micro sign, u umlaut, check mark
    payload = json.dumps({"label": label, "value_mm": 3}, ensure_ascii=False)
    for data in (payload.encode("utf-8"), b"\xef\xbb\xbf" + payload.encode("utf-8"), payload.encode("utf-16")):
        code, out, err = cli("x.clitest.echo", "--json", "-", "--plugin", str(cli_plugin), input=data)
        assert code == 0, err
        assert all(b < 128 for b in out)
        env = _one_line(out)
        assert env["data"] == {"length_mm": 3, "label": label}
    code, out, _ = cli("x.clitest.echo", "--json", "-", "--plugin", str(cli_plugin), input=b"[1, 2]")
    assert code == 2 and _one_line(out)["error"]["code"] == "E_PARAM_TYPE"


def test_a_printing_op_leaves_exactly_one_json_line_on_stdout(cli: Cli, cli_plugin: Path) -> None:
    code, out, err = cli("x.clitest.noisy", "--plugin", str(cli_plugin))
    assert code == 0, err
    env = _one_line(out)
    assert env["ok"] and env["data"] == {"value": 1}
    assert "noise from print" in err and "noise from fd 1" in err
    code, out, err = cli("x.clitest.noisy", "--parallel", "--plugin", str(cli_plugin))
    assert code == 0, err
    assert _one_line(out)["ok"]


def test_multi_call_text_format_and_job(cli: Cli, cli_plugin: Path) -> None:
    code, out, err = cli(
        "call", "x.clitest.echo,x.clitest.verdict", "value=2", "limit=1", "label=a", "--plugin", str(cli_plugin)
    )
    assert code == 1, err  # the verdict op fails; the highest exit wins
    envs = json.loads(out.decode("ascii"))
    assert [e["op"] for e in envs] == ["x.clitest.echo@1.0.0", "x.clitest.verdict@1.0.0"]
    assert envs[0]["data"] == {"length_mm": 1, "label": "a"} and envs[1]["verdict"] == "fail"
    code, out, _ = cli(
        "call", "x.clitest.echo,x.clitest.verdict", "x.clitest.verdict.value=0", "--plugin", str(cli_plugin)
    )
    assert code == 0
    code, out, _ = cli("call", "x.clitest.echo,x.clitest.verdict", "bogus=1", "--plugin", str(cli_plugin))
    assert code == 2 and _one_line(out)["error"]["code"] == "E_PARAM_UNKNOWN"
    code, out, _ = cli("x.clitest.verdict", "value=3", "limit=1", "--format", "text", "--plugin", str(cli_plugin))
    assert code == 1
    text = out.decode("ascii").splitlines()
    assert text[0].startswith("FAIL x.clitest.verdict r:")
    assert "check clitest.value fail 3 1" in text
    code, out, err = cli("x.clitest.slow", "seconds=0.2", "--job", "--plugin", str(cli_plugin))
    assert code == 0, err
    line = _one_line(out)
    assert line["job"].startswith("j:") and line["op"] == "x.clitest.slow"
    from cad_for_ai.runner.jobs import wait

    env = wait(line["job"], 120)
    assert getattr(env, "ok", False), env


def test_fields_detail_and_since_flags(cli: Cli, cli_plugin: Path) -> None:
    code, out, _ = cli("x.clitest.echo", "value_mm=2", "label=x", "--fields", "length_mm", "--plugin", str(cli_plugin))
    env = _one_line(out)
    assert code == 0 and env["data"] == {"length_mm": 2} and "label" not in env["data"]
    code, out, _ = cli("x.clitest.echo", "value_mm=2", "--detail", "summary", "--plugin", str(cli_plugin))
    assert code == 0 and "data" not in _one_line(out)


@pytest.mark.slow
def test_import_cad_for_ai_takes_less_than_0_3_s() -> None:
    """Best of 3 fresh interpreters: the import itself (process start excluded) stays under 0.3 s and loads no
    heavy module."""
    code = (
        "import sys, time; t = time.perf_counter(); import cad_for_ai; dt = time.perf_counter() - t; "
        "heavy = [m for m in ('numpy', 'scipy', 'manifold3d', 'trimesh', 'OCP', 'build123d', 'psutil') if m in sys.modules]; "
        "print(dt, ','.join(heavy))"
    )
    times = []
    for _ in range(3):
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=True)
        dt, heavy = out.stdout.split()[0], out.stdout.split()[1:]
        assert heavy == [], heavy
        times.append(float(dt))
    assert min(times) < 0.3, times
