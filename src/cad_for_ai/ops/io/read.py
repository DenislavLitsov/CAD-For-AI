"""io.read: read a model file, or inline file content, into the workspace (section 8.2).

The format comes from format= or the file extension (inline content: format= or the content itself). Readers are
registered with @reader (lib/formats/*: STL, 3MF, OBJ, PLY, OFF, glTF/GLB, XYZ/PTS, STEP/IGES/BREP, DXF, SVG,
SCAD; plugins add more). Units at the edges (2.7): units= gives the unit of a unitless file and, when the file
declares a unit, replaces it with W_UNITS_ASSUMED; names, tags and intents restored from the file's record;
heal=true repairs a surface (or each surface part of an assembly) through mesh.repair and reports the repair's
method and accuracy (a voxel rebuild warns W_ESTIMATE).
"""

from __future__ import annotations

import contextlib
import re
from pathlib import Path
from typing import Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import FileIn

__all__ = ["read"]

_TETRA_STL = (
    "solid t\n"
    "facet normal 0 0 -1\nouter loop\nvertex 0 0 0\nvertex 0 10 0\nvertex 10 0 0\nendloop\nendfacet\n"
    "facet normal 0 -1 0\nouter loop\nvertex 0 0 0\nvertex 10 0 0\nvertex 0 0 10\nendloop\nendfacet\n"
    "facet normal -1 0 0\nouter loop\nvertex 0 0 0\nvertex 0 0 10\nvertex 0 10 0\nendloop\nendfacet\n"
    "facet normal 1 1 1\nouter loop\nvertex 10 0 0\nvertex 0 10 0\nvertex 0 0 10\nendloop\nendfacet\n"
    "endsolid t\n"
)
_OPEN_TETRA_STL = _TETRA_STL.split("facet normal 1 1 1")[0] + "endsolid t\n"
_RECT_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="10mm" height="5mm" viewBox="0 0 10 5">'
    '<rect width="10" height="5"/></svg>'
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
            parts.append(f"{stats[key]} {word if stats[key] != 1 else word[:-1]}")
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
            "check the path (a relative path is looked up in the project folder, then in the current directory)",
            param="path",
        )
    return found


class _Healed:
    """What heal=true did: the repairs (mesh.repair data), and the method and accuracy of a repair that is not exact."""

    def __init__(self) -> None:
        self.parts: list[tuple[str, dict[str, Any]]] = []
        self.method: str | None = None
        self.accuracy: dict[str, float] = {}

    def add(self, label: str, result: Any) -> None:
        self.parts.append((label, dict(result.data)))
        method = str(getattr(result, "method", "") or "")
        if method and method not in ("exact_mesh", "analytic"):
            self.method = method
            for key, value in dict(getattr(result, "accuracy", None) or {}).items():
                if key.startswith("abs_"):
                    self.accuracy[key] = max(float(value), self.accuracy.get(key, 0.0))

    def summary(self) -> str:
        counts: dict[str, float] = {}
        for _label, data in self.parts:
            for key in ("holes_filled", "duplicates_removed", "faces_removed", "flipped"):
                counts[key] = counts.get(key, 0) + float(data.get(key) or 0)
        done = ", ".join(f"{k} {v:g}" for k, v in counts.items() if v)
        voxel = any(d.get("voxel_remeshed") for _l, d in self.parts)
        return "healed by mesh.repair" + (f" ({done})" if done else "") + (", voxel rebuild" if voxel else "")


