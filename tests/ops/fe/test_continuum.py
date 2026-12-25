"""Analytic reference problems and independent checks of exported tetrahedral fields."""

from __future__ import annotations

import importlib.util
import math

import manifold3d as md
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import acceptance
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.ops.calc import column as _column_op  # noqa: F401
from cad_for_ai.ops.fe import continuum as _continuum  # noqa: F401
from cad_for_ai.testing import call, envelope, profile


def _run(name, **changes):
    op = "fe." + name
    return call(op, **{**acceptance(op)[0].params, **changes})


def test_tet_static(ws):
    answers = []
    for h in (5, 10 / 3, 2.5):
        solution = _run("tet_static", size_mm=h)
        d = solution.data
        assert d["max_disp_mm"] == pytest.approx(2, rel=0.02)
        assert d["strain_energy_nmm"] == pytest.approx(10, rel=0.025)
        assert d["applied_force_n"] == pytest.approx([0, 0, -10], abs=1e-8)
        assert d["reaction_force_n"] == pytest.approx([0, 0, 10], abs=1e-6)
        assert d["balance_error_ratio"] < 1e-7
        assert d["mesh_volume_mm3"] == pytest.approx(10000)
        assert d["safety_factor"] * d["max_von_mises_mpa"] == pytest.approx(45)
        answers.append(d)
    assert answers[0]["elements"] < answers[1]["elements"] < answers[2]["elements"]
    assert abs(answers[-1]["max_disp_mm"] - 2) < abs(answers[0]["max_disp_mm"] - 2)
    with np.load(ws.root / solution.files["field"], allow_pickle=False) as file:
        assert file["cells"].shape == (d["elements"], 10)
        assert file["stress_mpa"].shape == (d["elements"], 4, 6)
        assert file["von_mises_mpa"].max() == pytest.approx(d["max_von_mises_mpa"])
        assert np.all(file["displacement_mm"][file["fixed"]] == 0)
        assert np.linalg.norm(file["displacement_mm"], axis=1).max() == pytest.approx(d["max_disp_mm"])


@pytest.mark.parametrize(
    ("force", "verdict"),
    [
        (40, "pass"),  # 24 MPa of the 250 MPa at which steel yields
        (250, "warn"),  # 150 MPa: the factor 1.7 is less certain than its distance to 1 at the held face
        (800, "fail"),  # 480 MPa
    ],
)
def test_tet_static_judges_the_safety_factor(force, verdict):
    """The 100 x 10 x 10 mm beam bends to 6 F L / h^3 at the held face. The verdict is the one of fe.voxel_static."""
    case = {**acceptance("fe.tet_static")[0].params, "material": "material:steel_generic"}
    case["loads"] = [{"at": "box.side[+x]", "force_n": [0, 0, -force]}]
    reply = envelope("fe.tet_static", **case)
    factor = reply["data"]["safety_factor"]
    assert factor == pytest.approx(250 / (0.6 * force), rel=0.15)
    assert reply["verdict"] == verdict == envelope("fe.voxel_static", **case, voxel_mm=2.5)["verdict"]
    (row,) = reply["checks"]["rows"]
    assert row[0] == "fe.safety_factor" and row[2] == pytest.approx(factor, rel=0.01) and row[3] == 1
    assert reply["summary"].startswith(verdict.upper()) and "SF" in reply["summary"]


def test_a_coarse_mesh_leaves_the_safety_factor_uncertain():
    """With one element across a plate the peak stress is read a third too low. The tolerance has to cover that: a
    plate that yields by the beam formula must not pass."""
    case = {**acceptance("fe.tet_static")[0].params, "material": "material:steel_generic", "size_mm": 10}
    stress = 6 * 440 * 100 / 10**3
    assert 250 / stress < 1
    case["loads"] = [{"at": "box.side[+x]", "force_n": [0, 0, -440]}]
    reply = envelope("fe.tet_static", **case)
    assert reply["data"]["safety_factor"] > 1.3 and reply["verdict"] == "warn"
    assert reply["accuracy"]["stress_rel"] >= 1 - reply["data"]["max_von_mises_mpa"] / stress


def _reasons(reply):
    return [note["msg"] for note in reply.get("warn", [])]


def _labelled(solid, feature):
    return MeshModel.from_manifold(solid, feature=feature, roles_by_normal=True)


def _wedge(force, size):
    """A steel beam 80 x 4 mm that tapers from 20 to 4 mm height. Bent by a load at its thin end it is stressed most at
    x = 60, far from the held face, where it is 8 mm high: 6 F 20 / (4 x 8^2)."""
    slope = md.Manifold.cube((100, 12, 40)).rotate((0, math.degrees(math.atan2(16, 80)), 0)).translate((0, -4, 20))
    beam = _labelled(md.Manifold.cube((80, 4, 20)), "beam").boolean(_labelled(slope, "slope"), "cut", feature="taper")
    return envelope(
        "fe.tet_static",
        model=beam,
        material="material:steel_generic",
        fixtures=["beam.side[-x]"],
        loads=[{"at": "beam.side[+x]", "force_n": [0, 0, -force]}],
        size_mm=size,
    )


