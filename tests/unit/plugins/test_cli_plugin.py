"""`cadforai plugin new|test|ls|pack|index`: one compact JSON line per answer and the exit codes of section 5.1
(0 ok, 1 kit problems, 2 usage, 7 planned)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.plugins import index
from cad_for_ai.testing.contract import plugin_sandbox


def _cli(capfd: pytest.CaptureFixture[str], *argv: str) -> tuple[int, dict[str, Any]]:
    from cad_for_ai.cli.main import main

    capfd.readouterr()
    code = main(list(argv))
    out = capfd.readouterr().out.strip().splitlines()
    assert len(out) == 1, out  # one line
    assert out[0].isascii()
    return code, json.loads(out[0])


def test_new_then_test_a_failing_plugin(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """A generated calc op edited to print breaks the kit: plugin test exits 1 with run.stdout in the problems."""
    with plugin_sandbox(tmp_path):
        code, out = _cli(capfd, "plugin", "new", "x.noisy.calc", "--dir", str(tmp_path))
        assert code == 0 and out["files"] == ["cadforai_plugins/noisy.py", "cadforai_plugins/test_noisy.py"]
        assert out["next"] == ["cadforai describe x.noisy.calc", "cadforai plugin test cadforai_plugins/noisy.py"]
        path = tmp_path / "cadforai_plugins" / "noisy.py"
        path.write_text(
            path.read_text(encoding="utf-8").replace("    return {", '    print("hi")\n    return {'), encoding="utf-8"
        )
        code, report = _cli(
            capfd, "plugin", "test", str(path), "--no-tests", "--areas", "spec,run", "--ws", str(tmp_path)
        )
    assert code == 1 and not report["ok"] and report["verdict"] == "fail"
    assert {"area": "run", "check": "stdout"}.items() <= report["problems"]["top"][0].items()
    assert report["summary"].startswith("FAIL")


def test_ls_lists_workspace_plugins(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """plugin ls shows the file plugin with its origin, status and ops."""
    with plugin_sandbox(tmp_path):
        _cli(capfd, "plugin", "new", "x.listed.calc", "--dir", str(tmp_path))
        code, out = _cli(capfd, "plugin", "ls", "--ws", str(tmp_path))
    rows = [r for r in out["plugins"] if r["name"] == "listed"]
    assert code == 0 and rows and rows[0]["status"] == "ok" and rows[0]["ops"] == ["x.listed.calc"]
    assert rows[0]["origin"].startswith("file:cadforai_plugins/listed.py#")


def test_pack(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """plugin pack writes cadforai-<plugin>/ and lists its files."""
    with plugin_sandbox(tmp_path):
        _cli(capfd, "plugin", "new", "x.packed.calc", "--dir", str(tmp_path / "ws"))
        code, out = _cli(
            capfd,
            "plugin",
            "pack",
            str(tmp_path / "ws" / "cadforai_plugins" / "packed.py"),
            "--out",
            str(tmp_path / "dist"),
        )
    assert code == 0 and "cadforai-packed/pyproject.toml" in out["files"]


def test_index_search_and_refresh(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """plugin index lists the snapshot (empty in 0.1); --refresh --from FILE stores a copy that later searches
    read."""
    code, out = _cli(capfd, "plugin", "index")
    assert code == 0 and out["origin"] == "snapshot" and out["n"] == 0
    src = tmp_path / "plugins.json"
    entry = {
        "name": "facer",
        "pypi": "cadforai-facer",
        "namespace": "x.facer",
        "ops": ["x.facer.face"],
        "implements": ["cam.face"],
        "kit": "pass",
    }
    src.write_text(json.dumps({"cadforai": 1, "plugins": [entry]}), encoding="utf-8")
    code, out = _cli(capfd, "plugin", "index", "--refresh", "--from", str(src))
    assert code == 0 and out["plugins"] == 1 and Path(out["refreshed"]) == index.refreshed_path()
    code, out = _cli(capfd, "plugin", "index", "cam.face")
    assert out["origin"] == "refreshed" and out["plugins"][0]["install"] == "pip install cadforai-facer"


def test_usage_errors_exit_2(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """No sub-command, an unknown kind, a bad name and an existing scaffold are usage errors (exit 2)."""
    code, out = _cli(capfd, "plugin")
    assert code == 2 and out["error"]["code"] == "E_PARAM_MISSING"
    code, out = _cli(capfd, "plugin", "new", "x.<you>", "--dir", str(tmp_path))
    assert code == 2 and out["error"]["code"] == "E_PARAM_TYPE"
    _cli(capfd, "plugin", "new", "x.twice", "--dir", str(tmp_path))
    code, out = _cli(capfd, "plugin", "new", "x.twice", "--dir", str(tmp_path))
    assert code == 2 and out["error"]["code"] == "E_SCAFFOLD_EXISTS"
    code, out = _cli(capfd, "plugin", "test", str(tmp_path / "nothing_here.py"), "--no-tests")
    assert code == 1 and out["problems"]["top"][0]["check"] == "load"


def test_builtin_nesting_from_the_cli(capfd: pytest.CaptureFixture[str]) -> None:
    """Rectangular nesting now runs without installing a workspace provider."""
    code, out = _cli(capfd, "nest.rect", 'parts=["fixture:cube"]', "sheet_mm=[100,100]")
    assert code == 0 and out["ok"]
    assert out["data"]["sheets"] == 1


@pytest.mark.parametrize("name", ["fe.positions", "opt.parameters", "cam.post"])
def test_accept_area_replays_builtin_cases(name, tmp_path, capfd):
    """Run the original table, pipeline and NC file contracts without changing a caller's files."""
    project = tmp_path / "work"
    project.mkdir()
    existing = project / "square_grbl.nc"
    existing.write_bytes(b"existing file")
    code, out = _cli(capfd, "plugin", "test", name, "--areas", "accept", "--no-tests", "--ws", str(project))
    assert code == 0 and out["ok"] and out["ops"] == [name], out
    assert out["checks"] == {"accept": 1}
    assert existing.read_bytes() == b"existing file"
    assert not (project / "opt_quadratic.cadforai.json").exists()


