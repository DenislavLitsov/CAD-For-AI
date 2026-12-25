"""Acceptance tests of check.fdm (section 8.11): overhangs, islands, thin walls, sparse cores, bridges, gaps and the
bed fit, each with its analytic value in the docstring and a negative control (a known-bad model fails the check,
its repaired version passes). Mesh expectations are polygon-exact; tolerances come from the declared accuracy."""

from __future__ import annotations

import math
from typing import Any

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.testing import call, envelope, fixture_model, polygon, profile


def _box(feature: str, lo: tuple[float, float, float], size: tuple[float, float, float]) -> MeshModel:
    return MeshModel.from_manifold(m3d.Manifold.cube(size).translate(lo), feature=feature, roles_by_normal=True)


def _check(result: object, check_id: str) -> object:
    found = [c for c in result.checks if c.id == check_id]  # type: ignore[attr-defined]
    assert found, f"no check {check_id}"
    return found[0]


def _codes(result: object) -> list[str]:
    return [f.code for f in result.findings]  # type: ignore[attr-defined]


# --- overhangs -----------------------------------------------------------------------------------------------------


def test_inverted_frustum_overhang() -> None:
    """chamfer_block: an inverted frustum from r0 = 5 at the bed out to R = 10. Its surface makes angle_deg with the
    bed, i.e. 90 - angle_deg with the vertical. Flaring at 40 deg from vertical (angle_deg 50) is within the 45 deg
    rule: overhang 0. Flaring at 50 deg (angle_deg 40) is steep everywhere: the projected flare is the annulus
    between the 64-gons r 10 and r 5, n/2 sin(2 pi/n) (R^2 - r0^2) = 235.2411 (polygon-exact), +- 1 %, one
    FDM_OVERHANG place named by the chamfer face (anchored on the ring, not on its axis)."""
    ok = call("check.fdm", model="fixture:chamfer_block:angle_deg=50,segments=64")
    assert ok.data["overhang_mm2"] == 0.0
    assert _check(ok, "fdm.overhang_mm2").status == "pass"
    steep = call("check.fdm", model="fixture:chamfer_block:angle_deg=40,segments=64")
    annulus = polygon(64).area_mm2(10.0) - polygon(64).area_mm2(5.0)
    assert steep.data["overhang_mm2"] == pytest.approx(annulus, rel=0.01)
    assert _check(steep, "fdm.overhang_mm2").status == "warn"
    over = [f for f in steep.findings if f.code == "FDM_OVERHANG"]
    assert len(over) == 1 and over[0].ref == "chamfer_block.chamfer"
    assert over[0].size == pytest.approx(annulus, rel=0.01)


@pytest.mark.brep
def test_inverted_frustum_overhang_brep() -> None:
    """The exact B-rep frustum flaring at 50 deg: overhang_mm2 = pi (10^2 - 5^2) = 235.619 +- 1 % (tessellated at
    tess_tol_mm, method tess)."""
    res = call("check.fdm", model="fixture:chamfer_block:angle_deg=40,kernel=brep")
    assert res.data["overhang_mm2"] == pytest.approx(math.pi * 75.0, rel=0.01)
    assert res.method == "tess"
    over = [f for f in res.findings if f.code == "FDM_OVERHANG"]
    assert len(over) == 1 and over[0].ref == "chamfer_block.chamfer"


def test_sphere_overhang_is_the_projected_cap() -> None:
    """A sphere R10 on the bed: the surface steeper than 45 deg is the cap below polar angle 45 deg, whose projection
    is the disc of radius R sin 45 deg: overhang_mm2 = pi (R sin 45)^2 = 50 pi = 157.08 +- 2 % (projected; the
    bed-supported first layer counts, its surface is steep)."""
    res = call("check.fdm", model="fixture:sphere:r_mm=10")
    assert res.data["overhang_mm2"] == pytest.approx(math.pi * 50.0, rel=0.02)
    assert res.data["layers"] == 100


@pytest.mark.parametrize("segments", [12, 24, 64])
def test_chamfer_45_raises_no_overhang(segments: int) -> None:
    """A 45 deg chamfer moves exactly one layer height per layer at every polygon vertex, so each layer lies inside
    the previous one offset by h tan 45 deg: overhang_mm2 = 0 and the verdict passes for 12, 24 and 64 segments
    (the 12-gon's facets lean atan(1 / cos 15 deg) = 45.993 deg, the artifact of R-check-0001)."""
    model, exact = fixture_model("chamfer_block", angle_deg=45, segments=segments)
    if segments == 12:
        assert exact["chamfer_angle_deg"] == pytest.approx(45.993, abs=1e-3)
    res = call("check.fdm", model=model)
    assert res.data["overhang_mm2"] == 0.0
    assert res.verdict == "pass"


