"""The execution path with a workspace (sections 4.4, 4.5, 4.11): r:ID.models.<role> refs resolve through stored
results; files are imported once (core STL reader: W_UNITS_ASSUMED, replayed from the imports index) and keyed by
their digest; in-memory models are keyed by their version hash; refs that do not resolve fail when the op reads
them; feature ids count the input model's stored features; ctx.out_path, artifact and index write inside the
workspace; heavy in-process calls hold a CPU slot; inside `confined()` file refs outside the workspace are refused.
Models are mesh fixtures (fixture:cube is a 10 mm cube centred on the z axis, resting on z = 0)."""

from __future__ import annotations

import json
import struct
from collections.abc import Iterator
from pathlib import Path

import pytest

import cad_for_ai as cad
from cad_for_ai import call
from cad_for_ai.core import execute as execute_mod
from cad_for_ai.core import imports
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, ModelRef, PosLength, SolidIn
from cad_for_ai.core.workspace import Workspace, _reader_for, confined
from cad_for_ai.kernel import guards
from cad_for_ai.kernel.names import NameTable
from cad_for_ai.testing import fixture_model


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry


def _size_op() -> None:
    @op("measure.fakebox", version="1.0.0", returns={"x_mm": Metric("mm", "x extent"), "tris": Metric("count", "n")})
    def box(ctx: Ctx, model: MeshIn) -> dict:
        """The x extent of a mesh.

        Args:
            model: the mesh.
        """
        mesh = ctx.load(model, "mesh")
        lo, hi = mesh.bbox()
        return {"x_mm": hi[0] - lo[0], "tris": len(mesh.arrays()[1])}


def _stl(path: Path, size: float) -> Path:
    """A binary STL of an axis-aligned cube with edge `size` (12 triangles)."""
    v = [(x, y, z) for x in (0, size) for y in (0, size) for z in (0, size)]
    faces = [
        (0, 2, 3), (0, 3, 1), (4, 5, 7), (4, 7, 6), (0, 1, 5), (0, 5, 4),
        (2, 6, 7), (2, 7, 3), (0, 4, 6), (0, 6, 2), (1, 3, 7), (1, 7, 5),
    ]  # fmt: skip
    data = bytearray(b"\0" * 80) + struct.pack("<I", len(faces))
    for a, b, c in faces:
        data += struct.pack("<3f", 0, 0, 0)
        for i in (a, c, b):  # counter-clockwise seen from outside
            data += struct.pack("<3f", *v[i])
        data += b"\0\0"
    path.write_bytes(bytes(data))
    return path


def test_result_model_refs_resolve_through_stored_results(reg: Registry, ws: Workspace) -> None:
    @op("mesh.fakecube", version="1.0.0", returns={"n": Metric("count", "models")}, produces="mesh")
    def cube(size_mm: PosLength = 10.0) -> Result:
        """Make a cube.

        Args:
            size_mm: edge.
        """
        model, _ = fixture_model("cube", size_mm=int(size_mm))
        return Result(data={"n": 1}, models={"out": model})

    _size_op()
    made = call("mesh.fakecube", size_mm=20, save_as="block")
    assert made.models == {"out": "block@v1"}
    execute_mod._RESULTS.clear()
    execute_mod._RESULT_OBJECTS.clear()
    assert call("measure.fakebox", model=f"{made.id}.models.out").data["x_mm"] == 20
    assert call("measure.fakebox", model=made.id).data["x_mm"] == 20  # r:ID means its out model
    assert cad.load("block").bbox()[1][0] == pytest.approx(10.0)  # cad.load reads workspace models
    assert made.model().version_hash() == ws.resolve("block").hash


