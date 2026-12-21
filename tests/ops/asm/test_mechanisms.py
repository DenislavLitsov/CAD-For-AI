"""Loop closure, multi-axis coordinate frames and analytic point and cam velocities."""

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, fixture_model


def _loop(branch="open"):
    return {"coincident": ["coupler", "rocker"], "points_mm": [[140, 0, 0], [200, 0, 0]], "branch": branch}


@pytest.mark.parametrize("branch", ["open", "crossed"])
@pytest.mark.parametrize("drive", [0, 45, 90, 165])
def test_solve(branch, drive):
    constraints = [{"joint": "crank", "angle_deg": drive}, _loop(branch)]
    result = call("asm.solve", asm="fixture:asm_four_bar", constraints=constraints)
    pose = result.data["pose"]
    assert result.data["dof"] == 0 and result.data["residual_mm"] < 1e-6
    assert pose["crank"] == drive
    a = math.radians(drive)
    x, y = 40 * math.cos(a), 40 * math.sin(a)
    d = math.hypot(120 - x, y)
    alpha = math.atan2(y, x - 120)
    opening = math.acos((d * d + 80**2 - 100**2) / (160 * d))
    expected = alpha - opening if branch == "open" else alpha + opening
    assert math.remainder(pose["rocker"] - math.degrees(expected), 360) == pytest.approx(0, abs=1e-6)
    asm, _ = fixture_model("asm_four_bar")
    moved = asm.pose(pose)
    home = asm.pose({})
    first, second = [
        moved[part] @ np.linalg.solve(home[part], [*p, 1])
        for part, p in zip(_loop()["coincident"], _loop()["points_mm"])
    ]
    assert np.allclose(first, second, atol=1e-6, rtol=0)


def test_mobility():
    assert call("asm.solve", asm="fixture:asm_four_bar", constraints=[]).data["dof"] == 3
    assert call("asm.solve", asm="fixture:asm_four_bar", constraints=[_loop()]).data["dof"] == 1
    model = call(
        "asm.create",
        parts={"base": "fixture:cube", "slide": "fixture:box"},
        joints=[
            {"kind": "prismatic", "name": "gap", "parent": "base", "child": "slide", "axis": "+x", "range_mm": [0, 10]}
        ],
    ).models["out"]
    loop = {"coincident": ["base", "slide"], "points_mm": [[5, 0, 0], [0, 0, 0]]}
    solved = call("asm.solve", asm=model, constraints=[loop])
    assert solved.data["pose"] == pytest.approx({"gap": 5}, abs=1e-6)
    assert solved.data["dof"] == 0 and solved.data["angles"]["rows"] == []


def test_no_closure():
    impossible = {**_loop(), "points_mm": [[40, 0, 0], [120, 0, 0]]}
    with pytest.raises(CadError) as err:
        call("asm.solve", asm="fixture:asm_four_bar", constraints=[{"joint": "crank", "angle_deg": 0}, impossible])
    assert err.value.code == "E_GEOM_OP_FAILED"
    for constraint in (
        {"joint": "missing", "angle_deg": 1},
        {"joint": "rocker", "distance_mm": 1},
        {"coincident": ["crank", "unknown"], "points_mm": [[0, 0, 0], [1, 1, 1]]},
    ):
        with pytest.raises(CadError) as failed:
            call("asm.solve", asm="fixture:asm_four_bar", constraints=[constraint])
        assert failed.value.code in {"E_PARAM_RANGE", "E_PARAM_TYPE"}
    with pytest.raises(CadError, match="inconsistent"):
        call(
            "asm.solve", asm="fixture:asm_four_bar", constraints=[{"joint": "crank", "angle_deg": q} for q in (10, 12)]
        )


def _joint(kind, **overrides):
    args = {
        "asm": "fixture:asm_free_lid",
        "name": "pivot",
        "kind": kind,
        "parent": "base",
        "child": "lid",
        "origin_mm": [0, 0, 10],
    }
    return call("asm.add_joint", **{**args, **overrides})


@pytest.mark.parametrize(
    ("kind", "pose", "target"),
    [
        ("ball", {"pivot.rx": 90, "pivot.ry": 90, "pivot.rz": 0}, [0, 2, 10]),
        ("planar", {"pivot.x": "0.5 cm", "pivot.y": 3, "pivot.rz": 90}, [5, 5, 10]),
        ("cylindrical", {"pivot.z": 10, "pivot.rz": -90}, [0, -2, 20]),
    ],
)
def test_compound(kind, pose, target):
    r = _joint(kind)
    asm = r.models["out"]
    assert r.data["dof"] == len(pose) and set(asm.joint_values()) == set(pose)
    assert len(asm.joints) == 1 and asm.joints[0].kind == kind and set(asm.parts) == {"base", "lid"}
    home = asm.pose({})
    local = np.linalg.solve(home["lid"], [2, 0, 10, 1])
    assert asm.pose(pose)["lid"] @ local == pytest.approx([*target, 1], abs=1e-6)
    assert np.allclose(home["base"], asm.pose(pose)["base"])


