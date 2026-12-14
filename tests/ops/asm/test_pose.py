"""Analytic checks of assembly placement, reposing and optional mesh union."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.kernel.asm import AsmModel, Coupling, Joint, PartRef
from cad_for_ai.testing import call, envelope, fixture_model


def test_hinge_pose() -> None:
    """A quarter turn about -y through (-20, 0, 10) puts the far edge at (-20, y, 50)."""
    env = envelope("asm.pose", asm="fixture:asm_hinge", pose={"hinge": "90deg"})
    assert env["ok"], env
    assert env["data"]["transforms"] == {
        "cols": ["part", "translation_mm", "rotation_deg"],
        "rows": [["base", [0, 0, 0], [0, 0, 0]], ["lid", [-20, 0, 30], [0, -90, 0]]],
    }
    # Reopen the saved model without setting any joints, then close it again with an absolute angle.
    opened = call("asm.pose", asm=env["models"]["out"], pose={}).models["out"]
    assert isinstance(opened, AsmModel)
    assert opened.joints[0].home == 90 and opened.parts["lid"].material == "material:petg"
    assert opened.pose({})["lid"] @ [20, 0, 0, 1] == pytest.approx([-20, 0, 50, 1])
    assert opened.part_model("lid").volume_mm3() == pytest.approx(6400)
    closed = call("asm.pose", asm=opened, pose={"hinge": 0}).models["out"]
    assert closed.pose({})["lid"] @ [20, 0, 0, 1] == pytest.approx([20, 0, 10, 1])


def test_repose_coupled_tree() -> None:
    """A rotating arm carries a slide and a geared wrist. Their axes and origins move with their parents."""
    from scipy.spatial.transform import Rotation

    cube, _ = fixture_model("cube")
    models = dict.fromkeys(("base", "arm", "slider", "tip"), cube)
    assembly = AsmModel(
        parts={name: PartRef(cube.version_hash(), name) for name in models},
        joints=(
            Joint("turn", "revolute", "base", "arm", (0, 0, 0)),
            Joint("slide", "prismatic", "arm", "slider", (5, 0, 0), (1, 0, 0)),
            Joint("spin", "revolute", "slider", "tip", (7, 0, 0), (0, 1, 0)),
        ),
        couplings=(Coupling("turn", "spin", -0.5),),
        tags={"end": "tip/all"},
    ).with_parts(models)
    result = call("asm.pose", asm=assembly, pose={"turn": 90, "slide": "1cm"})
    posed = result.models["out"]
    assert [j.home for j in posed.joints] == [90, 10, -45]
    assert posed.joints[1].axis == pytest.approx([0, 1, 0])
    assert posed.joints[2].axis == pytest.approx([-1, 0, 0])
    assert posed.joints[2].origin_mm == pytest.approx([0, 17, 0])
    assert posed.tags == {"end": "tip/all"}
    for name, translation, angles in result.data["transforms"]["rows"]:
        matrix = np.eye(4)
        matrix[:3, :3] = Rotation.from_euler("xyz", angles, degrees=True).as_matrix()
        matrix[:3, 3] = translation
        assert matrix == pytest.approx(posed.placements[name], abs=1e-10)
    for q in ({"turn": 0, "slide": 0}, {"turn": -35, "slide": -1}):
        for name, matrix in assembly.pose(q).items():
            assert posed.pose(q)[name] == pytest.approx(matrix, abs=1e-10)
    assert assembly.joints[1].home == 0
    assert envelope("asm.pose", asm=posed, pose={"spin": 1})["error"]["code"] == "E_PARAM_CONFLICT"


def test_merge_overlapping_parts() -> None:
    """Two 10 mm cubes with a 4 mm offset have a union of 14 x 10 x 10 mm."""
    cube, _ = fixture_model("cube")
    assembly = AsmModel(
        parts={name: PartRef(cube.version_hash(), name) for name in ("a", "b")},
        joints=(Joint("slide", "prismatic", "a", "b", (0, 0, 0), (1, 0, 0)),),
    ).with_parts({"a": cube, "b": cube})
    result = call("asm.pose", asm=assembly, pose={"slide": "4mm"}, merge=True)
    mesh = result.models["out"]
    assert mesh.kind == "mesh" and mesh.bodies() == 1
    assert mesh.volume_mm3() == pytest.approx(1400)
    assert result.method == "exact_mesh"
    assert result.data["transforms"]["rows"][1][1] == pytest.approx([4, 0, 0])


@pytest.mark.brep
def test_merge_single_brep_preserves_tessellation() -> None:
    cube, _ = fixture_model("cube", kernel="brep")
    assembly = AsmModel(parts={"a": PartRef(cube.version_hash(), "a")}).with_parts({"a": cube})
    result = call("asm.pose", asm=assembly, pose={}, merge=True)
    mesh = result.models["out"]
    assert result.method == "tess" and mesh.kind == "mesh"
    assert mesh.volume_mm3() == pytest.approx(1000)
    assert mesh.provenance.tess["tol_mm"] == result.accuracy["abs_mm"] == 0.01
    env = envelope("asm.pose", asm=assembly, pose={}, merge=True)
    assert any(w["code"] == "W_AUTO_TESSELLATED" for w in env["warn"])


@pytest.mark.parametrize(
    ("pose", "code"),
    [({"hinge": "1mm"}, "E_UNIT_DIMENSION"), ({"hinge": 111}, "E_PARAM_RANGE"), ({"pin": 5}, "E_PARAM_UNKNOWN")],
)
def test_pose_errors(pose: dict, code: str) -> None:
    env = envelope("asm.pose", asm="fixture:asm_hinge", pose=pose)
    assert not env["ok"] and env["error"]["code"] == code