def test_op_name_target_of_a_workspace_plugin(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """`plugin test x.byname.calc` (an op of a workspace plugin file) checks that file: its module is imported from
    the file (no false import error) and its own test file runs."""
    ws = tmp_path / "ws"
    with plugin_sandbox(ws):
        _cli(capfd, "plugin", "new", "x.byname.calc", "--dir", str(ws))
        code, report = _cli(capfd, "plugin", "test", "x.byname.calc", "--ws", str(ws), "--max-examples", "3")
    assert code == 0 and report["ok"], report
    assert report["target"] == "x.byname.calc" and report["ops"] == ["x.byname.calc"]
    assert report["tests"]["exit"] == 0 and report["tests"]["files"] == ["test_byname.py"]


def test_printed_paths_work_from_a_workspace_subdirectory(
    tmp_path: Path, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """From a subdirectory of the workspace, `plugin new` writes under the workspace root and prints
    root-relative paths; the printed `plugin test` command works from that subdirectory."""
    ws = tmp_path / "ws"
    (ws / "sub").mkdir(parents=True)
    monkeypatch.setenv("CADFORAI_WORKSPACE", ws.as_posix())
    monkeypatch.chdir(ws / "sub")
    with plugin_sandbox(ws):
        code, out = _cli(capfd, "plugin", "new", "x.subq.calc")
        assert code == 0 and out["files"][0] == "cadforai_plugins/subq.py"
        command = out["next"][-1]
        assert command == "cadforai plugin test cadforai_plugins/subq.py"
        code, report = _cli(capfd, *command.split()[1:], "--no-tests", "--max-examples", "3")
    assert code == 0 and report["ok"], report


def test_a_broken_plugin_is_reported_by_the_name_given(
    tmp_path: Path, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A plugin that fails registration (a float named width_mm without a unit type) is reported under the
    target as typed, never as an absolute local path, and the summary keeps whole problem names."""
    ws = tmp_path / "ws"
    (ws / "cadforai_plugins").mkdir(parents=True)
    (ws / "cadforai_plugins" / "badunit.py").write_text(
        "from __future__ import annotations\n\n"
        "from cad_for_ai.plugin import Metric, op\n\n\n"
        '@op("x.badunit.op", version="0.1.0", returns={"v_mm": Metric("mm", "a length")}, '
        'examples=[{"params": {"width_mm": 1.0}}])\n'
        "def run_op(width_mm: float = 1.0) -> dict:\n"
        '    """A broken op.\n\n    Args:\n        width_mm: a width.\n    """\n'
        '    return {"v_mm": width_mm}\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(ws)
    with plugin_sandbox(ws):
        capfd.readouterr()
        from cad_for_ai.cli.main import main

        code = main(["plugin", "test", "cadforai_plugins/badunit.py", "--no-tests", "--ws", str(ws)])
        line = capfd.readouterr().out.strip().splitlines()[-1]
    report = json.loads(line)
    assert code == 1 and not report["ok"]
    assert {p["target"] for p in report["problems"]["top"] if p["area"] == "spec"} == {"cadforai_plugins/badunit.py"}
    for form in (str(tmp_path), tmp_path.as_posix(), str(tmp_path).replace("\\", "\\\\")):
        assert form not in line
    labels = report["summary"].split(": ", 1)[1].split(" (+")[0].split("; ")
    assert all(label.split(" ", 1)[0].count(".") == 1 for label in labels), report["summary"]


def test_a_directory_target_lists_its_test_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A directory target given relative to the current directory names each test file once."""
    from cad_for_ai.plugins import scaffold
    from cad_for_ai.plugins.contract import load_target

    ws = tmp_path / "ws"
    scaffold.new_plugin("x.once.measure", kind="measure", dest=ws)
    monkeypatch.chdir(ws)
    with plugin_sandbox(ws):
        loaded = load_target("cadforai_plugins")
    assert [p.name for p in loaded.tests] == ["test_once.py"]


def test_package_next_installs_before_testing(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """`plugin new --package` prints the install command (shown, never run) before `plugin test <plugin>`, which
    finds the distribution only once it is installed."""
    code, out = _cli(capfd, "plugin", "new", "x.belt9.length", "--package", "--dir", str(tmp_path))
    assert code == 0
    assert out["next"] == ['pip install -e "./cadforai-belt9[test]"', "cadforai plugin test belt9"]
