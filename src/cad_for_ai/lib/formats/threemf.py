"""3MF reader and writer on zipfile and xml.etree (section 8.2; lxml is never needed, trimesh never imported).

Reader: the root model part (from _rels/.rels, else 3D/3dmodel.model), objects with meshes or components (also
components in other model parts through the production extension's p:path), build items with their transforms,
base materials (a Material per base) and colour groups (per-corner colours), the `unit` attribute (micron ...
meter), and the embedded record Metadata/cadforai.json. One build item gives a mesh (or a surface with W_NOT_SOLID);
several give an `asm` whose parts are the items' objects. A placement in an assembly is a pure turn and shift, so what
else is in an item's transform (scale, shear, mirror) goes into the mesh of a part of its own: equal copies share it,
and its name tells the scale ("clip_150pct", "clip_mirrored").

Helper bodies of a slicer project are no material. Their role is the object's type (other, support, solidsupport) or
stands in Metadata/model_settings.config (OrcaSlicer, Bambu Studio: a subtype per component) or in
Metadata/Slic3r_PE_model.config (PrusaSlicer: a volume type per range of triangles). Modifiers, support blockers and
support enforcers are left out; a negative part is cut out of the bodies of its object, as the slicer does.

Writer: unit attribute, one object per part, base materials from the model's material table, metadata
Application "CAD_For_AI", the record Metadata/cadforai.json; deterministic bytes (fixed zip timestamps, sorted
entries). Coordinates are written with 12 significant digits; the record digest is taken on the values as written.

3MF transforms are row-vector 4x3 matrices "m00 m01 m02 m10 ... m32": p' = [x y z 1] M; a 4x4 column matrix A
(p' = A p) maps to M = [A[:3,:3]^T; A[:3,3]].
"""

from __future__ import annotations

import io
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import reader, writer
from cad_for_ai.kernel import guards
from cad_for_ai.kernel.model import atomic_write_bytes
from cad_for_ai.lib.formats import meshfmt, sidecar
from cad_for_ai.lib.formats.copies import RIGID, part_name, shape_words, slug, split
from cad_for_ai.lib.formats.meshfmt import TriSet

if TYPE_CHECKING:
    import zipfile
    from xml.etree import ElementTree as ET

    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.bodies import Bodies
    from cad_for_ai.kernel.mesh import Material
    from cad_for_ai.kernel.model import Model

__all__ = [
    "CORE_NS",
    "UNITS_3MF",
    "helper_table",
    "helper_words",
    "info_3mf",
    "read_3mf",
    "read_3mf_parts",
    "write_3mf",
]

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
_NEGATIVE = "negative part"
# subtype of a part in model_settings.config, volume_type in Slic3r_PE_model.config -> its role
_ROLES = {
    "modifier_part": "modifier",
    "parametermodifier": "modifier",
    "negative_part": _NEGATIVE,
    "negativevolume": _NEGATIVE,
    "support_blocker": "support blocker",
    "supportblocker": "support blocker",
    "support_enforcer": "support enforcer",
    "supportenforcer": "support enforcer",
}
_TYPE_ROLES = {"other": "helper", "support": "support", "solidsupport": "support"}  # of an <object type="...">
_HELPER_COLS = ["body", "role", "of", "done"]  # what the replies list: "zone", "modifier", "holder", "left out"


def helper_table(rows: Sequence[Sequence[str]] | None) -> dict[str, Any] | None:
    """The helper bodies of a slicer project as the table of a reply, None without any."""
    return {"cols": _HELPER_COLS, "rows": [list(row) for row in rows]} if rows else None


def helper_words(rows: Sequence[Sequence[str]]) -> str:
    """The same for a summary, which has room for two of them."""
    if len(rows) > 2:
        return f"{len(rows)} helper bodies left out or cut out (see helpers)"
    return ", ".join(f"{body} ({role}) {done}" for body, role, _, done in rows)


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
class _Volume:
    """A body of an object as the config file of a slicer lists it."""

    role: str  # "" for a printed part
    name: str
    id: str | None = None  # the object that its component points at
    tris: tuple[int, int] | None = None  # or its triangles in the mesh of the object: first, last


@dataclass
class _Listed:
    """What the config file of a slicer says about an object: its name and its bodies in order."""

    name: str
    bodies: list[_Volume]


@dataclass
class _Piece:
    """A mesh of an object where it stands; role "" for a printed one."""

    mesh: _Mesh
    place: np.ndarray  # 4x4 in file units
    role: str
    name: str