def test_a_safety_factor_near_1_says_why():
    """A factor of 4.6 is no clear pass at a held face, where the stress has no finite value, with a plastic whose
    values spread by 30 %. Nobody understands that warning without the reason."""
    beam = {**acceptance("fe.tet_static")[0].params, "model": "fixture:box:x_mm=80,y_mm=12,z_mm=8"}

    def bend(force):
        return envelope("fe.tet_static", **{**beam, "loads": [{"at": "box.side[+x]", "force_n": [0, 0, -force]}]})

    reply = bend(17)
    assert reply["data"]["safety_factor"] == pytest.approx(45 / (6 * 17 * 80 / (12 * 8**2)), rel=0.15)
    assert reply["verdict"] == "warn" and reply["checks"]["rows"][0][1] == "near"
    (reason,) = _reasons(reply)
    for words in (
        "tolerance of 80 %",
        "50 % because the peak stress sits at a held face",
        "30 % for",
        "above 5 passes",
    ):
        assert words in reason
    # a clear pass or fail needs no reason
    assert bend(14)["verdict"] == "pass" and not _reasons(bend(14))
    clear = envelope(
        "fe.tet_static",
        **{**beam, "material": "material:steel_generic", "loads": [{"at": "box.side[+x]", "force_n": [0, 0, -2000]}]},
    )
    assert clear["verdict"] == "fail" and not _reasons(clear)


def test_a_coarse_mesh_or_the_material_is_named_as_the_reason():
    """On a flat face the stress is finite. Elements as large as the wall read it too low, and a mesh that is fine
    enough leaves the spread of the material values."""
    coarse = _wedge(360, 4)
    (reason,) = _reasons(coarse)
    assert coarse["verdict"] == "warn" and coarse["accuracy"]["stress_rel"] == pytest.approx(0.4)
    assert "40 % because size_mm 4 is coarse for a wall of 4 mm, which" in reason and "Use size_mm <= 1.5." in reason
    fine = _wedge(360, 1.5)  # as advised
    assert fine["verdict"] == "pass" and fine["accuracy"]["stress_rel"] == pytest.approx(0.15)
    assert fine["data"]["max_von_mises_mpa"] == pytest.approx(6 * 360 * 20 / (4 * 8**2), rel=0.05)
    (reason,) = _reasons(_wedge(450, 1.5))
    assert "15 % for the peak stress and 15 % for the spread" in reason and "above 1.43 passes" in reason
    assert "size_mm" not in reason


def test_the_peak_at_a_sharp_inner_corner_is_as_uncertain_as_in_the_voxel_solver():
    """The stress in a sharp shoulder grows as the elements shrink. The bent bar is 12 mm thick up to x = 40 and 6 mm
    from there, and with a fillet of 1 mm its stress is a third higher than the sharp model shows."""

    def shoulder(force, radius, op="fe.tet_static", **options):
        cube = md.Manifold.cube
        bar = _labelled(cube((40, 10, 12)), "base")
        bar = bar.boolean(_labelled(cube((50, 10, 6)).translate((30, 0, 0)), "arm"), "union", feature="bar")
        if radius:
            block = cube((radius + 1, 10, radius + 1)).translate((39, 0, 5))
            round_ = md.Manifold.cylinder(30, radius, radius, 128).rotate((90, 0, 0))
            fillet = block - round_.translate((40 + radius, 20, 6 + radius))
            bar = bar.boolean(_labelled(fillet, "fillet"), "union", feature="joint")
        return envelope(
            op,
            model=bar,
            material="material:steel_generic",
            fixtures=["base.side[-x]"],
            loads=[{"at": "arm.side[+x]", "force_n": [0, 0, -force]}],
            **options,
        )

    sharp = shoulder(200, 0)
    assert sharp["data"]["safety_factor"] > 1.45 and sharp["accuracy"]["stress_rel"] == 0.5
    assert sharp["verdict"] == "warn" == shoulder(200, 0, "fe.voxel_static", voxel_mm=1)["verdict"]
    (reason,) = _reasons(sharp)
    assert "sharp inner corner" in reason and "fillet" in reason
    real = shoulder(200, 1)
    assert real["data"]["max_von_mises_mpa"] > 1.3 * sharp["data"]["max_von_mises_mpa"]
    assert "corner" not in " ".join(_reasons(real)) and "1 mm radius of the hole or inner fillet" in _reasons(real)[0]


