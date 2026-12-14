"""Rigid assembly alignment, saved references and mate diagnostics."""

import numpy as np
import pytest

from cad_for_ai.testing import call, envelope, fixture_model


def test_distance_and_motion():
    ref = "fixture:asm_hinge"
    result = call("asm.mate", asm=ref, a=f"{ref}::base/base.top", b="lid/lid.bottom", kind="distance", value_mm="0.2cm")
    assert result.data == {"moved": "lid", "remaining_dof": 3, "residual_mm": 0}
    model = result.models["out"]
    assert call("asm.interference", asm=model).data["min_gap_mm"] == pytest.approx(2)
    assert model.pose({"hinge": 90})["lid"] @ [20, 0, 0, 1] == pytest.approx([-22, 0, 50, 1])
    saved = envelope("asm.mate", asm=model, a="base/base.top", b="lid/lid.bottom", move="base", kind="coincident")
    assert saved["data"]["moved"] == "base"
    moved = call("asm.pose", asm=saved["models"]["out"], pose={}).models["out"]
    assert moved.placements["base"][2, 3] == pytest.approx(2)
    assert moved.placements["lid"][2, 3] == model.placements["lid"][2, 3] == 12
    assert moved.joints[0].origin_mm == pytest.approx([-20, 0, 12])
    assert model.placements["base"][2, 3] == 0


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
def test_concentric(kernel):
    cyl, _ = fixture_model("cylinder", kernel=kernel)
    placement = [[0, 0, 1, 7], [0, 1, 0, 5], [-1, 0, 0, 30], [0, 0, 0, 1]]
    model = call("asm.create", parts={"a": cyl, "b": cyl}, placements={"b": placement}).models["out"]
    aligned = call("asm.mate", asm=model, a="a/cylinder.wall", b="b/axis(cylinder.wall)", kind="concentric")
    assert aligned.data["remaining_dof"] == 2
    assert aligned.data["residual_mm"] < 1e-8
    transform = aligned.models["out"].placements["b"]
    assert transform[:2, 3] == pytest.approx([0, 0], abs=1e-7)
    assert abs(transform[2, 2]) == pytest.approx(1)
    assert np.linalg.det(transform[:3, :3]) == pytest.approx(1)


@pytest.mark.parametrize("angle", [0, 30, 90, 120, 180])
def test_angle_about_moving_face_centroid(angle):
    aligned = call(
        "asm.mate", asm="fixture:asm_hinge", a="base/plane(base.top)", b="lid/lid.top", kind="angle", value_deg=angle
    )
    m = aligned.models["out"].placements["lid"]
    assert m @ [0, 0, 4, 1] == pytest.approx([0, 0, 14, 1])
    assert m[2, 2] == pytest.approx(np.cos(np.deg2rad(angle)), abs=1e-9)
    assert np.linalg.det(m[:3, :3]) == pytest.approx(1)


def test_parallel_and_antiparallel():
    paired = call("asm.mate", asm="fixture:asm_hinge", a="base/base.side[+x]", b="lid/lid.top", kind="parallel")
    assert abs(paired.models["out"].placements["lid"][0, 2]) == pytest.approx(1)
    same = call("asm.mate", asm="fixture:asm_hinge", a="base/base.top", b="lid/lid.top", kind="coincident")
    m = same.models["out"].placements["lid"]
    assert m[2, 2] == pytest.approx(-1)
    assert m @ [0, 0, 4, 1] == pytest.approx([0, 0, 10, 1])


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"kind": "distance"}, "E_PARAM_MISSING"),
        ({"value_mm": 1}, "E_PARAM_CONFLICT"),
        ({"kind": "angle", "value_deg": 181}, "E_PARAM_RANGE"),
        ({"kind": "concentric"}, "E_PARAM_TYPE"),
        ({"move": "other"}, "E_PARAM_RANGE"),
        ({"a": "base.top"}, "E_REF_SYNTAX"),
        ({"b": "base/base.bottom"}, "E_PARAM_CONFLICT"),
        ({"b": "lid/all"}, "E_PARAM_TYPE"),
        ({"a": "fixture:asm_hinge:lid_mm=3::base/base.top"}, "E_PARAM_CONFLICT"),
    ],
)
def test_invalid(changes, code):
    params = {"asm": "fixture:asm_hinge", "a": "base/base.top", "b": "lid/lid.bottom", "kind": "coincident"}
    result = envelope("asm.mate", **{**params, **changes})
    assert result["error"]["code"] == code, result
