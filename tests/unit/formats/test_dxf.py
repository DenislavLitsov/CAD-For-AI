"""Unit tests of lib/formats/dxf.py: the in-house R2000 writer, both readers (ezdxf and the in-house subset), bulges,
mirrored object coordinate systems, units and the 2D records."""

from __future__ import annotations

import math
from pathlib import Path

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
