"""Triangle file formats (section 8.2) and the import pipeline they share: STL (kernel.stl, numpy only), OBJ (+MTL),
PLY, OFF and glTF/GLB through trimesh (imported inside functions), plus format sniffing, kind conversions on
import, and the texture store.

Pipeline of every triangle reader (`build_triangles`):
1. the file's triangles in file order and file units (a TriSet: vertices, triangles, per-vertex or per-corner UV and
   colour, a material per triangle, the material table, scene nodes);
2. units: units= > the unit the file declares > the unit of its record > settings.unitless_files with
   W_UNITS_ASSUMED (2.7);
3. names: from the file's record (Metadata/cadforai.json, extras.cadforai or a sidecar) when its digest matches the
   triangles; else segmentation (split by material, region growing at 15 deg) into <feature>.f<k>, then, when a record
   exists, re-matching of its names by fingerprint with W_REF_UNSTABLE;
4. kind: a mesh when the welded triangles form a closed manifold, else a surface with W_NOT_SOLID (heal=true:
   io.read repairs it through mesh.repair instead);
5. tags and intents of the record, validated (W_TAG_LOST / W_INTENT_LOST); meta format, source, units_source,
   scale_applied, restored;
6. bodies: those of a mesh that are inside out, there twice or overlap are put right (kernel.bodies) and
   W_BODIES_FAULTY says so; a surface stays as it is, with the same warning.

glTF is in metres: x1000 on read; written as mm positions under a root-node scale of 0.001 (trimesh alone would write a
10 mm part as 10 m). Texture images are kept content-addressed in the workspace (Material.texture is the sha256 of
the image bytes). Every file a reader opens besides its own (sidecar, glTF buffers and images, OBJ materials and
textures) is a cache dependency of the call (record_files). Writers of float32 formats (STL, PLY, glTF) warn
W_LOW_RESOLUTION when float32 moves a vertex by more than 0.001 mm.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import struct
import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import reader, writer
from cad_for_ai.kernel.model import Provenance, atomic_write_bytes
from cad_for_ai.kernel.names import NameTable
from cad_for_ai.kernel.textures import load_texture, store_texture
from cad_for_ai.lib.formats import sidecar
from cad_for_ai.lib.formats.sidecar import Units

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.mesh import Material, MeshModel
    from cad_for_ai.kernel.model import Model
    from cad_for_ai.kernel.surface import SurfaceModel

__all__ = [
    "TriSet",
    "as_written",
    "asm_has_brep",
    "base64_error",
    "base64_hint",
    "build_triangles",
    "convert_kind",
    "find_extension",
    "format_names",
    "info_mesh",
    "inline_file",
    "judged",
    "load_texture",
    "model_stats",
    "provenance",
    "record_files",
    "sniff",
    "store_texture",
    "triangles_of",
    "warn_lost_attributes",
]

_LOAD_FIX = "check that the file is complete and of the format its extension says (or pass format=)"
NOT_SOLID_FIX = "repair it with mesh.repair, or read it with io.read heal=true"
SEGMENT_DEG = 15.0


# --- the triangle set and the pipeline -------------------------------------------------------------------------------


@dataclass
class TriSet:
    """Triangles as a file holds them: vertices (n, 3) float64 and triangles (m, 3) in file order and file units;
    attrs "uv" (2), "color" (3 or 4, 0..1) and "normal" (3) per vertex (n rows) or per corner (3m rows); a material
    index per triangle (-1 = none); the material table; scene nodes {"name", "matrix", "tris": [start, end]}."""

    verts: np.ndarray
    tris: np.ndarray
    attrs: dict[str, np.ndarray] = field(default_factory=dict)
    mat: np.ndarray | None = None
    materials: tuple[Material, ...] = ()
    nodes: tuple[Mapping[str, Any], ...] = ()

    def corners(self) -> np.ndarray:
        """Triangle corners (m, 3, 3) in file units and file order."""
        return np.asarray(self.verts, dtype=np.float64)[np.asarray(self.tris, dtype=np.int64)]


def provenance(fmt: str, units: Units, digest: str = "") -> Provenance:
    """The Provenance of an imported model: op io.read, the file digest as input, units and scale (2.7)."""
    return Provenance(
        op="io.read",
        params_hash="",
        inputs=(digest,) if digest else (),
        kernels=MappingProxyType({}),
        units_source=units.source,
        scale_applied=float(units.scale),
        lineage=("io.read",),
    )


def build_triangles(
    ts: TriSet,
    *,
    name: str,
    fmt: str,
    units: Units,
    record: Mapping[str, Any] | None,
    record_how: str,
    feature: str,
    ctx: Ctx | None,
    heal: bool = False,
    as_kind: str = "auto",
    extra_meta: Mapping[str, Any] | None = None,
    to_mm: float | None = None,
    canonical: tuple[np.ndarray, str] | None = None,
) -> Model:
    """Steps 3-6 of the module docstring: a MeshModel or SurfaceModel in mm from a TriSet in file units. to_mm: the
    factor from the TriSet's coordinates to mm (default units.scale; glTF passes its sets in mm already); the record
    digest is taken on the TriSet's coordinates either way (canonical: their canonical_triangles, when known)."""
    from cad_for_ai.kernel.bodies import put_right, warn_faults
    from cad_for_ai.kernel.carry import carry
    from cad_for_ai.kernel.segment import segment, segment_labels
    from cad_for_ai.kernel.surface import SurfaceModel

    tris = np.asarray(ts.tris, dtype=np.int64).reshape(-1, 3)
    if len(tris) == 0:
        raise CadError("E_MODEL_LOAD", f"{name} holds no triangles", _LOAD_FIX)
    verts_file = np.asarray(ts.verts, dtype=np.float64).reshape(-1, 3)
    if not np.isfinite(verts_file).all():
        raise CadError("E_MODEL_LOAD", f"{name} has non-finite coordinates", _LOAD_FIX)
    if tris.min() < 0 or tris.max() >= len(verts_file):
        raise CadError("E_MODEL_LOAD", f"{name} has triangle indices out of range", _LOAD_FIX)
    restored = sidecar.labels_from_record(record, verts_file[tris], canonical=canonical) if record is not None else None
    factor = float(units.scale if to_mm is None else to_mm)
    verts = verts_file if factor == 1.0 else verts_file * factor
    if restored is not None:
        labels, names = restored
        how = record_how
    else:
        mat = None if ts.mat is None else np.asarray(ts.mat, dtype=np.int64).reshape(-1)
        labels = segment_labels(verts, tris, mat, angle_deg=SEGMENT_DEG)
        names = NameTable()
        for k, first in zip(*(x.tolist() for x in np.unique(labels, return_index=True))):
            m = -1 if mat is None else int(mat[first])
            names.add(f"{feature}.f{k}", [k], material=None if m < 0 else m)
        how = "none"
    meta: dict[str, Any] = {
        "format": fmt,
        "source": name,
        "units_source": units.source,
        "scale_applied": float(units.scale),
        "restored": how,
        **dict(extra_meta or {}),
    }
    surface = SurfaceModel(
        verts=verts,
        tris=tris.astype(np.uint32),
        labels=labels,
        attrs=dict(ts.attrs),
        materials=tuple(ts.materials),
        nodes=tuple(ts.nodes),
        names=names,
        meta=meta,
        provenance=provenance(fmt, units),
    )
    model: Model = surface
    found = None
    if as_kind != "pointcloud":
        try:
            mesh = surface.to_mesh(as_stored=True)
            found = surface.judged(mesh, ctx=ctx)
            if found.empty:
                raise CadError("E_MODEL_INVALID", "it encloses no volume", _LOAD_FIX)
        except CadError as exc:
            found = None
            if exc.code not in ("E_MODEL_INVALID", "E_GEOM_EMPTY"):
                raise
            why = _not_solid_reason(surface, exc) if as_kind != "surface" else ""
            if as_kind == "mesh" and not heal:
                raise CadError(
                    "E_MODEL_INVALID",
                    f"{name} is not a closed solid ({why})",
                    "pass heal=true to repair it with mesh.repair, or as_kind=surface",
                    param="as_kind",
                    retry={"heal": True},
                ) from exc
            if ctx is not None and not heal and as_kind != "surface":
                ctx.warn("W_NOT_SOLID", f"{name}: not a closed solid ({why}); read as a surface", reason=why)
        else:
            if as_kind != "surface":
                if ts.nodes:  # when bodies had to be put right, the ranges of triangles in the file mean nothing
                    nodes = [{k: v for k, v in n.items() if k != "tris" or not found.changed} for n in ts.nodes]
                    mesh = mesh.evolve(meta={**meta, "nodes": nodes})
                model = mesh
    if record is not None and restored is None:
        model, _, _ = sidecar.rematch_names(
            model, record, feature=feature, ctx=ctx, name=name, why="the file changed after it was written"
        )
    if record is not None:
        tags, intents = sidecar.record_tags_intents(record)
        if tags or intents:
            model = sidecar.check_tags_intents(model.evolve(tags=tags, intents=intents), ctx)
    if found is not None:
        warn_faults(found, name, ctx=ctx, solid=model.kind == "mesh")
        if model.kind == "mesh" and found.changed:
            right: Model = put_right(model, found, name=name, ctx=ctx)  # type: ignore[arg-type]
            if record is None:  # number the faces of the solid, not those that the bodies had apart from each other
                right = segment(right, angle_deg=SEGMENT_DEG, feature=feature)  # type: ignore[arg-type]
            elif model.tags or model.intents:  # they are about the faces in the file, and go with these
                right = carry([model], right, op="io.read", ctx=ctx)
            model = right.evolve(provenance=surface.provenance)
    return model