@pytest.mark.brep
def test_chamfer_45_brep_raises_no_overhang() -> None:
    """The exact 45 deg B-rep chamfer, tessellated: overhang_mm2 = 0, verdict pass (as the meshes)."""
    res = call("check.fdm", model="fixture:chamfer_block:kernel=brep")
    assert res.data["overhang_mm2"] == 0.0 and res.verdict == "pass"


# --- islands and thin walls ----------------------------------------------------------------------------------------


def test_t_bar_has_one_island_at_the_bar_underside() -> None:
    """fixture:t_bar: a 40 x 10 bar on a 1 x 10 stem. The bar's first layer rests on the stem with 10 / 400 = 2.5 %
    of its area, under the 3 % rule: one island of 400 mm2 at the bar's underside (ref bar.bottom). The repaired T
    (stem 4 mm: 40 / 400 = 10 %) has no island."""
    model, exact = fixture_model("t_bar")
    res = call("check.fdm", model=model)
    assert res.data["islands"] == 1
    island = [f for f in res.findings if f.code == "FDM_ISLAND"]
    assert len(island) == 1
    assert island[0].ref == "bar.bottom"
    assert island[0].size == pytest.approx(exact["island_mm2"], rel=1e-6)
    assert island[0].at[2] == pytest.approx(10.1, abs=1e-9)
    assert _check(res, "fdm.islands").status == "fail"
    repaired = call("check.fdm", model="fixture:t_bar:stem_mm=4")
    assert repaired.data["islands"] == 0
    assert _check(repaired, "fdm.islands").status == "pass"


def test_thin_walls_by_line_count() -> None:
    """Free-standing walls 20 mm long, 10 mm high, line width 0.45. An opening of radius line/2 = 0.225 removes
    walls narrower than 0.45, one of radius 0.45 walls narrower than 0.9: the 0.6 mm wall is in thin_under_2lines
    (projected area 0.6 x 20 = 12) and not in thin_under_1line; the 1.0 mm wall in neither; a 0.3 mm wall in both
    (6 mm2) and fails."""
    w06 = call("check.fdm", model=_box("wall", (-0.3, -10.0, 0.0), (0.6, 20.0, 10.0)))
    assert w06.data["thin_under_1line_mm2"] == 0.0
    assert w06.data["thin_under_2lines_mm2"] == pytest.approx(12.0, abs=0.01)
    assert _check(w06, "fdm.thin_under_2lines_mm2").status == "warn"
    assert _check(w06, "fdm.thin_under_1line_mm2").status == "pass"
    w10 = call("check.fdm", model=_box("wall", (-0.5, -10.0, 0.0), (1.0, 20.0, 10.0)))
    assert w10.data["thin_under_1line_mm2"] == 0.0 and w10.data["thin_under_2lines_mm2"] == 0.0
    w03 = call("check.fdm", model=_box("wall", (-0.15, -10.0, 0.0), (0.3, 20.0, 10.0)))
    assert w03.data["thin_under_1line_mm2"] == pytest.approx(6.0, abs=0.01)
    assert _check(w03, "fdm.thin_under_1line_mm2").status == "fail"


# --- sparse cores --------------------------------------------------------------------------------------------------


def test_neck_sparse_core_predicted_fill() -> None:
    """fixture:neck: a 5.6 mm round neck (64-gon, r 2.8) between a 16 mm base and a 45 deg flared head. Wall band
    w = 0.42 + (2 - 1) 0.45 = 0.87; the core is the 64-gon of apothem 2.8 cos(pi/64) - 0.87, area
    n (a - w)^2 tan(pi/n) = 11.671; fill = (A - core + 0.15 core) / A = 0.5966 with A = n/2 r^2 sin(2 pi/n) =
    24.591 (circle: 0.596, appendix B), +- 0.01. The finding carries a solid_zone fix along the neck axis +z."""
    model, exact = fixture_model("neck")
    res = call("check.fdm", model=model)
    assert res.data["predicted_fill_min_ratio"] == pytest.approx(0.596, abs=0.01)
    assert res.data["predicted_fill_min_ratio"] == pytest.approx(exact["fill_2walls_ratio"], abs=1e-3)
    assert res.data["sparse_core_area_mm2"] == pytest.approx(11.671, abs=0.01)
    cores = [f for f in res.findings if f.code == "FDM_SPARSE_CORE"]
    assert len(cores) == 1 and cores[0].ref == "neck.wall"
    assert cores[0].fix["op"] == "model.intent"
    zone = cores[0].fix["with"]
    assert zone["kind"] == "solid_zone" and zone["targets"] == ["neck.wall"]
    assert zone["params"]["direction"] == [0.0, 0.0, 1.0]
    assert cores[0].z_mm[0] == pytest.approx(4.1) and cores[0].z_mm[1] == pytest.approx(9.9)
    assert _check(res, "fdm.predicted_fill_min_ratio").status == "warn"


