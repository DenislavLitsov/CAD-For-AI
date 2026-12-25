"""An op that changes an exact part and answers with triangles keeps the part's name (section 4.11): what was hollowed,
placed or relieved must not get lost behind an unchanged name. The reply then says which version still holds the exact
solid, and so does the refusal of an op that needs one."""

from __future__ import annotations

import json
from typing import Any

import pytest

from cad_for_ai import call

pytestmark = pytest.mark.brep

EDITS = {
    "print.place": {},
    "print.relieve_first_layer": {},
    "mesh.hollow": {"wall_mm": 2, "voxel_mm": 1},
    "mesh.pattern": {"linear": {"n": 2, "step_mm": 60, "dir": "+x"}},
    "mesh.repair": {},
    "mesh.decimate": {"tol_mm": 0.1},
}


@pytest.fixture
def bracket(ws: Any) -> Any:
    """bracket@v1 is a plate, bracket@v2 the plate with a hole."""
    call(
        "part.primitive", shape="box", size_mm=[40, 30, 8], feature="plate", save_as="bracket", workspace=ws.root
    ).unwrap()
    call("part.hole", model="bracket", face="plate.top", at_mm=[[12, 0]], diameter_mm=6, workspace=ws.root).unwrap()
    assert ws.resolve("bracket").kind == "brep" and str(ws.resolve("bracket")) == "bracket@v2"
    return ws


def _said(env: Any, code: str) -> str:
    return " | ".join(w["msg"] for w in env.warn if w["code"] == code)


@pytest.mark.parametrize("op", EDITS)
def test_the_reply_says_where_the_exact_part_is(bracket: Any, op: str) -> None:
    env = call(op, model="bracket", **EDITS[op], workspace=bracket.root)
    assert env.ok, env.error
    assert env.models["out"] == "bracket@v3" and bracket.resolve("bracket").kind == "mesh"  # nothing gets lost
    assert "the exact part is bracket@v2" in _said(env, "W_AUTO_TESSELLATED")
    assert "(tessellated)" in env.summary
    # the next one starts from the triangles: nothing is converted, and there is nothing to say
    again = call("model.transform", model="bracket", translate_mm=[1, 0, 0], workspace=bracket.root)
    assert again.models["out"] == "bracket@v4" and not _said(again, "W_AUTO_TESSELLATED")


def test_a_conversion_on_request_says_it_too(bracket: Any) -> None:
    """model.convert gives no warning, because the mesh is what was asked for. Its summary names the exact version, as
    long as the mesh takes over the name, and is the usual one before that."""
    copy = call("model.convert", model="bracket", to="mesh", save_as="copy", workspace=bracket.root)
    assert "exact part" not in copy.summary and copy.summary.endswith(", chord_tol_mm 0.01")
    env = call("model.convert", model="bracket", to="mesh", workspace=bracket.root)
    assert env.models["out"] == "bracket@v3" and env.summary == f"{copy.summary}; the exact part is bracket@v2"
    back = call("model.convert", model="bracket", to="brep", workspace=bracket.root)
    assert back.models["out"] == "bracket@v4" and "exact part" not in back.summary


def test_the_summary_of_a_conversion_has_the_numbers_of_the_reply(ws: Any) -> None:
    """The measured deviation of a plain block is rounding noise (3e-15 mm). Neither the reply nor its summary shows it,
    and the longest name leaves the reference whole."""
    name = "b" * 64
    call("part.primitive", shape="box", size_mm=[10, 10, 10], save_as=name, workspace=ws.root).unwrap()
    env = call("model.convert", model=name, to="mesh", workspace=ws.root)
    shown = json.loads(env.to_json())
    assert (shown["data"]["volume_delta_pct"], shown["data"]["max_dev_mm"]) == (0, 0)
    assert (
        shown["summary"] == (f"volume_delta_pct 0, max_dev_mm 0, chord_tol_mm 0.01; the exact part is {name}@v1")
        and len(shown["summary"]) <= 160
    )


