"""Slicer project 3MF files (section 8.12): placed meshes, modifier parts with their settings, and the slicer's version
tag, written for OrcaSlicer (BambuStudio layout) or PrusaSlicer, and read back for checks and recorded fixtures.

OrcaSlicer layout: 3D/3dmodel.model holds one assembled object per model (components pointing at the meshes in
3D/Objects/object_<k>.model) and the version tag `<metadata name="OrcaSlicer">X.Y.Z</metadata>` (without it the
command line exits -24, "file version not supported"); Metadata/model_settings.config gives every part its subtype
(normal_part or modifier_part) and its settings; Metadata/project_settings.config holds the whole configuration.
PrusaSlicer layout: one 3D/3dmodel.model with every volume of an object in one mesh, Metadata/Slic3r_PE_model.config
naming each volume's triangle range, modifier flag and settings, and Metadata/Slic3r_PE.config (the ini).

Meshes are written in plate coordinates (already placed) with identity transforms, so the file slices as placed
with `--orient 0 --arrange 0`. No thumbnail is ever written or referenced (no OpenGL headless). Output is
byte-deterministic: zip entries carry a fixed date and ids derive from the content, never from uuid4.
Imports the standard library and numpy only.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import numpy as np

__all__ = [
    "IDENTITY_3MF",
    "Object3MF",
    "Part3MF",
    "ProjectInfo",
    "format_number",
    "read_project_3mf",
    "transform_3mf",
    "write_orca_3mf",
    "write_prusa_3mf",
]

_CORE_NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
_PROD_NS = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
_BAMBU_NS = "http://schemas.bambulab.com/package/2021"
_SLIC3R_NS = "http://schemas.slic3r.org/3mf/2017/06"
_REL_TYPE = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"
_THUMB_MARKERS = ("thumbnail", ".png", ".jpg", ".jpeg")
_DATE = (1980, 1, 1, 0, 0, 0)  # fixed zip entry date: the archive bytes depend on the content only
IDENTITY_3MF = "1 0 0 0 1 0 0 0 1 0 0 0"  # 3MF affine transform (3 x 4, column-major rows of the 3MF spec)
_IDENTITY_4X4 = "1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"  # model_settings.config "matrix" (row-major 4 x 4)

_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
    ' <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
    ' <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
    ' <Default Extension="config" ContentType="application/vnd.ms-package.3dmanufacturing-config+xml"/>\n'
    "</Types>\n"
)


@dataclass(frozen=True)
class Part3MF:
    """One volume of an object: a placed triangle mesh, normal or modifier, with its own settings (native keys)."""

    name: str
    verts: np.ndarray  # (n, 3) float64, plate coordinates in mm
    tris: np.ndarray  # (m, 3) integer vertex indices
    subtype: str = "normal_part"  # normal_part, modifier_part or support_blocker
    settings: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))


@dataclass(frozen=True)
class Object3MF:
    """One printable object: its parts (the first is the model, the others modifier zones) and object settings."""

    name: str
    parts: tuple[Part3MF, ...]
    settings: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))


@dataclass(frozen=True)
class ProjectInfo:
    """What read_project_3mf found: the version tags, every object with its parts, the settings files, and whether
    any thumbnail is written or referenced."""

    tags: Mapping[str, str]
    objects: tuple[Mapping[str, Any], ...]
    project_settings: Mapping[str, Any] | None
    ini: Mapping[str, str] | None
    entries: tuple[str, ...]
    thumbnails: bool
    gcode_entries: tuple[str, ...] = ()


def escape(text: str) -> str:
    """XML character data: &, < and > escaped."""
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def quoteattr(text: str) -> str:
    """An XML attribute value in double quotes, with &, <, > and " escaped."""
    return '"' + escape(text).replace('"', "&quot;") + '"'


def format_number(x: float) -> str:
    """A coordinate or setting number as short ASCII text: up to 6 decimals, trailing zeros removed (1e-6 mm)."""
    import numpy as np

    v = float(x)
    if not np.isfinite(v):
        raise ValueError(f"non-finite number {v!r} cannot be written to a 3MF")
    text = f"{v:.6f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _uuid(*parts: object) -> str:
    """A UUID-shaped id derived from the content (deterministic files)."""
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return f"{digest[:8]}-{digest[8:12]}-{digest[12:16]}-{digest[16:20]}-{digest[20:32]}"