def _heal(ctx: Ctx, model: Any, healed: _Healed, label: str = "") -> Any:
    """mesh.repair through the registry (heal=true): the repaired mesh, meta of the import kept. A voxel rebuild
    warns W_ESTIMATE (trust-critical): the geometry moved by up to accuracy.abs_mm and fins or holes may be gone."""
    result = ctx.call("mesh.repair", model=model)
    out = result.models.get("out")
    if out is None:
        raise CadError("E_GEOM_OP_FAILED", "mesh.repair returned no model", "repair the file with mesh.repair")
    healed.add(label, result)
    data = dict(result.data)
    if data.get("voxel_remeshed"):
        tol = dict(getattr(result, "accuracy", None) or {}).get("abs_mm")
        delta = data.get("volume_delta_pct")
        detail = [f"geometry within {float(tol):.3g} mm"] if tol is not None else []
        detail += [f"volume {float(delta):+.3g} %"] if delta is not None else []
        ctx.warn(
            "W_ESTIMATE",
            f"heal=true: mesh.repair rebuilt {label or 'the model'} from voxels"
            + (f" ({', '.join(detail)})" if detail else "")
            + "; check the result or repair the file at its source",
            voxel_remeshed=True,
        )
    repaired = ctx.load(out) if isinstance(out, str) else out
    return repaired.evolve(meta={**dict(repaired.meta), **dict(model.meta), "healed": True})