def test_neck_more_walls() -> None:
    """The negative control: with 5 walls, w = 0.42 + 4 x 0.45 = 2.22, the core apothem is 0.577 and the fill
    (A - core + 0.15 core) / A = 0.964 >= 0.9: no FDM_SPARSE_CORE, the check passes. With 4 walls (w = 1.77) the
    same formula gives 0.885 < 0.9, still a sparse core (the criterion's "walls=4 passes" contradicts the stated
    formula, see impl notes); a slicer solid-infill threshold infill.solid_below_mm2 = 5 > core 3.31 prints it solid."""
    with profile("printer", "five_walls", {"inherits": "fdm_generic_0.4", "walls": 5}) as five:
        res5 = call("check.fdm", model="fixture:neck", printer=five)
    assert res5.data["predicted_fill_min_ratio"] == pytest.approx(0.964, abs=0.005)
    assert "FDM_SPARSE_CORE" not in _codes(res5)
    assert _check(res5, "fdm.predicted_fill_min_ratio").status == "pass"
    with profile("printer", "four_walls", {"inherits": "fdm_generic_0.4", "walls": 4}) as four:
        res4 = call("check.fdm", model="fixture:neck", printer=four)
    assert res4.data["predicted_fill_min_ratio"] == pytest.approx(0.885, abs=0.005)
    assert "FDM_SPARSE_CORE" in _codes(res4)
    solid = {"inherits": "fdm_generic_0.4", "walls": 4, "infill": {"solid_below_mm2": 5.0}}
    with profile("printer", "four_walls_solid", solid) as four_solid:
        res4s = call("check.fdm", model="fixture:neck", printer=four_solid)
    assert res4s.data["predicted_fill_min_ratio"] == pytest.approx(1.0)
    assert "FDM_SPARSE_CORE" not in _codes(res4s)


def test_no_neck_in_a_plain_box() -> None:
    """A box has a constant section with free ends: no column narrows and widens again, so no neck and no sparse
    core is reported (predicted_fill_min_ratio null), however sparse its core is."""
    res = call("check.fdm", model="fixture:box:x_mm=20,y_mm=20,z_mm=20")
    assert res.data["predicted_fill_min_ratio"] is None
    assert res.data["sparse_core_area_mm2"] == 0.0
    assert res.verdict == "pass"


# --- bridges, gaps, bed ---------------------------------------------------------------------------------------------


def _roof() -> MeshModel:
    walls = _box("wall_l", (-10.0, -10.0, 0.0), (5.0, 20.0, 10.0))
    return walls.boolean(
        [_box("wall_r", (5.0, -10.0, 0.0), (5.0, 20.0, 10.0)), _box("roof", (-10.0, -10.0, 10.0), (20.0, 20.0, 2.0))],
        "union",
        feature="u",
    )


def test_roof_bridge_span() -> None:
    """A roof over two walls 10 mm apart: the roof's first layer is unsupported across the gap and anchored on both
    walls; its farthest point lies 5 mm from either wall, so bridge_max_span_mm = 2 x 5 = 10.0 +- one line width
    (0.45). Against bridge_max_mm 5 it warns (FDM_BRIDGE); against 12 it passes."""
    res = call("check.fdm", model=_roof())
    assert res.data["bridge_max_span_mm"] == pytest.approx(10.0, abs=0.45)
    short = call("check.fdm", model=_roof(), bridge_max_mm=5.0)
    assert _check(short, "fdm.bridge_max_span_mm").status == "warn" and "FDM_BRIDGE" in _codes(short)
    long = call("check.fdm", model=_roof(), bridge_max_mm=12.0)
    assert _check(long, "fdm.bridge_max_span_mm").status == "pass" and "FDM_BRIDGE" not in _codes(long)


def _gap_pair(gap_top: float) -> MeshModel:
    lower = _box("lower", (-5.0, -5.0, 0.0), (10.0, 10.0, 1.95))
    upper = _box("upper", (-5.0, -5.0, gap_top), (10.0, 10.0, 1.75))
    return lower.boolean(upper, "union", feature="pair")


def test_z_gap_counts_empty_mid_planes() -> None:
    """Body lower ends at z 1.95, body upper starts at 2.25 (a 0.3 mm gap). At 0.2 mm layers the mid-planes are
    1.9 (lower), 2.1 (empty) and 2.3 (upper): z_gap_min_layers = 1, which fails z_gap_layers=2. Two empty mid-planes
    above 1.95 need the upper body above 2.3: the fix raises the gap to 2.3 - 1.95 = 0.35 (rounded up: 0.36). The
    repaired gap (upper from 2.45) leaves 2.1 and 2.3 empty: 2 layers, the check passes."""
    res = call("check.fdm", model=_gap_pair(2.25))
    assert res.data["z_gap_min_layers"] == 1
    assert _check(res, "fdm.z_gap_min_layers").status == "fail"
    gap = [f for f in res.findings if f.code == "FDM_Z_GAP"]
    assert len(gap) == 1 and gap[0].value == 1 and gap[0].limit == 2
    assert gap[0].fix == {"param": "gap_mm", "value": 0.36}
    repaired = call("check.fdm", model=_gap_pair(2.45))
    assert repaired.data["z_gap_min_layers"] == 2
    assert _check(repaired, "fdm.z_gap_min_layers").status == "pass"


