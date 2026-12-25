"""Selector resolution (section 4.9) on any model kind: names, tags, kinds with filters, raw indices, points, axes
and planes; part-qualified on assemblies (geometry in the assembly frame at a pose), layer-qualified on flats. A tag
is read in the frame it was written in: the tag of a part ("lid/mount") in the part's own frame, a tag of the assembly
at the home pose.

Singular kinds (face(...), edge(...)) must match exactly one entity: more raise E_REF_AMBIGUOUS with up to 5
candidate rows (ref, type, area_mm2, centroid_mm), none E_REF_NOT_FOUND with near misses; plural kinds must match at
least one. Raw indices must name the current version hash (else E_REF_STALE) and warn W_REF_UNSTABLE.

Entities per kind: brep faces, edges (non-degenerate), vertices and bodies (solids of solid()); mesh faces (label
groups, types from primitive fits), edges (label-group boundaries "a^b"), vertices (triangle vertices) and bodies
(connected components); surface faces (label groups) and vertices; point clouds vertices (points); sketch and flat
entities ("e<k>", flats "LAYER/e<k>"); assembly parts ("parts(name=lid)"; "lid/<selector>" selects inside the part).

Filter semantics (all of a term's filters must hold; max, min, near and nth apply last, in that order):
- type: faces plane cyl cone sphere torus bspline other; edges and entities line circle arc ellipse bspline polyline
  other (on the edges of every kernel "circle" is any circular edge, closed or not, as EdgeProps.type says, and "arc"
  a circular edge that is not closed; sketch and flat entities keep their own entity type);
- normal=DIR~deg: planar faces whose outward normal lies within deg (default 1) of DIR;
- axis=DIR: cylinders, cones, tori and circles whose axis is parallel to DIR (either sign);
- parallel=DIR: line edges along DIR, planar faces containing DIR, cylinders whose axis is along DIR;
- perp=DIR: line edges normal to DIR, circles in planes normal to DIR, planar faces normal to DIR, cylinders whose
  axis is normal to DIR;
- r d area length x y z OP NUM [+- tol]: "=" within tol, "<=" ">=" with tol slack, "<" ">" strict; x y z are
  centroids (faces), midpoints (edges; closed ones of a mesh: centroids) or positions (vertices); tol defaults to
  tol=, else 1e-6 x model size (exact kernels) or 0.02 mm (meshes, 2 x tess_tol_mm);
- near=(x,y,z): the entity nearest to the point (exact distance to B-rep faces and edges, to mesh triangles);
- max=x|y|z, min=...: entities whose centroid coordinate is within tol of the extreme;
- in=box(x0,y0,z0,x1,y1,z1), in=sphere(x,y,z,r): centroid inside; of=FEATURE: a name operand has that feature;
  tag=TAG: also in the tag's selection; name=PART: assembly parts; layer=LAYER: flat entities;
  convex / concave; nth=k: the k-th entity (0-based) in centroid order (x, then y, then z).
"""

from __future__ import annotations

import difflib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import REF_SYNTAX_FIX, CadError
from cad_for_ai.kernel.names import piece_base

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.core.refs import FilterAst, SelectorAst, TermAst
    from cad_for_ai.kernel.model import Model, Selection

__all__ = ["Selector", "entity_ids", "select"]

_SINGULAR = {"face": "face", "edge": "edge", "vertex": "vertex", "body": "body", "part": "part", "entity": "entity"}
_PLURAL = {
    "faces": "face",
    "edges": "edge",
    "vertices": "vertex",
    "bodies": "body",
    "parts": "part",
    "entities": "entity",
}
_DIRS = {
    "+x": (1.0, 0.0, 0.0),
    "-x": (-1.0, 0.0, 0.0),
    "+y": (0.0, 1.0, 0.0),
    "-y": (0.0, -1.0, 0.0),
    "+z": (0.0, 0.0, 1.0),
    "-z": (0.0, 0.0, -1.0),
    "x": (1.0, 0.0, 0.0),
    "y": (0.0, 1.0, 0.0),
    "z": (0.0, 0.0, 1.0),
}
_MAX_TAG_DEPTH = 8
_MESH_TOL_MM = 0.02


def select(
    model: Model | None,
    sel: SelectorAst | str,
    *,
    qual: str | None = None,
    one: bool | None = None,
    pose: Mapping[str, float | str] | None = None,
    ctx: Ctx | None = None,
) -> Selection:
    """Resolve a selector on `model` (one=True forces a single entity, one=False allows several, None follows the
    selector's kind); `qual` is the assembly part or flat layer; `pose` places assembly parts; `ctx` receives the
    warnings (W_REF_UNSTABLE, W_TAG_LOST).

    With model None only a model-free construct resolves: "xy", "yz", "xz", "plane:z=5" or "point(x,y,z)" give a
    plane or point Selection whose `model` is None (anything else is E_REF_SYNTAX: the selector names no model)."""
    from cad_for_ai.core.refs import SelectorAst, parse_selector

    ast = parse_selector(sel) if isinstance(sel, str) else sel
    if not isinstance(ast, SelectorAst):
        raise CadError("E_PARAM_TYPE", f"not a selector: {type(sel).__name__}", "pass a selector string")
    if model is None:
        return _construct(ast)
    resolver = _Resolver(model, qual=qual, pose=pose, ctx=ctx)
    result = resolver.selector(ast, depth=0)
    return resolver.finish(result, ast, one)


class Selector:
    """select() for many selectors on one model: its entities (and the fits of mesh faces) are worked out once.
    tags: the tags to resolve instead of the model's own; the mapping may grow between calls. pose: of an assembly."""

    def __init__(
        self,
        model: Model,
        *,
        tags: Mapping[str, str] | None = None,
        pose: Mapping[str, float | str] | None = None,
    ) -> None:
        self.model = model
        self.tags = model.tags if tags is None else tags
        self.pose = pose
        self._resolvers: dict[str | None, _Resolver] = {}

    def _resolver(self, qual: str | None) -> _Resolver:
        if qual not in self._resolvers:
            self._resolvers[qual] = _Resolver(self.model, qual=qual, pose=self.pose, ctx=None, tags=self.tags)
        return self._resolvers[qual]

    def __call__(self, sel: SelectorAst, *, qual: str | None = None) -> Selection:
        """Every entity the selector matches (E_REF_NOT_FOUND: none)."""
        resolver = self._resolver(qual)
        return resolver.finish(resolver.selector(sel, depth=0), sel, one=False)

    def centres(self, kind: str, *, qual: str | None = None) -> tuple[Sequence[int], np.ndarray]:
        """(ids, (n, 3) centres) of all entities of a kind (vertices: their positions; bodies: the centres of volume)."""
        return self._resolver(qual).universe.centres(kind)

    def shapes(self, *, qual: str | None = None) -> dict[int, str]:
        """Id -> what draws each entity of a sketch or flat (its type and numbers to 1e-6 mm), as text to compare."""

        def rounded(value: Any) -> Any:
            if isinstance(value, (list, tuple, np.ndarray)):
                return [rounded(v) for v in value]
            return round(float(value), 6) + 0.0 if isinstance(value, (int, float)) else value

        ents = self._resolver(qual).universe.entities("entity")
        drawn = {
            e.id: sorted((k, rounded(v)) for k, v in e.extra["entity"].items() if k not in ("id", "key")) for e in ents
        }
        return {i: json.dumps(d, default=str) for i, d in drawn.items()}


