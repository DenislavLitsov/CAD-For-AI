"""Integration (run after merge): drawings of the sketch package through WP-io's DXF writer and reader and WP-measure-b's
2D deviation (ARCHITECTURE.md 8.3 "Round trips": DXF re-import of a draw.section gives Hausdorff 0)."""

from __future__ import annotations

import math

import pytest

pytestmark = pytest.mark.integration


def test_section_dxf_roundtrip(ws: object) -> None:
    """draw.section of fixture:plate_holes at mid-thickness, written as DXF (R2000, $INSUNITS 4) and read back as a
    flat: the outlines coincide (Hausdorff 0 within the writer's number format, 1e-6 mm) and overlap fully."""
    from cad_for_ai.api import call

    sec = call("draw.section", model="fixture:plate_holes", plane="plane:z=2.5")
    assert sec.ok, sec.error
    wrote = call("io.write", model=sec.models["out"], path="out/section.dxf")
    assert wrote.ok, wrote.error
    back = call("io.read", path=wrote.files["out"], as_kind="flat")
    assert back.ok, back.error
    dev = call("measure.deviation", a=sec.models["out"], b=back.models["out"])
    assert dev.ok, dev.error
    data = dev.unwrap().data
    assert data["hausdorff_mm"] <= 1e-6
    assert data["overlap_ratio"] == pytest.approx(1.0, abs=1e-9)


def test_kerf_dxf_keeps_arcs(ws: object) -> None:
    """The kerf-compensated 50 mm square (true corner arcs of r 0.1) survives DXF: re-read, sketch.info on the flat
    gives the same 2520.031 mm2 (arcs exported as ARC entities, not polylines)."""
    from cad_for_ai.api import call

    kerf = call("draw.kerf", target="fixture:flat_square", kerf_mm=0.2)
    assert kerf.ok, kerf.error
    wrote = call("io.write", model=kerf.models["out"], path="out/square.dxf")
    back = call("io.read", path=wrote.files["out"], as_kind="flat")
    info = call("sketch.info", sketch=back.models["out"])
    assert info.ok, info.error
    a, k = 50.0, 0.2
    assert info.unwrap().data["area_mm2"] == pytest.approx(a * a + 2 * a * k + math.pi * k * k / 4, abs=1e-6)
