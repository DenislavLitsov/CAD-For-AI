"""Acceptance tests of check.molding (section 8.11): draft through measure.draft (stubbed: another package's op),
undercuts from both mould halves, walls, thick zones and sharp internal corners."""

from __future__ import annotations

import math
from typing import Any

import manifold3d as m3d
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.fixtures import sagitta_segments
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.testing import call, fixture_model, stub_op

_FACES = ["ref", "min_deg", "max_deg", "area_mm2"]


def _check(res: Any, cid: str) -> Any:
    return next(c for c in res.checks if c.id == cid)


def _codes(res: Any, code: str) -> list[Any]:
    return [f for f in res.findings if f.code == code]


def test_shrinkage_interval_in_tool_coordinates():
    inputs = {"model": "fixture:box:x_mm=19.8,y_mm=9.9,z_mm=1.98", "shrink_range_pct": ["0.5%", "1.5%"]}
    estimate = call("check.molding", **inputs, size_tolerance_mm=0.11)
    assert estimate.data["cavity_basis"] == "midpoint"
    assert estimate.data["cavity_size_mm"] == pytest.approx([20, 10, 2])
    assert estimate.data["finished_min_mm"] == pytest.approx([19.7, 9.85, 1.97])
    assert estimate.data["finished_max_mm"] == pytest.approx([19.9, 9.95, 1.99])
    assert _check(estimate, "mold.max_size_error_mm").status == "pass"
    actual = call("check.molding", **inputs, cavity_size_mm=[20, 11, 2], size_tolerance_mm=0.11)
    assert actual.data["cavity_basis"] == "supplied" and actual.data["limiting_axis"] == "Y"
    assert actual.data["max_size_error_mm"] == pytest.approx(11 * 0.995 - 9.9)
    assert _check(actual, "mold.max_size_error_mm").status == "fail"


def test_missing_draft_does_not_report_zero():
    with stub_op("measure.draft", returns={}):
        trial = call("check.molding", model="fixture:draft_box")
    assert trial.data["area_below_draft_mm2"] is None
    assert trial.verdict == "incomplete"
    assert not any(c.id == "mold.area_below_draft_mm2" for c in trial.checks)


@pytest.mark.parametrize(
    "opts",
    [
        {"size_tolerance_mm": 0.1},
        {"shrink_range_pct": [2, 1]},
        {"shrink_range_pct": [1, 100]},
        {"shrink_range_pct": [0, 1], "cavity_size_mm": [10, 20, -1]},
    ],
)
def test_invalid_shrinkage_inputs(opts):
    with pytest.raises(CadError) as err:
        call("check.molding", model="fixture:cube", **opts)
    assert err.value.code in {"E_PARAM_RANGE", "E_PARAM_MISSING"}


def _draft_stub(faces: list[list[Any]]) -> Any:
    """A measure.draft stand-in with its documented rule: area_below_mm2 = the area of faces whose |draft| is below
    min_draft_deg (every listed face has one draft angle), faces = the table as given."""

    def fn(model: Any = None, pull: Any = "+z", min_draft_deg: float = 1.0) -> dict[str, Any]:
        below = sum(a for _, lo, hi, a in faces if max(abs(lo), abs(hi)) < float(min_draft_deg))
        least = min(min(abs(lo), abs(hi)) for _, lo, hi, _ in faces)
        return {
            "min_draft_deg": least,
            "area_below_mm2": below,
            "negative_area_mm2": 0.0,
            "faces": {"cols": _FACES, "rows": faces},
        }

    return fn


def _box_faces(a: float, b: float, h: float, draft: float) -> list[list[Any]]:
    return [
        ["box.side[+x]", draft, draft, b * h],
        ["box.side[-x]", draft, draft, b * h],
        ["box.side[+y]", draft, draft, a * h],
        ["box.side[-y]", draft, draft, a * h],
        ["box.top", 90.0, 90.0, a * b],
        ["box.bottom", -90.0, -90.0, a * b],
    ]