def test_stl_files_are_imported_once(reg: Registry, ws: Workspace) -> None:
    _size_op()
    _stl(ws.root / "part.stl", 4.0)
    first = call("measure.fakebox", model="part.stl")
    assert first.ok, first.error
    assert first.data == {"x_mm": 4, "tris": 12}
    assert [w["code"] for w in first.warn] == ["W_UNITS_ASSUMED"]
    assert first.summary.endswith("(units assumed)")
    imports = ws.index("imports").items()
    reader = _reader_for(ws.root / "part.stl")  # WP-io's stl reader once its module was imported, else the core's
    fmt = reader.fmt if reader is not None else "stl-core"
    assert len(imports) == 1 and imports[0][1]["file"] == "part.stl" and imports[0][1]["fmt"] == fmt
    again = call("measure.fakebox", model="part.stl", cache=False)
    assert [w["code"] for w in again.warn] == ["W_UNITS_ASSUMED"]  # replayed from the imports index
    (ws.root / "cadforai.json").write_text(json.dumps({"settings": {"unitless_files": "cm"}}), encoding="utf-8")
    scaled = call("measure.fakebox", model="part.stl")
    assert scaled.data == {"x_mm": 40, "tris": 12} and "read as cm" in scaled.warn[0]["msg"]
    with guards.collect_warnings() as warned:
        loaded = ws.load("part.stl")  # without a Ctx the replayed warning goes to the kernel's warning sink
    assert loaded.kind == "mesh" and loaded.names.names()
    if fmt == "stl-core":  # the core reader names faces by segmentation (WP-io's reader has its own naming)
        assert all(n.startswith("part.f") for n in loaded.names.names())
    assert [w["code"] for w in warned] == ["W_UNITS_ASSUMED"]


def test_two_files_of_one_name_read_the_projects_and_say_so(
    ws: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The project holds a 4 mm part.stl, the folder the program runs in one of 9 mm: the project's file is measured
    (io.write would have put it there) and the reply names the other one. The hint belongs to the call, not to the
    stored answer: a cached answer has it when, and only when, the second file is there."""
    start = tmp_path / "start"
    start.mkdir()
    ours, theirs = _stl(ws.root / "part.stl", 4.0), _stl(start / "part.stl", 9.0)
    monkeypatch.chdir(start)

    def ask() -> tuple[bool, list[str]]:
        reply = call("measure.bbox", model="part.stl")
        assert reply.ok and reply.data["size_mm"] == [4, 4, 4], reply
        found = [w["msg"] for w in json.loads(str(reply))["warn"] if w["code"] == "W_FILE_SHADOWED"]
        return bool(reply.meta.get("cached")), found

    cached, notes = ask()
    assert not cached and len(notes) == 1
    assert notes[0].endswith(theirs.as_posix())
    stored = ws.result(call("measure.bbox", model="part.stl").id)
    assert [w["code"] for w in stored["warn"]] == ["W_UNITS_ASSUMED"]
    theirs.rename(start / "other.stl")
    assert ask() == (True, [])
    (start / "other.stl").rename(theirs)
    assert ask() == (True, notes)
    brief = json.loads(str(call("measure.bbox", model="part.stl", detail="summary")))
    assert "W_FILE_SHADOWED" in brief["warn"]
    read = call("io.read", path="part.stl", units="mm")  # a parameter that is a file name, not a model
    assert read.data["volume_mm3"] == 64 and [w["code"] for w in read.warn] == ["W_FILE_SHADOWED"]
    only = _stl(start / "only.stl", 9.0)
    assert call("measure.bbox", model="only.stl").data["size_mm"] == [9, 9, 9]  # that folder still counts
    assert [w["code"] for w in call("measure.bbox", model=only.as_posix()).warn] == ["W_UNITS_ASSUMED"]
    ours.write_bytes(b"solid broken")
    failed = json.loads(str(call("io.read", path="part.stl", units="mm")))
    assert not failed["ok"] and [w["code"] for w in failed["warn"]] == ["W_FILE_SHADOWED"]
    assert failed["error"]["fix"].endswith("(or pass format=)")  # the hint does not cut the explanation short
    ours.unlink()
    _stl(ours, 4.0)
    with pytest.warns(guards.KernelWarning) as caught:  # a load outside a call has no reply to put it in
        assert cad.load("part.stl").bbox()[1][0] == 4
    assert "W_FILE_SHADOWED" in [w.message.code for w in caught]


def test_op_code_that_uses_the_public_api_stays_in_the_project_of_its_call(
    reg: Registry, ws: Workspace, tmp_path: Path
) -> None:
    """cad.load, cad.save and cad.call inside an op read and write the project of that call, also while the session
    names another one: 20 mm is the cube of `other`, the session's project has a 10 mm cube of the same name."""
    other = Workspace.find(explicit=tmp_path / "other")
    for project, size in ((ws, 10), (other, 20)):
        project.save(fixture_model("cube", size_mm=size)[0], "blank", op="test", result=None)
    _size_op()

    @op("mesh.usesapi", version="1.0.0", returns={"x_mm": Metric("mm", "x extent")}, cacheable=False)
    def uses_api() -> dict:
        """Measure and copy the model named blank through the public API."""
        cad.save(cad.load("blank"), "copy")
        return {"x_mm": cad.call("measure.fakebox", model="blank").data["x_mm"]}

    cad.session(workspace=ws.root)
    assert call("mesh.usesapi", workspace=other.root).data["x_mm"] == 20
    assert set(other.names()) == {"blank", "copy"} and set(ws.names()) == {"blank"}
    assert call("mesh.usesapi").data["x_mm"] == 10  # without a named project the session's one counts


@pytest.fixture
def turns(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, bool]]:
    """What reads and writes models, and whether it waits for its turn to load packages while it does."""
    seen: list[tuple[str, bool]] = []

    def spy(name: str) -> None:
        method = getattr(Workspace, name)

        def spied(self: Workspace, *args: object, **kwargs: object) -> object:
            seen.append((name, imports._WAITS.get()))
            return method(self, *args, **kwargs)

        monkeypatch.setattr(Workspace, name, spied)

    spy("save")
    spy("load")
    return seen


