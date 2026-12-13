"""Acceptance of sheet.unfold (section 8.4): the two L brackets of the acceptance list, the flat's layers and bend
table, and plain solids.

A 90 deg L with outside legs a and b, thickness t, inside radius r and K-factor K develops to L = a + b - BD, with
the bend allowance BA = pi/2 (r + K t) (the neutral arc) and the bend deduction BD = 2 (r + t) - BA (two outside
setbacks r + t minus BA). flat_size_mm is the blank's [x, y] extent as it lies (lower-left corner at the origin),
so the tests compare the sorted pair."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.sheet import unfold as _unfold  # noqa: F401 - registers sheet.unfold
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep

REL = 1e-6


def l_flat(t: float, r: float, k: float, a: float, b: float) -> tuple[float, float, float]:
    """(BA, BD, L) of a 90 deg L."""
    ba = math.pi / 2 * (r + k * t)
    bd = 2 * (r + t) - ba
    return ba, bd, a + b - bd


def test_l_bracket_t2_r2_k05_20_30() -> None:
    """t 2, r 2, K 0.5, legs 20/30, width 10: BA = pi/2 x 3 = 4.71239, BD = 8 - BA = 3.28761, L = 50 - BD = 46.7124;
    area = L x 10 = 467.124; one bend row: 90 deg, r 2, BA, BD, folding up."""
    ba, bd, length = l_flat(2, 2, 0.5, 20, 30)
    assert (ba, bd, length) == (approx(4.71239, abs=1e-5), approx(3.28761, abs=1e-5), approx(46.7124, abs=1e-4))
    res = call("sheet.unfold", model="fixture:part_sheet_l")
    assert sorted(res.data["flat_size_mm"]) == [approx(10.0, rel=REL), approx(length, rel=REL)]
    assert res.data["area_mm2"] == approx(10.0 * length, rel=REL)
    table = res.data["bends"]
    assert table["cols"] == ["ref", "angle_deg", "radius_mm", "allowance_mm", "deduction_mm", "up"]
    assert len(table["rows"]) == 1
    ref, angle, radius, allowance, deduction, up = table["rows"][0]
    assert ref == "fl.bend[base.edge[e]]"
    assert angle == approx(90.0, rel=REL)
    assert radius == approx(2.0, rel=REL)
    assert allowance == approx(ba, rel=REL)
    assert deduction == approx(bd, rel=REL)
    assert up is True


def test_l_bracket_t1_r1_k044_20_20() -> None:
    """t 1, r 1, K 0.44, legs 20/20: BA = pi/2 x 1.44 = 2.26195, BD = 4 - BA = 1.73805, L = 40 - BD = 38.262."""
    _ba, _bd, length = l_flat(1, 1, 0.44, 20, 20)
    assert length == approx(38.262, abs=1e-3)
    res = call("sheet.unfold", model="fixture:part_sheet_l:t_mm=1,r_mm=1,k=0.44,a_mm=20,b_mm=20")
    assert sorted(res.data["flat_size_mm"]) == [approx(10.0, rel=REL), approx(length, rel=REL)]
    assert res.data["area_mm2"] == approx(10.0 * length, rel=REL)


def test_flat_layers_and_bend_table() -> None:
    """The flat of part_sheet_l: CUT holds the rectangle's 4 lines, BEND_UP the one bend line, BEND_DOWN nothing;
    the bend line runs across the 10 mm width through the middle of the bend strip, which starts a - (r + t) = 16
    from the base end: it splits the 46.7124 length into 16 + BA/2 = 18.3562 and 26 + BA/2 = 28.3562."""
    ba, _bd, length = l_flat(2, 2, 0.5, 20, 30)
    res = call("sheet.unfold", model="fixture:part_sheet_l")
    flat = res.models["out"]
    assert flat.kind == "flat"
    assert len(flat.layers["CUT"]) == 4
    assert len(flat.layers["BEND_UP"]) == 1
    assert len(flat.layers["BEND_DOWN"]) == 0
    line = flat.layers["BEND_UP"][0]
    p0, p1 = (tuple(map(float, line[k])) for k in ("p0", "p1"))
    along = 0 if res.data["flat_size_mm"][0] > res.data["flat_size_mm"][1] else 1
    assert p0[along] == approx(p1[along], abs=1e-6)
    assert abs(p1[1 - along] - p0[1 - along]) == approx(10.0, rel=REL)
    assert sorted([p0[along], length - p0[along]]) == [approx(16 + ba / 2, rel=REL), approx(26 + ba / 2, rel=REL)]
    assert flat.regions("CUT").area == approx(10.0 * length, rel=1e-6)


def test_plain_solid_needs_from_solid() -> None:
    """A plain solid is not a sheet part: E_KERNEL_MISMATCH with retry {"op": "sheet.from_solid", "with": {"model":
    <the ref>}} (8.4, 2.3)."""
    with pytest.raises(CadError) as info:
        call("sheet.unfold", model="fixture:box:kernel=brep")
    assert info.value.code == "E_KERNEL_MISMATCH"
    assert info.value.retry == {"op": "sheet.from_solid", "with": {"model": "fixture:box:kernel=brep"}}
    assert "sheet.from_solid" in info.value.fix


def test_hems_have_no_deduction() -> None:
    """part_sheet_l with a flat hem on fl.edge[tip]: the hem's row has angle 180 and deduction_mm null (a hem has no
    outside virtual sharp, so no setback; the old formula gave 6.5e16), its allowance stays angle x (r + K t); the
    90 deg bend keeps BD = 2 (r + t) - pi/2 (r + K t) = 3.28761."""
    from cad_for_ai.ops.sheet import hem as _hem  # noqa: F401 - registers sheet.hem

    hemmed = call("sheet.hem", model="fixture:part_sheet_l", edge="fl.edge[tip]", kind="flat", width_mm=8)
    res = call("sheet.unfold", model=hemmed.models["out"])
    cols, rows = res.data["bends"]["cols"], res.data["bends"]["rows"]
    table = [dict(zip(cols, row)) for row in rows]
    hem = next(r for r in table if r["angle_deg"] > 179)
    assert hem["angle_deg"] == approx(180.0, rel=1e-9) and hem["deduction_mm"] is None
    assert hem["allowance_mm"] == approx(math.pi * (hem["radius_mm"] + 0.5 * 2.0), rel=REL)
    bend = next(r for r in table if r["angle_deg"] < 179)
    assert bend["deduction_mm"] == approx(2 * 4 - math.pi / 2 * 3, rel=REL)


def test_assumed_k_factor_is_an_estimate() -> None:
    """sheet.base with thickness_mm alone assumes K 0.5 and r = t: W_ESTIMATE, and sheet.unfold of a flange on it
    repeats it (the blank length depends on K); with k_factor and bend_radius_mm given neither warns."""
    from cad_for_ai.ops.sheet import base as _base  # noqa: F401 - registers sheet.base
    from cad_for_ai.ops.sheet import flange as _flange  # noqa: F401 - registers sheet.flange
    from cad_for_ai.testing import envelope

    for extra, warned in (({}, True), ({"k_factor": 0.5, "bend_radius_mm": 2}, False)):
        env = envelope("sheet.base", profile="fixture:part_rect:w_mm=20,h_mm=10", thickness_mm=2, **extra)
        assert any(w["code"] == "W_ESTIMATE" for w in env.get("warn") or []) is warned
        base = call("sheet.base", profile="fixture:part_rect:w_mm=20,h_mm=10", thickness_mm=2, feature="base", **extra)
        fl = call("sheet.flange", model=base.models["out"], edge="base.edge[e]", length_mm=30, feature="fl")
        env = envelope("sheet.unfold", model=fl.models["out"])
        assert any(w["code"] == "W_ESTIMATE" for w in env.get("warn") or []) is warned
