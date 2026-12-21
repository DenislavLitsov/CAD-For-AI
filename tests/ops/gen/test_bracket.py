"""Acceptance tests of gen.bracket (section 8.6). The part.* ops and std.hole_spec are stubbed (other packages');
the real composition is checked in tests/integration/test_print_generators.py."""

from __future__ import annotations

import math
from typing import Any

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result
from cad_for_ai.lib.gen import bracket as lib
from cad_for_ai.testing import approx, call, fixture_model, stub_op

pytestmark = pytest.mark.brep  # gen.bracket requires build123d (it composes B-rep ops)

M4 = {"diameter_mm": 4.5}  # ISO 273 medium clearance for M4 (what the stubbed std.hole_spec answers)


def _stubs() -> tuple[Any, ...]:
    """Stubs of part.extrude (volume = the sketch profile's exact area x distance, or added to a model's),
    part.fillet (adds the concave fillet's (1 - pi/4) r^2 per edge x 20 mm) and part.hole (removes 50 per hole);
    each returns a stand-in model (fixture:cube) as models.out."""
    cube, _ = fixture_model("cube")
    state = {"volume": 0.0}

    def extrude(**p: Any) -> Result:
        area = sum(pr.area_mm2 for pr in p["profile"].profiles())
        added = area * abs(float(p["distance_mm"]))
        state["volume"] = state["volume"] + added if p.get("model") is not None else added
        return Result(data={"volume_mm3": state["volume"]}, models={"out": cube})

    def fillet(**p: Any) -> Result:
        edges = str(p["edges"]).count("^")
        state["volume"] += edges * (1 - math.pi / 4) * float(p["radius_mm"]) ** 2 * 20.0
        return Result(data={"volume_mm3": state["volume"], "edges_filleted": edges}, models={"out": cube})

    def hole(**p: Any) -> Result:
        n = len(p["at_mm"])
        return Result(data={"holes": n, "volume_removed_mm3": 50.0 * n, "diameter_mm": 4.5}, models={"out": cube})

    return extrude, fillet, hole


def _run(**params: Any) -> tuple[Any, list[Any], list[Any], list[Any], list[Any]]:
    extrude, fillet, hole = _stubs()
    with (
        stub_op("part.extrude", fn=extrude) as ex,
        stub_op("part.fillet", fn=fillet) as fi,
        stub_op("part.hole", fn=hole) as ho,
        stub_op("std.hole_spec", returns=M4) as spec,
    ):
        res = call("gen.bracket", **params)
    return res, ex, fi, ho, spec


def test_l_bracket_calls_and_volume(ws: Any) -> None:
    """L t3 legs 30/40 width 20, M4 holes (d 4.5), r2 fillet: one extrude of the L profile (area 3 x (30 + 40 - 3) =
    201, extruded 20 along y), the fillet on side[inner_a]^side[inner_b] (r 2), one M4 clearance hole per leg in the
    middle of its free part past the fillet (x 3 + 2 + 25 / 2 = 17.5 on the leg top z 3; z 3 + 2 + 35 / 2 = 22.5 on
    the inner face x 3; both at y 10); volume = 4020 + the fillet's (1 - pi/4) 4 x 20 - 2 x 50 (stub values). The
    nested steps save as brk_tmp_* only."""
    res, ex, fi, ho, spec = _run(feature="brk")
    assert spec == [{"size": "M4", "kind": "clearance", "fit": "medium", "head": "auto"}]
    (e,) = ex
    assert e["distance_mm"] == 20.0 and sum(p.area_mm2 for p in e["profile"].profiles()) == approx(201.0)
    assert sorted(e["profile"].edge_keys().values()) == sorted(
        ["bottom", "end_a", "inner_a", "inner_b", "end_b", "back"]
    )
    (f,) = fi
    assert f["edges"] == "brk.side[inner_a]^brk.side[inner_b]" and f["radius_mm"] == 2.0
    faces = {h["face"]: h for h in ho}
    assert faces["brk.side[inner_a]"]["at_mm"] == [(17.5, 10.0, 3.0)]  # coerced to Point3 by the real signature
    assert faces["brk.side[inner_b]"]["at_mm"] == [(3.0, 10.0, 22.5)]
    assert all(h["spec"] == "M4" and h["kind"] == "simple" for h in ho)
    assert res.data["holes"] == 2
    assert res.data["volume_mm3"] == approx(4020.0 + (1 - math.pi / 4) * 4 * 20 - 100.0)
    names = set(ws.names()) - {"brk"}
    assert names and all(n.startswith("brk_tmp_") for n in names)


