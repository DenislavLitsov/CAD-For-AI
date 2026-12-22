"""Per-user directories and fs ids (section 4.11, core/paths.py), the extension registration functions of section
7.2 (readers, writers, op loaders, slicers) and their records in the extension store, the taxonomy table of 2.1,
and the testing helpers polygon and approx."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

from cad_for_ai.core import paths, taxonomy, units
from cad_for_ai.core.extensions import (
    EXTENSION_KINDS,
    OpLoader,
    ReaderSpec,
    SlicerAdapter,
    WriterSpec,
    extension_owner,
    extension_records,
    forget_extension,
    lookup_extension,
    reader,
    record_extension,
    register_op_loader,
    register_slicer,
    writer,
)
from cad_for_ai.testing import approx, polygon


def test_fs_id_never_lets_a_colon_reach_the_filesystem() -> None:
    assert paths.fs_id("r:91ab03c4") == "r-91ab03c4"
    assert paths.fs_id("j:0123456789abcdef") == "j-0123456789abcdef"
    assert paths.fs_id("r-91ab03c4") == "r-91ab03c4"
    for bad in ("r:91ab", "r:../../x", "C:/x", "r:91AB03C4", ""):
        with pytest.raises(ValueError):
            paths.fs_id(bad)


def test_per_user_directories(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    if sys.platform.startswith("win"):
        monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
        assert paths.config_dir() == tmp_path / "Roaming" / "cadforai"
        assert paths.cache_dir() == tmp_path / "Local" / "cadforai" / "cache"
        assert paths.data_dir() == tmp_path / "Local" / "cadforai"
        assert paths.state_dir() == tmp_path / "Local" / "cadforai" / "state"
    elif sys.platform == "darwin":
        home = Path.home()
        assert paths.cache_dir() == home / "Library" / "Caches" / "cadforai"
        assert paths.state_dir() == home / "Library" / "Application Support" / "cadforai" / "state"
    else:
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
        monkeypatch.setenv("XDG_CONFIG_HOME", "relative/ignored")
        assert paths.cache_dir() == tmp_path / "cache" / "cadforai"
        assert paths.config_dir() == Path.home() / ".config" / "cadforai"


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_directory_table_per_os(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform: str) -> None:
    monkeypatch.setattr(paths.sys, "platform", platform)
    monkeypatch.setenv("APPDATA", str(tmp_path / "A"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "L"))
    for var in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
        monkeypatch.setenv(var, str(tmp_path / var))
    got = {name: getattr(paths, f"{name}_dir")() for name in ("config", "cache", "data", "state")}
    if platform == "win32":
        expected = {
            "config": tmp_path / "A" / "cadforai",
            "cache": tmp_path / "L" / "cadforai" / "cache",
            "data": tmp_path / "L" / "cadforai",
            "state": tmp_path / "L" / "cadforai" / "state",
        }
    elif platform == "darwin":
        support = Path.home() / "Library" / "Application Support" / "cadforai"
        expected = {
            "config": support,
            "cache": Path.home() / "Library" / "Caches" / "cadforai",
            "data": support,
            "state": support / "state",
        }
    else:
        expected = {
            "config": tmp_path / "XDG_CONFIG_HOME" / "cadforai",
            "cache": tmp_path / "XDG_CACHE_HOME" / "cadforai",
            "data": tmp_path / "XDG_DATA_HOME" / "cadforai",
            "state": tmp_path / "XDG_STATE_HOME" / "cadforai",
        }
    assert got == expected


def test_tests_never_touch_the_real_per_user_directories(tmp_path_factory: pytest.TempPathFactory) -> None:
    """tests/conftest.py gives every test fresh per-user directories (section 12.2 isolation): config, cache (the
    manifests and CPU-slot lock files of tests that use the real REGISTRY), data (the default workspace) and state
    all lie below pytest's temporary directory, and the workspace is the test's own."""
    import os

    from cad_for_ai.core.workspace import Workspace

    base = os.path.normcase(os.path.abspath(tmp_path_factory.getbasetemp()))

    def inside(path: Path) -> bool:
        return os.path.commonpath([os.path.normcase(os.path.abspath(path)), base]) == base

    for directory in (paths.config_dir(), paths.cache_dir(), paths.data_dir(), paths.state_dir()):
        assert inside(directory), directory
    assert inside(Workspace.find().root)


def test_posix_rel(tmp_path: Path) -> None:
    assert paths.posix_rel(tmp_path / "a" / "b.stl", tmp_path) == "a/b.stl"
    assert "\\" not in paths.posix_rel(tmp_path / "x", tmp_path.parent)


def test_reader_writer_and_loader_records() -> None:
    @reader("fakefmtx", exts=[".FXA", "fxb"], produces=["mesh"], units="none")
    def read_fake(path: Path, *, units: str | None, ctx: object) -> None:
        return None

    @writer("fakefmtx", exts=[".fxa"], accepts=["mesh", "surface"])
    def write_fake(model: object, path: Path, **opts: object) -> dict:
        return {}

    def load(path: Path) -> None:
        return None

    register_op_loader("*.fakeops.json", load)  # type: ignore[arg-type]
    try:
        spec = lookup_extension("reader", ".fxa")
        assert isinstance(spec, ReaderSpec)
        assert spec.exts == (".fxa", ".fxb")
        assert lookup_extension("reader", "fakefmtx") is spec
        assert extension_owner("reader", ".fxb") == __name__
        assert isinstance(lookup_extension("writer", ".fxa"), WriterSpec)
        loader = lookup_extension("op_loader", "*.fakeops.json")
        assert isinstance(loader, OpLoader) and loader.module == __name__
        assert units.unit_info("mm") is lookup_extension("unit", "mm")  # built-in units are recorded too
        kinds = {kind for kind, _, _ in extension_records()}
        assert {"reader", "writer", "op_loader", "code", "unit"} <= kinds <= set(EXTENSION_KINDS)
        with pytest.raises(ValueError):
            record_extension("nonsense", "x", 1)
        with pytest.raises(TypeError):
            reader("fakefmty", exts=".x", produces=["mesh"], units="none")
    finally:
        for kind, key in (("reader", ".fxa"), ("reader", ".fxb"), ("reader", "fakefmtx"), ("writer", ".fxa")):
            forget_extension(kind, key)
        forget_extension("writer", "fakefmtx")
        forget_extension("op_loader", "*.fakeops.json")


def test_register_slicer_records_a_tool() -> None:
    @register_slicer
    class FakeSlicer(SlicerAdapter):
        name = "fakeslicer"

    try:
        assert lookup_extension("tool", "fakeslicer") is FakeSlicer
    finally:
        forget_extension("tool", "fakeslicer")
    with pytest.raises(TypeError):
        register_slicer(int)  # type: ignore[arg-type]


def test_taxonomy_table() -> None:
    namespaces = [row.namespace for row in taxonomy.TAXONOMY]
    shipped = "io model sketch part sheet draw mesh sdf gen print asm calc std fit measure check slice gcode fe design"
    shipped += " report view meta ws viewer"
    additional = "cam nest arch asset scan frame route mold flatten opt cost ecad"
    assert namespaces == shipped.split() + additional.split()
    assert {taxonomy.BY_NAMESPACE[ns].status for ns in additional.split()} == {"ship"}
    assert taxonomy.BY_NAMESPACE["sheet"].status == "basic"
    assert taxonomy.BY_NAMESPACE["fe"].status == "ship"
    assert taxonomy.BY_NAMESPACE["meta"].domain == taxonomy.BY_NAMESPACE["ws"].domain


def test_polygon_formulas_and_approx() -> None:
    hexagon = polygon(6)
    assert hexagon.area_mm2(1.0) == approx(3 * math.sqrt(3) / 2)  # n/2 r^2 sin(2 pi/n)
    assert hexagon.perimeter_mm(1.0) == approx(6.0)  # 2 n r sin(pi/n)
    assert hexagon.cylinder_mm3(1.0, 2.0) == approx(3 * math.sqrt(3))
    assert polygon(4096).area_mm2(10.0) == approx(math.pi * 100, rel=1e-5)
    with pytest.raises(ValueError):
        polygon(2)
