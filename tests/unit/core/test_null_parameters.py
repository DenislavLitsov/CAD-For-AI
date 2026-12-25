"""null for a parameter means that it is not given (section 4.3): agents often write every optional parameter, the
unused ones as null. The call is then the same question as the one without these names, with the same defaults, the
same stored answer and the same errors."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import cad_for_ai as cad
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.execute import CallOptions, execute, set_session
from cad_for_ai.core.op import Metric, OpSpec, op
from cad_for_ai.core.registry import Registry, active, use_registry
from cad_for_ai.core.schema import coerce
from cad_for_ai.core.types import Length, PosLength, ProfileRef

R = {"n": Metric("count", "a count")}
# The built-in ops with parameters that exclude each other.
EXCLUSIVE = [
    "calc.beam", "calc.bolt", "calc.column", "calc.spring", "calc.thermal_expansion", "design.run", "fit.stackup",
    "gcode.read", "io.info", "io.read", "measure.mass", "measure.stability", "mesh.decimate", "mesh.pattern",
    "mesh.split", "model.script", "part.chamfer", "part.hole", "part.pattern",
]  # fmt: skip


def _all_written_out(spec: OpSpec, params: dict[str, Any]) -> dict[str, Any]:
    """`params` and every other optional parameter as null."""
    props = spec.params_schema["properties"]
    return {**{name: None for name in props if name not in spec.params_schema.get("required", ())}, **params}


def test_the_list_of_ops_is_complete() -> None:
    names = {name.split("@")[0] for name, entry in active().manifest().items() if entry.stability != "planned"}
    assert sorted(name for name in names if active().get(name).exclusive) == EXCLUSIVE


@pytest.mark.parametrize("name", EXCLUSIVE)
def test_unused_parameters_written_as_null(ws: Any, name: str) -> None:
    """The first example of every op with alternatives: the call that names them all, the unused ones as null, gives the
    answer of the plain call and shares its stored result."""
    spec = active().get(name)
    if spec.produces == "brep" and "brep" in spec.requires:
        pytest.importorskip("OCP")
    params = dict(spec.examples[0].params)
    written = _all_written_out(spec, params)
    assert sum(value is None for value in written.values()) >= 1
    plain = execute(name, params, CallOptions())
    env = execute(name, written, CallOptions())
    assert plain.ok and env.ok, (plain.error, env.error)
    assert env.data == plain.data or not spec.cacheable
    assert (env.id == plain.id and env.meta["cached"] is True) or not spec.cacheable


@pytest.fixture
def spec(tmp_path: Path) -> Iterator[OpSpec]:
    with use_registry(Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")) as reg:

        @op("calc.fakenull", version="1.0.0", returns=R, exclusive=[("material", "density")], produces="mesh")
        def fakenull(
            length_mm: Length,
            samples: int = 20,
            limit_mm: PosLength | None = None,
            material: ProfileRef | None = None,
            density: float | None = None,
            holes: str | None = "M4",
        ) -> dict:
            """An op with every sort of optional parameter.

            Args:
                length_mm: required.
                samples: takes no null.
                limit_mm: optional.
                material: one of two.
                density: the other one.
                holes: null means none.
            """
            return {"n": 1}

        yield reg.get("calc.fakenull")


def _typed(spec: OpSpec, **raw: Any) -> dict[str, Any]:
    return coerce(spec, raw, {"material": "material:petg", "limit_mm": 3})[0]


def test_each_sort_of_parameter(spec: OpSpec) -> None:
    """A default of the op and one of the configuration fill a null like a missing name; so does the text "null", which
    a command line passes. A parameter that takes null besides another default keeps it: there it is a choice."""
    plain = _typed(spec, length_mm=5)
    assert plain == {
        "length_mm": 5.0, "samples": 20, "limit_mm": 3.0, "material": "material:petg", "density": None, "holes": "M4",
    }  # fmt: skip
    nulls = {"samples": None, "limit_mm": None, "material": None, "density": None, "feature": None, "save_as": None}
    assert _typed(spec, length_mm=5, **nulls) == plain
    assert _typed(spec, length_mm=5, limit_mm="null", material="None", density="null") == plain
    assert _typed(spec, length_mm=5, holes=None) == {**plain, "holes": None}
    assert _typed(spec, length_mm=5, density=2.7, material=None)["material"] is None
    assert _typed(spec, length_mm=5, density=None, material="material:pla")["material"] == "material:pla"
    off = coerce(spec, {"length_mm": 5}, {"samples": None, "limit_mm": None, "material": None, "holes": None})[0]
    assert off == {**plain, "limit_mm": None, "material": None, "holes": None}  # a project can switch a default off


def test_what_is_still_refused(spec: OpSpec) -> None:
    """Two alternatives with a value, a required parameter that is null, and a null under an unknown name."""
    for raw, code, param in (
        ({"length_mm": 5, "density": 2.7, "material": "material:pla"}, "E_PARAM_CONFLICT", "density"),
        ({"length_mm": None}, "E_PARAM_MISSING", "length_mm"),
        ({"length_mm": 5, "lenght": None}, "E_PARAM_UNKNOWN", "lenght"),
    ):
        with pytest.raises(CadError) as err:
            _typed(spec, **raw)
        assert (err.value.code, err.value.param) == (code, param)


def test_the_configured_material_fills_a_null(ws: Any) -> None:
    """A 10 mm cube weighs 1.24 g in PLA, the shipped default, and 1.27 g in PETG. A null material takes the configured
    one, as a missing material does, and the stored answer follows the configuration."""
    for asked in ({}, {"material": None}, {"material": None, "density_g_cm3": None}):
        set_session(None, {})
        assert cad.call("measure.mass", model="fixture:cube", **asked).data["mass_g"] == pytest.approx(1.24)
        set_session(None, {"material": "material:petg"})
        assert cad.call("measure.mass", model="fixture:cube", **asked).data["mass_g"] == pytest.approx(1.27)


def _run(steps: dict[str, Any], **more: Any) -> Any:
    return cad.call("design.run", pipeline={"cadforai": 1, "name": "nulls", "steps": steps, **more})


def test_nulls_in_a_recipe(ws: Any) -> None:
    """A step may write its unused parameters as null, and so may a variable that nobody has set."""
    step = {"op": "measure.mass", "with": {"model": "fixture:cube", "material": "$vars.stuff", "density_g_cm3": None}}
    env = _run({"mass": step}, vars={"stuff": None}, outputs={"mass_g": "$mass.data.mass_g"})
    assert env.ok and env.data["outputs"]["mass_g"] == pytest.approx(1.24), (env.error, env.data)


def test_a_missing_result_is_no_default(ws: Any) -> None:
    """A step that has measured nothing hands on null. Where the next step needs a value, the recipe says so instead of
    going on with the default: a box has no concave radius, and mesh.offset would quietly use its own distance."""
    steps = {
        "bend": {"op": "measure.curvature", "with": {"target": "fixture:cube::all"}},
        "wall": {
            "op": "measure.thickness",
            "with": {"model": "fixture:cube", "limit_mm": "$bend.data.min_concave_radius_mm"},
        },
    }
    assert cad.call("measure.curvature", target="fixture:cube::all").data["min_concave_radius_mm"] is None
    assert "limit_mm" not in json.dumps(active().get("measure.thickness").params_schema.get("required", []))
    env = _run(steps)
    assert env.ok and env.verdict == "fail", (env.error, env.data)
    (failed,) = env.data["failed"]
    assert failed["step"] == "wall" and failed["error"] == "E_PARAM_TYPE" and failed["param"] == "limit_mm"
    assert "$bend.data.min_concave_radius_mm" in failed["msg"]
