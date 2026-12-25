"""What every operation of the catalogue calls its result when nobody names it (section 4.11): the next version of its
main input, or "<input>-<op>" when it makes something else. Then a second call on the same plain name goes on from the
first, or starts from the same model as the first, and never from another one without a word. The operations themselves
are replaced by a stub that answers with a model of the kind they make, so the test takes the whole way of a call and no
geometry; a new operation is covered without a change here."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from cad_for_ai.core.ctx import derives_kind
from cad_for_ai.core.execute import CallOptions, execute
from cad_for_ai.core.registry import active
from cad_for_ai.core.result import Result
from cad_for_ai.core.schema import _typed_params
from cad_for_ai.plugins import contract
from cad_for_ai.testing import fixture_model, stub_op
from cad_for_ai.testing.contract import op_names

pytestmark = pytest.mark.brep


def _specs() -> list[Any]:
    return [spec for spec in map(contract.spec_of, op_names()) if spec.produces is not None]


def _main(spec: Any) -> Any:
    """The parameter that holds the main input, when it takes one model (alone or beside a list)."""
    for p in _typed_params(spec)[0] or ():
        members = p.node.args if p.node.kind == "union" else [p.node]
        refs = [m.ref for m in members if m.kind == "str" and m.ref is not None and not m.ref.entity]
        if p.name == spec.main_input and refs:
            return p.name, refs[0].kinds
    return None


NAMES = [spec.name for spec in _specs() if _main(spec) is not None]


def _model(kind: str, size: float) -> Any:
    """A small model of one kind; another size is another model."""
    if kind in ("mesh", "brep"):
        return fixture_model("box", x_mm=size, y_mm=8, z_mm=6, kernel=kind)[0]
    if kind == "sketch":
        return fixture_model("sketch_rect", w_mm=size, h_mm=5)[0]
    others = {
        "surface": "mesh_open_cube",
        "flat": "flat_square",
        "asm": "asm_hinge",
        "pointcloud": "box_cloud",
        "toolpath": "gcode_box",
    }
    return fixture_model(others[kind])[0].evolve(meta={"size": size})


@pytest.mark.parametrize("name", NAMES)
def test_a_second_call_on_the_name_loses_nothing(name: str, ws: Any) -> None:
    spec = contract.spec_of(name)
    main, takes = _main(spec)
    given = {k: v for k, v in copy.deepcopy(dict(spec.examples[0].params)).items() if k != "save_as"}
    calls = {"part": given}
    if spec.derives_when is not None:  # one value of a parameter makes something else of the input
        changed, value = spec.derives_when
        values = next(p.node.values for p in _typed_params(spec)[0] or () if p.name == changed)
        usual = next(v for v in values if v != value)
        calls = {"part": {**given, changed: usual}, "other": {**given, changed: value}}
        assert spec.derived(calls["other"]) and not spec.derived(calls["part"])
    for kind in ("brep", "mesh", "surface", "sketch", "flat", "asm", "pointcloud", "toolpath"):
        if kind not in takes and "any" not in takes:
            continue
        made = kind if spec.produces == "any" else spec.produces
        for prefix, params in calls.items():
            source = f"{prefix}_{kind}"
            ws.save(_model(kind, 40), source, op="test", result=None)
            sizes = iter((41, 42))
            with stub_op(name, fn=lambda **_: Result(models={"out": _model(made, next(sizes))})):  # noqa: B023
                first, second = (
                    execute(name, {**params, main: source}, CallOptions(workspace=ws.root, cache=False))
                    for _ in range(2)
                )
            assert first.ok and second.ok, (first.error, second.error)
            if spec.derived(params) or derives_kind(kind, made):
                called = f"{source}-{name.split('.')[-1]}"
                assert (first.models["out"], second.models["out"]) == (f"{called}@v1", f"{called}@v2")
                assert str(ws.resolve(source)) == f"{source}@v1"  # both have read the same model
                assert first.meta["read"] == second.meta["read"] == [f"{source}@v1"]
            else:
                assert (first.models["out"], second.models["out"]) == (f"{source}@v2", f"{source}@v3")
                assert (first.meta["read"], second.meta["read"]) == ([f"{source}@v1"], [f"{source}@v2"])
            assert not [w for w in second.warn if w["code"] == "W_VERSION_RACE"]


def test_every_maker_of_a_model_is_covered() -> None:
    """The others make a model from numbers, from a profile, or from several parts at once."""
    rest = {spec.name for spec in _specs()} - set(NAMES)
    assert {"part.primitive", "mesh.extrude", "asm.create", "nest.rect"} <= rest
    assert not [name for name in rest if contract._undeclared_input(active().get(name))]
    assert len(NAMES) >= 80


def test_an_op_that_does_not_say_what_it_does_with_its_input() -> None:
    """Negative control: without its declaration the kit names the parameter and both ways out. An op of a plugin that
    was written before is only told so."""
    import dataclasses

    spec = dataclasses.replace(contract.spec_of("arch.opening"), edits=None)
    plugin = dataclasses.replace(spec, name="x.acme.opening", origin="file:acme.py#0")
    for undeclared, sev in ((spec, "fail"), (plugin, "warn")):
        (problem,) = [p for p in contract.check_spec(undeclared) if p.check == "main_input"]
        assert problem.sev == sev and "edits='wall'" in problem.msg and "derives='wall'" in problem.msg