def test_z_gap_between_other_bodies_is_not_counted() -> None:
    """With between set to two other bodies (c_body and d_body, far from the pair), only their gaps count: the
    1-layer gap between lower and upper is not reported (z_gap_min_layers null, no FDM_Z_GAP)."""
    pair = _gap_pair(2.25)
    quad = pair.boolean(
        [_box("c_body", (30.0, -5.0, 0.0), (5.0, 5.0, 5.0)), _box("d_body", (50.0, -5.0, 0.0), (5.0, 5.0, 5.0))],
        "union",
        feature="quad",
    )
    res = call("check.fdm", model=quad, between=["c_body.top", "d_body.top"])
    assert res.data["z_gap_min_layers"] is None
    assert "FDM_Z_GAP" not in _codes(res)
    counted = call("check.fdm", model=quad)
    assert counted.data["z_gap_min_layers"] == 1


def test_xy_gap_against_pip_radial() -> None:
    """fixture:two_boxes: two 10 mm cubes gap_mm apart in x, named box_a and box_b. At 0.3 mm the in-layer gap is
    below the printer's fit.pip_radial_mm 0.35: xy_gap_min_mm = 0.3 fails with FDM_GAP_FUSE (value 0.3, limit
    0.35); at 0.4 mm the xy gap check passes and no FDM_GAP_FUSE is reported."""
    bad = call("check.fdm", model="fixture:two_boxes:gap_mm=0.3")
    assert bad.data["xy_gap_min_mm"] == pytest.approx(0.3, abs=1e-3)
    assert _check(bad, "fdm.xy_gap_min_mm").status == "fail"
    fuse = [f for f in bad.findings if f.code == "FDM_GAP_FUSE"]
    assert fuse and fuse[0].value == pytest.approx(0.3, abs=1e-3) and fuse[0].limit == pytest.approx(0.35)
    good = call("check.fdm", model="fixture:two_boxes:gap_mm=0.4")
    assert good.data["xy_gap_min_mm"] == pytest.approx(0.4, abs=1e-3)
    assert _check(good, "fdm.xy_gap_min_mm").status == "pass"
    assert "FDM_GAP_FUSE" not in _codes(good)


def test_first_layer_gap_against_elephant_foot() -> None:
    """First-layer pieces closer than elephant_foot_mm + the outer line (0.15 + 0.42 = 0.57) merge: two cubes 0.4
    apart warn (FDM_FIRST_LAYER_GAP), 1.0 apart pass; the contact area is 2 x 100 mm2."""
    close = call("check.fdm", model="fixture:two_boxes:gap_mm=0.4")
    assert close.data["first_layer_gap_min_mm"] == pytest.approx(0.4, abs=1e-3)
    assert _check(close, "fdm.first_layer_gap_min_mm").status == "warn"
    apart = call("check.fdm", model="fixture:two_boxes:gap_mm=1")
    assert _check(apart, "fdm.first_layer_gap_min_mm").status == "pass"
    assert apart.data["first_layer_contact_mm2"] == pytest.approx(200.0, abs=1e-6)


def test_bar_bed_fit_rotation() -> None:
    """A 300 x 40 bar on a 250 x 250 bed does not fit as placed; rotated by t its extents are 300 cos t + 40 sin t
    and 300 sin t + 40 cos t, both <= 250 for t in [41.9, 48.1] deg; the clearance is largest at 45 deg (240.4 mm):
    fits_bed false, fits_bed_rotated_deg 45. A 200 x 40 bar fits as placed."""
    with profile("printer", "bed250", {"inherits": "fdm_generic_0.4", "bed_mm": [250, 250, 250]}) as bed:
        res = call("check.fdm", model="fixture:box:x_mm=300,y_mm=40,z_mm=5", printer=bed)
        fits = call("check.fdm", model="fixture:box:x_mm=200,y_mm=40,z_mm=5", printer=bed)
    assert res.data["fits_bed"] is False and res.data["fits_bed_rotated_deg"] == 45.0
    assert _check(res, "fdm.fits_bed").status == "fail" and "FDM_BED_FIT" in _codes(res)
    assert fits.data["fits_bed"] is True and _check(fits, "fdm.fits_bed").status == "pass"


def test_floating_body_is_off_the_bed() -> None:
    """The upper body of the gap pair starts 2.25 mm above the bed: bodies_off_bed = 1 (FDM_OFF_BED size 2.25) and
    its first layer is an island; a single body on the bed has none."""
    res = call("check.fdm", model=_gap_pair(2.25))
    assert res.data["bodies"] == 2 and res.data["bodies_off_bed"] == 1
    off = [f for f in res.findings if f.code == "FDM_OFF_BED"]
    assert off and off[0].size == pytest.approx(2.25)
    assert call("check.fdm", model="fixture:cube").data["bodies_off_bed"] == 0