def _narrowing_bar(angle):
    """A bar 10 mm thick that narrows from 40 to 20 mm at this angle, without a fillet at the inner edge."""
    end = 20 + 10 / math.tan(math.radians(angle))
    bar = _labelled(md.Manifold.cube((end + 40, 40, 10)).translate((0, -20, 0)), "bar")
    corners = [(20, 20), (end, 10), (end + 41, 10), (end + 41, 21), (20, 21)]
    beside = md.CrossSection([corners]).extrude(12).translate((0, 0, -1))
    for piece in (beside, beside.mirror((0, 1, 0))):
        bar = bar.boolean(_labelled(piece, "beside"), "cut", feature="taper")
    return bar


@pytest.mark.parametrize(("angle", "verdict"), [(10, "pass"), (25, "warn")])
def test_a_flat_inner_edge_is_a_corner_from_20_degrees_on(angle, verdict):
    """100 MPa in the narrow half. At 25 degrees a real fillet of 0.5 mm raises them to 262 MPa, beyond the yield
    strength of 250 MPa (a solution of its own with fine elements), and both solvers read about 150."""
    bar = _narrowing_bar(angle)
    for op, size in (("fe.tet_static", {}), ("fe.voxel_static", {"voxel_mm": 1})):
        load = [{"at": "bar.side[+x]", "force_n": [20_000, 0, 0]}]
        case = {"model": bar, "material": "material:steel_generic", "fixtures": ["bar.side[-x]"], "loads": load}
        reply = envelope(op, **case, **size)
        assert reply["data"]["safety_factor"] > 1.45 and reply["verdict"] == verdict
        assert reply["accuracy"]["stress_rel"] == (0.5 if verdict == "warn" else 0.15)
        text = " ".join(_reasons(reply))
        assert ("sharp inner corner" in text) == (verdict == "warn") and "radius" not in text


def _pulled(model, force, material="material:al6061", **changes):
    """A part held at its -x end and pulled at its +x end."""
    case = {"model": model, "material": material, "fixtures": ["faces(min=x)"]}
    return envelope("fe.tet_static", **{**case, "loads": [{"at": "faces(max=x)", "force_n": [force, 0, 0]}], **changes})


@pytest.mark.brep
@pytest.mark.parametrize(("hole", "force", "factor"), [(3.2, 47_500, 2.90), (2.5, 52_000, 2.89)])
def test_a_screw_hole_that_is_small_against_the_elements_does_not_pass(hole, force, factor):
    """An aluminium plate 60 x 40 x 12 mm, exact solid and all defaults. Its elements are 4 mm large, and the stress at
    the edge of the hole reaches 2.9 times the gross stress: 4 and 14 % beyond yield. (A solution of its own with fine
    bricks around the hole; Peterson's formula for thin plates gives 3.02.)"""
    plate = call("part.primitive", shape="box", size_mm=[60, 40, 12], feature="plate").models["out"]
    drilled = call("part.hole", model=plate, face="plate.top", at_mm=[[0, 0]], diameter_mm=hole).models["out"]
    peak = factor * force / (40 * 12)
    reply = _pulled(drilled, force)
    assert peak > 1.03 * 276 and reply["data"]["safety_factor"] > 1.25
    assert reply["verdict"] == "warn"
    assert reply["accuracy"]["stress_rel"] >= 1 - reply["data"]["max_von_mises_mpa"] / peak
    reason = " ".join(_reasons(reply))
    assert f"{hole / 2:g} mm radius of the hole" in reason and "at the peak" in reason and "corner" not in reason


def _hole_factor(diameter, width):
    """Peterson: peak over gross stress at a hole in the middle of a pulled plate."""
    k = 1 - diameter / width
    return (2 + 0.284 * k - 0.6 * k**2 + 1.32 * k**3) / k


def _drilled(size, *holes):
    """A plate from the origin with holes (x, y, diameter) through its thickness."""
    plate = _labelled(md.Manifold.cube(size), "plate")
    for x, y, diameter in holes:
        pin = md.Manifold.cylinder(3 * size[2], diameter / 2, diameter / 2, 96).translate((x, y, -size[2]))
        plate = plate.boolean(_labelled(pin, "pin"), "cut", feature="hole")
    return plate


def _shoulder_bar(radius):
    """A flat bar, 10 mm wide, that steps from 20 to 10 mm height at x = 40 with a fillet above and below."""
    cube = md.Manifold.cube
    bar = _labelled(cube((40, 10, 20)).translate((0, 0, -10)), "base")
    bar = bar.boolean(_labelled(cube((50, 10, 10)).translate((30, 0, -5)), "arm"), "union", feature="bar")
    round_ = md.Manifold.cylinder(30, radius, radius, 128).rotate((90, 0, 0)).translate((40 + radius, 20, 5 + radius))
    fillet = cube((radius + 1, 10, radius + 1)).translate((39, 0, 4)) - round_
    for piece in (fillet, fillet.mirror((0, 0, 1))):
        bar = bar.boolean(_labelled(piece, "fillet"), "union", feature="joint")
    return bar