@dataclass
class Package:
    """A parsed 3MF package: unit, objects per model part, build items, materials, metadata, embedded record, and the
    bodies that a slicer's config file lists for the objects of the root model part."""

    unit: str  # our unit name ("mm", "in", ...)
    unit_attr: str
    root: str
    objects: dict[tuple[str, str], _Object]
    items: list[tuple[str, np.ndarray, str]]  # (object id, 4x4 in file units, part number)
    materials: list[Material]
    metadata: dict[str, str]
    record: dict[str, Any] | None
    listed: dict[str, _Listed] = field(default_factory=dict)  # by object id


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
        listed: dict[str, _Listed] = {}
        for config in ("Metadata/Slic3r_PE_model.config", "Metadata/model_settings.config"):
            if config in names:
                listed.update(_listed(zf.read(names[config])))
    return Package(
        unit=unit,
        unit_attr=unit_attr,
        root=root.lstrip("/"),
        objects=objects,
        items=items,
        materials=materials,
        metadata=metadata,
        record=record,
        listed=listed,
    )


def _listed(data: bytes) -> dict[str, _Listed]:
    """What a slicer's config file says, by object id; {} for a file that cannot be read."""
    from xml.etree import ElementTree as ET

    def values(el: ET.Element) -> dict[str, str]:
        return {str(m.get("key")): str(m.get("value")) for m in el.findall("metadata")}

    out: dict[str, _Listed] = {}
    try:
        for obj in ET.fromstring(data).iter("object"):
            bodies: list[_Volume] = []
            out[str(obj.get("id"))] = _Listed(values(obj).get("name", ""), bodies)
            for el in obj:
                meta = values(el)
                if el.tag == "part":
                    role = _ROLES.get(str(el.get("subtype")).lower(), "")
                    bodies.append(_Volume(role, meta.get("name", ""), id=str(el.get("id"))))
                elif el.tag == "volume":  # files of old versions have the modifier flag only
                    kind = meta.get("volume_type") or ("ParameterModifier" if meta.get("modifier") == "1" else "")
                    span = int(el.get("firstid", "")), int(el.get("lastid", ""))
                    bodies.append(_Volume(_ROLES.get(kind.lower(), ""), meta.get("name", ""), tris=span))
    except (ET.ParseError, ValueError):
        return {}
    return out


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


def _flatten(
    pkg: Package, key: tuple[str, str], m4: np.ndarray, depth: int = 0, volume: _Volume | None = None
) -> list[_Piece]:
    """Every mesh under an object, components resolved, with its role: that of the object it belongs to, which has it
    from the config file (`volume`) or from its type."""
    if depth > 32:
        raise CadError("E_MODEL_LOAD", "3MF components nest deeper than 32 levels (a cycle?)", _LOAD_FIX)
    obj = pkg.objects.get(key)
    if obj is None:
        raise CadError("E_MODEL_LOAD", f"a 3MF build item names the missing object {key[1]}", _LOAD_FIX)
    name = (volume.name if volume is not None else "") or obj.name or f"object {obj.id}"
    role = (volume.role if volume is not None else "") or _TYPE_ROLES.get(obj.type, "")
    listed = _bodies_of(pkg, key)
    out: list[_Piece] = []
    if obj.mesh is not None:
        for mesh, part in _ranges(obj.mesh, listed):
            out.append(_Piece(mesh, m4, role or part.role, part.name or name))
    for (part_path, oid, local), part in zip(obj.components, _of_components(obj, listed)):
        inner = part if not role else _Volume(role, name)
        out.extend(_flatten(pkg, (part_path, oid), m4 @ local, depth + 1, inner))
    return out


def _bodies_of(pkg: Package, key: tuple[str, str]) -> list[_Volume]:
    """The bodies that the config file lists for an object; it speaks of the objects in the root model part."""
    found = pkg.listed.get(key[1]) if key[0] == pkg.root else None
    return found.bodies if found is not None else []


def _title(pkg: Package, key: tuple[str, str]) -> str:
    """How the replies call an object: by its name in the model or in the config file, else by its id."""
    obj, found = pkg.objects.get(key), pkg.listed.get(key[1]) if key[0] == pkg.root else None
    return (obj.name if obj is not None else "") or (found.name if found is not None else "") or f"object {key[1]}"


