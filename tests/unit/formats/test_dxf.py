"""Unit tests of lib/formats/dxf.py: the in-house R2000 writer, both readers (ezdxf and the in-house subset), bulges,
mirrored object coordinate systems, units and the 2D records."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.kernel.flat import FlatModel
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.lib.formats import dxf, sidecar

ezdxf = pytest.importorskip("ezdxf")


def _plate() -> SketchModel:
    ents = [{"id": "e0", "type": "polyline", "pts": [[0, 0], [100, 0], [100, 50], [0, 50]], "closed": True}]
    for k, (x, y) in enumerate([(10, 10), (90, 10), (90, 40), (10, 40)], start=1):
        ents.append({"id": f"e{k}", "type": "circle", "c": [x, y], "r": 2.5})
    return SketchModel(entities=ents)


def test_r2000_output_is_valid_for_ezdxf(tmp_path: Path) -> None:
    """ezdxf (an independent DXF library) reads the R2000 file without audit errors: AC1015, $INSUNITS 4, five
    entities on layer SKETCH, the circles with r 2.5."""
    target = tmp_path / "plate.dxf"
    dxf.write_dxf(_plate(), target, units="mm", ctx=Ctx(op="io.write"))
    doc = ezdxf.readfile(str(target))
    assert doc.dxfversion == "AC1015" and doc.header["$INSUNITS"] == 4
    assert len(doc.audit().errors) == 0
    msp = list(doc.modelspace())
    assert sorted(e.dxftype() for e in msp) == ["CIRCLE"] * 4 + ["LWPOLYLINE"]
    assert {e.dxf.layer for e in msp} == {"SKETCH"}
    assert sorted(round(e.dxf.radius, 9) for e in msp if e.dxftype() == "CIRCLE") == [2.5] * 4


@pytest.mark.parametrize("use_ezdxf", [True, False])
def test_both_readers_agree(tmp_path: Path, use_ezdxf: bool) -> None:
    """The ezdxf path and the in-house subset parse our files to the same entities (one digest)."""
    target = tmp_path / "plate.dxf"
    dxf.write_dxf(_plate(), target, sidecar=False)
    parsed, insunits = dxf.parse_dxf(target, use_ezdxf=use_ezdxf)
    assert insunits == 4
    assert dxf.entities_digest(parsed) == dxf.entities_digest(dxf.parse_dxf(target, use_ezdxf=not use_ezdxf)[0])
    model = dxf.read_dxf(target, ctx=Ctx(op="io.read"), use_ezdxf=use_ezdxf)
    assert model.kind == "sketch"
    assert model.profiles()[0].area_mm2 == pytest.approx(5000.0 - 4 * math.pi * 2.5**2, abs=1e-9)


@pytest.mark.parametrize("use_ezdxf", [True, False])
def test_bulges_become_true_arcs(tmp_path: Path, use_ezdxf: bool) -> None:
    """An LWPOLYLINE slot 20 x 10 with two bulge-1 ends (half circles r 5): area 20 x 10 + pi 5^2 = 278.540 mm2,
    the ends are arcs of radius 5 centred at (0, 5) and (20, 5)."""
    doc = ezdxf.new("R2000")
    doc.header["$INSUNITS"] = 4
    doc.modelspace().add_lwpolyline(
        [(0, 0, 0, 0, 0), (20, 0, 0, 0, 1), (20, 10, 0, 0, 0), (0, 10, 0, 0, 1)], format="xyseb", close=True
    )
    target = tmp_path / "slot.dxf"
    doc.saveas(target)
    model = dxf.read_dxf(target, ctx=Ctx(op="io.read"), use_ezdxf=use_ezdxf)
    arcs = sorted((tuple(round(c, 9) for c in e["c"]), round(e["r"], 9)) for e in model.entities if e["type"] == "arc")
    assert arcs == [((0.0, 5.0), 5.0), ((20.0, 5.0), 5.0)]
    assert model.profiles()[0].area_mm2 == pytest.approx(200.0 + math.pi * 25.0, abs=1e-9)


@pytest.mark.parametrize("use_ezdxf", [True, False])
def test_mirrored_ocs_arc(tmp_path: Path, use_ezdxf: bool) -> None:
    """An ARC with extrusion (0, 0, -1), OCS centre (10, 0), r 5, 0..90 deg is the world arc centred at (-10, 0)
    from 90 to 180 deg (x negated, sense reversed)."""
    doc = ezdxf.new("R2000")
    doc.modelspace().add_arc((10, 0), 5, 0, 90, dxfattribs={"extrusion": (0, 0, -1)})
    target = tmp_path / "ocs.dxf"
    doc.saveas(target)
    model = dxf.read_dxf(target, units="mm", ctx=Ctx(op="io.read"), use_ezdxf=use_ezdxf)
    arc = model.entities[0]
    assert arc["c"] == pytest.approx([-10.0, 0.0]) and arc["r"] == pytest.approx(5.0)
    assert (arc["a0_deg"], arc["a1_deg"]) == pytest.approx((90.0, 180.0))


def test_unitless_dxf_warns_and_inch_scales(tmp_path: Path) -> None:
    """$INSUNITS 0 reads as mm with W_UNITS_ASSUMED; $INSUNITS 1 (inch) scales by 25.4 (dxf_insunits)."""
    for code, unit_scale, warned in ((0, 1.0, ["W_UNITS_ASSUMED"]), (1, 25.4, [])):
        doc = ezdxf.new("R2000")
        doc.header["$INSUNITS"] = code
        doc.modelspace().add_line((0, 0), (1, 0))
        target = tmp_path / f"u{code}.dxf"
        doc.saveas(target)
        ctx = Ctx(op="io.read")
        model = dxf.read_dxf(target, ctx=ctx)
        assert [w["code"] for w in ctx.warnings] == warned
        assert model.entities[0]["p1"] == pytest.approx([unit_scale, 0.0])


def test_layers_flat_and_rename(tmp_path: Path) -> None:
    """A flat with three layers reads back as a flat; `layers` renames on write (an empty name drops a layer);
    foreign layer names are sanitised with the original kept in meta.layer_names."""
    flat = FlatModel(
        layers={
            "CUT": [{"id": "e0", "type": "circle", "c": [0, 0], "r": 10}],
            "VISIBLE": [{"id": "e0", "type": "line", "p0": [0, 0], "p1": [5, 5]}],
            "DIM": [{"id": "e0", "type": "dim", "p0": [0, 0], "p1": [10, 0], "value_mm": 10}],
        }
    )
    target = tmp_path / "f.dxf"
    dxf.write_dxf(flat, target, layers={"CUT": "outer cut", "DIM": ""}, sidecar=False)
    model = dxf.read_dxf(target, ctx=Ctx(op="io.read"))
    assert model.kind == "flat" and sorted(model.layers) == ["Outer_cut", "VISIBLE"]
    assert model.meta["layer_names"] == {"Outer_cut": "outer cut"}


def test_sidecar_restores_the_written_sketch(tmp_path: Path) -> None:
    """With a matching sidecar the sketch comes back exactly (ids, constraints, dims); an edited file falls back to
    fresh ids with W_REF_UNSTABLE."""
    plate = _plate().evolve(constraints=[{"id": "c0", "type": "radius", "refs": ["e1"], "value_mm": 2.5}])
    target = tmp_path / "p.dxf"
    dxf.write_dxf(plate, target, units="cm")
    back = dxf.read_dxf(target, ctx=Ctx(op="io.read"))
    assert back.meta["restored"] == "sidecar" and back.meta["scale_applied"] == 10.0
    assert [dict(e) for e in back.entities] == [dict(e) for e in plate.entities]
    assert [dict(c) for c in back.constraints] == [dict(c) for c in plate.constraints]
    text = target.read_text(encoding="ascii").replace("\n 40\n0.25\n", "\n 40\n0.3\n", 1)
    target.write_text(text, encoding="ascii")
    ctx = Ctx(op="io.read")
    edited = dxf.read_dxf(target, ctx=ctx)
    assert edited.meta["restored"] == "none" and [w["code"] for w in ctx.warnings] == ["W_REF_UNSTABLE"]
    assert sidecar.read_record_file(target) is not None


def test_entity_bbox_is_exact_for_arcs() -> None:
    """An arc r 5 at the origin from 30 to 150 deg reaches y = 5 at 90 deg (not a chord vertex) and x = +-4.330."""
    box = dxf.entity_bbox([{"type": "arc", "c": [0, 0], "r": 5, "a0_deg": 30, "a1_deg": 150}])
    assert box == pytest.approx((-5 * math.cos(math.radians(30)), 2.5, 5 * math.cos(math.radians(30)), 5.0))


def test_info_dxf(tmp_path: Path) -> None:
    """io.info: version AC1015, unit mm, 5 entities on 1 layer."""
    target = tmp_path / "plate.dxf"
    dxf.write_dxf(_plate(), target, sidecar=False)
    assert dxf.info_dxf(target) == {"version": "AC1015", "units_declared": "mm", "entities": 5, "objects": 1}


# --- fixes after the reviews (fix-io) ----------------------------------------------------------------------------------


def _area(model: object) -> tuple[int, float]:
    from cad_for_ai.lib.formats import meshfmt

    stats = meshfmt.model_stats(model)
    return stats["faces"], stats["area_mm2"]


@pytest.mark.parametrize("use_ezdxf", [True, False])
def test_mirrored_2d_polyline(tmp_path: Path, use_ezdxf: bool) -> None:
    """A 2D POLYLINE in a mirrored OCS (extrusion 0,0,-1): OCS square 0..10 with a semicircle bulge (1) on the edge
    x = 10 lies at WCS x -15..0 (review rev-io-correct F3); the reference is ezdxf.path's WCS geometry flattened at
    0.001 mm. Area = 100 + pi 5^2 / 2 = 139.2699 either way."""
    from ezdxf import path as ezpath

    doc = ezdxf.new("R2000")
    msp = doc.modelspace()
    pts = [(0, 0, 0, 0, 0), (10, 0, 0, 0, 1.0), (10, 10, 0, 0, 0), (0, 10, 0, 0, 0)]
    poly = msp.add_polyline2d(
        [(x, y) for x, y, *_ in pts], format="xy", close=True, dxfattribs={"extrusion": (0, 0, -1)}
    )
    for v, (*_r, bulge) in zip(poly.vertices, pts):
        v.dxf.bulge = bulge
    target = tmp_path / "mirror.dxf"
    doc.saveas(target)
    ref = np.array([(p.x, p.y) for p in ezpath.make_path(poly).flattening(0.001)])
    parsed, _ = dxf.parse_dxf(target, use_ezdxf=use_ezdxf)
    x0, y0, x1, y1 = dxf.entity_bbox(e for ents in parsed.values() for e in ents)
    assert (x0, x1) == pytest.approx((ref[:, 0].min(), ref[:, 0].max()), abs=1e-3)
    assert (x0, y0, x1, y1) == pytest.approx((-15.0, 0.0, 0.0, 10.0), abs=1e-9)
    model = dxf.read_dxf(target, units="mm", ctx=Ctx(op="io.read"), use_ezdxf=use_ezdxf)
    assert _area(model) == (1, pytest.approx(100.0 + math.pi * 12.5, rel=1e-9))


@pytest.mark.parametrize("use_ezdxf", [True, False])
def test_zero_length_bulged_segment_is_skipped(tmp_path: Path, use_ezdxf: bool) -> None:
    """An LWPOLYLINE with a repeated vertex that carries a bulge (0,0) (10,0 b0.5) (10,0) (10,10) (0,10) closed reads
    without a division by zero (review rev-io-correct F4): the zero-length segment is skipped, area = 10 x 10."""
    doc = ezdxf.new("R2000")
    doc.modelspace().add_lwpolyline([(0, 0, 0), (10, 0, 0.5), (10, 0, 0), (10, 10, 0), (0, 10, 0)], "xyb", close=True)
    target = tmp_path / "dup.dxf"
    doc.saveas(target)
    model = dxf.read_dxf(target, units="mm", ctx=Ctx(op="io.read"), use_ezdxf=use_ezdxf)
    assert _area(model) == (1, pytest.approx(100.0, rel=1e-12))


@pytest.mark.parametrize("use_ezdxf", [True, False])
def test_dxf_without_header_is_unitless(tmp_path: Path, use_ezdxf: bool) -> None:
    """A DXF with only an ENTITIES section (one CIRCLE r 5) declares no unit: mm with W_UNITS_ASSUMED, area
    pi 5^2 = 78.5398 (review rev-io-use F9: ezdxf's default header says metres, 1000x too large)."""
    target = tmp_path / "nohdr.dxf"
    target.write_text("0\nSECTION\n2\nENTITIES\n0\nCIRCLE\n8\n0\n10\n0\n20\n0\n40\n5\n0\nENDSEC\n0\nEOF\n")
    ctx = Ctx(op="io.read")
    model = dxf.read_dxf(target, ctx=ctx, use_ezdxf=use_ezdxf)
    assert _area(model) == (1, pytest.approx(25 * math.pi, rel=1e-12))
    assert model.meta["units_source"] == "assumed" and [w["code"] for w in ctx.warnings] == ["W_UNITS_ASSUMED"]
    assert dxf.info_dxf(target)["units_declared"] is None


def test_every_insunits_code_has_its_unit(tmp_path: Path) -> None:
    """$INSUNITS 14 (decimetres): a 1 x 1 square is 100 x 100 mm, area 10000 mm2, scale 100 (review rev-io-correct
    F10); 9 (mils): 0.0254 mm per unit; 10 (yards): 914.4."""
    for code, unit, scale in ((14, "dm", 100.0), (9, "mil", 0.0254), (10, "yd", 914.4)):
        doc = ezdxf.new("R2000")
        doc.header["$INSUNITS"] = code
        doc.modelspace().add_lwpolyline([(0, 0), (1, 0), (1, 1), (0, 1)], close=True)
        target = tmp_path / f"u{code}.dxf"
        doc.saveas(target)
        ctx = Ctx(op="io.read")
        model = dxf.read_dxf(target, ctx=ctx)
        assert model.meta["units_source"] == "dxf_insunits" and model.meta["scale_applied"] == scale
        assert _area(model)[1] == pytest.approx(scale**2, rel=1e-12) and not ctx.warnings
        assert dxf.info_dxf(target)["units_declared"] == unit


def test_units_override_does_not_restore_the_record(tmp_path: Path) -> None:
    """A 1 x 1 in square written with units=in reads back 25.4^2 = 645.16 mm2 from its record; with units=mm the
    file's numbers are taken as mm (area 1 mm2, the record's mm model is not used: review rev-io-correct F15), with
    W_UNITS_ASSUMED for the override and no W_REF_UNSTABLE (the file did not change)."""
    sq = SketchModel(entities=[{"id": "e0", "type": "polyline", "pts": [[0, 0], [25.4, 0], [25.4, 25.4], [0, 25.4]],
                                "closed": True}])  # fmt: skip
    target = tmp_path / "sq.dxf"
    dxf.write_dxf(sq, target, units="in", ctx=Ctx(op="io.write"))
    back = dxf.read_dxf(target, ctx=Ctx(op="io.read"))
    assert back.meta["restored"] == "sidecar" and _area(back)[1] == pytest.approx(645.16, rel=1e-12)
    ctx = Ctx(op="io.read")
    over = dxf.read_dxf(target, units="mm", ctx=ctx)
    assert over.meta["restored"] == "none" and _area(over)[1] == pytest.approx(1.0, rel=1e-12)
    assert [w["code"] for w in ctx.warnings] == ["W_UNITS_ASSUMED"]


def test_holes_on_another_layer_are_holes(tmp_path: Path) -> None:
    """A plate 100 x 50 on layer OUTER with four r 2.5 circles on layer INNER (ezdxf, an independent writer): the
    flat's area nests all layers, 5000 - 4 pi 2.5^2 = 4921.4602 mm2, one profile (review rev-io-correct F25); a DIM
    layer stays out."""
    doc = ezdxf.new("R2000")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (100, 0), (100, 50), (0, 50)], close=True, dxfattribs={"layer": "OUTER"})
    for x, y in ((10, 10), (90, 10), (90, 40), (10, 40)):
        msp.add_circle((x, y), 2.5, dxfattribs={"layer": "INNER"})
    msp.add_circle((50, 25), 1.0, dxfattribs={"layer": "DIM"})
    target = tmp_path / "layers.dxf"
    doc.saveas(target)
    model = dxf.read_dxf(target, ctx=Ctx(op="io.read"))
    assert model.kind == "flat"
    assert _area(model) == (1, pytest.approx(5000.0 - 4 * math.pi * 2.5**2, rel=1e-12))


def test_2d_bbox_is_exact_for_arcs() -> None:
    """The bbox io.read reports for a sketch is exact at arc extremes (review rev-io-correct F5): a circle r 5 at the
    origin spans -5..5 in x and y (the core's polyline bbox gives -4.990 in y)."""
    from cad_for_ai.lib.formats import meshfmt

    stats = meshfmt.model_stats(SketchModel(entities=[{"id": "e0", "type": "circle", "c": [0, 0], "r": 5}]))
    assert stats["bbox_min_mm"] == pytest.approx([-5.0, -5.0, 0.0], abs=1e-12)
    assert stats["bbox_max_mm"] == pytest.approx([5.0, 5.0, 0.0], abs=1e-12)