@pytest.mark.parametrize(
    ("model", "size", "force", "nominal", "factor"),
    [
        (lambda: _drilled((60, 40, 20), (30, 20, 4)), None, (1, 0, 0), 1 / (40 * 20), _hole_factor(4, 40)),
        (lambda: _shoulder_bar(1), 2.5, (1, 0, 0), 1 / 100, 2.52),
        (lambda: _shoulder_bar(1), 2.5, (0, 0, -1), 6 * 39 / (10 * 10**2), 1.95),
        (lambda: _shoulder_bar(2), 5, (0, 0, -1), 6 * 38 / (10 * 10**2), 1.56),
    ],
    ids=["hole", "fillet-pulled", "fillet-bent", "larger-fillet-bent"],
)
def test_the_stated_accuracy_covers_what_coarse_elements_miss(model, size, force, nominal, factor):
    """Peterson's factors for a pulled plate with a hole and for a flat bar with a shoulder. A part that is stressed
    3 % beyond yield there must not pass, however low the reading is."""
    load = [250 * 1.03 / (nominal * factor) * part for part in force]
    changes = {"loads": [{"at": "faces(max=x)", "force_n": load}], "material": "material:steel_generic"}
    reply = _pulled(model(), 0, **changes, **({"size_mm": size} if size else {}))
    missed = 1 - reply["data"]["max_von_mises_mpa"] / (250 * 1.03)
    assert missed > 0.3  # a reading that is right would prove nothing
    assert reply["accuracy"]["stress_rel"] >= missed and reply["verdict"] == "warn"
    assert "radius of the hole or inner fillet at the peak" in " ".join(_reasons(reply))


def test_a_small_hole_counts_where_another_place_shows_the_highest_stress():
    """A plate 40 mm wide narrows softly to 24 mm at x = 75. The peak is read there, 2.2 times the gross stress. The
    2 mm hole at x = 25 reaches 3.0 times (Peterson), but elements of 4 mm show much less."""
    plate = _drilled((110, 40, 12), (25, 20, 2))
    for y in (-12, 52):
        waist = md.Manifold.cylinder(36, 20, 20, 256).translate((75, y, -12))
        plate = plate.boolean(_labelled(waist, "waist"), "cut", feature="soft")
    reply = _pulled(plate, 60 * 40 * 12, material="material:steel_generic")
    peak = reply["data"]["max_von_mises_mpa"]
    assert abs(reply["data"]["peak_at_mm"][0] - 75) < 2 and 1 - peak / (60 * _hole_factor(2, 40)) > 0.25
    assert reply["accuracy"]["stress_rel"] >= 1 - peak / (60 * _hole_factor(2, 40)) and reply["verdict"] == "warn"
    (reason,) = _reasons(reply)
    x, y, _ = (float(part) for part in reason.split("fillet at [")[1].split("]")[0].split(","))
    assert "for the 1 mm radius of the hole" in reason and math.hypot(x - 25, y - 20) == pytest.approx(1, abs=0.05)


def test_a_part_does_not_pass_because_its_fillet_was_left_out():
    """A pulled bar with a hole of 16 mm and a step from 56 to 26 mm height further on. The peak is read at the hole, 1.77
    times the stress in the thin part, and 1.62 in the sharp step. With a fillet of 0.5 mm the step reaches 3.1 times (a
    solution of its own with fine elements): with this load the part yields there."""

    def bar(radius):
        cube, pin = md.Manifold.cube, md.Manifold.cylinder
        part = _labelled(cube((95, 12, 56)), "base")
        part = part.boolean(_labelled(cube((60, 12, 26)).translate((80, 0, 0)), "arm"), "union", feature="bar")
        if radius:
            round_ = pin(40, radius, radius, 64).rotate((90, 0, 0)).translate((95 + radius, 30, 26 + radius))
            fillet = cube((radius + 1, 12, radius + 1)).translate((94, 0, 25)) - round_
            part = part.boolean(_labelled(fillet, "fillet"), "union", feature="joint")
        hole = pin(40, 8, 8, 96).rotate((90, 0, 0)).translate((45, 30, 28))
        return part.boolean(_labelled(hole, "pin"), "cut", feature="hole")

    force = 81 * 26 * 12
    assert 3.1 * 81 > 250
    sharp, real = (_pulled(bar(radius), force, material="material:steel_generic") for radius in (0, 0.5))
    assert sharp["data"]["safety_factor"] > 1.7 and abs(sharp["data"]["peak_at_mm"][0] - 45) < 3
    assert sharp["verdict"] == real["verdict"] == "warn"
    assert sharp["accuracy"]["stress_rel"] >= 1 - sharp["data"]["max_von_mises_mpa"] / (3.1 * 81)
    (reason,) = [text for text in _reasons(sharp) if "SF" in text]
    x, _, z = (float(part) for part in reason.split("sharp inner corner at [")[1].split("]")[0].split(","))
    assert (x, z) == pytest.approx((95, 26), abs=0.1) and "Give the corner its fillet" in reason


