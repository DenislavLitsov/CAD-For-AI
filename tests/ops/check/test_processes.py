"""Manufacturing screens with positive and negative controls for process assumptions."""

import math

import manifold3d as md
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import acceptance
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.ops.check import processes as _processes  # noqa:F401
from cad_for_ai.testing import call, envelope, fixture_model, profile


def run(op, **params):
    name = "check." + op
    return call(name, **{**acceptance(name)[0].params, **params})


def test_cnc5():
    side = run("cnc5")
    vertical = run("cnc5", tilt_max_deg=0)
    intermediate = run("cnc5", tilt_max_deg=45, step_deg=30)
    assert side.data["inaccessible_area_mm2"] == 0 and side.data["directions"] >= 2
    assert 0 < intermediate.data["inaccessible_area_mm2"] < vertical.data["inaccessible_area_mm2"]
    assert vertical.data["directions"] == 1 and vertical.findings[0].code == "CNC5_ACCESS"
    assert sum(row[2] for row in side.data["setups"]["rows"]) == pytest.approx(side.data["machined_area_mm2"])
    assert side.data["tool_d_min_mm"] == 3


def test_turning():
    d = run("turning").data
    assert d["turnable"] and d["max_d_mm"] == pytest.approx(20) and d["undercut_area_mm2"] == 0
    assert d["sampled_bands"] == 2
    assert not run("turning", axis="+x").data["turnable"]
    assert not run("turning", model="fixture:box").data["turnable"]
    assert not run("turning", tol_mm=1e-5).data["turnable"]
    shifted = call("model.transform", model="fixture:stepped_shaft", translate_mm=[10, -7, 4]).models["out"]
    assert not run("turning", model=shifted).data["turnable"]
    assert run("turning", model=shifted, axis_origin_mm=[10, -7, 0]).data["turnable"]
    ring = run("turning", model="fixture:torus")
    assert ring.data["turnable"] and ring.data["undercut_area_mm2"] > 0


def test_casting():
    r = run("casting")
    assert r.data["hot_spots"] == 1
    assert r.data["area_below_draft_mm2"] == pytest.approx(4 * 60 * 5 + 4 * 20 * 20)
    assert r.data["wall_min_mm"] == pytest.approx(5.0)
    radius, at = r.data["peaks"]["rows"][0]
    assert radius == pytest.approx(10, abs=r.data["voxel_mm"])
    assert math.hypot(*at[:2]) <= r.data["voxel_mm"] and 10 <= at[2] <= 15
    assert any(f.code == "CASTING_HOT_SPOT" for f in r.findings)
    plate = run("casting", model="fixture:box:x_mm=40,y_mm=60,z_mm=3", min_draft_deg=0)
    assert plate.data["hot_spots"] == 0 and plate.data["area_below_draft_mm2"] == 0
    thin = run("casting", model="fixture:box:x_mm=40,y_mm=60,z_mm=2")
    assert any(f.code == "CASTING_WALL" for f in thin.findings)


def test_dmls():
    data = run("dmls").data
    assert data["overhang_mm2"] == 0 and data["unsupported_downskin_mm2"] == 0
    assert data["layer_mm"] == 0.04 and data["layers"] == 375
    stem = md.Manifold.cube((10, 20, 10))
    cap = md.Manifold.cube((20, 20, 4)).translate((0, 0, 10))
    part = MeshModel.from_manifold(stem + cap, feature="part")

    def support(w):
        return MeshModel.from_manifold(md.Manifold.cube((w, 20, 10)).translate((10, 0, 0)), feature="brace")

    bare = run("dmls", model=part)
    half = run("dmls", model=part, supports=support(5))
    covered = run("dmls", model=part, supports=support(10))
    assert bare.data["overhang_mm2"] == pytest.approx(200)
    assert bare.data["unsupported_downskin_mm2"] == pytest.approx(200)
    assert half.data["unsupported_downskin_mm2"] == pytest.approx(100, abs=3)
    assert covered.data["overhang_mm2"] == pytest.approx(200)
    assert covered.data["unsupported_downskin_mm2"] == 0
    assert bare.findings[0].code == "DMLS_DOWN_SKIN"
    assert not covered.findings and covered.verdict == "pass"
    with pytest.raises(CadError) as err:
        run("dmls", model=part, supports=part)
    assert err.value.code == "E_PARAM_CONFLICT"
    with profile("printer", "limited", {"inherits": "dmls_generic", "bed_mm": [10, 20, 10]}) as ref:
        assert not run("dmls", model=part, printer=ref).data["fits_bed"]


