"""OpenSCAD sources (section 8.2): the ToolAdapter `openscad` (requirement tool:openscad) runs
`openscad -o out.3mf -D k=v ... file.scad` in an isolated work directory, then the 3MF reader reads the result.

OpenSCAD sources are unitless and read as mm (2.7); units= scales them. -D values: numbers as written, booleans as
true/false, strings as OpenSCAD string literals. Builds without 3MF export (no lib3mf) are retried once with an STL
output. Exit codes and quirks are data (data/tools/openscad.json). Without OpenSCAD the read raises E_TOOL_MISSING.
The files a source includes, uses or imports are cache dependencies of the read (source_files).
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import reader
from cad_for_ai.core.tools import ToolAdapter, ToolRun, register_tool, run_tool
from cad_for_ai.lib.formats import sidecar

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.model import Model

__all__ = ["OpenScad", "read_scad", "scad_value", "source_files"]

_NAME_RE = re.compile(r"[A-Za-z_$][A-Za-z0-9_]*")
_DEFAULT_TIMEOUT_S = 600.0


def scad_value(value: Any) -> str:
    """An OpenSCAD literal for a -D definition: numbers as written, true/false, strings quoted and escaped."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise CadError("E_PARAM_RANGE", f"-D value {value!r} is not finite", "pass finite numbers", param="params")
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=True)
    raise CadError(
        "E_PARAM_TYPE",
        f"-D values are numbers, booleans or strings, not {type(value).__name__}",
        "pass params={'name': 10}",
        param="params",
    )


@register_tool
class OpenScad(ToolAdapter):
    """OpenSCAD's command line: render a .scad file to 3MF (or STL) with -D parameter definitions."""

    name = "openscad"
    data_file = "tools/openscad.json"
    executables = ("openscad", "openscad-nightly")
    install_paths = (
        "%PROGRAMFILES%/OpenSCAD/openscad.exe",
        "%PROGRAMFILES%/OpenSCAD (Nightly)/openscad.exe",
        "/Applications/OpenSCAD.app/Contents/MacOS/OpenSCAD",
        "/usr/bin/openscad",
        "/usr/local/bin/openscad",
        "/snap/bin/openscad",
    )
    version_args = ("--version",)
    version_pattern = r"(\d{4}\.\d{1,2}(?:\.\d+)?|\d+\.\d+(?:\.\d+)?)"

    def argv(self, job: Any, workdir: Path) -> list[str]:
        """-o <workdir>/out.<ext>, one -D per parameter (sorted), then the source (absolute)."""
        out = Path(workdir) / f"out.{job.get('ext', '3mf')}"
        args = ["-o", str(out)]
        for key, value in sorted(dict(job.get("params") or {}).items()):
            args += ["-D", f"{key}={scad_value(value)}"]
        args.append(str(job["source"]))
        return args

    def collect(self, run: ToolRun, job: Any) -> Mapping[str, Any]:
        """Success is an output file that is not empty; else the data file's exit code or E_TOOL_NO_OUTPUT."""
        out = Path(run.workdir) / f"out.{job.get('ext', '3mf')}"
        if out.is_file() and out.stat().st_size > 0:
            return {"path": out, "ext": job.get("ext", "3mf")}
        if run.returncode != 0:
            self.fail(run, "OpenSCAD reported an error")
        self.fail(run, "OpenSCAD wrote no model (does the source create a 3D object?)", code="E_TOOL_NO_OUTPUT")


def _check_params(params: Mapping[str, Any]) -> dict[str, Any]:
    bad = [k for k in params if not isinstance(k, str) or not _NAME_RE.fullmatch(k)]
    if bad:
        raise CadError(
            "E_PARAM_RANGE",
            f"-D names must be OpenSCAD identifiers: {bad[:3]}",
            "name parameters like the variables of the .scad file",
            param="params",
        )
    for value in params.values():
        scad_value(value)
    return dict(params)