needs_netgen = pytest.mark.skipif(importlib.util.find_spec("netgen") is None, reason="install the tetra extra")


@needs_netgen
@pytest.mark.brep
def test_a_fillet_is_not_called_a_sharp_corner():
    """The general mesher puts one or two elements on a quarter circle, so their faces fold at a fillet as they do in a
    corner. The model tells the two apart."""

    def bracket(fillet):
        shape = {"thickness_mm": 10, "leg_a_mm": 40, "leg_b_mm": 40, "width_mm": 20, "fillet_mm": fillet}
        part = call("gen.bracket", kind="L", holes="M5", feature="bracket", **shape).models["out"]
        reply = envelope(
            "fe.tet_static",
            model=part,
            material="material:al6061",
            fixtures=["bracket.side[back]"],
            loads=[{"at": "bracket.side[end_a]", "force_n": [0, 0, -2200]}],
        )
        assert reply["data"]["mesh_method"] == "netgen" and reply["verdict"] == "warn"
        return reply["accuracy"]["stress_rel"], " ".join(_reasons(reply))

    share, reason = bracket(3)
    assert "for the 3 mm radius of the hole or inner fillet at the peak" in reason and "corner" not in reason
    assert 0.15 < share < 0.35
    share, reason = bracket(0)
    assert "sits at a sharp inner corner" in reason and share == 0.5


@needs_netgen
@pytest.mark.brep
@pytest.mark.parametrize(
    ("hole", "radius"),
    [
        ({"spec": "M4", "kind": "csk"}, 2.25),
        ({"spec": "M4", "kind": "cbore"}, 2.25),
        ({"diameter_mm": 8, "depth_mm": 6}, 4),
    ],
    ids=["countersunk", "counterbored", "blind"],
)
def test_the_round_wall_of_a_screw_hole_is_no_corner(hole, radius):
    plate = call("part.primitive", shape="box", size_mm=[36, 28, 12], feature="plate").models["out"]
    drilled = call("part.hole", model=plate, face="plate.top", at_mm=[[0, 0]], **hole).models["out"]
    reason = " ".join(_reasons(_pulled(drilled, 28_000)))
    assert f"for the {radius} mm radius of the hole or inner fillet at the peak" in reason and "corner" not in reason


@needs_netgen
@pytest.mark.brep
def test_the_floor_edge_of_a_hole_is_a_corner():
    """Pressure bends the 2.5 mm thick floor of a blind hole. The peak sits at its rim, where the floor meets the round
    wall at a right angle."""
    block = call("part.primitive", shape="box", size_mm=[36, 36, 8], feature="block").models["out"]
    cup = call("part.hole", model=block, face="block.top", at_mm=[[0, 0]], diameter_mm=20, depth_mm=5.5).models["out"]
    reply = envelope(
        "fe.tet_static",
        model=cup,
        material="material:steel_generic",
        fixtures=["block.side[-x]", "block.side[+x]", "block.side[-y]", "block.side[+y]"],
        loads=[{"at": "hole1.floor[0]", "pressure_mpa": 20}],
        size_mm=2,
    )
    x, y, _ = reply["data"]["peak_at_mm"]
    assert math.hypot(x, y) == pytest.approx(10, abs=1) and reply["accuracy"]["stress_rel"] == 0.5
    assert "sits at a sharp inner corner" in " ".join(_reasons(reply))


@needs_netgen
@pytest.mark.brep
def test_a_ball_shaped_pit_is_named_by_its_radius():
    """The highest stress lies at the bottom of the pit, at the pole of the ball, where the facets are narrow and askew."""
    block = call("part.primitive", shape="box", size_mm=[60, 50, 20], feature="block").models["out"]
    ball = call("part.primitive", shape="sphere", r_mm=4, feature="ball").models["out"]
    top = block.bbox()[1][2] - sum(z for _, _, z in ball.bbox()) / 2
    ball = call("model.transform", model=ball, translate_mm=[0, 0, top]).models["out"]
    pit = call("part.boolean", a=block, b=ball, op="cut").models["out"]
    reply = _pulled(pit, 100_000, material="material:steel_generic")
    x, y, _ = reply["data"]["peak_at_mm"]
    assert math.hypot(x, y) < 4 and reply["verdict"] == "warn"
    (reason,) = [text for text in _reasons(reply) if "radius" in text]
    assert float(reason.split("for the ")[1].split(" mm radius")[0]) == pytest.approx(4, rel=0.2)


