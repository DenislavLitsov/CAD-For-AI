"""Acceptance tests of view.render (section 8.16): PNG files of the requested size per view, highlighted findings,
2D and assembly input, and errors. Skipped without pyvista (the [render] extra) or without off-screen rendering.

Expected values: a PNG starts with the 8-byte signature and its IHDR chunk holds width and height; the model is drawn
in MODEL_COLOR on a white background, so a render of a solid has non-white pixels and a highlighted finding adds
pixels of MARK_COLOR (red).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from cad_for_ai.core.errors import CadError, register_finding
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.result import Finding, Result
from cad_for_ai.core.types import MeshIn
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.lib.view.render import png_size
from cad_for_ai.testing import call, envelope

pytestmark = [
    pytest.mark.render,
    pytest.mark.skipif(importlib.util.find_spec("pyvista") is None, reason="needs pyvista (the render extra)"),
]

register_finding("RENDERTEST_SPOT", unit="mm", doc="a spot found by the view.render acceptance test op")


@op(
    "x.rendertest.spot",
    version="0.1.0",
    returns={"spots": Metric("count", "spots found")},
    cacheable=False,
    findings=("RENDERTEST_SPOT",),
)
def spot(model: MeshIn) -> Result:
    """One finding on the top face of fixture:cube (test op).

    Args:
        model: any solid.
    """
    return Result(data={"spots": 1}, findings=[Finding("RENDERTEST_SPOT", "fail", at=(5.0, 5.0, 10.0), size=1.0)])


@pytest.fixture(scope="module")
def can_render() -> None:
    """Skip when VTK cannot render off screen here (no OpenGL context on a headless machine)."""
    import numpy as np

    from cad_for_ai.lib.view import render as rv

    scene = rv.Scene()
    scene.add_triangles(np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=float), np.array([[0, 1, 2]]))
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        try:
            rv.render_png(scene, "iso", 64, Path(tmp) / "probe.png")
        except Exception as exc:  # noqa: BLE001 - any VTK failure means no off-screen rendering here
            pytest.skip(f"off-screen rendering is not available: {exc}")


def _pixels(path: Path) -> object:
    import numpy as np
    from PIL import Image

    with Image.open(path) as img:
        return np.asarray(img.convert("RGB"))


def test_render_writes_pngs(can_render: None, ws: object) -> None:
    """Two views of fixture:cube at 128 px: two PNG files under .cadforai/out/, each 128 x 128, each with model
    (non-white) pixels."""
    env = envelope("view.render", model="fixture:cube", views=["iso", "top"], size_px=128)
    assert env["ok"], env
    assert env["data"]["views"] == ["iso", "top"]
    root = Path(ws.root)  # type: ignore[attr-defined]
    for view in ("iso", "top"):
        rel = env["files"][view]
        assert rel.startswith(".cadforai/out/") and rel.endswith(f"-{view}.png")
        path = root / rel
        assert png_size(path.read_bytes()) == (128, 128)
        assert (_pixels(path) < 250).any()


def test_render_highlights_findings(can_render: None, ws: object) -> None:
    """A finding at the top face's corner is drawn as a red point: the highlighted top view has red pixels
    (R > 150, G < 90, B < 90) and the plain one has none."""
    found = envelope("x.rendertest.spot", model="fixture:cube")
    plain = call("view.render", model="fixture:cube", views=["top"], size_px=160)
    marked = call("view.render", model="fixture:cube", views=["top"], size_px=160, highlight=found["id"])
    root = Path(ws.root)  # type: ignore[attr-defined]

    def red(files: dict) -> int:
        px = _pixels(root / files["top"])
        return int(((px[..., 0] > 150) & (px[..., 1] < 90) & (px[..., 2] < 90)).sum())

    assert red(plain.files) == 0
    assert red(marked.files) > 0


def test_render_sketch_lines(can_render: None, ws: object) -> None:
    """A sketch circle renders as lines: the PNG exists with dark line pixels."""
    sketch = SketchModel(entities=[{"id": "e0", "type": "circle", "c": [0, 0], "r": 10}])
    res = call("view.render", model=sketch, views=["top"], size_px=96)
    path = Path(ws.root) / res.files["top"]  # type: ignore[attr-defined]
    assert png_size(path.read_bytes()) == (96, 96)
    assert (_pixels(path) < 100).any()


def test_render_errors() -> None:
    """An unknown view is E_PARAM_RANGE listing the allowed views; a size below 64 px is E_PARAM_RANGE."""
    with pytest.raises(CadError) as info:
        call("view.render", model="fixture:cube", views=["isometric"])
    assert info.value.code == "E_PARAM_RANGE" and "iso" in (info.value.allowed or ())
    with pytest.raises(CadError) as info:
        call("view.render", model="fixture:cube", size_px=10)
    assert info.value.code == "E_PARAM_RANGE"


def test_render_unknown_highlight(can_render: None) -> None:
    """An unknown highlight id is E_REF_NOT_FOUND on the parameter highlight (not on a parameter the call lacks)."""
    with pytest.raises(CadError) as info:
        call("view.render", model="fixture:cube", views=["top"], size_px=64, highlight="r:0123abcd")
    assert info.value.code == "E_REF_NOT_FOUND" and info.value.param == "highlight"