def test_place_false_keeps_the_model_where_it_is() -> None:
    """With place=false the bed is z = 0 as modelled: a cube lifted to z 5..15 has 75 layers of 0.2 mm (15 / 0.2),
    the first 25 empty, and it is off the bed; a cube reaching 1 mm below the bed gives FDM_BELOW_BED."""
    lifted = _box("cube", (-5.0, -5.0, 5.0), (10.0, 10.0, 10.0))
    res = call("check.fdm", model=lifted, place=False)
    assert res.data["layers"] == 75 and res.data["bodies_off_bed"] == 1
    sunk = _box("cube", (-5.0, -5.0, -1.0), (10.0, 10.0, 10.0))
    assert "FDM_BELOW_BED" in _codes(call("check.fdm", model=sunk, place=False))
    assert call("check.fdm", model=sunk).data["layers"] == 50


def test_layer_plan_from_a_toolpath(ws: object) -> None:
    """layer_plan="gcode:<ref>" slices at the heights the toolpath was printed at: extrusion moves at z 0.3, 0.6,
    ..., 3.0 give a 0.3 mm plan, so a 3 mm cube has 3 / 0.3 = 10 layers (15 at the profile's 0.2 mm)."""
    import cad_for_ai as cad
    from cad_for_ai.kernel.toolpath import ToolpathModel

    tops = 0.3 * np.arange(1, 11)
    n = len(tops)
    cols = {
        "layer": np.arange(n),
        "x0_mm": np.zeros(n),
        "y0_mm": np.zeros(n),
        "x1_mm": np.ones(n),
        "y1_mm": np.zeros(n),
        "z0_mm": tops,
        "z1_mm": tops,
        "feature": np.ones(n),
        "run": np.zeros(n),
        "object": np.zeros(n),
        "feed_mm_s": np.full(n, 40.0),
        "kind": np.ones(n),
        "e_mm3": np.full(n, 0.1),
        "width_mm": np.full(n, 0.45),
        "height_mm": np.full(n, 0.3),
    }
    ref = cad.save(ToolpathModel(cols=cols, header={"process": "fdm"}), "tp")
    res = call("check.fdm", model="fixture:cube:size_mm=3", layer_plan=f"gcode:{ref}")
    assert res.data["layers"] == 10
    assert call("check.fdm", model="fixture:cube:size_mm=3").data["layers"] == 15


def test_errors_name_the_parameter() -> None:
    """An unknown layer plan and a resin printer give usage errors naming the parameter, with a retry or fix."""
    from cad_for_ai.core.errors import CadError

    with pytest.raises(CadError) as info:
        call("check.fdm", model="fixture:cube", layer_plan="fast")
    assert info.value.code == "E_PARAM_RANGE" and info.value.retry == {"layer_plan": "profile"}
    with pytest.raises(CadError) as info:
        call("check.fdm", model="fixture:cube", printer="printer:sla_generic_msla")
    assert info.value.param == "printer" and "check.sla" in info.value.fix


def test_envelope_within_budget() -> None:
    """The neck example renders within the 600-token budget with the finding and its fix."""
    import json

    from cad_for_ai.core.render import estimate_tokens

    env = envelope("check.fdm", model="fixture:neck")
    assert env["findings"]["top"][0]["code"] == "FDM_SPARSE_CORE"
    assert estimate_tokens(json.dumps(env, separators=(",", ":"))) <= 600


# --- review fixes ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("side", [0.2, 0.3, 0.4])
def test_thin_pins_count_whole(side: float) -> None:
    """A free-standing square pin side x side, 5 mm high, is narrower than one 0.45 line (and two): the opening
    removes every section whole, so thin_under_1line_mm2 = thin_under_2lines_mm2 = side^2 (projected), never a speck,
    and the check fails. A 0.3 x 0.6 fin likewise gives 0.18 in both."""
    pin = _box("pin", (-side / 2, -side / 2, 0.0), (side, side, 5.0))
    res = call("check.fdm", model=pin)
    assert res.data["thin_under_1line_mm2"] == pytest.approx(side * side, abs=0.01)
    assert res.data["thin_under_2lines_mm2"] >= res.data["thin_under_1line_mm2"] - 1e-9
    assert _check(res, "fdm.thin_under_1line_mm2").status == "fail"
    fin = call("check.fdm", model=_box("fin", (0.0, 0.0, 0.0), (0.3, 0.6, 5.0)))
    assert fin.data["thin_under_1line_mm2"] == pytest.approx(0.18, abs=0.01)
    assert fin.data["thin_under_2lines_mm2"] == pytest.approx(0.18, abs=0.01)


