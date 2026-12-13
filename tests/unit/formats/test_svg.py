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
    model y is the negated SVG y. The px reading is an assumption (no absolute unit): units_source assumed and
    W_UNITS_ASSUMED (review rev-io-use F10)."""
    text = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200">'
        '<g transform="translate(96,0)"><line x1="0" y1="0" x2="96" y2="96"/></g></svg>'
    )
    target = tmp_path / "a.svg"
    target.write_text(text, encoding="utf-8")
    ctx = Ctx(op="io.read")
    model = svg.read_svg(target, ctx=ctx)
    line = model.entities[0]
    assert line["p0"] == pytest.approx([25.4, 0.0]) and line["p1"] == pytest.approx([50.8, -25.4])
    assert model.meta["units_source"] == "assumed"
    assert model.meta["scale_applied"] == pytest.approx(25.4 / 96.0, rel=1e-12)
    assert [w["code"] for w in ctx.warnings] == ["W_UNITS_ASSUMED"]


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


# --- fixes after the reviews (fix-io) ----------------------------------------------------------------------------------

_MM = '<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" height="{h}mm" viewBox="0 0 {w} {h}">{body}</svg>'


def _profile_area(model: object) -> tuple[int, float]:
    from cad_for_ai.lib.formats import meshfmt

    stats = meshfmt.model_stats(model)
    return stats["faces"], stats["area_mm2"]


@pytest.mark.parametrize("phi", [0, 30, 90])
def test_circular_arc_ignores_x_axis_rotation(tmp_path: Path, phi: int) -> None:
    """'M 10 0 A 10 10 phi 0 1 0 10': for a circle the rotation is irrelevant; the arc runs from SVG (10, 0) to
    (0, 10), i.e. model (10, 0) to (0, -10) clockwise: centre (0, 0), r 10, counter-clockwise from 270 to 0 deg
    (review rev-io-correct F6)."""
    model = _read(tmp_path, _MM.format(w=40, h=40, body=f'<path d="M 10 0 A 10 10 {phi} 0 1 0 10"/>'))
    arc = model.entities[0]
    assert arc["type"] == "arc" and arc["c"] == pytest.approx([0.0, 0.0], abs=1e-9) and arc["r"] == pytest.approx(10)
    assert arc["a0_deg"] == pytest.approx(270.0, abs=1e-9) and arc["a1_deg"] % 360.0 == pytest.approx(0.0, abs=1e-9)


def test_percent_size_and_aspect_ratio(tmp_path: Path) -> None:
    """width 100% is not px: user units are px at 96 dpi (a 96-unit line is 25.4 mm) and assumed; width 100 mm x
    height 50 mm over a 100 x 100 viewBox scales by min(1, 0.5) = 0.5 (meet, review rev-io-correct F7), and by
    (1, 0.5) per axis with preserveAspectRatio none."""
    pct = _read(tmp_path, '<svg xmlns="http://www.w3.org/2000/svg" width="100%" viewBox="0 0 96 96">'
                          '<line x1="0" y1="0" x2="96" y2="0"/></svg>')  # fmt: skip
    assert pct.entities[0]["p1"] == pytest.approx([25.4, 0.0]) and pct.meta["units_source"] == "assumed"
    head = '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="50mm" viewBox="0 0 100 100"{}>'
    line = '<line x1="0" y1="0" x2="100" y2="100"/></svg>'
    meet = _read(tmp_path, head.format("") + line)
    assert meet.entities[0]["p1"] == pytest.approx([50.0, -50.0]) and meet.meta["scale_applied"] == 0.5
    stretched = _read(tmp_path, head.format(' preserveAspectRatio="none"') + line)
    assert stretched.entities[0]["p1"] == pytest.approx([100.0, -50.0])


def test_use_elements_are_expanded(tmp_path: Path) -> None:
    """<use href="#c" x="20" y="20"> of a circle r 2 at (5, 5) in <defs> adds that circle at (25, 25) (model y
    negated: (25, -25)); xlink:href works alike; an <image> is skipped with W_ATTRIBUTES_LOST (review
    rev-io-correct F8)."""
    body = (
        '<defs><circle id="c" cx="5" cy="5" r="2"/></defs><rect width="10" height="10"/>'
        '<use href="#c" x="20" y="20"/><use xmlns:xlink="http://www.w3.org/1999/xlink" xlink:href="#c" x="40"/>'
        '<image href="photo.png" width="5" height="5"/>'
    )
    target = tmp_path / "use.svg"
    target.write_text(_MM.format(w=60, h=60, body=body), encoding="utf-8")
    ctx = Ctx(op="io.read")
    model = svg.read_svg(target, ctx=ctx)
    circles = sorted(tuple(e["c"]) for e in model.entities if e["type"] == "circle")
    assert circles == [pytest.approx((25.0, -25.0)), pytest.approx((45.0, -5.0))]
    assert [w["code"] for w in ctx.warnings] == ["W_ATTRIBUTES_LOST"] and "image" in ctx.warnings[0]["msg"]


@pytest.mark.parametrize("units", ["mm", "cm", "in"])
def test_record_digest_holds_in_every_unit(tmp_path: Path, units: str) -> None:
    """A sketch written with units cm or in reads back restored from its sidecar with no W_REF_UNSTABLE: the digest
    is taken on the file's user units at write and read (review rev-io-correct F9)."""
    sketch = SketchModel(entities=[{"id": "e0", "type": "polyline", "pts": [[0, 0], [10, 0], [10, 10], [0, 10]],
                                    "closed": True}])  # fmt: skip
    target = tmp_path / "sq.svg"
    svg.write_svg(sketch, target, units=units)
    ctx = Ctx(op="io.read")
    back = svg.read_svg(target, ctx=ctx)
    assert back.meta["restored"] == "sidecar" and not ctx.warnings
    assert _profile_area(back)[1] == pytest.approx(100.0, rel=1e-9)


def test_rounded_rect_and_minified_arc_flags(tmp_path: Path) -> None:
    """<rect width=10 height=10 rx=2> has quarter-arc corners: A = 100 - (4 - pi) 2^2 = 96.5664 (review
    rev-io-correct F23); rx = 9 is clamped to 5, a circle: 25 pi; the same rounded square as minified path data with
    arc flags written without separators ('A2 2 0 0110 2') reads the same area (F24)."""
    rect = _read(tmp_path, _MM.format(w=20, h=20, body='<rect width="10" height="10" rx="2"/>'))
    assert _profile_area(rect) == (1, pytest.approx(100.0 - (4.0 - math.pi) * 4.0, rel=1e-9))
    assert sum(1 for e in rect.entities if e["type"] == "arc") == 4
    disc = _read(tmp_path, _MM.format(w=20, h=20, body='<rect width="10" height="10" rx="9"/>'))
    assert _profile_area(disc) == (1, pytest.approx(25.0 * math.pi, rel=1e-9))
    d = "M2 0H8A2 2 0 0110 2V8A2 2 0 018 10H2A2 2 0 010 8V2A2 2 0 012 0Z"
    mini = _read(tmp_path, _MM.format(w=20, h=20, body=f'<path d="{d}"/>'))
    assert _profile_area(mini) == (1, pytest.approx(100.0 - (4.0 - math.pi) * 4.0, rel=1e-9))