def _heal_parts(ctx: Ctx, asm: Any, healed: _Healed) -> Any:
    """An assembly with every surface part repaired by mesh.repair (stored in the workspace like the read parts)."""
    from cad_for_ai.kernel.asm import PartRef

    parts = dict(asm.parts)
    models: dict[str, Any] = {}
    changed = False
    ws = None
    with contextlib.suppress(NotImplementedError):
        ws = ctx.workspace
    for name in sorted(parts):
        sub = asm.part_model(name)
        if sub.kind == "surface":
            sub = _heal(ctx, sub, healed, label=f"part {name}")
            if ws is not None:
                ws.store_object(sub)
            parts[name] = PartRef(hash=sub.version_hash(), source=parts[name].source)
            changed = True
        models[name] = sub
    if not changed:
        return asm
    out = asm.evolve(parts=parts)
    out.with_parts(models)
    return out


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
        "volume_mm3": Metric("mm3", "enclosed volume, overlapping bodies once", priority=0),
        "area_mm2": Metric("mm2", "2D profile area, exact for arcs", priority=0),
        "bbox_min_mm": Metric("mm", "bounding box min", shape="vec3"),
        "bbox_max_mm": Metric("mm", "bounding box max", shape="vec3"),
        "watertight": Metric("bool", "a valid closed solid: no gaps, bodies face outwards and do not overlap"),
        "names": Metric("count", "distinct entity names"),
        "restored": Metric("enum", "names/tags/intents from: embedded, sidecar, none"),
        "healed": Metric("bool", "heal=true: mesh.repair closed the model (see method and accuracy)"),
        "helpers": Metric(
            "table",
            "bodies of a slicer project that are no material: name, role, object, left or cut out",
            shape="table",
        ),
    },
    cost="slow",
    stability="stable",
    exclusive=[("path", "content")],
    errors=("E_TOO_LARGE", "W_UNITS_ASSUMED", "W_NOT_SOLID", "W_BODIES_FAULTY"),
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
        "tests/ops/io/test_bodies.py::test_faulty_bodies_are_put_right_in_every_format",
        "tests/ops/io/test_bodies.py::test_scaled_and_mirrored_copies_on_a_plate",
        "tests/ops/io/test_bodies.py::test_helper_bodies_of_a_project_are_no_material",
    ),
    examples=[
        Example(
            {"content": "1 2 3", "format": "xyz", "units": "mm"},
            expect={"points": (1, 0)},
            note="a one-point XYZ cloud as inline text (one line, so it runs as shown in any shell)",
        ),
        Example(
            {"content": _TETRA_STL, "format": "stl", "units": "mm"},
            expect={"volume_mm3": (166.666667, 1e-5), "tris": (4, 0), "faces": (4, 0)},
            note="a tetrahedron with 10 mm legs as inline ASCII STL: V = 10^3 / 6",
        ),
        Example(
            {"content": _OPEN_TETRA_STL, "format": "stl", "units": "mm", "heal": True},
            expect={"volume_mm3": (166.666667, 1e-5), "healed": (1, 0)},
            note="the tetrahedron without its slanted face: heal=true closes it through mesh.repair (V = 10^3 / 6)",
        ),
        Example(
            {"content": _RECT_SVG, "format": "svg"},
            expect={"area_mm2": (50.0, 1e-9), "faces": (1, 0)},
            note="a 10 x 5 mm rectangle as inline SVG (viewBox in mm): one profile, A = 10 x 5",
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
        units: file unit; overrides a declared one.
        as_kind: kind wanted.
        heal: run mesh.repair.
        params: OpenSCAD -D.

    Notes:
        Bodies that are inside out are turned round and overlapping ones united (W_BODIES_FAULTY names them).
    """
    from cad_for_ai.lib.formats import meshfmt, sidecar, threemf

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
    try:
        model = spec.func(
            file,
            units=units,
            ctx=ctx,
            feature=feature,
            as_kind=as_kind,
            heal=heal,
            params=dict(params or {}),
        )
    except CadError as exc:
        if exc.code == "E_MODEL_LOAD" and content is not None and encoding == "text":
            hinted = meshfmt.base64_hint(str(content))
            if hinted is not None:
                raise meshfmt.base64_error(hinted) from exc
        raise
    method = "exact_brep" if meshfmt.asm_has_brep(model) else _METHOD.get(model.kind, "exact_mesh")
    accuracy: dict[str, float] = {"rel": 1e-9}
    healed = _Healed()
    if heal and model.kind == "surface" and as_kind in ("auto", "mesh"):
        model = _heal(ctx, model, healed)  # before as_kind: a healed surface is the mesh that was asked for
    elif heal and model.kind == "asm" and as_kind in ("auto", "asm", "mesh"):
        model = _heal_parts(ctx, model, healed)
    if as_kind not in ("auto", model.kind):
        tol = float(getattr(ctx.settings, "tess_tol_mm", 0.01))
        angle = float(getattr(ctx.settings, "tess_angle_deg", 2.0))
        tessellated = model.kind == "brep" or meshfmt.asm_has_brep(model)
        several = model.kind in ("brep", "asm")
        model = meshfmt.convert_kind(model, as_kind, ctx=ctx, tol_mm=tol, angle_deg=angle)
        if several:
            model = meshfmt.judged(model, ctx=ctx)
        if tessellated and model.kind in ("mesh", "surface", "pointcloud"):
            tess = getattr(model.provenance, "tess", None) or {}
            method, accuracy = "tess", {"abs_mm": float(tess.get("tol_mm", tol))}
    if healed.method is not None:  # a voxel rebuild is not exact (mesh.repair's own method and accuracy)
        method, accuracy = healed.method, {**healed.accuracy}
    meta = dict(model.meta)
    stats = meshfmt.model_stats(model)
    data: dict[str, Any] = {
        "kind": model.kind,
        "format": spec.fmt,
        "units_source": meta.get("units_source"),
        "scale_applied": meta.get("scale_applied"),
        **stats,
        "restored": meta.get("restored", "none"),
        "healed": True if healed.parts else None,
        "helpers": threemf.helper_table(meta.get("helpers")),
    }
    name = ctx.save_as or (_stem_name(source_name) if source_name else None)
    produced: Any = ctx.save(model, "out", name=name) if name else model
    summary = _summary(model.kind, spec.fmt, source_name, stats)
    if meta.get("helpers"):
        summary += "; " + threemf.helper_words(meta["helpers"])
    if healed.parts:
        summary += "; " + healed.summary()
    return Result(
        data={k: v for k, v in data.items() if v is not None},
        models={"out": produced},
        method=method,
        accuracy=accuracy,
        summary=summary,
    )


def _stem_name(file_name: str) -> str:
    """The workspace name of a read file: its stem, sanitised (4.11: an input without a workspace name contributes
    its file stem)."""
    stem = Path(file_name).stem
    text = re.sub(r"[^a-z0-9_-]", "_", stem.lower()).strip("_-") or "import"
    if not text[0].isalpha():
        text = "m" + text
    return text[:64]