def entity_ids(model: Model) -> dict[str, int]:
    """Name ("e3", in a flat "CUT/e3") -> the id a Selection has for each entity of a sketch or flat."""
    m: Any = model
    if model.kind == "sketch":
        names = [str(e.get("id", "")) for e in m.entities]
        return {n: int(n[1:]) for n in names if n.startswith("e") and n[1:].isdigit()}
    names = [f"{layer}/{e.get('id', '')}" for layer in sorted(m.layers) for e in m.layers[layer]]
    return {n: k for k, n in enumerate(names)}


def _construct(ast: SelectorAst) -> Selection:
    """A model-free plane or point selected without a model (Selection.model is None)."""
    from cad_for_ai.kernel.model import Selection
    from cad_for_ai.kernel.sections import plane_frame

    term = ast.terms[0] if len(ast.terms) == 1 else None
    while term is not None and term.kind == "group" and term.sub is not None and len(term.sub.terms) == 1:
        term = term.sub.terms[0]
    if term is not None and term.kind == "point":
        x, y, z = (float(v) for v in term.value)
        return Selection(model=None, kind="point", ids=(), names=(), geometry=MappingProxyType({"at_mm": (x, y, z)}))  # type: ignore[arg-type]
    if term is not None and term.kind == "plane" and term.sub is None:
        value = term.value
        text = value if isinstance(value, str) else f"plane:{value[0]}={float(value[1])!r}"
        o, x_dir, n = plane_frame(None, text)
        geometry = MappingProxyType({"origin_mm": o, "normal": n, "x_dir": x_dir})
        return Selection(model=None, kind="plane", ids=(), names=(), geometry=geometry)  # type: ignore[arg-type]
    raise CadError(
        "E_REF_SYNTAX",
        f"{ast.text!r} names no model: write <model>::<selector>",
        "prefix the selector with the model, e.g. bracket::faces(type=cyl)",
    )


# --- entities --------------------------------------------------------------------------------------------------------


@dataclass
class _Ent:
    """One selectable entity with the properties the filters read (None when not meaningful)."""

    id: int
    name: str | None
    kind: str
    type: str | None = None
    center: np.ndarray | None = None
    area: float | None = None
    length: float | None = None
    radius: float | None = None
    normal: np.ndarray | None = None
    axis: np.ndarray | None = None
    line_dir: np.ndarray | None = None
    convex: bool | None = None
    closed: bool = False
    features: tuple[str, ...] = ()
    layer: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class _Set:
    kind: str
    ids: list[int]
    geometry: Mapping[str, Any] | None = None  # point / axis / plane terms


def _features(name: str | None) -> tuple[str, ...]:
    if not name:
        return ()
    out = []
    depth = 0
    start = 0
    parts = []
    for i, ch in enumerate(name):
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        elif ch == "^" and depth == 0:
            parts.append(name[start:i])
            start = i + 1
    parts.append(name[start:])
    for p in parts:
        if "." in p:
            out.append(p.split(".", 1)[0])
    return tuple(out)


def _arr(v: Any) -> np.ndarray | None:
    return None if v is None else np.asarray(v, dtype=float)


