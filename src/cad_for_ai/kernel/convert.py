"""Conversions between model kinds (sections 2.4 and 4.10.6); explicit and tested, never mesh -> B-rep implicitly.

brep -> mesh: BRepMesh_IncrementalMesh on a copy of the shape, each triangle labelled with its B-rep face name;
chord tolerance = max(tess_tol_mm, 1e-5 x bbox diagonal), doubled until the estimated triangle count is <= max_tris
(coarsening warns W_LOW_RESOLUTION; when doubling the chord tolerance no longer lowers the count because the angular
deflection limits it, the angle is doubled too, up to 45 deg). mesh -> brep: faceted (one planar face per triangle,
sewn by construction with BRepBuilderAPI_MakeShapeOnMesh, then ShapeUpgrade_UnifySameDomain keeping the edges
between labels) or primitives; result meta.faceted = true. primitives builds the planes of the mesh (coplanar facets
merged into exact planar faces, the faceted rest kept); curved primitive regions (a cylinder, cone or sphere found by
MeshModel.face_props on the regions kernel.segment grows) raise E_NOT_IMPLEMENTED at once with retry method=faceted,
since build123d's detect_primitives patches did not close against faceted neighbours (and took minutes on a
sphere). Units never change. Conversions keep tags, intents and meta; provenance.tess records the tolerances used.
"""

from __future__ import annotations

import dataclasses
import math
import weakref
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.trace import note, rows

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.model import Model

__all__ = ["chord_tolerance", "deviation_report", "exact_source", "to_brep", "to_mesh"]

MAX_FACETED_TRIS = 500_000  # faceted B-reps hold one OCCT face per triangle (about 1 KB each)
_MAX_ANGLE_DEG = 45.0


def chord_tolerance(model: Model, tol_mm: float) -> float:
    """The scaled chord tolerance of section 2.4: max(tol_mm, 1e-5 x bbox diagonal)."""
    lo, hi = model.bbox()
    return max(float(tol_mm), 1e-5 * math.dist(lo, hi))


def to_mesh(
    model: Model, *, tol_mm: float, angle_deg: float, max_tris: int = 5_000_000, ctx: Ctx | None = None
) -> MeshModel:
    """brep -> labelled mesh (chord tolerance scaled per 2.4, coarsened under max_tris with W_LOW_RESOLUTION);
    mesh -> itself; surface -> SurfaceModel.to_mesh()."""
    kind = model.kind
    if kind == "mesh":
        return model  # type: ignore[return-value]
    if kind == "surface":
        return model.to_mesh(ctx=ctx)  # type: ignore[attr-defined,no-any-return]
    if kind != "brep":
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"a {kind} model has no mesh conversion",
            "extrude or revolve 2D models with mesh.extrude / mesh.revolve; convert assembly parts one by one",
        )
    if not (math.isfinite(tol_mm) and tol_mm > 0):
        raise CadError("E_PARAM_RANGE", f"tol_mm must be > 0, not {tol_mm!r}", "pass tol_mm > 0", param="tol_mm")
    if int(max_tris) < 12:
        raise CadError("E_PARAM_RANGE", "max_tris must be >= 12", "raise max_tris", param="max_tris")
    brep: BrepModel = model  # type: ignore[assignment]
    base_tol = chord_tolerance(brep, tol_mm)
    tol, angle, meshed = _choose_resolution(brep.solid(), base_tol, float(angle_deg), int(max_tris))
    mesh = brep._tessellate(tol, angle, meshed)
    coarsened = tol > base_tol * (1 + 1e-12) or angle > float(angle_deg) * (1 + 1e-12)
    tess = dict(mesh.provenance.tess or {}) if mesh.provenance is not None else {}
    if coarsened:
        tess["requested_tol_mm"] = float(base_tol)
        tess["requested_angle_deg"] = float(angle_deg)
        mesh = mesh.evolve(provenance=dataclasses.replace(mesh.provenance, tess=MappingProxyType(tess)))  # type: ignore[assignment,arg-type]
        from cad_for_ai.kernel.guards import warn

        warn(
            "W_LOW_RESOLUTION",
            f"tessellated at {tol:.4g} mm / {angle:g} deg instead of {base_tol:.4g} mm to stay under "
            f"{int(max_tris)} triangles",
            ctx=ctx,
            tol_mm=tol,
            angle_deg=angle,
        )
    mesh._cache["exact"] = weakref.ref(brep)
    return mesh


