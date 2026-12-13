"""3MF reader and writer on zipfile and xml.etree (section 8.2; lxml is never needed, trimesh never imported).

Reader: the root model part (from _rels/.rels, else 3D/3dmodel.model), objects with meshes or components (also
components in other model parts through the production extension's p:path), build items with their transforms,
base materials (a Material per base) and colour groups (per-corner colours), the `unit` attribute (micron ...
meter), and the embedded record Metadata/cadforai.json. One build item gives a mesh (or a surface with W_NOT_SOLID);
several give an `asm` whose parts are the items' objects placed by the item transforms.

Writer: unit attribute, one object per part, base materials from the model's material table, metadata
Application "CAD_For_AI", the record Metadata/cadforai.json; deterministic bytes (fixed zip timestamps, sorted
entries). Coordinates are written with 12 significant digits; the record digest is taken on the values as written.

3MF transforms are row-vector 4x3 matrices "m00 m01 m02 m10 ... m32": p' = [x y z 1] M; a 4x4 column matrix A
(p' = A p) maps to M = [A[:3,:3]^T; A[:3,3]].
"""

from __future__ import annotations

import io
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import reader, writer
from cad_for_ai.kernel.model import atomic_write_bytes
from cad_for_ai.lib.formats import meshfmt, sidecar
from cad_for_ai.lib.formats.meshfmt import TriSet

if TYPE_CHECKING:
    import zipfile
    from xml.etree import ElementTree as ET

    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.mesh import Material
    from cad_for_ai.kernel.model import Model

__all__ = ["CORE_NS", "UNITS_3MF", "info_3mf", "read_3mf", "read_3mf_parts", "write_3mf"]

CORE_NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
MAT_NS = "http://schemas.microsoft.com/3dmanufacturing/material/2015/02"
PROD_NS = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
MODEL_REL = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"
RECORD_PART = "Metadata/cadforai.json"
UNITS_3MF: dict[str, str] = {
    "micron": "um",
    "millimeter": "mm",
    "centimeter": "cm",
    "inch": "in",
    "foot": "ft",
    "meter": "m",
}
_UNIT_ATTR = {v: k for k, v in UNITS_3MF.items()}
_LOAD_FIX = "check that the file is a complete 3MF package (a zip with 3D/3dmodel.model)"
_ZIP_TIME = (1980, 1, 1, 0, 0, 0)
_PART_RE = re.compile(r"[^a-z0-9_]")


