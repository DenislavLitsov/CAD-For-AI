"""io.write: write a model to a file in the workspace (section 8.2).

The format comes from format= or the path's extension; writers are registered with @writer (lib/formats/*). A
B-rep written to a mesh format is tessellated at tol_mm / angle_deg (method tess, accuracy.abs_mm = the chord
tolerance used); a sheet-metal B-rep writes its thickened solid unless sheet="shell"; an assembly written to a
single-mesh format is merged at its home pose. Names, tags and intents persist: inside 3MF and glTF, as XCAF face
names plus a sidecar for STEP, and in a sidecar <file>.cadforai.json for the other formats (sidecar=false skips it
and deletes the sidecar an earlier write left next to the file: it would describe the old content). format= that
contradicts the extension warns W_IO_FORMAT_MISMATCH (readers pick the format by extension).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_error
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, FileOut, ModelRef, PosLength

__all__ = ["write"]

register_error(
    "W_IO_FORMAT_MISMATCH",
    exit=0,
    fix="name the file with the extension of its format (io.read picks the format by extension)",
    doc="io.write format= contradicts the file extension",
)

_MESH_FORMATS_FIX = "write meshes as stl, 3mf, obj, ply, off or glb; B-reps as step, iges or brep; 2D as dxf or svg"


def _target(ctx: Ctx, path: str) -> tuple[Path, str]:
    """(absolute target path, workspace-relative POSIX path) of a FileOut, confined to the workspace."""
    try:
        ws = ctx.workspace
    except NotImplementedError:
        target = Path(path).resolve()
        return target, target.as_posix()
    try:
        target = Path(ws.path_in(path))
    except CadError as exc:
        if exc.code != "E_PATH_OUTSIDE":
            raise
        inside = f"out/{Path(path).name or 'model'}"
        raise CadError(
            "E_PATH_OUTSIDE",
            f"{Path(path).as_posix()} lies outside the workspace; io.write writes inside it only",
            f"write inside the workspace, e.g. path={inside}",
            param="path",
            retry={"path": inside},
        ) from exc
    return target, ws.rel(target)


def _warn_mismatch(ctx: Ctx, spec: Any, target: Path, format: str | None) -> None:
    """W_IO_FORMAT_MISMATCH when format= names another format than the file's extension."""
    suffix = target.suffix.lower()
    if not format or not suffix or suffix in tuple(spec.exts):
        return
    ctx.warn(
        "W_IO_FORMAT_MISMATCH",
        f"wrote {spec.fmt} into {target.name}: io.read takes {suffix} files as another format (pass format="
        f"{spec.fmt} when reading it, or name it {target.stem}{spec.exts[0]})",
        format=spec.fmt,
        extension=suffix,
    )


def _shell_surface(model: Any, tol_mm: float, angle_deg: float) -> Any:
    """The reference shell of a sheet-metal B-rep as a surface (sheet="shell" for mesh formats)."""
    from cad_for_ai.lib.formats import step

    return step.shell_surface(model, tol_mm, angle_deg)


def _accepted(ctx: Ctx, model: Any, spec: Any, tol_mm: float, angle_deg: float, sheet: str) -> tuple[Any, str, dict]:
    """(model of a kind the writer accepts, method, accuracy)."""
    from cad_for_ai.lib.formats import meshfmt

    kind = model.kind
    exact = {"mesh": "exact_mesh", "surface": "exact_mesh", "pointcloud": "exact_mesh", "brep": "exact_brep"}
    if kind in spec.accepts:
        if kind == "asm" and "brep" not in spec.accepts and meshfmt.asm_has_brep(model):
            return model, "tess", {"abs_mm": float(tol_mm)}  # the writer tessellates the B-rep parts (3MF)
        if kind == "asm":
            return model, "exact_brep" if meshfmt.asm_has_brep(model) else "exact_mesh", {"rel": 1e-9}
        return model, exact.get(kind, "analytic"), {"rel": 1e-9}
    if kind == "brep" and ("mesh" in spec.accepts or "surface" in spec.accepts):
        from cad_for_ai.kernel.convert import to_mesh

        if sheet == "shell" and getattr(model, "sheet", None) is not None:
            mesh = _shell_surface(model, tol_mm, angle_deg)
        else:
            max_tris = int(getattr(ctx.settings, "max_tris", 5_000_000))
            mesh = to_mesh(model, tol_mm=tol_mm, angle_deg=angle_deg, max_tris=max_tris, ctx=ctx)
        tess = getattr(mesh.provenance, "tess", None) or {}
        return mesh, "tess", {"abs_mm": float(tess.get("tol_mm", tol_mm))}
    if kind == "asm" and ("mesh" in spec.accepts or "brep" in spec.accepts):
        target = "mesh" if "mesh" in spec.accepts else "brep"
        merged = meshfmt.convert_kind(model, target, ctx=ctx, tol_mm=tol_mm, angle_deg=angle_deg)
        if target == "mesh" and meshfmt.asm_has_brep(model):
            tess = getattr(merged.provenance, "tess", None) or {}
            return merged, "tess", {"abs_mm": float(tess.get("tol_mm", tol_mm))}
        return merged, exact.get(target, "exact_mesh"), {"rel": 1e-9}
    if kind in ("sketch", "flat") and ({"sketch", "flat"} & set(spec.accepts)):
        other = "flat" if kind == "sketch" else "sketch"
        return meshfmt.convert_kind(model, other, ctx=ctx, tol_mm=tol_mm, angle_deg=angle_deg), "analytic", {}
    last = ctx.exact_version(model) if "brep" in spec.accepts and kind in ("mesh", "surface") else None
    raise CadError(
        "E_KERNEL_MISMATCH",
        f"{spec.fmt} files hold {', '.join(spec.accepts)}; the model is a {kind}",
        (f"write {last}, the last exact version (later changes are not in it), convert" if last else "convert")
        + " it first (model.convert), or "
        + _MESH_FORMATS_FIX,
        param="format",
    )