def test_a_large_displacement_is_not_judged():
    """30 N bend the ASA beam by 6 mm, 6 % of its length, at two fifths of the yield stress."""
    loads = [{"at": "box.side[+x]", "force_n": [0, 0, -30]}]
    reply = envelope("fe.tet_static", **{**acceptance("fe.tet_static")[0].params, "loads": loads})
    assert reply["data"]["max_disp_mm"] == pytest.approx(6, rel=0.02)
    assert reply["verdict"] == "incomplete" and reply["summary"].startswith("INCOMPLETE")
    assert "W_FE_LARGE_DISPLACEMENT" in [note["code"] for note in reply["warn"]]


@pytest.mark.brep
def test_pressure_is_inward_and_matches_total_force():
    args = {"model": "fixture:box:kernel=brep,x_mm=100,y_mm=10,z_mm=10", "size_mm": 4}
    p = _run("tet_static", **args, loads=[{"at": "box.side[+x]", "pressure_mpa": 1}])
    f = _run("tet_static", **args, loads=[{"at": "box.side[+x]", "force_n": [-100, 0, 0]}])
    assert p.data["applied_force_n"] == pytest.approx([-100, 0, 0], abs=1e-7)
    assert p.data["max_disp_mm"] == pytest.approx(f.data["max_disp_mm"], rel=1e-6)
    assert p.data["max_disp_mm"] == pytest.approx(100 * 100 / (2000 * 100), rel=0.03)


def test_modal(ws):
    result = _run("modal", n=3)
    d = result.data
    assert len(d["freqs_hz"]) == 3 and np.all(np.diff(d["freqs_hz"]) >= 0)
    assert d["freqs_hz"][0] == pytest.approx(417.8, rel=0.03)
    assert d["freqs_hz"][1] == pytest.approx(2 * 417.8, rel=0.03)
    assert d["mass_g"] == pytest.approx(39.25)
    assert d["residual_ratio"] < 1e-6
    with np.load(ws.root / result.files["field"], allow_pickle=False) as field:
        assert field["modes"].shape == (3, d["nodes"], 3)
        assert np.all(field["modes"][:, field["fixed"]] == 0)
        assert np.allclose(np.linalg.norm(field["modes"], axis=2).max(axis=1), 1)
    finer = _run("modal", n=1, size_mm=2)
    assert finer.data["freqs_hz"][0] == pytest.approx(d["freqs_hz"][0], rel=0.002)


def test_thermal(ws):
    result = _run("thermal")
    d = result.data
    assert d["heat_flow_w"] == pytest.approx(16.7, abs=1e-8)
    assert d["residual_ratio"] < 1e-8
    with np.load(ws.root / result.files["field"]) as field:
        assert np.allclose(field["temperature_degc"], 50 - field["points_mm"][:, 0])
    for key, value in (("w", 10), ("w_per_mm2", 0.1)):
        heated = _run("thermal", temps={"box.side[-x]": "293.15 K"}, flux=[{"at": "box.side[+x]", key: value}]).data
        assert heated["max_temp_degc"] == pytest.approx(20 + 10 * 100 / (0.167 * 100))
        assert heated["reaction_heat_w"] == pytest.approx(-10)
        assert heated["heat_flow_w"] == pytest.approx(10)
    uniform = _run("thermal", temps={"box.top": 25})
    assert uniform.data["heat_flow_w"] == pytest.approx(0, abs=1e-8)


def test_buckling(ws):
    result = _run("buckling", n=2)
    d = result.data
    reference = math.pi**2 * 210000 * (math.pi * 20**4 / 64) / (2 * 500) ** 2
    assert d["critical_load_n"] == pytest.approx(reference, rel=0.05)
    assert d["load_factors"][0] == pytest.approx(d["load_factors"][1], rel=0.01)
    assert d["residual_ratio"] < 1e-5
    with np.load(ws.root / result.files["field"]) as field:
        assert field["modes"].shape == (2, d["nodes"], 3)
        assert np.allclose(field["modes"][:, field["fixed"]], 0)
    scaled = _run("buckling", loads=[{"at": "cylinder.top", "force_n": [0, 0, -100]}]).data
    assert scaled["critical_load_n"] == pytest.approx(d["critical_load_n"], rel=1e-5)
    assert scaled["load_factors"][0] == pytest.approx(d["load_factors"][0] / 100, rel=1e-5)


