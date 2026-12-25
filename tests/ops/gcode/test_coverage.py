"""gcode.coverage acceptance: the two-wall hollow neck (the lesson case), a solid neck, lines across the load,
intents and face zones, and a missing line's bare spot."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.model import Intent
from cad_for_ai.lib.gcode import synth
from cad_for_ai.ops.gcode import coverage as _coverage  # noqa: F401 - registers gcode.coverage
from cad_for_ai.ops.gcode import read as _read  # noqa: F401 - registers gcode.read and the toolpath fixtures
from cad_for_ai.testing import call, fixture_model

NECK = "fixture:cylinder:r_mm=2.8,h_mm=10,segments=64"
BAR = "fixture:box:x_mm=6,y_mm=20,z_mm=4"
ZONE = "fixture:box:x_mm=6,y_mm=8,z_mm=4"
W, H = 0.45, 0.2
S = synth.spacing(W, H)


def test_two_wall_hollow_neck_matches_filled_area() -> None:
    """Lesson case: a 5.6 mm neck (64-gon, apothem a = 2.8 cos(pi/64)) printed with two walls: the beads cover the
    band from the outline to a - w - s, so the filled-area ratio is 1 - ((a - w - s) / a)^2 = 0.5190; coverage
    reads it within +- 3 % (raster cells 0.02 mm: within 0.5 %), below the zone's 0.9 (fail), with the hollow
    core as a bare spot of diameter 2 (a - w - s) = 3.879 mm within the declared two cells (accuracy abs_mm)."""
    a = 2.8 * math.cos(math.pi / 64)
    expected = 1.0 - ((a - W - S) / a) ** 2
    res = call("gcode.coverage", toolpath="fixture:gcode_neck", model=NECK, zones=["bodies()"])
    assert res.data["fill_min_ratio"] == pytest.approx(expected, rel=0.03)
    assert res.data["fill_min_ratio"] == pytest.approx(expected, abs=0.005)
    row = res.data["zones"]["rows"][0]
    assert row[3] == pytest.approx(2 * (a - W - S), abs=res.accuracy["abs_mm"]) and row[4] == 50
    assert res.checks[0].id == "gcode.fill_min_ratio" and res.checks[0].status == "fail"
    assert {f.code for f in res.findings} == {"GCODE_ZONE_FILL", "GCODE_BARE_SPOT"}


def test_solid_neck_fills_and_passes() -> None:
    """Repaired neck: concentric loops one spacing apart to the centre cover the whole section (fill 1.0 within
    the raster accuracy 0.01), no bare spot wider than a line, the check passes."""
    res = call("gcode.coverage", toolpath="fixture:gcode_neck:fill=solid", model=NECK, zones=["bodies()"])
    assert res.data["fill_min_ratio"] == pytest.approx(1.0, abs=0.01)
    assert res.checks[0].status == "pass" and not res.findings


def _clipped(tp: object, box: tuple[float, float, float, float]) -> tuple[float, float]:
    """(length along y, total length) of the axis-aligned extrusion segments inside box (model frame)."""
    c = tp.cols  # type: ignore[attr-defined]
    ext = c["kind"] == 1
    x0, y0, x1, y1 = (np.asarray(c[k])[ext] - 110.0 for k in ("x0_mm", "y0_mm", "x1_mm", "y1_mm"))
    lx0, lx1 = np.clip(np.minimum(x0, x1), box[0], box[2]), np.clip(np.maximum(x0, x1), box[0], box[2])
    ly0, ly1 = np.clip(np.minimum(y0, y1), box[1], box[3]), np.clip(np.maximum(y0, y1), box[1], box[3])
    vertical = np.abs(y1 - y0) > np.abs(x1 - x0)
    inside_x = (np.minimum(x0, x1) >= box[0]) & (np.maximum(x0, x1) <= box[2])
    inside_y = (np.minimum(y0, y1) >= box[1]) & (np.maximum(y0, y1) <= box[3])
    along = np.where(vertical & inside_x, ly1 - ly0, 0.0)
    across = np.where(~vertical & inside_y, lx1 - lx0, 0.0)
    return float(along.sum()), float(along.sum() + across.sum())


def test_lines_across_the_load_fail_along() -> None:
    """A bar 6 x 20 x 4 loaded along y with solid infill along x inside the zone (the middle 8 mm): along = bead
    length along y / all bead length in the zone, from the axis-aligned segments clipped to the zone (about 0.2),
    under 0.7: the check fails and GCODE_ZONE_ACROSS points at it. Repaired (infill along y): along 1.0."""
    across, _ = fixture_model("gcode_zone_bar", infill_along="x")
    along_len, total = _clipped(across, (-3.0, -4.0, 3.0, 4.0))
    res = call("gcode.coverage", toolpath=across, model=BAR, zones=[ZONE], load_dir="+y")
    assert res.data["along_min_ratio"] == pytest.approx(along_len / total, abs=0.01)
    assert res.data["along_min_ratio"] < 0.7
    check = next(c for c in res.checks if c.id == "gcode.along_min_ratio")
    assert check.status == "fail" and any(f.code == "GCODE_ZONE_ACROSS" for f in res.findings)
    fixed = call(
        "gcode.coverage", toolpath="fixture:gcode_zone_bar:infill_along=y", model=BAR, zones=[ZONE], load_dir="+y"
    )
    assert fixed.data["along_min_ratio"] == pytest.approx(1.0, abs=1e-9)
    assert fixed.data["fill_min_ratio"] == pytest.approx(1.0, abs=0.01) and fixed.verdict == "pass"


def test_intents_and_face_zones() -> None:
    """zones=intents reads the model's solid_zone intent (target, direction, limits, near_policy fail): it
    equals the explicit zone with load_dir; a face zone (box.side[+x] grown 4 mm) covers the bar's +x part;
    a model without solid_zone intents is E_PARAM_RANGE."""
    bar, _ = fixture_model("box", x_mm=6, y_mm=20, z_mm=4)
    intent = Intent(
        "neck_zone",
        "solid_zone",
        ("bodies()",),
        {"direction": [0, 1, 0], "min_fill_ratio": 0.95, "min_along_ratio": 0.5},
        near_policy="fail",
    )
    tagged = bar.evolve(intents=(intent,))
    by_intent = call("gcode.coverage", toolpath="fixture:gcode_zone_bar:infill_along=x", model=tagged)
    plain = call(
        "gcode.coverage", toolpath="fixture:gcode_zone_bar:infill_along=x", model=BAR, zones=["bodies()"], load_dir="+y"
    )
    assert by_intent.data["zones"]["rows"][0][0] == "neck_zone"
    assert by_intent.data["along_min_ratio"] == pytest.approx(plain.data["along_min_ratio"])
    along = next(c for c in by_intent.checks if c.id == "gcode.along_min_ratio")
    assert along.limit == 0.5 and along.status == "fail"
    face = call("gcode.coverage", toolpath="fixture:gcode_zone_bar:infill_along=y", model=BAR, zones=["box.side[+x]"])
    assert face.data["zones"]["rows"][0][4] == 20 and face.data["fill_min_ratio"] == pytest.approx(1.0, abs=0.01)
    with pytest.raises(CadError) as info:
        call("gcode.coverage", toolpath="fixture:gcode_zone_bar", model=BAR)
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "zones"


def test_missing_line_leaves_a_bare_spot() -> None:
    """The solid neck with loops 3 and 4 left out on one layer: the empty band between loop 2's inner edge and
    loop 5's outer edge is 3 s - w = 0.771 mm wide, wider than a line: GCODE_BARE_SPOT of that size within the
    declared two cells."""
    r, n = 2.8, 64
    a = r * math.cos(math.pi / n)
    count = math.floor((a - W / 2) / S) + 1
    g = synth.GcodeWriter()
    for k in range(10):
        g.layer(0.2 * (k + 1), H)
        for i in range(count):
            if k == 5 and i in (2, 3):
                continue
            g.path(synth.ngon_loop(110.0, 110.0, r, n, W / 2 + i * S), "inner_wall" if i else "outer_wall", W, H)
    tp = call("gcode.read", content=g.text(), plate_transform=synth.plate((110, 110)).tolist()).models["out"]
    res = call("gcode.coverage", toolpath=tp, model="fixture:cylinder:r_mm=2.8,h_mm=2,segments=64", zones=["bodies()"])
    bare = res.data["zones"]["rows"][0][3]
    assert bare == pytest.approx(3 * S - W, abs=res.accuracy["abs_mm"])
    spot = next(f for f in res.findings if f.code == "GCODE_BARE_SPOT")
    assert spot.z_mm is None and spot.at[2] == pytest.approx(1.1)


def test_truncated_print_fills_zero() -> None:
    """Zone layers the toolpath never prints fill 0 (G-R2): the 2 mm box print (10 layers) against the 4 mm box
    with zones=[bodies()]: the 10 upper layers of the zone are empty, so fill_min_ratio is 0 over 20 layers, the
    check fails and GCODE_ZONE_FILL says the layers are not printed. The 2 mm model is the passing control."""
    pt = synth.plate((110, 110)).tolist()
    tp = call("gcode.read", content=synth.box_print(20, 20, 2), plate_transform=pt).models["out"]
    res = call("gcode.coverage", toolpath=tp, model="fixture:box:x_mm=20,y_mm=20,z_mm=4", zones=["bodies()"])
    assert res.data["fill_min_ratio"] == 0.0 and res.data["zones"]["rows"][0][4] == 20
    assert res.checks[0].status == "fail"
    zone = next(f for f in res.findings if f.code == "GCODE_ZONE_FILL")
    assert "10 layers not printed" in (zone.hint or "")
    ok = call("gcode.coverage", toolpath=tp, model="fixture:box:x_mm=20,y_mm=20,z_mm=2", zones=["bodies()"])
    assert ok.data["fill_min_ratio"] == pytest.approx(1.0, abs=0.01) and ok.checks[0].status == "pass"


def test_solid_zone_reach_is_preserved_in_intent_checks(ws) -> None:
    """A two-wall cylinder is full near its outer wall and hollow near its centre."""
    import cad_for_ai as cad

    neck, _ = fixture_model("cylinder", r_mm=2.8, h_mm=10, segments=64)
    zone = Intent("wall_band", "solid_zone", ("cylinder.wall",), {"reach_mm": 0.5, "min_fill_ratio": 0.9})
    ref = cad.save(neck.evolve(intents=(zone,)), "wall_band")
    args = {"model": ref, "toolpath": "fixture:gcode_neck"}
    automatic = call("gcode.coverage", **args)
    selected = call("gcode.coverage", **args, zones=["cylinder.wall"], reach_mm=0.5)
    whole = call("gcode.coverage", **args, zones=["cylinder.wall"])
    assert automatic.data["fill_min_ratio"] == pytest.approx(selected.data["fill_min_ratio"])
    assert whole.data["fill_min_ratio"] < 0.6 and selected.data["fill_min_ratio"] > 0.95
    checked = call("check.intent", model=ref, gcode=args["toolpath"])
    assert checked.data["failed"] == 0 and checked.data["unchecked"] == 0
    assert checked.data["intents"]["rows"][0][3] == pytest.approx(selected.data["fill_min_ratio"])


def test_near_result_warns() -> None:
    """4.6 near rule (G-R4): the hollow neck fills 0.519 (test_two_wall_hollow_neck_matches_filled_area). The zone's
    accuracy is one raster cell along its outline, p P / A = 0.02 x 2 n r sin(pi/n) / (n r^2 sin(2 pi/n) / 2) =
    0.0143 for the 64-gon r 2.8. Against a solid_zone limit of 0.524 the margin (about -0.005) lies inside that
    band: the check is near and its GCODE_ZONE_FILL finding warns (near_policy warn), verdict warn; with
    near_policy fail both fail; the default limit 0.9 is far beyond the band: fail."""
    n, r = 64, 2.8
    tol = 0.02 * 2 * n * r * math.sin(math.pi / n) / (n * r * r * math.sin(2 * math.pi / n) / 2)
    neck, _ = fixture_model("cylinder", r_mm=2.8, h_mm=10, segments=64)
    for policy, verdict in (("warn", "warn"), ("fail", "fail")):
        zone = Intent("neck", "solid_zone", ("bodies()",), {"min_fill_ratio": 0.524}, near_policy=policy)
        res = call("gcode.coverage", toolpath="fixture:gcode_neck", model=neck.evolve(intents=(zone,)))
        check = next(c for c in res.checks if c.id == "gcode.fill_min_ratio")
        assert res.accuracy["abs_ratio"] == pytest.approx(tol, rel=1e-3)
        assert check.margin is not None and -tol < check.margin < 0
        assert check.status == ("near" if policy == "warn" else "fail")
        assert next(f for f in res.findings if f.code == "GCODE_ZONE_FILL").sev == verdict and res.verdict == verdict
    far = call("gcode.coverage", toolpath="fixture:gcode_neck", model=neck, zones=["bodies()"])
    assert next(f for f in far.findings if f.code == "GCODE_ZONE_FILL").sev == "fail" and far.verdict == "fail"


def test_the_worst_zone_comes_first(ws: object) -> None:
    """Two blocks side by side: the left one prints 15 % infill, the right one solid lines at 1.8 x their spacing.
    The left zone lacks more, so its finding comes first, and its size is what is missing to 0.9."""
    import manifold3d as m3d

    import cad_for_ai as cad
    from cad_for_ai.kernel.mesh import MeshModel

    g = synth.GcodeWriter()
    d = W / 2 + 2 * S
    for k in range(5):
        g.layer(round(H * (k + 1), 6), H)
        synth._walls_and_fill(g, -8.0, 0.0, 10.0, 7.0, W, H, 2, "sparse", "x", "+x")
        synth._walls_and_fill(g, 8.0, 0.0, 10.0, 7.0, W, H, 2, "none", "x", "+x")
        g.path(synth.hatch_rect(3 + d, -3.5 + d, 13 - d, 3.5 - d, 1.8 * S, "x"), "solid_infill", W, H)
    left, right = (m3d.Manifold.cube((10, 7, 5 * H)).translate((x, -3.5, 0)) for x in (-13, 3))
    for name, body in (("right", right), ("left", left)):
        cad.save(MeshModel.from_manifold(body, feature=name), name)
    part = MeshModel.from_manifold(left + right, feature="part")
    res = call("gcode.coverage", toolpath=synth.toolpath_of(g.text()), model=part, zones=["right@v1", "left@v1"])
    low = [f for f in res.findings if f.code == "GCODE_ZONE_FILL"]
    assert [f.ref for f in low] == ["left@v1", "right@v1"] and low[0].value == res.data["fill_min_ratio"]
    assert [f.size for f in low] == pytest.approx([0.9 - f.value for f in low])


@pytest.mark.brep
def test_named_faces_of_an_exact_part(ws) -> None:
    """The zone round a face of an exact bar is that of its mesh, with the bar's name in front too. Lines along y run
    beside the walls +-x and end at the walls +-y, so that the faces have different ratios. A version in front
    ("bar@v1::...") was taken for a zone model."""
    given = {"toolpath": "fixture:gcode_zone_bar:infill_along=y", "load_dir": "+y", "reach_mm": 1.0}
    mesh, _ = fixture_model("box", x_mm=6, y_mm=20, z_mm=4)
    ws.save(fixture_model("box", x_mm=6, y_mm=20, z_mm=4, kernel="brep")[0], "bar", op="test", result=None)
    seen = set()
    for face in ("box.side[-x]", "box.side[+x]", "box.side[-y]", "box.side[+y]", "box.bottom", "box.top"):
        right = call("gcode.coverage", **given, model=mesh, zones=[face]).data
        for front in ("", "bar::", "bar@v1::"):
            data = call("gcode.coverage", **given, model="bar", zones=[front + face]).data
            assert data["zones"]["rows"][0][1:] == pytest.approx(right["zones"]["rows"][0][1:]), front + face
        seen.add(round(right["fill_min_ratio"], 4))
    assert len(seen) >= 4


@pytest.mark.brep
def test_a_zone_model_and_the_face_of_another_part(ws) -> None:
    """ "zone::all" is the whole zone model, like its name alone; a single face of another part is refused."""
    given = {"toolpath": "fixture:gcode_zone_bar:infill_along=y", "model": "bar", "load_dir": "+y"}
    ws.save(fixture_model("box", x_mm=6, y_mm=20, z_mm=4, kernel="brep")[0], "bar", op="test", result=None)
    ws.save(fixture_model("box", x_mm=6, y_mm=8, z_mm=4)[0], "zone", op="test", result=None)
    right = call("gcode.coverage", **given, zones=["zone"]).data["zones"]["rows"][0][1:]
    for text in ("zone@v1", "zone::all", "zone@v1::all"):
        assert call("gcode.coverage", **given, zones=[text]).data["zones"]["rows"][0][1:] == pytest.approx(right)
    with pytest.raises(CadError) as info:
        call("gcode.coverage", **given, zones=["zone::box.top"])
    assert info.value.code == "E_PARAM_CONFLICT" and "zone@v1" in info.value.msg and "bar@v1" in info.value.msg
    # so is one that an older version stored as a requirement of the bar
    wrong = ws.load("bar").evolve(intents=(Intent("solid", "solid_zone", ("zone::box.top",), {}),))
    ws.save(wrong, "bar", op="test", result=None, parent=ws.resolve("bar").hash)
    with pytest.raises(CadError) as info:
        call("gcode.coverage", **given, zones="intents")
    assert info.value.code == "E_PARAM_CONFLICT" and "zone@v1" in info.value.msg and "bar@v2" in info.value.msg
