"""Discover a tool using public metadata, validate its input and verify its answer as an external client."""

import json
import os
import subprocess
import sysconfig
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]
CLI = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")


def _run(ws, *args, body=None):
    completed = subprocess.run(
        [str(CLI), *args], cwd=ws.root, encoding="utf-8", input=body, capture_output=True, timeout=120, check=False
    )
    assert completed.returncode == 0, (args, completed.stdout, completed.stderr)
    return json.loads(completed.stdout)


def test_machine_client(ws):
    import jsonschema

    names = _run(ws, "ops", "how heavy is this part", "--format", "json", "--limit", "3")
    op = next(item["name"] for item in names if item["name"] == "measure.mass" and item["available"])
    doc = _run(ws, "describe", op, "--format", "json")
    assert doc["returns"]["mass_g"]["unit"] == "g"
    params = doc["examples"][0]["params"]
    jsonschema.validate(params, doc["parameters"])
    result = _run(ws, op, "--json", "-", body=json.dumps(params))
    expected, tol = doc["examples"][0]["expect"]["mass_g"]
    assert result["data"]["mass_g"] == pytest.approx(expected, abs=tol)


def test_catalog_separates_declared_interfaces_from_callable_operations(ws):
    rows = _run(ws, "ops", "--all", "--planned", "--format", "json")
    planned = [row for row in rows if row["stability"] == "planned" and not row["provider"]]
    assert planned
    assert all(not row["available"] and "provider" in row["reason"] for row in planned)
    doc = _run(ws, "describe", planned[0]["name"], "--format", "json")
    assert doc["available"] is False and doc["reason"] == planned[0]["reason"]
    assert doc["requires"] == []
    assert _run(ws, "describe", "measure.mass", "--format", "json")["available"] is True


def test_provider_choice_follows_the_plugin_policy_between_cli_processes(ws, monkeypatch):
    folder = ws.root / "cadforai_plugins"
    folder.mkdir()
    (folder / "closure.py").write_text(
        '''from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.types import AsmIn


@op("x.closure.solve", version="1.0.0", implements="asm.solve", accepts=("asm",), returns={
    "residual_mm": Metric("mm", "residual"),
    "dof": Metric("count", "degrees of freedom"),
    "angles": Metric("table", "joint angles", shape="table"),
})
def solve(asm: AsmIn, constraints: list[dict]) -> dict:
    """Provide an isolated discovery fixture.

    Args:
        asm: test mechanism.
        constraints: test constraints.
    """
    raise AssertionError("discovery must never execute this fixture")
''',
        encoding="utf-8",
    )
    for enabled in (False, True, False):
        monkeypatch.setenv("CADFORAI_ALLOW_PLUGINS", "1" if enabled else "0")
        (row,) = _run(ws, "ops", "asm.solve", "--planned", "--format", "json")
        assert row["available"] is enabled
        assert row["provider"] == ("x.closure.solve" if enabled else None)
        desc = _run(ws, "describe", "asm.solve", "--format", "json")
        assert desc["available"] is enabled and desc["name"] == (row["provider"] or "asm.solve")


def test_catalog_is_complete_and_verified():
    from cad_for_ai.core.registry import Registry
    from cad_for_ai.mcp.resources import read_doc

    manifest = Registry(plugins=False).manifest()
    catalog = json.loads((ROOT / "docs/reference/catalog.json").read_text("utf8"))
    results = json.loads((ROOT / "src/cad_for_ai/data/validation.json").read_text("utf8"))
    live = {o["name"] for o in catalog["implemented"]}
    wanted = {o["name"] for o in catalog["reserved"]}
    assert live == set(results) == {name for name, entry in manifest.items() if entry.stability != "planned"}
    assert wanted == set(manifest) - live
    assert all(not manifest[name].available and manifest[name].provider is None for name in wanted)
    for name in sorted(manifest):
        guide = read_doc(name)
        assert guide == (ROOT / f"docs/ops/{name}.md").read_text("utf8")
        if name in live:
            assert results[name]["envelope"]["ok"]
            assert "Recorded result" in guide
        else:
            assert "Reserved interface" in guide
    assert "E_REF_NOT_FOUND" in read_doc("design")
    assert "E_REF_NOT_FOUND" in read_doc("../design/roadmap")


def test_full_manual_contains_every_public_topic_once():
    topics = json.loads((ROOT / "docs/reference/topics.json").read_text("utf8"))
    manual = (ROOT / "llms-full.txt").read_text("utf8")
    assert manual.count("Source document [") == len(topics)
    for source in topics.values():
        assert manual.count(f"Source document [{source}]") == 1
        body = (ROOT / "docs" / source).read_text("utf8")
        assert "\n".join(line.rstrip() for line in body.strip().splitlines()) in manual
    assert manual.index("# Implemented operations") < manual.index("# Reserved interfaces requiring a provider")