@pytest.mark.parametrize(("share", "verdict"), [(0.4, "pass"), (0.98, "warn"), (1.1, "fail"), (2.1, "fail")])
def test_buckling_judges_the_first_load_factor(share, verdict):
    """A square 10 x 10 x 300 mm steel column fixed at its foot buckles at pi^2 E I / (4 L^2) = 4798 N."""
    critical = math.pi**2 * 210000 * (10**4 / 12) / (4 * 300**2)
    reply = envelope(
        "fe.buckling",
        model="fixture:box:x_mm=10,y_mm=10,z_mm=300",
        material="material:steel_generic",
        fixtures=["box.bottom"],
        loads=[{"at": "box.top", "force_n": [0, 0, -share * critical]}],
        n=2,
    )
    assert reply["data"]["load_factors"][0] == pytest.approx(1 / share, rel=0.01)
    assert reply["verdict"] == verdict and reply["summary"].startswith(verdict.upper())
    row, strength = reply["checks"]["rows"]
    assert row[0] == "fe.load_factor" and row[2] == pytest.approx(1 / share, rel=0.01) and row[3] == 1
    assert strength[:2] == ["fe.safety_factor", "pass"]
    # a factor close to 1 comes with the reason why it does not decide, on either side
    assert ["tolerance of 18 %" in text for text in _reasons(reply)] == [True] * (0.9 < share < 1.2)


def _column(length, force, material="material:steel_generic"):
    return {
        "model": f"fixture:box:x_mm=10,y_mm=10,z_mm={length}",
        "material": material,
        "fixtures": ["box.bottom"],
        "loads": [{"at": "box.top", "force_n": [0, 0, -force]}],
    }


@pytest.mark.parametrize(("length", "force"), [(60, 60_000), (30, 100_000)])
def test_a_short_column_is_crushed_before_it_buckles(length, force):
    """600 and 1000 MPa in steel that yields at 250. By Euler's formula the columns bear 2 and 4.8 times the load."""
    reply = envelope("fe.buckling", **_column(length, force))
    assert reply["data"]["load_factors"][0] > 1.9
    assert reply["data"]["safety_factor"] == pytest.approx(250 * 100 / force, rel=0.05)
    rows = {row[0]: row for row in reply["checks"]["rows"]}
    assert rows["fe.load_factor"][1] == "pass" and rows["fe.safety_factor"][1] == "fail"
    assert reply["verdict"] == "fail" == envelope("fe.tet_static", **_column(length, force))["verdict"]
    assert reply["summary"].startswith("FAIL") and "yields first" in reply["summary"]


def test_an_elastic_critical_load_beyond_the_yield_strength_is_named():
    """Many apply 1 N to read the critical load. The short column passes that, but it never bears the 451 kN at which
    it would buckle: at 25 kN it yields. The slender one does buckle first."""
    short = envelope("fe.buckling", **_column(30, 1))
    assert short["verdict"] == "pass" and short["data"]["critical_load_n"] > 400_000
    (reason,) = _reasons(short)
    load = float(reason.split("about ")[1].split(" N")[0])
    assert load == pytest.approx(250 * 100, rel=0.05) and "critical_load_n" in reason
    # Euler's 169 MPa at 160 mm are below the yield strength, but above half of it Johnson's formula gives less
    middle = envelope("fe.buckling", **_column(160, 1))
    assert "yields" not in middle["summary"] and "above half of that load" in " ".join(_reasons(middle))
    section = {"i_mm4": 10**4 / 12, "area_mm2": 100, "k_factor": 2, "material": "material:steel_generic"}
    assert (
        call("calc.column", length_mm=160, **section).data["johnson_load_n"] < 0.95 * middle["data"]["critical_load_n"]
    )
    slender = envelope("fe.buckling", **_column(300, 1))
    assert slender["verdict"] == "pass" and not _reasons(slender) and "yields" not in slender["summary"]
    assert call("calc.column", length_mm=300, **section).data["johnson_load_n"] is None


def test_buckling_without_a_yield_strength():
    """Acrylic has a tensile strength only. Without any strength the answer stays open: the part may be crushed."""
    reply = envelope("fe.buckling", **_column(100, 100, "material:acrylic"))
    assert reply["verdict"] == "pass" and reply["data"]["safety_factor"] == pytest.approx(72, rel=0.1)
    assert "uts_mpa" in " ".join(_reasons(reply))
    with profile("material", "bare", {"density_g_cm3": 1.0, "e_mpa": 2000.0, "poisson_ratio": 0.3}) as bare:
        reply = envelope("fe.buckling", **_column(100, 100, bare))
    assert reply["verdict"] == "incomplete" and reply["summary"].startswith("INCOMPLETE")
    assert "safety_factor" not in reply["data"] and "only elastic buckling" in " ".join(_reasons(reply))


def test_tensile_column_does_not_get_a_buckling_rating():
    with pytest.raises(CadError, match="compressive"):
        _run(
            "buckling",
            model="fixture:box:x_mm=40,y_mm=10,z_mm=10",
            fixtures=["box.side[-x]"],
            loads=[{"at": "box.side[+x]", "force_n": [10, 0, 0]}],
        )