def _not_solid_reason(surface: SurfaceModel, exc: CadError) -> str:
    try:
        st = surface.stats()
    except Exception:  # noqa: BLE001 - the reason is informative only
        return exc.msg
    parts = []
    for key, text in (
        ("open_edges", "open edges"),
        ("nonmanifold_edges", "non-manifold edges"),
        ("duplicate_tris", "duplicate triangles"),
        ("degenerate_tris", "degenerate triangles"),
    ):
        if st.get(key):
            parts.append(f"{st[key]} {text}")
    if not parts and not st.get("oriented", True):
        parts.append("inconsistent orientation")
    if not parts:
        parts.append(exc.msg)
    return ", ".join(parts)


def triangles_of(model: Model) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(verts (n, 3) mm, tris (m, 3), labels (m,)) of a mesh (welded arrays) or surface, in the order writers use."""
    if hasattr(model, "arrays"):
        verts, tris, labels = model.arrays()  # type: ignore[attr-defined]
    elif hasattr(model, "verts") and hasattr(model, "tris"):
        verts, tris, labels = model.verts, model.tris, model.labels  # type: ignore[attr-defined]
    else:
        raise CadError("E_KERNEL_MISMATCH", f"a {model.kind} model has no triangles", "convert it to a mesh first")
    return (
        np.asarray(verts, dtype=np.float64),
        np.asarray(tris, dtype=np.int64),
        np.asarray(labels, dtype=np.uint32),
    )


def _read_bytes(path: Path) -> bytes:
    try:
        return Path(path).read_bytes()
    except OSError as exc:
        raise CadError("E_MODEL_LOAD", f"cannot read {Path(path).name}: {exc.strerror}", "check the path") from exc


def _record_dep(ctx: Ctx | None, path: Path) -> None:
    """Make a sidecar a cache dependency of the call that read it (4.12: a changed sidecar re-runs io.read)."""
    record_files(ctx, [sidecar.sidecar_path(path)])


def record_files(ctx: Ctx | None, paths: Sequence[Path]) -> None:
    """Make every file a reader opened, or looked for, besides the one it was given (sidecars, glTF buffers and
    images, OBJ materials and textures, OpenSCAD includes) a cache dependency of the call (4.12: a hit re-validates
    them, so an edited .bin, .mtl or include re-runs io.read). A file that does not exist is recorded as absent
    (Ctx.file_dep), so a sidecar created after a read is read by the next call instead of a cache hit."""
    file_dep = getattr(ctx, "file_dep", None)
    if not callable(file_dep):
        return
    for p in paths:
        with contextlib.suppress(OSError):
            file_dep(Path(p))


def _record_ok(record: Mapping[str, Any] | None, corners: np.ndarray) -> tuple[bool, tuple[np.ndarray, str] | None]:
    """(the record's digest matches these triangle corners in file units, their canonical_triangles)."""
    if record is None:
        return False, None
    canon = sidecar.canonical_triangles(corners)
    return record.get("digest") == canon[1], canon


def _faces_count(model: Model, labels: np.ndarray) -> int:
    return len({model.names.name(int(x)) for x in np.unique(labels) if model.names.name(int(x)) is not None})


def warn_lost_attributes(model: Model, ctx: Ctx | None, fmt: str, keeps: Sequence[str] = ()) -> None:
    """W_ATTRIBUTES_LOST when a format cannot store the model's UV, colour or materials."""
    lost = []
    props = tuple(getattr(model, "props", ()) or ())
    attrs = tuple(getattr(model, "attrs", {}) or {})
    if ("u" in props or "uv" in attrs) and "uv" not in keeps:
        lost.append("UV")
    if ("r" in props or "color" in attrs) and "color" not in keeps:
        lost.append("colours")
    if getattr(model, "materials", ()) and "materials" not in keeps:
        lost.append("materials")
    if lost and ctx is not None:
        ctx.warn("W_ATTRIBUTES_LOST", f"{fmt.upper()} files cannot store the model's {', '.join(lost)}", lost=lost)


def write_sidecar_for(
    model: Model,
    path: Path,
    *,
    corners: np.ndarray,
    labels: np.ndarray,
    units: str,
    enabled: bool,
) -> Path | None:
    """Write <file>.cadforai.json for a triangle file (corners as the file holds them, labels in file order)."""
    if not enabled:
        return None
    record = sidecar.triangle_record(model, corners=corners, labels=labels, units=units, material_map={})
    return sidecar.write_record_file(path, record)


# --- STL -----------------------------------------------------------------------------------------------------------


@reader("stl", exts=(".stl",), produces=("mesh", "surface"), units="none")
def read_stl(path: Path, *, units: str | None = None, ctx: Ctx | None = None, **opts: Any) -> Model:
    """Binary or ASCII STL with numpy only (kernel.stl.parse_stl): a mesh, or a surface with W_NOT_SOLID; names from
    the sidecar when its digest matches, else segmented; mm assumed with W_UNITS_ASSUMED unless units= or the
    sidecar names the unit."""
    from cad_for_ai.kernel.stl import parse_stl

    path = Path(path)
    name = sidecar.display_name(path)
    corners, binary = parse_stl(_read_bytes(path))
    if len(corners) == 0:
        raise CadError("E_MODEL_LOAD", f"{name} holds no triangles", _LOAD_FIX)
    record = sidecar.read_record_file(path) if opts.get("sidecar", True) else None
    _record_dep(ctx, path)
    verts, inv = np.unique(corners.reshape(-1, 3), axis=0, return_inverse=True)
    ts = TriSet(verts=verts, tris=inv.reshape(-1, 3))
    ok, canon = _record_ok(record, ts.corners())
    u = sidecar.resolve_units(units, record=record, record_ok=ok, ctx=ctx)
    sidecar.warn_assumed(ctx, name, u)
    return build_triangles(
        ts,
        name=name,
        fmt="stl",
        units=u,
        record=record,
        record_how="sidecar",
        feature=sidecar.feature_of(opts),
        ctx=ctx,
        heal=bool(opts.get("heal", False)),
        as_kind=str(opts.get("as_kind", "auto")),
        extra_meta={"stl_binary": bool(binary)},
        canonical=canon,
    )


@writer("stl", exts=(".stl",), accepts=("mesh", "surface"))
def write_stl(
    model: Model,
    path: Path,
    *,
    units: str = "mm",
    tol_mm: float = 0.01,
    angle_deg: float = 2.0,
    ctx: Ctx | None = None,
    **opts: Any,
) -> dict[str, Any]:
    """Binary (default) or ASCII STL through kernel.stl.write_stl (W_LOW_RESOLUTION when float32 moves a vertex by
    more than 0.001 mm) and a sidecar with names, labels, tags, intents and the unit."""
    from cad_for_ai.core.workspace import read_bytes
    from cad_for_ai.kernel.stl import parse_stl
    from cad_for_ai.kernel.stl import write_stl as kernel_write

    _, _, labels = triangles_of(model)
    scale = 1.0 / sidecar.UNIT_MM[units]
    size = kernel_write(model, Path(path), binary=bool(opts.get("binary", True)), scale=scale, ctx=ctx)  # type: ignore[arg-type]
    warn_lost_attributes(model, ctx, "stl")
    corners, _ = parse_stl(read_bytes(path))
    side = write_sidecar_for(
        model, Path(path), corners=corners, labels=labels, units=units, enabled=bool(opts.get("sidecar", True))
    )
    return {
        "bytes": int(size),
        "tris": len(labels),
        "faces": _faces_count(model, labels),
        "sidecar": side,
    }


# --- trimesh formats (OBJ, PLY, OFF, glTF/GLB) --------------------------------------------------------------------------


def _trimesh() -> Any:
    import trimesh

    return trimesh


def _load_scene(path: Path, fmt: str, opened: list[Path] | None = None) -> Any:
    """The trimesh scene of a file; `opened` collects the other files trimesh read through its resolver (glTF
    buffers and images, OBJ materials and textures)."""
    from cad_for_ai.core.workspace import _retry

    tm = _trimesh()
    resolver = _recording_resolver(Path(path), opened) if opened is not None else None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            how = {"force": "scene", "process": False, "maintain_order": True, "resolver": resolver}
            return _retry(lambda: tm.load(str(path), file_type=fmt, **how))
        except CadError:
            raise
        except Exception as exc:
            raise CadError("E_MODEL_LOAD", f"cannot read {path.name} as {fmt.upper()}: {exc}", _LOAD_FIX) from exc


def _recording_resolver(path: Path, opened: list[Path]) -> Any:
    """A trimesh FilePathResolver for the folder of `path` that appends every file it reads to `opened`."""
    import os

    from trimesh import resolvers

    class _Recorder(resolvers.FilePathResolver):  # type: ignore[misc]
        def get(self, name: str) -> Any:
            data = super().get(name)
            for candidate in (name.strip(), name.strip().lstrip("/"), os.path.split(name)[-1]):
                try:
                    found = Path(self.absolute(candidate))
                except ValueError:
                    continue
                if found.is_file():
                    opened.append(found)
                    break
            return data

    return _Recorder(str(path))


def _colour01(c: Any) -> tuple[float, float, float, float]:
    a = np.asarray(c, dtype=np.float64).reshape(-1)
    if a.size == 0:
        return (0.8, 0.8, 0.8, 1.0)
    if a.max() > 1.0 or np.issubdtype(np.asarray(c).dtype, np.integer):
        a = a / 255.0
    if a.size == 3:
        a = np.append(a, 1.0)
    return (float(a[0]), float(a[1]), float(a[2]), float(a[3]))


def _image_bytes(image: Any) -> bytes | None:
    """PNG bytes of a texture image; modes PNG cannot hold (CMYK, YCbCr, LAB, HSV, float) are converted to RGB or
    RGBA first. None when the image cannot be encoded (the caller warns W_ATTRIBUTES_LOST)."""
    if image is None:
        return None
    buf = io.BytesIO()
    try:
        mode = str(getattr(image, "mode", "RGB"))
        if mode not in ("1", "L", "LA", "P", "RGB", "RGBA", "I;16"):
            image = image.convert("RGBA" if "A" in mode else "RGB")
        image.save(buf, format="PNG")
    except Exception:  # noqa: BLE001 - an unreadable texture is dropped (W_ATTRIBUTES_LOST)
        return None
    return buf.getvalue()


def _material_of(mat: Any, ctx: Ctx | None, fallback: str) -> Material:
    from cad_for_ai.kernel.mesh import Material

    name = str(getattr(mat, "name", None) or fallback)
    if type(mat).__name__ == "PBRMaterial":
        colour = _colour01(mat.baseColorFactor) if mat.baseColorFactor is not None else (1.0, 1.0, 1.0, 1.0)
        image = getattr(mat, "baseColorTexture", None)
        metallic = 1.0 if mat.metallicFactor is None else float(mat.metallicFactor)
        rough = 1.0 if mat.roughnessFactor is None else float(mat.roughnessFactor)
    else:
        colour = _colour01(getattr(mat, "diffuse", None) if getattr(mat, "diffuse", None) is not None else [])
        image = getattr(mat, "image", None)
        metallic, rough = 0.0, 1.0
    texture = None
    data = _image_bytes(image)
    if data is not None:
        texture = store_texture(ctx, data, "png")
    elif image is not None and ctx is not None:
        ctx.warn(
            "W_ATTRIBUTES_LOST",
            f"the texture of material {name} could not be stored as PNG; the material has no texture",
            lost=["texture"],
        )
    return Material(name=name, base_color=colour, texture=texture, metallic=metallic, roughness=rough)


def _scene_triset(
    scene: Any, ctx: Ctx | None, *, materials_too: bool = True, unit_scale: float = 1.0
) -> tuple[TriSet | None, Any]:
    """(TriSet of every triangle geometry placed by its node transform, point cloud vertices and colours or None).
    unit_scale multiplies the node transforms first (glTF: x1000), so a file written as mm positions under a 0.001
    node scale reads back bit-exact."""
    verts: list[np.ndarray] = []
    tris: list[np.ndarray] = []
    local: list[np.ndarray] = []
    mats: list[np.ndarray] = []
    nodes: list[dict[str, Any]] = []
    per: list[dict[str, np.ndarray]] = []
    materials: list[Material] = []
    keys: dict[int, int] = {}
    clouds: list[tuple[np.ndarray, np.ndarray | None]] = []
    offset = 0
    tri_count = 0
    for node in sorted(scene.graph.nodes_geometry):
        transform, gname = scene.graph[node]
        geom = scene.geometry[gname]
        m4 = np.array(transform, dtype=np.float64)
        m4[:3, :] *= float(unit_scale)
        if hasattr(geom, "faces") and len(getattr(geom, "faces", ())):
            v = np.asarray(geom.vertices, dtype=np.float64) @ m4[:3, :3].T + m4[:3, 3]
            f = np.asarray(geom.faces, dtype=np.int64)
            if np.linalg.det(m4[:3, :3]) < 0:  # a mirroring node keeps the triangles outward
                f = f[:, [0, 2, 1]]
            verts.append(v)
            tris.append(f + offset)
            local.append(f)
            visual = getattr(geom, "visual", None)
            attrs: dict[str, np.ndarray] = {}
            mat_index = -1
            kind = getattr(visual, "kind", None)
            if kind == "texture" and materials_too:
                uv = getattr(visual, "uv", None)
                if uv is not None and len(uv) == len(v):
                    attrs["uv"] = np.asarray(uv, dtype=np.float64)[:, :2]
                mat = getattr(visual, "material", None)
                if mat is not None:
                    key = id(mat)
                    if key not in keys:
                        keys[key] = len(materials)
                        materials.append(_material_of(mat, ctx, f"material{len(materials)}"))
                    mat_index = keys[key]
            elif kind == "vertex" and materials_too:
                attrs["color"] = np.asarray(visual.vertex_colors, dtype=np.float64)[:, :4] / 255.0
            elif kind == "face" and materials_too:
                fc = np.asarray(visual.face_colors, dtype=np.float64)[:, :4] / 255.0
                attrs["color_corner"] = np.repeat(fc, 3, axis=0)
            per.append(attrs)
            mats.append(np.full(len(f), mat_index, dtype=np.int64))
            matrix = np.asarray(transform, dtype=np.float64).tolist()
            nodes.append({"name": str(node), "matrix": matrix, "tris": [tri_count, tri_count + len(f)]})
            offset += len(v)
            tri_count += len(f)
        elif hasattr(geom, "vertices") and len(getattr(geom, "vertices", ())):
            pts = np.asarray(geom.vertices, dtype=np.float64) @ m4[:3, :3].T + m4[:3, 3]
            colours = getattr(geom, "colors", None)
            col = None
            if colours is not None and len(colours) == len(pts):
                col = np.asarray(colours, dtype=np.float64)[:, :4] / 255.0
            clouds.append((pts, col))
    cloud = None
    if clouds:
        pts = np.vstack([p for p, _ in clouds])
        cols = [c for _, c in clouds]
        col = np.vstack(cols) if all(c is not None for c in cols) else None
        cloud = (pts, col)
    if not tris:
        return None, cloud
    v_all = np.vstack(verts)
    t_all = np.vstack(tris)
    attrs_all = _merge_attrs(per, [len(v) for v in verts], local)
    mat_all = np.concatenate(mats)
    ts = TriSet(
        verts=v_all,
        tris=t_all,
        attrs=attrs_all,
        mat=mat_all if (mat_all >= 0).any() else None,
        materials=tuple(materials),
        nodes=tuple(nodes),
    )
    return ts, cloud


def _merge_attrs(per: list[dict[str, np.ndarray]], nverts: list[int], faces: list[np.ndarray]) -> dict[str, np.ndarray]:
    """One attribute array per channel over all geometries: per vertex, or per triangle corner as soon as one
    geometry has per-face colours (every channel then uses the corner layout); missing channels get zeros (UV) or
    white (colour)."""
    out: dict[str, np.ndarray] = {}
    has_uv = any("uv" in a for a in per)
    has_vc = any("color" in a for a in per)
    if any("color_corner" in a for a in per):
        colours, uvs = [], []
        for a, nv, f in zip(per, nverts, faces):
            if "color_corner" in a:
                colours.append(a["color_corner"])
            elif "color" in a:
                colours.append(a["color"][f.reshape(-1)])
            else:
                colours.append(np.ones((3 * len(f), 4)))
            uvs.append(a["uv"][f.reshape(-1)] if "uv" in a else np.zeros((3 * len(f), 2)))
        out["color"] = np.vstack(colours)
        if has_uv:
            out["uv"] = np.vstack(uvs)
        return out
    if has_uv:
        out["uv"] = np.vstack([a.get("uv", np.zeros((n, 2))) for a, n in zip(per, nverts)])
    if has_vc:
        out["color"] = np.vstack([a.get("color", np.ones((n, 4))) for a, n in zip(per, nverts)])
    return out


def _gltf_json(path: Path, data: bytes | None = None) -> dict[str, Any] | None:
    """The JSON of a .glb (first chunk) or .gltf file, or None."""
    raw = _read_bytes(path) if data is None else data
    try:
        if raw[:4] == b"glTF":
            length = struct.unpack("<I", raw[12:16])[0]
            return json.loads(raw[20 : 20 + length].decode("utf-8"))
        return json.loads(raw.decode("utf-8"))
    except (ValueError, struct.error, UnicodeDecodeError):
        return None


def _trimesh_reader(fmt: str, path: Path, units: str | None, ctx: Ctx | None, opts: Mapping[str, Any]) -> Model:
    from cad_for_ai.kernel.pointcloud import PointCloudModel

    path = Path(path)
    name = sidecar.display_name(path)
    opened: list[Path] = []
    scene = _load_scene(path, "glb" if fmt == "glb" else fmt, opened)
    record_files(ctx, opened)  # buffers, materials and textures read besides the file (4.12)
    gltf = fmt in ("gltf", "glb")
    canon = None
    if gltf:
        doc = _gltf_json(path) or {}
        rec = (doc.get("extras") or {}).get("cadforai") if isinstance(doc.get("extras"), dict) else None
        record = rec if isinstance(rec, dict) and rec.get("cadforai") == sidecar.RECORD_VERSION else None
        how = "embedded"
        u = sidecar.resolve_units(units, declared="m", declared_source="gltf_metres", ctx=ctx)
        # mm of the file's metres (the unit folded into the nodes), so the record digest holds whatever units= says
        ts, cloud = _scene_triset(scene, ctx, unit_scale=1000.0)
        to_mm = u.scale / 1000.0
    else:
        record = sidecar.read_record_file(path) if opts.get("sidecar", True) else None
        _record_dep(ctx, path)
        how = "sidecar"
        ts, cloud = _scene_triset(scene, ctx)
        ok, canon = _record_ok(record, ts.corners()) if ts is not None else (record is not None, None)
        u = sidecar.resolve_units(units, record=record, record_ok=ok, ctx=ctx)
        to_mm = u.scale
    sidecar.warn_assumed(ctx, name, u)
    if ts is None:
        if cloud is None:
            raise CadError("E_MODEL_LOAD", f"{name} holds no triangles and no points", _LOAD_FIX)
        pts, col = cloud
        meta = {"format": fmt, "source": name, "units_source": u.source, "scale_applied": float(u.scale)}
        points = pts * to_mm if to_mm != 1.0 else pts
        return PointCloudModel(points=points, colors=col, meta=meta, provenance=provenance(fmt, u))
    return build_triangles(
        ts,
        name=name,
        fmt=fmt,
        units=u,
        record=record,
        record_how=how,
        feature=sidecar.feature_of(opts),
        ctx=ctx,
        heal=bool(opts.get("heal", False)),
        as_kind=str(opts.get("as_kind", "auto")),
        to_mm=to_mm,
        canonical=canon,
    )


@reader("obj", exts=(".obj",), produces=("mesh", "surface"), units="none")
def read_obj(path: Path, *, units: str | None = None, ctx: Ctx | None = None, **opts: Any) -> Model:
    """Wavefront OBJ (+MTL and textures) through trimesh: UV, colours and materials kept; names from the sidecar."""
    return _trimesh_reader("obj", path, units, ctx, opts)


@reader("ply", exts=(".ply",), produces=("mesh", "surface", "pointcloud"), units="none")
def read_ply(path: Path, *, units: str | None = None, ctx: Ctx | None = None, **opts: Any) -> Model:
    """PLY through trimesh: a mesh or surface, or a pointcloud when the file has no faces."""
    return _trimesh_reader("ply", path, units, ctx, opts)


@reader("off", exts=(".off",), produces=("mesh", "surface"), units="none")
def read_off(path: Path, *, units: str | None = None, ctx: Ctx | None = None, **opts: Any) -> Model:
    """OFF through trimesh."""
    return _trimesh_reader("off", path, units, ctx, opts)


@reader("glb", exts=(".glb",), produces=("mesh", "surface", "pointcloud"), units="file")
def read_glb(path: Path, *, units: str | None = None, ctx: Ctx | None = None, **opts: Any) -> Model:
    """Binary glTF through trimesh, in metres (x1000): UV, vertex colours, PBR materials, textures and scene nodes;
    names, tags and intents from extras.cadforai."""
    return _trimesh_reader("glb", path, units, ctx, opts)


@reader("gltf", exts=(".gltf",), produces=("mesh", "surface", "pointcloud"), units="file")
def read_gltf(path: Path, *, units: str | None = None, ctx: Ctx | None = None, **opts: Any) -> Model:
    """glTF (JSON + buffers) through trimesh, like GLB."""
    return _trimesh_reader("gltf", path, units, ctx, opts)


def _groups(model: Model) -> tuple[np.ndarray, np.ndarray, np.ndarray, tuple[str, ...], np.ndarray]:
    """(property vertices (n, 3 + k) mm, tris, labels, channel names, material index per triangle) of a mesh (unwelded
    at property seams) or a surface (per-corner attributes unwelded)."""
    if hasattr(model, "prop_arrays"):
        vp, tris, labels = model.prop_arrays()  # type: ignore[attr-defined]
        props = tuple(model.props)  # type: ignore[attr-defined]
        vp = np.asarray(vp, dtype=np.float64)
        tris = np.asarray(tris, dtype=np.int64)
    else:
        names, cols, per_corner = model.props_layout()  # type: ignore[attr-defined]
        verts = np.asarray(model.verts, dtype=np.float64)  # type: ignore[attr-defined]
        tris = np.asarray(model.tris, dtype=np.int64)  # type: ignore[attr-defined]
        labels = np.asarray(model.labels)  # type: ignore[attr-defined]
        props = tuple(names)
        if cols is None:
            vp = verts
        elif per_corner:
            vp = np.hstack([verts[tris.reshape(-1)], cols])
            tris = np.arange(3 * len(tris), dtype=np.int64).reshape(-1, 3)
        else:
            vp = np.hstack([verts, cols])
    mats = np.array(
        [-1 if model.names.material(int(x)) is None else model.names.material(int(x)) for x in labels], dtype=np.int64
    )
    return vp, tris, np.asarray(labels, dtype=np.uint32), props, mats


def _channel(props: Sequence[str], group: Sequence[str]) -> list[int] | None:
    for i in range(len(props) - len(group) + 1):
        if tuple(props[i : i + len(group)]) == tuple(group):
            return [3 + i + k for k in range(len(group))]
    return None


def _trimesh_meshes(
    model: Model, scale: float, ctx: Ctx | None, *, pbr: bool
) -> tuple[list[tuple[str, Any]], np.ndarray, dict[int, int]]:
    """[(node name, trimesh.Trimesh)] per material group (file units, materials in the model's order), the labels of
    the triangles in the order the meshes hold them, and model material index -> written material index."""
    tm = _trimesh()
    from PIL import Image

    vp, tris, labels, props, mats = _groups(model)
    uv_cols = _channel(props, ("u", "v"))
    col_cols = _channel(props, ("r", "g", "b", "a"))
    materials = tuple(getattr(model, "materials", ()) or ())
    out: list[tuple[str, Any]] = []
    order: list[np.ndarray] = []
    used = [m for m in sorted(set(mats.tolist())) if m >= 0]
    material_map = {m: k for k, m in enumerate(used)}
    for m in sorted(set(mats.tolist())):
        idx = np.flatnonzero(mats == m)
        used, inv = np.unique(tris[idx].reshape(-1), return_inverse=True)
        v = vp[used, :3] * scale
        f = inv.reshape(-1, 3)
        visual = None
        mat = materials[m] if 0 <= m < len(materials) else None
        if mat is not None or uv_cols is not None:
            uv = vp[used][:, uv_cols] if uv_cols is not None else None
            image = None
            if mat is not None and mat.texture:
                found = load_texture(ctx, mat.texture)
                try:
                    if found is None:
                        raise OSError("texture not stored")
                    image = Image.open(io.BytesIO(found[0]))
                    image.load()
                except (OSError, SyntaxError, ValueError):
                    image = None
                    if ctx is not None:
                        ctx.warn(
                            "W_ATTRIBUTES_LOST",
                            f"the texture of material {mat.name} is missing or unreadable; written without it",
                            lost=["texture"],
                        )
            rgba = [round(c * 255) for c in (mat.base_color if mat is not None else (0.8, 0.8, 0.8, 1.0))]
            mname = mat.name if mat is not None else "default"
            if pbr:
                material = tm.visual.material.PBRMaterial(
                    name=mname,
                    baseColorFactor=rgba,
                    baseColorTexture=image,
                    metallicFactor=float(mat.metallic) if mat is not None else 0.0,
                    roughnessFactor=float(mat.roughness) if mat is not None else 1.0,
                )
            else:
                material = tm.visual.material.SimpleMaterial(name=mname, image=image, diffuse=rgba)
            visual = tm.visual.TextureVisuals(uv=uv, material=material)
        elif col_cols is not None:
            colours = np.clip(np.round(vp[used][:, col_cols] * 255.0), 0, 255).astype(np.uint8)
            visual = tm.visual.ColorVisuals(vertex_colors=colours)
        mesh = tm.Trimesh(vertices=v, faces=f, visual=visual, process=False)
        node = _node_name(mat.name if mat is not None else "part", len(out))
        out.append((node, mesh))
        order.append(idx)
    written = labels[np.concatenate(order)] if order else np.zeros(0, dtype=np.uint32)
    return out, written, material_map


def _node_name(text: str, k: int) -> str:
    """Zero-padded, so reading the nodes back in name order keeps the material order."""
    clean = re.sub(r"[^A-Za-z0-9_]", "_", text) or "part"
    return f"{k:04d}_{clean}"


def _write_trimesh(
    fmt: str, model: Model, path: Path, units: str, ctx: Ctx | None, opts: Mapping[str, Any]
) -> dict[str, Any]:
    tm = _trimesh()
    path = Path(path)
    gltf = fmt in ("glb", "gltf")
    # glTF is in metres: positions are written in mm under a node scale of 0.001, so float32 keeps mm precision
    # (positions in metres would move a 30 mm edge by 7e-7 mm) while every viewer shows metres.
    scale = 1.0 if gltf else 1.0 / sidecar.UNIT_MM[units]
    meshes, written_labels, material_map = _trimesh_meshes(model, scale, ctx, pbr=gltf)
    if not meshes:
        raise CadError("E_GEOM_EMPTY", f"the {model.kind} has no triangles to write", "write a non-empty model")
    keeps_materials = fmt in ("glb", "gltf", "obj")
    extra: list[Path] = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if gltf:
            scene = tm.Scene()
            to_metres = np.diag([0.001, 0.001, 0.001, 1.0])
            for node, mesh in meshes:
                scene.add_geometry(mesh, node_name=node, geom_name=node, transform=to_metres)
            corners = np.vstack([np.asarray(m.vertices)[np.asarray(m.faces)] for _, m in meshes])
            record = None
            if bool(opts.get("sidecar", True)):
                record = sidecar.triangle_record(
                    model, corners=corners, labels=written_labels, units="m", material_map=material_map
                )

            def post(tree: dict[str, Any]) -> None:
                if record is not None:
                    tree.setdefault("extras", {})["cadforai"] = record
                tree.setdefault("asset", {})["generator"] = "CAD_For_AI"

            if fmt == "glb":
                data = tm.exchange.gltf.export_glb(scene, tree_postprocessor=post)
                atomic_write_bytes(path, data)
            else:
                files = tm.exchange.gltf.export_gltf(scene, tree_postprocessor=post, embed_buffers=True)
                for fname, blob in sorted(files.items()):
                    target = path if fname == "model.gltf" else path.with_name(fname)
                    atomic_write_bytes(target, blob if isinstance(blob, bytes) else str(blob).encode("utf-8"))
                    if target != path:
                        extra.append(target)
            side = None
            warn_lost_attributes(model, ctx, fmt, keeps=("uv", "color", "materials"))
        else:
            if fmt == "obj":
                scene = tm.Scene()
                for node, mesh in meshes:
                    scene.add_geometry(mesh, node_name=node, geom_name=node)
                mtl = path.with_suffix(".mtl").name
                text, files = tm.exchange.obj.export_obj(
                    scene if len(meshes) > 1 else meshes[0][1],
                    include_texture=True,
                    return_texture=True,
                    digits=10,
                    mtl_name=mtl,
                    header="CAD_For_AI",
                )
                atomic_write_bytes(path, text.encode("utf-8"))
                for fname, blob in sorted(files.items()):
                    target = path.with_name(fname)
                    atomic_write_bytes(target, blob if isinstance(blob, bytes) else str(blob).encode("utf-8"))
                    extra.append(target)
                warn_lost_attributes(model, ctx, fmt, keeps=("uv", "color", "materials"))
            else:
                merged = tm.util.concatenate([m for _, m in meshes]) if len(meshes) > 1 else meshes[0][1]
                if fmt == "ply":
                    data = tm.exchange.ply.export_ply(
                        merged, encoding="binary" if opts.get("binary", True) else "ascii"
                    )
                    atomic_write_bytes(path, data)
                    warn_lost_attributes(model, ctx, fmt, keeps=("color",))
                else:
                    atomic_write_bytes(path, tm.exchange.off.export_off(merged, digits=10).encode("ascii"))
                    warn_lost_attributes(model, ctx, fmt)
            side = None
            if bool(opts.get("sidecar", True)):
                ts, _ = _scene_triset(_load_scene(path, fmt), None, materials_too=False)
                corners = ts.corners() if ts is not None else np.zeros((0, 3, 3))
                # the triangles as read back, in their file order; labels matched through the canonical order
                file_labels = _labels_in_file_order(meshes, written_labels, corners)
                record = sidecar.triangle_record(
                    model,
                    corners=corners,
                    labels=file_labels,
                    units=units,
                    material_map=material_map if keeps_materials else {},
                )
                side = sidecar.write_record_file(path, record)
    if fmt in ("ply", "glb", "gltf"):  # float32 positions (OBJ and OFF are written with 10 decimals)
        _warn_float32(ctx, [np.asarray(m.vertices, dtype=np.float64) for _, m in meshes], 1.0 / scale, fmt)
    size = path.stat().st_size + sum(p.stat().st_size for p in extra)
    return {
        "bytes": int(size),
        "tris": len(written_labels),
        "faces": _faces_count(model, written_labels),
        "sidecar": side,
        "extra_files": [p.name for p in extra],
    }


def _warn_float32(ctx: Ctx | None, coords: Sequence[np.ndarray], unit_mm: float, fmt: str) -> None:
    """W_LOW_RESOLUTION when storing coordinates (file units, unit_mm mm each) as float32 moves a vertex by more than
    kernel.stl.FLOAT32_LOSS_MM (2.7), as the STL writer does."""
    from cad_for_ai.kernel.stl import FLOAT32_LOSS_MM

    loss = 0.0
    for v in coords:
        if len(v):
            loss = max(loss, float(np.abs(v.astype(np.float32).astype(np.float64) - v).max()) * abs(unit_mm))
    if loss > FLOAT32_LOSS_MM and ctx is not None:
        ctx.warn(
            "W_LOW_RESOLUTION",
            f"{fmt.upper()} float32 coordinates move vertices by up to {loss:.4g} mm",
            loss_mm=loss,
        )


def _labels_in_file_order(meshes: list[tuple[str, Any]], written: np.ndarray, corners_read: np.ndarray) -> np.ndarray:
    """The labels of the triangles in the order the file was read back: both sides in canonical order."""
    corners_written = np.vstack([np.asarray(m.vertices)[np.asarray(m.faces)] for _, m in meshes])
    order_w, _ = sidecar.canonical_triangles(corners_written)
    order_r, _ = sidecar.canonical_triangles(corners_read)
    out = np.zeros(len(corners_read), dtype=np.uint32)
    if len(order_r) == len(order_w):
        out[order_r] = written[order_w]
    return out


@writer("obj", exts=(".obj",), accepts=("mesh", "surface"))
def write_obj(
    model: Model,
    path: Path,
    *,
    units: str = "mm",
    tol_mm: float = 0.01,
    angle_deg: float = 2.0,
    ctx: Ctx | None = None,
    **opts: Any,
) -> dict[str, Any]:
    """OBJ (+MTL and PNG textures next to it) through trimesh, one object per material; sidecar with names."""
    return _write_trimesh("obj", model, path, units, ctx, opts)


@writer("ply", exts=(".ply",), accepts=("mesh", "surface", "pointcloud"))
def write_ply(
    model: Model,
    path: Path,
    *,
    units: str = "mm",
    tol_mm: float = 0.01,
    angle_deg: float = 2.0,
    ctx: Ctx | None = None,
    **opts: Any,
) -> dict[str, Any]:
    """Binary (default) or ASCII PLY through trimesh with vertex colours; sidecar with names. Point clouds are written
    as vertices without faces (lib.formats.pointcloud)."""
    if model.kind == "pointcloud":
        from cad_for_ai.lib.formats.pointcloud import write_ply_points

        out = write_ply_points(model, Path(path), units=units, binary=bool(opts.get("binary", True)))
        return {**out, "sidecar": None}
    return _write_trimesh("ply", model, path, units, ctx, opts)


@writer("off", exts=(".off",), accepts=("mesh", "surface"))
def write_off(
    model: Model,
    path: Path,
    *,
    units: str = "mm",
    tol_mm: float = 0.01,
    angle_deg: float = 2.0,
    ctx: Ctx | None = None,
    **opts: Any,
) -> dict[str, Any]:
    """OFF through trimesh (geometry only); sidecar with names."""
    return _write_trimesh("off", model, path, units, ctx, opts)


@writer("glb", exts=(".glb",), accepts=("mesh", "surface"))
def write_glb(
    model: Model,
    path: Path,
    *,
    units: str = "mm",
    tol_mm: float = 0.01,
    angle_deg: float = 2.0,
    ctx: Ctx | None = None,
    **opts: Any,
) -> dict[str, Any]:
    """Binary glTF in metres (/1000), one primitive per material with UV, vertex colours, PBR materials and
    textures; names, tags and intents in extras.cadforai."""
    return _write_trimesh("glb", model, path, "m", ctx, opts)


@writer("gltf", exts=(".gltf",), accepts=("mesh", "surface"))
def write_gltf(
    model: Model,
    path: Path,
    *,
    units: str = "mm",
    tol_mm: float = 0.01,
    angle_deg: float = 2.0,
    ctx: Ctx | None = None,
    **opts: Any,
) -> dict[str, Any]:
    """glTF JSON with embedded buffers, like GLB."""
    return _write_trimesh("gltf", model, path, "m", ctx, opts)


# --- sniffing ----------------------------------------------------------------------------------------------------------

_DXF_RE = re.compile(rb"^\s*0\s*\r?\n\s*SECTION", re.ASCII)
_OBJ_RE = re.compile(rb"^\s*v\s+[-+.\d]", re.MULTILINE)
_XYZ_RE = re.compile(rb"^\s*[-+.\deE]+[\s,;]+[-+.\deE]+[\s,;]+[-+.\deE]+", re.MULTILINE)


def sniff(data: bytes, name: str | None = None) -> str | None:
    """The format of file bytes from their content (inline content without format=): 3mf, glb, gltf, ply, off,
    step, iges, brep, stl, svg, dxf, obj, xyz; None when nothing matches."""
    head = data[:4096]
    stripped = head.lstrip()
    if head[:4] == b"PK\x03\x04":
        import zipfile

        with contextlib.suppress(zipfile.BadZipFile, OSError):
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = {n.lower() for n in zf.namelist()}
            if any(n.endswith(".model") and n.startswith("3d/") for n in names):
                return "3mf"
        return None
    if head[:4] == b"glTF":
        return "glb"
    if stripped[:3] == b"ply":
        return "ply"
    if re.match(rb"^[CN4ST]*OFF\b", stripped):
        return "off"
    if b"ISO-10303-21" in head:
        return "step"
    if b"DBRep_DrawableShape" in head or b"CASCADE Topology" in head:
        return "brep"
    if len(data) >= 84:
        n = int.from_bytes(data[80:84], "little")
        if len(data) == 84 + 50 * n:
            return "stl"
    if stripped[:5].lower() == b"solid" and b"facet" in data[:8192].lower():
        return "stl"
    if b"<svg" in head:
        return "svg"
    if _DXF_RE.match(head):
        return "dxf"
    if len(head) > 72 and head[72:73] == b"S" and b"\n" in head:
        return "iges"
    if stripped[:1] == b"{" and b'"asset"' in data[:65536]:
        return "gltf"
    if _OBJ_RE.search(head) and re.search(rb"^\s*f\s+\d", data[:65536], re.MULTILINE):
        return "obj"
    if _XYZ_RE.search(head):
        return "xyz"
    return None


# --- kind conversions on import -----------------------------------------------------------------------------------------


def convert_kind(model: Model, as_kind: str, *, ctx: Ctx | None, tol_mm: float, angle_deg: float) -> Model:
    """The model as `as_kind` (io.read as_kind=): mesh <-> surface, triangles -> pointcloud (their vertices),
    brep -> mesh/surface (tessellated at tol_mm/angle_deg), asm -> mesh (parts placed) or brep (compound), sketch <->
    flat; anything else E_KERNEL_MISMATCH. mesh -> brep is never implicit (model.convert to=brep). Solids and parts that
    overlap stay bodies of their own in the mesh (`judged` unites them)."""
    kind = model.kind
    if as_kind in ("auto", kind):
        return model
    if as_kind == "surface" and kind == "mesh":
        return model.to_surface()  # type: ignore[attr-defined]
    if as_kind == "mesh" and kind == "surface":
        return model.to_mesh(ctx=ctx)  # type: ignore[attr-defined]
    if as_kind == "pointcloud" and kind in ("mesh", "surface"):
        from cad_for_ai.kernel.pointcloud import PointCloudModel

        verts, _, _ = triangles_of(model)
        pts = np.unique(verts, axis=0)
        return PointCloudModel(points=pts, meta=dict(model.meta), provenance=model.provenance)
    if as_kind in ("mesh", "surface", "pointcloud") and kind == "brep":
        from cad_for_ai.kernel.convert import to_mesh

        max_tris = int(getattr(getattr(ctx, "settings", None), "max_tris", 5_000_000) or 5_000_000)
        mesh = to_mesh(model, tol_mm=tol_mm, angle_deg=angle_deg, max_tris=max_tris, ctx=ctx)
        return convert_kind(mesh, as_kind, ctx=ctx, tol_mm=tol_mm, angle_deg=angle_deg)
    if as_kind in ("mesh", "surface", "pointcloud") and kind == "asm":
        merged = _asm_mesh(model, ctx=ctx, tol_mm=tol_mm, angle_deg=angle_deg)
        return convert_kind(merged, as_kind, ctx=ctx, tol_mm=tol_mm, angle_deg=angle_deg)
    if as_kind == "brep" and kind == "asm":
        from cad_for_ai.lib.formats import step

        return step.asm_compound(model)
    if as_kind in ("sketch", "flat") and kind in ("sketch", "flat"):
        from cad_for_ai.lib.formats import dxf

        return dxf.sketch_flat(model, as_kind)
    if as_kind == "brep" and kind in ("mesh", "surface"):
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"a {kind} never becomes a B-rep implicitly",
            "read it as a mesh, then convert it with model.convert to=brep method=faceted|primitives",
            param="as_kind",
        )
    raise CadError(
        "E_KERNEL_MISMATCH",
        f"a {kind} file cannot be read as {as_kind}",
        "pass as_kind=auto (the file's own kind) or a kind the file holds",
        param="as_kind",
        retry={"as_kind": "auto"},
    )


