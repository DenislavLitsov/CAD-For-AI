"""asm.bom composes with measure.mass on each pinned part."""

from __future__ import annotations

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.execute import set_session
from cad_for_ai.core.result import Result
from cad_for_ai.kernel.asm import AsmModel, PartRef
from cad_for_ai.testing import call, fixture_model, stub_op


def test_hinge_bom() -> None:
    """The base is 16 cm3 of PLA and the lid 6.4 cm3 of PETG. Both are attached fixture parts."""
    volumes = {"material:pla": 16, "material:petg": 6.4}
    densities = {"material:pla": 1.24, "material:petg": 1.27}

    def weigh(material: str, **kwargs: object) -> Result:
        return Result(
            data={"mass_g": volumes[material] * densities[material]},
            method="exact_mesh",
            accuracy={"rel": 1e-9},
        )

    with stub_op("measure.mass", fn=weigh) as calls:
        result = call("asm.bom", asm="fixture:asm_hinge")
    assert [c["material"] for c in calls] == ["material:pla", "material:petg"]
    assert result.data["rows"] == {
        "cols": ["part", "qty", "kind", "mass_g", "material", "spec"],
        "rows": [
            ["base", 1, "mesh", pytest.approx(19.84), "material:pla", None],
            ["lid", 1, "mesh", pytest.approx(8.128), "material:petg", None],
        ],
    }
    assert result.data["total_mass_g"] == pytest.approx(27.968)
    assert result.method == "exact_mesh" and result.accuracy == {"rel": 1e-9}


def test_material_fallback_and_duplicate_instances() -> None:
    """Two copies of the same model use different densities. Only the unassigned one uses the fallback: the configured
    material, also when the call names it as null. Without a configured one the part cannot be weighed."""
    cube, _ = fixture_model("cube")
    cube = cube.evolve(meta={"spec": "block-10"})
    ref = cube.version_hash()
    assembly = AsmModel(
        parts={"right": PartRef(ref, "block"), "left": PartRef(ref, "block", "material:pla")},
    ).with_parts({"left": cube, "right": cube})
    with stub_op("measure.mass", fn=lambda **p: {"mass_g": 1.24 if p["material"] == "material:pla" else 1.27}):
        set_session(None, {"material": None})
        with pytest.raises(CadError) as err:
            call("asm.bom", asm=assembly)
        assert err.value.code == "E_PARAM_MISSING" and "right" in err.value.msg
        set_session(None, {})
        for asked in ({}, {"material": None}):
            default = call("asm.bom", asm=assembly, **asked)
            assert default.data["total_mass_g"] == pytest.approx(2.48)
            assert "1 using material:pla" in default.summary
        result = call("asm.bom", asm=assembly, material="material:petg")
    assert result.data["rows"]["rows"] == [
        ["left", 1, "mesh", 1.24, "material:pla", "block-10"],
        ["right", 1, "mesh", 1.27, "material:petg", "block-10"],
    ]
    assert result.data["total_mass_g"] == pytest.approx(2.51)
