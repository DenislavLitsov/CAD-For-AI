"""Discover a tool using public metadata, validate its input and verify its answer as an external client."""

import json
import os
import runpy
import shlex
import subprocess
import sys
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


def _declare_test_interface(ws, monkeypatch):
    """Keep exercising planned providers independently of built-in catalog growth."""
    monkeypatch.setenv("CADFORAI_ALLOW_PLUGINS", "1")
    folder = ws.root / "cadforai_plugins"
    folder.mkdir(exist_ok=True)
    (folder / "closure.py").write_text(
        '''from cad_for_ai.core.op import Case, Metric, interface, op
from cad_for_ai.core.types import AsmIn


@interface("asm.test_closure", version="1.0.0", accepts=("asm",), returns={
    "residual_mm": Metric("mm", "residual"),
    "dof": Metric("count", "degrees of freedom"),
    "angles": Metric("table", "joint angles", shape="table"),
}, acceptance=[Case({"asm":"fixture:asm_four_bar","constraints":[]},{"dof":(3,0)},"three free pivots")])
def reference(asm: AsmIn, constraints: list[dict]) -> dict:
    """A local interface fixture.

    Args:
        asm: test mechanism.
        constraints: test constraints.
    """
''',
        encoding="utf-8",
    )
    return folder / "closure.py"


def test_catalog_separates_declared_interfaces_from_callable_operations(ws, monkeypatch):
    _declare_test_interface(ws, monkeypatch)
    rows = _run(ws, "ops", "--all", "--planned", "--format", "json")
    planned = [row for row in rows if row["stability"] == "planned" and not row["provider"]]
    assert "asm.test_closure" in {row["name"] for row in planned}
    assert all(not row["available"] and "provider" in row["reason"] for row in planned)
    doc = _run(ws, "describe", "asm.test_closure", "--format", "json")
    assert doc["available"] is False and doc["reason"] == next(
        r["reason"] for r in planned if r["name"] == "asm.test_closure"
    )
    assert doc["requires"] == []
    assert _run(ws, "describe", "measure.mass", "--format", "json")["available"] is True


