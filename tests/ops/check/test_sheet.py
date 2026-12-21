"""Sheet allowances and minimum dimensions on actual B-rep reference shells."""

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, profile

pytestmark = pytest.mark.brep


def test_shop_allowance_matches_two_flat_patterns():
    model = "fixture:part_sheet_l:k=0.5"
    shop = "fixture:part_sheet_l:k=0.325"
    trial = call("check.sheet", model=model, sheet="sheet:steel_2mm", allowance_tolerance_mm=0.3)
    lengths = [max(call("sheet.unfold", model=part).data["flat_size_mm"]) for part in (model, shop)]
    row = trial.data["bend_allowances"]["rows"][0]
    assert row[1:3] == pytest.approx([90, 2])
    assert row[-1] == pytest.approx(lengths[1] - lengths[0], abs=1e-6)
    assert trial.data["max_allowance_change_mm"] == pytest.approx(math.pi * 0.175)
    assert trial.verdict == "fail" and any(f.code == "SHEET_ALLOWANCE" and f.ref == row[0] for f in trial.findings)
    ok = call("check.sheet", model=model, sheet="sheet:steel_2mm", shop_k_factor=0.5, allowance_tolerance_mm=0)
    assert ok.verdict == "pass" and ok.data["max_allowance_change_mm"] == 0
    assert ok.data["profile_k_factor"] == pytest.approx(0.325)
    with pytest.raises(CadError) as err:
        call("check.sheet", model=model, allowance_tolerance_mm=0.1)
    assert err.value.code == "E_PARAM_MISSING"


@pytest.mark.parametrize("angle", [-60, 45, 90, 120])
def test_neutral_axis_change_is_per_bend_and_independent_of_direction(angle):
    base = call(
        "sheet.base", profile="fixture:part_rect:w_mm=60,h_mm=30", thickness_mm=1, bend_radius_mm=1, feature="plate"
    ).models["out"]
    bent = call("sheet.flange", model=base, edge="plate.edge[e]", length_mm=25, angle_deg=angle).models["out"]
    result = call("check.sheet", model=bent, shop_k_factor=0.25)
    row = result.data["bend_allowances"]["rows"][0]
    assert row[1] == pytest.approx(abs(angle))
    assert row[-1] == pytest.approx(math.radians(abs(angle)) * (0.25 - result.data["model_k_factor"]))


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


def test_split_circle_and_slot_are_distinguished():
    from build123d import Edge, Wire

    from cad_for_ai.lib.rules2d.sheet_rules import round_hole

    arcs = [Edge.make_circle(3, start_angle=i, end_angle=i + 90) for i in range(0, 360, 90)]
    quartered = Wire(arcs)
    assert len(quartered.edges()) == 4
    diameter, point = round_hole(quartered)
    assert diameter == pytest.approx(6) and sum(x * x for x in point) == pytest.approx(9)
    assert round_hole(Wire(arcs[:2])) is None
    assert round_hole(Wire.make_rect(4, 8)) is None


def test_all_violating_openings_are_located():
    from cad_for_ai.kernel.sketch import SketchModel
    from cad_for_ai.lib.part.features import rect_sketch

    sketch = SketchModel(
        entities=[
            *rect_sketch(40, 20).entities,
            {"id": "e4", "type": "circle", "c": [-10, 9], "r": 0.4},
            {"id": "e5", "type": "circle", "c": [10, 9], "r": 0.3},
            {"id": "e6", "type": "circle", "c": [0, 0], "r": 1.5},
        ]
    )
    model = call("sheet.base", profile=sketch, thickness_mm=1).models["out"]
    result = call("check.sheet", model=model)
    assert result.verdict == "fail"
    small = [item for item in result.findings if item.code == "SHEET_SMALL_HOLE"]
    close = [item for item in result.findings if item.code == "SHEET_HOLE_EDGE"]
    assert len(small) == len(close) == 2
    assert sorted(f.value for f in small) == pytest.approx([0.6, 0.8])
    assert sorted(f.value for f in close) == pytest.approx([0.6, 0.7])
    assert {round(f.at[0]) for f in close} == {-10, 10}
    measured = result.data["measurements"]
    diameters = [r for r in measured["rows"] if r[0] == "min_hole_d_mm"]
    assert sorted(r[3] for r in diameters) == pytest.approx([-0.4, -0.2, 2])
    assert result.data["min_hole_d_mm"] == pytest.approx(0.6)
    assert result.data["tightest_margin_mm"] == min(row[3] for row in measured["rows"])
    assert result.data["tightest_rule"] == min(measured["rows"], key=lambda row: row[3])[0]


@pytest.mark.parametrize("required", [15.999, 16.0, 16.001])
def test_sheet_profile_at_flange_limit(required):
    with profile("sheet", "flange_limit", {"inherits": "steel_2mm", "min_flange_mm": required}) as sheet:
        result = call("check.sheet", model="fixture:part_sheet_l", sheet=sheet)
    assert result.data["sheet"] == sheet
    assert result.data["profile_k_factor"] == pytest.approx(0.325)
    assert 0 <= result.data["model_k_factor"] <= 1
    assert result.data["min_flange_mm"] == pytest.approx(16)
    assert result.verdict == ("pass" if required <= 16 else "fail")
    assert bool([f for f in result.findings if f.code == "SHEET_SHORT_FLANGE"]) == (required > 16)


def test_sheet_thickness_mismatch_has_its_own_finding():
    result = call("check.sheet", model="fixture:part_sheet_l", sheet="sheet:steel_1mm")
    finding = next(f for f in result.findings if f.code == "SHEET_THICKNESS")
    assert (finding.value, finding.limit, finding.size) == (2, 1, 1)
    with pytest.raises(CadError) as fault, profile("sheet", "zero", {"thickness_mm": 0}) as selected:
        call("check.sheet", model="fixture:part_sheet_l", sheet=selected)
    assert fault.value.code == "E_PROFILE_INVALID"


@pytest.mark.parametrize("factor", [-0.1, 1.01])
def test_invalid_neutral_axis_is_not_accepted(factor):
    with (
        profile("sheet", "bad_axis", {"thickness_mm": 2, "k_factor": factor}) as selected,
        pytest.raises(CadError) as fault,
    ):
        call("check.sheet", model="fixture:part_sheet_l", sheet=selected)
    assert fault.value.code == "E_PROFILE_INVALID" and fault.value.param == "sheet"