class _Universe:
    """The entities of one model (or one assembly part, transformed into the assembly frame)."""

    def __init__(self, model: Model, frame: np.ndarray | None = None, layer: str | None = None) -> None:
        self.model = model
        self.frame = frame
        self.layer = layer
        self._cache: dict[str, list[_Ent]] = {}
        self._centres: dict[str, tuple[Sequence[int], np.ndarray]] = {}
        self._ids: dict[str, dict[str, list[int]]] = {}
        self.exact = model.kind in ("brep", "sketch", "flat", "asm")

    # --- per kind ------------------------------------------------------------------------------------------------

    def entities(self, kind: str) -> list[_Ent]:
        got = self._cache.get(kind)
        if got is None:
            builder = getattr(self, f"_{self.model.kind}_{kind}", None)
            got = builder() if builder is not None else []
            if self.frame is not None:
                got = [self._moved(e) for e in got]
            self._cache[kind] = got
        return got

    def centres(self, kind: str) -> tuple[Sequence[int], np.ndarray]:
        """(ids, (n, 3) centres) of the entities of a kind that have one."""
        got = self._centres.get(kind)
        if got is None:
            points = _corner_points(self.model) if kind == "vertex" else None
            if points is not None:  # there can be a million
                if self.frame is not None:
                    points = points @ self.frame[:3, :3].T + self.frame[:3, 3]
                got = range(len(points)), points
            else:
                ents = [e for e in self.entities(kind) if e.center is not None]
                got = [e.id for e in ents], np.array([e.center for e in ents], dtype=float).reshape(-1, 3)
            self._centres[kind] = got
        return got

    def kinds(self) -> tuple[str, ...]:
        return tuple(k for k in ("face", "edge", "vertex", "body", "part", "entity") if self.supports(k))

    def supports(self, kind: str) -> bool:
        return hasattr(self, f"_{self.model.kind}_{kind}")

    def _moved(self, e: _Ent) -> _Ent:
        m = self.frame
        assert m is not None
        rot, t = m[:3, :3], m[:3, 3]

        def p(v: np.ndarray | None) -> np.ndarray | None:
            return None if v is None else rot @ v + t

        def d(v: np.ndarray | None) -> np.ndarray | None:
            return None if v is None else rot @ v

        extra = {**e.extra, "frame": m}
        if extra.get("axis_point") is not None:
            extra["axis_point"] = p(np.asarray(extra["axis_point"], dtype=float))
        return _Ent(
            id=e.id,
            name=e.name,
            kind=e.kind,
            type=e.type,
            center=p(e.center),
            area=e.area,
            length=e.length,
            radius=e.radius,
            normal=d(e.normal),
            axis=d(e.axis),
            line_dir=d(e.line_dir),
            convex=e.convex,
            closed=e.closed,
            features=e.features,
            layer=e.layer,
            extra=extra,
        )

    def size(self) -> float:
        try:
            lo, hi = self.model.bbox()
            return float(math.dist(lo, hi))
        except (CadError, NotImplementedError, ValueError):
            return 0.0

    def default_tol(self) -> float:
        if self.exact:
            return max(1e-6 * self.size(), 1e-9)
        tess = getattr(self.model.provenance, "tess", None) if self.model.provenance is not None else None
        if tess and "tol_mm" in tess:
            return max(_MESH_TOL_MM, 2.0 * float(tess["tol_mm"]))
        return _MESH_TOL_MM

    def ids_of(self, kind: str) -> dict[str, list[int]]:
        """Name -> the ids of a kind with it, a bare face name with all its pieces. A selector can be a sum of a thousand
        names, so that each of them must not go through all entities."""
        got = self._ids.get(kind)
        if got is None:
            got = self._ids[kind] = {}
            if kind == "face" and self.model.kind == "brep":  # its entities take longer: they are measured
                named = self.model.names.items()
            else:
                named = [(e.id, e.name) for e in self.entities(kind) if e.name]
            for i, name in sorted(named):
                for text in {name, piece_base(name)} if kind == "face" else (name,):
                    got.setdefault(text, []).append(i)
        return got

    def names_of(self, kind: str) -> list[str]:
        return [e.name for e in self.entities(kind) if e.name]

    # --- brep ----------------------------------------------------------------------------------------------------

    def _brep_face(self) -> list[_Ent]:
        m: Any = self.model
        out = []
        for i in range(len(m.faces())):
            p = m.face_props(i)
            out.append(
                _Ent(
                    id=i,
                    name=p.name,
                    kind="face",
                    type=p.type,
                    center=_arr(p.centroid_mm),
                    area=p.area_mm2,
                    radius=p.radius_mm,
                    normal=_arr(p.normal),
                    axis=_arr(p.axis),
                    convex=p.convex,
                    features=_features(p.name),
                    extra={"axis_point": _arr(p.axis_point_mm)},
                )
            )
        return out

    def _brep_edge(self) -> list[_Ent]:
        m: Any = self.model
        out = []
        for i in range(len(m.edges())):
            p = m.edge_props(i)
            name = p.name or None
            line_dir = _arr(p.dir) if p.type == "line" else None
            axis = _arr(p.dir) if p.type in ("circle", "ellipse") else None
            extra: dict[str, Any] = {}
            if p.type == "circle":
                extra["circle"] = m._edge_geo(i)
            out.append(
                _Ent(
                    id=i,
                    name=name,
                    kind="edge",
                    type=p.type,
                    center=_arr(p.midpoint_mm),
                    length=p.length_mm,
                    radius=p.radius_mm,
                    axis=axis,
                    line_dir=line_dir,
                    convex=p.convex,
                    closed=m.edge_closed(i),
                    features=_features(name),
                    extra=extra,
                )
            )
        return out

    def _brep_vertex(self) -> list[_Ent]:
        m: Any = self.model
        names = m.vertex_names()
        return [
            _Ent(id=i, name=names[i], kind="vertex", center=np.asarray(m.vertex_point(i)), features=_features(names[i]))
            for i in range(len(m.vertices()))
        ]

    def _brep_body(self) -> list[_Ent]:
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
        from OCP.TopAbs import TopAbs_SHELL, TopAbs_SOLID

        from cad_for_ai.kernel.brep import _imap

        m: Any = self.model
        solid = m.solid()
        smap = _imap(solid, TopAbs_SOLID)
        kind = TopAbs_SOLID
        if smap.Extent() == 0:
            smap = _imap(solid, TopAbs_SHELL)
            kind = TopAbs_SHELL
        out = []
        for i in range(1, smap.Extent() + 1):
            s = smap.FindKey(i)
            props = GProp_GProps()
            if kind == TopAbs_SOLID:
                BRepGProp.VolumeProperties_s(s, props)
            else:
                BRepGProp.SurfaceProperties_s(s, props)
            c = props.CentreOfMass()
            out.append(
                _Ent(id=i - 1, name=None, kind="body", center=np.array([c.X(), c.Y(), c.Z()]), extra={"shape": s})
            )
        return out

    # --- mesh and surface ----------------------------------------------------------------------------------------

    def _mesh_face(self) -> list[_Ent]:
        m: Any = self.model
        out = []
        for label in sorted(m.label_groups()):
            out.append(_LazyFace(m, label))
        return out

    def _mesh_edge(self) -> list[_Ent]:
        m: Any = self.model
        out = []
        for i, (name, poly) in enumerate(sorted(m.edge_names().items())):
            out.append(_polyline_ent(i, name, np.asarray(poly, dtype=float)))
        return out

    def _mesh_vertex(self) -> list[_Ent]:
        verts = self.model.arrays()[0]  # type: ignore[attr-defined]
        return [_Ent(id=i, name=None, kind="vertex", center=v) for i, v in enumerate(np.asarray(verts))]

    def _mesh_body(self) -> list[_Ent]:
        m: Any = self.model
        out = []
        for i, p in enumerate(m.body_manifolds()):  # the model's one body order (voxelize regions use it too)
            mesh = p.to_mesh64()
            v = np.asarray(mesh.vert_properties)[:, :3]
            t = np.asarray(mesh.tri_verts, dtype=np.int64)
            out.append(_Ent(id=i, name=None, kind="body", center=_volume_centroid(v, t), extra={"manifold": p}))
        return out

    def _surface_face(self) -> list[_Ent]:
        m: Any = self.model
        verts, tris, labels = np.asarray(m.verts), np.asarray(m.tris, dtype=np.int64), np.asarray(m.labels)
        out = []
        for label in sorted(set(labels.tolist())):
            t = tris[labels == label]
            a, b, c = verts[t[:, 0]], verts[t[:, 1]], verts[t[:, 2]]
            cr = np.cross(b - a, c - a)
            areas = 0.5 * np.linalg.norm(cr, axis=1)
            total = float(areas.sum())
            cent = ((a + b + c) / 3.0 * areas[:, None]).sum(axis=0) / total if total > 0 else a.mean(axis=0)
            name = m.names.name(int(label))
            out.append(
                _Ent(
                    id=int(label),
                    name=name,
                    kind="face",
                    type="other",
                    center=cent,
                    area=total,
                    features=_features(name),
                    extra={"tris": (a, b, c)},
                )
            )
        return out

    def _surface_vertex(self) -> list[_Ent]:
        verts = np.asarray(self.model.verts)  # type: ignore[attr-defined]
        return [_Ent(id=i, name=None, kind="vertex", center=v) for i, v in enumerate(verts)]

    def _pointcloud_vertex(self) -> list[_Ent]:
        pts = np.asarray(self.model.points)  # type: ignore[attr-defined]
        return [_Ent(id=i, name=None, kind="vertex", center=v) for i, v in enumerate(pts)]

    # --- sketch, flat, asm ---------------------------------------------------------------------------------------

    def _sketch_entity(self) -> list[_Ent]:
        m: Any = self.model
        out = []
        ids = entity_ids(m)
        for ent in m.entities:
            eid = str(ent.get("id", ""))
            if eid not in ids:
                continue
            geo = _entity_geometry(ent)
            center = m.to_model(geo["center"]) if geo["center"] is not None else None
            out.append(
                _Ent(
                    id=ids[eid],
                    name=eid,
                    kind="entity",
                    type=str(ent.get("type")),
                    center=None if center is None else np.asarray(center),
                    length=geo["length"],
                    radius=geo["radius"],
                    area=geo["area"],
                    closed=geo["closed"],
                    extra={"entity": ent},
                )
            )
        return out

    def _flat_entity(self) -> list[_Ent]:
        m: Any = self.model
        out = []
        ids = entity_ids(m)
        for layer in sorted(m.layers):
            for ent in m.layers[layer]:
                eid = str(ent.get("id", ""))
                geo = _entity_geometry(ent)
                c = geo["center"]
                out.append(
                    _Ent(
                        id=ids[f"{layer}/{eid}"],
                        name=f"{layer}/{eid}",
                        kind="entity",
                        type=str(ent.get("type")),
                        center=None if c is None else np.array([c[0], c[1], 0.0]),
                        length=geo["length"],
                        radius=geo["radius"],
                        area=geo["area"],
                        closed=geo["closed"],
                        layer=layer,
                        extra={"entity": ent, "eid": eid},
                    )
                )
        if self.layer is not None:
            out = [e for e in out if e.layer == self.layer]
        return out

    def _asm_part(self) -> list[_Ent]:
        m: Any = self.model
        out = []
        placements = self.model_pose()
        for i, name in enumerate(sorted(m.parts)):
            mat = placements.get(name)
            center = None if mat is None else np.asarray(mat)[:3, 3]
            out.append(_Ent(id=i, name=name, kind="part", center=center, extra={"frame": mat}))
        return out

    def model_pose(self) -> dict[str, np.ndarray]:
        pose = self._cache.get("_pose")  # type: ignore[assignment]
        if pose is None:
            pose = self.model.pose(self._pose_values)  # type: ignore[attr-defined]
            self._cache["_pose"] = pose  # type: ignore[assignment]
        return pose  # type: ignore[return-value]

    _pose_values: Mapping[str, float | str] = MappingProxyType({})