def test_undrafted_box_area_below_draft() -> None:
    """fixture:box 10 x 20 x 30 has vertical sides (draft 0): area_below_draft = its side area 2 (a + b) h =
    2 (10 + 20) 30 = 1800 mm2 (measure.draft stubbed with that rule, called with pull +z and min_draft_deg 1 less a
    1e-6 deg guard): mold.area_below_draft_mm2 fails, one MOLD_DRAFT finding per side face."""
    with stub_op("measure.draft", fn=_draft_stub(_box_faces(10, 20, 30, 0.0))) as calls:
        res = call("check.molding", model="fixture:box")
    assert calls[0]["min_draft_deg"] == pytest.approx(1.0, abs=1e-5) and calls[0]["min_draft_deg"] < 1.0
    assert res.data["area_below_draft_mm2"] == pytest.approx(1800.0)
    assert _check(res, "mold.area_below_draft_mm2").status == "fail"
    draft = _codes(res, "MOLD_DRAFT")
    assert sorted(f.ref for f in draft) == ["box.side[+x]", "box.side[+y]", "box.side[-x]", "box.side[-y]"]
    assert sum(f.size for f in draft) == pytest.approx(1800.0) and all(f.at is not None for f in draft)


def test_one_degree_draft_against_two_rules() -> None:
    """fixture:draft_box drafted 1 deg: measure.draft (stubbed) reads 1.000 deg on the sides. Against a 1 deg rule
    nothing is below draft (a face exactly at the limit passes): the draft check passes and the box has no
    undercut. Against a 1.5 deg rule the four sides (their exact trapezoid area) are below: fail."""
    model, exact = fixture_model("draft_box", draft_deg=1.0)
    faces = [
        ["draft_box.wall", 1.0, 1.0, exact["side_area_mm2"]],
        ["draft_box.top", 90.0, 90.0, 1.0],
        ["draft_box.bottom", -90.0, -90.0, 1.0],
    ]
    with stub_op("measure.draft", fn=_draft_stub(faces)):
        ok = call("check.molding", model=model, min_draft_deg=1.0)
        bad = call("check.molding", model=model, min_draft_deg=1.5)
    assert ok.data["area_below_draft_mm2"] == 0.0
    assert _check(ok, "mold.area_below_draft_mm2").status == "pass"
    assert ok.data["undercut_area_mm2"] == 0.0 and not _codes(ok, "MOLD_DRAFT")
    assert bad.data["area_below_draft_mm2"] == pytest.approx(exact["side_area_mm2"])
    assert _check(bad, "mold.area_below_draft_mm2").status == "fail"
    found = _codes(bad, "MOLD_DRAFT")
    assert len(found) == 1 and found[0].ref == "draft_box.wall" and found[0].value == pytest.approx(1.0)


def test_side_hole_is_an_undercut() -> None:
    """fixture:side_hole_wall: a hole r 2 across a 5 mm wall, perpendicular to the pull +z. Neither mould half reaches
    its wall: undercut = 2 n r sin(pi/n) t for the n-gon (n = sagitta_segments(2)), 2 pi r t = 62.832 for the circle
    (+- 0.2 %); one MOLD_UNDERCUT finding on hole.wall; check fail. Negative control: pulled along the hole (+y) the
    halves slide through it: 0, pass."""
    model, exact = fixture_model("side_hole_wall")
    n = sagitta_segments(2.0)
    assert exact["undercut_mm2"] == pytest.approx(2 * n * 2.0 * math.sin(math.pi / n) * 5.0)
    with stub_op("measure.draft", fn=_draft_stub([["wall.top", 90.0, 90.0, 100.0]])):
        res = call("check.molding", model=model)
        along = call("check.molding", model=model, pull="+y")
    assert res.data["undercut_area_mm2"] == pytest.approx(exact["undercut_mm2"], abs=1e-6)
    assert res.data["undercut_area_mm2"] == pytest.approx(62.832, rel=2e-3)
    cut = _codes(res, "MOLD_UNDERCUT")
    assert len(cut) == 1 and cut[0].ref == "hole.wall"
    assert _check(res, "mold.undercut_area_mm2").status == "fail"
    assert along.data["undercut_area_mm2"] == 0.0
    assert _check(along, "mold.undercut_area_mm2").status == "pass"


