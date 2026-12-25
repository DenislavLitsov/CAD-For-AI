"""MCP resources and prompts through the in-process client (section 6 "Resources and prompts"): the docs index and a
docs topic, an op's describe text with its schema, an error code, the full stored result of a call, error envelopes
for unknown names, and the three prompts with their arguments."""

from __future__ import annotations

import json
from typing import Any

import pytest

pytestmark = pytest.mark.mcp


def _text(contents: Any) -> str:
    item = contents.contents[0]
    return str(item.text)


def test_resources_and_prompts(needs_mcp: None, agent: Any) -> None:
    """docs: the index lists agent-interfaces and the topic is its Markdown; ops: describe text with JSON Schema;
    errors: E_PARAM_RANGE exits 2; results: the full envelope of meta.units value='1 in' (25.4 mm); an unknown op is
    E_OP_UNKNOWN with did_you_mean; prompts: design_loop, independent_review and new_plugin, filled with their
    arguments."""
    import mcp.types as mt
    from mcp import Client

    from cad_for_ai.mcp.server import build_server

    server = build_server(agent)

    async def main() -> dict[str, Any]:
        out: dict[str, Any] = {}
        async with Client(server, client_info=mt.Implementation(name="test", version="1")) as client:
            call = await client.call_tool("cad_call", {"op": "meta.units", "params": {"value": "1 in"}})
            rid = json.loads(call.content[0].text)["id"]
            out["index"] = _text(await client.read_resource("cadforai://docs/index"))
            out["doc"] = _text(await client.read_resource("cadforai://docs/agent-interfaces"))
            out["op"] = _text(await client.read_resource("cadforai://ops/meta.units"))
            out["err"] = _text(await client.read_resource("cadforai://errors/E_PARAM_RANGE"))
            out["result"] = _text(await client.read_resource(f"cadforai://ws/results/{rid}"))
            out["unknown"] = _text(await client.read_resource("cadforai://ops/meta.unit"))
            out["outside"] = _text(await client.read_resource("cadforai://ws/out/..secret.txt"))
            out["prompts"] = sorted(p.name for p in (await client.list_prompts()).prompts)
            review = await client.get_prompt("independent_review", {"model": "box@v1", "process": "cnc"})
            out["review"] = review.messages[0].content.text
            loop = await client.get_prompt("design_loop", {"goal": "a 40 mm cube"})
            out["loop"] = loop.messages[0].content.text
        return out

    import anyio

    out = anyio.run(main)
    assert "agent-interfaces" in out["index"].splitlines()
    assert out["doc"].startswith("---") and "# Agent interfaces" in out["doc"]
    assert out["op"].startswith("meta.units@1.0.0") and '"properties"' in out["op"]
    err = json.loads(out["err"])
    assert err["code"] == "E_PARAM_RANGE" and err["exit"] == 2
    full = json.loads(out["result"])
    assert full["op"].startswith("meta.units") and full["data"]["canonical_value"] == 25.4
    unknown = json.loads(out["unknown"])
    assert unknown["error"]["code"] == "E_OP_UNKNOWN" and "meta.units" in unknown["error"]["did_you_mean"]
    assert json.loads(out["outside"])["error"]["code"] == "E_PATH_OUTSIDE"
    assert out["prompts"] == ["design_loop", "independent_review", "new_plugin"]
    assert "box@v1" in out["review"] and "cnc" in out["review"]
    assert out["loop"].startswith("Goal: a 40 mm cube")


def test_a_stored_result_without_the_records_of_the_runtime(ws: Any) -> None:
    """A call that leaves the material open and a recipe that saves two models: the runtime notes which parameters it has
    filled in and which content each name stands for. The reader gets the reply and the parameters, nothing of that."""
    import cad_for_ai as cad
    from cad_for_ai.core.execute import in_process
    from cad_for_ai.mcp.resources import read_result

    cad.session(material="material:pla")
    steps = {
        name: {"op": "mesh.primitive", "with": {"shape": "box", "size_mm": [5, 5, z_mm]}, "save": name}
        for name, z_mm in (("low", 1), ("high", 2))
    }
    reply = {"ok", "op", "id", "summary", "verdict", "data", "files", "method", "accuracy", "meta", "params", "inputs"}
    with in_process():
        answers = {
            "defaulted": cad.call("measure.mass", model="fixture:cube"),
            "names": cad.call("design.run", steps=steps),
        }
    for noted, env in answers.items():
        assert env.ok, env.error
        assert ws.result(env.id)[noted]
        assert {*json.loads(read_result(ws.root, env.id))} <= reply
