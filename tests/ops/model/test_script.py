"""Acceptance tests of model.script (section 8.15): scripts run in a child process with a timeout; names, tags,
labels and intents come back on the models."""

from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.execute import CallOptions, execute
from cad_for_ai.testing import call

_CUBE = """
import manifold3d as m3d
from cad_for_ai.script import P, design, intent

@design(params={"size_mm": P(10.0, "mm", ge=1, le=100)})
def build(size_mm):
    intent("max_mass", ["all"], max_g=5.0, material="material:pla")
    return m3d.Manifold.cube((size_mm, size_mm, size_mm))
"""


def _model(ws: Any, ref: Any) -> Any:
    return ws.load(ref) if isinstance(ref, str) else ref


def test_infinite_loop_times_out(ws: Any) -> None:
    """A script that never returns, called with timeout_s=1: the process tree is killed and the call fails with
    E_TIMEOUT within a few seconds."""
    source = "def build():\n    while True:\n        pass\n"
    t0 = time.perf_counter()
    env = execute("model.script", {"source": source}, CallOptions(timeout_s=1.0))
    elapsed = time.perf_counter() - t0
    assert env.ok is False and env.error is not None
    assert env.error.code == "E_TIMEOUT"
    assert elapsed < 30.0


def test_scripts_disabled_file_and_inline(ws: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """settings.allow_scripts = false (CADFORAI_ALLOW_SCRIPTS=0) refuses inline source and files alike."""
    (Path(ws.root) / "cube.py").write_text(_CUBE, encoding="utf-8")
    monkeypatch.setenv("CADFORAI_ALLOW_SCRIPTS", "0")
    for kwargs in ({"source": _CUBE}, {"script": "cube.py"}):
        with pytest.raises(CadError) as info:
            call("model.script", **kwargs)
        assert info.value.code == "E_SCRIPTS_DISABLED"


def test_inline_source_runs_like_a_file(ws: Any) -> None:
    """The same script inline and as a file gives the same model (20 mm cube from '2 cm': V = 8000 mm3), the same
    intent (max_mass, target all) and the same roles (box-like roles of the part, named after save_as)."""
    (Path(ws.root) / "cube.py").write_text(_CUBE, encoding="utf-8")
    a = call("model.script", source=_CUBE, params={"size_mm": "2 cm"}, save_as="inline_cube")
    b = call("model.script", script="cube.py", params={"size_mm": 20}, save_as="file_cube")
    ma, mb = _model(ws, a.models["out"]), _model(ws, b.models["out"])
    assert ma.volume_mm3() == pytest.approx(8000.0) and mb.volume_mm3() == pytest.approx(8000.0)
    assert a.data["intents"] == b.data["intents"] == 1
    assert [(i.kind, i.targets) for i in ma.intents] == [("max_mass", ("all",))]
    assert [n.split(".", 1)[1] for n in ma.names.names()] == [n.split(".", 1)[1] for n in mb.names.names()]
    stored = list((Path(ws.root) / ".cadforai" / "scripts").glob("*.py"))
    assert len(stored) == 1 and stored[0].read_text(encoding="utf-8") == _CUBE


def test_script_errors(ws: Any) -> None:
    """Negative controls: an unknown param (did_you_mean), a value out of the P bounds, a missing entry function,
    and an exception of the script (E_TOOL_FAILED naming the line)."""
    for params, code in (({"size": 5}, "E_PARAM_UNKNOWN"), ({"size_mm": 500}, "E_PARAM_RANGE")):
        with pytest.raises(CadError) as info:
            call("model.script", source=_CUBE, params=params)
        assert info.value.code == code
    with pytest.raises(CadError) as info:
        call("model.script", source=_CUBE, entry="make")
    assert info.value.code == "E_PARAM_RANGE" and "build" in (info.value.allowed or ())
    with pytest.raises(CadError) as info:
        call("model.script", source="def build():\n    x = 1\n    return 1 / 0\n")
    assert info.value.code == "E_TOOL_FAILED" and "ZeroDivisionError" in info.value.msg and "line 3" in info.value.msg


def test_script_works_in_the_project_of_the_call(ws: Any, tmp_path: Path) -> None:
    """A script that uses the toolkit itself reads and saves in the project the call was made for, not in the one the
    environment names: cad.load gives the 77 mm part of `other` (the environment's project has an 11 mm part of that
    name), and what cad.call saves is there too."""
    other = CallOptions(workspace=tmp_path / "other")
    for length, options in ((11, CallOptions()), (77, other)):
        size = {"shape": "box", "size_mm": [length, 5, 5], "save_as": "blank"}
        assert execute("mesh.primitive", size, options).ok
    source = (
        "import cad_for_ai as cad\n"
        "def build():\n"
        "    made = cad.call('mesh.primitive', shape='box', size_mm=[3, 3, 3], save_as='made_in_script')\n"
        "    assert made.ok, made\n"
        "    return cad.load('blank')\n"
    )
    env = execute("model.script", {"source": source, "save_as": "result"}, other)
    assert env.ok, env.error
    size = execute("measure.bbox", {"model": "result"}, other)
    assert size.data["size_mm"] == [77, 5, 5]

    def names(options: CallOptions) -> set[str]:
        table = execute("ws.models", {}, options).data["rows"]
        return {row[table["cols"].index("name")] for row in table["rows"]}

    assert names(other) == {"blank", "made_in_script", "result"}
    assert names(CallOptions()) == {"blank"}


def test_a_wrong_name_from_the_toolkit_is_an_error_of_the_script(ws: Any) -> None:
    """A name that cad_for_ai does not have is a mistake in the script. A missing package is not: that one can be
    installed."""
    source = "from cad_for_ai.script import tagg\ndef build():\n    return None\n"
    with pytest.raises(CadError) as info:
        call("model.script", source=source)
    assert info.value.code == "E_TOOL_FAILED" and "'tagg'" in info.value.msg and "line 1" in info.value.msg
    assert "install" not in f"{info.value.msg} {info.value.fix}"
    with pytest.raises(CadError) as info:
        call("model.script", source="import not_a_package\ndef build():\n    return None\n")
    assert info.value.code == "E_DEP_MISSING" and "not_a_package" in info.value.fix


def test_labels_survive_booleans(ws: Any) -> None:
    """label() stamps a manifold before a boolean: the cut box keeps lid.top ... names, and the cutter's wall is
    named pin.surface; tag() of a labelled region stores its names."""
    source = """
import manifold3d as m3d
from cad_for_ai.script import label, tag

def build():
    box = label(m3d.Manifold.cube((20, 20, 10), center=True), "lid")
    pin = label(m3d.Manifold.cylinder(12, 3, 3, 48, center=True), "pin")
    tag(pin, "hole")
    return box - pin
"""
    res = call("model.script", source=source, save_as="plate")
    model = _model(ws, res.models["out"])
    names = set(model.names.names())
    assert {"lid.top", "lid.bottom", "lid.side[+x]"} <= names
    assert any(n.startswith("pin.") for n in names)
    assert model.tags["hole"].startswith("pin.")
    r = 3.0
    expected = 20 * 20 * 10 - 24 * r * r * math.sin(2 * math.pi / 48) * 10
    assert model.volume_mm3() == pytest.approx(expected, rel=1e-9)


@pytest.mark.brep
def test_duck_typed_val_wrapped_is_accepted(ws: Any) -> None:
    """An object whose .val().wrapped is a TopoDS_Shape (the CadQuery Workplane shape) becomes a B-rep:
    a 10 x 20 x 30 box, V = 6000 mm3."""
    source = """
import build123d as bd

class Shape:
    def __init__(self, s):
        self.wrapped = s.wrapped

class Workplane:
    def __init__(self, s):
        self._s = Shape(s)
    def val(self):
        return self._s

def build():
    return Workplane(bd.Box(10, 20, 30))
"""
    res = call("model.script", source=source)
    model = _model(ws, res.models["out"])
    assert model.kind == "brep"
    from cad_for_ai.kernel.convert import to_mesh

    assert to_mesh(model, tol_mm=0.01, angle_deg=2.0).volume_mm3() == pytest.approx(6000.0, rel=1e-9)


_PLATE = """
import build123d as bd
from cad_for_ai.script import P, design

@design(params={"hole_x_mm": P(15.0, "mm")})
def build(hole_x_mm):
    plate = bd.Box(60, 40, 8)
    return plate - bd.Pos(hole_x_mm, 0, 0) * bd.Cylinder(5, 8)
"""


def _hole_name(model: Any) -> str:
    for i in range(len(model.faces())):
        props = model.face_props(i)
        if props.type == "cyl":
            return str(props.name)
    raise AssertionError("no cylindrical face")


@pytest.mark.brep
def test_names_stable_when_a_parameter_moves_a_hole(ws: Any) -> None:
    """Moving the hole from x 15 to x 20 keeps every face name: the hole wall moved 5 mm on a 60 x 40 x 8 plate
    (diagonal L = 72.55 mm) has c_pos = 5 / 72.55 = 0.0689 and confidence 0.972 >= 0.9 (section 2.6), so the
    second version re-matches all 7 faces against the first."""
    first = call("model.script", source=_PLATE, params={"hole_x_mm": 15}, save_as="plate")
    second = call("model.script", source=_PLATE, params={"hole_x_mm": 20}, save_as="plate")
    m1, m2 = _model(ws, first.models["out"]), _model(ws, second.models["out"])
    assert _hole_name(m1) == _hole_name(m2)
    assert sorted(m1.names.names()) == sorted(m2.names.names())
    assert second.data["rebound"] == 7
    centroid = m2.face_props(m2.names.ids(_hole_name(m2))[0]).centroid_mm
    assert centroid[0] == pytest.approx(20.0, abs=1e-6)


@pytest.mark.brep
def test_parts_tags_and_intents(ws: Any) -> None:
    """The enclosure of section 8.15: base and lid become parts of an assembly (models.out), saved as
    enclosure-base and enclosure-lid; the tagged top face is enclosure-base's base.rim and the assembly's tag rim
    reads base/base.rim; the clearance intent targets lid/all and base/all with min_gap_mm = 0.35."""
    source = """
import build123d as bd
from cad_for_ai.script import P, design, intent, tag

@design(params={"wall_mm": P(1.6, "mm", ge=0.8), "gap_mm": P(0.35, "mm", ge=0.1)})
def build(wall_mm, gap_mm):
    base = bd.Box(60, 40, 20, align=bd.Align.MIN)
    base -= bd.Pos(wall_mm, wall_mm, wall_mm) * bd.Box(60 - 2 * wall_mm, 40 - 2 * wall_mm, 20, align=bd.Align.MIN)
    tag(base.faces().sort_by(bd.Axis.Z)[-1], "rim")
    inset = wall_mm + gap_mm
    lid = bd.Pos(inset, inset, 20 - wall_mm) * bd.Box(60 - 2 * inset, 40 - 2 * inset, wall_mm, align=bd.Align.MIN)
    intent("clearance", ["lid", "base"], min_gap_mm=gap_mm, why="lid must drop in")
    return {"base": base, "lid": lid}
"""
    res = call("model.script", source=source, save_as="enclosure")
    assert res.data["parts"] == ["base", "lid"]
    asm = _model(ws, res.models["out"])
    assert asm.kind == "asm" and set(asm.parts) == {"base", "lid"}
    assert asm.tags["rim"] == "base/base.rim"
    (intent,) = asm.intents
    assert intent.kind == "clearance" and intent.targets == ("lid/all", "base/all")
    assert intent.params["min_gap_mm"] == pytest.approx(0.35)
    base = ws.load("enclosure-base")
    assert base.tags["rim"] == "base.rim" and "base.rim" in base.names.names()
    assert ws.resolve("enclosure-base").version == 1 and ws.resolve("enclosure-lid").version == 1
    assert {k: str(v) for k, v in res.models.items() if k != "out"} == {
        "base": "enclosure-base@v1",
        "lid": "enclosure-lid@v1",
    }


_ASSEMBLY = """
import manifold3d as m3d
from cad_for_ai.script import intent

def build():
    intent("clearance", ["top", "bottom"], min_gap_mm=0.1)
    return {
        "bottom": m3d.Manifold.cube((10, 10, 2)),
        "top": m3d.Manifold.cube((10, 10, 1)).translate((0, 0, 3)),
    }
"""


@pytest.mark.parametrize("use_stem", [True, False])
def test_assembled_script_publishes_all_three_names_at_once(ws, monkeypatch, use_stem):
    from cad_for_ai.core.workspace import Workspace
    from cad_for_ai.testing import envelope

    (ws.root / "sample.py").write_text(_ASSEMBLY, encoding="utf-8")
    base = "sample" if use_stem else "my-part"
    args = {"script": "sample.py"} if use_stem else {"source": _ASSEMBLY, "save_as": base}
    seen = []
    notify = Workspace._model_event

    def watch(self, name, entries, **kwargs):
        seen.append(set(Workspace(self.root).names()))
        notify(self, name, entries, **kwargs)

    monkeypatch.setattr(Workspace, "_model_event", watch)
    result = envelope("model.script", **args)
    assert result["ok"], result
    assert seen == [{base, base + "-top", base + "-bottom"}] * 3
    assert result["models"]["out"] == base + "@v1"
    assembled = Workspace(ws.root).load(base)
    for role in ("top", "bottom"):
        assert assembled.parts[role].source == result["models"][role] == f"{base}-{role}@v1"
        assert assembled.parts[role].hash == ws.resolve(result["models"][role]).hash
    cached = envelope("model.script", **args)
    assert cached["ok"] and cached["meta"]["cached"]
    assert cached["models"] == result["models"] and len(seen) == 3


def test_script_rejects_bad_target_without_leaving_named_parts(ws):
    bad = _ASSEMBLY.replace('["top", "bottom"]', '["missing/all", "bottom"]')
    with pytest.raises(CadError) as error:
        call("model.script", source=bad, save_as="reject")
    assert error.value.code == "E_REF_NOT_FOUND"
    assert ws.names() == {}


def test_cached_script_cannot_return_a_collected_assembly(ws):
    """Explicit saves return pinned strings. The cache must still track the underlying geometry."""
    from cad_for_ai.testing import envelope, fixture_model

    (ws.root / "sample.py").write_text(_ASSEMBLY, encoding="utf-8")
    first = envelope("model.script", script="sample.py")
    assert first["ok"]
    original = ws.resolve("sample").hash
    replacement = fixture_model("cube")[0]
    for name in ("sample", "sample-top", "sample-bottom"):
        ws.save(replacement, name, op="example", result=None)
    ws.gc(keep_versions=1, grace_s=0)
    assert not ws.has_object(original)
    repeated = envelope("model.script", script="sample.py")
    assert repeated["ok"] and not repeated["meta"].get("cached")
    assert repeated["models"] == {
        "out": "sample@v3",
        "top": "sample-top@v3",
        "bottom": "sample-bottom@v3",
    }
    assert set(ws.load("sample").parts) == {"top", "bottom"}


def test_imported_workspace_module_is_a_cache_dependency(ws: Any) -> None:
    """The cache key covers the workspace modules a script imports (8.15, AST scan): a second identical call is a
    hit; editing dims.py (SIZE 10 -> 12) makes the next call a miss with V = 12^3 = 1728 mm3."""
    from cad_for_ai.testing import envelope

    root = Path(ws.root)
    (root / "dims.py").write_text("SIZE = 10.0\n", encoding="utf-8")
    script = "import manifold3d as m3d\nimport dims\n\ndef build():\n    return m3d.Manifold.cube((dims.SIZE,) * 3)\n"
    (root / "part.py").write_text(script, encoding="utf-8")
    first = envelope("model.script", detail="full", script="part.py")
    again = envelope("model.script", detail="full", script="part.py")
    assert first["ok"] and again["ok"]
    assert first["meta"].get("cached") is not True and again["meta"].get("cached") is True
    (root / "dims.py").write_text("SIZE = 12.0\n", encoding="utf-8")
    edited = envelope("model.script", detail="full", script="part.py")
    assert edited["ok"] and edited["meta"].get("cached") is not True
    assert ws.load(edited["models"]["out"]).volume_mm3() == pytest.approx(1728.0)


def test_stale_bytecode_cannot_override_the_script_or_its_imports(ws: Any) -> None:
    """Same-size edits with identical timestamps must run the new source, even inside a package."""
    import os
    import py_compile

    root = Path(ws.root)
    folder = root / "designs"
    folder.mkdir()
    package = root / "dimensions"
    package.mkdir()
    script = """import manifold3d as m3d
import width

def build():
    from dimensions import height
    return m3d.Manifold.cube((11, width.Y, height.Z))
"""
    stale = {}
    for path, current, old in (
        (folder / "part.py", script, script.replace("11", "21")),
        (folder / "width.py", "Y = 12\n", "Y = 22\n"),
        (package / "__init__.py", "BASE = 10\n", "BASE = 20\n"),
        (package / "height.py", "from . import BASE\nZ = BASE + 3\n", "from . import BASE\nZ = BASE + 4\n"),
    ):
        # Seed timestamp bytecode explicitly so the test also works with bytecode writes disabled.
        path.write_text(old, encoding="utf-8")
        stat = path.stat()
        pyc = Path(
            py_compile.compile(str(path), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP)
        )
        stale[pyc] = pyc.read_bytes()
        path.write_text(current, encoding="utf-8")
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    result = call("model.script", script="designs/part.py")
    _, hi = _model(ws, result.models["out"]).bbox()
    assert hi == pytest.approx((11, 12, 13))
    assert all(pyc.read_bytes() == original for pyc, original in stale.items())


def test_default_names(ws: Any) -> None:
    """Without save_as a script's outputs are named after its file stem (inline source: script_<sha8>), not the
    feature id script1 that every script would share; a dashed save_as keeps its dash (core sanitize_name), parts
    being <save_as>-<part>; a pipeline step keeps its step id. Unit strings of params are echoed in data.converted
    (2 cm = 20 mm)."""
    import hashlib

    from cad_for_ai.testing import envelope

    root = Path(ws.root)
    (root / "left.py").write_text(_CUBE, encoding="utf-8")
    (root / "right.py").write_text(_CUBE, encoding="utf-8")
    left = envelope("model.script", script="left.py")
    right = envelope("model.script", script="right.py", params={"size_mm": "2 cm"})
    inline = envelope("model.script", source=_CUBE)
    assert left["models"]["out"] == "left@v1" and right["models"]["out"] == "right@v1"
    assert inline["models"]["out"] == f"script_{hashlib.sha256(_CUBE.encode('utf-8')).hexdigest()[:8]}@v1"
    assert right["data"]["converted"] == ["params.size_mm: 2 cm -> 20"]
    two = (
        "import manifold3d as m3d\n\ndef build():\n    c = m3d.Manifold.cube((5, 5, 5))\n    return {'a': c, 'b': c}\n"
    )
    pair = envelope("model.script", source=two, save_as="my-pair")
    assert {k: v for k, v in pair["models"].items() if k != "out"} == {"a": "my-pair-a@v1", "b": "my-pair-b@v1"}
    assert pair["models"]["out"] == "my-pair@v1" and pair["method"] == "exact_mesh"
    run = call("design.run", steps={"plate": {"op": "model.script", "with": {"script": "left.py"}}})
    assert run.verdict == "pass" and ws.resolve("plate").version == 1


@pytest.mark.brep
def test_dashed_save_as(ws: Any) -> None:
    """A dashed save_as ("my-plate", as a matrix or foreach save "plate-0" gets) finds its previous version under
    that very name, so moving the hole re-matches all 7 faces (it used to look for my_plate and rebind none)."""
    first = call("model.script", source=_PLATE, params={"hole_x_mm": 15}, save_as="my-plate")
    second = call("model.script", source=_PLATE, params={"hole_x_mm": 20}, save_as="my-plate")
    assert first.data["rebound"] == 0 and second.data["rebound"] == 7
    m1, m2 = _model(ws, first.models["out"]), _model(ws, second.models["out"])
    assert _hole_name(m1) == _hole_name(m2) and ws.resolve("my-plate").version == 2