def _q(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


# --- reading -----------------------------------------------------------------------------------------------------------


@dataclass
class _Mesh:
    verts: np.ndarray  # (n, 3) file units
    tris: np.ndarray  # (m, 3)
    mat: np.ndarray  # (m,) material index into the package table, -1 none
    colors: np.ndarray | None = None  # (3m, 4) per-corner colours, or None


@dataclass
class _Object:
    id: str
    name: str
    type: str
    mesh: _Mesh | None = None
    components: list[tuple[str, str, np.ndarray]] = field(default_factory=list)  # (path, object id, 4x4)


@dataclass
class Package:
    """A parsed 3MF package: unit, objects per model part, build items, materials, metadata, embedded record."""

    unit: str  # our unit name ("mm", "in", ...)
    unit_attr: str
    root: str
    objects: dict[tuple[str, str], _Object]
    items: list[tuple[str, np.ndarray, str]]  # (object id, 4x4 in file units, part number)
    materials: list[Material]
    metadata: dict[str, str]
    record: dict[str, Any] | None


def _read_zip(path: Path | bytes) -> zipfile.ZipFile:
    import zipfile

    try:
        return zipfile.ZipFile(io.BytesIO(path) if isinstance(path, (bytes, bytearray)) else Path(path))
    except (zipfile.BadZipFile, OSError) as exc:
        raise CadError("E_MODEL_LOAD", f"not a 3MF package (not a zip): {exc}", _LOAD_FIX) from exc


def _root_part(zf: zipfile.ZipFile) -> str:
    from xml.etree import ElementTree as ET

    names = {n.lstrip("/"): n for n in zf.namelist()}
    rels = names.get("_rels/.rels")
    if rels is not None:
        try:
            doc = ET.fromstring(zf.read(rels))
        except ET.ParseError:
            doc = None
        if doc is not None:
            for rel in doc.iter(_q(REL_NS, "Relationship")):
                if rel.get("Type") == MODEL_REL and rel.get("Target"):
                    target = rel.get("Target", "").lstrip("/")
                    if target in names:
                        return names[target]
    for candidate in ("3D/3dmodel.model",):
        if candidate in names:
            return names[candidate]
    models = sorted(n for n in names if n.lower().endswith(".model"))
    if models:
        return names[models[0]]
    raise CadError("E_MODEL_LOAD", "the package has no 3D model part (3D/3dmodel.model)", _LOAD_FIX)


def _matrix(text: str | None, scale: float) -> np.ndarray:
    m = np.eye(4)
    if not text:
        return m
    try:
        vals = [float(x) for x in text.split()]
    except ValueError as exc:
        raise CadError("E_MODEL_LOAD", f"unreadable 3MF transform {text[:60]!r}", _LOAD_FIX) from exc
    if len(vals) != 12:
        raise CadError("E_MODEL_LOAD", f"a 3MF transform needs 12 numbers, got {len(vals)}", _LOAD_FIX)
    rows = np.asarray(vals).reshape(4, 3)
    m[:3, :3] = rows[:3].T
    m[:3, 3] = rows[3] * scale
    return m


def _colour(text: str | None) -> tuple[float, float, float, float]:
    t = (text or "").strip().lstrip("#")
    try:
        if len(t) in (6, 8):
            vals = [int(t[i : i + 2], 16) / 255.0 for i in range(0, len(t), 2)]
            return (vals[0], vals[1], vals[2], vals[3] if len(vals) > 3 else 1.0)
    except ValueError:
        pass
    return (0.8, 0.8, 0.8, 1.0)


def parse_package(src: Path | bytes) -> Package:
    """Parse every model part reachable from the root model (objects, components, build items, base materials and
    colour groups) and the embedded record."""
    from xml.etree import ElementTree as ET

    from cad_for_ai.kernel.mesh import Material

    zf = _read_zip(src)
    with zf:
        names = {n.lstrip("/"): n for n in zf.namelist()}
        root = _root_part(zf)
        docs: dict[str, ET.Element] = {}

        def doc_of(part: str) -> ET.Element:
            key = part.lstrip("/")
            if key not in docs:
                if key not in names:
                    raise CadError("E_MODEL_LOAD", f"the package lacks the model part {key}", _LOAD_FIX)
                try:
                    docs[key] = ET.fromstring(zf.read(names[key]))
                except ET.ParseError as exc:
                    raise CadError("E_MODEL_LOAD", f"{key} is not well-formed XML ({exc})", _LOAD_FIX) from exc
            return docs[key]

        top = doc_of(root)
        if top.tag != _q(CORE_NS, "model"):
            raise CadError("E_MODEL_LOAD", f"{root} is not a 3MF core model (root <{top.tag}>)", _LOAD_FIX)
        unit_attr = top.get("unit", "millimeter")
        unit = UNITS_3MF.get(unit_attr)
        if unit is None:
            raise CadError("E_MODEL_LOAD", f"unknown 3MF unit {unit_attr!r}", "use one of " + ", ".join(UNITS_3MF))
        metadata = {
            str(md.get("name")): (md.text or "").strip()
            for md in top.findall(_q(CORE_NS, "metadata"))
            if md.get("name")
        }
        materials: list[Material] = []
        groups: dict[tuple[str, str], Any] = {}  # (part, id) -> ("base", [material indices]) | ("color", array)
        objects: dict[tuple[str, str], _Object] = {}
        pending = [root.lstrip("/")]
        seen: set[str] = set()
        while pending:
            part = pending.pop()
            if part in seen:
                continue
            seen.add(part)
            doc = doc_of(part)
            res = doc.find(_q(CORE_NS, "resources"))
            if res is None:
                continue
            for el in res:
                pid = el.get("id", "")
                if el.tag == _q(CORE_NS, "basematerials"):
                    idx = []
                    for base in el.findall(_q(CORE_NS, "base")):
                        idx.append(len(materials))
                        materials.append(
                            Material(
                                name=str(base.get("name") or f"material{len(materials)}"),
                                base_color=_colour(base.get("displaycolor")),
                            )
                        )
                    groups[(part, pid)] = ("base", idx)
                elif el.tag == _q(MAT_NS, "colorgroup"):
                    cols = [_colour(c.get("color")) for c in el.findall(_q(MAT_NS, "color"))]
                    groups[(part, pid)] = ("color", np.asarray(cols, dtype=np.float64).reshape(-1, 4))
                elif el.tag == _q(CORE_NS, "object"):
                    obj = _Object(id=pid, name=str(el.get("name") or ""), type=str(el.get("type") or "model"))
                    mesh_el = el.find(_q(CORE_NS, "mesh"))
                    if mesh_el is not None:
                        obj.mesh = _parse_mesh(mesh_el, el, part, groups)
                    comps = el.find(_q(CORE_NS, "components"))
                    if comps is not None:
                        for comp in comps.findall(_q(CORE_NS, "component")):
                            target = comp.get(_q(PROD_NS, "path")) or ("/" + part)
                            target = target.lstrip("/")
                            obj.components.append(
                                (target, str(comp.get("objectid", "")), _matrix(comp.get("transform"), 1.0))
                            )
                            if target != part:
                                pending.append(target)
                    objects[(part, pid)] = obj
        build = top.find(_q(CORE_NS, "build"))
        items: list[tuple[str, np.ndarray, str]] = []
        if build is not None:
            for item in build.findall(_q(CORE_NS, "item")):
                target = (item.get(_q(PROD_NS, "path")) or ("/" + root)).lstrip("/")
                key = f"{target}#{item.get('objectid', '')}"
                items.append((key, _matrix(item.get("transform"), 1.0), str(item.get("partnumber") or "")))
        record = None
        if RECORD_PART in names:
            record = sidecar.loads(zf.read(names[RECORD_PART]))
    return Package(
        unit=unit,
        unit_attr=unit_attr,
        root=root.lstrip("/"),
        objects=objects,
        items=items,
        materials=materials,
        metadata=metadata,
        record=record,
    )


def _parse_mesh(mesh_el: ET.Element, obj_el: ET.Element, part: str, groups: Mapping[tuple[str, str], Any]) -> _Mesh:
    verts_el = mesh_el.find(_q(CORE_NS, "vertices"))
    tris_el = mesh_el.find(_q(CORE_NS, "triangles"))
    try:
        verts = np.array(
            [(v.get("x"), v.get("y"), v.get("z")) for v in verts_el.iter(_q(CORE_NS, "vertex"))]
            if verts_el is not None
            else [],
            dtype=np.float64,
        ).reshape(-1, 3)
    except (TypeError, ValueError) as exc:
        raise CadError("E_MODEL_LOAD", f"a 3MF vertex has an unreadable coordinate ({exc})", _LOAD_FIX) from exc
    rows = list(tris_el.iter(_q(CORE_NS, "triangle"))) if tris_el is not None else []
    try:
        tris = np.array([(t.get("v1"), t.get("v2"), t.get("v3")) for t in rows], dtype=np.int64).reshape(-1, 3)
    except (TypeError, ValueError) as exc:
        raise CadError("E_MODEL_LOAD", f"a 3MF triangle has an unreadable index ({exc})", _LOAD_FIX) from exc
    obj_pid = obj_el.get("pid")
    obj_pindex = obj_el.get("pindex")
    mat = np.full(len(rows), -1, dtype=np.int64)
    colors = None
    if any(t.get("pid") is not None or t.get("p1") is not None for t in rows) or obj_pid is not None:
        corner_cols = np.ones((3 * len(rows), 4))
        any_colour = False
        for i, t in enumerate(rows):
            pid = t.get("pid", obj_pid)
            if pid is None:
                continue
            group = groups.get((part, pid))
            if group is None:
                continue
            p1 = t.get("p1", obj_pindex)
            if group[0] == "base":
                if p1 is not None and 0 <= int(p1) < len(group[1]):
                    mat[i] = group[1][int(p1)]
            else:
                cols = group[1]
                ps = [t.get("p1", obj_pindex), t.get("p2"), t.get("p3")]
                first = ps[0]
                for k in range(3):
                    p = ps[k] if ps[k] is not None else first
                    if p is not None and 0 <= int(p) < len(cols):
                        corner_cols[3 * i + k] = cols[int(p)]
                        any_colour = True
        if any_colour:
            colors = corner_cols
    return _Mesh(verts=verts, tris=tris, mat=mat, colors=colors)


def _flatten(pkg: Package, key: tuple[str, str], m4: np.ndarray, depth: int = 0) -> list[tuple[_Mesh, np.ndarray]]:
    """(mesh, 4x4 placement in file units) of every mesh under an object, components resolved."""
    if depth > 32:
        raise CadError("E_MODEL_LOAD", "3MF components nest deeper than 32 levels (a cycle?)", _LOAD_FIX)
    obj = pkg.objects.get(key)
    if obj is None:
        raise CadError("E_MODEL_LOAD", f"a 3MF build item names the missing object {key[1]}", _LOAD_FIX)
    out: list[tuple[_Mesh, np.ndarray]] = []
    if obj.mesh is not None:
        out.append((obj.mesh, m4))
    for part, oid, local in obj.components:
        out.extend(_flatten(pkg, (part, oid), m4 @ local, depth + 1))
    return out


def _object_triset(pkg: Package, key: tuple[str, str], m4: np.ndarray) -> TriSet:
    pieces = _flatten(pkg, key, m4)
    verts, tris, mats, cols = [], [], [], []
    offset = 0
    any_colour = any(p.colors is not None for p, _ in pieces)
    for mesh, place in pieces:
        v = mesh.verts @ place[:3, :3].T + place[:3, 3]
        t = mesh.tris
        if np.linalg.det(place[:3, :3]) < 0:
            t = t[:, [0, 2, 1]]
        verts.append(v)
        tris.append(t + offset)
        mats.append(mesh.mat)
        if any_colour:
            cols.append(mesh.colors if mesh.colors is not None else np.ones((3 * len(t), 4)))
        offset += len(v)
    if not tris:
        raise CadError("E_MODEL_LOAD", f"3MF object {key[1]} holds no mesh", _LOAD_FIX)
    mat = np.concatenate(mats)
    return TriSet(
        verts=np.vstack(verts),
        tris=np.vstack(tris),
        attrs={"color": np.vstack(cols)} if any_colour else {},
        mat=mat if (mat >= 0).any() else None,
        materials=tuple(pkg.materials),
    )


def _item_keys(pkg: Package) -> list[tuple[tuple[str, str], np.ndarray, str]]:
    out = []
    for key, m4, number in pkg.items:
        part, _, oid = key.partition("#")
        obj = pkg.objects.get((part, oid))
        if obj is not None and obj.type in ("support", "solidsupport"):
            continue
        out.append(((part, oid), m4, number))
    if not out:  # no build section: every object not used as a component
        used = {(p, o) for obj in pkg.objects.values() for p, o, _ in obj.components}
        for key, obj in sorted(pkg.objects.items()):
            if key not in used and obj.type not in ("support", "solidsupport"):
                out.append((key, np.eye(4), ""))
    return out


def _part_name(text: str, taken: set[str]) -> str:
    base = _PART_RE.sub("_", text.lower()).strip("_") or "part"
    if not base[0].isalpha():
        base = "p" + base
    base = base[:48]
    name = base
    k = 2
    while name in taken:
        name = f"{base}_{k}"
        k += 1
    taken.add(name)
    return name


@reader("3mf", exts=(".3mf",), produces=("mesh", "surface", "asm"), units="file")
def read_3mf(path: Path, *, units: str | None = None, ctx: Ctx | None = None, **opts: Any) -> Model:
    """3MF without trimesh or lxml: one build item -> mesh (or surface with W_NOT_SOLID), several -> asm (as_kind
    mesh merges them); unit attribute honoured; names, tags and intents from Metadata/cadforai.json."""
    path = Path(path)
    pkg = parse_package(path)
    return model_from_package(pkg, name=sidecar.display_name(path), units=units, ctx=ctx, opts=opts)


def model_from_package(
    pkg: Package, *, name: str, units: str | None, ctx: Ctx | None, opts: Mapping[str, Any], fmt: str = "3mf"
) -> Model:
    """The model of a parsed package (3MF files, OpenSCAD output)."""
    from cad_for_ai.kernel.asm import AsmModel, PartRef

    declared_source = str(opts.get("units_source", "3mf_unit"))
    u = sidecar.resolve_units(units, declared=pkg.unit, declared_source=declared_source, ctx=ctx)
    if declared_source != "native":  # OpenSCAD output is unitless mm: units= scales it without a warning
        sidecar.warn_assumed(ctx, name, u)
    record = pkg.record
    objects_rec = (record or {}).get("objects") or {}
    feature = sidecar.feature_of(opts)
    as_kind = str(opts.get("as_kind", "auto"))
    heal = bool(opts.get("heal", False))
    keys = _item_keys(pkg)
    if not keys:
        raise CadError("E_MODEL_LOAD", f"{name} has no build items and no objects", _LOAD_FIX)
    meta_extra = {"application": pkg.metadata.get("Application")} if pkg.metadata.get("Application") else {}
    if len(keys) == 1 or as_kind in ("mesh", "surface", "pointcloud"):
        if len(keys) == 1:
            key, m4, _ = keys[0]
            ts = _object_triset(pkg, key, m4)
            rec = objects_rec.get(key[1]) if isinstance(objects_rec, dict) else None
        else:
            ts = _merged(pkg, keys)
            rec = None
        return meshfmt.build_triangles(
            ts,
            name=name,
            fmt=fmt,
            units=u,
            record=rec if isinstance(rec, dict) else None,
            record_how="embedded",
            feature=feature,
            ctx=ctx,
            heal=heal,
            as_kind=as_kind if as_kind in ("mesh", "surface") else "auto",
            extra_meta=meta_extra,
        )
    # several build items: an assembly of the items' objects
    ws = sidecar.workspace_of(ctx)
    asm_rec = (record or {}).get("asm") or {}
    part_names = asm_rec.get("parts") if isinstance(asm_rec.get("parts"), dict) else {}
    by_object = {str(v): str(k) for k, v in part_names.items()} if part_names else {}
    taken: set[str] = set()
    parts: dict[str, PartRef] = {}
    placements: dict[str, np.ndarray] = {}
    models: dict[str, Model] = {}
    for key, m4, number in keys:
        obj = pkg.objects[key]
        rec = objects_rec.get(key[1]) if isinstance(objects_rec, dict) else None
        wanted = by_object.get(key[1])
        pname = _part_name(wanted or obj.name or number or f"part{key[1]}", taken)
        ts = _object_triset(pkg, key, np.eye(4))
        model = meshfmt.build_triangles(
            ts,
            name=f"{name}:{pname}",
            fmt=fmt,
            units=u,
            record=rec if isinstance(rec, dict) else None,
            record_how="embedded",
            feature=feature,
            ctx=ctx,
            heal=heal,
            extra_meta=meta_extra,
        )
        place = np.array(m4, dtype=np.float64)
        place[:3, 3] *= u.scale
        h = model.version_hash()
        if ws is not None:
            ws.store_object(model)
        parts[pname] = PartRef(hash=h, source=pname)
        placements[pname] = place
        models[pname] = model
    tags, intents = sidecar.record_tags_intents(asm_rec) if asm_rec else ({}, ())
    joints = tuple(asm_rec.get("joints") or ()) if asm_rec else ()
    couplings = tuple(asm_rec.get("couplings") or ()) if asm_rec else ()
    try:
        asm = AsmModel(
            parts=parts,
            placements=placements,
            joints=joints,
            couplings=couplings,
            meta={
                "format": fmt,
                "source": name,
                "units_source": u.source,
                "scale_applied": float(u.scale),
                "restored": "embedded" if asm_rec else "none",
                **meta_extra,
            },
            provenance=meshfmt.provenance(fmt, u),
        )
    except CadError:  # joints of a record that no longer fit the parts: keep the parts
        asm = AsmModel(parts=parts, placements=placements, meta={"format": fmt, "source": name, "restored": "none"})
    asm.with_parts(models)
    if tags or intents:
        asm = sidecar.check_tags_intents(asm.evolve(tags=tags, intents=intents), ctx)  # type: ignore[assignment]
    return asm


def _merged(pkg: Package, keys: Sequence[tuple[tuple[str, str], np.ndarray, str]]) -> TriSet:
    sets = [_object_triset(pkg, key, m4) for key, m4, _ in keys]
    verts, tris, mats, cols = [], [], [], []
    offset = 0
    any_colour = any("color" in s.attrs for s in sets)
    for s in sets:
        verts.append(s.verts)
        tris.append(s.tris + offset)
        mats.append(s.mat if s.mat is not None else np.full(len(s.tris), -1))
        if any_colour:
            cols.append(s.attrs.get("color", np.ones((3 * len(s.tris), 4))))
        offset += len(s.verts)
    mat = np.concatenate(mats)
    return TriSet(
        verts=np.vstack(verts),
        tris=np.vstack(tris),
        attrs={"color": np.vstack(cols)} if any_colour else {},
        mat=mat if (mat >= 0).any() else None,
        materials=tuple(pkg.materials),
    )


def read_3mf_parts(path: Path) -> Package:
    """The parsed package (io.info and the OpenSCAD adapter)."""
    return parse_package(path)


def info_3mf(path: Path) -> dict[str, Any]:
    """io.info of a 3MF: declared unit, objects, build items, triangles, application."""
    pkg = parse_package(path)
    tris = sum(len(o.mesh.tris) for o in pkg.objects.values() if o.mesh is not None)
    return {
        "units_declared": pkg.unit,
        "objects": len(pkg.items) or len(pkg.objects),
        "tris": int(tris),
        "version": pkg.metadata.get("Application") or None,
    }


# --- writing -----------------------------------------------------------------------------------------------------------


def _fmt(values: np.ndarray) -> np.ndarray:
    """Numbers as 3MF text: 12 significant digits, "-0" written as "0"."""
    text = np.char.mod("%.12g", np.asarray(values, dtype=np.float64) + 0.0)
    return np.where(text == "-0", "0", text)


def _transform_text(m4: np.ndarray, scale: float) -> str:
    a = np.asarray(m4, dtype=np.float64)
    rows = np.vstack([a[:3, :3].T, a[:3, 3] * scale])
    return " ".join(_fmt(rows.reshape(-1)).tolist())


def _hex(c: Sequence[float]) -> str:
    vals = [max(0, min(255, round(float(x) * 255))) for x in (list(c) + [1.0] * 4)[:4]]
    return "#" + "".join(f"{v:02X}" for v in vals)


def _esc(text: str) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _object_xml(
    oid: int, name: str, model: Model, scale: float, mat_offset: int, base_id: int | None, kind: str
) -> tuple[str, np.ndarray, np.ndarray]:
    """(<object> XML, corners as written (m, 3, 3) parsed back from the text, labels per written triangle)."""
    verts, tris, labels = meshfmt.triangles_of(model)
    vt = _fmt(verts * scale)
    parsed = vt.astype(np.float64)
    corners = parsed[tris]
    lines = [f'  <object id="{oid}" type="{kind}" name="{_esc(name)}">', "   <mesh>", "    <vertices>"]
    lines.extend(f'     <vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in vt.tolist())
    lines.append("    </vertices>")
    lines.append("    <triangles>")
    mats = [model.names.material(int(x)) for x in labels]
    for (a, b, c), m in zip(tris.tolist(), mats):
        if base_id is not None and m is not None:
            lines.append(f'     <triangle v1="{a}" v2="{b}" v3="{c}" pid="{base_id}" p1="{mat_offset + int(m)}"/>')
        else:
            lines.append(f'     <triangle v1="{a}" v2="{b}" v3="{c}"/>')
    lines += ["    </triangles>", "   </mesh>", "  </object>"]
    return "\n".join(lines), corners, labels


def write_package(
    parts: Sequence[tuple[str, Model, np.ndarray]],
    path: Path,
    *,
    units: str,
    record_asm: Mapping[str, Any] | None = None,
    record: bool = True,
    kind_of: str = "mesh",
) -> dict[str, Any]:
    """Write a 3MF of placed parts [(name, mesh or surface model, 4x4 placement in mm)]; one object per part."""
    unit_attr = _UNIT_ATTR.get(units)
    if unit_attr is None:
        raise CadError("E_PARAM_RANGE", f"3MF cannot hold unit {units!r}", "use mm, cm, m, in or ft", param="units")
    scale = 1.0 / sidecar.UNIT_MM[units]
    materials: list[Material] = []
    offsets: list[int] = []
    for _, model, _ in parts:
        offsets.append(len(materials))
        materials.extend(getattr(model, "materials", ()) or ())
    base_id = 1 if materials else None
    res = []
    if materials:
        res.append(f'  <basematerials id="{base_id}">')
        res.extend(f'   <base name="{_esc(m.name)}" displaycolor="{_hex(m.base_color)}"/>' for m in materials)
        res.append("  </basematerials>")
    objects_rec: dict[str, Any] = {}
    items = []
    tris_total = 0
    faces_total = 0
    for k, (pname, model, place) in enumerate(parts):
        oid = k + 2
        kind = "surface" if model.kind == "surface" else "model"
        xml, corners, labels = _object_xml(oid, pname, model, scale, offsets[k], base_id, kind)
        res.append(xml)
        items.append(f'  <item objectid="{oid}" transform="{_transform_text(place, scale)}"/>')
        tris_total += len(labels)
        faces_total += len({model.names.name(int(x)) for x in np.unique(labels)} - {None})
        if record:
            mmap = {i: offsets[k] + i for i in range(len(getattr(model, "materials", ()) or ()))}
            objects_rec[str(oid)] = sidecar.triangle_record(
                model, corners=corners, labels=labels, units=units, material_map=mmap
            )
    xml = "\n".join(
        [
            '<?xml version="1.0" encoding="UTF-8"?>',
            f'<model unit="{unit_attr}" xml:lang="en-US" xmlns="{CORE_NS}">',
            ' <metadata name="Application">CAD_For_AI</metadata>',
            " <resources>",
            *res,
            " </resources>",
            " <build>",
            *items,
            " </build>",
            "</model>",
            "",
        ]
    )
    files: dict[str, bytes] = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<Types xmlns="{CT_NS}">\n'
            ' <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
            ' <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
            ' <Default Extension="json" ContentType="application/json"/>\n'
            "</Types>\n"
        ).encode(),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<Relationships xmlns="{REL_NS}">\n'
            f' <Relationship Target="/3D/3dmodel.model" Id="rel0" Type="{MODEL_REL}"/>\n'
            "</Relationships>\n"
        ).encode(),
        "3D/3dmodel.model": xml.encode("utf-8"),
    }
    if record:
        doc: dict[str, Any] = {"cadforai": sidecar.RECORD_VERSION, "kind": kind_of, "units": units}
        doc["objects"] = objects_rec
        if record_asm:
            doc["asm"] = dict(record_asm)
        files[RECORD_PART] = sidecar.dumps(doc).encode("ascii")
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for name in sorted(files, key=lambda n: (n != "[Content_Types].xml", n)):
            info = zipfile.ZipInfo(name, date_time=_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, files[name])
    data = buf.getvalue()
    atomic_write_bytes(Path(path), data)
    return {"bytes": len(data), "tris": int(tris_total), "faces": int(faces_total), "entities": len(parts)}