@op(
    "io.write",
    version="1.0.0",
    returns={
        "path": Metric("path", "the file written, workspace-relative", priority=0),
        "format": Metric("str", "file format written"),
        "bytes": Metric("count", "size of the file (with its material and texture files)"),
        "tris": Metric("count", "triangles written (mesh formats)"),
        "faces": Metric("count", "named faces written (mesh formats, B-rep faces)"),
        "entities": Metric("count", "entities written (DXF, SVG), points (XYZ, PTS), objects (3MF)"),
        "units": Metric("enum", "unit of the file's coordinates"),
        "sidecar": Metric("path", "the sidecar <file>.cadforai.json, when one was written"),
    },
    cacheable=False,
    cost="slow",
    stability="stable",
    errors=("E_PATH_OUTSIDE", "E_KERNEL_MISMATCH", "W_LOW_RESOLUTION", "W_ATTRIBUTES_LOST"),
    keywords=("export", "save", "file", "stl", "3mf", "obj", "gltf", "step", "dxf", "svg", "laser", "print"),
    validated_by=(
        "tests/ops/io/test_write.py::test_box_writes_every_mesh_format",
        "tests/ops/io/test_write.py::test_dxf_plate_with_holes",
        "tests/ops/io/test_write.py::test_svg_viewbox_is_the_bounding_box",
        "tests/ops/io/test_write.py::test_brep_to_stl_reports_tessellation",
        "tests/ops/io/test_write.py::test_step_inch_round_trip",
        "tests/ops/io/test_write.py::test_sidecar_false_writes_none",
    ),
    examples=[
        Example(
            {"model": "fixture:box", "path": "out/box.stl"},
            expect={"tris": (12, 0)},
            note="a 10 x 20 x 30 box as binary STL with a sidecar of its face names",
        ),
        Example(
            {"model": "fixture:box", "path": "out/box.3mf", "units": "mm"},
            expect={"tris": (12, 0)},
            note="3MF with the names, tags and intents inside",
        ),
    ],
)
def write(
    ctx: Ctx,
    model: ModelRef,
    path: FileOut,
    format: str | None = None,
    units: Literal["mm", "cm", "m", "in"] = "mm",
    tol_mm: PosLength = 0.01,
    angle_deg: Angle = 2.0,
    binary: bool = True,
    layers: dict[str, str] | None = None,
    sidecar: bool = True,
    sheet: Literal["solid", "shell"] = "solid",
) -> Result:
    """Write a model to a file (format from the extension); names, tags and intents persist.

    Args:
        model: the model.
        path: file in the workspace.
        format: format when not the extension.
        units: file unit (glTF: m).
        tol_mm: B-rep tessellation chord.
        angle_deg: B-rep tessellation angle.
        binary: binary STL/PLY.
        layers: DXF/SVG {old: new}; "" drops.
        sidecar: write <file>.cadforai.json.
        sheet: sheet parts: solid or shell.
    """
    from cad_for_ai.lib.formats import meshfmt
    from cad_for_ai.lib.formats import sidecar as records

    target, rel = _target(ctx, path)
    spec = meshfmt.find_extension("writer", format, target)
    _warn_mismatch(ctx, spec, target, format)
    loaded = ctx.load(model)
    if units not in ("mm",) and spec.fmt in ("glb", "gltf"):
        ctx.warn("W_ATTRIBUTES_LOST", f"glTF is always in metres; units={units} was not applied", lost=["units"])
    payload, method, accuracy = _accepted(ctx, loaded, spec, float(tol_mm), float(angle_deg), sheet)
    target.parent.mkdir(parents=True, exist_ok=True)
    out = spec.func(
        payload,
        target,
        units=units,
        tol_mm=float(tol_mm),
        angle_deg=float(angle_deg),
        ctx=ctx,
        binary=bool(binary),
        layers=dict(layers) if layers else None,
        sidecar=bool(sidecar),
        sheet=sheet,
    )
    out = dict(out or {})
    side = out.get("sidecar")
    removed = records.remove_stale_record(target) if side is None else None
    side_rel = None
    files = {"out": rel}
    if side:
        side_path = Path(side)
        try:
            side_rel = ctx.workspace.rel(side_path)
        except NotImplementedError:
            side_rel = side_path.as_posix()
        files["sidecar"] = side_rel
    for k, extra in enumerate(out.get("extra_files") or (), start=1):
        extra_path = target.with_name(str(extra))
        try:
            files[f"extra{k}"] = ctx.workspace.rel(extra_path)
        except NotImplementedError:
            files[f"extra{k}"] = extra_path.as_posix()
    file_units = "m" if spec.fmt in ("glb", "gltf") else units
    data = {
        "path": rel,
        "format": spec.fmt,
        "bytes": int(out.get("bytes") or target.stat().st_size),
        "tris": out.get("tris"),
        "faces": out.get("faces"),
        "entities": out.get("entities"),
        "units": file_units,
        "sidecar": side_rel,
    }
    data = {k: v for k, v in data.items() if v is not None}
    parts = [f"wrote {rel}", f"{spec.fmt} {data['bytes']} bytes"]
    if data.get("tris"):
        parts.append(f"{data['tris']} tris")
    if method == "tess":
        parts.append(f"tessellated at {accuracy.get('abs_mm', tol_mm):g} mm")
    if removed is not None:
        parts.append(f"removed the old {removed.name}")
    return Result(data=data, files=files, method=method, accuracy=accuracy, summary=", ".join(parts))
