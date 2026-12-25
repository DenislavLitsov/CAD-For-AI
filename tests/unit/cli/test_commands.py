"""The core CLI commands (ops, describe, show, ws, config, profile, doctor), command discovery by listing modules,
k=v parsing, --json input, stdout protection and the lazy-import rule for command modules (sections 2.2, 5.1);
malformed call option values are usage errors (exit 2), an op calling sys.exit still prints one JSON line (exit 10),
the budget defaults to settings.budget_tokens and ws gc evicts the cache down to settings.cache_gb.

In-process runs of cli.main.main(argv) use the temporary registry of the `reg` fixture and capfd for the output."""

from __future__ import annotations

import argparse
import io
import json
import subprocess
import sys
import textwrap
from collections.abc import Callable
from pathlib import Path

import pytest

from cad_for_ai.cli import commands
from cad_for_ai.cli.args import ArgumentParser, UsageError, call_options, call_params, parse_kv, read_json_params
from cad_for_ai.cli.main import main
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.registry import Registry
from cad_for_ai.core.stdio import is_protected

CORE = ("call", "config", "describe", "doctor", "ops", "profile", "show", "ws")


def _run(capfd: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
    capfd.readouterr()
    code = main(list(argv))
    out, _ = capfd.readouterr()
    assert not is_protected()  # an in-process main() restores descriptor 1
    return code, out


def test_parse_kv_reads_json_values_else_strings() -> None:
    parsed = parse_kv(
        ["a=12", "b=[1,2,3]", "c=true", 'd={"k":1}', "e=0.25 in", "f=fixture:cube", "g=", "h=NaN", "i=null", "OP.x.k=1"]
    )
    assert parsed == {
        "a": 12,
        "b": [1, 2, 3],
        "c": True,
        "d": {"k": 1},
        "e": "0.25 in",
        "f": "fixture:cube",
        "g": "",
        "h": "NaN",
        "i": None,
        "OP.x.k": 1,
    }
    for bad in (["noequals"], ["=1"], ["bad name=1"]):
        with pytest.raises(CadError) as info:
            parse_kv(bad)
        assert info.value.code == "E_PARAM_TYPE"


def test_json_params_merge_and_option_names_move_to_options(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "p.json"
    src.write_text('{"a": 1, "b": 2, "detail": "summary", "timeout_s": 5}', encoding="utf-8")
    p = ArgumentParser(prog="t")
    p.add_argument("words", nargs="*")
    from cad_for_ai.cli.args import add_call_flags

    add_call_flags(p)
    ns = p.parse_intermixed_args(["b=3", "--json", str(src), "--save", "part", "--no-cache"])
    params = call_params(ns, ns.words)
    opts = call_options(ns, params)
    assert params == {"a": 1, "b": 3, "save_as": "part"}
    assert opts.detail == "summary" and opts.timeout_s == 5 and opts.cache is False
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"\xff\xfe" + '{"x": 1}'.encode("utf-16-le"))))
    assert read_json_params("-") == {"x": 1}
    with pytest.raises(CadError):
        read_json_params(str(tmp_path / "missing.json"))
    with pytest.raises(UsageError):
        p.parse_args(["--detail", "huge"])


@pytest.mark.parametrize("spelling", ["608", "008", "8.80", "1e3", "-0"])
def test_numeric_identifiers_keep_spelling(reg: Registry, capfd: pytest.CaptureFixture[str], spelling: str) -> None:
    code, out = _run(capfd, "x.clitest.echo", f"label={spelling}", "value_mm=3.25", "cache=false")
    assert code == 0, out
    assert json.loads(out)["data"] == {"label": spelling, "length_mm": 3.25}