def test_parting_height() -> None:
    """A sphere r 10 parted at its equator ("auto") has no undercut. Parted 5 mm above the equator, the zone between
    the equator and the parting plane faces up yet belongs to the lower half: the zone area 2 pi r h = 314.16 mm2
    (+- 1 %, the polygon sphere) is an undercut."""
    model, _ = fixture_model("sphere", r_mm=10)
    (_, _, z0), (_, _, z1) = model.bbox()
    centre = (z0 + z1) / 2.0
    with stub_op("measure.draft", fn=_draft_stub([["sphere.surface", 0.0, 90.0, 1256.6]])):
        auto = call("check.molding", model=model, min_draft_deg=0.0)
        high = call("check.molding", model=model, parting=centre + 5.0, min_draft_deg=0.0)
    assert auto.data["undercut_area_mm2"] == pytest.approx(0.0, abs=1.0)
    assert high.data["undercut_area_mm2"] == pytest.approx(2 * math.pi * 10 * 5, rel=0.01)


def test_hollow_sphere_wall_ratio() -> None:
    """fixture:hollow_sphere 10/8: a uniform 2 mm wall, so wall_min = wall_max = 2.000 (+- abs_mm, voxel / 2) and
    wall_ratio 1.0 (+- the declared voxel bound); no thick zone. Negative control: a 2 mm plate carrying a 10 mm
    block has a median wall of 2, a thick zone (10 > 2 x 2) and wall_ratio about 5 > 2: both warn."""
    with stub_op("measure.draft", fn=_draft_stub([["hollow_sphere.outer", 0.0, 90.0, 1256.6]])):
        res = call("check.molding", model="fixture:hollow_sphere")
        plate = m3d.Manifold.cube((40.0, 40.0, 2.0)).translate((-20.0, -20.0, 0.0))
        block = m3d.Manifold.cube((10.0, 10.0, 10.0)).translate((-5.0, -5.0, 2.0))
        lump = MeshModel.from_manifold(plate + block, feature="lump", roles_by_normal=True)
        thick = call("check.molding", model=lump)
    assert res.data["wall_min_mm"] == pytest.approx(2.0, abs=res.accuracy["abs_mm"])
    assert res.data["wall_max_mm"] == pytest.approx(2.0, abs=res.accuracy["abs_mm"])
    assert res.data["wall_ratio"] == pytest.approx(1.0, abs=res.accuracy["wall_ratio"])
    assert res.data["thick_zones"] == 0
    for cid in ("mold.wall_min_mm", "mold.wall_max_mm", "mold.wall_ratio", "mold.thick_zones"):
        assert _check(res, cid).status == "pass", cid
    assert thick.data["thick_zones"] >= 1 and _codes(thick, "MOLD_THICK_ZONE")
    assert thick.data["wall_ratio"] > 2.0
    assert _check(thick, "mold.wall_ratio").status == "warn"
    assert _check(thick, "mold.thick_zones").status == "warn"
    assert _check(thick, "mold.wall_max_mm").status == "warn"  # 10 > max_wall_mm 3.5


def test_thin_wall_fails() -> None:
    """A hollow sphere 10/9.2 has a uniform 0.8 mm wall (+- abs_mm), under the profile's min_wall_mm 1.2:
    mold.wall_min_mm fails with MOLD_THIN_WALL findings (value 0.8, limit 1.2); the 2 mm shell above passes."""
    with stub_op("measure.draft", fn=_draft_stub([["hollow_sphere.outer", 0.0, 90.0, 1256.6]])):
        res = call("check.molding", model="fixture:hollow_sphere:ri_mm=9.2")
    assert res.data["wall_min_mm"] == pytest.approx(0.8, abs=res.accuracy["abs_mm"])
    assert _check(res, "mold.wall_min_mm").status == "fail"
    thin = _codes(res, "MOLD_THIN_WALL")
    assert thin and thin[0].limit == 1.2 and thin[0].value == pytest.approx(0.8, abs=res.accuracy["abs_mm"])


def _l_bar(fillet_mm: float) -> MeshModel:
    """An L of two legs (20 long, 4 thick, 10 high along z; lbar.side[...], lbar.top, lbar.bottom) whose inner corner
    is rounded by fillet_mm: a piece (corner square minus an n-gon disc, n = sagitta_segments(r)) whose arc facets are
    their own face, lbar.fillet."""
    leg, t, h = 20.0, 4.0, 10.0
    a = MeshModel.from_manifold(m3d.Manifold.cube((leg, t, h)), feature="lbar", roles_by_normal=True)
    b = MeshModel.from_manifold(m3d.Manifold.cube((t, leg, h)), feature="lbar", roles_by_normal=True)
    model = a.boolean(b, "union", feature="lbar", expect_bodies=1)
    if fillet_mm > 0:
        r = fillet_mm
        n = sagitta_segments(r)
        corner = m3d.CrossSection.square((r + 0.5, r + 0.5)).translate((t - 0.5, t - 0.5))
        disc = m3d.CrossSection.circle(r, n).translate((t + r, t + r))
        piece = m3d.Manifold.extrude(corner - disc, h)
        fillet = MeshModel.from_manifold(piece, feature="lbar", role="fillet", roles_by_normal=True)
        model = model.boolean(fillet, "union", feature="lbar", expect_bodies=1)
    return model


