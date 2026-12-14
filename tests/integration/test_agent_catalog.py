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
