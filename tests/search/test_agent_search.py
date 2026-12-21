"""Natural prompts at the registry, installed CLI and real MCP stdio boundaries."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

from cad_for_ai.core.registry import MANIFEST_VERSION, Registry

CLI = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")

TASKS = (
    ("the face I clicked", "viewer.selection"),
    ("what did I select?", "viewer.selection"),
    ("show selection", "viewer.selection"),
    ("the face I'm pointing at", "viewer.selection"),
    ("this edge", "viewer.selection"),
    ("read what the user clicked", "viewer.selection"),
    ("measure the selected face area", "measure.area"),
    ("respond to pins", "viewer.notes"),
    ("does the user have any open pins?", "viewer.notes"),
    ("mark pinned items as done", "viewer.notes"),
    ("review open comments on this file", "viewer.notes"),
    ("reply to a comment", "viewer.notes"),
    ("hinge pins", "print.pip_hinge"),
    ("inspect new 3D files", "io.info"),
    ("what's inside this .STL file?", "io.info"),
    ("what is this STEP file?", "io.info"),
    ("open an STL model", "io.read"),
    ("export an STL file", "io.write"),
    ("what can CAD_For_AI do?", "meta.doctor"),
    ("installed dependencies", "meta.doctor"),
    ("show capabilities", "meta.doctor"),
    ("why do I get this error?", "meta.doctor"),
    ("why did this operation fail?", "meta.validation"),
    ("where is my workspace?", "ws.info"),
    ("list saved models", "ws.models"),
    ("measure the model", "measure.summary"),
    ("measure distance between faces", "measure.distance"),
    ("how wide is this part?", "measure.bbox"),
    ("what is the volume?", "measure.volume"),
    ("weight", "measure.mass"),
    ("how much does that assembly weigh?", "asm.bom"),
    ("measure center of gravity", "measure.mass"),
    ("measure centre of gravity", "measure.mass"),
    ("mesh centroid and solid volume", "measure.mass"),
    ("minimum gap throughout the slider stroke", "asm.sweep"),
    ("mating faces", "asm.mate"),
    ("will my parts fit together?", "measure.clearance"),
    ("choose an interference fit", "fit.suggest"),
    ("choose a sliding fit", "fit.suggest"),
    ("choose a clearance fit", "fit.suggest"),
    ("recommended FDM fit", "fit.print_clearance"),
    ("what size bolt fits this hole?", "std.hole_spec"),
    ("selection W_VIEWER_ELSEWHERE", "viewer.selection"),
    ("callout W_VIEWER_ELSEWHERE", "viewer.focus"),
    ("E_VIEW_UNVERIFIED", "viewer.notes"),
    ("W_UNITS_ASSUMED", "io.read"),
    ("viewer pin E_REF_NOT_FOUND", "viewer.notes"),
    ("E_SCRIPTS_DISABLED model.script", "model.script"),
    ("check.cut2d", "check.laser"),
    ("is this STL printable with a .4 mm nozzle", "check.fdm"),
    ("check the nozzle diameter used by Prusa", "slice.config"),
    ("how much does a rectangular plate bend", "calc.plate"),
    ("would this bolt go in my hole", "std.hole_spec"),
    ("скільки важить ця деталь", "measure.mass"),
    ("проверить толщину стенок", "measure.thickness"),
    ("wie viele Teile sind in der Baugruppe", "asm.bom"),
    ("Scharnier bei der Bewegung auf Kollision prüfen", "asm.sweep"),
    ("vérifier le remplissage du G-code", "gcode.fill"),
    ("¿Cuánto pesa la pieza?", "measure.mass"),
)


def test_user_phrases_and_false_matches(tmp_path):
    # Other suites register deliberately broken operations during collection.
    # Compare the built-in catalog here and exercise plugin search separately below.
    reg = Registry(plugins=False, cache_dir=tmp_path)
    misses = {}
    for query, expected in TASKS:
        found = [e.name for e in reg.find(query, limit=3)]
        if not found or found[0] != expected:
            misses[query] = (expected, found)
    assert not misses
    assert reg.find("show me the qwertyuiop") == []
    assert reg.find("E_NO_SUCH_CODE") == []
    assert reg.find("e_view_unverified", namespace="measure") == []
    assert [e.name for e in reg.find("viewer.notes")] == ["viewer.notes"]
    assert reg.find("viewer.notes", namespace="measure") == []
    assert [e.name for e in reg.find("view.heatmap")] == ["view.heatmap"]
    assert [e.name for e in reg.find("view.heatmap", planned=True)] == ["view.heatmap"]
    assert {e.name for e in reg.find("w_note_unverified")} == {"viewer.notes", "viewer.selection"}
    assert {e.name for e in reg.find("W_VIEWER_ELSEWHERE")} == {"viewer.focus", "viewer.selection"}
    assert all("E_REF_NOT_FOUND" in e.errors for e in reg.find("E_REF_NOT_FOUND"))
    assert reg.find("W_UNITS_ASSUMED")[0].name == "io.read"
    assert reg.find("W_UNITS_ASSUMED IFC")[0].name == "io.ifc"


def test_legacy_manifest_rebuilt_and_third_party_code_search_is_lazy(tmp_path, monkeypatch):
    pkg = tmp_path / "task_search_plugin"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    module = "task_search_plugin.vendor"
    (pkg / "vendor.py").write_text(
        "from cad_for_ai.plugin import Metric, op\n"
        '@op("x.vendor.inspect", version="1.0.0", aliases=("x.vendor.analyze",), '
        'returns={"n": Metric("count", "count")}, errors=("E_REF_NOT_FOUND",))\n'
        'def inspect() -> dict:\n    """Read the vendor model."""\n    return {"n": 0}\n'
    )
    monkeypatch.syspath_prepend(str(tmp_path))

    def fresh():
        return Registry(packages=(pkg.name,), cache_dir=tmp_path / "cache", plugins=False)

    try:
        reg = fresh()
        assert reg.find("x.vendor.analyze")[0].name == "x.vendor.inspect"
        path = reg.cache_path()
        legacy = json.loads(path.read_bytes())
        legacy["v"] = MANIFEST_VERSION - 1
        for row in legacy["ops"]:
            row.pop("errors", None)
        path.write_text(json.dumps(legacy))
        assert fresh().find("E_REF_NOT_FOUND")[0].name == "x.vendor.inspect"
        assert json.loads(path.read_bytes())["v"] == MANIFEST_VERSION
        sys.modules.pop(module, None)
        warm = fresh()
        assert warm.find("E_REF_NOT_FOUND")[0].aliases == ("x.vendor.analyze",)
        assert warm.find("x.vendor.analyze")[0].errors == ("E_REF_NOT_FOUND",)
        assert module not in sys.modules
    finally:
        sys.modules.pop(module, None)
        sys.modules.pop(pkg.name, None)


@pytest.mark.integration
def test_cli_ops_matches_task_queries(ws):
    for query in (
        "the face I clicked",
        "respond to pins",
        "inspect new 3D files",
        "measure center of gravity",
        "minimum gap throughout the slider stroke",
        "W_UNITS_ASSUMED",
        "скільки важить ця деталь",
        "¿Cuánto pesa la pieza?",
    ):
        expected = dict(TASKS)[query]
        result = subprocess.run(
            [str(CLI), "ops", query, "--limit", "1", "--format", "json"],
            cwd=ws.root,
            capture_output=True,
            check=True,
            timeout=120,
        )
        (item,) = json.loads(result.stdout)
        assert item["name"] == expected and item["sig"].startswith(expected + "(")
    screw = subprocess.run(
        [str(CLI), "ops", "Will this screw fit through the hole?", "--limit", "3", "--format", "json"],
        cwd=ws.root,
        capture_output=True,
        check=True,
        timeout=120,
    )
    assert "std.hole_spec" in {item["name"] for item in json.loads(screw.stdout)}


@pytest.mark.integration
@pytest.mark.mcp
def test_mcp_find_speaks_the_same_vocabulary(ws):
    pytest.importorskip("mcp")
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    server = StdioServerParameters(command=str(CLI), args=["serve", "mcp"], env=dict(os.environ), cwd=str(ws.root))

    async def workflow():
        async with stdio_client(server) as streams, ClientSession(*streams) as client:
            await client.initialize()
            for query, expected in TASKS:
                hit = await client.call_tool("cad_find", {"query": query, "limit": 1})
                first = hit.content[0].text.splitlines()[-1]
                assert first.startswith(expected + "("), (query, expected, first)
            screw = await client.call_tool("cad_find", {"query": "Will this screw fit through the hole?", "limit": 3})
            assert "std.hole_spec(" in screw.content[0].text
            miss = await client.call_tool("cad_find", {"query": "W_UNKNOWN_VIEWER_CODE"})
            assert miss.content[0].text.startswith("no op matches")

    anyio.run(workflow)