def test_mjf():
    proxy = envelope("check.mjf", **acceptance("check.mjf")[0].params)
    assert proxy["verdict"] == "fail" and any(w["code"] == "W_ESTIMATE" for w in proxy["warn"])
    printer = "printer:mjf_generic_pa12"
    sealed = run("mjf", printer=printer)
    assert sealed.data["trapped_powder_volume_mm3"] == pytest.approx(4 * math.pi * 8**3 / 3, rel=0.02)
    assert sealed.data["escape_holes"] == 0 and sealed.data["cavities"] == 1
    assert "MJF_TRAPPED" in {f.code for f in sealed.findings}
    shell = fixture_model("hollow_sphere")[0]
    hole = MeshModel.from_manifold(md.Manifold.cylinder(30, 3, 3, 48).translate((0, 0, -5)), feature="bore")
    vented = shell.boolean(hole, "cut", feature="drill")
    clear = run("mjf", printer=printer, model=vented)
    assert clear.data["escape_holes"] == 2 and clear.data["trapped_powder_volume_mm3"] == 0
    narrowed = run("mjf", printer=printer, model=vented, opening_loss_mm=2)
    assert narrowed.data["escape_holes"] == 0 and narrowed.data["trapped_powder_volume_mm3"] > 0


def test_thermoform():
    r = run("thermoform")
    assert r.data["draw_ratio"] == 3 and r.data["uniform_thickness_ratio"] == pytest.approx(1 / 3)
    assert 0 < r.data["min_thickness_ratio"] < 1 / 3
    assert np.isfinite(r.data["thinnest_at_mm"]).all()
    assert r.verdict == "warn" and r.method == "estimate"
    small = run("thermoform", sheet_mm=[99, 99])
    assert not small.data["fits_blank"] and small.verdict == "fail"
    assert run("thermoform", draw_ratio_max=2.9).verdict == "fail"
    stem = md.Manifold.cube((10, 20, 10))
    head = md.Manifold.cube((20, 20, 4)).translate((0, 0, 10))
    ledge = run("thermoform", model=MeshModel.from_manifold(stem + head, feature="mould"))
    assert ledge.data["undercut_mm2"] == pytest.approx(200)
    assert ledge.findings[0].code == "THERMOFORM_UNDERCUT"


def test_weld():
    r = run("weld")
    assert r.verdict == "fail" and r.data["gap_max_mm"] == pytest.approx(1.5)
    assert r.data["access_ok"] and r.findings[0].code == "WELD_GAP"
    clear = run("weld", max_gap_mm=2)
    assert clear.verdict == "pass"
    pair = {"type": "fillet", "a": "base.top", "b": "web.bottom"}
    model = fixture_model("t_joint")[0]
    for x in (-16, 13):
        barrier = MeshModel.from_manifold(md.Manifold.cube((3, 45, 38)).translate((x, -22, 5)), feature="block")
        model = model.boolean(barrier, "union", feature="add")
        status = run("weld", model=model, welds=[pair], max_gap_mm=2)
        assert status.data["access_ok"] == (x < 0)
        both = run("weld", model=model, welds=[{**pair, "side": "both"}], max_gap_mm=2)
        assert both.verdict == "fail" and any(f.code == "WELD_ACCESS" for f in both.findings)
    assert run("weld", model="fixture:t_joint:gap_mm=0.25").data["gap_max_mm"] == pytest.approx(0.25)


@pytest.mark.parametrize(
    "op,params",
    [
        ("cnc5", {"tilt_max_deg": 91}),
        ("cnc5", {"machine": "machine:cnc_3axis_generic"}),
        ("cnc5", {"step_deg": 0}),
        ("turning", {"axis": [0, 0, 0]}),
        ("casting", {"min_wall_mm": 0}),
        ("casting", {"hot_spot_factor": -1}),
        ("dmls", {"printer": "printer:fdm_generic_0.4"}),
        ("mjf", {"printer": "printer:fdm_generic_0.4"}),
        ("mjf", {"required_openings": 0}),
        ("thermoform", {"sheet_mm": [0, 10]}),
        ("thermoform", {"draw_ratio_max": -1}),
        ("weld", {"welds": []}),
        ("weld", {"welds": [{"a": "base.top", "b": "base.top"}]}),
        ("weld", {"welds": [{"a": "web.bottom", "b": "base.top", "type": "unknown"}]}),
    ],
)
def test_invalid_process(op, params):
    with pytest.raises(CadError) as err:
        run(op, **params)
    assert err.value.code != "E_INTERNAL"
