"""Unit tests of lib/formats/svg.py: the writer's viewBox and arcs, and the reader's units, transforms and path
commands."""

from __future__ import annotations

import math
import re
from pathlib import Path

import pytest

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.kernel.flat import FlatModel
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.lib.formats import svg


def _read(tmp_path: Path, text: str, **opts: object) -> object:
    target = tmp_path / "in.svg"
    target.write_text(text, encoding="utf-8")
    return svg.read_svg(target, ctx=Ctx(op="io.read"), **opts)


def _view(target: Path) -> list[float]:
    m = re.search(r'viewBox="([^"]+)"', target.read_text(encoding="utf-8"))
    assert m is not None
    return [float(v) for v in m.group(1).split()]


def test_viewbox_equals_exact_bounding_box(tmp_path: Path) -> None:
    """A circle r 10 at (5, 5) and a line to (40, -2): bbox x -5..40, y -5..15; the viewBox (y down) is
    (-5, -15, 45, 20) and width/height are 45mm x 20mm."""
    sketch = SketchModel(
        entities=[
            {"id": "e0", "type": "circle", "c": [5, 5], "r": 10},
            {"id": "e1", "type": "line", "p0": [5, 5], "p1": [40, -2]},
        ]
    )
    target = tmp_path / "s.svg"
    svg.write_svg(sketch, target, ctx=Ctx(op="io.write"))
    assert _view(target) == pytest.approx([-5.0, -15.0, 45.0, 20.0])
    text = target.read_text(encoding="utf-8")
    assert 'width="45mm"' in text and 'height="20mm"' in text


def test_arc_round_trip_without_sidecar(tmp_path: Path) -> None:
    """An arc r 5 at (10, 0) from 30 to 250 deg (sweep 220 > 180: large-arc flag) reads back as the same arc;
    coordinates are written with 12 significant digits, so the centre comes back within 1e-8 mm."""
    sketch = SketchModel(entities=[{"id": "e0", "type": "arc", "c": [10, 0], "r": 5, "a0_deg": 30, "a1_deg": 250}])
    target = tmp_path / "a.svg"
    svg.write_svg(sketch, target, sidecar=False)
    back = svg.read_svg(target, ctx=Ctx(op="io.read"))
    arc = back.entities[0]
    assert arc["type"] == "arc" and arc["c"] == pytest.approx([10.0, 0.0], abs=1e-8)
    assert (arc["r"], arc["a0_deg"], arc["a1_deg"]) == pytest.approx((5.0, 30.0, 250.0), abs=1e-7)


def test_px_units_and_transforms(tmp_path: Path) -> None:
    """Without a unit on width, user units are px at 96 dpi (25.4 / 96 mm); a translate(96, 0) moves by 25.4 mm;
    model y is the negated SVG y."""
    text = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200">'
        '<g transform="translate(96,0)"><line x1="0" y1="0" x2="96" y2="96"/></g></svg>'
    )
    model = _read(tmp_path, text)
    line = model.entities[0]
    assert line["p0"] == pytest.approx([25.4, 0.0]) and line["p1"] == pytest.approx([50.8, -25.4])
    assert model.meta["units_source"] == "svg_viewbox"


def test_mm_viewbox_and_layers(tmp_path: Path) -> None:
    """width="100mm" with viewBox 0 0 100 50: one user unit = 1 mm; two top-level groups give a flat with layers
    Cut and ENGRAVE (ids sanitised: first letter capital)."""
    text = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="50mm" viewBox="0 0 100 50">'
        '<g id="cut"><rect x="10" y="10" width="20" height="5"/></g>'
        '<g id="ENGRAVE"><circle cx="50" cy="25" r="5"/></g></svg>'
    )
    model = _read(tmp_path, text)
    assert model.kind == "flat" and sorted(model.layers) == ["Cut", "ENGRAVE"]
    rect = model.layers["Cut"][0]
    assert rect["type"] == "polyline" and rect["closed"]
    assert model.layers["ENGRAVE"][0] == {"id": "e0", "type": "circle", "c": [50.0, -25.0], "r": 5.0}


def test_path_commands(tmp_path: Path) -> None:
    """M/L/H/V/Z make one closed polyline (a 10 x 10 square, area 100); a semicircular A with rx = ry makes an arc;
    a cubic C becomes a polyline ending at its end point."""
    text = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="10mm" height="10mm" viewBox="0 0 10 10">'
        '<path d="M 0 0 L 10 0 V 10 H 0 Z"/>'
        '<path d="M 0 0 A 5 5 0 0 1 10 0"/>'
        '<path d="m 0 20 c 5 -10 15 -10 20 0"/></svg>'
    )
    model = _read(tmp_path, text, as_kind="flat")
    ents = model.layers["SVG"]
    square, arc, curve = ents[0], ents[1], ents[2]
    assert square["type"] == "polyline" and square["closed"] and len(square["pts"]) == 4
    assert arc["type"] == "arc" and arc["r"] == pytest.approx(5.0) and arc["c"] == pytest.approx([5.0, 0.0])
    assert curve["type"] == "polyline" and curve["pts"][-1] == pytest.approx([20.0, -20.0])
    sketch = _read(tmp_path, text, as_kind="sketch")
    assert sketch.kind == "sketch"
    assert any(p.area_mm2 == pytest.approx(100.0) for p in sketch.profiles())


def test_flat_with_text_and_layers_written(tmp_path: Path) -> None:
    """A flat writes one group per layer (renamed with `layers`) and its text; ASCII output."""
    flat = FlatModel(
        layers={
            "CUT": [{"id": "e0", "type": "circle", "c": [0, 0], "r": 10}],
            "VISIBLE": [{"id": "e0", "type": "text", "at": [0, 0], "h_mm": 3, "s": "A&B"}],
        }
    )
    target = tmp_path / "f.svg"
    out = svg.write_svg(flat, target, layers={"CUT": "cut_outer"})
    text = target.read_text(encoding="ascii")
    assert '<g id="cut_outer"' in text and "A&amp;B" in text and out["entities"] == 2
    back = svg.read_svg(target, ctx=Ctx(op="io.read"))
    assert back.meta["restored"] == "sidecar" and sorted(back.layers) == ["CUT", "VISIBLE"]


def test_svg_rejects_metres(tmp_path: Path) -> None:
    """SVG lengths take mm, cm or in: units=m raises E_PARAM_RANGE with retry units=mm."""
    from cad_for_ai.core.errors import CadError

    sketch = SketchModel(entities=[{"id": "e0", "type": "circle", "c": [0, 0], "r": 1}])
    with pytest.raises(CadError) as info:
        svg.write_svg(sketch, tmp_path / "x.svg", units="m")
    assert info.value.code == "E_PARAM_RANGE" and info.value.retry == {"units": "mm"}
    assert math.isfinite(1.0)
