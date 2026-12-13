"""Unit tests of lib/sheet (ops.py, flatten.py): bend allowance and deduction, sheet parameters, the sheet-model
guard, the L-bracket closed form, and the selection of stored free-edge names (core issue impl-part/C1)."""

from __future__ import annotations

import math
from types import SimpleNamespace

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.sheet import flatten
from cad_for_ai.lib.sheet import ops as sheet_ops
from cad_for_ai.testing import approx, fixture_model


@pytest.mark.parametrize("angle", [30.0, 90.0, 120.0, -90.0])
def test_allowance_and_deduction_closed_forms(angle: float) -> None:
    """BA = |angle| (rad) x (r + K t) (the neutral arc); BD = 2 (r + t) tan(|angle| / 2) - BA (two outside setbacks
    minus BA). t 2, r 3, K 0.4: at 90 deg BA = pi/2 x 3.8 = 5.96903, BD = 10 - BA = 4.03097."""
    t, r, k = 2.0, 3.0, 0.4
    a = math.radians(abs(angle))
    assert flatten.allowance(angle, r, t, k) == approx(a * (r + k * t))
    assert flatten.deduction(angle, r, t, k) == approx(2 * (r + t) * math.tan(a / 2) - a * (r + k * t))
    if abs(angle) == 90.0:
        assert flatten.allowance(angle, r, t, k) == approx(5.969026, abs=1e-6)
        assert flatten.deduction(angle, r, t, k) == approx(4.030974, abs=1e-6)


def test_l_flat_length_is_legs_minus_the_deduction() -> None:
    """a + b - BD with BD = 2 (r + t) - pi/2 (r + K t): t 2 r 2 K 0.5 20/30 -> 46.71239; t 1 r 1 K 0.44 20/20 ->
    38.26195 (the 8.4 acceptance values)."""
    assert sheet_ops.l_flat_length(2, 2, 0.5, 20, 30) == approx(50 - (8 - math.pi / 2 * 3))
    assert sheet_ops.l_flat_length(2, 2, 0.5, 20, 30) == approx(46.71239, abs=1e-5)
    assert sheet_ops.l_flat_length(1, 1, 0.44, 20, 20) == approx(38.26195, abs=1e-5)


def test_sheet_params_explicit_values_beat_the_profile() -> None:
    """Explicit thickness, radius and K-factor win over the profile; the radius defaults to the thickness and K to
    0.5 without either, and those two are reported as assumed; no thickness at all is E_PARAM_MISSING on
    thickness_mm."""
    prof = SimpleNamespace(data={"thickness_mm": 3.0, "bend_radius_mm": 4.0, "k_factor": 0.33})
    p, assumed = sheet_ops.sheet_params(prof, thickness=None, bend_radius=None, k_factor=None, surface="inside")
    assert (p.thickness_mm, p.bend_radius_mm, p.k_factor, p.surface) == (3.0, 4.0, 0.33, "inside")
    assert assumed == []
    p, assumed = sheet_ops.sheet_params(prof, thickness=1.5, bend_radius=None, k_factor=0.45, surface="outside")
    assert (p.thickness_mm, p.bend_radius_mm, p.k_factor, p.surface) == (1.5, 4.0, 0.45, "outside")
    p, assumed = sheet_ops.sheet_params(None, thickness=1.2, bend_radius=None, k_factor=None, surface="mid")
    assert (p.thickness_mm, p.bend_radius_mm, p.k_factor) == (1.2, 1.2, 0.5)
    assert assumed == ["bend_radius_mm", "k_factor"]
    with pytest.raises(CadError) as info:
        sheet_ops.sheet_params(None, thickness=None, bend_radius=None, k_factor=None, surface="inside")
    assert info.value.code == "E_PARAM_MISSING" and info.value.param == "thickness_mm"


def test_require_sheet_points_at_from_solid() -> None:
    """A non-sheet model raises E_KERNEL_MISMATCH: retry {"op": "sheet.from_solid", "with": {"model": ref}} for a
    string ref, {"op": "sheet.from_solid"} for an in-memory model; a sheet model passes through unchanged."""
    solid = SimpleNamespace(kind="brep", sheet=None)
    with pytest.raises(CadError) as info:
        sheet_ops.require_sheet(solid, "bracket@v2", "sheet.unfold")
    assert info.value.code == "E_KERNEL_MISMATCH"
    assert info.value.retry == {"op": "sheet.from_solid", "with": {"model": "bracket@v2"}}
    with pytest.raises(CadError) as info:
        sheet_ops.require_sheet(SimpleNamespace(kind="mesh"), solid, "sheet.flange")
    assert info.value.retry == {"op": "sheet.from_solid"}
    assert "mesh" in info.value.msg
    sheet = SimpleNamespace(kind="brep", sheet=object())
    assert sheet_ops.require_sheet(sheet, "x", "sheet.hem") is sheet


@pytest.mark.brep
def test_part_selection_resolves_stored_free_edge_names() -> None:
    """lib/part/features.free_edges_named (the WP-part workaround of C1) finds the stored free-edge names of
    part_sheet_l: fl.edge[tip] is one edge, base.edge[s]+base.edge[n] two; a face name finds nothing (None)."""
    from cad_for_ai.lib.part import features

    model, _exact = fixture_model("part_sheet_l")
    names = model.edge_name_list()
    tip = features.free_edges_named(model, "fl.edge[tip]")
    assert tip is not None and len(tip) == 1 and names[tip[0]] == "fl.edge[tip]"
    two = features.free_edges_named(model, "base.edge[s]+base.edge[n]")
    assert two is not None and sorted(names[i] for i in two) == ["base.edge[n]", "base.edge[s]"]
    assert features.free_edges_named(model, "base.face") is None


@pytest.mark.brep
@pytest.mark.xfail(strict=True, reason="core issue impl-part/C1")
def test_core_select_finds_stored_free_edge_names() -> None:
    """Section 2.6 names the free edges of sheet models (fl.edge[tip]) and 4.9 lets output refs be pasted back:
    kernel.select must find the stored edge name (one edge)."""
    from cad_for_ai.kernel.select import select

    model, _exact = fixture_model("part_sheet_l")
    sel = select(model, "fl.edge[tip]")
    assert sel.kind == "edge"
    assert len(sel.ids) == 1