class _LazyFace(_Ent):
    """A mesh label group whose fitted properties are computed on first use."""

    def __init__(self, model: Any, label: int) -> None:
        name = model.names.name(label)
        super().__init__(id=label, name=name, kind="face", features=_features(name))
        self._model = model
        self._done = False

    _LAZY = frozenset({"type", "center", "area", "radius", "normal", "axis", "convex", "extra"})

    def __getattribute__(self, item: str) -> Any:
        if item in _LazyFace._LAZY and not object.__getattribute__(self, "_done"):
            object.__setattr__(self, "_done", True)
            p = object.__getattribute__(self, "_model").face_props(object.__getattribute__(self, "id"))
            object.__setattr__(self, "type", p.type)
            object.__setattr__(self, "center", _arr(p.centroid_mm))
            object.__setattr__(self, "area", p.area_mm2)
            object.__setattr__(self, "radius", p.radius_mm)
            object.__setattr__(self, "normal", _arr(p.normal))
            object.__setattr__(self, "axis", _arr(p.axis))
            object.__setattr__(self, "convex", p.convex)
            extra = object.__getattribute__(self, "extra")
            extra["axis_point"] = _arr(p.axis_point_mm)
        return object.__getattribute__(self, item)


def _volume_centroid(v: np.ndarray, t: np.ndarray) -> np.ndarray:
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    vol = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0
    total = float(vol.sum())
    if abs(total) < 1e-300:
        return v.mean(axis=0)
    return ((a + b + c) / 4.0 * vol[:, None]).sum(axis=0) / total


def _polyline_ent(i: int, name: str, poly: np.ndarray) -> _Ent:
    from cad_for_ai.kernel.mesh import edge_centre

    seg = np.linalg.norm(np.diff(poly, axis=0), axis=1)
    length = float(seg.sum())
    closed = len(poly) > 2 and bool(np.allclose(poly[0], poly[-1]))
    kind, line_dir, axis, radius = "polyline", None, None, None
    if len(poly) >= 2:
        d = poly[-1] - poly[0]
        if not closed and np.linalg.norm(d) > 0:
            u = d / np.linalg.norm(d)
            off = poly - poly[0]
            dev = np.linalg.norm(off - np.outer(off @ u, u), axis=1)
            if float(dev.max()) <= _MESH_TOL_MM:
                kind, line_dir = "line", u
        if kind == "polyline" and len(poly) >= 4:
            fit = _fit_circle3d(poly[:-1] if closed else poly)
            if fit is not None and fit[3] <= _MESH_TOL_MM:
                kind, axis, radius = ("circle" if closed else "arc"), fit[1], fit[2]
    return _Ent(
        id=i,
        name=name,
        kind="edge",
        type=kind,
        center=edge_centre(poly),
        length=length,
        radius=radius,
        axis=axis,
        line_dir=line_dir,
        closed=closed,
        features=_features(name),
        extra={"poly": poly},
    )


def _fit_circle3d(p: np.ndarray) -> tuple[np.ndarray, np.ndarray, float, float] | None:
    """(centre, unit normal, radius, rms) of a least-squares circle through 3D points, or None."""
    c0 = p.mean(axis=0)
    q = p - c0
    try:
        _u, _s, vt = np.linalg.svd(q, full_matrices=False)
    except np.linalg.LinAlgError:
        return None
    n = vt[2]
    ex, ey = vt[0], vt[1]
    x, y = q @ ex, q @ ey
    a = np.column_stack([2 * x, 2 * y, np.ones_like(x)])
    b = x * x + y * y
    try:
        sol, *_ = np.linalg.lstsq(a, b, rcond=None)
    except np.linalg.LinAlgError:
        return None
    cx, cy, k = sol
    r2 = k + cx * cx + cy * cy
    if r2 <= 0:
        return None
    r = math.sqrt(r2)
    radial = np.hypot(x - cx, y - cy) - r
    planar = q @ n
    rms = float(np.sqrt(np.mean(radial**2 + planar**2)))
    return c0 + cx * ex + cy * ey, n * (1 if n[np.argmax(np.abs(n))] > 0 else -1), r, rms


def _entity_geometry(ent: Mapping[str, Any]) -> dict[str, Any]:
    """centre (2D), length, radius, area, closed of a sketch/flat entity dict."""
    t = ent.get("type")
    out: dict[str, Any] = {"center": None, "length": None, "radius": None, "area": None, "closed": False}
    if t == "line":
        p0, p1 = np.asarray(ent["p0"], float), np.asarray(ent["p1"], float)
        out.update(center=(p0 + p1) / 2, length=float(np.linalg.norm(p1 - p0)))
    elif t == "circle":
        r = float(ent["r"])
        out.update(
            center=np.asarray(ent["c"], float), radius=r, length=2 * math.pi * r, area=math.pi * r * r, closed=True
        )
    elif t == "arc":
        r = float(ent["r"])
        sweep = (float(ent["a1_deg"]) - float(ent["a0_deg"])) % 360.0 or 360.0
        out.update(center=np.asarray(ent["c"], float), radius=r, length=math.radians(sweep) * r)
    elif t == "point":
        out.update(center=np.asarray(ent["p"], float), length=0.0)
    elif t in ("polyline", "spline"):
        pts = np.asarray(ent.get("pts", []), float).reshape(-1, 2)
        closed = bool(ent.get("closed", False))
        if len(pts):
            seq = np.vstack([pts, pts[:1]]) if closed else pts
            out.update(
                center=pts.mean(axis=0), length=float(np.linalg.norm(np.diff(seq, axis=0), axis=1).sum()), closed=closed
            )
            if closed and len(pts) >= 3:
                x, y = pts[:, 0], pts[:, 1]
                out["area"] = 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y)))
    elif t == "text":
        out.update(center=np.asarray(ent.get("at", (0, 0)), float))
    elif t == "dim":
        p0, p1 = np.asarray(ent["p0"], float), np.asarray(ent["p1"], float)
        out.update(center=(p0 + p1) / 2, length=float(np.linalg.norm(p1 - p0)))
    return out


# --- resolution ------------------------------------------------------------------------------------------------------