def _ranges(mesh: _Mesh, listed: Sequence[_Volume]) -> list[tuple[_Mesh, _Volume]]:
    """The mesh of an object cut into the bodies that the config file lists by their triangles; in one piece when the list
    is not about this mesh (it has to name each triangle once)."""
    spans = [v for v in listed if v.tris is not None]
    ends = sorted(v.tris for v in spans if v.tris is not None)
    whole = [0, *(last + 1 for _, last in ends)] == [*(first for first, _ in ends), len(mesh.tris)]
    if not whole or not any(v.role for v in spans):
        return [(mesh, _Volume("", ""))]
    out = []
    for volume in spans:
        first, last = volume.tris or (0, -1)
        rows = slice(first, last + 1)
        colours = None if mesh.colors is None else mesh.colors[3 * first : 3 * (last + 1)]
        used, tris = np.unique(mesh.tris[rows], return_inverse=True)  # the corners of a helper body go with it
        out.append((_Mesh(mesh.verts[used], tris.reshape(-1, 3), mesh.mat[rows], colours), volume))
    return out


def _of_components(obj: _Object, listed: Sequence[_Volume]) -> list[_Volume]:
    """What the config file says about each component: by the id of its object, else by its place in the list (a copy of
    an object can share the meshes of the first one, under their ids)."""
    by_id = {v.id: v for v in listed if v.id is not None}
    if len(by_id) == len(obj.components) and not any(oid in by_id for _, oid, _ in obj.components):
        return list(by_id.values())
    return [by_id.get(oid, _Volume("", "")) for _, oid, _ in obj.components]


def _triset(pkg: Package, pieces: Sequence[_Piece], key: tuple[str, str]) -> TriSet:
    verts, tris, mats, cols = [], [], [], []
    offset = 0
    any_colour = any(p.mesh.colors is not None for p in pieces)
    for piece in pieces:
        mesh, place = piece.mesh, piece.place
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


def _item_keys(pkg: Package, helpers: list[list[str]]) -> list[tuple[tuple[str, str], np.ndarray, str]]:
    """(object, transform, part number) of the build items; those that are no material go to `helpers`."""
    found = []
    for text, m4, number in pkg.items:
        path, _, oid = text.partition("#")
        found.append(((path, oid), m4, number))
    if not found:  # no build section: every object not used as a component
        used = {(p, o) for obj in pkg.objects.values() for p, o, _ in obj.components}
        found = [(key, np.eye(4), "") for key in sorted(pkg.objects) if key not in used]
    out = []
    for key, m4, number in found:
        obj = pkg.objects.get(key)
        role = _TYPE_ROLES.get(obj.type) if obj is not None else None
        if obj is not None and role is not None:
            helpers.append([_title(pkg, key), role, "the plate", "left out"])
        else:
            out.append((key, m4, number))
    return out


def _printed(
    pkg: Package,
    key: tuple[str, str],
    m4: np.ndarray,
    helpers: list[list[str]],
    *,
    name: str,
    unit_mm: float,
    ctx: Ctx | None,
) -> TriSet | None:
    """The bodies of an object that are material, in file units, None when there are none. The others go to `helpers` as
    rows of _HELPER_COLS; negative parts are cut out."""
    pieces, of = _flatten(pkg, key, m4), _title(pkg, key)
    if not pieces:
        raise CadError("E_MODEL_LOAD", f"3MF object {key[1]} holds no mesh", _LOAD_FIX)
    helping = [v.name or v.role for v in _bodies_of(pkg, key) if v.role]
    if len(helping) > sum(1 for p in pieces if p.role):
        guards.warn(
            "W_BODIES_FAULTY",
            f"{name}: the project settings name helper bodies of {of} ({', '.join(helping[:5])}) that cannot be told "
            "from its other bodies: all of them count as material",
            ctx=ctx,
        )
    printed = [p for p in pieces if not p.role]
    ts = _triset(pkg, printed, key) if printed else None
    tools = [(p.name, _triset(pkg, [p], key)) for p in pieces if p.role == _NEGATIVE]
    done = ["left out"] * len(tools)
    if ts is not None and tools:
        ts, done = _cut(ts, tools, of=of, name=name, mm=unit_mm, ctx=ctx)
    cut = iter(done)
    for p in pieces:
        if p.role:
            helpers.append([p.name, p.role, of, next(cut) if p.role == _NEGATIVE else "left out"])
    return ts


