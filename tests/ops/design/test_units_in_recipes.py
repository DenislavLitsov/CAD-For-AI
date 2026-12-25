"""Limits and formulas with units in recipes, searches, rule packs, requirements and regression cases.

Real operations with known answers: a bearing of 10 kN under 2 kN at 1000 rpm lives (10/2)^3 x 1e6 / 60000 = 2083.33 h;
a cantilever of 100 mm under 50 N has a moment of 5000 N*mm = 5 N*m; a cup with an inner radius of 29.2 mm holds pi x
29.2^2 x 18.4 / 1000 = 49.29 ml; a round bar of 6 mm has 28.27 mm2.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope, stub_op

LIFE = {"op": "calc.bearing_life", "with": {"c_n": 10000, "p_n": 2000, "speed_rpm": 1000}}
BEAM = {
    "op": "calc.beam",
    "with": {"case": "cantilever_end", "length_mm": 100, "load_n": 50, "e_mpa": 2000, "i_mm4": 1000, "c_mm": 5},
}
CUP = {"op": "gen.vessel", "with": {"mid_radius_mm": "30", "height_mm": 20, "wall_mm": 1.6, "floor_mm": 1.6}}
PRINT = {
    "op": "cost.fdm",
    "with": {
        "model": "fixture:cube",
        "printer": "printer:fdm_generic_0.4",
        "material": "material:pla",
        "price_money_per_kg": 25,
        "rate_money_per_h": 1,
        "mass_g": 100,
        "time_h": 5,
    },
}
FIT = {
    "op": "fit.check",
    "with": {
        "hole": "fixture:tube:id_mm=10::tube.inner",
        "shaft": "fixture:cylinder:r_mm=4.996::cylinder.wall",
        "nominal_mm": 10,
        "min_radial_gap_mm": 0.001,
    },
}
BAR = {"op": "calc.section", "with": {"shape": "circle", "dims": {"d_mm": 6}}}


@pytest.mark.parametrize(
    ("step", "limit", "holds"),
    [
        (LIFE, "l10_h >= 2000h", True),
        (LIFE, "l10_h <= 1000h", False),
        (LIFE, "l10_h >= 3000h", False),
        (LIFE, "l10_h >= 86d", True),
        (LIFE, "l10_h >= 87d", False),
        (PRINT, "time_h <= 3h", False),
        (PRINT, "time_h <= 180min", False),
        (PRINT, "time_h >= 4h", True),
        (CUP, "capacity_ml >= 20ml", True),
        (CUP, "capacity_ml <= 20ml", False),
        (CUP, "capacity_ml >= 0.05l", False),
        (FIT, "radial_margin_um >= 50um", False),
        (FIT, "radial_margin_um <= 50um", True),
        (BEAM, "max_moment_nmm <= 6000N*mm", True),
        (BEAM, "max_moment_nmm >= 6000N*mm", False),
        (BEAM, "max_moment_nmm <= 4N*m", False),
        (BAR, "area_mm2 >= pi * 5mm**2", False),
        (BAR, "area_mm2 >= pi * 5mm ** 2", False),
        (BAR, "area_mm2 >= pi * 3mm**2 - 0.001mm2", True),
        # shares of a limit
        (LIFE, "l10_h / 1000h >= 1.5", True),
        (LIFE, "l10_h / 100d <= 0.5", False),
        (LIFE, "3000h / l10_h <= 1.4", False),
        (CUP, "capacity_ml / 0.05l >= 0.95", True),
        (CUP, "capacity_ml / 0.05l >= 1", False),
        (PRINT, "time_h / 90min <= 1", False),
    ],
)
def test_limits_with_units_on_real_results(step: dict[str, Any], limit: str, holds: bool, ws: Any) -> None:
    result = envelope("design.run", steps={"x": {**step, "assert": [limit]}})
    assert result["ok"]
    failed = result["data"].get("failed", [])
    assert [f["assert"] for f in failed] == ([] if holds else [limit])
    assert not any("error" in f for f in failed), failed


def test_a_failed_limit_is_shown_in_the_unit_of_the_metric(ws: Any) -> None:
    failed = envelope("design.run", steps={"x": {**LIFE, "assert": ["l10_h >= 100d"]}})["data"]["failed"][0]
    assert failed["lhs_h"] == pytest.approx(2083.33, rel=1e-3) and failed["rhs_h"] == 2400


def test_a_failed_limit_is_labelled_in_the_unit_that_was_compared(ws: Any) -> None:
    """d_m is a mean diameter in mm, not metres, and box_h a height, not hours. The limit in a variable is the right
    side."""
    sub = {"cadforai": 1, "name": "sub", "vars": {"b": 30}, "steps": {"x": LIFE}}
    sub["outputs"] = {"box_h": "$vars.b", "d_m": "$vars.b", "wall_mm": "$vars.b"}
    (ws.root / "sub.cadforai.json").write_text(json.dumps(sub), encoding="utf-8")
    limits = ["outputs.d_m >= 40mm", "outputs.box_h <= 20mm", "outputs.box_h <= 20", "outputs.wall_mm <= 2cm"]
    limits.append("outputs.wall_mm - 10 >= vars.least")
    step = {"op": "design.run", "with": {"pipeline": "sub.cadforai.json"}, "assert": limits}
    data = envelope("design.run", pipeline={"cadforai": 1, "name": "p", "vars": {"least": 25}, "steps": {"s": step}})[
        "data"
    ]
    shown = [{k: v for k, v in row.items() if k[:3] in ("lhs", "rhs")} for row in _records(data["failed"])]
    assert shown == [
        {"lhs_mm": 30, "rhs_mm": 40},
        {"lhs_mm": 30, "rhs_mm": 20},
        {"lhs": 30, "rhs": 20},
        {"lhs_mm": 30, "rhs_mm": 20},
        {"lhs": 20, "rhs": 25},
    ]


def _records(rows: Any) -> list[dict[str, Any]]:
    """The rows of a reply as records, however it writes them."""
    if isinstance(rows, dict):
        return [dict(zip(rows["cols"], row)) for row in rows["rows"]]
    return list(rows)


@pytest.mark.parametrize(
    ("limit", "advice"),
    [("l10_h >= 20,000h", "write 20000 instead of 20,000"), ("l10_h <= 0,35d", "write 0.35 instead of 0,35")],
)
def test_a_comma_in_a_limit_is_refused_before_anything_runs(limit: str, advice: str, ws: Any) -> None:
    result = envelope("design.run", steps={"x": {**LIFE, "assert": [limit]}})
    assert result["ok"] is False and result["error"]["code"] == "E_PIPELINE_INVALID"
    assert advice in json.dumps(result["error"])


def test_a_formula_that_gives_no_verdict_fails(ws: Any) -> None:
    for limit, reason in (("l10_h - 5000", "a number, not a verdict"), ("[l10_h >= 5000h]", "a list, not a verdict")):
        result = envelope("design.run", steps={"x": {**LIFE, "assert": [limit]}})
        assert result["verdict"] == "fail" and reason in result["data"]["failed"][0]["error"]


def test_another_kind_fails_with_its_reason(ws: Any) -> None:
    result = envelope("design.run", steps={"x": {**LIFE, "assert": ["l10_h >= 5mm"]}})
    assert result["verdict"] == "fail"
    assert "l10_h is a time in h, 5mm a length in mm" in result["data"]["failed"][0]["error"]


def test_searches_find_the_load_rating_for_a_life_in_hours(ws: Any) -> None:
    """C = P x (20000 h x 60 x 1000 / 1e6)^(1/3) = 21253.2 N, whatever the unit of the limit."""
    pipeline = {
        "cadforai": 1,
        "name": "life",
        "vars": {"c": 10000.0},
        "steps": {"b": {"op": "calc.bearing_life", "with": {"c_n": "$vars.c", "p_n": 2000, "speed_rpm": 1000}}},
    }
    for limit in ("20000", "20000h", "1200000min"):
        found = call(
            "design.search",
            pipeline=pipeline,
            var="c",
            range=[1000, 60000],
            constraint=f"b.l10_h >= {limit}",
            tol=1.0,
            max_evals=40,
        )
        assert found.data["best"] == pytest.approx(21253.2, abs=1.1), limit
    best = call(
        "design.optimize",
        pipeline=pipeline,
        vars={"c": [1000, 60000]},
        objective="vars.c",
        constraints=["b.l10_h >= 20000h"],
    )
    assert best.data["best"]["c"] == pytest.approx(21253.2, rel=1e-3)


def test_a_formula_gives_a_parameter_in_the_unit_of_its_name(ws: Any) -> None:
    """2 x 5000 N*mm reach the shaft as 10000 N*mm: 16 T / (pi d^3) = 50.93 MPa in a 10 mm shaft. Hours reach a
    parameter in hours, and a wrong kind is refused."""
    shaft = {"shape": "circle", "dims": {"d_mm": 10}, "g_mpa": 80000, "length_mm": 100}
    steps = {"t": {"op": "calc.torsion", "with": {**shaft, "torque_nmm": "=2 * 5000N*mm"}}}
    pipeline = {"cadforai": 1, "name": "p", "steps": steps, "outputs": {"stress_mpa": "$t.data.max_shear_mpa"}}
    assert call("design.run", pipeline=pipeline).data["outputs"]["stress_mpa"] == pytest.approx(50.93, abs=0.01)
    seen: list[dict[str, Any]] = []

    def record(**params: Any) -> dict[str, Any]:
        seen.append(params)
        return {"v": 1}

    formulas = {
        "time_h": "=90min",
        "warm_c": "=40K",
        "load_n": "=vars.mass_kg * 9.81",
        "i_mm4": "=20 * vars.t_mm ** 3 / 12",
        "times_h": "=[1h, 90min]",
        "count": "=vars.n * 4",
        "inner": {"path_m": "=250cm", "box_h": "=vars.t_mm + 5mm"},
    }
    with stub_op("x.unittest.take", fn=record):
        pipeline = {"cadforai": 1, "name": "p", "vars": {"mass_kg": 2, "t_mm": 3, "n": "3"}, "steps": {}}
        pipeline["steps"] = {"a": {"op": "x.unittest.take", "with": formulas}}
        assert call("design.run", pipeline=pipeline).verdict != "fail"
        assert seen[-1] == {
            "time_h": 1.5,
            "warm_c": 40,
            "load_n": pytest.approx(19.62),
            "i_mm4": 45,
            "times_h": [1, 1.5],
            "count": 12,
            "inner": {"path_m": 2.5, "box_h": 8},
        }
        pipeline["steps"]["a"]["with"] = {"load_n": "=5mm"}
        wrong = envelope("design.run", pipeline=pipeline)["data"]["failed"][0]
    assert wrong["error"] == "E_EXPR_INVALID" and "length" in wrong["msg"] and "force" in wrong["msg"]


def test_outputs_and_lists_are_in_the_unit_of_their_name(ws: Any) -> None:
    pipeline = {
        "cadforai": 1,
        "name": "p",
        "vars": {"wall_mm": 2, "box_h": 30},
        "steps": {
            "life": LIFE,
            "each": {
                "op": "calc.expr",
                "foreach": {"t_h": "=[1h, 90min]"},
                "with": {"expr": "t_h * 60", "vars": {"t_h": "$item.t_h"}},
            },
        },
        "outputs": {
            "life_s": "=steps.life.data.l10_h",
            "outer_h": "=vars.box_h + 2*vars.wall_mm",
            "minutes": "=[steps.each[0].data.value, steps.each[1].data.value]",
        },
    }
    outputs = call("design.run", pipeline=pipeline).data["outputs"]
    assert outputs["life_s"] == pytest.approx(7.5e6)
    assert outputs["outer_h"] == 34  # the height of a box, not hours
    assert outputs["minutes"] == [60, 90]


def test_values_of_unknown_unit_keep_their_digits(ws: Any) -> None:
    """Nobody can tell the unit of `place`, so four digits of it can be a wrong position. The two sides of a failed
    comparison show why it failed: 237.65 is more than 237.6."""
    pipeline = {
        "cadforai": 1,
        "name": "p",
        "steps": {"a": {"op": "calc.expr", "with": {"expr": "237.35 + 0.3"}, "assert": ["value <= 237.6"]}},
        "outputs": {"place": "$a.data.value", "third": "=1000 / 3", "area_mm2": "=pi * 5**2"},
    }
    data = envelope("design.run", pipeline=pipeline)["data"]
    assert data["outputs"] == {"place": 237.65, "third": 333.333333333, "area_mm2": 78.54}
    assert (data["failed"][0]["lhs"], data["failed"][0]["rhs"]) == (237.65, 237.6)


def test_outputs_with_names_of_their_own(ws: Any) -> None:
    """The beam has 5000 N*mm in a section of 1000 mm4 and 5 mm: 25 MPa under 50 N over 100 mm."""
    outputs = {
        "stress_n_mm2": "=steps.b.data.max_stress_mpa",
        "stress_kpa": "=steps.b.data.max_stress_mpa",
        "load_kn": "=vars.load_n / 1000",
        "length_cm": "=vars.length_mm",
        "r_in": "=vars.length_mm / 4",
        "price_per_kg": "=vars.price / 2",
        "hole_m3": "=vars.length_mm * 0.032",
    }
    pipeline = {
        "cadforai": 1,
        "name": "p",
        "vars": {"load_n": 50, "length_mm": 100, "price": 30},
        "steps": {"b": BEAM},
        "outputs": outputs,
    }
    got = call("design.run", pipeline=pipeline).data["outputs"]
    assert got == {
        "stress_n_mm2": pytest.approx(25),
        "stress_kpa": pytest.approx(25000),
        "load_kn": pytest.approx(0.05),
        "length_cm": pytest.approx(10),
        "r_in": 25,  # an inner radius in mm
        "price_per_kg": 15,
        "hole_m3": pytest.approx(3.2),
    }


def test_a_part_that_is_half_filled(ws: Any) -> None:
    """120 x 100 x 50 mm = 600 cm3 at 50 % infill: 300 ml and 372 g of a plastic with 1.24 g/cm3; 0.5 % of 120 mm are
    600 um. The limits and the outputs are converted by hand, with the percentage in between."""
    pipeline = {
        "cadforai": 1,
        "name": "infill",
        "vars": {"infill_pct": 50, "density_g_cm3": 1.24, "shrink_pct": 0.5},
        "steps": {
            "part": {"op": "mesh.primitive", "with": {"shape": "box", "size_mm": [120, 100, 50]}},
            "mass": {
                "op": "measure.mass",
                "with": {"model": "$part", "density_g_cm3": 1.24},
                "assert": [
                    "volume_mm3 * vars.infill_pct / 100 / 1000 <= 50ml",
                    "volume_mm3 * vars.infill_pct / 100 / 1000 <= 301ml",
                    "mass_g * vars.infill_pct / 100 / 1000 <= 0.05kg",
                    "mass_g * vars.infill_pct / 100 <= 0.373kg",
                ],
            },
            "size": {
                "op": "measure.bbox",
                "with": {"model": "$part"},
                "assert": ["size_mm[0] * vars.shrink_pct / 100 * 1000 >= 700um"],
            },
        },
        "outputs": {
            "mass_g": "=steps.mass.data.volume_mm3 * vars.infill_pct / 100 * vars.density_g_cm3 / 1000",
            "volume_cm3": "=steps.size.data.size_mm[0]/10 * steps.size.data.size_mm[1]/10 * steps.size.data.size_mm[2]/10",
        },
    }
    result = envelope("design.run", pipeline=pipeline)
    failed = {row["assert"]: (row["lhs"], row["rhs"]) for row in _records(result["data"]["failed"])}
    assert failed == {
        "volume_mm3 * vars.infill_pct / 100 / 1000 <= 50ml": (300, 50),
        "mass_g * vars.infill_pct / 100 / 1000 <= 0.05kg": (0.372, 0.05),
        "size_mm[0] * vars.shrink_pct / 100 * 1000 >= 700um": (600, 700),
    }
    assert result["data"]["outputs"] == {"mass_g": 372, "volume_cm3": 600}


def test_a_stand_on_four_feet(ws: Any) -> None:
    """A body of 20 mm on feet of 12 mm is 32 mm high, not 12 feet, and 2 in and two walls of 2.5 mm are 55.8 mm."""
    pipeline = {
        "cadforai": 1,
        "name": "stand",
        "vars": {"width_inches": 2, "wall": 2.5, "body": 20, "foot": 12, "feet": 4},
        "steps": {
            "stand": {
                "op": "mesh.primitive",
                "with": {
                    "shape": "box",
                    "size_mm": ["=vars.width_inches * 25.4 + 2 * vars.wall", 60, "=vars.body + vars.foot"],
                },
            },
            "size": {
                "op": "measure.bbox",
                "with": {"model": "$stand"},
                "assert": ["size_mm[2] >= vars.foot", "size_mm[0] / vars.feet <= 14", "size_mm[2] <= 33mm"],
            },
        },
        "outputs": {"size": "$size.data.size_mm", "height_mm": "=vars.body + vars.foot"},
    }
    result = envelope("design.run", pipeline=pipeline)
    assert result["verdict"] == "pass", result["data"]
    assert result["data"]["outputs"] == {"size": [55.8, 60, 32], "height_mm": 32}


def test_steps_may_have_names_that_end_like_a_unit(ws: Any) -> None:
    """A step called lid_h is no time and plate_m no length: 12 triangles of a box against 512 of a cylinder."""
    pipeline = {
        "cadforai": 1,
        "name": "p",
        "steps": {
            "lid_h": {"op": "mesh.primitive", "with": {"shape": "box", "size_mm": [10, 10, 10]}},
            "plate_m": {
                "op": "mesh.primitive",
                "with": {"shape": "cylinder", "r_mm": 5, "h_mm": 10, "segments": 128},
                "assert": ["steps.lid_h.data.tris < steps.plate_m.data.tris"],
            },
        },
        "outputs": {"more": "=steps.plate_m.data.tris - steps.lid_h.data.tris"},
    }
    result = envelope("design.run", pipeline=pipeline)
    assert "failed" not in result["data"], result["data"]
    assert result["data"]["outputs"]["more"] == 512 - 12


BOX = {
    "cadforai": 1,
    "name": "box",
    "vars": {"box_l": 80, "box_w": 100, "box_h": 20},
    "steps": {
        "b": {
            "op": "mesh.primitive",
            "with": {"shape": "box", "size_mm": ["$vars.box_l", "$vars.box_w", "$vars.box_h"]},
        }
    },
}


def test_the_length_of_a_box_is_no_volume_in_litres(ws: Any) -> None:
    """A box of 80 x 100 x 20 mm has 160000 mm3. No limit here names a unit, so box_l is 80 and nothing else: a section
    of 1900 mm2 asks for a height of 19 mm, in a run, in a sweep and in a search."""
    steps = {"b": {**BOX["steps"]["b"], "assert": ["volume_mm3 <= 100 * 19 * vars.box_l"]}}
    outputs = {"volume_mm3": "=vars.box_l * 300", "time_s": "=vars.box_h * 12", "l_m": "=(vars.box_l + vars.box_w) / 2"}
    data = envelope("design.run", pipeline={**BOX, "steps": steps, "outputs": outputs})["data"]
    assert data["failed"][0]["rhs_mm3"] == 152000 and data["failed"][0]["lhs_mm3"] == 160000
    assert data["outputs"] == {"volume_mm3": 24000, "time_s": 240, "l_m": 90}
    rows = call(
        "design.sweep", pipeline={**BOX, "steps": steps}, grid={"box_h": [18, 19.5, 21]}, metrics=["b.volume_mm3"]
    )
    assert [row[-1] for row in rows.data["rows"]["rows"]] == ["pass", "fail", "fail"]
    limit = "b.volume_mm3 <= 1900 * vars.box_l"
    found = call("design.search", pipeline=BOX, var="box_h", range=[5, 40], constraint=limit, tol=0.01)
    assert found.data["best"] == pytest.approx(19, abs=0.02)


def test_a_radius_in_a_foreach_list_stays_in_mm(ws: Any) -> None:
    """r_m is the mean radius 25, not 0.025: pi x 25^2 x 10 = 19635 mm3."""
    pipeline = {
        "cadforai": 1,
        "name": "p",
        "vars": {"od_mm": 50},
        "steps": {
            "rod": {
                "op": "calc.expr",
                "foreach": {"r_m": "=[vars.od_mm / 2]"},
                "with": {"expr": "pi * mean_m**2 * 10", "vars": {"mean_m": "=item.r_m"}},
            }
        },
        "outputs": {"v": "$rod[0].data.value", "gear_m": "=vars.od_mm / 20", "travel_m": "=vars.od_mm"},
    }
    outputs = call("design.run", pipeline=pipeline).data["outputs"]
    assert outputs == {"v": pytest.approx(19634.954), "gear_m": 2.5, "travel_m": 0.05}


def test_names_of_the_user_come_back_from_other_recipes_and_searches(ws: Any) -> None:
    """A sub-recipe gives box_h = 30 and d_m = 30, a search finds the best d_m and box_h: plain numbers in mm. A
    cylinder of radius 30 and height 10 has 28274 mm3 (a mesh of it a little less)."""
    sub = {
        "cadforai": 1,
        "name": "sub",
        "vars": {"b": 30},
        "steps": {"x": {"op": "calc.expr", "with": {"expr": "1 + 1"}}},
        "outputs": {"box_h": "$vars.b", "d_m": "$vars.b"},
    }
    (ws.root / "sub.cadforai.json").write_text(json.dumps(sub), encoding="utf-8")
    run = {"op": "design.run", "with": {"pipeline": "sub.cadforai.json"}}
    limits = {"outputs.box_h <= 40mm": True, "outputs.d_m <= 40mm": True, "outputs.d_m >= 40mm": False}
    steps = {
        "s": {**run, "assert": list(limits)},
        "c": {"op": "mesh.primitive", "with": {"shape": "cylinder", "r_mm": "=steps.s.data.outputs.d_m", "h_mm": 10}},
    }
    pipeline = {"cadforai": 1, "name": "p", "steps": steps, "outputs": {"v": "$c.data.volume_mm3"}}
    data = envelope("design.run", pipeline=pipeline)["data"]
    assert [(f["assert"], "error" in f) for f in data["failed"]] == [("outputs.d_m >= 40mm", False)]
    assert data["outputs"]["v"] == pytest.approx(28274, rel=5e-3)

    sub["steps"]["x"]["with"] = {"expr": "a + 2 * b", "vars": {"a": "$vars.d_m", "b": "$vars.box_h"}}
    sub |= {"vars": {"d_m": 10, "box_h": 5}, "outputs": {}}
    (ws.root / "sub.cadforai.json").write_text(json.dumps(sub), encoding="utf-8")
    search = {"pipeline": "sub.cadforai.json", "vars": {"d_m": [10, 20], "box_h": [4, 6]}, "objective": "x.value"}
    steps = {"s": {"op": "design.optimize", "with": search, "assert": ["best.box_h >= 3mm", "best.d_m <= 11mm"]}}
    result = envelope("design.run", pipeline={"cadforai": 1, "name": "p", "steps": steps})
    assert "failed" not in result["data"], result["data"]


def test_a_converted_temperature_goes_on_in_its_own_scale(ws: Any) -> None:
    """20 C are 293.15 K and 300 K are 80.33 F, by reference and in a formula."""
    for value, to, right in (("20 C", "K", 293.15), ("300 K", "F", 80.33), ("2 in", "cm", 5.08)):
        step = {"op": "meta.units", "with": {"value": value, "to": to}, "assert": [f"value >= {right * 0.999}"]}
        outputs = {"by_reference": "$u.data.value", "formula": "=steps.u.data.value", "more": "=steps.u.data.value + 1"}
        pipeline = {"cadforai": 1, "name": "p", "steps": {"u": step}, "outputs": outputs}
        result = envelope("design.run", pipeline=pipeline)
        assert result["verdict"] == "pass"
        got = result["data"]["outputs"]
        assert [got["by_reference"], got["formula"], got["more"] - 1] == [pytest.approx(right, rel=1e-6)] * 3


@pytest.mark.parametrize(
    ("limit", "verdict"),
    [
        ("max_temp_degc - 20C >= 45K", "fail"),
        ("max_temp_degc - 20C <= 45K", "pass"),
        ("max_temp_degc - min_temp_degc <= 45K", "pass"),
        ("max_temp_degc + 273.15 >= 350K", "fail"),
        ("max_temp_degc + 273.15 <= 350K", "pass"),
        ("vars.tg_degc - max_temp_degc >= vars.min_margin_k", "fail"),
        ("vars.tg_degc - max_temp_degc >= vars.max_k", "pass"),
        ("max_temp_degc - min_temp_degc <= vars.limit_k", "pass"),
        ("max_temp_degc - min_temp_degc >= vars.limit_k", "fail"),
        ("max_temp_degc - min_temp_degc <= 300K", "pass"),
        ("max_temp_degc - min_temp_degc >= 300K", "fail"),
    ],
)
def test_the_rise_of_a_temperature_field(limit: str, verdict: str, ws: Any) -> None:
    """A bar with 60 degC at one end and 20 degC at the other rises by 40 K and stays below 333.15 K. To 80 degC, where
    the plastic softens, it has a margin of 20 K."""
    params = {
        "model": "fixture:box:x_mm=40,y_mm=10,z_mm=10",
        "material": "material:al6061",
        "temps": {"box.side[-x]": 60.0, "box.side[+x]": 20.0},
    }
    pipeline = {"cadforai": 1, "name": "p", "vars": {"tg_degc": 80, "min_margin_k": 30, "limit_k": 45, "max_k": 19}}
    pipeline |= {"steps": {"t": {"op": "fe.thermal", "with": params, "assert": [limit]}}}
    pipeline["outputs"] = {"temp_range_k": "=steps.t.data.max_temp_degc - steps.t.data.min_temp_degc"}
    result = envelope("design.run", pipeline=pipeline)
    assert result["verdict"] == verdict, result["data"]
    assert result["data"]["outputs"] == {"temp_range_k": 40}
    assert not any("error" in f for f in result["data"].get("failed", []))


def test_a_step_merged_with_another_factor_is_refused_with_the_way_out(ws: Any) -> None:
    """A gear of 2.5 : 1 behind a motor of 2 N*m gives the shaft 5000 N*mm: 16 T / (pi d^3) = 25.46 MPa. 2500 could be
    2.5 times the step from N*m to N*mm or a plain factor, and the reply says how to write both."""
    shaft = {"shape": "circle", "dims": {"d_mm": 10}, "g_mpa": 80000, "length_mm": 100}
    pipeline: dict[str, Any] = {"cadforai": 1, "name": "p", "vars": {"motor_nm": 2}, "steps": {}}
    pipeline["outputs"] = {"stress_mpa": "$t.data.max_shear_mpa", "torque_nmm": "=vars.motor_nm * 2500"}
    for factor, stress in (("* 2.5 * 1000", 25.46), ("* 2.5", 25.46), ("* 2500", None)):
        pipeline["steps"] = {"t": {"op": "calc.torsion", "with": {**shaft, "torque_nmm": f"=vars.motor_nm {factor}"}}}
        result = envelope("design.run", pipeline=pipeline)
        assert result["data"]["outputs"]["stress_mpa"] == (stress and pytest.approx(stress, abs=0.01)), factor
    assert "* 1000 * 2.5" in result["data"]["failed"][0]["msg"]
    assert result["data"]["outputs"]["torque_nmm"] is None
    (text,) = [w["msg"] for w in result["warn"] if "outputs.torque_nmm is null" in w["msg"]]
    assert "* 1000 * 2.5" in text and len(text) <= 160


def test_a_refused_limit_tells_in_the_reply_what_to_write(ws: Any) -> None:
    """The reason of a refusal is long, and the advice stands in its second half."""
    limits = {
        "vars.span_mm / 10 >= 1cm": "write the limit in mm",
        "vars.span_mm / 1000 <= 20cm": "leave it out",
        "vars.box_h <= 90min": "end it in _s",
        "area_mm2 <= 5mm": "they cannot be compared",
    }
    given = {"holes": 10, "span_mm": 105, "box_h": 2}
    for limit, advice in limits.items():
        pipeline = {"cadforai": 1, "name": "p", "vars": given, "steps": {"a": {**BAR, "assert": [limit]}}}
        (failed,) = envelope("design.run", pipeline=pipeline)["data"]["failed"]
        assert failed["assert"] == limit and advice in failed["error"] and len(failed["error"]) <= 160, failed["error"]


def test_a_pitch_of_holes_against_a_limit_in_another_unit(ws: Any) -> None:
    """Nine, ten and eleven holes along 105 mm are 11.67, 10.5 and 9.55 mm apart. Ten is also the step from mm to cm,
    but the number of holes does not change what the formula means: neither in a run nor in a sweep or a search."""
    pipeline = {
        "cadforai": 1,
        "name": "p",
        "vars": {"holes": 9, "span_mm": 105},
        "steps": {"a": {**BAR, "assert": ["vars.span_mm / vars.holes >= 1cm"]}},
    }
    for holes, verdict in ((9, "pass"), (10, "pass"), (11, "fail"), (20, "fail")):
        assert envelope("design.run", pipeline=pipeline, vars={"holes": holes})["verdict"] == verdict, holes
    rows = call("design.sweep", pipeline=pipeline, grid={"holes": [9, 10, 11]}, metrics=["vars.span_mm / vars.holes"])
    assert [row[-1] for row in rows.data["rows"]["rows"]] == ["pass", "pass", "fail"]
    best = call(
        "design.optimize",
        pipeline=pipeline,
        vars={"holes": [2, 30]},
        objective="-vars.holes",
        constraints=["vars.span_mm / vars.holes >= 1cm"],
        integer_vars=["holes"],
    )
    assert best.data["best"] == {"holes": 10}


def test_numbers_in_quotes_give_the_same_part_as_numbers(ws: Any) -> None:
    """inner + 2 x wall = 54 mm: 5400 mm3 for a section of 10 x 10 mm, also through a sweep. Quantities work too."""
    pipeline = {
        "cadforai": 1,
        "name": "case",
        "vars": {"inner_mm": 50, "wall_mm": 2},
        "steps": {
            "b": {
                "op": "mesh.primitive",
                "with": {"shape": "box", "size_mm": ["=vars.inner_mm + 2*vars.wall_mm", 10, 10]},
            }
        },
        "outputs": {"v": "$b.data.volume_mm3"},
    }
    for given in ({}, {"inner_mm": "50", "wall_mm": "2"}, {"wall_mm": "2"}, {"inner_mm": "5 cm", "wall_mm": "2mm"}):
        assert call("design.run", pipeline=pipeline, vars=given).data["outputs"]["v"] == pytest.approx(5400), given
    rows = call(
        "design.sweep",
        pipeline=pipeline,
        grid={"inner_mm": ["50", "60"], "wall_mm": ["2"]},
        metrics=["b.volume_mm3", "2*vars.wall_mm"],
    ).data["rows"]["rows"]
    assert [row[2:4] for row in rows] == [[pytest.approx(5400), 4], [pytest.approx(6400), 4]]
    bad = envelope("design.run", pipeline=pipeline, vars={"wall_mm": "thin"})["data"]["failed"][0]
    assert "'thin' is text" in bad["msg"]


def test_limits_between_texts_with_units(ws: Any) -> None:
    """10 mm is more than 9 mm, whatever the letters say."""
    box = {"op": "mesh.primitive", "with": {"shape": "box", "size_mm": [10, 20, 30]}}
    for gap, limit, verdict in (("10mm", "9mm", "fail"), ("9mm", "10mm", "pass"), ("0.9 cm", "10mm", "pass")):
        pipeline = {
            "cadforai": 1,
            "name": "p",
            "vars": {"gap_mm": gap, "limit_mm": limit},
            "steps": {"s": {**box, "assert": ["vars.gap_mm <= vars.limit_mm"]}},
        }
        assert envelope("design.run", pipeline=pipeline)["verdict"] == verdict


def test_rules_requirements_and_regression_cases_read_units_alike(ws: Any) -> None:
    """The same limit in a rule pack, in an `assert` requirement and in a regression case."""
    folder = ws.root / "cadforai_profiles" / "rules"
    folder.mkdir(parents=True)
    checks = [
        {"id": "thick", "op": "measure.summary", "assert": "volume_mm3 >= 0.9ml"},
        {"id": "thin", "op": "measure.summary", "assert": "volume_mm3 >= 1.1ml"},
    ]
    pack = {"rules": "units", "version": "1.0.0", "source": "test", "checks": checks}
    (folder / "units.json").write_text(json.dumps(pack), encoding="utf-8")
    rows = call("check.rules", model="fixture:cube", pack="units").data["rules"]["rows"]
    assert [(r[0], r[1], r[3]) for r in rows] == [("thick", "pass", 900), ("thin", "fail", 1100)]

    for limit, status, shown in (("volume_mm3 >= 0.9ml", "pass", 900), ("volume_mm3 <= 0.5ml", "fail", 500)):
        params = {"op": "measure.summary", "assert": [limit]}
        call("model.intent", model="fixture:cube", kind="assert", targets=[], params=params, save_as=status)
        (row,) = call("check.intent", model=status).data["intents"]["rows"]
        assert row[2:5] == [status, pytest.approx(1000), pytest.approx(shown)]

    rid = envelope("measure.summary", model="fixture:cube")["id"]
    case = call("report.regress", from_result=rid, asserts=["volume_mm3 <= 0.5ml"], title="half")
    assert case.data["holds"] is False
    case = call("report.regress", from_result=rid, asserts=["volume_mm3 <= 1ml", "2*volume_mm3 >= 1.9ml"], title="full")
    assert case.data["holds"] is True


def test_a_refused_limit_is_no_bad_part_in_rules_requirements_and_regression_cases(ws: Any) -> None:
    """A limit that cannot be judged fails, and the reply says so: the reason stands in the summary, and the code of the
    error instead of a false that looks like a bad part. It is not locked in as a case. A case file of an earlier version
    can hold one."""
    folder = ws.root / "cadforai_profiles" / "rules"
    folder.mkdir(parents=True)
    limit = "size_mm[0] / 10 >= 1cm"
    checks = [{"id": "ten", "op": "measure.summary", "assert": limit, "sev": "warn"}]
    pack = {"rules": "unclear", "version": "1.0.0", "source": "test", "checks": checks}
    (folder / "unclear.json").write_text(json.dumps(pack), encoding="utf-8")
    rules = envelope("check.rules", model="fixture:cube", pack="unclear")
    assert rules["data"]["rules"]["rows"] == [["ten", "fail", "E_EXPR_INVALID", "ok"]]

    params = {"op": "measure.summary", "assert": [limit]}
    call("model.intent", model="fixture:cube", kind="assert", targets=[], params=params, save_as="cube")
    intents = envelope("check.intent", model="cube")
    assert intents["data"]["intents"]["rows"][0][2:5] == ["error", "E_EXPR_INVALID", None]

    rid = envelope("measure.summary", model="fixture:cube")["id"]
    refused = envelope("report.regress", from_result=rid, asserts=[limit], title="ten")["error"]
    assert refused["code"] == "E_EXPR_INVALID" and not (ws.root / "checks.cadforai.json").exists()
    case = {"id": "R-0001", "op": "measure.summary", "with": {"model": "fixture:cube"}, "assert": [limit]}
    (ws.root / "checks.cadforai.json").write_text(json.dumps({"cadforai": 1, "cases": [case]}), encoding="utf-8")
    cases = envelope("check.regress")
    assert cases["data"]["cases"]["rows"][0][1:4] == ["error", None, None]
    assert cases["checks"]["rows"][0][1:4] == ["fail", "E_EXPR_INVALID", "ok"]

    for text in (rules["summary"], intents["summary"], refused["msg"], cases["summary"]):
        assert "10 can be a number of pieces or the step from mm to cm" in text, text
        assert "False" not in text
    assert [r["verdict"] for r in (rules, intents, cases)] == ["fail"] * 3


def test_a_limit_that_asks_for_other_kinds_is_no_pass_in_a_search(ws: Any) -> None:
    pipeline = {"cadforai": 1, "name": "life", "vars": {"c": 10000.0}, "steps": {"b": dict(LIFE)}}
    with pytest.raises(CadError) as info:
        call("design.search", pipeline=pipeline, var="c", range=[1, 2], constraint="b.l10_h >= 5kg")
    assert info.value.code == "E_EXPR_INVALID" and "mass" in info.value.msg
