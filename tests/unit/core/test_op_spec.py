"""@op registration rules (sections 4.3 and 8.1 "Registry and schema"): a fake op registers and its generated schema
validates its example; every rule violation raises OpSpecError when the op is declared. Fake ops live in a temporary
registry, so the real registry is never touched."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Literal

import pytest

from cad_for_ai.core.op import Case, Metric, OpSpecError, acceptance, interface, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.types import Length, PosLength, ResultRef, SolidIn

RETURNS = {"min_mm": Metric("mm", "thinnest wall", priority=0), "spots": Metric("count", "thin places")}


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry


def _problems(excinfo: pytest.ExceptionInfo[OpSpecError]) -> str:
    return " | ".join(excinfo.value.problems)


def test_implementation_replays_relative_cases_with_absolute_bands(reg: Registry) -> None:
    case = Case({"x": 4}, {"min_mm": (-2, 0.01), "spots": (0, 0.001)}, "two below datum, no spots")

    @op("x.mine.promoted", version="1.0.0", returns=RETURNS, acceptance=(case,))
    def promoted(x: int) -> dict:
        """Check the datum.

        Args:
            x: input.
        """
        return {"min_mm": x - 6, "spots": 0}

    assert acceptance("x.mine.promoted") == (case,)
    (example,) = reg.get("x.mine.promoted").examples
    assert example.params == case.params and example.note == case.derivation
    assert example.expect == {"min_mm": (-2, 0.02), "spots": (0, 0.001)}


@pytest.mark.parametrize(
    "mapping",
    [1, ["source"], {"source": 0}, {"source": True}, {"source": 2}, {"label": 1}, {"nonexistent": 1}],
)
def test_result_bindings_need_existing_result_parameters_and_real_steps(reg: Registry, mapping: object) -> None:
    example = {
        "params": {"source": "r:1a2b3c4d", "label": "example"},
        "setup": [{"op": "measure.summary", "params": {"model": "fixture:cube"}}],
        "result_from": mapping,
    }
    with pytest.raises(OpSpecError, match="result_from"):

        @op("measure.bound", version="1.0.0", returns=RETURNS, examples=[example])
        def invalid(source: ResultRef, label: str) -> dict:
            """Read the selected result.

            Args:
                source: stored result.
                label: text to show.
            """
            return {}


@pytest.mark.parametrize(
    "setup",
    ["model.tag", [{}], [{"op": "not a name", "params": {}}], [{"op": "model.tag", "params": []}]],
)
def test_example_setup_requires_ordered_operation_calls(reg: Registry, setup: object) -> None:
    with pytest.raises(OpSpecError, match="setup"):

        @op("measure.setup", version="1.0.0", returns=RETURNS, examples=[{"params": {}, "setup": setup}])
        def invalid() -> dict:
            """An invalid example must fail before any code runs."""
            raise AssertionError


def test_fake_op_registers_and_its_schema_validates_its_example(reg: Registry) -> None:
    jsonschema = pytest.importorskip("jsonschema")

    @op(
        "measure.fakewall",
        version="1.2.0",
        returns=RETURNS,
        examples=[{"model": "fixture:tube", "limit_mm": 2.5}],
        keywords=("wall", "thickness"),
    )
    def fakewall(
        model: SolidIn, of: Literal["material", "gap"] = "material", limit_mm: PosLength = 0.8, top_k: int = 5
    ) -> dict:
        """Measure local wall thickness.

        Args:
            model: solid to measure.
            of: material or gap.
            limit_mm: walls thinner than this are reported.
            top_k: number of places listed.
        """
        return {"min_mm": 2.0, "spots": 0}

    spec = reg.get("measure.fakewall")
    assert spec.name == "measure.fakewall"
    assert spec.origin == "local"
    assert spec.domain == "Measurement"
    assert spec.summary == "Measure local wall thickness."
    schema = dict(spec.params_schema)
    jsonschema.Draft202012Validator.check_schema(schema)
    validator = jsonschema.Draft202012Validator(schema)
    for example in spec.examples:
        assert list(validator.iter_errors(dict(example.params))) == []
    assert list(validator.iter_errors({"model": "x.stl", "limit_mm": -1})) != []  # exclusiveMinimum 0
    assert schema["properties"]["limit_mm"]["x-unit"] == "mm"
    assert schema["properties"]["limit_mm"]["exclusiveMinimum"] == 0
    assert schema["properties"]["of"]["enum"] == ["material", "gap"]
    assert schema["properties"]["model"]["x-ref"] == {"kinds": ["brep", "mesh"], "entity": False, "many": True}
    assert schema["required"] == ["model"]
    assert schema["additionalProperties"] is False
    assert fakewall(model="m") == {"min_mm": 2.0, "spots": 0}  # returned unchanged


def test_producing_ops_get_feature_and_save_as(reg: Registry) -> None:
    @op("mesh.fakebox", version="1.0.0", returns={"volume_mm3": Metric("mm3", "volume")}, produces="mesh")
    def fakebox(size_mm: PosLength = 10.0) -> dict:
        """A box.

        Args:
            size_mm: edge length.
        """
        return {"volume_mm3": size_mm**3}

    props = reg.get("mesh.fakebox").params_schema["properties"]
    assert set(props) == {"size_mm", "feature", "save_as"}


def test_missing_unit_suffix_annotation(reg: Registry) -> None:
    with pytest.raises(OpSpecError) as info:

        @op("measure.bad1", version="1.0.0", returns=RETURNS)
        def bad(limit_mm: float = 1.0) -> dict:
            """Bad.

            Args:
                limit_mm: a length without its Unit.
            """
            return {}

    assert "_mm but the annotation has no Unit('mm')" in _problems(info)


def test_unit_annotated_name_without_its_suffix(reg: Registry) -> None:
    with pytest.raises(OpSpecError) as info:

        @op("measure.bad2", version="1.0.0", returns=RETURNS)
        def bad(limit: Length = 1.0) -> dict:
            """Bad.

            Args:
                limit: a length whose name lacks _mm.
            """
            return {}

    assert "annotated Unit('mm') but the name does not end in _mm" in _problems(info)


def test_star_args(reg: Registry) -> None:
    with pytest.raises(OpSpecError) as info:

        @op("measure.bad3", version="1.0.0", returns=RETURNS)
        def bad(model: SolidIn, *rest: str) -> dict:
            """Bad.

            Args:
                model: the model.
                rest: more.
            """
            return {}

    assert "*rest: ops take no *args" in _problems(info)


def test_undocumented_param(reg: Registry) -> None:
    with pytest.raises(OpSpecError) as info:

        @op("measure.bad4", version="1.0.0", returns=RETURNS)
        def bad(model: SolidIn, top_k: int = 5) -> dict:
            """Bad.

            Args:
                model: the model.
            """
            return {}

    assert "top_k: not documented" in _problems(info)


def test_reserved_name(reg: Registry) -> None:
    with pytest.raises(OpSpecError) as info:

        @op("measure.bad5", version="1.0.0", returns=RETURNS)
        def bad(model: SolidIn, timeout_s: int = 5) -> dict:
            """Bad.

            Args:
                model: the model.
                timeout_s: reserved.
            """
            return {}

    assert "timeout_s: reserved parameter name" in _problems(info)


def test_none_default_without_optional(reg: Registry) -> None:
    with pytest.raises(OpSpecError) as info:

        @op("measure.bad6", version="1.0.0", returns=RETURNS)
        def bad(model: SolidIn, x: float = None) -> dict:  # type: ignore[assignment]  # noqa: RUF013
            """Bad.

            Args:
                model: the model.
                x: a float defaulting to None without "| None".
            """
            return {}

    assert "x: a default of None needs '| None'" in _problems(info)


def test_exclusive_name_that_is_not_a_parameter(reg: Registry) -> None:
    with pytest.raises(OpSpecError) as info:

        @op("measure.bad7", version="1.0.0", returns=RETURNS, exclusive=[("model", "density_g_cm3")])
        def bad(model: SolidIn) -> dict:
            """Bad.

            Args:
                model: the model.
            """
            return {}

    assert "exclusive: 'density_g_cm3' is not a parameter" in _problems(info)


@pytest.mark.parametrize(
    ("kwargs", "fragment"),
    [
        ({"name": "Measure.x"}, "must match"),
        ({"name": "measure.class"}, "Python keyword"),
        ({"name": "a.b.c"}, "x.<plugin>.<op>"),
        ({"version": "1.0"}, "semver"),
        ({"stability": "stable"}, "validated_by"),
        ({"accepts": ("hologram",)}, "not a registered model kind"),
        ({"returns": {"min_mm": Metric("deg", "wrong unit")}}, "ends in _mm but declares unit 'deg'"),
        ({"returns": {"minimum": Metric("mm", "no suffix")}}, "no _mm suffix"),
        ({"requires": ("brep!",)}, "not a requirement name"),
        ({"domain": "Astrology"}, "not a taxonomy domain"),
        ({"errors": ("NOT_A_CODE",)}, "not an E_*/W_* code"),
    ],
)
def test_other_rules(reg: Registry, kwargs: dict, fragment: str) -> None:
    base = {"name": "measure.okname", "version": "1.0.0", "returns": RETURNS}
    base.update(kwargs)
    name = base.pop("name")
    with pytest.raises(OpSpecError) as info:

        @op(name, **base)
        def fine(model: SolidIn) -> dict:
            """Fine.

            Args:
                model: the model.
            """
            return {}

    assert fragment in _problems(info)


def test_summary_line_length(reg: Registry) -> None:
    with pytest.raises(OpSpecError) as info:

        @op("measure.bad8", version="1.0.0", returns=RETURNS)
        def bad(model: SolidIn) -> dict:
            """This summary line is far too long for the signature listings of the registry and the agents that read it.

            Args:
                model: the model.
            """
            return {}

    assert "summary line is" in _problems(info)


def test_describe_text_stays_ascii(reg: Registry) -> None:
    """Regression (review F15): Args lines and Notes are printed by describe (CLI and MCP), so they must be ASCII
    like the summary; example values print escaped."""
    with pytest.raises(OpSpecError) as info:

        @op("measure.badascii", version="1.0.0", returns=RETURNS)
        def bad(model: SolidIn) -> dict:
            """Fine summary.

            Args:
                model: overhang limit in \u00b0 (\u2264 90\u00b0).

            Notes:
                accuracy \u00b1 0.01\u00b0.
            """
            return {}

    assert "the Args line of model must be ASCII" in _problems(info)
    assert "Notes must be ASCII" in _problems(info)

    @op("measure.okascii", version="1.0.0", returns=RETURNS, examples=[{"model": "fixture:cube", "label": "\u00b5m"}])
    def fine(model: SolidIn, label: str = "") -> dict:
        """Fine summary.

        Args:
            model: the model.
            label: a label.
        """
        return {}

    text = reg.describe("measure.okascii").text(examples=True)
    assert text.isascii(), text


def test_example_must_validate(reg: Registry) -> None:
    with pytest.raises(OpSpecError) as info:

        @op("measure.bad9", version="1.0.0", returns=RETURNS, examples=[{"model": "fixture:tube", "limit_mm": "3 kg"}])
        def bad(model: SolidIn, limit_mm: PosLength = 1.0) -> dict:
            """Bad.

            Args:
                model: the model.
                limit_mm: limit.
            """
            return {}

    assert "example 1 does not validate" in _problems(info)


def test_all_problems_are_listed_at_once(reg: Registry) -> None:
    with pytest.raises(OpSpecError) as info:

        @op("measure.bad10", version="1.0.0", returns=RETURNS, exclusive=[("a", "b")])
        def bad(model: SolidIn, limit_mm: float = 1.0, x: float = None, *args: int) -> dict:  # type: ignore[assignment]  # noqa: RUF013
            """Bad.

            Args:
                model: the model.
            """
            return {}

    assert len(info.value.problems) >= 5


def test_interface_needs_an_analytic_case_and_is_planned(reg: Registry) -> None:
    with pytest.raises(OpSpecError):

        @interface(
            "fe.fakemodal", version="1.0.0", returns={"freqs_hz": Metric("hz", "frequencies", "list")}, acceptance=[]
        )
        def nocase(model: SolidIn) -> None:
            """Natural frequencies.

            Args:
                model: the solid.
            """

    case = Case(params={"model": "fixture:box"}, expect={"freqs_hz[0]": (417.8, 0.03)}, derivation="beam formula")

    @interface(
        "fe.fakemodal", version="1.0.0", returns={"freqs_hz": Metric("hz", "frequencies", "list")}, acceptance=[case]
    )
    def modal(model: SolidIn, n: int = 6) -> None:
        """Natural frequencies.

        Args:
            model: the solid.
            n: number of modes.
        """

    spec = reg.get("fe.fakemodal")
    assert spec.stability == "planned"
    assert acceptance("fe.fakemodal") == (case,)