def exact_source(model: Model) -> Model | None:
    """The exact solid that to_mesh made this mesh from, while it is in memory: the two are one part, but the solid
    counts its faces from 0 and the mesh has labels from 1. None for every other model, also for a mesh that was moved
    or cut since."""
    source = getattr(model, "_cache", {}).get("exact")
    return None if source is None else source()  # type: ignore[no-any-return]


def _choose_resolution(shape: Any, tol0: float, angle0: float, max_tris: int) -> tuple[float, float, Any]:
    """(chord tolerance, angle, meshed copy or None) with at most max_tris triangles.

    A cheap probe at 16 x tol0 and 4 x angle0 bounds the count at (tol0, angle0): per surface direction a chord
    tolerance 16 times coarser needs at least 1/4 of the segments (sagitta ~ length^2 / tol) and an angle 4 times
    coarser 1/4 of them, so the count grows at most 16-fold (the doubly curved case); most models are then meshed
    once, and models whose mesh the angle limits (small curved parts) no longer pay a probe as costly as the mesh
    itself (core issue impl-measure-a/C1). Otherwise a probe at 16 x tol0 and a second at 64 x tol0 give the
    exponent of the count in 1/tol (0 when the angular deflection limits it) to start near the limit; then the
    tolerance is doubled while that lowers the count by at least 10 %, else the angle is doubled (up to 45 deg)."""
    from cad_for_ai.kernel.brep import _mesh_copy

    probe = tol0 * 16.0
    if _mesh_copy(shape, probe, min(_MAX_ANGLE_DEG, angle0 * 4.0))[2] * 16 <= max_tris:
        return tol0, angle0, None
    n16 = _mesh_copy(shape, probe, angle0)[2]
    if n16 * 16 <= max_tris:
        return tol0, angle0, None
    n64 = _mesh_copy(shape, probe * 4.0, angle0)[2]
    alpha = min(1.0, max(0.0, math.log(max(n16, 1) / max(n64, 1)) / math.log(4.0)))
    tol, angle = tol0, angle0
    if alpha > 0.05:
        k = 0
        while k < 6 and n16 * (probe / (tol0 * 2.0**k)) ** alpha > max_tris:
            k += 1
        tol = tol0 * 2.0**k
    meshed = _mesh_copy(shape, tol, angle)
    for _ in range(80):
        if meshed[2] <= max_tris:
            return tol, angle, meshed
        coarser = _mesh_copy(shape, tol * 2.0, angle)
        if coarser[2] <= 0.9 * meshed[2] or angle >= _MAX_ANGLE_DEG:
            tol, meshed = tol * 2.0, coarser
        else:
            angle = min(_MAX_ANGLE_DEG, angle * 2.0)
            meshed = _mesh_copy(shape, tol, angle)
    raise CadError(
        "E_TOO_LARGE",
        f"the model needs more than max_tris={max_tris} triangles even at coarse tolerances",
        "raise max_tris (settings.max_tris) or simplify the model",
    )