def judged(model: Model, *, ctx: Ctx | None) -> Model:
    """The mesh of several solids or parts as one valid solid (kernel.bodies): those that overlap are united, with
    W_BODIES_FAULTY. A surface stays as it is, with the same warning."""
    from cad_for_ai.kernel.bodies import judge_model, put_right, warn_faults

    name = str(model.meta.get("source") or "the model")
    if model.kind == "mesh":
        found = judge_model(model, ctx=ctx)  # type: ignore[arg-type]
        warn_faults(found, name, ctx=ctx)
        return put_right(model, found, name=name, ctx=ctx)  # type: ignore[arg-type]
    if model.kind == "surface":
        with contextlib.suppress(CadError):  # not closed: the reader said so
            warn_faults(model.judged(ctx=ctx), name, ctx=ctx, solid=False)  # type: ignore[attr-defined]
    return model


def as_written(ctx: Ctx, ref: str | Model) -> Model:
    """The model behind a ref, to be judged and not to be used: of a file whose bodies had to be put right on reading, the
    surface that it holds."""
    from cad_for_ai.core.refs import parse_model_ref

    before = len(ctx.warnings)
    model = ctx.load(ref)
    if model.kind != "asm" and any(w["code"] == "W_BODIES_FAULTY" for w in ctx.warnings[before:]):
        parsed = parse_model_ref(str(ref))
        if parsed.kind == "file":
            file = Path(ctx.workspace.file_path(parsed.value))
            del ctx.warnings[before:]  # they say what was done to the solid
            return find_extension("reader", None, file).func(file, units=None, ctx=ctx, as_kind="surface")
    return model


