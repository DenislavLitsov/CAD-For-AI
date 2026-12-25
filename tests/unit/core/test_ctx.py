"""Ctx in-process (section 4.5): load of fixtures and in-memory models, produced models and default names (4.11),
warn, progress and check_cancel, map, tmpdir, cpus and a deterministic rng; the workspace-backed parts say which
milestone brings them. Fixture loading uses the kernel's base fixtures (fixture:cube is a 10 mm mesh cube)."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from cad_for_ai import call
from cad_for_ai.core.ctx import Ctx, default_name, sanitize_name
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef, PlaneSpec, PosLength


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry


def test_load_fixture_and_produce_a_model(reg: Registry) -> None:
    @op("model.fakecopy", version="1.0.0", returns={"volume_mm3": Metric("mm3", "volume")}, produces="mesh")
    def copy(ctx: Ctx, model: ModelRef) -> Result:
        """Load a model and return it as the produced model.

        Args:
            model: any model ref.
        """
        loaded = ctx.load(model, "mesh")
        lo, hi = loaded.bbox()
        volume = (hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2])
        return Result(data={"volume_mm3": volume}, models={"out": loaded})

    env = call("model.fakecopy", model="fixture:cube")
    assert env.ok, env.error
    assert env.data == {"volume_mm3": 1000}  # 10 mm cube
    # The out model keeps the input's (fixture) name and is saved as its first version: models carry "name@vN"
    # (4.7 "models": {"out": "bracket@v6"}; 4.1 save returns "name@vN"); each test has a fresh workspace.
    assert env.models == {"out": "cube@v1"}
    assert env.model().kind == "mesh"
    env = call("model.fakecopy", model="fixture:cube", save_as="block")
    assert env.models == {"out": "block@v1"}


def test_default_names() -> None:
    assert default_name("mesh.box", "box1", None, None) == "box1"
    assert default_name("mesh.box", "box1", "lid", None) == "lid"
    assert default_name("part.fillet", "fillet1", None, "bracket@v3") == "bracket"
    assert default_name("print.pip_hinge", "hinge1", None, None, "add_a") == "hinge1-add_a"
    assert default_name("io.read", "read1", None, "parts/My Part.STL") == "my_part"


def test_a_long_name_does_not_swallow_what_is_added_to_it() -> None:
    """Names have at most 64 characters. "<input>-topology" was cut at the end and became the name of the input."""
    long = "b" * 64
    assert default_name("opt.topology", "topology1", None, long, derived=True) == "b" * 55 + "-topology"
    roles = {default_name("gen.enclosure", "enclosure1", long, None, role) for role in ("out", "base", "lid")}
    assert roles == {long, "b" * 59 + "-base", "b" * 60 + "-lid"}
    assert sanitize_name("3D Part") == "m3d_part"
    assert len(sanitize_name("x" * 100)) == 64


def test_warn_progress_cancel_and_timeout() -> None:
    seen: list[tuple[float, str]] = []
    cancel = threading.Event()
    ctx = Ctx(op="calc.x", on_progress=lambda f, n: seen.append((f, n)), cancel=cancel)
    ctx.warn("W_ESTIMATE", "an estimate", value=3)
    assert ctx.warnings == [{"code": "W_ESTIMATE", "msg": "an estimate", "value": 3}]
    with pytest.raises(CadError):
        ctx.warn("E_NOT_A_WARNING", "x")
    ctx.progress(2.0, "clamped")
    assert seen == [(1.0, "clamped")]
    cancel.set()
    with pytest.raises(CadError) as info:
        ctx.progress(0.5)
    assert info.value.code == "E_CANCELLED"
    late = Ctx(op="calc.y", deadline=0.0)
    with pytest.raises(CadError) as info:
        late.check_cancel()
    assert info.value.code == "E_TIMEOUT"


def test_map_tmpdir_cpus_and_rng() -> None:
    ctx = Ctx(op="calc.x", cpus=(0, 1), key="abc")
    assert ctx.map(lambda x: x * x, range(10)) == [x * x for x in range(10)]
    assert ctx.map(lambda x: x + 1, [], threads=4) == []
    path = ctx.tmpdir()
    (path / "f.txt").write_text("x", encoding="utf-8")
    ctx.cleanup()
    assert not path.exists()
    assert Ctx(op="calc.x").cpus
    a = Ctx(op="calc.x", key="k1").rng.integers(0, 1_000_000, 3).tolist()
    b = Ctx(op="calc.x", key="k1").rng.integers(0, 1_000_000, 3).tolist()
    c = Ctx(op="calc.x", key="k2").rng.integers(0, 1_000_000, 3).tolist()
    assert a == b != c


def test_detached_ctx_says_how_to_get_a_workspace(reg: Registry) -> None:
    """A Ctx built by hand has no workspace: workspace-backed members say how to get one (the runtime's calls), and
    the texts name no internal milestone (public output never points at the design documents)."""
    ctx = Ctx(op="calc.x")
    with pytest.raises(NotImplementedError, match="cad_for_ai.call"):
        ctx.load("bracket@v3")
    with pytest.raises(NotImplementedError, match="no workspace"):
        ctx.out_path("x", "csv")
    with pytest.raises(NotImplementedError, match="no workspace"):
        ctx.artifact("x", {})
    with pytest.raises(NotImplementedError, match="no workspace") as info:
        ctx.index("slices")
    assert "WP-" not in str(info.value)
    with pytest.raises(NotImplementedError, match="process pool"):
        ctx.submit("calc.x")
    with pytest.raises(CadError) as info:
        ctx.load("fixture:cube").kind  # noqa: B018
        ctx.load("fixture:cube", "brep")
    assert info.value.code == "E_KERNEL_MISMATCH"


def test_nested_call_counts_toward_the_callers_timeout(reg: Registry) -> None:
    @op("calc.fakeleaf", version="1.0.0", returns={"x_mm": Metric("mm", "x")})
    def leaf(ctx: Ctx, x_mm: PosLength = 1.0) -> dict:
        """A leaf.

        Args:
            x_mm: x.
        """
        assert ctx.deadline is not None
        return {"x_mm": x_mm}

    @op("calc.fakeroot", version="1.0.0", returns={"x_mm": Metric("mm", "x")}, cost="instant")
    def root(ctx: Ctx) -> dict:
        """A root.

        Args:
        """
        return {"x_mm": ctx.call("calc.fakeleaf", x_mm=2).data["x_mm"]}

    assert call("calc.fakeroot").data == {"x_mm": 2}


def test_plane_spec_values_are_selectors_with_and_without_a_model(reg: Registry, ws: object) -> None:
    """A PlaneSpec on an op without a `model` parameter (sketch.create's plane="xy") is always a selector (4.2, 4.9):
    ctx.entities resolves "xy", "plane:z=5", "xz" and "point(1,2,3)" without a model (Selection.model is None) to the
    frames of kernel.sections.plane_frame: xy origin 0 normal +z, plane:z=5 origin z 5, xz normal -y (the front
    view); "fixture:cube::plane(cube.top)" loads the 10 mm cube and gives its top face (origin z 10, normal +z).
    A workspace model named xy is neither read nor part of the key: the result id stays when a new version of xy is
    saved. Other selectors without a model are E_REF_SYNTAX."""
    from cad_for_ai.kernel.sections import plane_frame

    @op(
        "sketch.fakeplane",
        version="1.0.0",
        returns={
            "origin_z_mm": Metric("mm", "origin z of the plane"),
            "normal_y": Metric("factor", "y component of the normal"),
            "normal_z": Metric("factor", "z component of the normal"),
            "model_kind": Metric("str", "kind of the selection's model, or none"),
        },
    )
    def fakeplane(ctx: Ctx, plane: PlaneSpec = "xy") -> dict:
        """Read a sketch plane.

        Args:
            plane: the sketch plane.
        """
        sel = ctx.entities(plane)
        origin, _x_dir, normal = plane_frame(None, sel)
        kind = sel.model.kind if sel.model is not None else "none"
        return {"origin_z_mm": origin[2], "normal_y": normal[1], "normal_z": normal[2], "model_kind": kind}

    def run(plane: str | None = None) -> tuple[dict, str]:
        env = call("sketch.fakeplane") if plane is None else call("sketch.fakeplane", plane=plane)
        assert env.ok, env.error
        return env.data, env.id

    assert run()[0] == {"origin_z_mm": 0, "normal_y": 0, "normal_z": 1, "model_kind": "none"}
    assert run("plane:z=5")[0] == {"origin_z_mm": 5, "normal_y": 0, "normal_z": 1, "model_kind": "none"}
    assert run("xz")[0] == {"origin_z_mm": 0, "normal_y": -1, "normal_z": 0, "model_kind": "none"}
    assert run("fixture:cube::plane(cube.top)")[0] == {
        "origin_z_mm": 10,
        "normal_y": 0,
        "normal_z": 1,
        "model_kind": "mesh",
    }
    from cad_for_ai.testing import fixture_model

    store = ws  # the test's workspace (a model named xy lives there)
    store.save(fixture_model("cube")[0], "xy", op="t", result=None)  # type: ignore[attr-defined]
    data, first = run("xy")
    assert data["model_kind"] == "none"
    store.save(fixture_model("cube", size_mm=20)[0], "xy", op="t", result=None)  # type: ignore[attr-defined]
    assert run("xy")[1] == first  # the PlaneSpec "xy" never keys the call by the model named xy

    point = Ctx(op="sketch.x").entities("point(1,2,3)")
    assert point.kind == "point" and point.model is None and tuple(point.geometry["at_mm"]) == (1.0, 2.0, 3.0)
    with pytest.raises(CadError) as info:
        Ctx(op="sketch.x").entities("faces(type=plane)")
    assert info.value.code == "E_REF_SYNTAX"
