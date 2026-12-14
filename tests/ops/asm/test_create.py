"""Assembly construction through the registry and workspace."""

import math

import pytest

from cad_for_ai import call as run
from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.model import Intent
from cad_for_ai.testing import call, fixture_model


def test_coupled_gear_and_rack() -> None:
    gear = {"name": "input", "kind": "revolute", "parent": "case", "child": "a", "range_deg": [0, "360 deg"]}
    output = dict(gear, name="output", child="b", range_deg=[-720, 0])
    slide = {"name": "slide", "kind": "prismatic", "parent": "case", "child": "rack", "axis": "+x"}
    result = call(
        "asm.create",
        parts=dict.fromkeys(["case", "a", "b", "rack"], "fixture:cube"),
        joints=[gear, output, slide],
        couplings=[
            {"driver": "input", "driven": "output", "ratio": -2},
            {"driver": "input", "driven": "slide", "ratio": math.pi * 40 / 360},
        ],
    )
    assert result.data == {"parts": 4, "joints": 3, "dof": 1}
    model = result.models["out"]
    assert model.joint_values({"input": "30deg"})["output"] == pytest.approx(-60)
    assert model.pose({"input": 360})["rack"][0, 3] == pytest.approx(125.664, abs=0.001)
    with pytest.raises(CadError) as err:
        model.pose({"slide": 0})
    assert err.value.code == "E_PARAM_CONFLICT"


def test_saved_instances(ws) -> None:
    cube, _ = fixture_model("cube")
    tagged = cube.evolve(tags={"cap": "cube.top"}, intents=(Intent("wall", "min_wall", ("cap",), {"min_mm": 1.0}),))
    result = run("asm.create", parts={"lid": tagged, "body": tagged}, materials={"lid": "material:pla"})
    assert result.ok, result.error
    asm = ws.load(result.models["out"])
    assert asm.part_model("lid").version_hash() == tagged.version_hash()
    assert asm.parts["lid"].material == "material:pla"
    assert asm.tags == {"cap": "body/cube.top", "cap_2": "lid/cube.top"}
    assert [i.targets for i in asm.intents] == [("body/cap",), ("lid/cap",)]


def test_derived_and_home_limits() -> None:
    first = {"name": "a", "kind": "prismatic", "parent": "base", "child": "a"}
    second = dict(first, name="b", child="b", range_mm=[0, 2])
    parts = dict.fromkeys(["base", "a", "b"], "fixture:cube")
    coupling = {"driver": "a", "driven": "b", "ratio": 2, "offset": "1mm"}
    asm = call("asm.create", parts=parts, joints=[first, second], couplings=[coupling]).models["out"]
    assert asm.joint_values({"a": 0.5})["b"] == 2
    for pose, code in (({"a": 1}, "E_PARAM_RANGE"), ({"a": "30deg"}, "E_UNIT_DIMENSION")):
        with pytest.raises(CadError) as err:
            asm.pose(pose)
        assert err.value.code == code
    with pytest.raises(CadError) as err:
        call("asm.create", parts=parts, joints=[dict(second, home_mm=3)])
    assert err.value.code == "E_PARAM_RANGE"


@pytest.mark.parametrize(
    "params",
    [
        {"parts": {}},
        {"joints": [{"name": "bad"}]},
        {"joints": [{"name": "j", "parent": "a", "child": "a"}]},
        {"joints": [{"name": "j", "parent": "a", "child": "b", "axis": [0, 0]}]},
        {"joints": [{"name": "j", "parent": "a", "child": "b", "kind": "revolute", "home_mm": 1}]},
        {"couplings": [{"driver": "missing", "driven": "other", "ratio": 3}]},
        {"materials": {"extra": "material:pla"}},
        {"placements": {"a": [[0, 0, 0, 1]] * 4}},
    ],
)
def test_bad_definition(params: dict) -> None:
    params.setdefault("parts", dict.fromkeys(("a", "b"), "fixture:cube"))
    with pytest.raises(CadError) as err:
        call("asm.create", **params)
    assert err.value.code.startswith(("E_MODEL_", "E_PARAM_"))
