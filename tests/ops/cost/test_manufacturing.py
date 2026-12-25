"""Known quantities are authoritative. Every derived quantity is visible and replaceable."""

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import acceptance
from cad_for_ai.ops.cost import manufacturing as _cost  # noqa:F401
from cad_for_ai.testing import call, envelope


def _base(name):
    return {
        k: v for k, v in acceptance("cost." + name)[0].params.items() if k not in ("mass_g", "time_h", "cut_length_m")
    }


@pytest.mark.parametrize(
    "kind,expected", [("fdm", 4.5), ("cnc", 130), pytest.param("sheet", 3.5, marks=pytest.mark.brep)]
)
def test_supplied(kind, expected):
    name = "cost." + kind
    e = envelope(name, **acceptance(name)[0].params)
    assert e["data"]["cost_money"] == expected
    assert e["method"] == "analytic" and "verdict" not in e  # a price is no judgement
    assert not e["data"]["estimated"] and not e.get("warn")
    assert e["data"]["currency"] == "USD"
    assert all(row[1] == "supplied" for row in e["data"]["basis"]["rows"])


def test_fdm():
    base = _base("fdm")
    d = call("cost.fdm", **base).data
    # 8 full layers. The remaining 42 have two perimeter passes and 15% infill.
    material = 1000 - (10 - 2 * (0.42 + 0.45)) ** 2 * (10 - 8 * 0.2) * 0.85
    assert d["deposited_mm3"] == pytest.approx(material)
    assert d["mass_g"] == pytest.approx(material * 1.24 / 1000)
    assert d["layers"] == 50 and d["time_h"] == pytest.approx(material * 1.25 / 5 / 3600)
    assert d["cost_money"] == pytest.approx(d["material_money"] + d["machine_money"])
    override = call("cost.fdm", **base, mass_g="1.24 g", flow_mm3_s=10, overhead_ratio=0).data
    assert override["time_h"] == pytest.approx(100 / 3600)
    assert override["mass_g"] == 1.24
    other = call("cost.fdm", **base, time_h="2 h").data
    assert other["machine_money"] == 2 and other["mass_g"] == d["mass_g"]
    thin = call("cost.fdm", **{**base, "model": "fixture:box:x_mm=10,y_mm=10,z_mm=0.25"}).data
    assert thin["deposited_mm3"] == pytest.approx(25)
    assert thin["layers"] == 2
    measured = call("cost.fdm", **base, mass_g=0, time_h=0).data
    assert measured["cost_money"] == 0 and not measured["estimated"]


def test_toolpath():
    params = {**_base("fdm"), "toolpath": "fixture:gcode_box:z_mm=0.4"}
    stats = call("gcode.stats", toolpath=params["toolpath"]).data
    d = call("cost.fdm", **params).data
    assert d["layers"] == 2
    assert d["deposited_mm3"] == pytest.approx(sum(row[1] for row in stats["features"]["rows"]))
    assert d["mass_g"] == pytest.approx(d["deposited_mm3"] * 1.24 / 1000)
    assert d["time_h"] == pytest.approx(stats["time_s"] / 3600)
    assert call("cost.fdm", **params, mass_g=100).data["mass_g"] == 100
    with pytest.raises(CadError) as err:
        call("cost.fdm", **params, mass_g=100, time_h=1)
    assert err.value.code == "E_PARAM_CONFLICT"


def test_cnc():
    params = _base("cnc")
    r = call("cost.cnc", **params, stock_extra_mm=1, feed_mm_s=10, cut_width_mm=2, cut_depth_mm=1, finish_step_mm=2)
    d = r.data
    distance = (12**3 - 10**3) / 2 + 600 / 2
    assert d["time_h"] == pytest.approx(distance / 10 / 3600)
    assert d["cost_money"] == pytest.approx(10 + distance / 10 / 60)
    assert d["estimated"] and r.method == "estimate"
    faster = call("cost.cnc", **params, feed_mm_s=20).data
    assert faster["machine_money"] == pytest.approx(d["machine_money"] / 2)
    bigger = call("cost.cnc", **params, feed_mm_s=10, stock_extra_mm=2).data
    assert bigger["machine_money"] > d["machine_money"]
    assert bigger["setup_money"] == 10


@pytest.mark.brep
def test_sheet():
    base = _base("sheet")
    d = call("cost.sheet", **base).data
    assert d["mass_g"] == pytest.approx(78.5)
    assert d["cut_length_m"] == pytest.approx(0.4)
    assert d["cost_money"] == pytest.approx(0.557)
    bent = call("cost.sheet", **{**base, "model": "fixture:part_sheet_l", "sheet": "sheet:al5052_2mm"}).data
    length = 42 + 1.5 * math.pi
    assert bent["blank_area_mm2"] == pytest.approx(length * 10)
    assert bent["cut_length_m"] == pytest.approx(2 * (length + 10) / 1000)
    assert bent["mass_g"] == pytest.approx(length * 10 * 2 * 2.68 / 1000)
    raw = call("part.primitive", shape="box", size_mm=[100, 100, 1], feature="base").models["out"]
    plate = call("part.hole", model=raw, face="base.top", at_mm=[[0, 0]], diameter_mm=10).models["out"]
    cut = call("cost.sheet", **{**base, "model": plate}).data
    assert cut["cut_length_m"] == pytest.approx((400 + math.pi * 10) / 1000)
    assert cut["blank_area_mm2"] == pytest.approx(10000 - 25 * math.pi)
    with pytest.raises(CadError) as err:
        call("cost.sheet", **{**base, "model": "fixture:part_sheet_l"})
    assert err.value.code == "E_PARAM_CONFLICT"


@pytest.mark.parametrize("kind", ["fdm", "cnc", pytest.param("sheet", marks=pytest.mark.brep)])
def test_warns_on_estimates(kind):
    e = envelope("cost." + kind, **_base(kind))
    assert e["ok"] and e["verdict"] == "warn"
    assert e["data"]["estimated"] and any(w["code"] == "W_ESTIMATE" for w in e["warn"])


@pytest.mark.parametrize(
    "kind,bad",
    [
        ("fdm", {"price_money_per_kg": -1}),
        ("fdm", {"price_money_per_kg": "22 EUR"}),
        ("fdm", {"printer": "material:pla"}),
        ("fdm", {"mass_g": -1}),
        ("fdm", {"flow_mm3_s": 0}),
        ("cnc", {"feed_mm_s": 200}),
        ("cnc", {"time_h": -1}),
        ("cnc", {"setup_money": -2}),
        ("cnc", {"cut_width_mm": 0}),
    ],
)
def test_bad_inputs(kind, bad):
    e = envelope("cost." + kind, **{**_base(kind), **bad})
    assert not e["ok"] and e["error"]["code"] in {"E_PARAM_RANGE", "E_UNIT_DIMENSION", "E_PROFILE_INVALID"}
