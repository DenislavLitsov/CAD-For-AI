"""Core issues fixed by the core steward in naming and caching: an op making another kind of model keeps the
input's name (fix-sketch/FS4, fix-part/C3, fix-measure-b/mb-3), a cache hit moves its save_as name back
(impl-pipeline/PIPE-2), file inputs keyed by path and content, and file dependencies recorded as missing
(fix-io/C1). Ops defined here are local (never cached), so the caching tests use a file plugin, like
test_cache_hits.py."""

from __future__ import annotations

import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest

from cad_for_ai.core.cache import ABSENT, dep_digest, file_dep
from cad_for_ai.core.ctx import Ctx, default_name, derives_kind
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.plugins.loader import load_file

R = {"n": Metric("count", "a count")}

PLUGIN = textwrap.dedent(
    '''
    """Cached test ops of the core steward's workspace tests."""

    from __future__ import annotations

    from pathlib import Path

    from cad_for_ai.plugin import Ctx, FileIn, Metric, ModelRef, PosLength, Result, op


    @op("x.stewardws.mark", version="1.0.0", produces="mesh", returns={"n": Metric("count", "a count")})
    def mark(ctx: Ctx, model: ModelRef, size_mm: PosLength = 10.0) -> Result:
        """Save the fixture box of the given size.

        Args:
            model: unused input.
            size_mm: the box size.
        """
        box = ctx.load(f"fixture:box:x_mm={size_mm},y_mm={size_mm},z_mm={size_mm}")
        return Result(data={"n": 1}, models={"out": box})


    @op("x.stewardws.size", version="1.0.0", returns={"n": Metric("count", "bytes read"), "name": Metric("str", "x")})
    def size(ctx: Ctx, path: FileIn) -> dict:
        """Report the file's size and stem.

        Args:
            path: the file.
        """
        p = Path(ctx.workspace.file_path(path))
        ctx.file_dep(p.with_suffix(".side"))
        return {"n": p.stat().st_size, "name": p.stem}
    '''
)


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry


def _plugin(folder: Path, stem: str) -> None:
    """Load the PLUGIN source as the file plugin x.<stem> (one stem per test: a plugin name loads once)."""
    path = folder / f"{stem}.py"
    path.write_text(PLUGIN.replace("x.stewardws.", f"x.{stem}."), encoding="utf-8")
    record = load_file(path)
    assert record.status == "ok", record.error


def test_derived_kinds_are_named_after_input_and_op() -> None:
    """A drawing, flat or sketch made from a solid is another artifact: "<input>-<op short>"; B-rep, mesh and surface
    are geometry of one part, so a conversion among them keeps the input's name (4.11 modifying ops)."""
    assert derives_kind("brep", "flat") and derives_kind("mesh", "sketch") and derives_kind("brep", "toolpath")
    assert not derives_kind("mesh", "brep") and not derives_kind("surface", "mesh") and not derives_kind("mesh", "mesh")
    assert default_name("sheet.unfold", "unfold1", None, "l_sheet", derived=True) == "l_sheet-unfold"
    assert default_name("sheet.unfold", "unfold1", "flat1", "l_sheet", derived=True) == "flat1"
    assert default_name("measure.silhouette", "silhouette1", None, "fixture:cube", derived=True) == "cube-silhouette"
    assert default_name("mesh.repair", "repair1", None, "parts/scan.stl") == "scan"