def _mesh_xml(verts: np.ndarray, tris: np.ndarray, indent: str) -> str:
    import numpy as np

    v = np.asarray(verts, dtype=np.float64).reshape(-1, 3)
    t = np.asarray(tris, dtype=np.int64).reshape(-1, 3)
    if len(v) == 0 or len(t) == 0:
        raise ValueError("a 3MF part needs at least one triangle")
    if t.min() < 0 or t.max() >= len(v):
        raise ValueError("triangle indices out of range")
    rows = [f"{indent}<mesh>", f"{indent} <vertices>"]
    rows += [
        f'{indent}  <vertex x="{format_number(a)}" y="{format_number(b)}" z="{format_number(c)}"/>' for a, b, c in v
    ]
    rows += [f"{indent} </vertices>", f"{indent} <triangles>"]
    rows += [f'{indent}  <triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in t.tolist()]
    rows += [f"{indent} </triangles>", f"{indent}</mesh>"]
    return "\n".join(rows)


def _rels(targets: Sequence[str]) -> str:
    rows = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">',
    ]
    rows += [f' <Relationship Target="{t}" Id="rel-{i}" Type="{_REL_TYPE}"/>' for i, t in enumerate(targets, 1)]
    rows.append("</Relationships>")
    return "\n".join(rows) + "\n"


def _metadata_rows(settings: Mapping[str, Any], indent: str) -> list[str]:
    return [
        f"{indent}<metadata key={quoteattr(str(k))} value={quoteattr(_setting_text(v))}/>"
        for k, v in sorted(settings.items())
    ]


def _setting_text(value: Any) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return format_number(value)
    if isinstance(value, (list, tuple)):
        return ",".join(_setting_text(v) for v in value)
    return str(value)


def _check_ascii(text: str, what: str) -> None:
    try:
        text.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError(f"{what} must be ASCII: {text[:40]!r}") from exc