class _Resolver:
    def __init__(
        self,
        model: Model,
        *,
        qual: str | None,
        pose: Mapping[str, float | str] | None,
        ctx: Ctx | None,
        tags: Mapping[str, str] | None = None,
        own_frame: bool = False,
    ) -> None:
        self.root = model
        self.root_tags = model.tags if tags is None else tags
        self.qual = qual
        self.own_frame = own_frame  # read the part of an assembly as it is on its own
        self._others: dict[tuple[str | None, bool], _Resolver] = {}  # see _where_written
        self.ctx = ctx
        self._names: dict[str, dict[int, str | None]] = {}
        self.pose = dict(pose or {})
        self.frame: np.ndarray | None = None
        if model.kind == "asm" and qual is not None:
            part_model = model.part_model(qual)  # type: ignore[attr-defined]
            self.frame = None if own_frame else self.place(qual)
            self.model = part_model
            self.universe = _Universe(part_model, frame=self.frame)
        elif model.kind == "flat":
            if qual is not None and qual not in model.layers:  # type: ignore[attr-defined]
                layers = sorted(model.layers)  # type: ignore[attr-defined]
                raise CadError(
                    "E_REF_NOT_FOUND",
                    f"no layer {qual!r}",
                    "use one of the layers listed in allowed",
                    allowed=layers,
                    did_you_mean=difflib.get_close_matches(qual, layers, n=3, cutoff=0.6),
                )
            self.model = model
            self.universe = _Universe(model, layer=qual)
        else:
            if qual is not None:
                raise CadError(
                    "E_REF_SYNTAX",
                    f"a {model.kind} model has no parts or layers (qualifier {qual!r})",
                    "drop the '<part>/' prefix",
                )
            self.model = model
            self.universe = _Universe(model)
        if model.kind == "asm":
            self.universe._pose_values = self.pose

    def place(self, part: str) -> np.ndarray:
        """Where a part of the assembly stands: its 4x4 matrix at the pose."""
        return np.asarray(self.root.pose(self.pose)[part], dtype=float)  # type: ignore[attr-defined]

    # --- selectors -------------------------------------------------------------------------------------------------

    def selector(self, ast: SelectorAst, depth: int) -> _Set:
        result = self.term(ast.terms[0], depth)
        for op, term in zip(ast.ops, ast.terms[1:]):
            other = self.term(term, depth)
            if result.geometry is not None or other.geometry is not None:
                raise CadError(
                    "E_REF_SYNTAX",
                    "point, axis and plane terms cannot be combined with '+' or '-'",
                    "select them alone",
                )
            if other.kind != result.kind:
                if not result.ids and op == "+":
                    result = other
                    continue
                if not other.ids:
                    continue
                raise CadError(
                    "E_PARAM_TYPE",
                    f"cannot combine {result.kind}s and {other.kind}s in {ast.text!r}",
                    "combine entities of one kind",
                )
            if op == "+":
                seen = set(result.ids)
                result = _Set(result.kind, result.ids + [i for i in other.ids if i not in seen])
            else:
                drop = set(other.ids)
                result = _Set(result.kind, [i for i in result.ids if i not in drop])
        return result

    def term(self, t: TermAst, depth: int) -> _Set:
        kind = t.kind
        if kind == "group":
            return self.selector(t.sub, depth)  # type: ignore[arg-type]
        if kind == "all":
            return self.all()
        if kind == "eref":
            return self.eref(t)
        if kind == "entity_id":
            if self.model.kind in ("sketch", "flat"):
                return self.entity_id(str(t.value))
            return self.tag(str(t.value), depth)
        if kind == "tag":
            return self.tag(str(t.value), depth)
        if kind == "kind":
            return self.kind_term(t, depth)
        if kind == "raw":
            return self.raw(t)
        if kind == "point":
            x, y, z = (float(v) for v in t.value)
            return _Set("point", [], {"at_mm": (x, y, z)})
        if kind == "axis":
            return self.axis(t, depth)
        if kind == "plane":
            return self.plane(t, depth)
        raise CadError("E_REF_SYNTAX", f"unknown selector term {kind!r}", REF_SYNTAX_FIX)

    def all(self) -> _Set:
        m = self.model
        if self.root.kind == "asm":
            if self.qual is None:
                return _Set("part", [e.id for e in self.universe.entities("part")])
            ids = [i for i, n in enumerate(sorted(self.root.parts)) if n == self.qual]  # type: ignore[attr-defined]
            return _Set("part", ids)
        if m.kind in ("sketch", "flat"):
            return _Set("entity", [e.id for e in self.universe.entities("entity")])
        if m.kind == "pointcloud":
            return _Set("vertex", [e.id for e in self.universe.entities("vertex")])
        if self.universe.supports("body"):
            return _Set("body", [e.id for e in self.universe.entities("body")])
        return _Set("body", [0])

    def eref(self, t: TermAst) -> _Set:
        operands = list(t.value)
        n = len(operands) + (1 if t.free else 0)
        if self.model.kind in ("sketch", "flat", "pointcloud", "toolpath", "asm"):
            raise CadError(
                "E_REF_NOT_FOUND",
                f"a {self.model.kind} model has no named faces ({'^'.join(operands)})",
                "select entities by id or kind" if self.model.kind in ("sketch", "flat") else "use all",
            )
        if n == 1:
            name = operands[0]
            ids = list(self.universe.ids_of("face").get(name, ()))
            if not ids:
                edges = self.stored_edges(name, t.k)
                if edges:  # a free edge's own name (2.6: base.edge[e1], fl.edge[tip]), as edge names list it
                    return _Set("edge", edges)
                raise self.not_found("face", name)
            return _Set("face", ids)
        kind = "edge" if n == 2 else "vertex"
        if not self.universe.supports(kind):
            raise CadError("E_REF_NOT_FOUND", f"a {self.model.kind} model has no named {kind}s", "select faces")
        from cad_for_ai.kernel.names import edge_name

        text = edge_name(operands, free=t.free, k=t.k)
        exact = self.universe.ids_of(kind).get(text)
        if exact:
            return _Set(kind, list(exact))
        ents = self.universe.entities(kind)
        loose = [e.id for e in ents if e.name and _eref_match(e.name, operands, t.free, t.k)]
        if loose:
            return _Set(kind, loose)
        raise self.not_found(kind, text)

    def stored_edges(self, name: str, k: int | None) -> list[int]:
        """Edges whose own stored name (one operand, no "^": the free edges of sheet models) is `name`: the exact
        name first, else every piece (~k) and copy (~~k) of it, or copy k when given."""
        if not self.universe.supports("edge"):
            return []
        ents = [e for e in self.universe.entities("edge") if e.name and "^" not in e.name]
        if k is None:
            exact = [e.id for e in ents if e.name == name]
            if exact:
                return exact
        return [e.id for e in ents if _eref_match(e.name or "", [name], False, k)]

    def entity_id(self, eid: str) -> _Set:
        ents = self.universe.entities("entity")
        if self.model.kind == "sketch":
            ids = [e.id for e in ents if e.name == eid]
        else:
            ids = [e.id for e in ents if e.extra.get("eid") == eid]
            if len(ids) > 1:
                rows = [{"ref": e.name} for e in ents if e.id in ids][:5]
                raise CadError(
                    "E_REF_AMBIGUOUS",
                    f"{eid} exists on {len(ids)} layers",
                    "qualify it with its layer, e.g. CUT/" + eid,
                    candidates=rows,
                )
        if not ids:
            raise self.not_found("entity", eid)
        return _Set("entity", ids)

    def tag(self, name: str, depth: int) -> _Set:
        inside = self.root.kind == "asm" and self.qual is not None
        tags = self.model.tags if inside else self.root_tags
        stored = tags.get(name)
        own = inside and stored is not None  # a tag of the part itself
        if stored is None and inside:
            stored = self.root_tags.get(name)
        if stored is None:
            from cad_for_ai.kernel.model import brief_allowed

            known = sorted(tags)
            names = self.universe.names_of("face") if self.universe.supports("face") else []
            close = difflib.get_close_matches(name, [*known, *names], n=3, cutoff=0.6)
            allowed = brief_allowed(known, close) or None
            raise CadError(
                "E_REF_NOT_FOUND",
                f"no tag or name {name!r} on this {self.model.kind} model",
                "use a tag listed in allowed, or a name such as feature.role"
                if allowed
                else "use a tag or a name such as feature.role (model.faces lists the names)",
                allowed=allowed,
                did_you_mean=close,
            )
        if depth >= _MAX_TAG_DEPTH:
            raise CadError("E_REF_SYNTAX", f"tag {name!r} refers to itself", "re-create the tag with model.tag")
        if stored.startswith("fp:"):
            got = self.fingerprint_tag(name, stored[3:])
        else:
            from cad_for_ai.core.refs import parse_entity_ref

            ref = parse_entity_ref(stored)
            there = self._where_written(ref.qual, own)
            got = self._brought_here(there.selector(ref.selector, depth + 1), there)
        if not got.ids and got.geometry is None:
            self.warn("W_TAG_LOST", f"tag {name!r} resolves to nothing on this version", tag=name)
        return got

    def _where_written(self, qual: str | None, own: bool) -> _Resolver:
        """What reads the text of a tag: a direction or a place in it is meant as the part itself stands (own: a tag of
        the part), or as the assembly stands at its home pose."""
        qual = self.qual if qual is None else qual
        posed = bool(self.pose) and self.root.kind == "asm" and not own
        if qual == self.qual and own == self.own_frame and not posed:
            return self
        if (qual, own) not in self._others:
            self._others[qual, own] = _Resolver(
                self.root, qual=qual, pose=None, ctx=self.ctx, tags=self.root_tags, own_frame=own
            )
        return self._others[qual, own]

    def _brought_here(self, got: _Set, there: _Resolver) -> _Set:
        """What `there` has read of a part: a point, an axis or a plane goes where the part stands for this resolver."""
        from cad_for_ai.kernel.sections import face_frame

        same = there.own_frame == self.own_frame and not self.pose
        if got.geometry is None or there.qual is None or same or self.root.kind != "asm":
            return got
        move = np.eye(4) if self.own_frame else self.place(there.qual)
        if there.frame is not None:
            move = move @ np.linalg.inv(there.frame)
        now = {
            key: _vec3(move[:3, :3] @ value + move[:3, 3]) if key.endswith("_mm") else _unit3(move[:3, :3] @ value)
            for key, value in got.geometry.items()
        }
        if got.kind == "plane":
            now = dict(zip(("origin_mm", "x_dir", "normal"), face_frame(now["origin_mm"], now["normal"])))
        return _Set(got.kind, [], now)

    def fingerprint_tag(self, name: str, payload: str) -> _Set:
        """A fingerprint tag ("fp:" + {"faces": [{"name", "fp"}]}, kernel.carry.fingerprint_tag): a stored face name
        that still exists selects its faces; the others are re-matched by fingerprint (confidence >= 0.9) with
        W_REF_UNSTABLE."""
        from cad_for_ai.kernel.names import Fingerprint, rematch

        try:
            data = json.loads(payload)
            rows = data.get("faces", ()) if isinstance(data, dict) else data
            stored = [(r.get("name"), Fingerprint.from_dict(r.get("fp", r))) for r in rows]
        except (json.JSONDecodeError, KeyError, TypeError, AttributeError) as exc:
            raise CadError("E_REF_SYNTAX", f"tag {name!r} holds a bad fingerprint", "re-create it") from exc
        ids: set[int] = set()
        old = []
        for k, (face_name, fp) in enumerate(stored):
            hits = self.universe.ids_of("face").get(face_name or "", ())
            if hits:
                ids.update(hits)
            else:
                old.append((f"t.f{k}", fp))
        if old:
            faces = self.universe.entities("face")
            new = [(e.id, self.model.face_props(e.id).fingerprint()) for e in faces]  # type: ignore[attr-defined]
            matched = rematch(old, new, size_mm=self.universe.size() or 1.0)
            ids.update(i for got, _c in matched.values() for i in got)
            self.warn("W_REF_UNSTABLE", f"tag {name!r} resolved by fingerprint", tag=name)
        return _Set("face", sorted(ids))

    def raw(self, t: TermAst) -> _Set:
        skind, index, digest = t.value
        current = self.model.version_hash()
        if not current.startswith(str(digest)):
            raise CadError(
                "E_REF_STALE",
                f"{skind}:{index}@{digest} names another version (this one is {current[:8]})",
                "use a stable name or tag instead of a raw index",
            )
        ents = self.universe.entities(str(skind))
        ids = [e.id for e in ents if e.id == int(index)]
        if not ids:
            raise CadError(
                "E_REF_NOT_FOUND",
                f"{skind} {index} does not exist ({len(ents)} {skind}s)",
                "use model.faces / model.edges for valid ids",
            )
        self.warn("W_REF_UNSTABLE", f"{skind}:{index} is a raw index, valid for this version only")
        return _Set(str(skind), ids)

    def axis(self, t: TermAst, depth: int) -> _Set:
        inner = self.selector(t.sub, depth)  # type: ignore[arg-type]
        if inner.geometry is not None or len(inner.ids) != 1:
            raise CadError(
                "E_REF_AMBIGUOUS" if len(inner.ids) > 1 else "E_REF_NOT_FOUND",
                "axis(...) needs exactly one cylinder, cone, torus, circle or line",
                "narrow the selector inside axis(...)",
            )
        e = self.ent(inner.kind, inner.ids[0])
        if inner.kind == "face" and e.axis is not None:
            point = e.extra.get("axis_point")  # on the axis (a fillet's centroid is not)
            if point is None:
                point = e.center
            return _Set("axis", [], {"point_mm": _vec3(point), "dir": _unit3(e.axis)})
        if inner.kind == "edge" and e.type in ("circle", "arc") and e.axis is not None:
            centre = self.circle_centre(e)
            return _Set("axis", [], {"point_mm": _vec3(centre), "dir": _unit3(e.axis)})
        if inner.kind == "edge" and e.line_dir is not None:
            return _Set("axis", [], {"point_mm": _vec3(e.center), "dir": _unit3(e.line_dir)})
        raise CadError("E_PARAM_TYPE", f"{e.name or inner.kind} has no axis", "pass a cylinder, circle or line")

    def circle_centre(self, e: _Ent) -> np.ndarray:
        geo = e.extra.get("circle")
        if geo is not None:
            from OCP.BRepAdaptor import BRepAdaptor_Curve

            from cad_for_ai.kernel.brep import _vec

            edge = self.model.edges()[e.id]  # type: ignore[attr-defined]
            c = _vec(BRepAdaptor_Curve(edge).Circle().Location())
            frame = e.extra.get("frame")
            return c if frame is None else frame[:3, :3] @ c + frame[:3, 3]
        poly = e.extra.get("poly")
        if poly is not None:
            fit = _fit_circle3d(np.asarray(poly)[:-1] if e.closed else np.asarray(poly))
            if fit is not None:
                return fit[0]
        return np.asarray(e.center)

    def plane(self, t: TermAst, depth: int) -> _Set:
        from cad_for_ai.kernel.sections import face_frame, plane_frame

        if t.sub is None:
            value = t.value
            text = value if isinstance(value, str) else f"plane:{value[0]}={float(value[1])!r}"
            o, x, n = plane_frame(None, text)
            return _Set("plane", [], {"origin_mm": o, "normal": n, "x_dir": x})
        inner = self.selector(t.sub, depth)
        if inner.kind != "face" or len(inner.ids) != 1:
            raise CadError(
                "E_REF_AMBIGUOUS" if len(inner.ids) > 1 else "E_PARAM_TYPE",
                "plane(...) needs exactly one planar face",
                "narrow the selector inside plane(...)",
            )
        e = self.ent("face", inner.ids[0])
        if e.type != "plane" or e.normal is None:
            raise CadError("E_PARAM_TYPE", f"{e.name or 'the face'} is not planar", "pass a planar face")
        o, x, n = face_frame(e.center, e.normal)  # type: ignore[arg-type]
        return _Set("plane", [], {"origin_mm": o, "normal": n, "x_dir": x})

    def ent(self, kind: str, i: int) -> _Ent:
        for e in self.universe.entities(kind):
            if e.id == i:
                return e
        raise CadError("E_REF_NOT_FOUND", f"{kind} {i} does not exist", "list entities with model.faces")

    # --- kind terms and filters -------------------------------------------------------------------------------------

    def kind_term(self, t: TermAst, depth: int) -> _Set:
        word = str(t.value)
        kind = _SINGULAR.get(word) or _PLURAL[word]
        if kind == "part" and self.root.kind != "asm":
            raise CadError("E_REF_NOT_FOUND", "only assemblies have parts", "use bodies(...) or all")
        if kind == "entity" and self.model.kind not in ("sketch", "flat"):
            raise CadError("E_REF_NOT_FOUND", "only sketches and flats have entities", "use faces(...) or edges(...)")
        if kind == "part":
            universe = _Universe(self.root)
            universe._pose_values = self.pose
            ents = universe.entities("part")
        else:
            if not self.universe.supports(kind):
                raise CadError(
                    "E_REF_NOT_FOUND",
                    f"a {self.model.kind} model has no {kind} entities",
                    f"use one of: {', '.join(self.universe.kinds()) or 'all'}",
                )
            ents = list(self.universe.entities(kind))
        filters = list(t.filters)
        tol = next((float(f.value) for f in filters if f.name == "tol"), None)
        tol = self.universe.default_tol() if tol is None else tol
        late = ("max", "min", "near", "nth")
        for f in filters:
            if f.name in late or f.name in ("tol", "all"):
                continue
            ents = [e for e in ents if self.keep(e, f, tol, depth, kind)]
        for name in late:
            for f in filters:
                if f.name == name:
                    ents = self.late(ents, f, tol, kind)
        return _Set(kind, [e.id for e in ents])

    def keep(self, e: _Ent, f: FilterAst, tol: float, depth: int, kind: str) -> bool:
        name = f.name
        if name == "type":
            types = tuple(f.value)
            if e.type is None:
                return False
            if kind == "edge" and e.type in ("circle", "arc"):
                # one meaning on every kernel (B-rep and mesh edges): circle = any circular edge, closed or not (the
                # EdgeProps type); arc = a circular edge that is not closed
                return "circle" in types or ("arc" in types and not e.closed)
            return e.type in types
        if name in ("normal", "axis", "parallel", "perp"):
            return _direction_ok(e, name, _direction(f.value), f.tol if f.tol is not None else 1.0, kind)
        if name in ("r", "d", "area", "length", "x", "y", "z"):
            value = _numeric(e, name)
            if value is None:
                return False
            return _compare(value, str(f.op), float(f.value), tol if f.tol is None else float(f.tol))
        if name == "in":
            shape, nums = f.value
            if e.center is None:
                return False
            c = e.center
            if shape == "box":
                lo = np.minimum(nums[:3], nums[3:]) - tol
                hi = np.maximum(nums[:3], nums[3:]) + tol
                return bool(np.all(c >= lo) and np.all(c <= hi))
            return float(np.linalg.norm(c - np.asarray(nums[:3]))) <= float(nums[3]) + tol
        if name == "of":
            return str(f.value) in e.features
        if name == "tag":
            other = self.tag(str(f.value), depth + 1)
            return other.kind == kind and e.id in other.ids
        if name == "name":
            return e.name == str(f.value)
        if name == "layer":
            return e.layer == str(f.value)
        if name == "convex":
            return e.convex is True
        if name == "concave":
            return e.convex is False
        raise CadError("E_REF_SYNTAX", f"unknown filter {name!r}", REF_SYNTAX_FIX)

    def late(self, ents: list[_Ent], f: FilterAst, tol: float, kind: str) -> list[_Ent]:
        if not ents:
            return ents
        if f.name in ("max", "min"):
            axis = "xyz".index(str(f.value))
            vals = [(e, float(e.center[axis])) for e in ents if e.center is not None]
            if not vals:
                return []
            ext = max(v for _e, v in vals) if f.name == "max" else min(v for _e, v in vals)
            return [e for e, v in vals if abs(v - ext) <= tol]
        if f.name == "near":
            p = np.asarray(f.value, dtype=float)
            if kind == "vertex":  # a mesh can have a million, and a selector can name hundreds of them
                points = self.universe.centres(kind)[1]
                if len(ents) < len(points):  # another filter came first
                    points = np.array([e.center for e in ents])
                dists = np.linalg.norm(points - p, axis=1)
            else:
                dists = np.array([self.distance(e, p, kind) for e in ents])
            return [ents[k] for k in np.flatnonzero(dists <= dists.min() + tol)]
        if f.name == "nth":
            k = int(f.value)
            ordered = sorted(ents, key=lambda e: (_center_key(e), e.id))
            if not 0 <= k < len(ordered):
                raise CadError(
                    "E_REF_NOT_FOUND",
                    f"nth={k} but only {len(ordered)} entities match",
                    f"use nth from 0 to {len(ordered) - 1}",
                )
            return [ordered[k]]
        return ents

    def distance(self, e: _Ent, p: np.ndarray, kind: str) -> float:
        frame = e.extra.get("frame")
        q = p if frame is None else np.linalg.solve(frame[:3, :3], p - frame[:3, 3])
        model: Any = self.model
        try:
            if model.kind == "brep" and kind in ("face", "edge", "body"):
                shape = (
                    model.faces()[e.id]
                    if kind == "face"
                    else model.edges()[e.id]
                    if kind == "edge"
                    else e.extra.get("shape")
                )
                if shape is not None:
                    return _brep_distance(shape, q)
            if model.kind == "mesh" and kind == "face":
                from cad_for_ai.kernel.convert import _point_triangle_distance

                verts, tris, _labels = model.arrays()
                t = tris[model.label_groups()[e.id]]
                return float(_point_triangle_distance(q, verts[t[:, 0]], verts[t[:, 1]], verts[t[:, 2]]).min())
            if model.kind == "surface" and kind == "face" and "tris" in e.extra:
                from cad_for_ai.kernel.convert import _point_triangle_distance

                a, b, c = e.extra["tris"]
                return float(_point_triangle_distance(q, a, b, c).min())
            poly = e.extra.get("poly")
            if poly is not None:
                return _polyline_distance(np.asarray(poly), q)
        except (CadError, IndexError, KeyError, ValueError):
            pass
        return float(np.linalg.norm(np.asarray(e.center) - p)) if e.center is not None else math.inf

    # --- results ---------------------------------------------------------------------------------------------------

    def finish(self, result: _Set, ast: SelectorAst, one: bool | None) -> Selection:
        from cad_for_ai.kernel.model import Selection

        if result.geometry is not None:
            return Selection(
                model=self.model,
                kind=result.kind,  # type: ignore[arg-type]
                ids=(),
                names=(),
                qual=self.qual,
                frame=self.frame,
                geometry=MappingProxyType(dict(result.geometry)),
            )
        ids = tuple(result.ids)
        names = tuple(self.name_of(result.kind, i) for i in ids)
        model = self.root if result.kind == "part" else self.model
        sel = Selection(
            model=model,
            kind=result.kind,  # type: ignore[arg-type]
            ids=ids,
            names=names,
            qual=self.qual,
            frame=self.frame,
        )
        singular = one if one is not None else _is_singular(ast)
        if not ids:
            raise self.not_found(result.kind, ast.text)
        if singular:
            return sel.one()
        return sel

    def name_of(self, kind: str, i: int) -> str:
        """The entity's name, or for an unnamed one its raw ref "<kind>:<i>@<hash8>" (pasteable, 4.9 Output)."""
        from cad_for_ai.kernel.model import raw_ref

        table = self._names.get(kind)
        if table is None:
            ents = self.universe.entities(kind) if kind != "part" else _Universe(self.root).entities("part")
            table = {e.id: e.name for e in ents}
            self._names[kind] = table
        return table.get(i) or raw_ref(self.root if kind == "part" else self.model, kind, i)

    def not_found(self, kind: str, text: str) -> CadError:
        names: list[str] = []
        if kind != "part" and self.universe.supports(kind):
            names = self.universe.names_of(kind)
        elif kind == "part" and self.root.kind == "asm":
            names = sorted(self.root.parts)  # type: ignore[attr-defined]
        near = difflib.get_close_matches(text, names, n=5, cutoff=0.5)
        return CadError(
            "E_REF_NOT_FOUND",
            f"no {kind} matches {text!r} on this {self.model.kind} model",
            "use a near miss listed, or list names with model.faces / model.edges",
            did_you_mean=near,
        )

    def warn(self, code: str, msg: str, **data: Any) -> None:
        from cad_for_ai.kernel.guards import warn

        warn(code, msg, ctx=self.ctx, **data)