def test_a_call_loads_packages_in_turn_until_its_models_are_saved(
    reg: Registry, ws: Workspace, turns: list[tuple[str, bool]]
) -> None:
    """Saving a model can load a package as well (a plugin's kind of model, for example), so the whole call takes its
    turn with others, not only the operation."""

    @op("mesh.fakecube", version="1.0.0", returns={"n": Metric("count", "models")}, produces="mesh")
    def cube() -> Result:
        """Make a cube."""
        turns.append(("operation", imports._WAITS.get()))
        return Result(data={"n": 1}, models={"out": fixture_model("cube")[0]})

    assert call("mesh.fakecube", save_as="block").models == {"out": "block@v1"}
    assert turns == [("operation", True), ("save", True)] and not imports._WAITS.get()


def test_functions_without_an_operation_load_packages_in_turn(ws: Workspace, turns: list[tuple[str, bool]]) -> None:
    cad.save(fixture_model("cube")[0], "block")
    cad.load("block")
    cad.show("block", "tags")
    assert turns == [("save", True), ("load", True), ("load", True)]


def test_in_memory_models_are_keyed_by_their_version_hash(reg: Registry, ws: Workspace) -> None:
    _size_op()
    a, _ = fixture_model("cube", size_mm=10)
    b, _ = fixture_model("cube", size_mm=10)
    c, _ = fixture_model("cube", size_mm=12)
    assert call("measure.fakebox", model=a).id == call("measure.fakebox", model=b).id
    assert call("measure.fakebox", model=c).id != call("measure.fakebox", model=a).id


def test_unresolved_refs_fail_only_when_read(reg: Registry, ws: Workspace) -> None:
    @op("measure.fakeignore", version="1.0.0", returns={"n": Metric("count", "n")})
    def ignore(model: ModelRef) -> dict:
        """Never reads its model.

        Args:
            model: a model.
        """
        return {"n": 1}

    _size_op()
    assert call("measure.fakeignore", model="ghost").ok
    env = call("measure.fakebox", model="ghost")
    assert env.error.code == "E_REF_NOT_FOUND" and "ghost" in env.error.msg
    env = call("measure.fakebox", model="ghost.stl")
    assert env.error.code == "E_REF_NOT_FOUND"