def asm_has_brep(model: Model) -> bool:
    """True when an assembly has a B-rep part (its triangles are then a tessellation, not exact)."""
    if model.kind != "asm":
        return False
    return any(model.part_model(p).kind == "brep" for p in model.parts)  # type: ignore[attr-defined]


def _part_feature(part: str, feature: str) -> str:
    """The feature id of a part's faces in a merged assembly mesh: <part>_<feature> ([a-z][a-z0-9_]*)."""
    text = re.sub(r"[^a-z0-9_]", "_", f"{part}_{feature}".lower()).strip("_") or "part"
    return text if text[0].isalpha() else "p" + text


def _qualified(name: str, part: str, label: int) -> str:
    """A face name of one part made unique among the parts: its feature prefixed with the part name
    (import.f1 of part box -> box_import.f1)."""
    from cad_for_ai.kernel.names import Name

    try:
        parsed = Name.parse(name)
    except CadError:
        return f"{_part_feature(part, 'face')}.f{int(label)}"
    return str(Name(_part_feature(part, parsed.feature), parsed.role, parsed.key, parsed.split))


def _asm_mesh(model: Model, *, ctx: Ctx | None, tol_mm: float, angle_deg: float) -> MeshModel:
    """The parts of an assembly placed at their home pose, as one mesh (one body per part instance). With several
    parts every face name is qualified by its part (feature <part>_<feature>), so faces of different parts never
    share a label; B-rep parts are tessellated (provenance.tess holds the largest chord tolerance used)."""
    import dataclasses

    from cad_for_ai.kernel.mesh import MeshModel

    verts: list[np.ndarray] = []
    tris: list[np.ndarray] = []
    labels: list[np.ndarray] = []
    table = NameTable()
    offset = 0
    tess_tol: float | None = None
    placed = model.pose({})  # type: ignore[attr-defined]
    parts = sorted(model.parts)  # type: ignore[attr-defined]
    for part in parts:
        sub = model.part_model(part)  # type: ignore[attr-defined]
        if sub.kind == "brep":
            sub = convert_kind(sub, "mesh", ctx=ctx, tol_mm=tol_mm, angle_deg=angle_deg)
            tess = getattr(sub.provenance, "tess", None) or {}
            tess_tol = max(tess_tol or 0.0, float(tess.get("tol_mm", tol_mm)))
        if sub.kind not in ("mesh", "surface"):
            raise CadError("E_KERNEL_MISMATCH", f"part {part} is a {sub.kind}", "read the assembly as_kind=asm")
        v, t, lab = triangles_of(sub)
        m4 = np.asarray(placed[part], dtype=np.float64)
        v = v @ m4[:3, :3].T + m4[:3, 3]
        if np.linalg.det(m4[:3, :3]) < 0:  # assemblies read before mirrors went into the mesh of a part
            t = t[:, ::-1]
        remap: dict[int, int] = {}
        for label, nm in sub.names.items():
            if len(parts) > 1:
                nm = _qualified(nm, part, label)
            same = [i for i in table.ids(nm) if table.name(i) == nm]
            new = same[0] if same else table.next_label()
            if not same:
                table.add(nm, [new])
            remap[label] = new
        lab2 = np.array([remap.get(int(x), 0) for x in lab], dtype=np.uint32)
        verts.append(v)
        tris.append(t + offset)
        labels.append(lab2)
        offset += len(v)
    if not tris:
        raise CadError("E_GEOM_EMPTY", "the assembly has no parts", "read a file with parts")
    prov = model.provenance
    if tess_tol is not None:
        tess = {"tol_mm": tess_tol, "angle_deg": float(angle_deg)}
        if prov is None:
            prov = Provenance(op="io.read", params_hash="", inputs=(), kernels=MappingProxyType({}), tess=tess)
        else:
            prov = dataclasses.replace(prov, tess=tess)
    return MeshModel.from_arrays(
        np.vstack(verts), np.vstack(tris), np.concatenate(labels), table, feature="import"
    ).evolve(meta=dict(model.meta), provenance=prov)