def _write_zip(path: Path, entries: Sequence[tuple[str, str | bytes]]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, body in entries:
            info = zipfile.ZipInfo(name, date_time=_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, body.encode("utf-8") if isinstance(body, str) else body)
    return path


def write_orca_3mf(
    path: str | Path,
    objects: Sequence[Object3MF],
    *,
    version: str,
    application: str | None = None,
    project_settings: Mapping[str, Any] | None = None,
) -> Path:
    """Write an OrcaSlicer project 3MF: one assembled object per entry of `objects` (two models give two objects),
    modifier parts with their settings, `<metadata name="OrcaSlicer">version</metadata>` (empty `version` writes no
    tag: only for the regression fixture of the -24 quirk), and the whole configuration in project_settings.config.
    `application` is the "Application" metadata the slicer itself writes (e.g. "BambuStudio-02.06.00.51")."""
    if not objects:
        raise ValueError("a project needs at least one object")
    counter = 1
    plan: list[tuple[Object3MF, list[int], int]] = []
    for obj in objects:
        if not obj.parts:
            raise ValueError(f"object {obj.name!r} has no parts")
        ids = list(range(counter, counter + len(obj.parts)))
        counter += len(obj.parts)
        plan.append((obj, ids, counter))
        counter += 1
    head = (
        f'<model unit="millimeter" xml:lang="en-US" xmlns="{_CORE_NS}" xmlns:BambuStudio="{_BAMBU_NS}" '
        f'xmlns:p="{_PROD_NS}" requiredextensions="p">'
    )
    tags = []
    if application:
        _check_ascii(application, "application")
        tags.append(f' <metadata name="Application">{escape(application)}</metadata>')
    if version:
        _check_ascii(version, "version")
        tags.append(f' <metadata name="OrcaSlicer">{escape(version)}</metadata>')
    tags.append(' <metadata name="BambuStudio:3mfVersion">1</metadata>')
    entries: list[tuple[str, str | bytes]] = [("[Content_Types].xml", _CONTENT_TYPES)]
    root = ['<?xml version="1.0" encoding="UTF-8"?>', head, *tags, " <resources>"]
    build = []
    settings_rows = ['<?xml version="1.0" encoding="UTF-8"?>', "<config>"]
    object_files: list[str] = []
    for k, (obj, ids, oid) in enumerate(plan, 1):
        _check_ascii(obj.name, "object name")
        file_name = f"3D/Objects/object_{k}.model"
        object_files.append("/" + file_name)
        meshes = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            head,
            ' <metadata name="BambuStudio:3mfVersion">1</metadata>',
        ]
        meshes.append(" <resources>")
        components = []
        for part, pid in zip(obj.parts, ids):
            _check_ascii(part.name, "part name")
            if part.subtype not in ("normal_part", "modifier_part", "support_blocker"):
                raise ValueError(f"unknown part subtype {part.subtype!r}")
            uid = _uuid("part", k, pid, part.name, len(part.verts), len(part.tris))
            meshes.append(f'  <object id="{pid}" p:UUID="{uid}" type="model">')
            meshes.append(_mesh_xml(part.verts, part.tris, "   "))
            meshes.append("  </object>")
            cuid = _uuid("component", k, pid)
            components.append(
                f'    <component p:path="/{file_name}" objectid="{pid}" p:UUID="{cuid}" transform="{IDENTITY_3MF}"/>'
            )
        meshes += [" </resources>", " <build/>", "</model>"]
        entries.append((file_name, "\n".join(meshes) + "\n"))
        root.append(f'  <object id="{oid}" p:UUID="{_uuid("object", k, obj.name)}" type="model">')
        root += ["   <components>", *components, "   </components>", "  </object>"]
        build.append(f'  <item objectid="{oid}" p:UUID="{_uuid("item", k)}" transform="{IDENTITY_3MF}" printable="1"/>')
        settings_rows.append(f'  <object id="{oid}">')
        settings_rows.append(f'    <metadata key="name" value={quoteattr(obj.name)}/>')
        settings_rows.append('    <metadata key="extruder" value="1"/>')
        settings_rows += _metadata_rows(obj.settings, "    ")
        for part, pid in zip(obj.parts, ids):
            settings_rows.append(f'    <part id="{pid}" subtype="{part.subtype}">')
            settings_rows.append(f'      <metadata key="name" value={quoteattr(part.name)}/>')
            settings_rows.append(f'      <metadata key="matrix" value="{_IDENTITY_4X4}"/>')
            settings_rows += _metadata_rows(part.settings, "      ")
            settings_rows.append("    </part>")
        settings_rows.append("  </object>")
    root += [" </resources>", f' <build p:UUID="{_uuid("build", len(plan))}">', *build, " </build>", "</model>"]
    settings_rows += [
        "  <plate>",
        '    <metadata key="plater_id" value="1"/>',
        '    <metadata key="plater_name" value=""/>',
        '    <metadata key="locked" value="false"/>',
    ]
    for k, (_, _, oid) in enumerate(plan, 1):
        settings_rows += [
            "    <model_instance>",
            f'      <metadata key="object_id" value="{oid}"/>',
            '      <metadata key="instance_id" value="0"/>',
            f'      <metadata key="identify_id" value="{k}"/>',
            "    </model_instance>",
        ]
    settings_rows += ["  </plate>", "  <assemble>", "  </assemble>", "</config>"]
    entries.append(("_rels/.rels", _rels(["/3D/3dmodel.model"])))
    entries.append(("3D/3dmodel.model", "\n".join(root) + "\n"))
    entries.append(("3D/_rels/3dmodel.model.rels", _rels(object_files)))
    entries.append(("Metadata/model_settings.config", "\n".join(settings_rows) + "\n"))
    if project_settings is not None:
        text = json.dumps(dict(project_settings), indent=4, sort_keys=True, ensure_ascii=True)
        entries.append(("Metadata/project_settings.config", text + "\n"))
    return _write_zip(Path(path), entries)


