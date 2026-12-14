"""Core issues fixed by the core steward in coercion and error reporting: fixture refs with ':' between parameters
(fix-sketch/FS3), self-contained fix texts and the parameter of E_KERNEL_MISMATCH (fix-gcode/FG2), the parameter of
a missing stored result (fix-agent/C2, fix-slice/FS-2), nested ctx.call errors (fix-part/C4), retry patches for one
item where a list is expected (fix-sketch/FS2, fix-part/C5) and op defaults typed like passed values
(impl-measure-b/mb-1)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Literal

import pytest

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import REF_SYNTAX_FIX, CadError
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.refs import parse_model_ref
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.types import Dir3, MeshIn, ModelRef, Point2, Point3
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.kernel.fixtures import get_fixture
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.testing import call

R = {"n": Metric("count", "a count"), "kind": Metric("str", "a kind")}


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry


def test_fixture_parameters_separated_by_colons_are_a_syntax_error() -> None:
    """4.9: fixture:NAME[:KV{,KV}]; "x_mm=15:y_mm=5" is one value with '=' in it: E_REF_SYNTAX at the ':' (col 30),
    not a float() failure inside the fixture (E_INTERNAL)."""
    with pytest.raises(CadError) as info:
        parse_model_ref("fixture:sketch_circle:x_mm=15:y_mm=5")
    assert info.value.code == "E_REF_SYNTAX" and "col 30" in info.value.msg and "','" in info.value.msg
    assert info.value.fix == REF_SYNTAX_FIX and "section" not in info.value.fix
    with pytest.raises(CadError) as info:
        get_fixture("box", x_mm="wide")
    assert info.value.code == "E_PARAM_TYPE" and "x_mm must be a number" in info.value.msg


def test_kernel_mismatch_names_the_parameter_and_a_fix_that_exists(reg: Registry) -> None:
    """A sketch where a mesh is needed: param is the op parameter, and the fix does not send the agent to
    model.convert, which converts B-reps, meshes and surfaces only (fix-gcode/FG2)."""

    @op("measure.kindfake", version="1.0.0", returns=R)
    def kindfake(ctx: Ctx, other: ModelRef, model: MeshIn) -> dict:
        """Load the model as a mesh.

        Args:
            other: another model, not loaded.
            model: a mesh.
        """
        ctx.load(model, "mesh")
        return {"n": 1}

    sketch = SketchModel(entities=[{"id": "e0", "type": "circle", "c": [0, 0], "r": 5}])
    with pytest.raises(CadError) as info:
        call("measure.kindfake", other="fixture:cube", model=sketch)
    err = info.value
    assert err.code == "E_KERNEL_MISMATCH" and err.param == "model"
    assert "model.convert" not in str(err.fix)


def test_missing_results_name_the_parameter_that_held_them(reg: Registry, ws: Workspace) -> None:
    """Workspace.result raises without param; ctx.load names the op parameter of the r:ID ref (fix-agent/C2,
    fix-slice/FS-2); execute's since= keeps param "since"."""
    with pytest.raises(CadError) as info:
        ws.result("r:deadbeef")
    assert info.value.code == "E_REF_NOT_FOUND" and info.value.param is None

    @op("measure.reffake", version="1.0.0", returns=R)
    def reffake(ctx: Ctx, part: ModelRef) -> dict:
        """Load the part.

        Args:
            part: a model.
        """
        ctx.load(part)
        return {"n": 1}

    with pytest.raises(CadError) as info:
        call("measure.reffake", part="r:deadbeef.models.out")
    assert info.value.code == "E_REF_NOT_FOUND" and info.value.param == "part"


def test_nested_errors_describe_the_callers_parameters(reg: Registry) -> None:
    """ctx.call errors keep param, retry and did_you_mean only for parameters the caller passed through unchanged;
    an op that is not installed names no parameter of the caller (fix-part/C4)."""

    @op("measure.innerfake", version="1.0.0", returns=R)
    def innerfake(mode: Literal["fast", "exact"] = "fast", level: int = 1) -> dict:
        """The nested op.

        Args:
            mode: speed.
            level: a level.
        """
        return {"n": level}

    @op("measure.outerfake", version="1.0.0", returns=R)
    def outerfake(ctx: Ctx, mode: str = "fast", target: str = "measure.innerfake") -> dict:
        """Call the nested op with mode passed through and a constant level.

        Args:
            mode: passed through.
            target: the nested op.
        """
        return {"n": ctx.call(target, mode=mode, level="many").data["n"]}

    with pytest.raises(CadError) as info:
        call("measure.outerfake", mode="fsat")
    err = info.value  # two problems: mode (passed through) and level (the caller's constant)
    assert err.msg.startswith("measure.innerfake: ") and err.retry == {"mode": "fast"}
    with pytest.raises(CadError) as info:
        call("measure.outerfake", target="measure.inerfake")
    err = info.value
    assert err.code == "E_OP_UNKNOWN" and err.param is None and err.did_you_mean == ()
    assert "measure.outerfake needs op measure.inerfake" in str(err.fix)


def test_one_item_for_a_list_gets_a_retry_patch(reg: Registry) -> None:
    """A single point for list[Point2 | Point3] and a single name for list[str] | Literal["all"] get the retry
    patch that wraps them in a list (fix-part/C5, fix-sketch/FS2)."""

    @op("measure.listfake", version="1.0.0", returns=R)
    def listfake(at_mm: list[Point2 | Point3], names: list[str] | Literal["all"] = "all") -> dict:
        """Points and names.

        Args:
            at_mm: points.
            names: names, or all.
        """
        return {"n": len(at_mm)}

    with pytest.raises(CadError) as info:
        call("measure.listfake", at_mm=[15, 0])
    assert info.value.retry == {"at_mm": [[15, 0]]} and info.value.param == "at_mm"
    with pytest.raises(CadError) as info:
        call("measure.listfake", at_mm=[[15, 0]], names="e0.p1")
    assert info.value.retry == {"names": ["e0.p1"]} and "takes a list" in info.value.msg
    assert call("measure.listfake", at_mm=[[15, 0]], names=["e0.p1"]).data["n"] == 1


def test_defaults_are_typed_like_passed_values(reg: Registry) -> None:
    """A Dir3 default written as a token reaches the op as the vector a passed token gives (4.4 step 3 before
    step 4; impl-measure-b/mb-1); an int default of a float parameter arrives as a float."""

    @op("measure.dirfake", version="1.0.0", returns=R)
    def dirfake(pull: Dir3 = "+z", scale: float = 2) -> dict:
        """Report the type of pull.

        Args:
            pull: a direction.
            scale: a factor.
        """
        return {"n": 1, "kind": f"{type(pull).__name__} {pull} {type(scale).__name__}"}

    assert call("measure.dirfake").data["kind"] == "tuple (0.0, 0.0, 1.0) float"
    assert call("measure.dirfake", pull="+z").data["kind"] == "tuple (0.0, 0.0, 1.0) float"