# --- io.info -------------------------------------------------------------------------------------------------------------


def info_mesh(path: Path, fmt: str) -> dict[str, Any]:
    """io.info of a triangle file from its header or a line count (no geometry is built): STL triangle count and
    binary/ascii, OBJ vertices/faces/objects, PLY and OFF element counts, glTF meshes, triangles and version."""
    path = Path(path)
    data = _read_bytes(path)
    if fmt == "stl":
        if len(data) >= 84:
            n = int.from_bytes(data[80:84], "little")
            if len(data) == 84 + 50 * n:
                return {"tris": n, "objects": 1, "version": "binary"}
        return {"tris": len(re.findall(rb"facet\s+normal", data, re.IGNORECASE)), "objects": 1, "version": "ascii"}
    if fmt == "obj":
        verts = len(re.findall(rb"^\s*v\s", data, re.MULTILINE))
        faces = re.findall(rb"^\s*f\s+([^\r\n]*)", data, re.MULTILINE)
        tris = sum(max(0, len(f.split()) - 2) for f in faces)
        objects = len(re.findall(rb"^\s*[og]\s", data, re.MULTILINE)) or (1 if faces else 0)
        return {"tris": tris, "faces": len(faces), "points": None if faces else verts, "objects": objects}
    if fmt == "ply":
        end = data.find(b"end_header")
        head = data[: end if end > 0 else 4096].decode("ascii", "replace")
        version = re.search(r"^format\s+(\S+\s+\S+)", head, re.MULTILINE)
        nv = re.search(r"^element\s+vertex\s+(\d+)", head, re.MULTILINE)
        nf = re.search(r"^element\s+face\s+(\d+)", head, re.MULTILINE)
        faces = int(nf.group(1)) if nf else 0
        return {
            "faces": faces or None,
            "tris": _ply_tris(data, head, end) if faces else None,
            "points": int(nv.group(1)) if nv and not faces else None,
            "objects": 1,
            "version": version.group(1) if version else None,
        }
    if fmt == "off":
        text = re.sub(rb"#[^\n]*", b"", data).split(b"OFF", 1)[-1].decode("ascii", "replace")
        nums = text.split()
        try:
            nverts, nfaces = int(nums[0]), int(nums[1])
        except (IndexError, ValueError):
            return {"faces": None, "objects": 1}
        rows = [line.split() for line in text.splitlines() if line.strip()][1 + nverts : 1 + nverts + nfaces]
        tris = sum(max(0, int(r[0]) - 2) for r in rows if r and r[0].isdigit())
        return {"faces": nfaces, "tris": tris if len(rows) == nfaces else None, "objects": 1}
    if fmt in ("glb", "gltf"):
        doc = _gltf_json(path, data) or {}
        tris = 0
        accessors = doc.get("accessors") or []
        for mesh in doc.get("meshes") or []:
            for prim in mesh.get("primitives") or []:
                if prim.get("mode", 4) != 4:
                    continue
                idx = prim.get("indices")
                if isinstance(idx, int) and 0 <= idx < len(accessors):
                    tris += int(accessors[idx].get("count", 0)) // 3
                else:
                    pos = (prim.get("attributes") or {}).get("POSITION")
                    if isinstance(pos, int) and 0 <= pos < len(accessors):
                        tris += int(accessors[pos].get("count", 0)) // 3
        return {
            "units_declared": "m",
            "objects": len(doc.get("meshes") or []),
            "tris": tris,
            "version": str((doc.get("asset") or {}).get("version") or "") or None,
        }
    raise CadError("E_PARAM_RANGE", f"no header reader for {fmt}", "pass a mesh format", param="format")