def entity_at(model: Model, kind: str, index: int) -> np.ndarray | None:
    """The position of a vertex, or the volume centroid of a body, in the model's frame (candidate rows); None when
    the model kind has no such entity."""
    universe = _Universe(model)
    if kind == "body":
        for e in universe.entities("body") if universe.supports("body") else []:
            if e.id == index:
                return None if e.center is None else np.asarray(e.center, dtype=float)
        return None
    if kind != "vertex":
        return None
    m: Any = model
    if model.kind == "brep":
        return np.asarray(m.vertex_point(index), dtype=float)
    points = _corner_points(model)
    return points[index] if points is not None and 0 <= index < len(points) else None


def _corner_points(model: Any) -> np.ndarray | None:
    """The (n, 3) vertices of a model that keeps them in one array; None for the other kinds."""
    if model.kind == "mesh":
        return np.asarray(model.arrays()[0], dtype=float)
    if model.kind in ("surface", "pointcloud"):
        return np.asarray(model.verts if model.kind == "surface" else model.points, dtype=float)
    return None


def _is_singular(ast: SelectorAst) -> bool:
    if len(ast.terms) != 1:
        return False
    t = ast.terms[0]
    if t.kind == "group" and t.sub is not None:
        return _is_singular(t.sub)
    return t.kind == "kind" and str(t.value) in _SINGULAR