def test_sharp_internal_corners() -> None:
    """An open box (20 x 20 x 10, 2 mm walls and floor) has 8 sharp internal edges (4 floor edges, 4 wall corners),
    each a concave crease: sharp_internal_corners 8, named by the faces they join, also when the whole cup carries
    one face label (creases split where they meet at the floor's corners). An L bar with 4 mm legs (median
    wall 4, limit 0.5 x 4 = 2): an inner fillet r 1 is a sharp corner (radius 1); r 3 is not; a sharp inner corner
    is a crease (radius 0)."""
    cup = m3d.Manifold.cube((20.0, 20.0, 10.0)).translate((-10.0, -10.0, 0.0))
    cup = cup - m3d.Manifold.cube((16.0, 16.0, 10.0)).translate((-8.0, -8.0, 2.0))
    model = MeshModel.from_manifold(cup, feature="cup", roles_by_normal=True)
    one_label = MeshModel.from_manifold(cup, feature="cup")
    with stub_op("measure.draft", fn=_draft_stub([["cup.top", 90.0, 90.0, 1.0]])):
        res = call("check.molding", model=model)
        unlabelled = call("check.molding", model=one_label)
        sharp = call("check.molding", model=_l_bar(0.0))
        small = call("check.molding", model=_l_bar(1.0))
        big = call("check.molding", model=_l_bar(3.0))
    assert unlabelled.data["sharp_internal_corners"] == 8  # geometry, not labels, splits the creases
    assert res.data["sharp_internal_corners"] == 8
    corners = _codes(res, "MOLD_SHARP_CORNER")
    assert len(corners) == 8 and all("^" in (f.ref or "") for f in corners)
    assert _check(res, "mold.sharp_internal_corners").status == "warn"
    assert sharp.data["sharp_internal_corners"] == 1
    assert small.data["sharp_internal_corners"] == 1
    found = _codes(small, "MOLD_SHARP_CORNER")
    assert found[0].ref == "lbar.fillet" and found[0].value == pytest.approx(1.0, rel=0.02)
    assert big.data["sharp_internal_corners"] == 0
    assert _check(big, "mold.sharp_internal_corners").status == "pass"


def test_profile_kind_is_checked() -> None:
    """A printer profile passed as the moulding profile is refused, naming the parameter; a negative or over 90 deg
    draft is out of the parameter's range [0, 90]."""
    with stub_op("measure.draft", fn=_draft_stub([["box.top", 90.0, 90.0, 1.0]])), pytest.raises(CadError) as info:
        call("check.molding", model="fixture:box", molding="printer:fdm_generic_0.4")
    assert info.value.param == "molding" and info.value.retry == {"molding": "molding:generic_abs"}
    for bad in (-2.0, 95.0):
        with stub_op("measure.draft", fn=_draft_stub([["box.top", 90.0, 90.0, 1.0]])), pytest.raises(CadError) as rng:
            call("check.molding", model="fixture:box", min_draft_deg=bad)
        assert rng.value.code == "E_PARAM_RANGE" and rng.value.param == "min_draft_deg"