def test_typed_inputs_remain_typed(reg: Registry, capfd: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    src = tmp_path / "input.json"
    src.write_text('{"label": 608, "value_mm": 1.5}', encoding="utf-8")
    for words in (["--json", str(src)], ["label=true"]):
        code, out = _run(capfd, "x.clitest.echo", *words)
        assert code == 2 and json.loads(out)["error"]["code"] == "E_PARAM_TYPE"
    code, out = _run(capfd, "x.clitest.echo", "--json", str(src), "label=8.80")
    assert code == 0 and json.loads(out)["data"] == {"label": "8.80", "length_mm": 1.5}
    code, out = _run(capfd, "call", "x.clitest.echo,x.clitest.verdict", "x.clitest.echo.label=6200", "value=0")
    first, second = json.loads(out)
    assert code == 0 and first["data"]["label"] == "6200" and second["data"]["value"] == 0


@pytest.mark.parametrize(
    "argv",
    [
        ["x.clitest.echo"],
        ["call", "x.clitest.echo,x.clitest.verdict"],
        ["x.clitest.echo", "--job"],
        ["ws", "models"],
        ["ws", "gc"],
        ["ws", "info"],
        ["show", "blank"],
        ["show", "ws"],
        ["job", "ls"],
        ["profile", "ls", "printer"],
        ["plugin", "new", "x.belt.length"],
        ["show", "elsewhere"],
        ["job", "wait", "j:0123abcd"],
        ["ws", "gc", "--keep", "0"],
        ["profile", "show", "printer:elsewhere"],
        ["call", "x.clitest.missing,x.clitest.echo"],
        ["run", "elsewhere.cadforai.json", "--set", "=1"],
        ["verify"],
    ],
    ids=" ".join,
)
def test_commands_say_which_folder_nobody_named(
    reg: Registry, capfd: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, argv: list[str]
) -> None:
    """With the viewer open and no --ws, a command works in the viewer's project. Its answer names the folder and how to
    choose another one, also when it did not find what it looked for there. With --ws there is nothing to say."""
    from cad_for_ai.core import link
    from cad_for_ai.core.workspace import Workspace, discover, forget_history
    from cad_for_ai.testing import fixture_model

    owner = tmp_path / "owner"
    Workspace(owner).save(fixture_model("cube")[0], "blank", op="test", result=None)
    monkeypatch.delenv("CADFORAI_WORKSPACE")
    monkeypatch.setenv("CADFORAI_START_DIR", "-")
    assert link.write_active(owner, pid=1, inst="a", app="test", version="1", take=True)
    assert discover().workspace.root == owner  # before a command writes anywhere
    forget_history()
    if "--job" in argv:
        monkeypatch.setattr("cad_for_ai.runner.jobs.start_job", lambda op, params, opts: "j:0123abcd")
    code, out = _run(capfd, *argv)
    answer = json.loads(out)
    answer = answer[0] if isinstance(answer, list) else answer
    assert (code == 0) is answer.get("ok", True), out
    *more, note = answer["warn"]  # a plugin written into a folder the user has not trusted is ignored there
    assert [w["code"] for w in more] == (["W_FOLDER_RESTRICTED"] if argv[0] == "plugin" else [])
    assert note["code"] == "W_FOLDER_ASSUMED" and owner.as_posix() in note["msg"] and "--ws DIR" in note["msg"]
    assert owner.as_posix() in (answer.get("workspace"), answer.get("root"), answer.get("meta", {}).get("workspace"))
    forget_history()
    _, out = _run(capfd, *argv, "--ws", str(owner))
    assert json.loads(out) and "W_FOLDER_ASSUMED" not in out and '"workspace"' not in out


@pytest.fixture
def owner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The project open in the viewer, with three versions of a part written an hour ago. No command names a folder."""
    import os
    import time

    from cad_for_ai.core import link
    from cad_for_ai.core.workspace import Workspace, discover, forget_history
    from cad_for_ai.testing import fixture_model

    root = tmp_path / "owner"
    for size in (1, 2, 3):
        Workspace(root).save(fixture_model("cube", size_mm=size)[0], "part", op="test", result=None)
    for file in (root / ".cadforai" / "objects").rglob("*"):
        os.utime(file, (time.time() - 3600,) * 2)
    monkeypatch.delenv("CADFORAI_WORKSPACE")
    monkeypatch.setenv("CADFORAI_START_DIR", "-")
    assert link.write_active(root, pid=1, inst="a", app="test", version="1", take=True)
    assert discover().workspace.root == root
    forget_history()
    return root


def _versions(root: Path) -> list[int]:
    from cad_for_ai.core.workspace import Workspace

    return [row["v"] for row in Workspace(root).models("part", None)]


@pytest.mark.parametrize(
    "argv",
    [
        ["ws", "gc", "--keep", "1"],
        ["ws.gc", "keep_versions=1"],
        ["ws.gc", "keep_versions=1", "--job"],
        ["call", "ws.gc,ws.info", "keep_versions=1", "--parallel"],
        ["run", "tidy.json"],
        ["run", "tidy.json", "--job"],
    ],
    ids=" ".join,
)
def test_the_cleanup_needs_a_named_folder(
    cli: Callable[..., tuple[int, bytes, str]], owner: Path, argv: list[str]
) -> None:
    """Old versions are deleted for good, so every form of the cleanup refuses in a folder that nobody named, and gives the
    words that name it. With those it runs."""

    def answer(*more: str) -> tuple[int, dict]:
        code, out, _ = cli(*argv, *more)
        found = json.loads(out)
        if "--job" in argv:
            code, out, _ = cli("job", "wait", found["job"], "--timeout", "90")
            found = json.loads(out)
        return code, found[0] if isinstance(found, list) else found

    steps = {"tidy": {"op": "ws.gc", "with": {"keep_versions": 1}}}
    (owner / "tidy.json").write_text(json.dumps({"cadforai": 1, "name": "tidy", "steps": steps}), encoding="utf-8")
    argv = [str(owner / word) if word == "tidy.json" else word for word in argv]
    code, found = answer()
    if argv[0] == "run":
        (error,) = found["data"]["failed"]
        assert code == 1 and error["error"] == "E_WS_NOT_NAMED"
    else:
        error = found["error"]
        assert code == 2 and error["code"] == "E_WS_NOT_NAMED" and owner.as_posix() in error["msg"]
    assert error["fix"].endswith(f'--ws "{owner.as_posix()}"') and _versions(owner) == [1, 2, 3]
    assert answer("--ws", owner.as_posix())[0] == 0 and _versions(owner) == [3]


def test_an_empty_ws_names_no_folder(cli: Callable[..., tuple[int, bytes, str]], owner: Path) -> None:
    """--ws with a variable that is not set: the folder is found as without it, so the cleanup refuses there."""
    request = b'{"op": "ws.gc", "params": {"keep_versions": 1}}\n'
    for argv in (["ws", "gc", "--keep", "1"], ["ws.gc", "keep_versions=1"], ["serve", "jsonl"]):
        _, out, _ = cli(*argv, "--ws", "", input=request)
        assert b"E_WS_NOT_NAMED" in out and owner.as_posix().encode() in out and _versions(owner) == [1, 2, 3]


def test_ws_init_says_when_it_is_another_folder(
    reg: Registry, capfd: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`ws init` makes a folder a project on purpose, so a new project is no news. That it was another folder than the
    one the user meant is: the home directory cannot hold a project, and started there it takes the viewer's project."""
    from cad_for_ai.core import link
    from cad_for_ai.core.paths import data_dir
    from cad_for_ai.core.workspace import forget_history

    def init(*argv: str) -> dict:
        forget_history()
        code, out = _run(capfd, "ws", "init", *argv)
        assert code == 0
        return json.loads(out)

    owner, new = tmp_path / "owner", tmp_path / "new"
    owner.mkdir()
    new.mkdir()
    monkeypatch.delenv("CADFORAI_WORKSPACE")
    monkeypatch.setenv("CADFORAI_START_DIR", str(new))
    for answer in (init(), init(), init("--ws", str(owner))):
        assert "warn" not in answer and not answer["default"]
    assert (new / ".cadforai").is_dir()
    default = (data_dir() / "workspace").as_posix()
    replaced = init("--ws", str(Path.home()))
    assert replaced["root"] == default and [w["code"] for w in replaced["warn"]] == ["W_FOLDER_ASSUMED"]
    assert f"working in {default} instead" in replaced["warn"][0]["msg"]
    monkeypatch.setenv("CADFORAI_START_DIR", "-")
    assert link.write_active(owner, pid=1, inst="a", app="test", version="1", take=True)
    viewers = init()
    assert viewers["root"] == owner.as_posix() and "the project of the CAD_For_AI viewer" in viewers["warn"][0]["msg"]


def test_a_plugin_skipped_in_the_viewers_folder_is_explained(
    cli: Callable[..., tuple[int, bytes, str]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cli_plugin: Path
) -> None:
    """The user has not trusted the folder in the viewer. The plugin itself is fine: nothing asks to fix it."""
    from cad_for_ai.core import link
    from cad_for_ai.core.workspace import discover, forget_history

    owner = tmp_path / "owner"
    (owner / "cadforai_plugins").mkdir(parents=True)
    (owner / "cadforai_plugins" / "clitest.py").write_bytes(cli_plugin.read_bytes())
    monkeypatch.delenv("CADFORAI_WORKSPACE")
    monkeypatch.setenv("CADFORAI_START_DIR", "-")
    assert link.write_active(owner, pid=1, inst="a", app="test", version="1", take=True)
    assert discover().workspace.root == owner
    forget_history()
    code, out, _ = cli("x.clitest.echo")
    answer = json.loads(out)
    assert code == 4 and answer["error"]["code"] == "E_PLUGIN_INCOMPATIBLE"
    assert answer["error"]["fix"] == "ask the user to review and trust this folder in the CAD_For_AI viewer"
    assert [w["code"] for w in answer["warn"]] == ["W_FOLDER_RESTRICTED", "W_FOLDER_ASSUMED"]
    assert "cadforai_plugins/clitest.py" in answer["warn"][0]["msg"]
    assert answer["meta"]["workspace"] == owner.as_posix()


def test_a_pipeline_follows_the_folder_rules_of_a_single_command(
    cli: Callable[..., tuple[int, bytes, str]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scripts of a folder that nobody named and the user has not trusted stay off, in `cadforai run` as in
    `cadforai model.script`. The reply says why and who can change it. With --ws the same pipeline runs."""
    from cad_for_ai.core import link
    from cad_for_ai.core.workspace import discover, forget_history

    owner = tmp_path / "owner"
    owner.mkdir()
    (owner / "part.py").write_text(
        "from manifold3d import Manifold\ndef build():\n    return Manifold.cube((1, 2, 3))\n"
    )
    steps = {"part": {"op": "model.script", "with": {"script": "part.py"}}}
    (owner / "part.cadforai.json").write_text(json.dumps({"cadforai": 1, "name": "part", "steps": steps}))
    monkeypatch.delenv("CADFORAI_WORKSPACE")
    monkeypatch.setenv("CADFORAI_START_DIR", "-")
    assert link.write_active(owner, pid=1, inst="a", app="test", version="1", take=True)
    assert discover().workspace.root == owner
    forget_history()
    for argv in (["model.script", "script=part.py"], ["run", "part.cadforai.json"]):
        code, out, _ = cli(*argv)
        assert code != 0 and b"E_SCRIPTS_DISABLED" in out and b"ask the user to review and trust this folder" in out
        assert [w["code"] for w in json.loads(out)["warn"]] == ["W_FOLDER_ASSUMED"]
    code, out, _ = cli("run", "part.cadforai.json", "--ws", str(owner))
    assert code == 0 and json.loads(out)["data"]["steps"]["rows"][0][1] == "ok"


def test_commands_are_discovered_by_listing_modules() -> None:
    found = commands.load_all()
    assert set(CORE) <= set(found)
    for name in CORE:
        module = found[name]
        assert module.NAME == name and isinstance(module.HELP, str) and module.HELP
        assert callable(module.add_arguments) and callable(module.run)
        assert commands.find(name) is module
    assert commands.find("no_such_command") is None


def test_a_command_module_that_cannot_import_reports_e_dep_missing(capfd: pytest.CaptureFixture[str]) -> None:
    exc = ModuleNotFoundError("No module named 'mcp'", name="mcp")
    stand_in = commands._stand_in("serve", exc)
    p = argparse.ArgumentParser()
    stand_in.add_arguments(p)
    capfd.readouterr()
    from cad_for_ai.core.stdio import restore_stdout

    try:
        code = stand_in.run(p.parse_args(["mcp", "--port", "3"]))
    finally:
        restore_stdout()
    out, _ = capfd.readouterr()
    env = json.loads(out)
    assert code == 4 and env["error"]["code"] == "E_DEP_MISSING" and "mcp" in env["error"]["msg"]


LAZY = textwrap.dedent(
    """
    import importlib, json, pkgutil, sys
    import cad_for_ai.cli.commands as commands
    names = ["cad_for_ai.cli", "cad_for_ai.cli.main", "cad_for_ai.cli.args", "cad_for_ai.cli.format",
             "cad_for_ai.runner", "cad_for_ai.runner.cpu", "cad_for_ai.runner.lease", "cad_for_ai.runner.pool",
             "cad_for_ai.runner.worker", "cad_for_ai.runner.jobs", "cad_for_ai.core.tools", "cad_for_ai.core.stdio",
             "cad_for_ai.plugins", "cad_for_ai.plugins.loader"]
    names += ["cad_for_ai.cli.commands." + m for m in sys.argv[1].split(",")]
    for name in names:
        importlib.import_module(name)
    heavy = ("scipy", "shapely", "skimage", "trimesh", "networkx", "OCP", "build123d", "pyvista", "vtk", "mcp",
             "yaml", "ezdxf", "psutil")
    print(json.dumps(sorted(m for m in heavy if m in sys.modules)))
    """
)


def test_runtime_and_core_command_modules_import_no_heavy_module() -> None:
    out = subprocess.run(
        [sys.executable, "-c", LAZY, ",".join(CORE)], capture_output=True, text=True, timeout=120, check=True
    )
    assert json.loads(out.stdout) == []


def test_ops_describe_and_help_in_process(reg: Registry, cli_plugin: Path, capfd: pytest.CaptureFixture[str]) -> None:
    code, out = _run(capfd, "ops", "--plugin", str(cli_plugin))
    assert code == 0
    lines = out.splitlines()
    assert any("x.clitest 5" in line for line in lines)
    assert lines[-1].startswith("planned: ")
    code, out = _run(capfd, "ops", "echo", "label", "--plugin", str(cli_plugin))
    assert code == 0 and out.splitlines()[0].startswith("x.clitest.echo(")
    code, out = _run(capfd, "ops", "--ns", "x.clitest", "--format", "json", "--plugin", str(cli_plugin))
    names = [row["name"] for row in json.loads(out)]
    assert names == sorted(names) and len(names) == 5
    code, out = _run(capfd, "describe", "x.clitest.echo", "--plugin", str(cli_plugin))
    assert code == 0
    assert out.splitlines()[0] == "x.clitest.echo@1.0.0 experimental - Return its inputs as metrics."
    code, out = _run(capfd, "describe", "x.clitest.ech", "--plugin", str(cli_plugin))
    env = json.loads(out)
    assert code == 2 and env["error"]["code"] == "E_OP_UNKNOWN" and env["error"]["did_you_mean"][0] == "x.clitest.echo"
    code, out = _run(capfd, "--help")
    assert code == 0 and "commands:" in out and "  ops " in out
    code, out = _run(capfd, "ops", "--help")
    assert code == 0 and "usage: cadforai ops" in out


def test_a_broken_workspace_plugin_is_reported(reg: Registry, cli_ws: Path, capfd: pytest.CaptureFixture[str]) -> None:
    plugins = cli_ws / "cadforai_plugins"
    plugins.mkdir()
    (plugins / "brokenplug.py").write_text("raise RuntimeError('boom')\n", encoding="utf-8")
    (plugins / "test_brokenplug.py").write_text("raise RuntimeError('tests are not plugins')\n", encoding="utf-8")
    code, out = _run(capfd, "x.brokenplug.run")
    env = json.loads(out)
    assert code == 4 and env["error"]["code"] == "E_PLUGIN" and "boom" in env["error"]["msg"]
    code, out = _run(capfd, "doctor")
    report = json.loads(out)
    assert code == 0
    table = report["plugins"]
    rows = [dict(zip(table["cols"], row)) for row in table["rows"]]
    broken = [p for p in rows if p["name"] == "brokenplug"]
    assert broken and broken[0]["status"] == "broken" and "boom" in broken[0]["error"]
    assert not [p for p in rows if p["name"] == "test_brokenplug"]
    assert report["cpu_slots"]["slots"] >= 1


def test_show_ws_config_and_profile_in_process(
    reg: Registry, cli_plugin: Path, cli_ws: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    code, out = _run(capfd, "ws", "init")
    info = json.loads(out)
    assert code == 0 and info["root"] == cli_ws.as_posix() and (cli_ws / ".cadforai").is_dir()
    code, out = _run(capfd, "ws", "models")
    assert code == 0 and json.loads(out) == {"cols": ["name", "v", "kind", "hash", "op", "time"], "rows": []}
    code, out = _run(capfd, "x.clitest.echo", "value_mm=4", "--plugin", str(cli_plugin))
    rid = json.loads(out)["id"]
    code, out = _run(capfd, "show", rid, "data.length_mm")
    page = json.loads(out)
    assert code == 0 and page["text"] == "4" and page["pages"] == 1
    code, out = _run(capfd, "x.clitest.echo", "value_mm=4.12345678901234", "--plugin", str(cli_plugin))
    result = json.loads(out)
    assert code == 0 and result["data"]["length_mm"] != 4.12345678901234
    code, out = _run(capfd, "show", result["id"], "data.length_mm")
    assert code == 0 and json.loads(json.loads(out)["text"]) == 4.12345678901234
    code, out = _run(capfd, "show", "ws")
    assert code == 0 and json.loads(json.loads(out)["text"])["root"] == cli_ws.as_posix()
    code, out = _run(capfd, "show", "j:0123abcd")
    assert code == 3 and json.loads(out)["error"]["code"] == "E_REF_NOT_FOUND"
    code, out = _run(capfd, "config", "show", "--why")
    table = json.loads(out)
    assert code == 0 and table["cols"] == ["key", "value", "layer"]
    assert ["settings.cpus_per_worker", 2, "package"] in table["rows"]
    code, out = _run(capfd, "config", "show", "--effective")
    assert json.loads(out)["settings.detail"] == "normal"
    code, out = _run(capfd, "profile", "ls", "printer")
    assert code == 0 and json.loads(out)["cols"] == ["ref", "source"]
    code, out = _run(capfd, "profile", "show", "nosuchkind")
    assert code == 2


STDIO = textwrap.dedent(
    """
    import os, sys
    from cad_for_ai.core.stdio import protect_stdout, restore_stdout
    real = protect_stdout()
    assert protect_stdout() is real
    print("noise from print")
    os.write(1, b"noise from fd 1\\n")
    sys.stdout.write("noise " + chr(0x2713) + "\\n")
    real.write("RESULT\\n")
    real.flush()
    restore_stdout()
    print("after restore")
    """
)


def test_protect_stdout_keeps_the_result_stream_clean() -> None:
    proc = subprocess.run([sys.executable, "-c", STDIO], capture_output=True, timeout=60, check=True)
    assert proc.stdout.decode("ascii").splitlines() == ["RESULT", "after restore"]
    err = proc.stderr.decode("utf-8")
    assert "noise from print" in err and "noise from fd 1" in err and "noise " + chr(0x2713) in err


EXTRA_PLUGIN = '''
from __future__ import annotations

import sys

from cad_for_ai.plugin import Metric, op


@op("x.cliextra.quit", version="1.0.0", returns={"n": Metric("count", "never")}, cacheable=False)
def quit_op(code: int = 0) -> dict:
    """Call sys.exit, as a plugin or library may.

    Args:
        code: the exit code.
    """
    sys.exit(code)


@op("x.cliextra.many", version="1.0.0", returns={f"m{i:02d}_mm": Metric("mm", f"metric {i}") for i in range(30)})
def many() -> dict:
    """Thirty metrics."""
    return {f"m{i:02d}_mm": float(i) for i in range(30)}
'''


@pytest.fixture(scope="session")
def extra_plugin(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The x.cliextra.* plugin file (one path per session: a second file with the same stem would be refused)."""
    path = tmp_path_factory.mktemp("cliextra_plugin") / "cliextra.py"
    path.write_text(EXTRA_PLUGIN, encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("words", "code", "param"),
    [
        (("timeout_s=abc",), "E_PARAM_TYPE", "timeout_s"),
        (("timeout_s=0",), "E_PARAM_RANGE", "timeout_s"),
        (("--timeout", "0"), "E_PARAM_RANGE", "timeout_s"),
        (("budget_tokens=abc",), "E_PARAM_TYPE", "budget_tokens"),
        (("--budget", "0"), "E_PARAM_RANGE", "budget_tokens"),
        (("fields=7",), "E_PARAM_TYPE", "fields"),
        (("detail=bogus",), "E_PARAM_RANGE", "detail"),
        (("cache=maybe",), "E_PARAM_TYPE", "cache"),
        (("job=2",), "E_PARAM_TYPE", "job"),
    ],
)
def test_malformed_call_option_values_are_usage_errors(
    reg: Registry, cli_plugin: Path, capfd: pytest.CaptureFixture[str], words: tuple[str, ...], code: str, param: str
) -> None:
    """Section 5.1: every usage problem is one JSON error line with exit 2 (never E_INTERNAL, never ignored)."""
    exit_, out = _run(capfd, "x.clitest.echo", *words, "--plugin", str(cli_plugin))
    env = json.loads(out)
    assert exit_ == 2 and env["error"]["code"] == code and env["error"]["param"] == param, env


def test_an_op_calling_sys_exit_prints_one_error_line(
    reg: Registry, extra_plugin: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    for status in ("0", "3"):
        exit_, out = _run(capfd, "x.cliextra.quit", f"code={status}", "--plugin", str(extra_plugin))
        lines = out.splitlines()
        assert len(lines) == 1 and exit_ == 10
        env = json.loads(lines[0])
        assert env["ok"] is False and env["error"]["code"] == "E_INTERNAL" and "sys.exit" in env["error"]["msg"]


def test_the_budget_defaults_to_settings_budget_tokens(
    reg: Registry, extra_plugin: Path, cli_ws: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Without --budget the envelope renders within settings.budget_tokens: with 40 in cadforai.json it is the
    envelope --budget 40 gives (metrics moved to "more"), not the default one (all thirty metrics in data)."""

    def run(*words: str) -> dict:
        exit_, out = _run(capfd, "x.cliextra.many", *words, "--plugin", str(extra_plugin))
        assert exit_ == 0
        return {k: v for k, v in json.loads(out).items() if k != "meta"}

    default = run()
    assert len(default["data"]) == 30
    (cli_ws / "cadforai.json").write_text(json.dumps({"settings": {"budget_tokens": 40}}), encoding="utf-8")
    assert run() == run("--budget", "40") != default
    assert run()["more"]


def test_ws_gc_evicts_the_cache_down_to_settings_cache_gb(
    reg: Registry, cli_plugin: Path, cli_ws: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """cache_gb 0 and entries last used long ago: ws gc evicts every one (cache_entries_evicted); --keep 0 is a
    usage error."""
    import sqlite3

    for value in (1, 2, 3):
        assert _run(capfd, "x.clitest.echo", f"value_mm={value}", "--plugin", str(cli_plugin))[0] == 0
    (cli_ws / "cadforai.json").write_text(json.dumps({"settings": {"cache_gb": 0}}), encoding="utf-8")
    con = sqlite3.connect(str(cli_ws / ".cadforai" / "cache.sqlite"))
    try:
        assert con.execute("SELECT COUNT(*) FROM entries").fetchone()[0] == 3
        with con:
            con.execute("UPDATE entries SET last_used = 0")  # used long before the gc grace period
    finally:
        con.close()
    exit_, out = _run(capfd, "ws", "gc")
    report = json.loads(out)
    assert exit_ == 0 and report["cache_entries_evicted"] == 3
    assert {"objects_removed", "freed_mb", "versions_removed"} <= set(report)
    exit_, out = _run(capfd, "ws", "gc", "--keep", "0")
    assert exit_ == 2 and json.loads(out)["error"]["code"] == "E_PARAM_RANGE"