def test_gaps_between_bodies_of_one_name() -> None:
    """Two 10 mm cubes 0.1 apart that share one feature name (one STL, one boolean of two primitives) are still two
    bodies: xy_gap_min_mm 0.1 < pip_radial_mm 0.35 fails with FDM_GAP_FUSE; names do not decide which pairs count.
    Likewise the z gap pair (1.95 / from 2.25, mid-planes 1.9, 2.1, 2.3) made of one feature: z_gap_min_layers 1."""
    a = m3d.Manifold.cube((10.0, 10.0, 10.0)).translate((-10.05, -5.0, 0.0))
    b = m3d.Manifold.cube((10.0, 10.0, 10.0)).translate((0.05, -5.0, 0.0))
    res = call("check.fdm", model=MeshModel.from_manifold(a + b, feature="pair"))
    assert res.data["bodies"] == 2
    assert res.data["xy_gap_min_mm"] == pytest.approx(0.1, abs=1e-3)
    assert "FDM_GAP_FUSE" in _codes(res) and res.verdict == "fail"
    lower = m3d.Manifold.cube((10.0, 10.0, 1.95)).translate((-5.0, -5.0, 0.0))
    upper = m3d.Manifold.cube((10.0, 10.0, 1.75)).translate((-5.0, -5.0, 2.25))
    stack = call("check.fdm", model=MeshModel.from_manifold(lower + upper, feature="stack"))
    assert stack.data["z_gap_min_layers"] == 1 and "FDM_Z_GAP" in _codes(stack)


def test_body_no_layer_cuts_does_not_print() -> None:
    """A 0.05 mm plate beside a 10 mm cube: the layer plan's mid-planes are 0.1, 0.3, ... above the bed, none inside
    the plate (0 to 0.05), so it prints nothing: FDM_NO_LAYER (size 0.05, its height), verdict fail. A 0.12 mm plate
    is cut at 0.1 and prints."""
    cube = _box("cube", (0.0, 0.0, 0.0), (10.0, 10.0, 10.0))
    for h, prints in ((0.05, False), (0.12, True)):
        plate = _box("plate", (15.0, 0.0, 0.0), (20.0, 20.0, h))
        res = call("check.fdm", model=cube.boolean(plate, "union", feature="pair"))
        found = [f for f in res.findings if f.code == "FDM_NO_LAYER"]
        if prints:
            assert not found
        else:
            assert len(found) == 1 and found[0].size == pytest.approx(h) and res.verdict == "fail"


@pytest.mark.parametrize(("over", "layers"), [(0.0006, 38), (0.05, 38), (0.099, 38), (0.11, 39), (0.19, 39)])
def test_what_ends_below_the_middle_of_a_layer_is_not_judged(over: float, layers: int) -> None:
    """A round bar of radius 3.8 on a foot, its top a little over the 38 full layers of 0.2 mm (7.6 mm). Slicers cut
    layer 39 at 7.7 mm: a bar that ends below has none, and the sliver above 7.6 mm is no thin wall. From there on the
    layer is there, and what it prints is wider than a line."""
    top = 7.6 + over
    bar = m3d.Manifold.cylinder(12, 3.8, 3.8, 256).rotate((90, 0, 0)).translate((0, 6, top - 3.8))
    foot = m3d.Manifold.cube((7.6, 12, top - 3.8)).translate((-3.8, -6, 0))
    res = call("check.fdm", model=MeshModel.from_manifold(bar + foot, feature="knuckle"))
    assert res.data["layers"] == layers
    assert res.data["thin_under_1line_mm2"] == 0 and "FDM_THIN_1LINE" not in _codes(res)


@pytest.mark.parametrize("over", [0.0006, 0.003, 0.012, 0.05, 0.095])
def test_a_round_top_beside_something_higher_is_no_thin_wall(over: float) -> None:
    """The bar again, now beside a 12 mm block, so that the layers go on above it. Its top lies just over the middle of
    layer 39 (7.7 mm), where the bar is only 0.14 mm wide for 0.0006 mm. A quarter of a layer lower it is 1.2 mm wide:
    the bar gets lower there by less than a layer, and no wall is missing."""
    top = 7.7 + over
    bar = m3d.Manifold.cylinder(12, 3.8, 3.8, 256).rotate((90, 0, 0)).translate((0, 6, top - 3.8))
    foot = m3d.Manifold.cube((7.6, 12, top - 3.8)).translate((-3.8, -6, 0))
    block = m3d.Manifold.cube((10, 12, 12)).translate((3.8, -6, 0))
    res = call("check.fdm", model=MeshModel.from_manifold(bar + foot + block, feature="knuckle"))
    assert res.data["thin_under_1line_mm2"] == 0 and res.data["thin_under_2lines_mm2"] == 0
    assert not {"FDM_THIN_1LINE", "FDM_THIN_2LINES"} & set(_codes(res))


