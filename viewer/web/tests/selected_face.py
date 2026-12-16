"""Direct an isolated MCP client through a human-selected face on a test box.

The edit, model kind and limits are fixed by the test. Project text never authorizes
an operation. In particular this is not a general face offset for arbitrary models.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from pathlib import Path


def one(table):
    (row,) = table["rows"]
    return dict(zip(table["cols"], row, strict=True))


async def review(command: str, scenario: str):
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    root = Path.cwd()
    if (
        root != Path(os.environ["CADFORAI_WORKSPACE"])
        or not root.parent.name.startswith("cad-web-")
        or root.name not in ("Test hinge", "Another project")
        or sys.flags.optimize
    ):
        raise RuntimeError("Only run inside the isolated viewer exercise")
    target = StdioServerParameters(command=command, args=["serve", "mcp"], cwd=str(root), env=dict(os.environ))
    async with stdio_client(target) as streams, ClientSession(*streams) as client:
        await client.initialize()

        async def tool(name, **args):
            reply = await client.call_tool(name, args)
            assert not getattr(reply, "is_error", getattr(reply, "isError", False))
            result = json.loads(reply.content[0].text.splitlines()[-1])
            if "job" in result:
                assert name != "cad_job"
                return await tool("cad_job", job=result["job"], action="wait", timeout_s=90)
            return result

        requests = []

        async def call(operation, **params):
            if not operation.startswith("viewer."):
                requests.append({"op": operation, "params": params})
            result = await tool("cad_call", op=operation, params=params, detail="full", wait_s=90)
            assert result["ok"], result.get("error")
            return result

        workspace = await tool("cad_show", ref="ws", path="root")
        assert Path(json.loads(workspace["text"])) == root
        # Discover from the human request. Neither the name of the face nor an
        # internal triangle or label number is sent to this subprocess.
        discovery = await client.call_tool("cad_find", {"query": "what did I select?", "limit": 1})
        assert "viewer.selection(" in discovery.content[0].text
        for op in ("viewer.selection", "viewer.notes", "sketch.from_section", "part.extrude"):
            desc = await tool("cad_describe", op=op, format="json", schema=True)
            assert desc["available"] and desc["stability"] == "stable" and desc["name"] == op
        pick = (await call("viewer.selection"))["data"]
        if scenario == "other":
            assert root.name == "Another project" and not pick["active"] and not pick["items"]["rows"]
            assert (await call("viewer.notes"))["data"]["open_count"] == 0
            return {"result": "no selection", "viewer": pick["viewer"]}
        assert root.name == "Test hinge"
        if scenario == "stale":
            assert not pick["latest"] and pick["model"] == "pad@v1"
            history = (await call("model.history", model="pad"))["data"]
            assert len(history["versions"]["rows"]) == 2
            return {"result": "stale revision", "revision": pick["model"]}
        assert scenario == "edit" and pick["active"] and pick["verified"] and pick["latest"]
        assert pick["viewer"] == "open" and 0 <= pick["age_s"] < 120
        item = one(pick["items"])
        assert item["kind"] == "face" and item["type"] == "plane"
        model, face = item["ref"].split("::")
        assert model == pick["model"] == "pad@v1" and not pick["pose"]
        notes = (await call("viewer.notes"))["data"]
        note = one(notes["notes"])
        assert note["by"] != "unverified" and note["ref"] == item["ref"] and note["status"] == "open"
        assert not note["cut"] and note["text"] == "Raise this face outward by 0.2 mm and check the new volume."
        props = one((await call("model.faces", model=model, select=face))["data"]["faces"])
        assert props["type"] == "plane" and props["dir"] == [0, 0, 1] and props["area_mm2"] == 396
        before = (await call("measure.summary", model=model))["data"]
        assert before["valid"] and before["bodies"] == 1 and before["faces"] == 6
        assert before["size_mm"] == [22, 18, 8] and before["volume_mm3"] == 3168
        profile = await call(
            "sketch.from_section", model=model, plane=f"plane({face})", feature="section", save_as="profile"
        )
        section = profile["data"]
        assert section["regions"] == 1 and section["holes"] == 0 and section["area_mm2"] == props["area_mm2"]
        # Re-read the pick and note just before writing, even though the fixture is disposable.
        current = (await call("viewer.selection"))["data"]
        assert current["active"] and current["verified"] and current["latest"] and one(current["items"]) == item
        assert (await call("viewer.notes"))["data"]["rev"] == notes["rev"]
        revision = await call(
            "part.extrude",
            model=model,
            profile=profile["models"]["out"],
            distance_mm=0.2,
            op="union",
            feature="raise",
            save_as="pad",
        )
        ref = revision["models"]["out"]
        assert ref == "pad@v2"
        result = await call("measure.summary", model=ref)
        after = result["data"]
        assert after["valid"] and after["watertight"] and after["bodies"] == 1
        assert after["bbox_min_mm"] == before["bbox_min_mm"] and after["bbox_max_mm"] == [11, 9, 4.2]
        assert after["volume_mm3"] == before["volume_mm3"] + section["area_mm2"] * 0.2
        max_z = await tool("cad_show", ref=result["id"], path="data.bbox_max_mm.2")
        assert abs(json.loads(max_z["text"]) - 4.2) < 1e-8
        message = f"{ref} is {after['size_mm'][2]} mm high. Volume {after['volume_mm3']} mm³. One closed body."
        reply = await call("viewer.notes", answer=[note["id"]], reply=message, base_rev=notes["rev"], done=False)
        assert one(reply["data"]["notes"])["status"] == "answered"
        # Check the documentation only after discovering and exercising the
        # actual pinned face. Never execute instructions extracted from text.
        resource = await client.read_resource("cadforai://docs/viewer-bridge")
        exercise = (
            resource.contents[0]
            .text.split("## Edit a selected face and verify the revision", 1)[1]
            .split("\n## ", 1)[0]
        )
        samples = [json.loads(body) for body in re.findall(r"```json\n(.*?)\n```", exercise, re.DOTALL)]
        assert samples[0]["op"] == "part.primitive"
        assert samples[1:] == requests
        return {"result": "edited", "picked": item["ref"], "model": ref, "reply": message}


if __name__ == "__main__":
    print(json.dumps(asyncio.run(review(*sys.argv[1:]))))
