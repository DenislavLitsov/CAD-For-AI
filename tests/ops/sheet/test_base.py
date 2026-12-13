"""Acceptance of sheet.base (section 8.4): the 40 x 20 t2 blank (area, metal volume, names of the face and of the
free edges), sheet-profile defaults under explicit overrides, and the missing thickness."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.ops.sheet import base as _base  # noqa: F401 - registers sheet.base
from cad_for_ai.testing import approx, call, profile

pytestmark = pytest.mark.brep

REL = 1e-6  # declared accuracy of sheet ops (BRepGProp on exact geometry)
RECT = "fixture:part_rect:w_mm=40,h_mm=20"


def test_t2_on_a_40_by_20_face() -> None:
    """A 40 x 20 face, t 2: area_mm2 = 40 x 20 = 800, volume_mm3 = 800 x 2 = 1600 (metal = area x thickness). The
    face is base.face and the four free edges are base.edge[s|e|n|w] (the part_rect keys); without a sheet profile
    the bend radius defaults to the thickness (2) and the K-factor to 0.5. A thicker sheet (t 3, V 2400) keeps every
    name."""
    res = call("sheet.base", profile=RECT, thickness_mm=2, feature="base")
    model = res.models["out"]
    assert res.data["area_mm2"] == approx(800.0, rel=REL)
    assert res.data["volume_mm3"] == approx(1600.0, rel=REL)
    assert res.data["thickness_mm"] == 2.0
    assert model.names.names() == ["base.face"]
    edges = sorted(n for n in model.edge_name_list() if n.startswith("base.edge["))
    assert edges == ["base.edge[e]", "base.edge[n]", "base.edge[s]", "base.edge[w]"]
    assert (model.sheet.thickness_mm, model.sheet.bend_radius_mm, model.sheet.k_factor) == (2.0, 2.0, 0.5)
    thicker = call("sheet.base", profile=RECT, thickness_mm=3, feature="base")
    assert thicker.data["volume_mm3"] == approx(2400.0, rel=REL)
    assert thicker.models["out"].names.names() == model.names.names()
    assert sorted(thicker.models["out"].edge_name_list()) == sorted(model.edge_name_list())


def test_holes_stay_holes() -> None:
    """A 40 x 20 rectangle with a circle r 4 inside: area = 800 - 16 pi = 749.734, V = area x 1 (t 1)."""
    ents = [
        {"id": "e0", "type": "line", "p0": [-20, -10], "p1": [20, -10], "key": "s"},
        {"id": "e1", "type": "line", "p0": [20, -10], "p1": [20, 10], "key": "e"},
        {"id": "e2", "type": "line", "p0": [20, 10], "p1": [-20, 10], "key": "n"},
        {"id": "e3", "type": "line", "p0": [-20, 10], "p1": [-20, -10], "key": "w"},
        {"id": "e4", "type": "circle", "c": [5, 0], "r": 4, "key": "hole"},
    ]
    res = call("sheet.base", profile=SketchModel(entities=ents), thickness_mm=1, feature="base")
    assert res.data["area_mm2"] == approx(800.0 - 16.0 * math.pi, rel=REL)
    assert res.data["volume_mm3"] == approx(800.0 - 16.0 * math.pi, rel=REL)
    assert "base.edge[hole]" in res.models["out"].edge_name_list()


def test_profile_defaults_and_explicit_overrides() -> None:
    """A sheet profile t 3, r 4.5, K 0.4 gives thickness 3 (V = 800 x 3 = 2400) and its radius and K-factor;
    explicit thickness_mm 1 and k_factor 0.3 override it (V = 800 x 1 = 800) while the radius stays the profile's."""
    with profile("sheet", "test_t3", {"thickness_mm": 3.0, "bend_radius_mm": 4.5, "k_factor": 0.4}) as sheet:
        res = call("sheet.base", profile=RECT, sheet=sheet, feature="base")
        assert res.data["thickness_mm"] == 3.0
        assert res.data["volume_mm3"] == approx(2400.0, rel=REL)
        params = res.models["out"].sheet
        assert (params.thickness_mm, params.bend_radius_mm, params.k_factor) == (3.0, 4.5, 0.4)
        over = call("sheet.base", profile=RECT, sheet=sheet, thickness_mm=1, k_factor=0.3, feature="base")
    assert over.data["thickness_mm"] == 1.0
    assert over.data["volume_mm3"] == approx(800.0, rel=REL)
    params = over.models["out"].sheet
    assert (params.thickness_mm, params.bend_radius_mm, params.k_factor) == (1.0, 4.5, 0.3)


def test_no_thickness_is_a_missing_param() -> None:
    """Neither thickness_mm nor sheet: E_PARAM_MISSING on thickness_mm with a fix naming both (8.4) and the real
    command that lists sheet profiles (cadforai profile ls sheet, 5.1)."""
    with pytest.raises(CadError) as info:
        call("sheet.base", profile=RECT, feature="base")
    assert info.value.code == "E_PARAM_MISSING"
    assert info.value.param == "thickness_mm"
    assert "sheet" in info.value.fix and "cadforai profile ls sheet" in info.value.fix