def test_positions():
    result = _run("positions")
    rows = result.data["rows"]["rows"]
    assert len(rows) == 4 and result.data["part_name"] == "beam"
    assert [r[0] for r in rows] == pytest.approx([0, 30, 60, 90])
    assert [r[1] for r in rows] == pytest.approx([2] * 4, rel=0.03)
    assert result.data["min_safety_factor"] == pytest.approx(min(r[2] for r in rows))
    worst = next(row for row in rows if row[0] == result.data["at_deg"])
    assert worst[2] == pytest.approx(result.data["min_safety_factor"])


def _flat_beam(force, **changes):
    """A 100 x 20 x 5 mm steel beam that turns about its own axis under a vertical load at its end. Lying flat it
    bears a quarter of what it bears on edge: 6 F L / (20 x 5^2) against 6 F L / (5 x 20^2)."""
    asm = call(
        "asm.create",
        parts={"base": "fixture:box:x_mm=10,y_mm=20,z_mm=5", "beam": "fixture:box:x_mm=100,y_mm=20,z_mm=5"},
        joints=[
            {
                "name": "spin",
                "kind": "revolute",
                "parent": "base",
                "child": "beam",
                "axis": "+x",
                "origin_mm": [0, 0, 2.5],
                "range_deg": [0, 180],
            }
        ],
    ).models["out"]
    return envelope(
        "fe.positions",
        **{
            "asm": asm,
            "joint": "spin",
            "range_deg": [0, 90],
            "steps": 3,
            "material": "material:steel_generic",
            "fixtures": ["beam/box.side[-x]"],
            "loads": [{"at": "beam/box.side[+x]", "force_n": [0, 0, -force]}],
            "voxel_mm": 1.25,
            **changes,
        },
    )


def test_positions_takes_the_worst_verdict_of_all_poses():
    """400 N give 480 MPa lying flat and 120 MPa on edge, against 250 MPa at which steel yields."""
    reply = _flat_beam(400)
    table = reply["data"]["rows"]
    verdicts = [row[table["cols"].index("verdict")] for row in table["rows"]]
    factors = [row[table["cols"].index("safety_factor")] for row in table["rows"]]
    assert verdicts[0] == "fail" and verdicts[-1] != "fail" and factors[0] < 0.7 and factors[-1] > 1.5
    assert reply["verdict"] == "fail" and reply["data"]["at_deg"] == 0
    (row,) = reply["checks"]["rows"]
    assert row[0] == "fe.safety_factor" and row[2] == pytest.approx(factors[0], rel=0.01)
    assert reply["summary"].startswith("FAIL") and "0 deg" in reply["summary"]
    assert _flat_beam(400, range_deg=[90, 90.5], steps=2)["verdict"] != "fail"
    assert _flat_beam(20)["verdict"] == "pass"


def test_positions_is_incomplete_when_a_pose_bends_too_far():
    """The ASA beam under 30 N moves by 6 % of its length at every angle: fe.voxel_static does not judge that."""
    loads = [{"at": "beam/box.side[+x]", "force_n": [0, 0, -30]}]
    reply = envelope("fe.positions", **{**acceptance("fe.positions")[0].params, "steps": 2, "loads": loads})
    assert reply["verdict"] == "incomplete" and reply["summary"].startswith("INCOMPLETE")


@needs_netgen
def test_non_prismatic_boundary():
    result = _run(
        "tet_static",
        model="fixture:neck",
        fixtures=["faces(min=z)"],
        loads=[{"at": "faces(max=z)", "force_n": [0, 0, -10]}],
        size_mm=2.5,
    )
    assert result.data["mesh_method"] == "netgen"
    assert result.data["reaction_force_n"] == pytest.approx([0, 0, 10], abs=1e-6)
    assert result.data["volume_error_ratio"] < 0.015


@pytest.mark.parametrize(
    ("name", "changes"),
    [
        ("tet_static", {"fixtures": []}),
        ("tet_static", {"loads": []}),
        ("tet_static", {"loads": [{"at": "box.side[-x]", "force_n": [0, 0, 10]}]}),
        ("tet_static", {"size_mm": 0.001}),
        ("thermal", {"temps": {}}),
        ("thermal", {"temps": {"box.top": 20, "box.side[+x]": 10}}),
        ("thermal", {"flux": [{"at": "box.top", "w": 10, "w_per_mm2": 1}]}),
        ("modal", {"n": 0}),
        ("buckling", {"n": 30}),
        ("positions", {"steps": 1}),
        ("positions", {"joint": "missing"}),
        ("positions", {"fixtures": ["base/box.side[+x]"]}),
    ],
)
def test_input_errors(name, changes):
    with pytest.raises(CadError) as err:
        _run(name, **changes)
    assert (
        err.value.code in {"E_PARAM_RANGE", "E_TOO_LARGE", "E_PARAM_MISSING", "E_PARAM_TYPE", "E_PARAM_CONFLICT"}
        and err.value.fix
    )