@writer("3mf", exts=(".3mf",), accepts=("mesh", "surface", "asm"))
def write_3mf(
    model: Model,
    path: Path,
    *,
    units: str = "mm",
    tol_mm: float = 0.01,
    angle_deg: float = 2.0,
    ctx: Ctx | None = None,
    **opts: Any,
) -> dict[str, Any]:
    """3MF with a unit attribute, one object per part (assemblies: one build item per part at its placement), base
    materials, metadata Application "CAD_For_AI" and the record Metadata/cadforai.json (sidecar=false omits it)."""
    record = bool(opts.get("sidecar", True))
    if model.kind == "asm":
        placed = model.pose({})  # type: ignore[attr-defined]
        parts = []
        for pname in sorted(model.parts):  # type: ignore[attr-defined]
            sub = model.part_model(pname)  # type: ignore[attr-defined]
            if sub.kind not in ("mesh", "surface"):
                sub = meshfmt.convert_kind(sub, "mesh", ctx=ctx, tol_mm=tol_mm, angle_deg=angle_deg)
            parts.append((pname, sub, placed[pname]))
        asm_rec = {
            "parts": {pname: str(k + 2) for k, (pname, _, _) in enumerate(parts)},
            "joints": [j.to_dict() for j in model.joints],  # type: ignore[attr-defined]
            "couplings": [c.to_dict() for c in model.couplings],  # type: ignore[attr-defined]
            "tags": dict(model.tags),
            "intents": [i.to_dict() for i in model.intents],
        }
        out = write_package(parts, Path(path), units=units, record_asm=asm_rec, record=record, kind_of="asm")
    else:
        name = str(model.meta.get("name") or Path(path).stem)
        out = write_package([(name, model, np.eye(4))], Path(path), units=units, record=record, kind_of=model.kind)
    out["sidecar"] = None
    meshfmt.warn_lost_attributes(model, ctx, "3mf", keeps=("materials",))
    return out