def _cut(
    ts: TriSet, tools: Sequence[tuple[str, TriSet]], *, of: str, name: str, mm: float, ctx: Ctx | None
) -> tuple[TriSet | None, list[str]]:
    """(the bodies of an object without its negative parts, what became of each of these). A part that cannot be cut out is
    named in a warning."""
    import manifold3d

    from cad_for_ai.kernel.bodies import Paint, judge, warn_faults
    from cad_for_ai.kernel.surface import SurfaceModel

    colour = "color" in ts.attrs
    mats: list[np.ndarray] = []  # the materials of all triangles, in the order of their labels

    def judged(part: TriSet) -> Bodies:
        """The bodies in mm. Each triangle has a label of its own: the kernel merges those of one flat face, and with them
        the picture on it."""
        attrs = {"color": part.attrs.get("color", np.ones((3 * len(part.tris), 4)))} if colour else {}
        labels = np.arange(1, len(part.tris) + 1, dtype=np.uint32) + sum(map(len, mats))
        mats.append(np.full(len(part.tris), -1, dtype=np.int64) if part.mat is None else part.mat)
        material = np.concatenate(mats)
        surface = SurfaceModel(verts=part.verts * mm, tris=part.tris, labels=labels, attrs=attrs)
        paint = Paint(lambda label: material[label.astype(np.int64) - 1], (3, 4, 5, 6) if colour else ())
        found = judge(surface.to_mesh(as_stored=True).manifold, ctx=ctx, paint=paint)
        if found.empty:
            raise CadError("E_MODEL_INVALID", "it encloses no volume", _LOAD_FIX)
        return found

    def missing(what: str, exc: Exception) -> None:
        why = exc.msg if isinstance(exc, CadError) else str(exc)
        msg = f"{name}: {what} not cut out of {of}, so material is there that is not printed: {why}"
        guards.warn("W_BODIES_FAULTY", msg, ctx=ctx)

    names = ", ".join(tool for tool, _ in tools)
    try:
        body = judged(ts)
    except CadError as exc:
        missing(f"negative part{'s' if len(tools) > 1 else ''} {names}", exc)
        return ts, ["not cut out"] * len(tools)
    solid, done = body.solid, []
    for tool_name, tool in tools:
        try:
            cutter = judged(tool)
            left = solid - cutter.solid
            volume = float(left.volume())
        except (CadError, manifold3d.ManifoldError) as exc:
            missing(f"negative part {tool_name}", exc)
            done.append("not cut out")
            continue
        warn_faults(cutter, f"{name}: negative part {tool_name}", ctx=ctx)
        if volume >= float(solid.volume()) * (1 - 1e-9):
            done.append("outside, nothing to cut")
        else:
            solid = left
            done.append("cut out")
    if solid is body.solid:
        return ts, done
    warn_faults(body, name, ctx=ctx)
    if solid.is_empty():
        return None, done
    mesh = solid.to_mesh64()
    verts, tris = np.asarray(mesh.vert_properties, dtype=np.float64), np.asarray(mesh.tri_verts, dtype=np.int64)
    mat = np.concatenate(mats)[np.asarray(mesh.face_id, dtype=np.int64) - 1]
    return (
        TriSet(
            verts=verts[:, :3] / mm,
            tris=tris,
            attrs={"color": np.clip(verts[:, 3:7], 0.0, 1.0)[tris.reshape(-1)]} if colour else {},
            mat=mat if (mat >= 0).any() else None,
            materials=ts.materials,
        ),
        done,
    )


