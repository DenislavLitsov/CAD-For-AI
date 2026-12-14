"""Sheet allowances and minimum dimensions on actual B-rep reference shells."""

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call

pytestmark = pytest.mark.brep


def test_bracket() -> None:
    result = call("check.sheet", model="fixture:part_sheet_l")
    assert result.verdict == "pass"
    data = result.data
    assert data["bends"] == 1 and data["thickness_mm"] == 2
    assert data["min_bend_radius_mm"] == pytest.approx(2)
    assert data["min_flange_mm"] == pytest.approx(16)
    assert data["missing_reliefs"] == 0 and data["min_hole_to_edge_mm"] is None
    small = call("check.sheet", model="fixture:part_sheet_l:t_mm=1,r_mm=0.5")
    assert small.verdict == "fail"
    assert small.findings[0].code == "SHEET_BEND_RADIUS"
    assert small.findings[0].ref == "fl.bend[base.edge[e]]"
    short = call("check.sheet", model="fixture:part_sheet_l:b_mm=9")
    assert short.verdict == "fail" and short.findings[0].code == "SHEET_SHORT_FLANGE"


def test_plain_solid() -> None:
    model = "fixture:box:kernel=brep"
    with pytest.raises(CadError) as err:
        call("check.sheet", model=model)
    assert err.value.code == "E_KERNEL_MISMATCH"
    assert err.value.retry == {"op": "sheet.from_solid", "with": {"model": model}}


def test_hole_to_bend() -> None:
    from cad_for_ai.kernel.sketch import SketchModel
    from cad_for_ai.lib.part.features import rect_sketch

    rectangle = rect_sketch(40, 20)
    opening = SketchModel(
        entities=[*rectangle.entities, {"id": "e4", "type": "circle", "c": [16, 0], "r": 1, "key": "hole"}]
    )
    plate = call("sheet.base", profile=opening, sheet="sheet:steel_1mm", feature="base").models["out"]
    bent = call("sheet.flange", model=plate, edge="base.edge[e]", length_mm=20, position="material_outside").models[
        "out"
    ]
    result = call("check.sheet", model=bent)
    assert result.verdict == "fail"
    assert result.data["min_hole_d_mm"] == pytest.approx(2)
    assert result.data["min_hole_to_bend_mm"] == pytest.approx(1)
    assert result.data["min_hole_to_edge_mm"] == pytest.approx(9)
    assert result.findings[0].code == "SHEET_HOLE_BEND"
    assert result.findings[0].limit == 3.5
    assert call("check.rules", model=bent, pack="sheet.basic").verdict == "fail"


@pytest.mark.parametrize("surface", ["inside", "mid", "outside"])
def test_surface_independent(surface: str) -> None:
    base = call(
        "sheet.base",
        profile="fixture:part_rect:w_mm=40,h_mm=20",
        surface=surface,
        thickness_mm=1,
        bend_radius_mm=1,
        feature="base",
    ).models["out"]
    for angle in (90, -90):
        bent = call("sheet.flange", model=base, edge="base.edge[e]", length_mm=20, angle_deg=angle).models["out"]
        report = call("check.sheet", model=bent, sheet="sheet:steel_1mm")
        assert report.data["min_bend_radius_mm"] == pytest.approx(1)
        assert report.verdict == "pass"
        assert call("check.sheet", model=bent, sheet="sheet:steel_2mm").verdict == "fail"


def test_hole_to_free_edge() -> None:
    from cad_for_ai.kernel.sketch import SketchModel
    from cad_for_ai.lib.part.features import rect_sketch

    prof = SketchModel(entities=[*rect_sketch(40, 20).entities, {"id": "e4", "type": "circle", "c": [0, 9], "r": 0.4}])
    flat = call("sheet.base", profile=prof, thickness_mm=1).models["out"]
    result = call("check.sheet", model=flat)
    assert result.data["min_hole_to_edge_mm"] == pytest.approx(0.6)
    assert result.data["min_hole_to_bend_mm"] is None
    assert {f.code for f in result.findings} == {"SHEET_HOLE_EDGE", "SHEET_SMALL_HOLE"}