def _name_match(have: str | None, want: str) -> bool:
    if have is None:
        return False
    if have == want:
        return True
    prefix = want + "~"
    return have.startswith(prefix) and have[len(prefix) :].isdigit()


def _split_eref(name: str) -> tuple[list[str], bool, int | None]:
    k = None
    if "~~" in name and name.rsplit("~~", 1)[1].isdigit():
        name, ks = name.rsplit("~~", 1)
        k = int(ks)
    parts, depth, start = [], 0, 0
    for i, ch in enumerate(name):
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        elif ch == "^" and depth == 0:
            parts.append(name[start:i])
            start = i + 1
    parts.append(name[start:])
    free = bool(parts) and parts[-1] == "free"
    if free:
        parts = parts[:-1]
    return parts, free, k


def _eref_match(have: str, operands: Sequence[str], free: bool, k: int | None) -> bool:
    """An edge or vertex name matches bare operands: operands without ~k match every piece, no ~~k every copy."""
    parts, hfree, hk = _split_eref(have)
    if hfree != free or len(parts) != len(operands):
        return False
    if k is not None and hk != k:
        return False
    used = [False] * len(parts)
    for op in operands:
        hit = False
        for j, p in enumerate(parts):
            if not used[j] and _name_match(p, op):
                used[j] = hit = True
                break
        if not hit:
            return False
    return True