def test_provider_choice_follows_the_plugin_policy_between_cli_processes(ws, monkeypatch):
    file = _declare_test_interface(ws, monkeypatch)
    file.write_text(
        file.read_text("utf-8")
        + '''


@op("x.closure.solve", version="1.0.0", implements="asm.test_closure", accepts=("asm",), returns={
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
        rows = _run(ws, "ops", "--all", "--planned", "--format", "json")
        assert any(row["name"] == "asm.solve" and row["available"] for row in rows)
        declared = [r for r in rows if r["name"] == "asm.test_closure"]
        if not enabled:
            assert not declared
            continue
        (row,) = declared
        assert row["available"] and row["provider"] == "x.closure.solve"
        desc = _run(ws, "describe", "asm.test_closure", "--format", "json")
        assert desc["available"] and desc["name"] == row["provider"]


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
    for row in catalog["implemented"]:
        evidence = row["verification"]
        name = row["name"]
        assert evidence["recorded_fields"] and set(evidence["recorded_fields"]) == set(results[name]["checks"])
        assert evidence["live_tools"] == (name in {"slice.detect", "slice.run"})
        assert ("live_tools=true" in evidence["replay"]) == evidence["live_tools"]
        assert evidence["replay"].startswith(f"cadforai meta.validation op={name}")
    assert all("verification" not in row for row in catalog["reserved"])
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


def test_all_builtin_descriptions_retain_their_arguments_limits_and_examples():
    from cad_for_ai.core.registry import DESCRIBE_TOKENS, Registry, use_registry
    from cad_for_ai.core.render import estimate_tokens

    reg = Registry(plugins=False)
    records = json.loads((ROOT / "docs/reference/catalog.json").read_text("utf8"))
    with use_registry(reg):
        for item in records["implemented"]:
            desc = reg.describe(item["name"])
            overview = desc.text()
            detailed = desc.text(examples=True)
            schema = desc.as_dict(schema=True, examples=True)
            assert estimate_tokens(overview) <= DESCRIBE_TOKENS, desc.name
            assert "example  cadforai " + desc.name in overview, desc.name
            assert all(p.name in overview for p in desc.params)
            assert all(p.doc in detailed for p in desc.params if p.doc)
            assert set(schema["parameters"]["properties"]) >= {p.name for p in desc.params}
            assert all(key in overview for key in desc.returns), desc.name
            assert " ".join(desc.notes.split()) in overview, desc.name
            assert all(ex.get("expect") for ex in schema["examples"])
            assert item["verification"]["examples"] == len(schema["examples"])
            if desc.examples[0].setup:
                assert "fresh example workspace" in overview and "setup    cadforai " in overview
            if detailed != overview and len(desc.examples) == 1:
                assert "--examples" in overview


@pytest.mark.parametrize("name", ["asm.sweep", "fe.voxel_static", "slice.run"])
def test_compact_descriptions_preserve_a_runnable_command_and_explicit_defaults(name):
    from cad_for_ai.core.registry import Registry

    desc = Registry(plugins=False).describe(name)
    overview = desc.text()
    line = next(row for row in overview.splitlines() if row.startswith("example  cadforai "))
    words = shlex.split(line.partition("   ->")[0])
    assert words[:3] == ["example", "cadforai", name]
    supplied = dict(word.split("=", 1) for word in words[3:])
    example = desc.as_dict(schema=True, examples=True)["examples"][0]["params"]
    assert supplied.keys() == example.keys()
    for key, value in example.items():
        assert (supplied[key] if isinstance(value, str) else json.loads(supplied[key])) == value
    for required, label in ((True, "required"), (False, "optional")):
        group = next(row for row in overview.splitlines() if row.startswith(label + "  "))
        for param in desc.params:
            if param.required == required:
                assert param.name in group
    assert "--examples" in overview
    schema = desc.as_dict(schema=True)["parameters"]["properties"]
    assert all("default" in schema[p.name] for p in desc.params if not p.required and p.default is not None)


def test_recorded_numbers_are_rechecked_and_the_snapshot_is_read_only(ws):
    from cad_for_ai.core.registry import Registry

    script = ROOT / "tools/record_examples.py"
    snapshot = ROOT / "src/cad_for_ai/data/validation.json"
    before = snapshot.read_bytes()
    result = subprocess.run(
        [sys.executable, str(script), "--check", "measure.mass", "ws.models", "slice.run"],
        cwd=ws.root,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "2 examples" in result.stdout and "1 skipped" in result.stdout
    assert not list(ws.root.glob("*.gcode")) and snapshot.read_bytes() == before
    check = runpy.run_path(str(script))["verify_record"]
    spec = Registry(plugins=False).get("measure.mass")
    record = json.loads(before)[spec.name]
    check(spec, record)
    field = next(iter(record["checks"]))
    value = record["checks"][field]
    for mutation in ({"actual": None}, {"actual": True}, {"actual": 1e30}, {"absolute_tolerance": 1e50}):
        changed = {**record, "checks": {**record["checks"], field: {**value, **mutation}}}
        with pytest.raises(ValueError):
            check(spec, changed)
    with pytest.raises(ValueError):
        check(spec, {**record, "checks": {}})


def test_full_manual_contains_every_public_topic_once():
    topics = json.loads((ROOT / "docs/reference/topics.json").read_text("utf8"))
    manual = (ROOT / "llms-full.txt").read_text("utf8")
    assert manual.count("Source document [") == len(topics)
    for source in topics.values():
        assert manual.count(f"Source document [{source}]") == 1
        body = (ROOT / "docs" / source).read_text("utf8")
        assert "\n".join(line.rstrip() for line in body.strip().splitlines()) in manual
    catalog = json.loads((ROOT / "docs/reference/catalog.json").read_text("utf8"))
    heading = "# Reserved interfaces requiring a provider"
    if catalog["reserved"]:
        assert manual.index("# Implemented operations") < manual.index(heading)
    else:
        assert heading not in manual
        assert manual.index("# Implemented operations") < manual.index("Source document [plugins/wanted.md]")
        assert "All built-in operations have implementations." in manual