def test_curved_face_spanning_the_parting_line() -> None:
    """A sphere's one face runs from -90 to +90 deg draft: its band near the parting line is below any draft
    limit. MOLD_DRAFT is sized by the area below the limit, never by the whole face: measure.draft (stubbed with its
    documented rule) reporting 0 mm2 below 1 deg gives no finding and the draft check passes; reporting a 21.9 mm2
    band (2 pi R x 2 R sin(1 deg) for R 10) gives one finding of exactly that size, value 0 deg (the face's least
    draft), limit 1 deg, unit deg."""
    band = 2.0 * math.pi * 10.0 * 2.0 * 10.0 * math.sin(math.radians(1.0))
    face = [["sphere.surface", -86.67, 86.67, 1254.644]]

    def stub(total: float) -> Any:
        def fn(model: Any = None, pull: Any = "+z", min_draft_deg: float = 1.0) -> dict[str, Any]:
            return {"min_draft_deg": 1.67, "area_below_mm2": total, "faces": {"cols": _FACES, "rows": face}}

        return fn

    with stub_op("measure.draft", fn=stub(0.0)):
        clean = call("check.molding", model="fixture:sphere")
    assert not _codes(clean, "MOLD_DRAFT") and _check(clean, "mold.area_below_draft_mm2").status == "pass"
    with stub_op("measure.draft", fn=stub(band)):
        banded = call("check.molding", model="fixture:sphere")
    found = _codes(banded, "MOLD_DRAFT")
    assert len(found) == 1 and found[0].size == pytest.approx(band, rel=1e-9)
    assert found[0].value == 0.0 and found[0].limit == 1.0 and found[0].unit == "deg"


def test_profile_draft_is_a_floor() -> None:
    """The moulding profile's min_draft_deg applies when it is stricter than the parameter: a profile asking 3 deg
    makes measure.draft count below 3 deg (less the 1e-6 guard), so the 1 deg draft_box fails there although the
    parameter says 1 deg."""
    from cad_for_ai.testing import profile

    model, exact = fixture_model("draft_box", draft_deg=1.0)
    faces = [["draft_box.wall", 1.0, 1.0, exact["side_area_mm2"]], ["draft_box.top", 90.0, 90.0, 1.0]]
    with (
        profile("molding", "strict_draft", {"inherits": "generic_abs", "min_draft_deg": 3.0}) as strict,
        stub_op("measure.draft", fn=_draft_stub(faces)) as calls,
    ):
        res = call("check.molding", model=model, min_draft_deg=1.0, molding=strict)
    assert calls[0]["min_draft_deg"] == pytest.approx(3.0, abs=1e-5)
    assert res.data["area_below_draft_mm2"] == pytest.approx(exact["side_area_mm2"])
    assert _check(res, "mold.area_below_draft_mm2").status == "fail"


@pytest.mark.parametrize("specified", [1.5, 2.0, 2.5])
def test_nominal_wall_choice_controls_thick_zones(specified):
    from cad_for_ai.testing import profile

    rules = {"inherits": "generic_abs", "min_draft_deg": 0, "nominal_wall_mm": specified, "max_wall_mm": 8.0}
    with profile("molding", "wall_reference", rules) as selected:
        params = {"model": "fixture:cube:size_mm=4", "molding": selected, "min_draft_deg": 0}
        measured = call("check.molding", **params)
        planned = call("check.molding", **params, wall_basis="profile")
    assert measured.data["wall_basis"] == "measured"
    assert measured.data["median_wall_mm"] == pytest.approx(4)
    assert measured.data["thick_limit_mm"] == pytest.approx(8)
    assert measured.data["thick_zones"] == 0 and measured.verdict == "pass"
    assert planned.data["wall_basis"] == "profile"
    assert planned.data["nominal_wall_mm"] == pytest.approx(specified)
    assert planned.data["thick_limit_mm"] == pytest.approx(specified * 2)
    assert planned.data["corner_limit_mm"] == pytest.approx(specified / 2)
    issues = _codes(planned, "MOLD_THICK_ZONE")
    assert bool(issues) == (specified < 2)
    assert planned.verdict == ("warn" if specified < 2 else "pass")
    if issues:
        assert issues[0].limit == pytest.approx(3) and issues[0].value == pytest.approx(4)


@pytest.mark.parametrize(
    "overrides",
    [
        {"max_wall_mm": 1.0},
        {"min_wall_mm": 0},
        {"min_draft_deg": 95},
        {"max_wall_ratio": 0.9},
        {"nominal_wall_mm": -1},
        {"max_thick_ratio": 0},
        {"min_corner_r_ratio": -0.1},
    ],
)
def test_invalid_molding_rules_are_rejected(overrides):
    from cad_for_ai.testing import profile

    with (
        pytest.raises(CadError) as fault,
        profile("molding", "invalid", {"inherits": "generic_abs", **overrides}) as selected,
    ):
        call("check.molding", model="fixture:cube", molding=selected)
    assert fault.value.code == "E_PROFILE_INVALID"