def test_feature_ids_count_the_stored_features(reg: Registry, ws: Workspace) -> None:
    seen: list[str] = []

    @op("part.fakefillet", version="1.0.0", returns={"n": Metric("count", "n")}, produces="mesh")
    def fillet(ctx: Ctx, model: ModelRef) -> dict:
        """Record the feature id.

        Args:
            model: the model.
        """
        seen.append(ctx.feature)
        return {"n": 1}

    cube, _ = fixture_model("cube")
    labels = sorted(cube.names.items())
    table = NameTable({labels[0][0]: "fakefillet1.blend", labels[1][0]: "fakefillet2.blend", labels[2][0]: "x.y"})
    ws.save(cube.evolve(names=table), "plate", op="t", result=None)
    call("part.fakefillet", model="plate")
    call("part.fakefillet", model="plate", feature="round")
    call("part.fakefillet", model="fixture:cube")
    assert seen == ["fakefillet3", "round", "fakefillet1"]


def test_ctx_files_and_indexes_live_in_the_workspace(reg: Registry, ws: Workspace) -> None:
    @op("slice.fakeslice", version="1.0.0", returns={"n": Metric("count", "slices so far")})
    def fakeslice(ctx: Ctx, model: str = "plate") -> Result:
        """Keep an index entry and write files.

        Args:
            model: a model name.
        """
        index = ctx.index("slices")
        index.put(model, {"rid": ctx.rid})
        gcode = ctx.out_path("plate", "gcode")
        gcode.write_text("G1\n", encoding="utf-8")
        return Result(data={"n": len(list(index.keys()))}, files={"gcode": ctx.workspace.rel(gcode)})

    env = call("slice.fakeslice")
    assert env.data == {"n": 1} and env.files == {"gcode": f".cadforai/out/r-{env.id[2:]}-plate.gcode"}
    assert ws.index("slices").get("plate") == {"rid": env.id}
    detached = Ctx(op="slice.x")
    for method, args in (("out_path", ("a", "b")), ("artifact", ("a", {})), ("index", ("a",))):
        with pytest.raises(NotImplementedError, match="no workspace"):
            getattr(detached, method)(*args)
    attached = Ctx(op="slice.x", workspace=ws, rid="r:00c0ffee")
    assert attached.artifact("note", b"hi", "txt") == ".cadforai/out/r-00c0ffee-note.txt"


def test_heavy_in_process_calls_hold_a_cpu_slot(
    reg: Registry, ws: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cad_for_ai.runner import lease

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))  # private lease files
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "local"))

    def unavailable() -> None:
        raise NotImplementedError("no pool in this test")

    monkeypatch.setattr("cad_for_ai.runner.pool.get_pool", unavailable)
    held: list[object] = []

    @op("fe.fakesolve", version="1.0.0", returns={"n": Metric("count", "cpus")}, cost="heavy")
    def solve(ctx: Ctx) -> dict:
        """Report the CPUs held.

        Args:
        """
        held.append((lease.held_cpus(), ctx.cpus))
        return {"n": len(ctx.cpus)}

    env = call("fe.fakesolve")
    assert env.ok, env.error
    cpus, ctx_cpus = held[0]  # type: ignore[misc]
    assert cpus is not None and tuple(cpus) == ctx_cpus
    assert lease.held_cpus() is None  # released after the call


def test_confined_calls_refuse_files_outside_the_workspace(reg: Registry, ws: Workspace, tmp_path: Path) -> None:
    _size_op()
    outside = _stl(tmp_path / "far.stl", 2.0)
    assert call("measure.fakebox", model=outside.as_posix()).data["x_mm"] == 2  # the CLI and Python read it
    with confined():
        env = call("measure.fakebox", model=outside.as_posix())
        assert env.error.code == "E_PATH_OUTSIDE"
        _stl(ws.root / "near.stl", 3.0)
        assert call("measure.fakebox", model="near.stl").data["x_mm"] == 3


