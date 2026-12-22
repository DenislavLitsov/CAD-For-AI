"""`cadforai ops --planned` names the known providers of reserved contracts from the plugin index in use (section
7.4; core issue impl-plugins/CI-3); `cadforai describe OP --schema` prints JSON (impl-agent/C4)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cad_for_ai.cli.main import main
from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.registry import Registry
from cad_for_ai.core.stdio import is_protected
from cad_for_ai.core.types import SolidIn

INDEX = {
    "cadforai": 1,
    "updated": "2026-12-14",
    "plugins": [
        {
            "name": "planner",
            "pypi": "cadforai-planner",
            "namespace": "x.planner",
            "ops": ["x.planner.plan"],
            "implements": ["measure.plannedfake"],
            "kit": "pass",
            "core": "0.1",
        }
    ],
}


def _run(capfd: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
    capfd.readouterr()
    code = main(list(argv))
    out, _ = capfd.readouterr()
    assert not is_protected()
    return code, out


def _planned() -> None:
    @interface(
        "measure.plannedfake",
        version="1.0.0",
        returns={"n": Metric("count", "a count")},
        acceptance=[Case({"model": "fixture:cube"}, {"n": (1, 0)}, "one")],
    )
    def plannedfake(model: SolidIn) -> dict:
        """A reserved contract of the CLI tests.

        Args:
            model: the solid.
        """
        raise NotImplementedError


def test_planned_op_from_the_cli(reg: Registry, cli_ws: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """A user-defined interface with no provider keeps the exit code and scaffold hint."""
    _planned()
    code, text = _run(capfd, "measure.plannedfake", "model=fixture:cube")
    out = json.loads(text)
    assert code == 7 and out["error"]["code"] == "E_NOT_IMPLEMENTED"
    assert out["error"]["fix"].startswith("cadforai plugin new x.<you> --implements measure.plannedfake")


def test_ops_planned_lists_providers(
    reg: Registry, cli_ws: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    _planned()
    path = tmp_path / "index.json"
    path.write_text(json.dumps(INDEX), encoding="utf-8")
    monkeypatch.setenv("CADFORAI_PLUGIN_INDEX", str(path))
    code, out = _run(capfd, "ops", "--planned")
    assert code == 0
    line = next(row for row in out.splitlines() if row.startswith("measure.plannedfake("))
    assert "[planned] (unavailable: no provider loaded" in line
    assert line.endswith("providers: pip install cadforai-planner (kit pass, core 0.1)")
    code, out = _run(capfd, "ops", "--planned", "--format", "json")
    rows = {row["name"]: row for row in json.loads(out)}
    assert rows["measure.plannedfake"]["providers"] == ["pip install cadforai-planner (kit pass, core 0.1)"]
    assert not rows["measure.plannedfake"]["available"] and rows["measure.plannedfake"]["provider"] is None


def test_describe_schema_prints_json(reg: Registry, cli_ws: Path, capfd: pytest.CaptureFixture[str]) -> None:
    code, out = _run(capfd, "describe", "x.clitest.echo", "--schema")
    assert code == 0
    line = next(row for row in out.splitlines() if row.startswith("schema   "))
    assert set(json.loads(line[len("schema   ") :])["properties"]) == {"value_mm", "label"}
