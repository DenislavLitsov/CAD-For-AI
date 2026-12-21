"""In-memory GLB writer and picking index for a local, Z-up, millimetre scene.

The root converts to glTF metres and Y up. The viewer reads its children directly.
A face range is counted in triangles of a single node. A line range is counted in
segments. Repeated parts use the same local buffers with different node matrices.
"""

from __future__ import annotations

import json
import math
import struct
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel import guards
from cad_for_ai.kernel.model import Model, to_jsonable


def _table(cols: str) -> dict[str, list]:
    return {"cols": cols.split(), "rows": []}


class _GLB:
    """Tightly packed little-endian arrays, one accessor per buffer view."""

    def __init__(self, origin: np.ndarray):
        root = {
            "name": "CAD_For_AI",
            "rotation": [-math.sqrt(0.5), 0, 0, math.sqrt(0.5)],
            "scale": [0.001] * 3,
            "translation": (origin[[0, 2, 1]] * [0.001, 0.001, -0.001]).tolist(),
        }
        self.doc: dict[str, Any] = {
            "asset": {"version": "2.0", "generator": "CAD_For_AI"},
            "scene": 0,
            "scenes": [{"nodes": [0]}],
            "nodes": [root],
        }
        self.binary = bytearray()

    def add(self, key: str, value: dict) -> int:
        items = self.doc.setdefault(key, [])
        items.append(value)
        return len(items) - 1

    def accessor(self, data: np.ndarray, *, index: bool = False, position: bool = False) -> int:
        # glTF reserves the maximum unsigned value for primitive restart.
        # A mesh can have many triangles but still reference few vertices.
        compact = index and int(data.max(initial=0)) < 65535
        dtype = ("<u2" if compact else "<u4") if index else "<f4"
        a = np.ascontiguousarray(data, dtype=dtype)
        if not index and not np.isfinite(a).all():
            raise CadError("E_MODEL_INVALID", "non-finite display coordinate", "check the input scale and geometry")
        view = self.add(
            "bufferViews",
            {"buffer": 0, "byteOffset": len(self.binary), "byteLength": a.nbytes, "target": 34963 if index else 34962},
        )
        self.binary.extend(memoryview(a).cast("B"))
        # Three 16-bit indices leave a two-byte gap for odd triangle counts.
        # Align the next attribute and the BIN chunk without extending this view.
        if compact:
            self.binary.extend(b"\0" * (-a.nbytes % 4))
        accessor = {
            "bufferView": view,
            "componentType": (5123 if compact else 5125) if index else 5126,
            "count": len(a),
            "type": "SCALAR" if index else f"VEC{a.shape[1]}",
        }
        if position:
            accessor.update(min=a.min(axis=0).tolist(), max=a.max(axis=0).tolist())
        return self.add("accessors", accessor)

    def primitive(
        self,
        mode: int,
        points: np.ndarray,
        indices: np.ndarray | None = None,
        *,
        normals: np.ndarray | None = None,
        colors: np.ndarray | None = None,
        surface: bool = False,
    ) -> dict:
        attrs = {"POSITION": self.accessor(points, position=True)}
        prim: dict[str, Any] = {"mode": mode, "attributes": attrs}
        if indices is not None:
            prim["indices"] = self.accessor(indices.reshape(-1), index=True)
        if normals is not None:
            attrs["NORMAL"] = self.accessor(normals)
        if colors is not None:
            c = np.asarray(colors, dtype=float)
            if np.max(c) > 1:
                c = c / 255
            attrs["COLOR_0"] = self.accessor(np.clip(c, 0, 1))
        if surface:
            prim["material"] = self.add(
                "materials", {"doubleSided": True, "pbrMetallicRoughness": {"metallicFactor": 0}}
            )
        return prim

    def node(self, key: str, matrix: np.ndarray, mesh: int) -> int:
        node = self.add("nodes", {"name": key, "mesh": mesh, "matrix": matrix.T.reshape(-1).tolist()})
        self.doc["nodes"][0].setdefault("children", []).append(node)
        return node

    def pack(self) -> bytes:
        if self.binary:
            self.doc["buffers"] = [{"byteLength": len(self.binary)}]
        payload = json.dumps(self.doc, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode()
        payload += b" " * (-len(payload) % 4)
        total = 20 + len(payload) + (8 + len(self.binary) if self.binary else 0)
        header = struct.pack("<4sIII4s", b"glTF", 2, total, len(payload), b"JSON")
        if not self.binary:
            return header + payload
        return b"".join([header, payload, struct.pack("<I4s", len(self.binary), b"BIN\0"), self.binary])


@dataclass
class _Geometry:
    """Picking records in the source model's local frame before per-instance placement."""

    mesh: int = -1
    tris: int = 0
    faces: list[list] = field(default_factory=list)
    edges: list[list] = field(default_factory=list)
    vertices: list[list] = field(default_factory=list)

    def place(self, index: dict, part: str, ordinal: int, matrix: np.ndarray) -> None:
        prefix = part + "/" if part else ""

        def transform(v: Any, *, point: bool = False) -> list[float] | None:
            if v is None:
                return None
            value = matrix[:3, :3] @ v
            if point:
                value += matrix[:3, 3]
            return value.tolist()

        for name, label, start, count, kind, area, centroid, normal, axis, radius in self.faces:
            index["faces"]["rows"].append(
                [
                    prefix + name,
                    label,
                    ordinal,
                    start,
                    count,
                    kind,
                    area,
                    transform(centroid, point=True),
                    transform(normal),
                    transform(axis),
                    radius,
                ]
            )
        index["edges"]["rows"].extend([[prefix + name, *rest] for name, *rest in self.edges])
        index["vertices"]["rows"].extend([[prefix + name, transform(p, point=True)] for name, p in self.vertices])
        index["tess"]["tris"] += self.tris


def _cluster(verts: np.ndarray, tris: np.ndarray, labels: np.ndarray, limit: int) -> tuple[np.ndarray, np.ndarray]:
    """Cluster positions on an isotropic grid without changing the model or merging labels.

    Return vertex indices and the original triangle rows they represent. Keep at least one
    original triangle for small labelled features that a coarse grid would otherwise erase.
    """
    distinct, first = np.unique(labels, return_index=True)
    if len(distinct) > limit:
        raise CadError("E_TOO_LARGE", "more face labels than display triangles", "increase the display limit")
    low = verts.min(axis=0)
    span = float((verts.max(axis=0) - low).max())
    bins = max(2, int(math.sqrt(limit)))
    while span > 0 and bins >= 2:
        # A packed cell id keeps this pass linear in the number of input corners.
        code = np.zeros(len(verts), dtype=np.int64)
        for axis in range(3):
            code *= bins + 1
            code += ((verts[:, axis] - low[axis]) * (bins / span)).astype(np.int64)
        _, representative, ids = np.unique(code, return_index=True, return_inverse=True)
        corner = ids.reshape(-1).astype(np.uint32)[tris]
        keep = np.flatnonzero(
            (corner[:, 0] != corner[:, 1]) & (corner[:, 1] != corner[:, 2]) & (corner[:, 0] != corner[:, 2])
        )
        if len(keep) <= limit:
            missing = first[~np.isin(distinct, labels[keep])]
            if len(keep) + len(missing) <= limit:
                mapped = representative[corner[keep]].astype(np.uint32)
                if len(missing):
                    return np.vstack((mapped, tris[missing])), np.concatenate((keep, missing))
                return mapped, keep
        bins //= 2
    # Coincident or disconnected triangles can persist on every grid. Keep
    # representative rows across the full model instead of just the first patch.
    rest = np.linspace(0, len(tris) - 1, num=limit - len(first), dtype=np.int64)
    chosen = np.unique(np.concatenate([first, rest]))
    return tris[chosen], chosen


def _unit(v: np.ndarray) -> np.ndarray:
    length = np.linalg.norm(v, axis=1)
    missing = length < 1e-20
    v[missing] = (0, 0, 1)
    length[missing] = 1
    return v / length[:, None]


def _full_moments(verts: np.ndarray, tris: np.ndarray, labels: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Accumulate original areas and centroids by label when display clustering changes the facets."""
    groups = np.unique(labels)
    totals = np.zeros(len(groups))
    moments = np.zeros((len(groups), 3))
    # Limit temporary storage independently of input file size.
    batch = 131072
    for i in range(0, len(tris), batch):
        ids = np.searchsorted(groups, labels[i : i + batch])
        a, b, c = (verts[tris[i : i + batch, k]] for k in range(3))
        area = np.linalg.norm(np.cross(b - a, c - a), axis=1) * 0.5
        totals += np.bincount(ids, weights=area, minlength=len(groups))
        local = (a + b + c) * (area / 3)[:, None]
        for axis in range(3):
            moments[:, axis] += np.bincount(ids, weights=local[:, axis], minlength=len(groups))
    return totals, moments


def _triangles(glb: _GLB, geo: _Geometry, model: Any, source: Any, origin: np.ndarray, limit: int, tess: dict) -> dict:
    surface = model.kind == "surface"
    colors = None
    corner_color = False
    if surface:
        verts, tris, labels = model.verts, model.tris, model.labels
        colors = model.attrs.get("color")
        corner_color = colors is not None and len(colors) != len(verts)
    elif {"r", "g", "b"}.issubset(model.props):
        props, tris, labels = model.prop_arrays()
        verts = props[:, :3]
        colors = props[:, [3 + model.props.index(c) for c in "rgba" if c in model.props]]
    else:
        verts, tris, labels = model.arrays()
    if not len(tris):
        raise CadError("E_GEOM_EMPTY", "no surface triangles", "supply a model with at least one triangle")
    reduced = len(tris) > limit
    full = None
    if reduced:
        display, keep = _cluster(verts, tris, labels, limit)
        if source.kind != "brep" and not tess["preview"]:
            full = _full_moments(verts, tris, labels)
        tris = display
        labels = labels[keep]
        if corner_color:
            colors = colors.reshape(-1, 3, colors.shape[1])[keep].reshape(-1, colors.shape[1])
        tess["decimated"] = True
    order = np.argsort(labels, kind="stable")
    tris = tris[order]
    labels = labels[order]
    start = np.r_[0, np.flatnonzero(np.diff(labels)) + 1]
    end = np.r_[start[1:], len(labels)]
    geo.tris = len(tris)

    # Split shared vertices at face boundaries so highlighting one face never
    # touches its neighbours. Within a face use area-weighted vertex normals.
    if corner_color or len(start) == 1 and labels[0] == 0:
        used = tris.reshape(-1)
        indices = np.arange(len(used), dtype=np.uint32).reshape(-1, 3)
        if corner_color:
            colors = colors.reshape(-1, 3, colors.shape[1])[order].reshape(-1, colors.shape[1])
    else:
        packed = (labels.astype(np.uint64)[:, None] << 32) | tris
        keys, inv = np.unique(packed.reshape(-1), return_inverse=True)
        used = keys.astype(np.uint32)
        indices = inv.astype(np.uint32).reshape(-1, 3)
    p = verts[used]
    a, b, c = (p[indices[:, k]] for k in range(3))
    cross = np.cross(b - a, c - a)
    normals = np.zeros_like(p)
    for k in range(3):
        np.add.at(normals, indices[:, k], cross)
    if colors is not None and not corner_color:
        colors = colors[used]
    elif colors is None and model.materials:
        palette = {
            label: model.materials[i].base_color
            for label, i in model.names.materials().items()
            if i < len(model.materials)
        }
        if palette:
            colors = np.ones((len(used), 4))
            for i, j in zip(start, end):
                if int(labels[i]) in palette:
                    colors[indices[i:j]] = palette[int(labels[i])]

    # Resolve B-rep ids through the kernel's +1 tessellation labels. Large scenes
    # still get centroids and areas, without an expensive fit per triangle group.
    props_ok = not tess["preview"] and len(start) <= 2000 and not surface and (not reduced or source.kind == "brep")
    if full is not None:
        totals, moments = full
    else:
        areas = np.linalg.norm(cross, axis=1) / 2
        totals = np.add.reduceat(areas, start)
        moments = np.add.reduceat((a + b + c) * (areas / 3)[:, None], start, axis=0)
    suffix = None
    for i, j, total, moment in zip(start, end, totals, moments):
        label = int(labels[i])
        face_id = label - 1 if source.kind == "brep" and label else label
        name = model.names.name(label)
        if name is None:
            suffix = suffix or source.version_hash()[:8]
            name = f"face:{face_id}@{suffix}"
        props = source.face_props(face_id) if props_ok and label else None
        if props is None:
            centroid = moment / total if total > 0 else a[i]
            metadata = [None, float(total), centroid, None, None, None]
        else:
            metadata = [props.type, props.area_mm2, props.centroid_mm, props.normal, props.axis, props.radius_mm]
        geo.faces.append([name, label, int(i), int(j - i), *metadata])
    return glb.primitive(4, p - origin, indices, normals=_unit(normals), colors=colors, surface=surface)


def _paths(model: Any, tol: float, geo: _Geometry) -> dict[str, np.ndarray]:
    if model.kind == "brep":
        geo.vertices = [[name, model.vertex_point(i)] for i, name in enumerate(model.vertex_names()) if name]
        return model.edge_names()
    if model.kind == "mesh":
        # A monolithic imported STL has no label boundaries to extract.
        return model.edge_names() if len(geo.faces) > 1 and model.tris() <= 2000000 else {}
    if model.kind not in ("sketch", "flat"):
        return {}
    from cad_for_ai.kernel.sketch import _segment_points

    paths = {}
    sketch = model.kind == "sketch"
    layers = {"": model.entities} if sketch else model.layers
    for layer, entities in layers.items():
        for entity in entities:
            name = (layer + "/" if layer else "") + entity["id"]
            shape = _segment_points(entity, tol)
            if shape is None:
                if entity["type"] == "point":
                    p = entity["p"]
                    geo.vertices.append([name, model.to_model(p) if sketch else [*p, 0]])
                continue
            points, closed = shape
            if closed:
                points = np.vstack([points, points[0]])
            paths[name] = model.to_model(points) if sketch else np.column_stack((points, np.zeros(len(points))))
    return paths


def _geometry(glb: _GLB, model: Any, origin: np.ndarray, limit: int, tess: dict, tol: float, angle: float) -> _Geometry:
    geo = _Geometry()
    solid = model
    if model.kind == "brep":
        if tess["preview"]:
            solid = model.tessellate(max(1e-6, model.size_mm() * 1e-3), 20)
        else:
            from cad_for_ai.kernel.convert import to_mesh

            solid = to_mesh(model, tol_mm=tol, angle_deg=angle, max_tris=max(12, limit))
        used = solid.provenance.tess
        tess["tol_mm"] = max(tess["tol_mm"], used["tol_mm"])
        tess["angle_deg"] = max(tess["angle_deg"], used["angle_deg"])
        if "requested_tol_mm" in used:
            tess["coarsened"] = True
    primitives = []
    if solid.kind in ("mesh", "surface"):
        primitives.append(_triangles(glb, geo, solid, model, origin, limit, tess))
    elif model.kind == "pointcloud":
        primitives.append(glb.primitive(0, model.points - origin, colors=model.colors))
    # Picking and measurements stay disabled until the final geometry arrives.
    paths = {} if tess["preview"] and model.kind in ("mesh", "brep", "surface") else _paths(model, tol, geo)
    offset = 0
    lines = []
    for name, p in sorted(paths.items()):
        if len(p) < 2:
            continue
        length = float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())
        geo.edges.append([name, offset, len(p) - 1, length])
        lines.append(np.stack([p[:-1], p[1:]], axis=1).reshape(-1, 3))
        offset += len(p) - 1
    if lines:
        primitives.append(glb.primitive(1, np.vstack(lines) - origin))
    if model.kind in ("sketch", "flat") and geo.vertices:
        primitives.append(glb.primitive(0, np.array([p for _, p in geo.vertices]) - origin))
    if primitives:
        geo.mesh = glb.add("meshes", {"primitives": primitives})
    return geo


def export_model(
    model: Model,
    *,
    quality: str,
    max_tris: int = 2000000,
    preview: bool = False,
    tol_mm: float = 0.01,
    angle_deg: float = 2.0,
) -> tuple[bytes, dict[str, Any]]:
    """Encode a scene in memory. All JSON positions are in world mm at the home pose.

    The browser skips the root transform. Meshes in assemblies stay in part-local
    coordinates. To animate, replace each child's matrix with T(-origin_mm) @ pose.
    For a single model the offset is baked into the positions before float32 conversion.
    """
    if max_tris < 1:
        raise ValueError("max_tris must be positive")
    kind = model.kind
    supported = kind in {"mesh", "surface", "brep", "asm", "flat", "sketch", "pointcloud"}
    bounds = np.asarray(model.bbox() if supported else np.zeros((2, 3)), dtype=float)
    origin = bounds.mean(axis=0)
    glb = _GLB(origin)
    digest = model.version_hash()
    tess = {"tol_mm": 0.0, "angle_deg": 0.0, "tris": 0, "preview": preview, "coarsened": False, "decimated": False}
    index = {
        "cadforai_view": 1,
        "hash": digest,
        "q": quality,
        "kind": kind,
        "units": "mm",
        "origin_mm": origin.tolist(),
        "bbox_mm": bounds.reshape(-1).tolist(),
        "tess": tess,
        "faces": _table("name label prim start count type area_mm2 centroid_mm normal axis radius_mm"),
        "edges": _table("name start count length_mm"),
        "vertices": _table("name at_mm"),
        "parts": _table("name node hash hue"),
        "joints": _table("name kind parent child origin_mm axis range home unit driver ratio offset"),
        "tags": dict(model.tags),
        "intents": [intent.to_dict() for intent in model.intents],
        "materials": [m.to_dict() for m in getattr(model, "materials", ())],
        "unsupported": not supported,
        "warn": [],
    }
    if not supported:
        return glb.pack(), index
    with guards.collect_warnings() as notes:
        if kind == "asm":
            from cad_for_ai.kernel.plate import is_plate, plate_bed

            if is_plate(model):
                index["plate"] = plate_bed(model).json()
            home = model.pose({})
            cache = {}
            for ordinal, name in enumerate(sorted(model.parts)):
                part = model.parts[name]
                if part.hash not in cache:
                    src = model.part_model(name)
                    cache[part.hash] = _geometry(glb, src, np.zeros(3), max_tris // len(home), tess, tol_mm, angle_deg)
                geometry = cache[part.hash]
                if geometry.mesh < 0:
                    raise CadError("E_GEOM_EMPTY", f"part {name} has no display geometry", "check the assembly inputs")
                matrix = home[name].copy()
                matrix[:3, 3] -= origin
                node = glb.node(name, matrix, geometry.mesh)
                index["parts"]["rows"].append([name, node, part.hash, ordinal % 10])
                geometry.place(index, name, ordinal, home[name])
                if part.material:
                    index["materials"].append({"part": name, "profile": part.material})
            couplings = {c.driven: c for c in model.couplings}
            for joint in model.coordinate_joints():
                c = couplings.get(joint.name)
                index["joints"]["rows"].append(
                    [
                        joint.name,
                        joint.kind,
                        joint.parent,
                        joint.child,
                        joint.origin_mm,
                        joint.axis,
                        joint.range,
                        joint.home,
                        joint.unit,
                        c.driver if c else None,
                        c.ratio if c else None,
                        c.offset if c else None,
                    ]
                )
        else:
            geometry = _geometry(glb, model, origin, max_tris, tess, tol_mm, angle_deg)
            if geometry.mesh >= 0:
                glb.node(kind, np.eye(4), geometry.mesh)
                geometry.place(index, "", 0, np.eye(4))
        index["warn"] = [w["code"] for w in notes]
    if tess["decimated"] and "W_LOW_RESOLUTION" not in index["warn"]:
        index["warn"].append("W_LOW_RESOLUTION")
    if len(glb.doc["nodes"]) == 1:
        index["unsupported"] = True
    return glb.pack(), to_jsonable(index)