def test_a_long_remark_does_not_push_out_the_numbers() -> None:
    """Whatever an operation of a plugin writes behind its summary, the line keeps its length and begins with the result,
    also when the marker of a later warning joins it."""
    from cad_for_ai.core.execute import _summary
    from cad_for_ai.core.op import build_spec
    from cad_for_ai.core.result import Result

    def fake(ctx: Any) -> dict:
        """Nothing."""
        return {}

    spec = build_spec(fake, "x.test.note", version="0.1.0", returns={})
    result = Result(summary="stack 12 mm, 11.8 to 12.2 mm", note="with faces of " + ", ".join(["lid"] * 60))
    for warnings in ([], [{"code": "W_VERSION_RACE"}]):
        result.summary = _summary(spec, result, None, warnings)
        assert (
            result.summary.startswith("stack 12 mm, 11.8 to 12.2 mm; with faces of lid, lid")
            and result.summary.isascii()
        )
        assert len(result.summary) <= 160 and result.summary.count("with faces") == 1
    assert result.summary.endswith("... (version moved)")


def test_only_the_part_itself_is_named(bracket: Any) -> None:
    """Where the name goes on meaning the exact part, the warning is as short as before: a check makes no model, a copy
    under another name and a picture for display leave the part alone, and so does a cut the tool."""
    for op, params in (
        ("check.fdm", {}),
        ("print.place", {"save_as": "copy"}),
        ("asset.materials", {"assign": {"all": "paint_red"}}),
    ):
        env = call(op, model="bracket", **params, workspace=bracket.root)
        assert _said(env, "W_AUTO_TESSELLATED") and "exact part" not in _said(env, "W_AUTO_TESSELLATED"), op
        assert str(bracket.resolve("bracket")) == "bracket@v2"
    for name in ("pin", "rod"):
        call("part.primitive", shape="cylinder", r_mm=2, h_mm=30, save_as=name, workspace=bracket.root).unwrap()
    cut = call("mesh.boolean", a="bracket", b=["pin", "rod"], op="cut", workspace=bracket.root)
    said = [w["msg"] for w in cut.warn if w["code"] == "W_AUTO_TESSELLATED"]
    assert len(said) == 1 and said[0].endswith("the exact part is bracket@v2")


@pytest.mark.parametrize(
    ("op", "params"),
    [
        ("part.hole", {"face": "plate.top", "at_mm": [[0, 0]], "diameter_mm": 3}),
        ("part.fillet", {"edges": "all", "radius_mm": 1}),
        ("io.write", {"path": "bracket.step"}),
        ("io.write", {"path": "bracket.brep"}),
    ],
)
def test_an_op_that_needs_an_exact_solid_names_the_version(bracket: Any, op: str, params: dict[str, Any]) -> None:
    call("print.place", model="bracket", workspace=bracket.root).unwrap()
    refused = call(op, model="bracket", **params, workspace=bracket.root)
    assert not refused.ok and refused.error.code == "E_KERNEL_MISMATCH"
    assert "bracket@v2" in refused.error.fix and "model.convert" in refused.error.fix
    # following the advice works, and the hole is still a true cylinder
    done = call(op, model="bracket@v2", **params, workspace=bracket.root)
    assert done.ok, done.error


def test_a_copy_made_of_facets_is_not_the_exact_part(bracket: Any) -> None:
    """Who has converted the mesh back has a B-rep of flat triangles as v4: the true part is still v2."""
    for op, params in (
        ("print.place", {}),
        ("model.convert", {"to": "brep", "method": "faceted"}),
        ("print.place", {}),
    ):
        call(op, model="bracket", **params, workspace=bracket.root).unwrap()
    assert [row["kind"] for row in bracket.models("bracket")] == ["brep", "brep", "mesh", "brep", "mesh"]
    refused = call("io.write", model="bracket", path="bracket.step", workspace=bracket.root)
    assert "write bracket@v2, the last exact version" in refused.error.fix


def test_a_part_without_an_exact_version_gets_the_old_advice(ws: Any) -> None:
    call("mesh.primitive", shape="box", size_mm=[4, 4, 4], save_as="lump", workspace=ws.root).unwrap()
    for op, params in (("part.fillet", {"edges": "all", "radius_mm": 1}), ("io.write", {"path": "lump.step"})):
        refused = call(op, model="lump", **params, workspace=ws.root)
        assert refused.error.code == "E_KERNEL_MISMATCH" and "model.convert" in refused.error.fix
        assert "lump@" not in refused.error.fix
    # a 2D format takes no exact solid either: no version would help
    call("part.primitive", shape="box", size_mm=[4, 4, 4], save_as="cube", workspace=ws.root).unwrap()
    call("print.place", model="cube", workspace=ws.root).unwrap()
    refused = call("io.write", model="cube", path="cube.dxf", workspace=ws.root)
    assert refused.error.code == "E_KERNEL_MISMATCH" and "cube@v1" not in refused.error.fix