def test_an_op_making_another_kind_leaves_the_input_name_alone(reg: Registry, ws: Workspace) -> None:
    """fix-sketch/FS4, fix-part/C3: the flat or sketch made from model=blockb is saved as blockb-<op short>, so
    blockb still names the solid; an op returning the input's kind still saves a new version of blockb."""

    @op("measure.outlinefake", version="1.0.0", produces="sketch", returns=R)
    def outlinefake(ctx: Ctx, model: MeshIn) -> Result:
        """A square sketch from a solid.

        Args:
            model: the solid.
        """
        ctx.load(model, "mesh")
        lines = [((0, 0), (10, 0)), ((10, 0), (10, 10)), ((10, 10), (0, 10)), ((0, 10), (0, 0))]
        ents = [{"id": f"e{i}", "type": "line", "p0": list(a), "p1": list(b)} for i, (a, b) in enumerate(lines)]
        return Result(data={"n": 1}, models={"out": SketchModel(entities=ents)})

    @op("measure.copyfake", version="1.0.0", produces="mesh", returns=R)
    def copyfake(ctx: Ctx, model: MeshIn) -> Result:
        """The solid moved by 1 mm.

        Args:
            model: the solid.
        """
        return Result(data={"n": 1}, models={"out": ctx.load(model, "mesh").translate((1.0, 0.0, 0.0))})

    from cad_for_ai import call as cad_call
    from cad_for_ai.kernel.fixtures import get_fixture

    box, _ = get_fixture("box")
    ws.save(box, "blockb", op="test", result=None)
    env = cad_call("measure.outlinefake", model="blockb")
    assert env.ok and env.models["out"] == "blockb-outlinefake@v1"
    assert ws.load("blockb").kind == "mesh"
    assert cad_call("measure.copyfake", model="blockb").models["out"] == "blockb@v2"


def test_a_cache_hit_moves_its_name_back(reg: Registry, ws: Workspace, tmp_path: Path) -> None:
    """impl-pipeline/PIPE-2: A (size 10), B (size 20), A again (a hit): the name boxy points at A's model again, as
    a fresh run would leave it, and the envelope names that version."""
    from cad_for_ai import call as cad_call

    _plugin(tmp_path, "stewardwsa")

    first = cad_call("x.stewardwsa.mark", model="fixture:cube", size_mm=10.0, save_as="boxy")
    second = cad_call("x.stewardwsa.mark", model="fixture:cube", size_mm=20.0, save_as="boxy")
    assert (first.models["out"], second.models["out"]) == ("boxy@v1", "boxy@v2")
    third = cad_call("x.stewardwsa.mark", model="fixture:cube", size_mm=10.0, save_as="boxy")
    assert third.ok and third.meta.get("cached") is True
    assert third.models["out"] == "boxy@v3"
    assert ws.resolve("boxy").hash == ws.resolve("boxy@v1").hash
    again = cad_call("x.stewardwsa.mark", model="fixture:cube", size_mm=10.0, save_as="boxy")
    assert again.models["out"] == "boxy@v3" and len(ws.models("boxy")) == 3  # nothing moved: no new version


def test_byte_identical_files_do_not_share_a_cache_entry(reg: Registry, ws: Workspace, tmp_path: Path) -> None:
    """fix-io/C1: a FileIn is keyed by path and content, so a.dat and b.dat with the same bytes report their own
    stem; a file recorded as missing (a.side) invalidates the hit once it is created."""
    from cad_for_ai import call as cad_call

    _plugin(tmp_path, "stewardwsb")

    root = Path(ws.root)
    (root / "a.dat").write_bytes(b"same bytes")
    (root / "b.dat").write_bytes(b"same bytes")
    a = cad_call("x.stewardwsb.size", path="a.dat")
    b = cad_call("x.stewardwsb.size", path="b.dat")
    assert (a.data["name"], b.data["name"]) == ("a", "b") and b.meta.get("cached") is not True
    assert cad_call("x.stewardwsb.size", path="a.dat").meta.get("cached") is True
    (root / "a.side").write_text("now here", encoding="utf-8")
    assert cad_call("x.stewardwsb.size", path="a.dat").meta.get("cached") is not True


def test_file_dependencies_can_be_absent(tmp_path: Path) -> None:
    """cache.file_dep records ABSENT for a missing file; dep_digest gives ABSENT while it stays missing and the
    sha256 once it exists (so the recorded dependency no longer matches)."""
    path = tmp_path / "x.side"
    key, digest = file_dep(path)
    assert key == "file:" + path.resolve().as_posix() and digest == ABSENT
    assert dep_digest(key) == ABSENT
    path.write_text("units: in", encoding="utf-8")
    assert dep_digest(key) == file_dep(path)[1] != ABSENT