_PLY_SIZES = {
    "char": 1, "uchar": 1, "int8": 1, "uint8": 1, "short": 2, "ushort": 2, "int16": 2, "uint16": 2,
    "int": 4, "uint": 4, "int32": 4, "uint32": 4, "float": 4, "float32": 4, "double": 8, "float64": 8,
}  # fmt: skip


def _ply_tris(data: bytes, head: str, end: int) -> int | None:
    """Triangles of a PLY's face element (sum of n - 2 over its polygons) without building geometry: ASCII from the
    face lines; binary when the vertex element has fixed-size properties (all-triangle files in one step)."""
    nv = re.search(r"^element\s+vertex\s+(\d+)", head, re.MULTILINE)
    nf = re.search(r"^element\s+face\s+(\d+)", head, re.MULTILINE)
    if nv is None or nf is None or end < 0:
        return None
    n_vert, n_face = int(nv.group(1)), int(nf.group(1))
    body_start = data.find(b"\n", end) + 1
    if "ascii" in head:
        lines = data[body_start:].decode("ascii", "replace").splitlines()
        rows = [ln.split() for ln in lines[n_vert : n_vert + n_face]]
        return sum(max(0, int(r[0]) - 2) for r in rows if r and r[0].isdigit())
    elements = re.findall(r"^element\s+(\w+)\s+(\d+)((?:\s*\nproperty[^\n]*)*)", head, re.MULTILINE)
    offset = body_start
    for el_name, count, props in elements:
        rows = [p.split() for p in props.strip().splitlines()]
        if el_name == "face":
            lists = [r for r in rows if len(r) >= 5 and r[1] == "list"]
            if len(lists) != 1 or len(rows) != 1:
                return None
            csize, isize = _PLY_SIZES.get(lists[0][2]), _PLY_SIZES.get(lists[0][3])
            if csize is None or isize is None:
                return None
            if len(data) - offset == n_face * (csize + 3 * isize) and n_face:
                return n_face  # every face a triangle
            fmt_c = {1: "B", 2: "H", 4: "I"}[csize]
            order = "<" if "little" in head else ">"
            tris, pos = 0, offset
            for _ in range(n_face):
                (n,) = struct.unpack_from(order + fmt_c, data, pos)
                tris += max(0, int(n) - 2)
                pos += csize + int(n) * isize
            return tris
        sizes = [_PLY_SIZES.get(r[1]) for r in rows if len(r) >= 3 and r[0] == "property"]
        if any(s is None for s in sizes) or any(r[1] == "list" for r in rows if len(r) > 1):
            return None
        offset += int(count) * sum(s for s in sizes if s is not None)
    return None


