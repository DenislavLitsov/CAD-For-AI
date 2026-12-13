"""io.read: read a model file, or inline file content, into the workspace (section 8.2).

The format comes from format= or the file extension (inline content: format= or the content itself). Readers are
registered with @reader (lib/formats/*: STL, 3MF, OBJ, PLY, OFF, glTF/GLB, XYZ/PTS, STEP/IGES/BREP, DXF, SVG,
SCAD; plugins add more). Units at the edges (2.7); names, tags and intents restored from the file's record;
heal=true repairs a surface through mesh.repair.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import FileIn
from cad_for_ai.lib.formats import dxf, meshfmt, pointcloud, scad, sidecar, step, svg, threemf  # noqa: F401 - readers

__all__ = ["read"]

_TETRA_STL = (
    "solid t\n"
    "facet normal 0 0 -1\nouter loop\nvertex 0 0 0\nvertex 0 10 0\nvertex 10 0 0\nendloop\nendfacet\n"
    "facet normal 0 -1 0\nouter loop\nvertex 0 0 0\nvertex 10 0 0\nvertex 0 0 10\nendloop\nendfacet\n"
    "facet normal -1 0 0\nouter loop\nvertex 0 0 0\nvertex 0 0 10\nvertex 0 10 0\nendloop\nendfacet\n"
    "facet normal 1 1 1\nouter loop\nvertex 10 0 0\nvertex 0 10 0\nvertex 0 0 10\nendloop\nendfacet\n"
    "endsolid t\n"
)
_METHOD = {"brep": "exact_brep", "sketch": "analytic", "flat": "analytic", "asm": "exact_mesh"}


def _summary(kind: str, fmt: str, source: str | None, stats: dict[str, Any]) -> str:
    parts = [f"{kind} from {source or 'inline ' + fmt}"]
    if stats.get("volume_mm3") is not None:
        parts.append(f"volume {stats['volume_mm3']:.6g} mm3")
    if stats.get("area_mm2") is not None:
        parts.append(f"area {stats['area_mm2']:.6g} mm2")
    if stats.get("bbox_min_mm") and stats.get("bbox_max_mm"):
        size = [hi - lo for lo, hi in zip(stats["bbox_min_mm"], stats["bbox_max_mm"])]
        parts.append("size " + " x ".join(f"{v:.4g}" for v in (size if kind not in ("sketch", "flat") else size[:2])))
    for key, word in (("tris", "tris"), ("points", "points"), ("faces", "faces")):
        if stats.get(key):
            parts.append(f"{stats[key]} {word}")
    return ", ".join(parts)


def _resolve_path(ctx: Ctx, path: str) -> Path:
    try:
        found = Path(ctx.workspace.file_path(path))
    except NotImplementedError:
        found = Path(path)
    if not found.is_file():
        raise CadError(
            "E_REF_NOT_FOUND",
            f"no file {Path(path).as_posix()}",
            "check the path (relative paths are read from the current directory or the workspace root)",
            param="path",
        )
    return found


def _heal(ctx: Ctx, model: Any) -> Any:
    """mesh.repair through the registry (heal=true): the repaired mesh, meta of the import kept."""
    result = ctx.call("mesh.repair", model=model)
    out = result.models.get("out")
    if out is None:
        raise CadError("E_GEOM_OP_FAILED", "mesh.repair returned no model", "repair the file with mesh.repair")
    repaired = ctx.load(out) if isinstance(out, str) else out
    return repaired.evolve(meta={**dict(repaired.meta), **dict(model.meta), "healed": True})


@op(
    "io.read",
    version="1.0.0",
    produces="mesh",
    returns={
        "kind": Metric("enum", "mesh surface pointcloud brep sketch flat asm", priority=0),
        "format": Metric("str", "format read"),
        "units_source": Metric("enum", "param, file header, sidecar, embedded, native or assumed"),
        "scale_applied": Metric("factor", "file units to mm"),
        "bodies": Metric("count", "bodies, surface components, solids or parts"),
        "faces": Metric("count", "faces, or closed 2D profiles"),
        "tris": Metric("count", "triangles"),
        "points": Metric("count", "points of a cloud"),
        "volume_mm3": Metric("mm3", "enclosed volume", priority=0),
        "area_mm2": Metric("mm2", "2D profile area, exact for arcs", priority=0),
        "bbox_min_mm": Metric("mm", "bounding box min", shape="vec3"),
        "bbox_max_mm": Metric("mm", "bounding box max", shape="vec3"),
        "watertight": Metric("bool", "a valid closed solid"),
        "names": Metric("count", "distinct entity names"),
        "restored": Metric("enum", "names/tags/intents from: embedded, sidecar, none"),
    },
    cost="slow",
    stability="stable",
    exclusive=[("path", "content")],
    errors=("E_TOO_LARGE", "W_UNITS_ASSUMED", "W_NOT_SOLID"),
    keywords=("import", "open", "load", "file", "stl", "3mf", "obj", "ply", "gltf", "step", "dxf", "svg", "scad"),
    validated_by=(
        "tests/ops/io/test_read.py::test_xyz_cloud",
        "tests/ops/io/test_read.py::test_heal",
        "tests/ops/io/test_read.py::test_open_stl",
        "tests/ops/io/test_read.py::test_box_round_trips_every_mesh_format",
        "tests/ops/io/test_read.py::test_step_inch_box_volume",
        "tests/ops/io/test_read.py::test_gltf_metre_cube_reads_as_1000_mm",
        "tests/ops/io/test_read.py::test_3mf_inch_unit_scales_by_25_4",
        "tests/ops/io/test_read.py::test_stl_units_assumed_and_inch",
        "tests/ops/io/test_read.py::test_inline_content_equals_file",
        "tests/ops/io/test_read.py::test_names_tags_intents_round_trip",
        "tests/ops/io/test_read.py::test_textured_glb_keeps_uvs_and_materials",
        "tests/ops/io/test_read.py::test_dxf_reads_as_sketch_with_exact_area",
    ),
    examples=[
        Example(
            {"content": "0 0 0\n10 0 0\n0 10 0\n0 0 10\n", "format": "xyz"},
            expect={"points": (4, 0)},
            note="an XYZ point cloud as inline text",
        ),
        Example(
            {"content": _TETRA_STL, "format": "stl", "units": "mm"},
            expect={"volume_mm3": (166.666667, 1e-5), "tris": (4, 0), "faces": (4, 0)},
            note="a tetrahedron with 10 mm legs as inline ASCII STL: V = 10^3 / 6",
        ),
    ],
)
def read(
    ctx: Ctx,
    path: FileIn | None = None,
    content: str | None = None,
    format: str | None = None,
    encoding: Literal["text", "base64"] = "text",
    units: Literal["mm", "cm", "m", "in", "ft"] | None = None,
    as_kind: Literal["auto", "mesh", "surface", "pointcloud", "brep", "sketch", "flat", "asm"] = "auto",
    heal: bool = False,
    params: dict[str, float | str] | None = None,
) -> Result:
    """Read a model file or inline content (units, names, tags, intents restored).

    Args:
        path: the file.
        content: text or base64.
        format: e.g. stl.
        encoding: of content.
        units: unitless files.
        as_kind: kind wanted.
        heal: run mesh.repair.
        params: OpenSCAD -D.
    """
    if path is None and content is None:
        raise CadError(
            "E_PARAM_MISSING",
            "io.read needs path= (a file) or content= (inline file content)",
            "pass path=<file>, or content=<text> with format=",
            param="path",
        )
    source_name: str | None = None
    if path is not None:
        file = _resolve_path(ctx, path)
        spec = meshfmt.find_extension("reader", format, file)
        source_name = file.name
    else:
        file, fmt_name = meshfmt.inline_file(ctx, str(content), encoding, format)
        spec = meshfmt.find_extension("reader", fmt_name, None)
    feature = sidecar.import_feature(ctx)
    model = spec.func(
        file,
        units=units,
        ctx=ctx,
        feature=feature,
        as_kind=as_kind,
        heal=heal,
        params=dict(params or {}),
    )
    method = _METHOD.get(model.kind, "exact_mesh")
    accuracy: dict[str, float] = {"rel": 1e-9}
    if as_kind not in ("auto", model.kind):
        tol = float(getattr(ctx.settings, "tess_tol_mm", 0.01))
        angle = float(getattr(ctx.settings, "tess_angle_deg", 2.0))
        before = model.kind
        model = meshfmt.convert_kind(model, as_kind, ctx=ctx, tol_mm=tol, angle_deg=angle)
        if before == "brep" and model.kind in ("mesh", "surface", "pointcloud"):
            tess = getattr(model.provenance, "tess", None) or {}
            method, accuracy = "tess", {"abs_mm": float(tess.get("tol_mm", tol))}
    if heal and model.kind == "surface" and as_kind in ("auto", "mesh"):
        model = _heal(ctx, model)
    meta = dict(model.meta)
    stats = meshfmt.model_stats(model)
    data: dict[str, Any] = {
        "kind": model.kind,
        "format": spec.fmt,
        "units_source": meta.get("units_source"),
        "scale_applied": meta.get("scale_applied"),
        **stats,
        "restored": meta.get("restored", "none"),
    }
    name = ctx.save_as or (_stem_name(source_name) if source_name else None)
    produced: Any = ctx.save(model, "out", name=name) if name else model
    return Result(
        data={k: v for k, v in data.items() if v is not None},
        models={"out": produced},
        method=method,
        accuracy=accuracy,
        summary=_summary(model.kind, spec.fmt, source_name, stats),
    )


def _stem_name(file_name: str) -> str:
    """The workspace name of a read file: its stem, sanitised (4.11: an input without a workspace name contributes
    its file stem)."""
    stem = Path(file_name).stem
    text = re.sub(r"[^a-z0-9_-]", "_", stem.lower()).strip("_-") or "import"
    if not text[0].isalpha():
        text = "m" + text
    return text[:64]
