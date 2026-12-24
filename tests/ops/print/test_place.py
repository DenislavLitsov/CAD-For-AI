"""Acceptance tests of print.place (section 8.6)."""

from __future__ import annotations

import math

import numpy as np

from cad_for_ai.testing import approx, call, envelope, profile


def test_bar_fits_only_turned() -> None:
    """A 300 x 40 x 10 bar on a 250 x 250 bed (printer profile with bed_mm [250, 250, 250]): at 0 deg the extents
    300 x 40 do not fit (fits_bed false, check fails, FDM_BED_FIT fixes rotate_deg to 42, the smallest 1 deg turn
    with 300 cos t + 40 sin t <= 250; centred on 125, it overshoots each end by (300 - 250) / 2 = 25, which the
    summary states with the size); at 45 deg both extents are (300 + 40) / sqrt(2) = 240.416 <= 250: it fits."""
    with profile("printer", "bed250", {"inherits": "fdm_generic_0.4", "bed_mm": [250, 250, 250]}) as printer:
        flat = call("print.place", model="fixture:box:x_mm=300,y_mm=40,z_mm=10", printer=printer)
        turned = call("print.place", model="fixture:box:x_mm=300,y_mm=40,z_mm=10", printer=printer, rotate_deg=45)
    assert flat.data["fits_bed"] is False and flat.checks[0].status == "fail"
    (finding,) = flat.findings
    assert finding.code == "FDM_BED_FIT" and finding.fix == {"param": "rotate_deg", "value": 42.0}
    assert flat.summary.startswith("FAIL 300.0 x 40.0 x 10.0 mm overshoots the 250 x 250 x 250 bed by 25.0 mm")
    assert turned.data["fits_bed"] is True and turned.checks[0].status == "pass"
    half = 340.0 / math.sqrt(2.0) / 2.0
    assert turned.data["bbox_max_mm"][0] - turned.data["bbox_min_mm"][0] == approx(2 * half)
    assert turned.data["bbox_min_mm"] == approx([125.0 - half, 125.0 - half, 0.0])


def test_transform_centres_on_bed() -> None:
    """fixture:box 40 x 20 x 10 (x -20..20, y -10..10 or any frame) turned 90 deg on the generic 220 x 220 bed: the
    turned footprint 20 x 40 is centred on (110, 110), so the box spans x 100..120, y 90..130, z 0..10; the plate
    transform is the turn followed by the move, and models.out is the placed mesh (same box)."""
    res = call("print.place", model="fixture:box:x_mm=40,y_mm=20,z_mm=10", rotate_deg=90)
    assert res.data["bbox_min_mm"] == approx([100.0, 90.0, 0.0]) and res.data["bbox_max_mm"] == approx(
        [120.0, 130.0, 10.0]
    )
    assert (
        res.summary == "PASS fits the 220 x 220 x 250 bed at rotate 90 deg: x 100.0..120.0, y 90.0..130.0, z 0..10.0 mm"
    )
    m = np.asarray(res.data["plate_transform"])
    assert m[:3, :3] == approx(np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]), abs=1e-12)
    lo, hi = res.models["out"].bbox()
    assert lo == approx((100.0, 90.0, 0.0)) and hi == approx((120.0, 130.0, 10.0))
    at = call("print.place", model="fixture:cube", at_mm=[20, 30])
    lo, hi = at.models["out"].bbox()
    assert ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2) == (approx(20.0), approx(30.0))


def test_off_bed_and_too_tall() -> None:
    """Negative controls: at_mm (5, 110) pushes a 40 mm box 15 mm past the bed edge (x from -15): fails with the fix
    at_mm = bed centre [110, 110]; a 300 mm tall box on the 250 mm build height fails with overshoot 50 mm and no fix;
    the repaired calls (at the centre; the 200 mm box) pass."""
    off = call("print.place", model="fixture:box:x_mm=40,y_mm=20,z_mm=10", at_mm=[5, 110])
    assert off.data["fits_bed"] is False and off.findings[0].fix == {"param": "at_mm", "value": [110.0, 110.0]}
    assert off.findings[0].size == approx(15.0)
    ok = call("print.place", model="fixture:box:x_mm=40,y_mm=20,z_mm=10", at_mm=[110, 110])
    assert ok.data["fits_bed"] is True and not ok.findings
    tall = envelope("print.place", model="fixture:box:x_mm=20,y_mm=20,z_mm=300")
    assert tall["verdict"] == "fail" and tall["findings"]["top"][0]["size"] == approx(50.0)
    assert "fix" not in tall["findings"]["top"][0]
    assert call("print.place", model="fixture:box:x_mm=20,y_mm=20,z_mm=200").data["fits_bed"] is True


def test_the_printed_transform_can_be_passed_on() -> None:
    """The plate transform of the reply goes into gcode.read, which refuses a matrix that scales. A turn of 37 deg with
    four digits did: cos 37 deg = 0.79863551."""
    from cad_for_ai.lib.gcode import synth

    box = "fixture:box:x_mm=40,y_mm=20,z_mm=10"
    matrix = envelope("print.place", model=box, rotate_deg=37, at_mm=[101.23456, 98.7])["data"]["plate_transform"]
    turn = math.radians(37)
    assert np.asarray(matrix)[:2, :2] == approx(
        np.array([[math.cos(turn), -math.sin(turn)], [math.sin(turn), math.cos(turn)]]), rel=1e-9
    )
    assert matrix[0][3] == 101.23456 and matrix[0][2] == 0
    read = envelope("gcode.read", content=synth.box_print(10, 10, 0.4), plate_transform=matrix)
    assert read["ok"], read["error"]