# --- support of the io ops ------------------------------------------------------------------------------------------------


def format_names(kind: str) -> list[str]:
    """The registered format names of readers ("reader") or writers ("writer"), sorted."""
    from cad_for_ai.core.registry import active

    reg = active()
    try:
        keys = reg.extension_keys(kind)
    except Exception:  # noqa: BLE001 - a registry without the index lists what this process registered
        from cad_for_ai.core.extensions import extension_records

        keys = [key for _k, key, _m in extension_records(kind)]
    return sorted(k for k in keys if not k.startswith("."))


def find_extension(kind: str, fmt: str | None, path: Path | None, *, param: str = "format") -> Any:
    """The ReaderSpec / WriterSpec for format `fmt` (a format name or an extension) or, without it, for the file
    extension of `path`; E_PARAM_RANGE (param format) listing the registered formats when there is none."""
    from cad_for_ai.core.registry import active

    reg = active()
    keys: list[str] = []
    if fmt:
        f = str(fmt).strip().lower()
        keys = [f.lstrip("."), "." + f.lstrip(".")]
    elif path is not None:
        suffix = Path(path).suffix.lower()
        if suffix:
            keys = [suffix]
    for key in keys:
        spec = reg.extension(kind, key)
        if spec is not None and callable(getattr(spec, "func", None)):
            return spec
    known = format_names(kind)
    what = repr(fmt) if fmt else (repr(Path(path).suffix) if path is not None and Path(path).suffix else "this file")
    import difflib

    close = difflib.get_close_matches(str(fmt or "").lower().lstrip("."), known, n=3, cutoff=0.6) if fmt else []
    raise CadError(
        "E_PARAM_RANGE",
        f"no {kind} for {what}",
        "pass format= with one of the formats in allowed" if fmt or path is None else "pass format= (allowed)",
        param=param,
        allowed=known,
        did_you_mean=close,
    )