def to_brep(
    model: MeshModel, *, method: Literal["faceted", "primitives"] = "faceted", ctx: Ctx | None = None
) -> BrepModel:
    """mesh -> brep, faceted (exact to the mesh) or primitives (planes; curved regions raise E_NOT_IMPLEMENTED with
    retry method=faceted); meta.faceted = true. Face names are the mesh labels (pieces of one label numbered ~k)."""
    from cad_for_ai.kernel.brep import BrepModel

    kind = model.kind
    if kind == "brep":
        return model  # type: ignore[return-value]
    if kind == "surface":
        model = model.to_mesh(ctx=ctx)  # type: ignore[attr-defined]
    elif kind != "mesh":
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"a {kind} model cannot become a B-rep here",
            "build B-reps with part.* ops; convert meshes with model.convert to=brep",
        )
    if method not in ("faceted", "primitives"):
        raise CadError(
            "E_PARAM_RANGE",
            f"unknown method {method!r}",
            "use faceted or primitives",
            param="method",
            allowed=("faceted", "primitives"),
        )
    mesh64 = model.manifold.to_mesh64()
    verts = np.asarray(mesh64.vert_properties, dtype=float)[:, :3]
    tris = np.asarray(mesh64.tri_verts, dtype=np.int64)
    labels = np.asarray(mesh64.face_id, dtype=np.int64) if len(mesh64.face_id) == len(tris) else np.zeros(len(tris))
    if len(tris) == 0:
        raise CadError("E_GEOM_EMPTY", "the mesh has no triangles", "check the mesh with model.info")
    if len(tris) > MAX_FACETED_TRIS:
        raise CadError(
            "E_TOO_LARGE",
            f"{len(tris)} triangles: faceted B-reps are limited to {MAX_FACETED_TRIS}",
            "reduce it with mesh.decimate first",
        )
    if method == "primitives":
        curved = _curved_regions(model)
        if curved:
            raise CadError(
                "E_NOT_IMPLEMENTED",
                f"method=primitives builds planes only so far: {len(curved)} curved regions "
                f"({', '.join(sorted(set(curved)))}) would need cylinder, cone or sphere faces",
                "use method=faceted (exact to the mesh)",
                param="method",
                retry={"method": "faceted"},
            )
    solid, tri_faces = _faceted_solid(verts, tris)
    shape, face_labels = _unify(solid, tri_faces, labels)
    from cad_for_ai.kernel.brep import _numbered, _Topo
    from cad_for_ai.kernel.names import Name, NameTable

    topo = _Topo(shape)
    base: dict[int, Name] = {}
    for i, f in enumerate(topo.faces):
        lab = face_labels.get(topo.face_map.FindIndex(f) - 1)
        nm = model.names.name(int(lab)) if lab is not None and lab > 0 else None
        base[i] = Name.parse(nm).base if nm is not None else Name("mesh", "face")
    names = _numbered(base, topo.faces)
    meta = {**model.meta, "faceted": True}
    if method == "primitives":
        meta["primitives"] = True
    out = BrepModel(
        shape=shape,
        names=NameTable(names),
        tags=model.tags,
        intents=model.intents,
        meta=meta,
        provenance=model.provenance,
    )
    out._c["topo"] = topo
    note(out, (model, rows((lab, i) for i, lab in face_labels.items() if lab > 0)))
    return out