def write_prusa_3mf(
    path: str | Path, objects: Sequence[Object3MF], *, version: str, ini: Mapping[str, str] | None = None
) -> Path:
    """Write a PrusaSlicer project 3MF: one mesh per object holding all its volumes, Slic3r_PE_model.config naming
    each volume's triangle range, modifier flag and settings, and the configuration as Slic3r_PE.config (ini)."""
    import numpy as np

    if not objects:
        raise ValueError("a project needs at least one object")
    _check_ascii(version, "version")
    rows = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<model unit="millimeter" xml:lang="en-US" xmlns="{_CORE_NS}" xmlns:slic3rpe="{_SLIC3R_NS}">',
        ' <metadata name="slic3rpe:Version3mf">1</metadata>',
        f' <metadata name="Application">{escape("PrusaSlicer-" + version)}</metadata>',
        " <resources>",
    ]
    cfg = ['<?xml version="1.0" encoding="UTF-8"?>', "<config>"]
    build = []
    for k, obj in enumerate(objects, 1):
        _check_ascii(obj.name, "object name")
        verts: list[np.ndarray] = []
        tris: list[np.ndarray] = []
        ranges: list[tuple[int, int]] = []
        offset = 0
        first = 0
        for part in obj.parts:
            v = np.asarray(part.verts, dtype=np.float64).reshape(-1, 3)
            t = np.asarray(part.tris, dtype=np.int64).reshape(-1, 3)
            verts.append(v)
            tris.append(t + offset)
            ranges.append((first, first + len(t) - 1))
            offset += len(v)
            first += len(t)
        rows.append(f'  <object id="{k}" type="model">')
        rows.append(_mesh_xml(np.concatenate(verts), np.concatenate(tris), "   "))
        rows.append("  </object>")
        build.append(f'  <item objectid="{k}" transform="{IDENTITY_3MF}" printable="1"/>')
        cfg.append(f'  <object id="{k}" instances_count="1">')
        cfg.append(f'    <metadata type="object" key="name" value={quoteattr(obj.name)}/>')
        cfg += [
            f'    <metadata type="object" key={quoteattr(str(key))} value={quoteattr(_setting_text(val))}/>'
            for key, val in sorted(obj.settings.items())
        ]
        for part, (lo, hi) in zip(obj.parts, ranges):
            _check_ascii(part.name, "part name")
            cfg.append(f'    <volume firstid="{lo}" lastid="{hi}">')
            cfg.append(f'      <metadata type="volume" key="name" value={quoteattr(part.name)}/>')
            modifier = "1" if part.subtype == "modifier_part" else "0"
            cfg.append(f'      <metadata type="volume" key="modifier" value="{modifier}"/>')
            if part.subtype == "modifier_part":
                cfg.append('      <metadata type="volume" key="volume_type" value="ParameterModifier"/>')
            elif part.subtype == "support_blocker":
                cfg.append('      <metadata type="volume" key="volume_type" value="SupportBlocker"/>')
            cfg += [
                f'      <metadata type="volume" key={quoteattr(str(key))} value={quoteattr(_setting_text(val))}/>'
                for key, val in sorted(part.settings.items())
            ]
            cfg.append("    </volume>")
        cfg.append("  </object>")
    rows += [" </resources>", " <build>", *build, " </build>", "</model>"]
    cfg.append("</config>")
    entries: list[tuple[str, str | bytes]] = [
        ("[Content_Types].xml", _CONTENT_TYPES),
        ("_rels/.rels", _rels(["/3D/3dmodel.model"])),
        ("3D/3dmodel.model", "\n".join(rows) + "\n"),
        ("Metadata/Slic3r_PE_model.config", "\n".join(cfg) + "\n"),
    ]
    if ini is not None:
        text = "".join(f"; {k} = {_setting_text(v)}\n" for k, v in sorted(ini.items()))
        entries.append(("Metadata/Slic3r_PE.config", f"; generated by PrusaSlicer {version}\n\n" + text))
    return _write_zip(Path(path), entries)


# ---------------------------------------------------------------------------------------------------------------
# reading


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _mesh_of(obj: Any) -> tuple[np.ndarray, np.ndarray] | None:
    import numpy as np

    mesh = next((c for c in obj if _local(c.tag) == "mesh"), None)
    if mesh is None:
        return None
    verts: list[tuple[float, float, float]] = []
    tris: list[tuple[int, int, int]] = []
    for block in mesh:
        name = _local(block.tag)
        if name == "vertices":
            verts += [(float(v.get("x")), float(v.get("y")), float(v.get("z"))) for v in block]
        elif name == "triangles":
            tris += [(int(t.get("v1")), int(t.get("v2")), int(t.get("v3"))) for t in block]
    return np.asarray(verts, dtype=np.float64).reshape(-1, 3), np.asarray(tris, dtype=np.int64).reshape(-1, 3)