def inline_file(ctx: Ctx, content: str, encoding: str, fmt: str | None) -> tuple[Path, str]:
    """Write inline content (text, or base64 for binary files) to a temp file of the call; returns (path, format
    name). The format is format= or sniffed from the bytes; E_TOO_LARGE above settings.max_inline_mb."""
    import base64
    import binascii

    limit_mb = float(getattr(getattr(ctx, "settings", None), "max_inline_mb", 20.0) or 20.0)
    if len(content) > limit_mb * 1e6:
        raise CadError(
            "E_TOO_LARGE",
            f"inline content of {len(content) / 1e6:.3g} MB is over settings.max_inline_mb = {limit_mb:g} MB",
            "write the file into the workspace and pass path=, or raise settings.max_inline_mb in cadforai.json",
            param="content",
        )
    if encoding == "base64":
        try:
            data = base64.b64decode(content.encode("ascii"), validate=False)
        except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
            raise CadError(
                "E_PARAM_TYPE",
                f"content is not valid base64 ({exc})",
                "encode the file bytes as base64, or pass encoding=text for text files",
                param="content",
            ) from exc
    else:
        data = content.encode("utf-8")
    if not data:
        raise CadError("E_PARAM_RANGE", "content is empty", "pass the file's text or its base64", param="content")
    if fmt:
        name = str(fmt).strip().lower().lstrip(".")
    else:
        found = sniff(data)
        if found is None:
            hinted = base64_hint(content) if encoding == "text" else None
            if hinted is not None:
                raise base64_error(hinted)
            raise CadError(
                "E_PARAM_MISSING",
                "the format of the inline content cannot be recognised",
                "pass format= (stl, 3mf, obj, ply, off, glb, step, dxf, svg, xyz, ...)",
                param="format",
                allowed=format_names("reader"),
            )
        name = found
    spec = find_extension("reader", name, None)
    target = ctx.tmpdir() / f"inline{spec.exts[0]}"
    target.write_bytes(data)
    return target, spec.fmt


_BASE64_RE = re.compile(r"[A-Za-z0-9+/\r\n]+={0,2}\s*")


def base64_hint(content: str) -> str | None:
    """The format of text content that is really base64 of a file (sent without encoding=base64): the sniffed format
    of the decoded bytes, or None when the text is not plain base64 of a recognisable file."""
    import base64
    import binascii

    text = str(content).strip()
    if len(text) < 16 or not _BASE64_RE.fullmatch(text):
        return None
    try:
        data = base64.b64decode("".join(text.split()), validate=True)
    except (binascii.Error, ValueError):
        return None
    return sniff(data)


def base64_error(fmt: str) -> CadError:
    """E_PARAM_RANGE for base64 content sent as text, with the retry patch encoding=base64."""
    return CadError(
        "E_PARAM_RANGE",
        f"content looks like base64 of a {fmt} file but was read as text",
        "pass encoding=base64 with base64 content",
        param="encoding",
        retry={"encoding": "base64"},
        allowed=["text", "base64"],
    )


def model_stats(model: Model) -> dict[str, Any]:
    """The io.read metrics of a model: bodies, faces, tris, points, volume_mm3, area_mm2, bbox_min_mm, bbox_max_mm,
    watertight, names (None where a metric does not apply)."""
    out: dict[str, Any] = {
        "bodies": None,
        "faces": None,
        "tris": None,
        "points": None,
        "volume_mm3": None,
        "area_mm2": None,
        "watertight": None,
        "names": len(model.names.names()),
    }
    kind = model.kind
    if kind == "mesh":
        out.update(
            bodies=model.bodies(),  # type: ignore[attr-defined]
            faces=len(model.label_groups()),  # type: ignore[attr-defined]
            tris=model.tris(),  # type: ignore[attr-defined]
            volume_mm3=model.volume_mm3(),  # type: ignore[attr-defined]
            watertight=True,
        )
    elif kind == "surface":
        st = model.stats()  # type: ignore[attr-defined]
        out.update(
            bodies=int(st["components"]),
            faces=len({int(x) for x in np.unique(model.labels)}),  # type: ignore[attr-defined]
            tris=int(st["tris"]),
            watertight=_closed_solid(model),
        )
    elif kind == "pointcloud":
        out.update(points=len(model.points))  # type: ignore[attr-defined]
    elif kind == "brep":
        from cad_for_ai.lib.formats.step import brep_stats

        out.update(brep_stats(model))
    elif kind in ("sketch", "flat"):
        out["faces"], out["area_mm2"] = _profile_stats(model)
    elif kind == "asm":
        total_v, bodies, faces, tris, names = 0.0, 0, 0, 0, 0
        have_volume = True
        for part in sorted(model.parts):  # type: ignore[attr-defined]
            sub = model_stats(model.part_model(part))  # type: ignore[attr-defined]
            if sub["volume_mm3"] is None:
                have_volume = False
            else:
                total_v += float(sub["volume_mm3"])
            bodies += int(sub["bodies"] or 0)
            faces += int(sub["faces"] or 0)
            tris += int(sub["tris"] or 0)
            names += int(sub["names"] or 0)
        out.update(
            bodies=bodies,
            faces=faces,
            tris=tris or None,
            names=names,
            volume_mm3=total_v if have_volume else None,
        )
    try:
        if kind in ("sketch", "flat"):
            lo, hi = _bbox_2d(model)
        else:
            lo, hi = model.bbox()
        out["bbox_min_mm"], out["bbox_max_mm"] = [float(v) for v in lo], [float(v) for v in hi]
    except (CadError, ValueError):
        out["bbox_min_mm"] = out["bbox_max_mm"] = None
    return out


def _closed_solid(model: Model) -> bool:
    """True when a surface's triangles are a valid closed solid as they stand: closed edges alone are not enough (an
    inside-out box, two bodies that overlap or a flipped triangle are none)."""
    try:
        found = model.judged()  # type: ignore[attr-defined]
    except CadError:
        return False
    return not found.faults and not found.empty


def _bbox_2d(model: Model) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """The exact bounding box of a sketch or flat (arc and circle extremes, lib.formats.dxf.entity_bbox); the core's
    bbox samples arcs at 0.01 mm. Sketches on a plane other than XY keep the core's box."""
    from cad_for_ai.lib.formats.dxf import entity_bbox

    if model.kind == "sketch":
        plane = getattr(model, "plane", None)
        if plane is not None and not _xy_plane(plane):
            return model.bbox()
        ents = [e for e in model.entities if not e.get("construction")]  # type: ignore[attr-defined]
    else:
        ents = [e for layer in model.layers.values() for e in layer]  # type: ignore[attr-defined]
    box = entity_bbox(ents)
    if box is None:
        return model.bbox()
    return (box[0], box[1], 0.0), (box[2], box[3], 0.0)


def _xy_plane(plane: Any) -> bool:
    """True for the XY plane at the origin (origin, x and normal of a sketch plane)."""
    try:
        rows = [tuple(float(c) for c in v) for v in plane]
    except (TypeError, ValueError):
        return False
    return len(rows) >= 3 and rows[0] == (0.0, 0.0, 0.0) and rows[1] == (1.0, 0.0, 0.0) and rows[2] == (0.0, 0.0, 1.0)


# Layers whose closed loops are not part outlines: dimensions, hatching, hidden lines, bend lines.
_NOT_PROFILE_LAYERS = ("DIM", "HATCH", "HIDDEN", "BEND")


def _profile_stats(model: Model) -> tuple[int, float]:
    """(closed profiles, their area in mm2: exact for arcs and circles) of a sketch, or of a flat: the closed loops
    of all its layers nested together (holes drawn on another layer than the outline are holes), except DIM*,
    HATCH*, HIDDEN* and BEND* layers."""
    from cad_for_ai.kernel.sketch import arc_table, entity_loops, nest_loops

    if model.kind == "sketch":
        profiles = model.profiles()  # type: ignore[attr-defined]
        return len(profiles), float(sum(p.area_mm2 for p in profiles))
    ents: list[dict[str, Any]] = []
    for layer, layer_ents in model.layers.items():  # type: ignore[attr-defined]
        if str(layer).upper().startswith(_NOT_PROFILE_LAYERS):
            continue
        ents.extend({**dict(e), "id": f"{layer}/{e.get('id', len(ents))}"} for e in layer_ents)
    loops, _open = entity_loops(ents)
    profiles = nest_loops(loops, arc_table(ents))
    return len(profiles), float(sum(p.area_mm2 for p in profiles))