@pytest.mark.parametrize("nominal", [1.0, 3.6])
def test_profile_basis_requires_a_target_within_its_own_limits(nominal):
    from cad_for_ai.testing import profile

    with (
        profile("molding", "contradictory", {"inherits": "generic_abs", "nominal_wall_mm": nominal}) as selected,
        pytest.raises(CadError) as fault,
    ):
        call("check.molding", model="fixture:cube", molding=selected, wall_basis="profile")
    assert fault.value.code == "E_PROFILE_INVALID"


def test_profile_basis_rejects_an_unspecified_nominal_wall():
    from cad_for_ai.testing import profile

    with pytest.raises(CadError) as fault, profile("molding", "unset", {"min_wall_mm": 1}) as selected:
        call("check.molding", model="fixture:cube", molding=selected, wall_basis="profile")
    assert fault.value.code == "E_PROFILE_INVALID" and fault.value.param == "molding"


def _rib(t_mm: float) -> MeshModel:
    """A 100 x 60 x 3 plate with a rib t_mm thick, 80 long and 10 high standing on its middle."""
    body = m3d.Manifold.cube((100.0, 60.0, 3.0)) + m3d.Manifold.cube((80.0, t_mm, 10.0)).translate(
        (10.0, 30.0 - t_mm / 2.0, 3.0)
    )
    return MeshModel.from_manifold(body, feature="ribbed", roles_by_normal=True)


def test_rib_walls_are_measured_across() -> None:
    """Walls are measured exactly across, from rays between opposite faces, at any voxel: a 1.5 mm rib on a 3 mm
    plate has wall_min 1.500 (not its top edge's corner chord), passes min_wall_mm 1.2 with no MOLD_THIN_WALL, and the
    median wall is the plate's 3 (wall_max 3); a 0.5 mm rib, thinner than the 0.6 mm voxel, reads 0.500 and fails
    with MOLD_THIN_WALL (value 0.5, limit 1.2)."""
    faces = [["ribbed.top", 90.0, 90.0, 1.0]]
    with stub_op("measure.draft", fn=_draft_stub(faces)):
        ok = call("check.molding", model=_rib(1.5))
        thin = call("check.molding", model=_rib(0.5))
    assert ok.data["wall_min_mm"] == pytest.approx(1.5, abs=ok.accuracy["wall_min_mm"])
    assert ok.data["wall_max_mm"] == pytest.approx(3.0, abs=ok.accuracy["abs_mm"])
    assert _check(ok, "mold.wall_min_mm").status == "pass" and not _codes(ok, "MOLD_THIN_WALL")
    assert thin.accuracy["voxel_mm"] > 0.5
    assert thin.data["wall_min_mm"] == pytest.approx(0.5, abs=thin.accuracy["wall_min_mm"])
    found = _codes(thin, "MOLD_THIN_WALL")
    assert found and found[0].value == pytest.approx(0.5, abs=1e-3) and found[0].limit == 1.2


def test_parting_split_inside_faces_is_within_the_declared_bound() -> None:
    """fixture:draft_box drafted 2 deg, parted at h = 7.77 (inside its 10 mm sides): below the parting line the sides
    face up, so the lower mould half cannot release them: undercut = the four trapezoids below h, (2 x - 2 s)
    h / cos(2 deg) + (2 y - 2 s) h / cos(2 deg) with s = h tan(2 deg), x = y = 20: 613.54 mm2. The parting line
    crosses the side triangles, so the sampled area is within the declared accuracy.undercut_area_mm2 (the sample
    cells the line crosses), not exact."""
    model, _ = fixture_model("draft_box", draft_deg=2.0)
    h, a = 7.77, math.radians(2.0)
    s = h * math.tan(a)
    exact = (2 * 20.0 - 2 * s) * h / math.cos(a) + (2 * 20.0 - 2 * s) * h / math.cos(a)
    with stub_op("measure.draft", fn=_draft_stub([["draft_box.top", 90.0, 90.0, 1.0]])):
        res = call("check.molding", model=model, parting=h)
    assert abs(res.data["undercut_area_mm2"] - exact) <= res.accuracy["undercut_area_mm2"]
    assert res.accuracy["undercut_area_mm2"] <= 0.02 * exact