@pytest.mark.parametrize("plate_mm", [2.0, 2.04, 2.07, 2.099, 2.15])
def test_raised_lines_of_one_layer_are_still_too_thin(plate_mm: float) -> None:
    """Letters of one layer height on a plate: a stroke of 0.3 mm does not print, and it ends in its layer like a round
    top does. So does a 0.3 mm web of three layers. A stroke of 1.2 mm is wide enough. That holds wherever the top of
    the plate lies in its layer, also just under the cut (2.1 mm), where a little lower all is wide."""
    plate = m3d.Manifold.cube((20, 10, plate_mm))
    for width, high, thin in ((0.3, 0.2, True), (0.3, 0.6, True), (1.2, 0.2, False)):
        stroke = m3d.Manifold.cube((8, width, high + 0.5)).translate((5, 4, plate_mm - 0.5))
        res = call("check.fdm", model=MeshModel.from_manifold(plate + stroke, feature="sign"))
        assert ("FDM_THIN_1LINE" in _codes(res)) is thin, (width, high)
        assert res.data["thin_under_1line_mm2"] == pytest.approx(8 * width if thin else 0, abs=0.01)


@pytest.mark.parametrize("over", [0.002, 0.02, 0.045])
def test_a_raised_line_that_just_reaches_the_cut_is_too_thin(over: float) -> None:
    """The stroke ends a little over the middle of its layer (2.1 mm), beside a block that goes on above. A quarter of
    a layer higher it is gone, like the tip of a round top. But a quarter lower it is just as thin: a wall that does not
    print, 8 x 0.3 mm. One of 1.2 mm is wide enough."""
    plate = m3d.Manifold.cube((20, 10, 2)) + m3d.Manifold.cube((4, 10, 6))
    for width, thin in ((0.3, True), (1.2, False)):
        stroke = m3d.Manifold.cube((8, width, 1.1 + over)).translate((8, 4, 1))
        res = call("check.fdm", model=MeshModel.from_manifold(plate + stroke, feature="sign"))
        assert ("FDM_THIN_1LINE" in _codes(res)) is thin
        assert res.data["thin_under_1line_mm2"] == pytest.approx(8 * width if thin else 0, abs=0.01)


def test_many_thin_pins_take_no_more_sections_than_a_few(monkeypatch: pytest.MonkeyPatch) -> None:
    """Slanted pins of 0.36 mm: every layer holds other thin pieces, and to tell the tip of a round top from a wall two
    more sections of a layer are enough for all of them. One for each piece made a brush of 225 pins take 87 s."""
    from cad_for_ai.lib.printcheck.fdm import Layers

    cut = Layers.section_at
    heights: list[float] = []
    monkeypatch.setattr(Layers, "section_at", lambda self, z: (heights.append(z), cut(self, z))[1])

    def brush(n: int) -> tuple[int, float]:
        pin = m3d.Manifold.cylinder(4, 0.18, 0.18, 8).rotate((12, 0, 0))
        pins = m3d.Manifold.batch_boolean(
            [pin.translate((2 * i, 2 * j, 0.5)) for i in range(n) for j in range(n)], m3d.OpType.Add
        )
        solid = m3d.Manifold.cube((2 * n + 2, 2 * n + 4, 1)).translate((-2, -3, 0)) + pins
        heights.clear()
        res = call("check.fdm", model=MeshModel.from_manifold(solid, feature="brush"))
        return len(heights), res.data["thin_under_1line_mm2"]

    (few, four), (many, thirty_six) = brush(2), brush(6)
    assert 0 < few == many
    assert thirty_six == pytest.approx(9 * four, rel=0.01) and four > 1


@pytest.mark.parametrize(("sheet_mm", "prints"), [(0.05, False), (0.09, False), (0.12, True), (0.2, True)])
def test_a_thin_sheet_is_judged_alone_as_beside_a_block(sheet_mm: float, prints: bool) -> None:
    """The first layer is cut at 0.1 mm. A sheet that ends below prints nothing, alone or next to a 10 mm cube, and the
    summary says so."""
    sheet = m3d.Manifold.cube((20, 20, sheet_mm))
    cube = m3d.Manifold.cube((10, 10, 10)).translate((30, 0, 0))
    for solid in (sheet, sheet + cube):
        res = call("check.fdm", model=MeshModel.from_manifold(solid, feature="sheet"))
        assert ("FDM_NO_LAYER" in _codes(res)) is not prints and (res.verdict == "fail") is not prints
        assert ("1 body prints nothing" in res.summary) is not prints


def test_gentle_neck_is_a_neck() -> None:
    """An hourglass column: two 64-gon cones meeting at a waist of r 2.8 (the neck fixture's 5.6 mm) that widen
    linearly to r 2.9 at +-4 mm (area +7.3 %) and on to r 6, on a 14 x 14 x 3 base. The waist is a local minimum of
    the section over +-4 mm however gently it widens (8.11), so its fill (A - core + 0.15 core) / A at 2 walls is
    about the neck fixture's 0.597 (+- 0.01) and FDM_SPARSE_CORE is reported."""
    slope = 0.1 / 4.0
    dz = (6.0 - 2.8) / slope
    low = m3d.Manifold.cylinder(dz, 6.0, 2.8, 64).translate((0.0, 0.0, 10.0 - dz))
    high = m3d.Manifold.cylinder(dz, 2.8, 6.0, 64).translate((0.0, 0.0, 10.0))
    base = m3d.Manifold.cube((14.0, 14.0, 3.0), center=True).translate((0.0, 0.0, 10.0 - dz - 1.5))
    res = call("check.fdm", model=MeshModel.from_manifold(base + low + high, feature="hourglass"))
    assert res.data["predicted_fill_min_ratio"] == pytest.approx(0.597, abs=0.01)
    assert "FDM_SPARSE_CORE" in _codes(res)
    core = next(f for f in res.findings if f.code == "FDM_SPARSE_CORE")
    assert core.unit == "ratio" and core.limit == 0.9