def test_stored_results_carry_key_params_and_deps(reg: Registry, ws: Workspace) -> None:
    _size_op()
    env = call("measure.fakebox", model="fixture:cube:size_mm=12")
    raw = (ws.state / "results" / f"r-{env.id[2:]}.json").read_text(encoding="utf-8")
    assert raw.startswith('{"key":"')
    stored = json.loads(raw)
    assert stored["params"] == {"model": "fixture:cube:size_mm=12"} and stored["deps"] == {}
    assert stored["id"] == env.id and stored["key"].startswith(env.id[2:])


@pytest.mark.brep
def test_crosscheck_compares_the_brep_with_its_tessellation(reg: Registry, ws: Workspace) -> None:
    """A B-rep sphere r10 has V = 4000 pi / 3 = 4188.790 mm3; its tessellation at the 0.01 mm chord tolerance is
    smaller by about 0.1 % (section 8.1: |volume_delta_pct| <= 0.2). A declared band of 1e-6 relative flags the
    difference; a band of 0.5 % on the mesh run does not."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    @op("measure.fakevolume", version="1.0.0", returns={"volume_mm3": Metric("mm3", "volume")})
    def volume(ctx: Ctx, model: SolidIn, mesh_rel: float = 1e-6) -> Result:
        """Volume on the given kernel.

        Args:
            model: the solid.
            mesh_rel: relative accuracy declared for meshes.
        """
        loaded = ctx.load(model)
        if loaded.kind == "brep":
            props = GProp_GProps()
            BRepGProp.VolumeProperties_s(loaded.solid(), props)
            return Result(data={"volume_mm3": props.Mass()}, accuracy={"rel": 1e-9})
        return Result(data={"volume_mm3": loaded.volume_mm3()}, accuracy={"rel": mesh_rel})

    plain = call("measure.fakevolume", model="fixture:sphere:kernel=brep")
    assert plain.result.data["volume_mm3"] == pytest.approx(4000 * 3.141592653589793 / 3, rel=1e-6)
    assert plain.warn == []
    checked = call("measure.fakevolume", model="fixture:sphere:kernel=brep", crosscheck=True)
    assert [w["code"] for w in checked.warn] == ["W_CROSSCHECK_MISMATCH"]
    assert "volume_mm3" in checked.warn[0]["msg"] and checked.summary.endswith("(kernels disagree)")
    assert checked.id != plain.id
    loose = call("measure.fakevolume", model="fixture:sphere:kernel=brep", mesh_rel=0.005, crosscheck=True)
    assert loose.warn == []
    mesh = call("measure.fakevolume", model="fixture:sphere", crosscheck=True)
    assert mesh.warn == []  # a mesh input has no second kernel to compare with


@pytest.mark.brep
def test_load_converts_between_kinds(reg: Registry, ws: Workspace) -> None:
    """Section 2.4: brep -> mesh tessellates with W_AUTO_TESSELLATED, brep or mesh -> surface (anything with
    triangles), mesh -> brep is refused with E_KERNEL_MISMATCH."""
    from cad_for_ai.core.errors import CadError

    ctx = Ctx(op="measure.x", workspace=ws)
    brep = ctx.load("fixture:cube:kernel=brep")
    assert brep.kind == "brep"
    assert ctx.load(brep, "mesh").kind == "mesh"
    assert [w["code"] for w in ctx.warnings] == ["W_AUTO_TESSELLATED"]
    assert ctx.load(brep, "surface").kind == "surface"
    assert ctx.load("fixture:cube", "surface").kind == "surface"
    with pytest.raises(CadError) as info:
        ctx.load("fixture:cube", "brep")
    assert info.value.code == "E_KERNEL_MISMATCH" and "model.convert" in (info.value.fix or "")
