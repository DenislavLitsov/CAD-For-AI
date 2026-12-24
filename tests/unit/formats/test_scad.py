"""Unit tests of lib/formats/scad.py: the OpenSCAD adapter's argument list, -D literals, output judgement and the
missing-tool error. Live runs carry the `tool` marker (tests/ops/io/test_read.py)."""

from __future__ import annotations

from pathlib import Path
from types import MappingProxyType

import pytest

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.tools import ToolRun
from cad_for_ai.lib.formats import scad


def test_scad_literals() -> None:
    """Numbers as written, booleans true/false, strings as quoted literals; NaN is rejected."""
    assert scad.scad_value(10) == "10"
    assert scad.scad_value(2.5) == "2.5"
    assert scad.scad_value(True) == "true"
    assert scad.scad_value('a "b"') == '"a \\"b\\""'
    with pytest.raises(CadError) as info:
        scad.scad_value(float("nan"))
    assert info.value.code == "E_PARAM_RANGE"


def test_argv_is_a_list_with_sorted_definitions(tmp_path: Path) -> None:
    """argv: -o <workdir>/out.3mf, one -D per parameter (sorted), the source last; never a shell string."""
    args = scad.OpenScad().argv({"source": Path("C:/x/cube.scad"), "params": {"s": 10, "a": "t"}}, tmp_path)
    assert args[:2] == ["-o", str(tmp_path / "out.3mf")]
    assert args[2:6] == ["-D", 'a="t"', "-D", "s=10"]
    assert args[-1] == str(Path("C:/x/cube.scad"))


def test_collect_judges_by_output(tmp_path: Path) -> None:
    """An empty or missing output is E_TOOL_NO_OUTPUT (exit 0) or the data file's code (exit 1, E_TOOL_FAILED)."""
    log = tmp_path / "run.log"
    log.write_text("", encoding="utf-8")
    run0 = ToolRun(0, 0.1, tmp_path, log, MappingProxyType({}))
    with pytest.raises(CadError) as info:
        scad.OpenScad().collect(run0, {"ext": "3mf"})
    assert info.value.code == "E_TOOL_NO_OUTPUT"
    run1 = ToolRun(1, 0.1, tmp_path, log, MappingProxyType({}))
    with pytest.raises(CadError) as info:
        scad.OpenScad().collect(run1, {"ext": "3mf"})
    assert info.value.code == "E_TOOL_FAILED"
    (tmp_path / "out.3mf").write_bytes(b"PK")
    assert scad.OpenScad().collect(run0, {"ext": "3mf"})["path"] == tmp_path / "out.3mf"


def test_bad_parameter_names(tmp_path: Path) -> None:
    """-D names must be identifiers (no injection of other options)."""
    src = tmp_path / "c.scad"
    src.write_text("cube(s);", encoding="utf-8")
    with pytest.raises(CadError) as info:
        scad.read_scad(src, ctx=Ctx(op="io.read"), params={"s; --x": 1})
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "params"


def test_missing_openscad_is_tool_missing(tmp_path: Path, ws: object) -> None:
    """With tools.openscad.exe naming a program that does not exist, reading a .scad raises E_TOOL_MISSING."""
    import json

    from cad_for_ai.core.workspace import Workspace

    root = Path(Workspace.find().root)
    (root / "cadforai.json").write_text(
        json.dumps({"cadforai": 1, "tools": {"openscad": {"exe": "no-such-openscad-program"}}}), encoding="utf-8"
    )
    src = tmp_path / "c.scad"
    src.write_text("cube(10);", encoding="utf-8")
    from cad_for_ai.core.config import load_settings

    ctx = Ctx(op="io.read", settings=load_settings(root), workspace=Workspace.find())
    with pytest.raises(CadError) as info:
        scad.read_scad(src, ctx=ctx)
    assert info.value.code == "E_TOOL_MISSING"


def test_source_files_follow_includes(tmp_path: Path) -> None:
    """The files a source reads besides itself: include <a.scad> (followed: it uses lib/b.scad), import("m.stl") and
    surface(file="h.dat"). They are cache dependencies. A missing include is one as well: OpenSCAD goes on without it,
    and the part is another one as soon as the file is there."""
    (tmp_path / "lib").mkdir()
    (tmp_path / "main.scad").write_text('include <a.scad>\ninclude <gone.scad>\nimport("m.stl");\n')
    (tmp_path / "a.scad").write_text('use <lib/b.scad>\nsurface(file = "h.dat");\n')
    for name in ("lib/b.scad", "m.stl", "h.dat"):
        (tmp_path / name).write_text("x")
    got = sorted(p.relative_to(tmp_path.resolve()).as_posix() for p in scad.source_files(tmp_path / "main.scad"))
    assert got == ["a.scad", "gone.scad", "h.dat", "lib/b.scad", "m.stl"]