@pytest.mark.parametrize("kind", ["ball", "planar", "cylindrical"])
def test_rebase(ws, kind):
    import cad_for_ai as cad

    asm = _joint(kind, axis=[1, 2, 3]).models["out"]
    first = dict(zip(asm.joint_values(), (25, -12, 30)))
    second = {key: -value for key, value in first.items()}
    new = call("asm.pose", asm=asm, pose=first).models["out"]
    restored = ws.load(cad.save(new, "moved"))
    assert new.version_hash() == restored.version_hash()
    assert restored.joint_values() == pytest.approx(first)
    assert np.allclose(asm.pose(first)["lid"], restored.pose({})["lid"])
    assert np.allclose(asm.pose(second)["lid"], restored.pose(second)["lid"])
    move = call("model.transform", model=restored, rotate_deg=[0, 0, 90]).models["out"]
    turn = np.array([[0, -1, 0, 0], [1, 0, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])
    assert np.allclose(move.pose(second)["lid"], turn @ asm.pose(second)["lid"], atol=1e-6)


def test_attach_errors():
    for kwargs in ({"parent": "lid"}, {"name": "1"}, {"child": "unknown"}, {"asm": "fixture:asm_hinge"}):
        with pytest.raises(CadError):
            _joint("ball", **kwargs)
    with pytest.raises(CadError, match="loop"):
        _joint("ball", asm=_joint("ball").models["out"], name="back", parent="lid", child="base")


def test_velocity():
    for rate, expected in [("60 deg/s", 50 * math.pi / 3), ("-10 rpm", -50 * math.pi / 3), ("1 rad/s", 50)]:
        r = call(
            "asm.velocity", asm="fixture:asm_four_bar", joint="rocker", rate=rate, part="rocker", point_mm=[170, 0, 0]
        )
        assert r.data["speed_mm_s"] == pytest.approx(abs(expected))
        assert r.data["velocity_mm_s"] == pytest.approx([0, expected, 0])
    model = _joint("ball").models["out"]
    saved = call("asm.pose", asm=model, pose={"pivot.rx": 45, "pivot.ry": 18}).models["out"]
    values = saved.joint_values()
    point = [12, 20, 7]
    h = 1e-5
    local = np.linalg.solve(saved.pose({})["lid"], [*point, 1])
    for key in values:
        endpoints = [saved.pose({key: values[key] + 40 * t})["lid"] @ local for t in (-h, h)]
        result = call("asm.velocity", asm=saved, joint=key, rate="40 deg/s", part="lid", point_mm=point)
        assert result.data["velocity_mm_s"] == pytest.approx((endpoints[1] - endpoints[0])[:3] / (2 * h), abs=1e-6)


def test_velocity_from_coupling():
    asm = call(
        "asm.create",
        parts=dict.fromkeys(["ground", "a", "b"], "fixture:cube"),
        joints=[
            {"name": "motor", "kind": "revolute", "parent": "ground", "child": "a"},
            {"name": "travel", "kind": "prismatic", "axis": "+x", "parent": "a", "child": "b"},
        ],
        couplings=[{"driver": "motor", "driven": "travel", "ratio": 0.2}],
    ).models["out"]
    velocity = call("asm.velocity", asm=asm, joint="motor", rate="10 deg/s", part="b", point_mm=[12, 0, 4])
    assert velocity.data["velocity_mm_s"] == pytest.approx([2, 12 * math.pi / 18, 0])
    slide = _joint("planar").models["out"]
    assert call("asm.velocity", asm=slide, joint="pivot.y", rate="120 mm/min", part="lid", point_mm=[0, 0, 10]).data[
        "speed_mm_s"
    ] == pytest.approx(2)


def test_rate_errors():
    for rate in ("10", "1mm/s", "bogus", "1e3"):
        with pytest.raises(CadError):
            call(
                "asm.velocity", asm="fixture:asm_four_bar", joint="rocker", rate=rate, part="rocker", point_mm=[0, 0, 0]
            )


@pytest.mark.parametrize("style", ["flat", "roller", "knife"])
def test_cam(style):
    extra = {"roller_r_mm": 4} if style == "roller" else {}
    result = call("asm.cam_follower", cam="fixture:asm_eccentric_cam", follower=style, **extra)
    assert result.data["profile_method"] == "regular_circle"
    assert result.data["lift_max_mm"] == pytest.approx(10, abs=1e-7)
    assert len(result.data["lift"]["rows"]) == 360
    for theta, lift, pressure in result.data["lift"]["rows"][::15]:
        a = math.radians(theta)
        r = 20 + extra.get("roller_r_mm", 0)
        lateral = 0 if style == "flat" else 5 * math.sin(a)
        assert lift == pytest.approx(5 * (1 - math.cos(a)) + math.sqrt(r * r - lateral * lateral) - r, abs=1e-7)
        assert pressure == pytest.approx(math.degrees(math.asin(abs(lateral) / r)), abs=1e-6)
    square = call("asm.cam_follower", cam="fixture:cube", follower=style, steps=8, **extra)
    assert square.data["profile_method"] == "projected_edges"
    assert square.data["lift_max_mm"] == pytest.approx(5 * (math.sqrt(2) - 1))
    faceted = call("asm.cam_follower", cam="fixture:asm_eccentric_cam", follower=style, fit_circle=False)
    assert faceted.data["profile_method"] == "projected_edges"
    assert faceted.data["lift_max_mm"] == pytest.approx(10, abs=0.01)


def test_cam_errors():
    for kw in ({"steps": 0}, {"roller_r_mm": 1}):
        with pytest.raises(CadError):
            call("asm.cam_follower", cam="fixture:asm_eccentric_cam", follower="flat", **kw)
    remote = fixture_model("cube")[0].translate((10, 20, 0))
    with pytest.raises(CadError):
        call("asm.cam_follower", cam=remote, follower="knife")