def _faceted_solid(verts: np.ndarray, tris: np.ndarray) -> tuple[Any, list[Any]]:
    """A closed solid of one planar face per triangle (edges shared by construction) and the faces in triangle
    order."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeShapeOnMesh
    from OCP.gp import gp_Pnt
    from OCP.Poly import Poly_Triangle, Poly_Triangulation
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS, TopoDS_Shell, TopoDS_Solid

    tri = Poly_Triangulation(len(verts), len(tris), False)
    for i, p in enumerate(verts.tolist(), 1):
        tri.SetNode(i, gp_Pnt(p[0], p[1], p[2]))
    for i, t in enumerate(tris.tolist(), 1):
        tri.SetTriangle(i, Poly_Triangle(t[0] + 1, t[1] + 1, t[2] + 1))
    maker = BRepBuilderAPI_MakeShapeOnMesh(tri)
    maker.Build()
    if not maker.IsDone():
        raise CadError("E_GEOM_OP_FAILED", "building faces on the mesh failed", "repair the mesh with mesh.repair")
    builder = BRep_Builder()
    shell = TopoDS_Shell()
    builder.MakeShell(shell)
    faces = []
    ex = TopExp_Explorer(maker.Shape(), TopAbs_FACE)
    while ex.More():
        f = TopoDS.Face(ex.Current())
        faces.append(f)
        builder.Add(shell, f)
        ex.Next()
    if len(faces) != len(tris):
        raise CadError("E_GEOM_OP_FAILED", "degenerate triangles in the mesh", "repair the mesh with mesh.repair")
    shell.Closed(True)
    solid = TopoDS_Solid()
    builder.MakeSolid(solid)
    builder.Add(solid, shell)
    return solid, faces


def _unify(solid: Any, tri_faces: list[Any], labels: np.ndarray) -> tuple[Any, dict[int, int]]:
    """UnifySameDomain keeping label boundaries; returns (shape, face id of the result -> label)."""
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain

    from cad_for_ai.kernel.brep import _Topo

    unify = ShapeUpgrade_UnifySameDomain(solid, True, True, False)
    unify.KeepShapes(_edge_map_between_labels(solid, tri_faces, labels))
    unify.Build()
    shape = unify.Shape()
    hist = unify.History()
    topo = _Topo(shape)
    face_labels: dict[int, int] = {}
    for f, lab in zip(tri_faces, labels.tolist()):
        targets = list(hist.Modified(f)) if hist.IsSupportedType_s(f) and not hist.Modified(f).IsEmpty() else [f]
        for g in targets:
            j = topo.face_id(g)
            if j >= 0:
                face_labels.setdefault(j, int(lab))
    return shape, face_labels


def _edge_map_between_labels(solid: Any, tri_faces: list[Any], labels: np.ndarray) -> Any:
    from OCP.collections import IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher as DMap
    from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as IndexedMap
    from OCP.collections import Map_TopoDS_Shape_TopTools_ShapeMapHasher as SMap
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp

    fmap = IndexedMap()
    for f in tri_faces:
        fmap.Add(f)
    edge_faces = DMap()
    TopExp.MapShapesAndAncestors_s(solid, TopAbs_EDGE, TopAbs_FACE, edge_faces)
    keep = SMap()
    for i in range(1, edge_faces.Extent() + 1):
        labs = set()
        for f in edge_faces.FindFromIndex(i):
            j = fmap.FindIndex(f)
            if j > 0:
                labs.add(int(labels[j - 1]))
        if len(labs) > 1:
            keep.Add(edge_faces.FindKey(i))
    return keep


def _curved_regions(model: MeshModel) -> list[str]:
    """Types of the curved primitive regions of a mesh: regions grown on the dihedral angle (kernel.segment, 15 deg)
    whose facets fit a cylinder, cone or sphere (MeshModel.face_props)."""
    from cad_for_ai.kernel.segment import segment

    seg: Any = segment(model, feature="prim")
    out = []
    for label in sorted(seg.label_groups()):
        kind = seg.face_props(label).type
        if kind in ("cyl", "cone", "sphere"):
            out.append(kind)
    return out


# --- deviation report ------------------------------------------------------------------------------------------------


def deviation_report(exact: BrepModel, mesh: MeshModel, samples: int = 2000) -> dict[str, Any]:
    """{"chord_tol_mm", "volume_delta_pct", "max_dev_mm"}: the volume change against BRepGProp and the largest
    distance between the exact surface (points sampled on every face with BRepAdaptor, area-weighted, at least 8 per
    face) and the mesh, also measured from triangle centroids to their labelled B-rep face (where the chordal
    error peaks)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(exact.solid(), props, 1e-8)
    v_exact = float(props.Mass())
    v_mesh = float(mesh.manifold.volume())
    m64 = mesh.manifold.to_mesh64()
    verts = np.asarray(m64.vert_properties, dtype=float)[:, :3]
    tris = np.asarray(m64.tri_verts, dtype=np.int64)
    labels = np.asarray(m64.face_id, dtype=np.int64)
    pts = _sample_surface(exact, int(samples))
    d1 = _point_mesh_distance(pts, verts, tris) if len(pts) else np.zeros(0)
    d2 = _centroid_surface_distance(exact, verts, tris, labels, int(samples))
    dev = float(max(d1.max(initial=0.0), d2.max(initial=0.0)))
    tess = mesh.provenance.tess if mesh.provenance is not None else None
    chord = float(tess["tol_mm"]) if tess and "tol_mm" in tess else None
    return {
        "chord_tol_mm": chord,
        "volume_delta_pct": (v_mesh - v_exact) / v_exact * 100.0 if v_exact else None,
        "max_dev_mm": dev,
    }


