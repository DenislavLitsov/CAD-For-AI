"""Print and inspect one pinned revision over the public MCP interface."""

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.mcp, pytest.mark.brep]


def test_issue_drawing(ws, mcp_workflow):
    reader = pytest.importorskip("pypdf").PdfReader

    async def workflow(tool):
        plate = await tool("part.primitive", shape="box", size_mm=[60, 40, 8], feature="base", save_as="plate")
        blank = plate["models"]["out"]
        holes = await tool(
            "part.hole",
            model=blank,
            face="base.top",
            at_mm=[[-15, 0], [15, 0]],
            diameter_mm=10,
            feature="hole",
            save_as="plate",
        )
        model = holes["models"]["out"]
        views = (await tool("draw.views", model=model, views=["top", "front", "right"], save_as="views"))["models"][
            "out"
        ]
        stale = await tool("draw.auto_dims", model=blank, target=views, ok=False)
        assert stale["error"]["code"] == "E_PARAM_CONFLICT"
        dims = await tool("draw.auto_dims", model=model, target=views, save_as="dims")
        assert dims["data"]["fully_dimensioned"]
        frame = {"kind": "parallelism", "value_mm": 0.05, "ref": "base.top", "datums": ["base.bottom"]}
        notes = await tool("draw.gdt", model=model, target=dims["models"]["out"], frames=[frame], save_as="controls")
        check = await tool("measure.gdt", model=model, frame=frame)
        assert check["data"]["ok"] and check["data"]["value_mm"] == pytest.approx(0, abs=1e-8)
        tolerance = await tool(
            "fit.gdt_stack", chain=[{"nominal_mm": 15, "plus_mm": 0.1, "minus_mm": 0.1}, {"position_d_mm": 0.2}]
        )
        assert tolerance["data"]["range_mm"] == pytest.approx(0.4)
        framed = await tool(
            "draw.sheet", target=notes["models"]["out"], title="Locating plate", size="A3", save_as="issued"
        )
        pdf = await tool("draw.pdf", target=framed["models"]["out"], path="out/plate.pdf")
        page = reader(ws.root / pdf["files"]["out"]).pages[0]
        assert pdf["data"]["page_mm"] == [420, 297]
        words = page.extract_text()
        assert all(t in words for t in ("Locating plate", "H1", "H2", "base.top", "base.bottom", "0.05", "60 x 40 x 8"))
        assert not page.images

    mcp_workflow(workflow)
