"""Unit tests of composite ops (pipeline/composite), the design-script helpers (cad_for_ai.script) and the
parent side of model.script (pipeline/scripts)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import loading_origin
from cad_for_ai.pipeline.composite import load_composite
from cad_for_ai.pipeline.scripts import imported_modules, script_intents


def _composite(**over: Any) -> dict[str, Any]:
    doc = {
        "cadforai": 1,
        "op": {"name": "x.unittest.gap", "version": "0.2.0", "summary": "Gap of two parts"},
        "inputs": {
            "part": {"type": "ref", "kinds": ["mesh", "brep"], "doc": "the part"},
            "min_gap_mm": {"type": "float", "unit": "mm", "default": 0.35},
            "note": {"type": "str", "default": None},
        },
        "steps": {"tag": {"op": "model.tag", "with": {"model": "$inputs.part", "name": "t", "select": "all"}}},
        "returns": {
            "matched": {"from": "$tag.data.matched", "unit": "count"},
            "min_gap_mm": {"from": "$inputs.min_gap_mm"},
        },
    }
    doc.update(over)
    return doc


def test_composite_spec(tmp_path: Path) -> None:
    """A composite file becomes an OpSpec: params from inputs (Ref kinds, the mm unit, defaults, optional None),
    metrics from returns, origin composite:<path>#<sha8> (the loader's origin), digest = the file's sha256,
    runs_in main, not cached itself."""
    path = tmp_path / "gap.cadforai.json"
    data = json.dumps(_composite()).encode("utf-8")
    path.write_bytes(data)
    origin = f"composite:gap.cadforai.json#{hashlib.sha256(data).hexdigest()[:8]}"
    with loading_origin(origin):
        spec = load_composite(path)
    props = spec.params_schema["properties"]
    assert set(props) == {"part", "min_gap_mm", "note"}
    assert props["min_gap_mm"]["x-unit"] == "mm" and props["min_gap_mm"]["default"] == 0.35
    assert spec.params_schema["required"] == ["part"]
    assert set(spec.returns) == {"matched", "min_gap_mm"} and spec.returns["min_gap_mm"].unit == "mm"
    assert spec.origin == origin and spec.code_digest == hashlib.sha256(data).hexdigest()
    assert (spec.runs_in, spec.cacheable, spec.version) == ("main", False, "0.2.0")


def test_composite_errors(tmp_path: Path) -> None:
    """A composite outside the x.<plugin>.<op> namespace, or one reading an unknown input, is E_PIPELINE_INVALID."""
    path = tmp_path / "bad.cadforai.json"
    path.write_text(json.dumps(_composite(op={"name": "design.gap", "version": "0.1.0"})), encoding="utf-8")
    with pytest.raises(CadError) as info:
        load_composite(path)
    assert info.value.code == "E_PIPELINE_INVALID" and "op.name" in info.value.msg
    doc = _composite()
    doc["steps"]["tag"]["with"]["model"] = "$inputs.prt"
    path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(CadError) as info:
        load_composite(path)
    assert "no input 'prt'" in info.value.msg


def test_script_helpers_record() -> None:
    """P and design declare params; tag, label and intent record into the active recorder; label stamps globally
    unique label ids named <name>.<role>."""
    import manifold3d as m3d

    from cad_for_ai.script import P, design, intent, label, recording, tag

    @design(
        params={"w_mm": P(2.0, "mm", ge=1)}, intents=[{"kind": "min_wall", "targets": ["all"], "params": {"min_mm": 1}}]
    )
    def build(w_mm: float) -> Any:
        return w_mm

    assert build.__cadforai_design__["params"]["w_mm"].ge == 1
    with recording() as rec:
        a = label(m3d.Manifold.cube((10, 10, 10)), "lid")
        b = label(m3d.Manifold.cube((5, 5, 5)), "pin")
        tag("faces(normal=+z)", "top")
        intent("clearance", ["lid", "pin"], min_gap_mm=0.3, why="moves")
    names = set(rec.labels.values())
    assert {"lid.top", "lid.bottom", "pin.top"} <= names and len(rec.labels) == 12
    ids_a = {int(x) for x in a.to_mesh64().face_id}
    ids_b = {int(x) for x in b.to_mesh64().face_id}
    assert not ids_a & ids_b
    assert rec.tags == [("top", "faces(normal=+z)")]
    assert rec.intents == [
        {"kind": "clearance", "targets": ["lid", "pin"], "params": {"min_gap_mm": 0.3}, "why": "moves"}
    ]
    with pytest.raises(ValueError):
        tag("x", "Bad.Name")
    with pytest.raises(TypeError):
        intent("clearance", "lid", min_gap_mm=1)


def test_script_intents_and_imports(tmp_path: Path) -> None:
    """Recorded intents get ids <kind>_<n>; part names read as <part>/all on assemblies and all on single parts;
    an invalid intent is E_PARAM_RANGE. The AST scan finds workspace modules imported by a script, transitively."""
    records = [
        {"kind": "clearance", "targets": ["lid", "base"], "params": {"min_gap_mm": 0.3}},
        {"kind": "clearance", "targets": ["lid.face[2]", "base/base.rim"], "params": {"min_gap_mm": 0.2}},
    ]
    a, b = script_intents(records, ["lid", "base"], False, "script:inline")
    assert (a.id, a.targets) == ("clearance_1", ("lid/all", "base/all"))
    assert (b.id, b.targets) == ("clearance_2", ("lid/lid.face[2]", "base/base.rim"))
    (single,) = script_intents(records[:1], ["lid"], True, "script:x")
    assert single.targets == ("all", "base")
    with pytest.raises(CadError) as info:
        script_intents([{"kind": "clearance", "targets": ["a"], "params": {}}], ["a"], True, "s")
    assert info.value.code == "E_PARAM_RANGE"
    (tmp_path / "helpers.py").write_text("import shapes_lib\n", encoding="utf-8")
    (tmp_path / "shapes_lib.py").write_text("X = 1\n", encoding="utf-8")
    script = tmp_path / "design.py"
    script.write_text("import os\nfrom helpers import thing\n", encoding="utf-8")
    found = imported_modules(script, [tmp_path])
    assert [p.name for p in found] == ["helpers.py", "shapes_lib.py"]


@pytest.mark.brep
def test_name_brep_rematches_previous_version() -> None:
    """A box whose hole moved 5 mm: every face keeps its previous name (confidence >= 0.9), a new face (a second
    hole) gets the next unused face[k]."""
    import build123d as bd

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.pipeline.scripts import name_brep

    def roles(i: int, face: Any, origin: Any) -> tuple[str, str]:
        return "face", str(i)

    first = BrepModel.from_shape(bd.Box(60, 40, 8) - bd.Pos(15, 0, 0) * bd.Cylinder(5, 8), feature="plate", roles=roles)
    moved = BrepModel.from_shape(bd.Box(60, 40, 8) - bd.Pos(20, 0, 0) * bd.Cylinder(5, 8), feature="plate", roles=roles)
    renamed, rebound, unbound = name_brep(moved, first, "plate")
    assert (rebound, unbound) == (7, 0)
    assert sorted(renamed.names.names()) == sorted(first.names.names())
    two = BrepModel.from_shape(
        bd.Box(60, 40, 8) - bd.Pos(15, 0, 0) * bd.Cylinder(5, 8) - bd.Pos(-15, 0, 0) * bd.Cylinder(4, 8),
        feature="plate",
        roles=roles,
    )
    renamed, rebound, _ = name_brep(two, first, "plate")
    assert rebound == 7 and "plate.face[7]" in renamed.names.names()