def _sample_surface(model: BrepModel, samples: int) -> np.ndarray:
    """Points on the exact faces of model.solid(): a uv grid per face (area-weighted counts, at least 8), kept when
    inside the face (BRepClass_FaceClassifier)."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Pnt2d
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON

    from cad_for_ai.kernel.brep import _Topo, _vec

    topo = _Topo(model.solid())
    areas = []
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    for f in topo.faces:
        p = GProp_GProps()
        BRepGProp.SurfaceProperties_s(f, p)
        areas.append(max(float(p.Mass()), 0.0))
    total = sum(areas) or 1.0
    out: list[np.ndarray] = []
    for f, a in zip(topo.faces, areas):
        want = max(8, round(samples * a / total))
        k = max(3, math.ceil(math.sqrt(want)))
        u0, u1, v0, v1 = BRepTools.UVBounds_s(f)
        ad = BRepAdaptor_Surface(f, True)
        for i in range(k):
            for j in range(k):
                u = u0 + (i + 0.5) / k * (u1 - u0)
                v = v0 + (j + 0.5) / k * (v1 - v0)
                state = BRepClass_FaceClassifier(f, gp_Pnt2d(u, v), 1e-9).State()
                if state in (TopAbs_IN, TopAbs_ON):
                    out.append(_vec(ad.Value(u, v)))
    return np.array(out) if out else np.zeros((0, 3))


def _centroid_surface_distance(
    model: BrepModel, verts: np.ndarray, tris: np.ndarray, labels: np.ndarray, samples: int
) -> np.ndarray:
    """Distances from (up to `samples`) triangle centroids to the surface of their labelled B-rep face."""
    from OCP.BRep import BRep_Tool
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCP.gp import gp_Pnt

    if model.sheet is not None or len(tris) == 0:
        return np.zeros(0)
    faces = model.faces()
    cents = verts[tris].mean(axis=1)
    idx = np.arange(len(tris))
    if len(idx) > samples:
        idx = np.linspace(0, len(tris) - 1, samples).astype(np.int64)
    out = []
    for t in idx.tolist():
        fid = int(labels[t]) - 1
        if not 0 <= fid < len(faces):
            continue
        surf = BRep_Tool.Surface_s(faces[fid])
        c = cents[t]
        proj = GeomAPI_ProjectPointOnSurf(gp_Pnt(float(c[0]), float(c[1]), float(c[2])), surf)
        if proj.NbPoints() > 0:
            out.append(float(proj.LowerDistance()))
    return np.array(out)


def _point_mesh_distance(points: np.ndarray, verts: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """Exact distance from each point to a triangle mesh: candidates from a cKDTree of triangle centroids within
    (distance to the nearest vertex + the largest centroid-to-vertex radius), then exact point-triangle distances."""
    from scipy.spatial import cKDTree

    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    cent = (a + b + c) / 3.0
    rad = float(np.max(np.linalg.norm(np.stack([a, b, c]) - cent, axis=2)))
    vtree = cKDTree(verts)
    ctree = cKDTree(cent)
    dv, _ = vtree.query(points)
    out = np.empty(len(points))
    for i, (p, d0) in enumerate(zip(points, dv)):
        cand = ctree.query_ball_point(p, float(d0) + rad + 1e-12)
        if not cand:
            out[i] = float(d0)
            continue
        cand = np.asarray(cand)
        out[i] = float(np.min(_point_triangle_distance(p, a[cand], b[cand], c[cand])))
    return out


def _point_triangle_distance(p: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Distance from point p to each triangle (a, b, c) (Ericson, closest point on triangle; vectorised)."""
    ab, ac, ap = b - a, c - a, p - a
    d1 = np.einsum("ij,ij->i", ab, ap)
    d2 = np.einsum("ij,ij->i", ac, ap)
    bp = p - b
    d3 = np.einsum("ij,ij->i", ab, bp)
    d4 = np.einsum("ij,ij->i", ac, bp)
    cp = p - c
    d5 = np.einsum("ij,ij->i", ab, cp)
    d6 = np.einsum("ij,ij->i", ac, cp)
    va = d3 * d6 - d5 * d4
    vb = d5 * d2 - d1 * d6
    vc = d1 * d4 - d3 * d2
    denom = va + vb + vc
    with np.errstate(divide="ignore", invalid="ignore"):
        v = np.where(denom != 0, vb / denom, 0.0)
        w = np.where(denom != 0, vc / denom, 0.0)
    closest = a + ab * v[:, None] + ac * w[:, None]  # interior
    # vertex and edge regions
    m_a = (d1 <= 0) & (d2 <= 0)
    m_b = (d3 >= 0) & (d4 <= d3)
    m_c = (d6 >= 0) & (d5 <= d6)
    with np.errstate(divide="ignore", invalid="ignore"):
        t_ab = np.where(d1 - d3 != 0, d1 / (d1 - d3), 0.0)
        t_ac = np.where(d2 - d6 != 0, d2 / (d2 - d6), 0.0)
        t_bc = np.where((d4 - d3) + (d5 - d6) != 0, (d4 - d3) / ((d4 - d3) + (d5 - d6)), 0.0)
    m_ab = (vc <= 0) & (d1 >= 0) & (d3 <= 0)
    m_ac = (vb <= 0) & (d2 >= 0) & (d6 <= 0)
    m_bc = (va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0)
    closest = np.where(m_bc[:, None], b + (c - b) * t_bc[:, None], closest)
    closest = np.where(m_ac[:, None], a + ac * t_ac[:, None], closest)
    closest = np.where(m_ab[:, None], a + ab * t_ab[:, None], closest)
    closest = np.where(m_c[:, None], c, closest)
    closest = np.where(m_b[:, None], b, closest)
    closest = np.where(m_a[:, None], a, closest)
    return np.linalg.norm(closest - p, axis=1)