def test_overhang_accuracy_covers_the_facets() -> None:
    """The layer method counts a curved surface's transition ring at the cut-off whole or not at all; the declared
    accuracy.overhang_mm2 bounds that: for spheres R 5 and 10 it covers the difference to an independent oracle, the
    projected area of the facets steeper than 45 deg (normal within 45 deg of -z). Straight surfaces stay exact: the
    45 deg chamfer reads 0 with accuracy 0.01."""

    def facets(model: MeshModel) -> float:
        v, t, _ = model.arrays()
        t = t.astype(np.int64)
        cr = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]]) / 2.0
        area = np.linalg.norm(cr, axis=1)
        nz = cr[:, 2] / np.where(area > 0, area, 1.0)
        return float((-cr[nz < -math.cos(math.radians(45.0)) + 1e-12, 2]).sum())

    for r in (5.0, 10.0):
        model, _ = fixture_model("sphere", r_mm=r)
        res = call("check.fdm", model=model)
        assert abs(res.data["overhang_mm2"] - facets(model)) <= res.accuracy["overhang_mm2"]
    chamfer = call("check.fdm", model="fixture:chamfer_block:angle_deg=45,segments=24")
    assert chamfer.data["overhang_mm2"] == 0.0 and chamfer.accuracy["overhang_mm2"] == 0.01


def test_parameter_ranges_and_bed_fix() -> None:
    """overhang_deg outside [0, 90] and island_share_ratio outside [0, 1] are usage errors naming the parameter with
    the allowed range; the 300 x 40 bar that fits the 250 bed turned 45 deg gets FDM_BED_FIT with that turn as a
    model.transform fix."""
    from cad_for_ai.core.errors import CadError

    for key, bad in (("overhang_deg", 100.0), ("island_share_ratio", 2.0), ("z_gap_layers", -1)):
        with pytest.raises(CadError) as info:
            call("check.fdm", model="fixture:cube", **{key: bad})
        assert info.value.code == "E_PARAM_RANGE" and info.value.param == key
    with profile("printer", "bed250b", {"inherits": "fdm_generic_0.4", "bed_mm": [250, 250, 250]}) as bed:
        res = call("check.fdm", model="fixture:box:x_mm=300,y_mm=40,z_mm=5", printer=bed)
    fit = next(f for f in res.findings if f.code == "FDM_BED_FIT")
    assert fit.fix == {"op": "model.transform", "with": {"rotate_deg": [0, 0, 45.0]}}


def test_configured_resin_printer_falls_back() -> None:
    """With a resin printer as the session default, check.fdm uses its own default printer:fdm_generic_0.4 and
    warns W_CHECK_DEFAULT_PRINTER (as check.sla and check.sls do the other way round)."""
    from cad_for_ai.core import execute

    saved = execute.session_state()
    execute.set_session(saved[0], {**saved[1], "printer": "printer:sla_generic_msla"})
    try:
        env = envelope("check.fdm", model="fixture:cube")
    finally:
        execute.set_session(*saved)
    assert env["ok"] and any(w["code"] == "W_CHECK_DEFAULT_PRINTER" for w in env.get("warn", []))


@pytest.mark.brep
def test_gaps_between_named_faces_of_an_exact_part(ws: Any) -> None:
    """Three exact blocks in one part, 0.5 and 1.2 mm apart: a face stands for the block that has it, also with the part
    in front of it."""
    blocks = [
        call(
            "model.transform", model=f"fixture:box:x_mm=10,y_mm={y},z_mm=8,kernel=brep", translate_mm=[x, 0, 0]
        ).models["out"]
        for x, y in ((0, 12), (10.5, 14), (21.7, 16))
    ]
    ws.save(call("part.boolean", a=blocks[0], b=blocks[1:], op="union").models["out"], "row", op="test", result=None)
    for pair, gap in (((1, 2), 0.5), ((2, 3), 1.2)):
        for faces in (("top", "top"), ("side[-x]", "bottom"), ("side[+y]", "side[+x]")):
            for front in ("", "row::", "row@v1::"):
                between = [f"{front}box.{face}~{k}" for face, k in zip(faces, pair)]
                res = call("check.fdm", model="row", between=between)
                assert res.data["xy_gap_min_mm"] == pytest.approx(gap, abs=1e-6), between