def read_project_3mf(path: str | Path | bytes) -> ProjectInfo:
    """Read a slicer project 3MF (ours, or one a slicer wrote): version tags ("OrcaSlicer", "Application",
    "BambuStudio:3mfVersion", "slic3rpe:Version3mf"), each object with its parts (name, subtype, settings,
    triangle and vertex counts, bounds, transform), project_settings.config, the Slic3r_PE.config ini, the zip
    entries, any G-code inside, and whether any thumbnail is written or referenced."""

    import io
    import xml.etree.ElementTree as ET

    source = io.BytesIO(bytes(path)) if isinstance(path, (bytes, bytearray)) else Path(path)
    with zipfile.ZipFile(source) as archive:
        names = tuple(archive.namelist())
        texts = {n: archive.read(n) for n in names if not n.lower().endswith(".gcode")}
    root = ET.fromstring(texts["3D/3dmodel.model"])
    tags = {str(m.get("name")): (m.text or "") for m in root if _local(m.tag) == "metadata"}
    meshes: dict[tuple[str, str], tuple[np.ndarray, np.ndarray]] = {}
    for name, body in texts.items():
        if not name.endswith(".model"):
            continue
        tree = root if name == "3D/3dmodel.model" else ET.fromstring(body)
        for res in tree:
            if _local(res.tag) != "resources":
                continue
            for obj in res:
                if _local(obj.tag) == "object":
                    found = _mesh_of(obj)
                    if found is not None:
                        meshes[(name, str(obj.get("id")))] = found
    parts_cfg: dict[str, dict[str, Any]] = {}
    object_cfg: dict[str, dict[str, str]] = {}
    model_cfg = texts.get("Metadata/model_settings.config")
    if model_cfg is not None:
        for obj in ET.fromstring(model_cfg):
            if _local(obj.tag) != "object":
                continue
            oid = str(obj.get("id"))
            object_cfg[oid] = {str(m.get("key")): str(m.get("value")) for m in obj if _local(m.tag) == "metadata"}
            for part in obj:
                if _local(part.tag) != "part":
                    continue
                meta = {str(m.get("key")): str(m.get("value")) for m in part if _local(m.tag) == "metadata"}
                parts_cfg[str(part.get("id"))] = {"subtype": str(part.get("subtype") or "normal_part"), "meta": meta}
    prusa_cfg = texts.get("Metadata/Slic3r_PE_model.config")
    prusa_volumes: dict[str, list[dict[str, Any]]] = {}
    if prusa_cfg is not None:
        for obj in ET.fromstring(prusa_cfg):
            if _local(obj.tag) != "object":
                continue
            oid = str(obj.get("id"))
            object_cfg[oid] = {
                str(m.get("key")): str(m.get("value"))
                for m in obj
                if _local(m.tag) == "metadata" and m.get("type") == "object"
            }
            vols = []
            for vol in obj:
                if _local(vol.tag) != "volume":
                    continue
                meta = {str(m.get("key")): str(m.get("value")) for m in vol if _local(m.tag) == "metadata"}
                vols.append({"first": int(vol.get("firstid", 0)), "last": int(vol.get("lastid", -1)), "meta": meta})
            prusa_volumes[oid] = vols
    objects: list[dict[str, Any]] = []
    build_items = [it for b in root if _local(b.tag) == "build" for it in b if _local(it.tag) == "item"]
    for res in root:
        if _local(res.tag) != "resources":
            continue
        for obj in res:
            if _local(obj.tag) != "object":
                continue
            oid = str(obj.get("id"))
            item = next((it for it in build_items if str(it.get("objectid")) == oid), None)
            if item is None:
                continue
            parts: list[dict[str, Any]] = []
            comps = next((c for c in obj if _local(c.tag) == "components"), None)
            if comps is not None:
                for comp in comps:
                    target = str(comp.get(f"{{{_PROD_NS}}}path") or "/3D/3dmodel.model").lstrip("/")
                    pid = str(comp.get("objectid"))
                    found = meshes.get((target, pid))
                    cfg = parts_cfg.get(pid, {"subtype": "normal_part", "meta": {}})
                    parts.append(_part_record(pid, found, cfg["subtype"], cfg["meta"], comp.get("transform")))
            else:
                found = meshes.get(("3D/3dmodel.model", oid))
                vols = prusa_volumes.get(oid)
                if vols and found is not None:
                    v, t = found
                    for vol in vols:
                        sub = t[vol["first"] : vol["last"] + 1]
                        meta = dict(vol["meta"])
                        subtype = "modifier_part" if meta.get("modifier") == "1" else "normal_part"
                        if meta.get("volume_type") == "SupportBlocker":
                            subtype = "support_blocker"
                        parts.append(_part_record(str(vol["first"]), (v, sub), subtype, meta, None))
                else:
                    parts.append(_part_record(oid, found, "normal_part", {}, None))
            item_transform = str(item.get("transform") or IDENTITY_3MF)
            objects.append(
                {
                    "id": oid,
                    "name": object_cfg.get(oid, {}).get("name", ""),
                    "settings": {k: v for k, v in object_cfg.get(oid, {}).items() if k not in ("name", "extruder")},
                    "transform": item_transform,
                    "parts": _finish_parts(parts, item_transform),
                }
            )
    project = None
    if "Metadata/project_settings.config" in texts:
        try:
            project = json.loads(texts["Metadata/project_settings.config"].decode("utf-8"))
        except ValueError:
            project = None
    ini = None
    if "Metadata/Slic3r_PE.config" in texts:
        ini = {}
        for line in texts["Metadata/Slic3r_PE.config"].decode("utf-8", "replace").splitlines():
            if line.startswith("; ") and " = " in line:
                key, _, value = line[2:].partition(" = ")
                ini[key.strip()] = value
    thumbs = any(any(m in n.lower() for m in _THUMB_MARKERS) for n in names) or any(
        b"thumbnail" in body.lower() or b".png" in body.lower() for n, body in texts.items() if n.endswith(".rels")
    )
    return ProjectInfo(
        tags=MappingProxyType(tags),
        objects=tuple(objects),
        project_settings=project,
        ini=ini,
        entries=names,
        thumbnails=thumbs,
        gcode_entries=tuple(n for n in names if n.lower().endswith(".gcode")),
    )