def _direction(value: Any) -> np.ndarray:
    v = np.asarray(_DIRS[value] if isinstance(value, str) else value, dtype=float)
    return v / np.linalg.norm(v)


def _direction_ok(e: _Ent, name: str, d: np.ndarray, tol_deg: float, kind: str) -> bool:
    cos_tol = math.cos(math.radians(tol_deg))
    sin_tol = math.sin(math.radians(tol_deg))

    def parallel(v: np.ndarray | None) -> bool:
        return v is not None and abs(float(np.dot(v, d))) / max(np.linalg.norm(v), 1e-300) >= cos_tol

    def perpendicular(v: np.ndarray | None) -> bool:
        return v is not None and abs(float(np.dot(v, d))) / max(np.linalg.norm(v), 1e-300) <= sin_tol

    if name == "normal":
        return e.type == "plane" and e.normal is not None and float(np.dot(e.normal, d)) >= cos_tol
    if name == "axis":
        return parallel(e.axis)
    if name == "parallel":
        if kind == "edge" or kind == "entity":
            return parallel(e.line_dir)
        if e.type == "plane":
            return perpendicular(e.normal)
        return parallel(e.axis) if e.type in ("cyl", "cone") else False
    if name == "perp":
        if kind == "edge" or kind == "entity":
            if e.line_dir is not None:
                return perpendicular(e.line_dir)
            return parallel(e.axis)
        if e.type == "plane":
            return parallel(e.normal)
        return perpendicular(e.axis) if e.type in ("cyl", "cone") else False
    return False


def _numeric(e: _Ent, name: str) -> float | None:
    if name == "r":
        return e.radius
    if name == "d":
        return None if e.radius is None else 2.0 * e.radius
    if name == "area":
        return e.area
    if name == "length":
        return e.length
    if e.center is None:
        return None
    return float(e.center["xyz".index(name)])


def _compare(value: float, op: str, limit: float, tol: float) -> bool:
    if op == "=":
        return abs(value - limit) <= tol
    if op == "<":
        return value < limit
    if op == ">":
        return value > limit
    if op == "<=":
        return value <= limit + tol
    if op == ">=":
        return value >= limit - tol
    raise CadError("E_REF_SYNTAX", f"unknown comparison {op!r}", "use = < > <= >=")


def _center_key(e: _Ent) -> tuple[float, float, float]:
    if e.center is None:
        return (math.inf, math.inf, math.inf)
    x, y, z = (round(float(c), 6) + 0.0 for c in e.center)
    return (x, y, z)


def _vec3(v: Any) -> tuple[float, float, float]:
    a, b, c = (float(x) + 0.0 for x in np.asarray(v, dtype=float))
    return (a, b, c)


def _unit3(v: Any) -> tuple[float, float, float]:
    """A unit direction with fit noise (components below 1e-12) written as 0."""
    u = np.asarray(v, dtype=float)
    u = u / np.linalg.norm(u)
    a, b, c = (0.0 if abs(float(x)) < 1e-12 else float(x) + 0.0 for x in u)
    return (a, b, c)


def _brep_distance(shape: Any, p: np.ndarray) -> float:
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt

    v = BRepBuilderAPI_MakeVertex(gp_Pnt(float(p[0]), float(p[1]), float(p[2]))).Vertex()
    dist = BRepExtrema_DistShapeShape(v, shape)
    if not dist.IsDone():
        raise CadError("E_GEOM_OP_FAILED", "distance query failed", "use another filter")
    return float(dist.Value())


def segments(poly: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The starts and the steps of the segments of a polyline (k, 3); a single point is a segment without length."""
    return (poly[:-1], np.diff(poly, axis=0)) if len(poly) > 1 else (poly, np.zeros_like(poly))


def nearest_on_segments(a: np.ndarray, ab: np.ndarray, points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For each of the points (n, 3) the nearest point of each segment from a to a + ab (n, k, 3), and how far away it
    is (n, k)."""
    long = np.einsum("ij,ij->i", ab, ab)
    off = points[:, None] - a
    t = np.clip(np.einsum("nij,ij->ni", off, ab) / np.where(long > 0, long, 1.0), 0.0, 1.0)
    at = a + ab * t[..., None]
    return at, np.linalg.norm(at - points[:, None], axis=2)


def _polyline_distance(poly: np.ndarray, p: np.ndarray) -> float:
    return float(nearest_on_segments(*segments(poly), np.asarray(p, dtype=float)[None])[1].min())