def test_t_and_corner_plans() -> None:
    """T: area t (a + b - t) as well, fillets at both web roots, holes in both flange halves (middle of 0 .. 15 -
    1.5 - 2) and the web; corner: the L plus a gusset of legs g = 0.75 (min(a, b) - t) = 20.25, t thick, centred in y
    (op union), volume 4020 + 3 x 20.25^2 / 2; holes two per leg at y = w/4 and 3w/4. holes="none" (any case) and
    holes=null drill nothing and do not ask std.hole_spec."""
    t_plan = lib.plan("T", 3.0, 30.0, 40.0, 20.0, 2.0, 4.5)
    assert t_plan.area_mm2 == approx(201.0) and len(t_plan.fillet_edges) == 2 and len(t_plan.holes) == 3
    assert t_plan.holes[0][1][0] == approx((15.0 - 1.5 - 2.0) / 2.0)
    res, ex, _, ho, spec = _run(kind="corner", holes="None", fillet_mm=0)
    _base, gusset = ex
    assert gusset["op"] == "union" and gusset["distance_mm"] == approx(3.0)
    assert sum(p.area_mm2 for p in gusset["profile"].profiles()) == approx(20.25**2 / 2)
    assert res.data["volume_mm3"] == approx(4020.0 + 3.0 * 20.25**2 / 2)
    assert res.data["holes"] == 0 and ho == [] and spec == []
    corner = lib.plan("corner", 3.0, 30.0, 40.0, 20.0, 2.0, 4.5)
    assert sorted(p[1][1] for p in corner.holes) == [5.0, 5.0, 15.0, 15.0]
    assert _run(holes=None)[0].data["holes"] == 0


def test_seat_margin_and_gusset_retry():
    bracket, _, _, drills, lookup = _run(kind="corner", width_mm=28, seat_d_mm=8, hole_fit="fine")
    assert lookup[0]["fit"] == "fine" and all(row["fit"] == "fine" for row in drills)
    assert bracket.data["seat_limit_mm"] == pytest.approx(9)
    assert bracket.data["edge_margin_mm"] == pytest.approx(1.5)
    with pytest.raises(CadError) as fault:
        _run(kind="corner", width_mm=20, seat_d_mm=8)
    assert fault.value.param == "width_mm"
    # A head radius of 4 and a 1 mm margin must fit between w/4 and the
    # nearest gusset face at w/2 - 1.5, giving a required width of 26 mm.
    assert fault.value.retry == {"width_mm": 26}
    fit = _run(kind="corner", seat_d_mm=8, **fault.value.retry)[0]
    assert fit.data["edge_margin_mm"] == pytest.approx(1)
    for opts in ({"holes": None, "seat_d_mm": 8}, {"seat_d_mm": 4.5}):
        with pytest.raises(CadError) as fault:
            _run(**opts)
        assert fault.value.param == "seat_d_mm"


def test_holes_must_fit() -> None:
    """Every hole keeps 1 mm round it (d 4.5 + 2 x 1 = 6.5 of free face): width 4 (L) is too narrow (retry width_mm
    6.5); leg a 7 with t 3 and the r2 fillet leaves 2 (retry leg_a_mm 3 + 2 + 6.5 = 11.5); a T flange half of a 10 mm
    flange leaves 5 - 1.5 - 2 = 1.5 (retry 2 x (6.5 + 1.5 + 2) = 20); a corner bracket 10 wide puts its holes at 2.5,
    under 2.25 + 1 from the side and the gusset (retry 4 x (2.25 + 1 + 1.5) = 19). All are E_PARAM_RANGE before any
    part op runs; the retried sizes plan."""
    cases = [
        ({"kind": "L", "width_mm": 4}, "width_mm", 6.5),
        ({"kind": "L", "leg_a_mm": 7}, "leg_a_mm", 11.5),
        ({"kind": "T", "leg_a_mm": 10}, "leg_a_mm", 20.0),
        ({"kind": "corner", "width_mm": 10}, "width_mm", 19.0),
    ]
    for params, param, need in cases:
        with pytest.raises(CadError) as info:
            _run(**params)
        assert info.value.code == "E_PARAM_RANGE" and info.value.param == param
        assert info.value.retry == {param: approx(need)}
        fixed = {
            "thickness_mm": 3.0,
            "leg_a_mm": 30.0,
            "leg_b_mm": 40.0,
            "width_mm": 20.0,
            **{k: float(v) for k, v in params.items() if k != "kind"},
            param: need,
        }
        assert lib.plan(
            params["kind"], fixed["thickness_mm"], fixed["leg_a_mm"], fixed["leg_b_mm"], fixed["width_mm"], 2.0, 4.5
        ).holes


def test_bad_sizes() -> None:
    """Negative controls: legs not longer than twice the thickness, a fillet that does not fit the inner corner and a
    corner bracket narrower than three thicknesses are E_PARAM_RANGE; the repaired sizes pass the plan."""
    with pytest.raises(CadError) as info:
        lib.plan("L", 5.0, 9.0, 40.0, 20.0)
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "leg_a_mm"
    with pytest.raises(CadError) as info:
        call("gen.bracket", fillet_mm=30)
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "fillet_mm"
    with pytest.raises(CadError) as info:
        lib.plan("corner", 3.0, 30.0, 40.0, 8.0)
    assert info.value.param == "width_mm"
    assert lib.plan("L", 5.0, 11.0, 40.0, 20.0).area_mm2 == approx(5.0 * (11 + 40 - 5))


@pytest.mark.parametrize("radius", [3.5, 5])
def test_t_fillet_is_limited_by_the_flange(radius, ws):
    args = {"kind": "T", "leg_a_mm": 10, "leg_b_mm": 20, "thickness_mm": 3, "holes": None, "fillet_mm": radius}
    with pytest.raises(CadError) as info:
        call("gen.bracket", **args)
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "fillet_mm"
    assert not ws.names()
    retry = info.value.retry
    assert 0 < retry["fillet_mm"] < (10 - 3) / 2
    assert len(call("gen.bracket", **(args | retry)).models["out"].solid_faces()) == 1