def _shaped(model: Model, shape: np.ndarray, known: list[tuple[np.ndarray, Model]], ctx: Ctx | None) -> Model:
    """The model of an object in another shape; one that is in `known` already is shared."""
    from cad_for_ai.kernel.carry import carry

    for other, copy in known:
        if np.abs(other - shape).max() <= RIGID * float(np.abs(shape).max()):
            return copy
    m4 = np.eye(4)
    m4[:3, :3] = shape
    out: Model = model.transform(m4)  # type: ignore[attr-defined]
    if model.tags or model.intents:
        out = carry([model], out, op="io.read", ctx=ctx)
    out = out.evolve(provenance=model.provenance)
    known.append((shape, out))
    return out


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
    helpers: list[list[str]] = []
    keys = _item_keys(pkg, helpers)
    if not keys and not helpers:
        raise CadError("E_MODEL_LOAD", f"{name} has no build items and no objects", _LOAD_FIX)

    def printed(key: tuple[str, str], m4: np.ndarray, title: str) -> TriSet | None:
        return _printed(pkg, key, m4, helpers, name=title, unit_mm=float(u.scale), ctx=ctx)

    meta_extra: dict[str, Any] = {}
    if pkg.metadata.get("Application"):
        meta_extra["application"] = pkg.metadata["Application"]
    if len(keys) == 1 or as_kind in ("mesh", "surface", "pointcloud"):
        sets, seen = [], set()
        for key, m4, _ in keys:
            before = len(helpers)
            sets.append(printed(key, m4, name))
            if key in seen:  # its helper bodies are listed already
                del helpers[before:]
            seen.add(key)
        ts = _merged(pkg, [s for s in sets if s is not None], name, helpers)
        rec = objects_rec.get(keys[0][0][1]) if len(keys) == 1 and isinstance(objects_rec, dict) else None
        if helpers:
            meta_extra["helpers"] = helpers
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
            as_kind=as_kind if as_kind in ("mesh", "surface", "pointcloud") else "auto",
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
    objects: dict[tuple[str, str], Model | None] = {}  # each object once, as it is
    shapes: dict[tuple[str, str], list[tuple[np.ndarray, Model]]] = {}  # and in the shapes that items give it
    for key, m4, number in keys:
        wanted = by_object.get(key[1])
        obj = pkg.objects.get(key)
        text = wanted or (obj.name if obj is not None else "") or number or f"part{key[1]}"
        if key not in objects:
            title = f"{name}:{slug(text)}"
            ts = printed(key, np.eye(4), title)
            rec = objects_rec.get(key[1]) if isinstance(objects_rec, dict) else None
            objects[key] = None
            if ts is not None:
                objects[key] = meshfmt.build_triangles(
                    ts,
                    name=title,
                    fmt=fmt,
                    units=u,
                    record=rec if isinstance(rec, dict) else None,
                    record_how="embedded",
                    feature=feature,
                    ctx=ctx,
                    heal=heal,
                    extra_meta=meta_extra,
                )
        model = objects[key]
        if model is None:
            continue
        place, shape = split(m4)
        if shape is not None:
            model = _shaped(model, shape, shapes.setdefault(key, []), ctx)
        # the joints of a record know their parts by name
        pname = part_name(text, taken, "" if wanted else shape_words(shape))
        place[:3, 3] *= u.scale
        h = model.version_hash()
        if ws is not None:
            ws.store_object(model)
        parts[pname] = PartRef(hash=h, source=pname)
        placements[pname] = place
        models[pname] = model
    if not parts:
        raise _only_helpers(name, helpers)
    if helpers:
        meta_extra["helpers"] = helpers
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
        meta = {"format": fmt, "source": name, "restored": "none", **meta_extra}
        asm = AsmModel(parts=parts, placements=placements, meta=meta)
    asm.with_parts(models)
    if tags or intents:
        asm = sidecar.check_tags_intents(asm.evolve(tags=tags, intents=intents), ctx)  # type: ignore[assignment]
    return asm


def _only_helpers(name: str, helpers: Sequence[Sequence[str]]) -> CadError:
    listed = ", ".join(f"{body} ({role}, {done})" for body, role, _, done in helpers[:5])
    more = f" and {len(helpers) - 5} more" if len(helpers) > 5 else ""
    return CadError(
        "E_MODEL_LOAD",
        f"nothing of {name} is printed, it holds helper bodies of a slicer project: {listed}{more}",
        "add the part that is printed, or make one of these bodies a normal part in the slicer",
    )


def _merged(pkg: Package, sets: Sequence[TriSet], name: str, helpers: Sequence[Sequence[str]]) -> TriSet:
    if not sets:
        raise _only_helpers(name, helpers)
    if len(sets) == 1:
        return sets[0]
    verts, tris, mats, cols = [], [], [], []
    offset = 0
    any_colour = any("color" in s.attrs for s in sets)
    for s in sets:
        verts.append(s.verts)
        tris.append(s.tris + offset)
        mats.append(s.mat if s.mat is not None else np.full(len(s.tris), -1))
        if any_colour:
            colour = s.attrs.get("color", np.ones((3 * len(s.tris), 4)))
            cols.append(colour if len(colour) == 3 * len(s.tris) else colour[s.tris.reshape(-1)])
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
    """io.info of a 3MF: declared unit, objects, build items, triangles, application, helper bodies of a slicer."""
    pkg = parse_package(path)
    tris = sum(len(o.mesh.tris) for o in pkg.objects.values() if o.mesh is not None)
    helpers: list[list[str]] = []
    for key in dict.fromkeys(key for key, _, _ in _item_keys(pkg, helpers) if key in pkg.objects):
        for piece in _flatten(pkg, key, np.eye(4)):
            if piece.role:
                done = "cut out" if piece.role == _NEGATIVE else "left out"
                helpers.append([piece.name, piece.role, _title(pkg, key), done])
    return {
        "units_declared": pkg.unit,
        "objects": len(pkg.items) or len(pkg.objects),
        "tris": int(tris),
        "version": pkg.metadata.get("Application") or None,
        "helpers": helper_table(helpers),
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