@reader("scad", exts=(".scad",), produces=("mesh", "surface", "asm"), units="none")
def read_scad(path: Path, *, units: str | None = None, ctx: Ctx | None = None, **opts: Any) -> Model:
    """Render a .scad source with OpenSCAD (tool:openscad) and read the result; opts params = -D definitions."""
    from cad_for_ai.core.ctx import Ctx as _Ctx
    from cad_for_ai.lib.formats import threemf
    from cad_for_ai.lib.formats.meshfmt import record_files

    path = Path(path)
    params = _check_params(dict(opts.get("params") or {}))
    run_ctx = ctx if ctx is not None else _Ctx(op="io.read")
    run_ctx.require("tool:openscad")
    sources = source_files(path)
    _refuse_a_source_apart(path, sources)
    record_files(ctx, sources)  # include/use/import files: editing one re-runs io.read (4.12)
    adapter = OpenScad()
    remaining = run_ctx.remaining_s() if hasattr(run_ctx, "remaining_s") else None
    timeout = float(remaining) if remaining else _DEFAULT_TIMEOUT_S
    job = {"source": path.resolve(), "params": params, "ext": "3mf"}
    try:
        result, _run = run_tool(adapter, job, ctx=run_ctx, timeout_s=timeout)
    except CadError as exc:
        if exc.code != "E_TOOL_NO_OUTPUT":
            raise
        job = {**job, "ext": "stl"}  # an OpenSCAD build without 3MF export (no lib3mf)
        remaining = run_ctx.remaining_s() if hasattr(run_ctx, "remaining_s") else None
        result, _run = run_tool(adapter, job, ctx=run_ctx, timeout_s=float(remaining) if remaining else timeout)
    name = sidecar.display_name(path)
    produced = Path(result["path"])
    if result.get("ext") == "stl":
        from cad_for_ai.lib.formats import meshfmt

        u = sidecar.resolve_units(units, declared="mm", declared_source="native", ctx=ctx)
        model = meshfmt.read_stl(produced, units=u.unit, ctx=None, sidecar=False, **_pass(opts))
        meta = {**dict(model.meta), "format": "scad", "source": name, "units_source": u.source}
        return model.evolve(meta=meta, provenance=meshfmt.provenance("scad", u))
    pkg = threemf.parse_package(produced)
    pkg.record = None
    return threemf.model_from_package(
        pkg, name=name, units=units, ctx=ctx, opts={**_pass(opts), "units_source": "native"}, fmt="scad"
    )


def _refuse_a_source_apart(path: Path, sources: list[Path]) -> None:
    """OpenSCAD looks for the files that a source names beside the source. One that a check has written lies in a place
    apart, where the files of the project are not. (That a source of the project names a file which the check has
    written, Ctx.file_dep notices.)"""
    from cad_for_ai.core import check_files, workspace

    ws = workspace.current()
    for file in sources if ws is not None and ws.private else ():
        named = check_files.in_project(ws, file)
        there = check_files.seen(ws, named)
        if file not in (named, there) and there.is_file():
            did = f"looks there for {ws.rel(named)}, which it names"
            check_files.refuse(ws, check_files.in_project(ws, path), did, "OpenSCAD")


def _pass(opts: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in opts.items() if k in ("feature", "as_kind", "heal")}


_INCLUDE_RE = re.compile(r"^\s*(?:include|use)\s*<([^>]+)>", re.MULTILINE)
_FILE_ARG_RE = re.compile(r"\b(?:import|surface)\s*\(\s*(?:file\s*=\s*)?\"((?:[^\"\\]|\\.)*)\"")
_MAX_SOURCES = 256


def source_files(path: Path) -> list[Path]:
    """The files an OpenSCAD source reads besides itself, or looks for in vain, next to the file that names them:
    include <...> and use <...> (followed recursively) and the file arguments of import() and surface(). Library
    folders (OPENSCADPATH) are not searched; comments are not parsed, so a commented-out include may be listed
    (harmless: a dependency)."""
    seen: set[Path] = set()
    out: list[Path] = []
    todo = [Path(path)]
    while todo and len(out) < _MAX_SOURCES:
        src = todo.pop()
        try:
            text = src.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        found = [(m.group(1), True) for m in _INCLUDE_RE.finditer(text)]
        found += [(m.group(1), False) for m in _FILE_ARG_RE.finditer(text)]
        for name, follow in found:
            target = (src.parent / name.strip()).resolve()
            if target in seen or target.is_dir():
                continue
            seen.add(target)
            out.append(target)
            if follow:
                todo.append(target)
    return out
