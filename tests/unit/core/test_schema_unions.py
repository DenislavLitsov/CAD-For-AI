"""Schema generation and coercion for every union form of section 4.4 that section 8 uses (one test each), the
coercion order (exact matches, then JSON types, then str/Ref members), Dir3 | EntitySel reading "+x" as a direction
and "plate.end" as a selector, and the sig_line format of 4.4."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Any, Literal

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Metric, OpSpec, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.render import estimate_tokens
from cad_for_ai.core.schema import coerce, sig_line
from cad_for_ai.core.types import (
    Dir3,
    EntitySel,
    FileIn,
    FlatIn,
    Length,
    PlaneSpec,
    Point2,
    Point3,
    Pose,
    PosLength,
    ResultRef,
    SolidIn,
    Unit,
)

R = {"n": Metric("count", "a count")}


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry


def _run(spec: OpSpec, **raw: Any) -> dict[str, Any]:
    typed, _ = coerce(spec, raw, {})
    return typed


def _error(spec: OpSpec, **raw: Any) -> CadError:
    with pytest.raises(CadError) as info:
        coerce(spec, raw, {})
    return info.value


def _types(prop: dict[str, Any]) -> list[Any]:
    return [m.get("type", m.get("enum")) for m in prop["anyOf"]]


def test_optional(reg: Registry) -> None:
    @op("measure.u1", version="1.0.0", returns=R)
    def u1(voxel_mm: PosLength | None = None) -> dict:
        """X | None.

        Args:
            voxel_mm: grid size.
        """
        return {}

    spec = reg.get("measure.u1")
    prop = spec.params_schema["properties"]["voxel_mm"]
    assert _types(prop) == ["null", "number"]
    assert prop["anyOf"][1]["exclusiveMinimum"] == 0
    assert _run(spec) == {"voxel_mm": None}
    assert _run(spec, voxel_mm=None) == {"voxel_mm": None}
    assert _run(spec, voxel_mm="null") == {"voxel_mm": None}
    assert _run(spec, voxel_mm="1 cm") == {"voxel_mm": 10.0}
    assert _error(spec, voxel_mm=0).code == "E_PARAM_RANGE"


def test_x_or_list_of_x(reg: Registry) -> None:
    @op("measure.u2", version="1.0.0", returns=R)
    def u2(at_mm: Length | list[Length] = 0.0) -> dict:
        """X | list[X].

        Args:
            at_mm: one or several heights.
        """
        return {}

    spec = reg.get("measure.u2")
    assert _types(spec.params_schema["properties"]["at_mm"]) == ["number", "array"]
    assert _run(spec, at_mm=5) == {"at_mm": 5.0}
    assert _run(spec, at_mm=[1, "1 in"]) == {"at_mm": [1.0, 25.4]}
    assert _run(spec, at_mm="2 cm") == {"at_mm": 20.0}


def test_literal_or_list_of_str(reg: Registry) -> None:
    @op("check.u3", version="1.0.0", returns=R)
    def u3(rules: Literal["all", "basic"] | list[str] = "all") -> dict:
        """Literal | list[str].

        Args:
            rules: rule set or rule ids.
        """
        return {}

    spec = reg.get("check.u3")
    assert _types(spec.params_schema["properties"]["rules"]) == ["string", "array"]
    assert spec.params_schema["properties"]["rules"]["anyOf"][0]["enum"] == ["all", "basic"]
    assert _run(spec, rules="basic") == {"rules": "basic"}
    assert _run(spec, rules=["a", "b"]) == {"rules": ["a", "b"]}
    err = _error(spec, rules="bsic")
    assert err.code == "E_PARAM_RANGE"
    assert err.did_you_mean == ("basic",)


def test_literal_or_float(reg: Registry) -> None:
    @op("calc.u4", version="1.0.0", returns=R)
    def u4(gap_mm: Literal["auto"] | Length = "auto") -> dict:
        """Literal | float.

        Args:
            gap_mm: auto or a gap.
        """
        return {}

    spec = reg.get("calc.u4")
    assert _types(spec.params_schema["properties"]["gap_mm"]) == ["string", "number"]
    assert _run(spec, gap_mm="auto") == {"gap_mm": "auto"}
    assert _run(spec, gap_mm=0.4) == {"gap_mm": 0.4}
    assert _run(spec, gap_mm="0.5 mm") == {"gap_mm": 0.5}


def test_float_or_literal(reg: Registry) -> None:
    @op("calc.u5", version="1.0.0", returns=R)
    def u5(pull: float | Literal["auto"] = "auto") -> dict:
        """float | Literal: the Literal is still an exact match first.

        Args:
            pull: auto or a factor.
        """
        return {}

    spec = reg.get("calc.u5")
    assert _types(spec.params_schema["properties"]["pull"]) == ["string", "number"]  # coercion order
    assert _run(spec, pull="auto") == {"pull": "auto"}
    assert _run(spec, pull=2) == {"pull": 2.0}
    assert _error(spec, pull="often").code in ("E_PARAM_RANGE", "E_PARAM_TYPE")


def test_literal_or_table_of_str(reg: Registry) -> None:
    @op("check.u6", version="1.0.0", returns=R)
    def u6(pairs: Literal["all"] | list[list[str]] = "all") -> dict:
        """Literal | list[list[str]].

        Args:
            pairs: all, or pairs of names.
        """
        return {}

    spec = reg.get("check.u6")
    assert _run(spec, pairs="all") == {"pairs": "all"}
    assert _run(spec, pairs=[["a", "b"], ["c", "d"]]) == {"pairs": [["a", "b"], ["c", "d"]]}
    assert _error(spec, pairs=[["a", 1]]).code == "E_PARAM_TYPE"


def test_literal_or_result_ref(reg: Registry) -> None:
    @op("report.u7", version="1.0.0", returns=R)
    def u7(baseline: Literal["last", "none"] | ResultRef = "last") -> dict:
        """Literal | ResultRef.

        Args:
            baseline: last, none or a result.
        """
        return {}

    spec = reg.get("report.u7")
    prop = spec.params_schema["properties"]["baseline"]
    assert prop["anyOf"][1]["x-ref"]["kinds"] == ["result"]
    assert _run(spec, baseline="none") == {"baseline": "none"}
    assert _run(spec, baseline="r:91ab03c4") == {"baseline": "r:91ab03c4"}
    assert _error(spec, baseline="r:xyz").code == "E_REF_SYNTAX"


def test_expression_or_table_with_unit(reg: Registry) -> None:
    @op("fit.u8", version="1.0.0", returns=R)
    def u8(limit_mm: Annotated[str | list[list[float]], Unit("mm")] = "0.2") -> dict:
        """str | list[list[float]] with a Unit.

        Args:
            limit_mm: an expression or a table of mm values.
        """
        return {}

    spec = reg.get("fit.u8")
    prop = spec.params_schema["properties"]["limit_mm"]
    assert prop["x-unit"] == "mm"
    assert _types(prop) == ["array", "string"]
    assert _run(spec, limit_mm="0.1 + 0.01 * h") == {"limit_mm": "0.1 + 0.01 * h"}
    typed, notes = coerce(spec, {"limit_mm": [[1, "0.1 in"], [2, 3]]}, {})
    assert typed == {"limit_mm": [[1.0, 2.54], [2.0, 3.0]]}
    assert notes == ["limit_mm[0][1]: 0.1 in -> 2.54"]


def test_ref_or_ref_merges_kinds(reg: Registry) -> None:
    @op("measure.u9", version="1.0.0", returns=R)
    def u9(a: FlatIn | SolidIn) -> dict:
        """Ref | Ref.

        Args:
            a: a flat, sketch or solid.
        """
        return {}

    spec = reg.get("measure.u9")
    prop = spec.params_schema["properties"]["a"]
    assert prop["x-ref"] == {"kinds": ["flat", "sketch", "brep", "mesh"], "entity": False, "many": True}
    assert _run(spec, a="bracket@v3") == {"a": "bracket@v3"}
    assert _error(spec, a="Bracket").code == "E_REF_SYNTAX"


def test_dir3_or_entity_selector(reg: Registry) -> None:
    @op("check.u10", version="1.0.0", returns=R)
    def u10(model: SolidIn, pull: Dir3 | EntitySel = "+z") -> dict:
        """Dir3 | EntitySel.

        Args:
            model: the model.
            pull: a direction or a face whose normal is used.
        """
        return {}

    spec = reg.get("check.u10")
    prop = spec.params_schema["properties"]["pull"]
    assert prop["anyOf"][0]["enum"] == ["+x", "-x", "+y", "-y", "+z", "-z"]
    assert prop["anyOf"][1]["type"] == "array"
    assert prop["anyOf"][2]["x-ref"]["entity"] is True
    assert _run(spec, model="m", pull="+x")["pull"] == (1.0, 0.0, 0.0)
    assert _run(spec, model="m", pull="-z")["pull"] == (0.0, 0.0, -1.0)
    assert _run(spec, model="m", pull="plate.end")["pull"] == "plate.end"
    assert _run(spec, model="m", pull="faces(type=plane, normal=+z)")["pull"] == "faces(type=plane, normal=+z)"
    assert _run(spec, model="m", pull=[0, 3, 4])["pull"] == pytest.approx((0.0, 0.6, 0.8))
    assert _error(spec, model="m", pull=[0, 0, 0]).code == "E_PARAM_RANGE"
    assert _error(spec, model="m", pull="plate.end[").code == "E_REF_SYNTAX"


def test_file_or_none_with_exclusive_str(reg: Registry) -> None:
    @op("gcode.u11", version="1.0.0", returns=R, exclusive=[("gcode", "text")])
    def u11(gcode: FileIn | None = None, text: str | None = None) -> dict:
        """FileIn | None with an exclusive str.

        Args:
            gcode: a G-code file.
            text: G-code text.
        """
        return {}

    spec = reg.get("gcode.u11")
    assert _types(spec.params_schema["properties"]["gcode"]) == ["null", "string"]
    assert _run(spec, gcode="parts/a.gcode") == {"gcode": "parts/a.gcode", "text": None}
    assert _run(spec, text="G1 X1") == {"gcode": None, "text": "G1 X1"}
    assert _error(spec, gcode="a.gcode", text="G1").code == "E_PARAM_CONFLICT"


def test_list_of_point2_or_point3(reg: Registry) -> None:
    @op("sketch.u12", version="1.0.0", returns=R)
    def u12(points_mm: list[Point2 | Point3]) -> dict:
        """list[Point2 | Point3].

        Args:
            points_mm: outline points.
        """
        return {}

    spec = reg.get("sketch.u12")
    items = spec.params_schema["properties"]["points_mm"]["items"]
    assert [len(m["prefixItems"]) for m in items["anyOf"]] == [2, 3]
    typed = _run(spec, points_mm=[[0, 0], [1, 2, 3], ["1 in", 0]])
    assert typed == {"points_mm": [(0.0, 0.0), (1.0, 2.0, 3.0), (25.4, 0.0)]}
    assert _error(spec, points_mm=[[1, 2, 3, 4]]).code == "E_PARAM_TYPE"


def test_pose_dict_of_float_or_str(reg: Registry) -> None:
    @op("asm.u13", version="1.0.0", returns=R)
    def u13(pose: Pose | None = None) -> dict:
        """dict[str, float | str].

        Args:
            pose: joint values.
        """
        return {}

    spec = reg.get("asm.u13")
    prop = spec.params_schema["properties"]["pose"]
    assert prop["anyOf"][1]["additionalProperties"]["anyOf"] == [{"type": "number"}, {"type": "string"}]
    assert _run(spec, pose={"hinge1": 30, "slide": "5mm"}) == {"pose": {"hinge1": 30.0, "slide": "5mm"}}


def test_bare_dict_and_bare_list(reg: Registry) -> None:
    @op("design.u14", version="1.0.0", returns=R)
    def u14(spec_: dict | None = None, items: list | None = None) -> dict:
        """bare dict and bare list.

        Args:
            spec_: free object.
            items: untyped list.
        """
        return {}

    spec = reg.get("design.u14")
    props = spec.params_schema["properties"]
    assert props["spec_"]["anyOf"][1] == {"type": "object"}
    assert props["items"]["anyOf"][1] == {"type": "array"}
    assert _run(spec, spec_={"a": [1, {"b": 2}]}, items=[1, "x", None]) == {
        "spec_": {"a": [1, {"b": 2}]},
        "items": [1, "x", None],
    }
    assert _error(spec, items="x").code == "E_PARAM_TYPE"


def test_every_problem_is_reported_at_once(reg: Registry) -> None:
    @op("measure.u15", version="1.0.0", returns=R)
    def u15(model: SolidIn, limit_mm: PosLength = 1.0, method: Literal["ray", "sphere"] = "ray") -> dict:
        """Several problems at once.

        Args:
            model: the model.
            limit_mm: limit.
            method: method.
        """
        return {}

    spec = reg.get("measure.u15")
    err = _error(spec, limit_mm="30deg", method="rays", min_wall=0.8)
    assert err.code == "E_PARAM_UNKNOWN"
    parts = err.msg.split("; ")
    assert len(parts) == 4  # unknown param, missing model, unit dimension, enum value
    assert any("min_wall" in p for p in parts)
    assert any("missing required param 'model'" in p for p in parts)
    assert any("limit_mm" in p and "angle" in p for p in parts)
    assert any("method" in p for p in parts)
    assert err.retry == {"method": "ray"}


def test_unknown_param_retry_patch(reg: Registry) -> None:
    @op("check.u16", version="1.0.0", returns=R)
    def u16(min_wall_mm: PosLength = 0.8) -> dict:
        """Unknown param with an unambiguous correction.

        Args:
            min_wall_mm: thinnest wall.
        """
        return {}

    err = _error(reg.get("check.u16"), min_wall=0.8)
    assert err.code == "E_PARAM_UNKNOWN"
    assert err.msg == "unknown param 'min_wall'"
    assert err.fix == "rename to min_wall_mm"
    assert err.param == "min_wall"
    assert err.retry == {"min_wall_mm": 0.8}
    assert err.did_you_mean == ("min_wall_mm",)


def test_sig_line_format(reg: Registry) -> None:
    @op(
        "measure.thickfake",
        version="1.0.0",
        returns={
            "min_mm": Metric("mm", "min", priority=0),
            "p05_mm": Metric("mm", "p05", priority=0),
            "max_mm": Metric("mm", "max"),
        },
        stability="beta",
    )
    def thick(
        model: SolidIn,
        of: Literal["material", "gap"] = "material",
        method: Literal["ray", "sphere", "layer"] = "ray",
        limit_mm: PosLength = 0.8,
        region: EntitySel | None = None,
        voxel_mm: PosLength | None = None,
        top_k: int = 5,
    ) -> dict:
        """Thickness.

        Args:
            model: the model.
            of: material or gap.
            method: method.
            limit_mm: limit.
            region: region.
            voxel_mm: voxel.
            top_k: top.
        """
        return {}

    # The full line is 143 characters, 41 tokens: section 9 allows 40 (140 characters), so the last parameter
    # becomes "..." (core issues impl-plugins/CI-2, fix-pipeline/FP-4, fix-mesh/sig-line-budget).
    line = sig_line(reg.get("measure.thickfake"))
    assert line == (
        "measure.thickfake(model, of=material|gap, method=ray|sphere|layer, limit_mm=0.8, region=None, "
        "voxel_mm=None, ...) -> min_mm p05_mm [beta]"
    )
    assert estimate_tokens(line) <= 40


def test_plane_spec_on_an_op_without_a_model_parameter(reg: Registry) -> None:
    """Regression (review F02): the 8.3 shape sketch.rect(w_mm, h_mm, center_mm, plane: PlaneSpec = "xy") accepts
    every PlaneSpec form of 4.2 as a plane selector."""
    from cad_for_ai.core.refs import parse_entity_value

    @op("sketch.fakerect", version="1.0.0", returns={"area_mm2": Metric("mm2", "area")})
    def rect(w_mm: PosLength, h_mm: PosLength, center_mm: Point2 = (0, 0), plane: PlaneSpec = "xy") -> dict:
        """A rectangle on a sketch plane.

        Args:
            w_mm: width.
            h_mm: height.
            center_mm: centre.
            plane: sketch plane.
        """
        return {"area_mm2": w_mm * h_mm}

    spec = reg.get("sketch.fakerect")
    for plane in ("xy", "yz", "xz", "plane:z=5", "plane(plate.end)", "bracket::plane(plate.end)"):
        assert _run(spec, w_mm=10, h_mm=5, plane=plane)["plane"] == plane
        parsed = parse_entity_value(plane, has_model=False, kinds=("plane",))
        assert parsed.selector.terms[0].kind == "plane"
        assert (parsed.model is None) == ("::" not in plane)
    assert _run(spec, w_mm=10, h_mm=5)["plane"] == "xy"
    assert _error(spec, w_mm=10, h_mm=5, plane="plane:w=5").code == "E_REF_SYNTAX"


def test_nested_objects_with_unit_fields(reg: Registry) -> None:
    """Regression (review F10): frozen dataclasses and TypedDicts (4.4 nested objects) whose fields carry units are
    checked field by field (spec.d_mm), not as if the parameter itself were Unit-annotated; quantity strings in
    fields convert (0.25 in = 6.35 mm)."""
    import dataclasses
    from typing import TypedDict

    from cad_for_ai.core.op import OpSpecError

    @dataclasses.dataclass(frozen=True)
    class Hole:
        d_mm: Length = 5.0
        depth_mm: Length = 10.0

    class Slot(TypedDict, total=False):
        width_mm: Length
        label: str

    def holes(spec: Hole | None = None, slot: Slot | None = None) -> dict:
        """Nested objects with dimensional fields.

        Args:
            spec: the hole.
            slot: the slot.
        """
        return {}

    holes.__annotations__ = {"spec": Hole | None, "slot": Slot | None, "return": dict}
    op("calc.fakeholes", version="1.0.0", returns=R)(holes)
    spec = reg.get("calc.fakeholes")
    typed, notes = coerce(spec, {"spec": {"d_mm": "0.25 in"}, "slot": {"width_mm": 3, "label": "a"}}, {})
    assert typed["spec"] == Hole(d_mm=pytest.approx(6.35), depth_mm=10.0)
    assert typed["slot"] == {"width_mm": 3.0, "label": "a"}
    assert notes == ["spec.d_mm: 0.25 in -> 6.35"]

    @dataclasses.dataclass(frozen=True)
    class Bad:
        depth: Length = 1.0  # a Unit field without its suffix

    def bad(spec: Bad | None = None) -> dict:
        """A nested object breaking the suffix rule.

        Args:
            spec: the object.
        """
        return {}

    bad.__annotations__ = {"spec": Bad | None, "return": dict}
    with pytest.raises(OpSpecError) as info:
        op("calc.fakebadnested", version="1.0.0", returns=R)(bad)
    assert info.value.problems == ("spec.depth: annotated Unit('mm') but the name does not end in _mm",)


def test_enum_errors_list_the_values_once(reg: Registry) -> None:
    """Section 9: error envelopes <= 120 tokens; the allowed values appear once (in allowed), not in msg and fix."""
    from cad_for_ai.core.render import estimate_tokens

    values = ("as_is", "auto", "flat_largest", "min_support", "min_height", "max_strength")

    @op("check.fakeorient", version="1.0.0", returns=R)
    def orient(
        model: SolidIn,
        orientation: Literal["as_is", "auto", "flat_largest", "min_support", "min_height", "max_strength"] = "as_is",
    ) -> dict:
        """Orientation choice.

        Args:
            model: the part.
            orientation: how to orient.
        """
        return {}

    err = _error(reg.get("check.fakeorient"), model="fixture:cube", orientation="automatic")
    assert err.code == "E_PARAM_RANGE" and err.param == "orientation"
    assert err.msg == "orientation: 'automatic' is not an allowed value"
    assert err.fix == "use auto" and err.retry == {"orientation": "auto"}
    assert tuple(err.allowed) == values
    text = (
        '{"ok":false,"op":"check.fakeorient@1.0.0","id":"r:0123abcd","error":'
        + __import__("json").dumps(err.to_dict(), separators=(",", ":"))
        + ',"meta":{"v":1}}'
    )
    assert estimate_tokens(text) <= 120


def test_step_options_are_not_call_options(reg: Registry) -> None:
    """Regression (review F19): repeat and retries are reserved (4.3) as pipeline step options (5.2)."""

    @op("calc.fakeplain", version="1.0.0", returns=R)
    def plain() -> dict:
        """No parameters.

        Args:
        """
        return {}

    spec = reg.get("calc.fakeplain")
    for key in ("repeat", "retries"):
        err = _error(spec, **{key: 2})
        assert err.code == "E_PARAM_UNKNOWN" and "pipeline step" in err.msg and "call option" not in err.fix
    assert "call option" in _error(spec, crosscheck=True).fix