def transform_3mf(points: np.ndarray, text: str | None) -> np.ndarray:
    """Apply a 3MF transform attribute ("m00 m01 m02 m10 m11 m12 m20 m21 m22 m30 m31 m32", row vectors:
    p' = p M + t) to (n, 3) points."""
    import numpy as np

    p = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    if not text:
        return p.copy()
    vals = [float(x) for x in str(text).split()]
    if len(vals) != 12:
        raise ValueError(f"a 3MF transform has 12 numbers, not {len(vals)}")
    m = np.array(vals[:9], dtype=np.float64).reshape(3, 3)
    return p @ m + np.array(vals[9:], dtype=np.float64)


def _part_record(
    pid: str,
    mesh: tuple[np.ndarray, np.ndarray] | None,
    subtype: str,
    meta: Mapping[str, str],
    transform: str | None,
) -> dict[str, Any]:
    import numpy as np

    settings = {k: v for k, v in meta.items() if k not in ("name", "matrix", "modifier", "volume_type")}
    record: dict[str, Any] = {
        "id": pid,
        "name": meta.get("name", ""),
        "subtype": subtype,
        "settings": settings,
        "transform": transform or IDENTITY_3MF,
        "tris": 0,
        "verts": 0,
        "_points": None,
    }
    if mesh is not None:
        v, t = mesh
        used = v[np.unique(t)] if len(t) else v[:0]
        record["tris"] = len(t)
        record["verts"] = len(used)
        record["_points"] = transform_3mf(used, transform)
    return record


def _finish_parts(parts: list[dict[str, Any]], item_transform: str | None) -> list[dict[str, Any]]:
    """Plate-frame bounds of every part (component transform, then the build item's) and the part's plate points
    dropped from the record."""
    for part in parts:
        pts = part.pop("_points", None)
        if pts is not None and len(pts):
            world = transform_3mf(pts, item_transform)
            part["bounds_mm"] = [world.min(axis=0).tolist(), world.max(axis=0).tolist()]
    return parts
