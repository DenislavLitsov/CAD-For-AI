"""Mass properties, areas and lengths (section 8.9): polyhedral volume integrals on meshes (divergence theorem),
BRepGProp volume, surface and linear properties on B-reps, principal moments and axes with the conventions of
section 2.5, rigid motions of the properties, and the parallel-axis combination of parts (assemblies).

Conventions (section 2.5 rule 6): the inertia tensor carries the products of inertia with a negative sign
([[Ixx, -Pxy, -Pxz], ...], Ixx = int (y^2 + z^2) dm, Pxy = int x y dm), principal moments are ascending, principal
axes are sign-normalised (largest component positive) and pairs of equal moments are flagged as degenerate; inside
a degenerate pair the axes closest to the world axes are chosen, so the output never depends on the eigen solver.
Units: volumes mm3, tensors at unit density mm5 (mm3 x mm2), masses g (density g/cm3 x 1e-3 g/mm3), inertia g mm2.

OCP is imported inside the B-rep functions; this module imports only numpy at module level.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

__all__ = [
    "DEGENERATE_REL",
    "G_PER_MM3",
    "Combined",
    "VolumeProps",
    "brep_area",
    "brep_face_loops",
    "brep_length",
    "brep_props",
    "brep_solids",
    "closed_solids",
    "combine",
    "degenerate_tol",
    "inside_out",
    "merge_props",
    "mesh_body_props",
    "mesh_props",
    "polyhedron_props",
    "principal",
    "projected_area",
    "sign_normalised",
    "tri_areas",
    "world_aligned",
]

G_PER_MM3 = 1e-3  # 1 g/cm3 = 1e-3 g/mm3
DEGENERATE_REL = 1e-9  # two principal moments within this fraction of the largest are a degenerate pair


def _a(word: object) -> str:
    """The word with its indefinite article ("an other face", "a cyl face")."""
    text = str(word)
    return ("an " if text[:1].lower() in "aeiou" else "a ") + text


@dataclass(frozen=True)
class VolumeProps:
    """Volume properties of a solid at unit density: volume (mm3), centroid (mm) and the inertia tensor about the
    centroid (mm5, products with a negative sign)."""

    volume_mm3: float
    centroid_mm: np.ndarray  # (3,)
    tensor_mm5: np.ndarray  # (3, 3), about the centroid

    def moved(self, m4: Any) -> VolumeProps:
        """The properties after a rigid motion (4x4 or 3x4 matrix with an orthonormal rotation): the centroid moves,
        the tensor rotates (R T R^T); the volume is unchanged."""
        m = np.asarray(m4, dtype=float)
        rot, t = m[:3, :3], m[:3, 3]
        return VolumeProps(
            volume_mm3=self.volume_mm3,
            centroid_mm=rot @ np.asarray(self.centroid_mm, dtype=float) + t,
            tensor_mm5=rot @ np.asarray(self.tensor_mm5, dtype=float) @ rot.T,
        )


@dataclass(frozen=True)
class Combined:
    """Mass properties of one or more solids with densities: mass (g), volume (mm3), centre of mass (mm) and the
    inertia tensor about it (g mm2)."""

    mass_g: float
    volume_mm3: float
    com_mm: np.ndarray
    inertia_g_mm2: np.ndarray


# --- meshes ----------------------------------------------------------------------------------------------------------


def _tensor_from_second(second: np.ndarray) -> np.ndarray:
    """The inertia tensor from the second moments S_jk = int x_j x_k dV: I = trace(S) E - S."""
    return np.trace(second) * np.eye(3) - second


def polyhedron_props(verts: np.ndarray, tris: np.ndarray) -> VolumeProps:
    """Exact volume properties of a closed, outward-oriented triangle mesh (divergence theorem over the tetrahedra
    joining a reference point to each triangle). For tetrahedron (0, a, b, c) with D = a . (b x c): volume D / 6,
    first moment D (a + b + c) / 24, second moments int x_j x_k dV = D / 120 (sum_p p_j p_k + s_j s_k) with
    s = a + b + c. The reference point is the vertex mean, which keeps the sums well conditioned."""
    v = np.asarray(verts, dtype=np.float64).reshape(-1, 3)
    t = np.asarray(tris, dtype=np.int64).reshape(-1, 3)
    if len(t) == 0:
        return VolumeProps(0.0, np.zeros(3), np.zeros((3, 3)))
    shift = v[np.unique(t)].mean(axis=0)
    q = v - shift
    a, b, c = q[t[:, 0]], q[t[:, 1]], q[t[:, 2]]
    det = np.einsum("ij,ij->i", a, np.cross(b, c))
    volume = float(det.sum()) / 6.0
    s = a + b + c
    first = (det[:, None] * s).sum(axis=0) / 24.0
    second = (
        np.einsum("n,nj,nk->jk", det, a, a)
        + np.einsum("n,nj,nk->jk", det, b, b)
        + np.einsum("n,nj,nk->jk", det, c, c)
        + np.einsum("n,nj,nk->jk", det, s, s)
    ) / 120.0
    if volume == 0.0:
        return VolumeProps(0.0, shift.copy(), np.zeros((3, 3)))
    centroid = first / volume
    central = second - volume * np.outer(centroid, centroid)
    central = 0.5 * (central + central.T)
    return VolumeProps(volume, centroid + shift, _tensor_from_second(central))


def mesh_props(model: Any) -> VolumeProps:
    """Exact volume properties of a MeshModel (the polyhedron its triangles enclose; voids subtract)."""
    verts, tris, _labels = model.arrays()
    return polyhedron_props(verts, tris)


def mesh_body_props(model: Any) -> list[VolumeProps]:
    """Volume properties per body of a MeshModel, in the model's body order (MeshModel.body_manifolds)."""
    out = []
    for part in model.body_manifolds():
        mm = part.to_mesh64()
        verts = np.asarray(mm.vert_properties, dtype=np.float64)[:, :3]
        tris = np.asarray(mm.tri_verts, dtype=np.int64).reshape(-1, 3)
        out.append(polyhedron_props(verts, tris))
    return out


# --- B-reps ----------------------------------------------------------------------------------------------------------


def _vec(p: Any) -> np.ndarray:
    return np.array([p.X(), p.Y(), p.Z()], dtype=float)


def brep_solids(shape: Any) -> list[Any]:
    """The solids of a shape in TopExp.MapShapes order (the body order of kernel.select)."""
    from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as IndexedMap
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp

    m = IndexedMap()
    TopExp.MapShapes_s(shape, TopAbs_SOLID, m)
    return [m.FindKey(i) for i in range(1, m.Extent() + 1)]


def inside_out(solid: Any) -> bool:
    """True when a B-rep solid is inside out: its faces point inwards, so the point at infinity classifies as
    inside (BRepClass3d) and its volume integrates negative."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN

    classifier = BRepClass3d_SolidClassifier(solid)
    classifier.PerformInfinitePoint(1e-7)
    return bool(classifier.State() == TopAbs_IN)


def closed_solids(model: Any) -> list[Any]:
    """The closed solids of a B-rep model (through solid(), so sheets give their metal) in TopExp order:
    E_MODEL_INVALID when it holds none (an open shell, loose faces) or when one is inside out. Faces and shells
    outside every solid are not part of any measured body."""
    from cad_for_ai.core.errors import CadError

    solids = brep_solids(model.solid())
    if not solids:
        raise CadError(
            "E_MODEL_INVALID",
            "the B-rep holds no closed solid (an open shell or loose faces)",
            "close the shell with part.heal, or measure its faces with measure.area",
            param="model",
        )
    for i, s in enumerate(solids):
        if inside_out(s):
            raise CadError(
                "E_MODEL_INVALID",
                f"solid {i} of the B-rep is inside out (its faces point inwards)",
                "reorient the faces with part.heal",
                param="model",
            )
    return solids


def merge_props(items: Sequence[VolumeProps]) -> VolumeProps:
    """The volume properties of several solids taken together (unit density): volumes add, the centroid is the
    volume-weighted mean and each tensor moves to it by the parallel-axis theorem."""
    if len(items) == 1:
        return items[0]
    volume = float(sum(p.volume_mm3 for p in items))
    if volume == 0.0:
        return VolumeProps(0.0, np.zeros(3), np.zeros((3, 3)))
    cents = np.array([np.asarray(p.centroid_mm, dtype=float) for p in items])
    vols = np.array([p.volume_mm3 for p in items], dtype=float)
    centroid = (vols[:, None] * cents).sum(axis=0) / volume
    tensor = np.zeros((3, 3))
    for p, c in zip(items, cents):
        d = c - centroid
        tensor += np.asarray(p.tensor_mm5, dtype=float) + p.volume_mm3 * (float(d @ d) * np.eye(3) - np.outer(d, d))
    return VolumeProps(volume, centroid, 0.5 * (tensor + tensor.T))


def brep_props(shape: Any) -> VolumeProps:
    """Exact volume properties of a B-rep shape (BRepGProp.VolumeProperties: volume, centre of mass and the matrix
    of inertia about it, which OCCT already writes with negative products)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    # Fixed quadrature can overestimate the volume of a trimmed spline by several percent.
    # Use a tighter relative tolerance for inertia than volume alone needs. On a
    # cylinder 1e-8 can split a repeated principal moment by almost 8e-8.
    BRepGProp.VolumeProperties_s(shape, props, 1e-12)
    volume = float(props.Mass())
    if volume == 0.0:
        return VolumeProps(0.0, np.zeros(3), np.zeros((3, 3)))
    mat = props.MatrixOfInertia()
    tensor = np.array([[mat.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)], dtype=float)
    return VolumeProps(volume, _vec(props.CentreOfMass()), 0.5 * (tensor + tensor.T))


def brep_area(shapes: Iterable[Any]) -> float:
    """The total area of B-rep faces or shapes (BRepGProp.SurfaceProperties, exact)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    total = 0.0
    for s in shapes:
        props = GProp_GProps()
        BRepGProp.SurfaceProperties_s(s, props, 1e-8)
        total += float(props.Mass())
    return total


def brep_length(shapes: Iterable[Any]) -> float:
    """The total length of B-rep edges, wires or shapes (BRepGProp.LinearProperties, exact)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    total = 0.0
    for s in shapes:
        props = GProp_GProps()
        BRepGProp.LinearProperties_s(s, props)
        total += float(props.Mass())
    return total


def brep_face_loops(face: Any) -> tuple[float, float, int]:
    """(outer wire length, total length of the inner wires, number of inner wires) of a B-rep face: its geometric
    boundary, so seam edges (the closing edge of a periodic face, IsClosed on the face) and degenerate edges (sphere
    and cone poles) do not count; a cylinder wall's perimeter is its two rims."""
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_WIRE
    from OCP.TopExp import TopExp_Explorer

    outer = BRepTools.OuterWire_s(face)
    outer_len = inner_len = 0.0
    inner_n = 0
    ex = TopExp_Explorer(face, TopAbs_WIRE)
    while ex.More():
        wire = ex.Current()
        length = _wire_length(wire, face)
        if not outer.IsNull() and wire.IsSame(outer):
            outer_len += length
        else:
            inner_len += length
            inner_n += 1
        ex.Next()
    return outer_len, inner_len, inner_n


def _wire_length(wire: Any, face: Any) -> float:
    """Sum of the lengths of a wire's edges that bound the face geometrically (no seams, no degenerate edges)."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    total = 0.0
    seen: list[Any] = []
    ex = TopExp_Explorer(wire, TopAbs_EDGE)
    while ex.More():
        edge = TopoDS.Edge(ex.Current())
        ex.Next()
        if BRep_Tool.Degenerated_s(edge) or BRep_Tool.IsClosed_s(edge, TopoDS.Face(face)):
            continue
        if any(edge.IsSame(e) for e in seen):
            continue
        seen.append(edge)
        total += brep_length([edge])
    return total


# --- combination and principal axes ----------------------------------------------------------------------------------


def combine(items: Sequence[tuple[VolumeProps, float]]) -> Combined:
    """Mass properties of solids with densities (g/cm3), all in one frame: masses add, the centre of mass is the
    mass-weighted centroid and each part's tensor moves to it by the parallel-axis theorem,
    I = sum(rho_i T_i + m_i (|d_i|^2 E - d_i d_i^T)) with d_i = c_i - c."""
    if not items:
        return Combined(0.0, 0.0, np.zeros(3), np.zeros((3, 3)))
    masses = np.array([p.volume_mm3 * float(rho) * G_PER_MM3 for p, rho in items], dtype=float)
    volume = float(sum(p.volume_mm3 for p, _ in items))
    total = float(masses.sum())
    cents = np.array([np.asarray(p.centroid_mm, dtype=float) for p, _ in items])
    if total == 0.0:
        return Combined(0.0, volume, cents.mean(axis=0), np.zeros((3, 3)))
    com = (masses[:, None] * cents).sum(axis=0) / total
    tensor = np.zeros((3, 3))
    for (p, rho), m, c in zip(items, masses, cents):
        d = c - com
        tensor += float(rho) * G_PER_MM3 * np.asarray(p.tensor_mm5, dtype=float)
        tensor += m * (float(d @ d) * np.eye(3) - np.outer(d, d))
    return Combined(total, volume, com, 0.5 * (tensor + tensor.T))


def sign_normalised(v: Any) -> np.ndarray:
    """A unit vector whose largest-magnitude component is positive (the axis convention of section 2.5)."""
    a = np.asarray(v, dtype=float)
    n = float(np.linalg.norm(a))
    if n == 0.0:
        return a
    a = a / n
    i = int(np.argmax(np.abs(a)))
    return -a if a[i] < 0 else a


def world_aligned(basis: np.ndarray) -> np.ndarray:
    """An orthonormal basis (rows) of the space spanned by the rows of `basis` (1, 2 or 3 rows), made of the
    projections of the world axes x, y, z in that order where they are not degenerate: the canonical axes of a
    degenerate eigen-space."""
    b = np.asarray(basis, dtype=float).reshape(-1, 3)
    k = len(b)
    if k == 1:
        return sign_normalised(b[0])[None, :]
    if k == 3:
        return np.eye(3)
    q, _r = np.linalg.qr(b.T)  # columns: orthonormal basis of the plane
    plane = q[:, :2]
    out: list[np.ndarray] = []
    for e in np.eye(3):
        p = plane @ (plane.T @ e)
        for prev in out:
            p = p - (p @ prev) * prev
        n = float(np.linalg.norm(p))
        if n > 1e-6:
            out.append(p / n)
        if len(out) == 2:
            break
    return np.array([sign_normalised(v) for v in out])


def degenerate_tol(accuracy: Mapping[str, float]) -> float:
    """The relative tolerance for equal principal moments of a result with this accuracy: max(DEGENERATE_REL, its
    rel band), so moments that agree within the declared accuracy (a tessellated sphere) are a degenerate pair."""
    rel = accuracy.get("rel", 0.0)
    return max(DEGENERATE_REL, float(rel) if isinstance(rel, (int, float)) else 0.0)


def principal(tensor: Any, rel_tol: float = DEGENERATE_REL) -> tuple[np.ndarray, np.ndarray, list[list[int]]]:
    """(moments ascending, axes as rows, degenerate pairs) of a symmetric inertia tensor. Axes are unit vectors with
    their largest component positive; moments within rel_tol x the largest moment are a degenerate pair (listed as
    index pairs), whose axes are the canonical ones of world_aligned."""
    t = np.asarray(tensor, dtype=float)
    t = 0.5 * (t + t.T)
    w, v = np.linalg.eigh(t)
    scale = max(float(np.max(np.abs(w))), 1e-300)
    axes = v.T.copy()
    # group equal moments (within rel_tol x the largest) and canonicalise each group's axes
    groups: list[list[int]] = []
    for i in range(3):
        if groups and abs(w[i] - w[groups[-1][-1]]) <= rel_tol * scale:
            groups[-1].append(i)
        else:
            groups.append([i])
    degenerate: list[list[int]] = []
    for g in groups:
        if len(g) == 1:
            axes[g[0]] = sign_normalised(axes[g[0]])
            continue
        mean = float(np.mean(w[g]))
        for i in g:
            w[i] = mean
        canon = world_aligned(axes[g])
        for i, ax in zip(g, canon):
            axes[i] = ax
        degenerate += [[g[a], g[b]] for a in range(len(g)) for b in range(a + 1, len(g))]
    return w, axes, degenerate


# --- areas -----------------------------------------------------------------------------------------------------------


def tri_areas(verts: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """The area of every triangle (mm2)."""
    v = np.asarray(verts, dtype=float)
    t = np.asarray(tris, dtype=np.int64).reshape(-1, 3)
    if len(t) == 0:
        return np.zeros(0)
    cr = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]])
    return 0.5 * np.linalg.norm(cr, axis=1)


def _plane_basis(direction: Any) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    d = np.asarray(direction, dtype=float)
    d = d / np.linalg.norm(d)
    helper = np.array([1.0, 0.0, 0.0]) if abs(d[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(d, helper)
    u /= np.linalg.norm(u)
    return u, np.cross(d, u), d


def projected_area(triangles: np.ndarray, direction: Any) -> float:
    """The area of the shadow of triangles (n, 3, 3) on a plane normal to `direction`: the union of their projections
    (manifold3d CrossSection, positive fill after orienting every projected triangle counter-clockwise), so
    overlapping layers count once."""
    import manifold3d

    tri = np.asarray(triangles, dtype=float).reshape(-1, 3, 3)
    if len(tri) == 0:
        return 0.0
    u, w, _d = _plane_basis(direction)
    p = np.stack([tri @ u, tri @ w], axis=-1)  # (n, 3, 2)
    e1, e2 = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
    twice = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
    scale = max(float(np.abs(p).max()), 1.0)
    keep = np.abs(twice) > 1e-12 * scale * scale
    p, twice = p[keep], twice[keep]
    if len(p) == 0:
        return 0.0
    p[twice < 0] = p[twice < 0][:, ::-1]
    cs = manifold3d.CrossSection.non_zero([np.ascontiguousarray(x) for x in p])
    return float(cs.area())


# --- models: method and accuracy, solids, assemblies -----------------------------------------------------------------


def accuracy_of(model: Any) -> tuple[str, dict[str, float]]:
    """(method, accuracy) of measurements on a model (section 2.5): B-reps exact_brep (rel 1e-9); meshes
    exact_mesh (rel 1e-9, exact for the polyhedron); meshes that are tessellations of a B-rep (provenance.tess)
    tess, with the tessellation's bound: abs_mm = its chord tolerance and rel = 4 (1 - cos angle), as no facet
    normal leaves the surface normal by more than the angular deflection."""
    if model.kind == "brep":
        return "exact_brep", {"rel": 1e-9}
    tess = getattr(getattr(model, "provenance", None), "tess", None)
    if tess:
        tol = float(tess.get("tol_mm", 0.01))
        angle = math.radians(float(tess.get("angle_deg", 2.0)))
        return "tess", {"abs_mm": tol, "rel": max(1e-9, 4.0 * (1.0 - math.cos(angle)))}
    return "exact_mesh", {"rel": 1e-9}


def solid_props(model: Any) -> VolumeProps:
    """Volume properties of the closed solids of a B-rep (through solid(), so sheets give their metal; open shells
    and inside-out solids are E_MODEL_INVALID, see closed_solids) or of a mesh."""
    if model.kind == "brep":
        return merge_props([brep_props(s) for s in closed_solids(model)])
    if model.kind == "mesh":
        return mesh_props(model)
    from cad_for_ai.core.errors import CadError

    raise CadError(
        "E_KERNEL_MISMATCH",
        f"{_a(model.kind)} model has no volume",
        "pass a solid (brep or mesh); repair open surfaces with mesh.repair",
        param="model",
    )


def body_props(model: Any) -> list[VolumeProps]:
    """Volume properties per body (B-rep closed solids in TopExp order, mesh bodies in MeshModel.body_manifolds
    order)."""
    if model.kind == "brep":
        return [brep_props(s) for s in closed_solids(model)]
    if model.kind == "mesh":
        return mesh_body_props(model)
    return [solid_props(model)]


@dataclass(frozen=True)
class PartMass:
    """One part (or the whole model) of a mass report: name, material ref, density and placed properties."""

    name: str
    material: str | None
    density_g_cm3: float
    props: VolumeProps


def parts_of(model: Any, pose: Any, density: Any) -> list[PartMass]:
    """The solids of a model with their densities: an assembly's parts placed at the pose with their own material
    (density(material ref or None) -> (density, material) resolves it, None meaning the call's fallback), or the
    model itself."""
    if model.kind != "asm":
        rho, mat = density(None)
        return [PartMass("", mat, rho, solid_props(model))]
    placed = model.pose(dict(pose or {}))
    out = []
    for name in sorted(model.parts):
        ref = model.parts[name]
        rho, mat = density(ref.material)
        props = solid_props(model.part_model(name)).moved(np.asarray(placed[name], dtype=float))
        out.append(PartMass(name, mat, rho, props))
    return out


# --- lengths and areas of selections ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Measured:
    """A length or area result: the values (keys of the op's metrics), the method and the accuracy."""

    values: dict[str, float]
    method: str
    accuracy: dict[str, float]


def _sketch_loops(item: Any) -> list[tuple[float, list[float]]]:
    """(exact outer length, exact hole lengths) of the closed profiles formed by a sketch or flat Item's entities."""
    from cad_for_ai.kernel.sketch import entity_loops, nest_loops
    from cad_for_ai.lib.measure.distance import _sketch_entities, sketch_prims

    ents = _sketch_entities(item)
    exact = {str(e.get("id")): sum(p.length() for p in sketch_prims(e, r)) for e, r in ents}
    loops, _open = entity_loops([e for e, _r in ents])
    out = []
    for prof in nest_loops(loops):
        n_out = len(prof.outer)
        ids = list(prof.edge_ids)
        outer_ids = set(ids[:n_out])
        pos = n_out
        holes = []
        for h in prof.holes:
            holes.append(sum(exact.get(i, 0.0) for i in set(ids[pos : pos + len(h)])))
            pos += len(h)
        out.append((sum(exact.get(i, 0.0) for i in outer_ids), holes))
    return out


def lengths(items: Sequence[Any]) -> Measured:
    """length_mm of edges and curves (sketch entities exact, B-rep edges exact, mesh edges polygon-exact); faces and
    closed sketch profiles add perimeter_mm, outer_mm and inner_mm (the geometric boundary: seams left out; on mesh
    faces inner loops are told apart on planar faces only). On tessellations of B-reps (method tess) an inscribed
    polygon falls short of its curve by up to (2 pi / 3) x the chord tolerance per closed curve (a circle at sagitta
    s loses 2 pi s / 3), so abs_mm grows with the number of curves measured."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.lib.measure.distance import _sketch_entities, sketch_prims
    from cad_for_ai.lib.measure.topology import boundary_loops

    total = perim = outer = inner = 0.0
    has_faces = False
    methods: list[tuple[str, dict[str, float]]] = []
    tess_band = 0.0
    for it in items:
        m = it.model
        if m is None or it.kind in ("body", "vertex", "part"):
            raise CadError(
                "E_PARAM_TYPE",
                f"{_a(it.kind)} has no length",
                "select edges, faces or sketch entities (e.g. <model>::edges(all))",
            )
        methods.append(accuracy_of(m) if m.kind in ("brep", "mesh") else ("analytic", {"rel": 1e-12}))
        chord = float(methods[-1][1].get("abs_mm", 0.0)) if methods[-1][0] == "tess" else 0.0
        if it.kind == "entity":
            ents = _sketch_entities(it)
            total += sum(p.length() for e, r in ents for p in sketch_prims(e, r))
            for out_len, holes in _sketch_loops(it):
                has_faces = True
                outer += out_len
                inner += sum(holes)
                perim += out_len + sum(holes)
        elif it.kind == "edge" and m.kind == "brep":
            edges = m.edges()
            total += brep_length(edges[i] for i in it.ids)
        elif it.kind == "edge":
            polys = sorted(m.edge_names().items())
            for i in it.ids:
                p = np.asarray(polys[i][1], dtype=float)
                total += float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())
            tess_band += _TESS_LOOP_LOSS * chord * len(it.ids)
        elif it.kind == "face" and m.kind == "brep":
            faces = m.faces()
            for i in it.ids:
                o, n_in, _k = brep_face_loops(faces[i])
                has_faces = True
                outer += o
                inner += n_in
                perim += o + n_in
        elif it.kind == "face" and m.kind == "mesh":
            verts, tris, _lab = m.arrays()
            groups = m.label_groups()
            for i in it.ids:
                t = tris[groups[int(i)]].astype(np.int64)
                loops = boundary_loops(t, len(verts))
                lens = [float(np.linalg.norm(np.diff(verts[lp], axis=0), axis=1).sum()) for lp in loops]
                has_faces = True
                perim += sum(lens)
                tess_band += _TESS_LOOP_LOSS * chord * len(loops)
                props = m.face_props(int(i))
                if props.type == "plane" and props.normal is not None and len(loops) > 1:
                    nrm = np.asarray(props.normal, dtype=float)
                    areas = [abs(_planar_loop_area(verts[lp[:-1]], nrm)) for lp in loops]
                    k = int(np.argmax(areas))
                    outer += lens[k]
                    inner += sum(lens) - lens[k]
                else:
                    outer += sum(lens)
        else:
            raise CadError("E_PARAM_TYPE", f"{it.kind} entities of a {m.kind} model have no length", "select edges")
    values: dict[str, float] = {"length_mm": perim if has_faces and total == 0.0 else total}
    if has_faces:
        values.update(perimeter_mm=perim, outer_mm=outer, inner_mm=inner)
    method, acc = _merge_methods(methods)
    if tess_band > 0:
        acc = {**acc, "abs_mm": max(float(acc.get("abs_mm", 0.0)), tess_band)}
    return Measured(values, method, acc)


_TESS_LOOP_LOSS = 2.0 * math.pi / 3.0  # length an inscribed polygon loses per closed curve, in chord tolerances


def _planar_loop_area(p: np.ndarray, normal: np.ndarray) -> float:
    """Signed area of a closed 3D polygon in a plane with the given normal (vector area . normal)."""
    q = np.asarray(p, dtype=float)
    return 0.5 * float(np.cross(q, np.roll(q, -1, axis=0)).sum(axis=0) @ normal)


def _merge_methods(methods: Sequence[tuple[str, dict[str, float]]]) -> tuple[str, dict[str, float]]:
    """The least exact method of several, with the largest accuracy entries."""
    rank = {"analytic": 0, "exact_brep": 1, "exact_mesh": 2, "tess": 3, "sampled": 4}
    if not methods:
        return "analytic", {"rel": 1e-12}
    method = max((m for m, _a in methods), key=lambda m: rank.get(m, 5))
    acc: dict[str, float] = {}
    for _m, a in methods:
        for k, v in a.items():
            acc[k] = max(acc.get(k, 0.0), float(v))
    return method, acc


def areas(items: Sequence[Any], projected: Any = None, *, tol_mm: float = 0.01, angle_deg: float = 2.0) -> Measured:
    """area_mm2 of faces, bodies and closed sketch profiles (B-rep exact, meshes polygon-exact, sketch profiles exact
    with arcs) and, with a direction, projected_area_mm2: the shadow on the plane normal to it (the union of the
    projected triangles; B-reps through their tessellation unless one planar face is measured, sketches exactly as
    area x |n . d|)."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.lib.measure.distance import Tess, _sketch_entities, item_soup, plane_of

    total = 0.0
    tris: list[np.ndarray] = []
    exact_proj = 0.0
    methods: list[tuple[str, dict[str, float]]] = []
    proj_methods: list[tuple[str, dict[str, float]]] = []
    tess = Tess(tol_mm=tol_mm, angle_deg=angle_deg)
    d = None if projected is None else np.asarray(projected, dtype=float) / np.linalg.norm(projected)
    for it in items:
        m = it.model
        if m is None or it.kind in ("edge", "vertex"):
            raise CadError(
                "E_PARAM_TYPE", f"{_a(it.kind)} has no area", "select faces, bodies or closed sketch entities"
            )
        if it.kind == "entity":
            from cad_for_ai.kernel.sketch import arc_table, entity_loops, nest_loops

            ents = [e for e, _r in _sketch_entities(it)]
            loops, _open = entity_loops(ents)
            a = sum(p.area_mm2 for p in nest_loops(loops, arc_table(ents)))
            total += a
            methods.append(("analytic", {"rel": 1e-12}))
            if d is not None:
                _o, x, y = plane_of(m)
                n = np.cross(x, y)
                if it.frame is not None:
                    n = np.asarray(it.frame, dtype=float)[:3, :3] @ n
                exact_proj += a * abs(float(n @ d))
            continue
        method, acc = accuracy_of(m) if m.kind in ("brep", "mesh") else ("exact_mesh", {"rel": 1e-9})
        methods.append((method, acc))
        if m.kind == "brep":
            shapes = [m.faces()[i] for i in it.ids] if it.kind == "face" else None
            if shapes is None:
                from cad_for_ai.lib.measure.distance import _brep_bodies

                bodies = _brep_bodies(m)
                shapes = [bodies[i] for i in it.ids]
            total += brep_area(shapes)
            if d is not None:
                if it.kind == "face" and len(it.ids) == 1 and len(items) == 1:
                    props = m.face_props(it.ids[0])
                    if props.type == "plane" and props.normal is not None:
                        n = it.turn(np.asarray(props.normal, dtype=float))
                        exact_proj += props.area_mm2 * abs(float(n @ d))
                        proj_methods.append(("exact_brep", {"rel": 1e-9}))
                        continue
                soup, _meth = item_soup(it, tess, solid=False)
                tris.append(soup.tris)
                tol = tess.chord(m)
                proj_methods.append(("tess", {"abs_mm": tol}))
        else:
            soup, _meth = item_soup(it, tess, solid=False)
            total += float(tri_areas(soup.tris.reshape(-1, 3), np.arange(3 * len(soup.tris)).reshape(-1, 3)).sum())
            if d is not None:
                tris.append(soup.tris)
                proj_methods.append((method, acc))
    values: dict[str, float] = {"area_mm2": total}
    method, acc = _merge_methods(methods)
    if d is not None:
        values["projected_area_mm2"] = exact_proj + (projected_area(np.concatenate(tris), d) if tris else 0.0)
        pm, pacc = _merge_methods(proj_methods or methods)
        if pm == "tess":
            acc = {**acc, "projected_area_mm2": float(pacc.get("abs_mm", tol_mm)) * _shadow_perimeter(tris, d)}
    return Measured(values, method, acc)


def _shadow_perimeter(tris: Sequence[np.ndarray], d: np.ndarray) -> float:
    """Perimeter of the shadow of triangles on the plane normal to d (the bound of a tessellated outline)."""
    import manifold3d

    allt = np.concatenate(tris) if tris else np.zeros((0, 3, 3))
    if len(allt) == 0:
        return 0.0
    u, w, _d = _plane_basis(d)
    p = np.stack([allt @ u, allt @ w], axis=-1)
    e1, e2 = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
    twice = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
    keep = np.abs(twice) > 0
    p, twice = p[keep], twice[keep]
    p[twice < 0] = p[twice < 0][:, ::-1]
    cs = manifold3d.CrossSection.non_zero([np.ascontiguousarray(x) for x in p])
    total = 0.0
    for poly in cs.to_polygons():
        q = np.asarray(poly, dtype=float)
        total += float(np.linalg.norm(np.roll(q, -1, axis=0) - q, axis=1).sum())
    return total


def density_resolver(ctx: Any, material: str | None, density_g_cm3: float | None, *, required: bool = True) -> Any:
    """A function (part material ref or None) -> (density g/cm3, material ref or None): a part's own material
    first, then the call's density_g_cm3, then its material profile; neither -> E_PARAM_MISSING (or density 1 when
    not required: a centre of mass does not depend on one uniform density)."""
    from cad_for_ai.core.errors import CadError

    cache: dict[str, float] = {}

    def resolve(part_material: str | None) -> tuple[float, str | None]:
        ref = part_material
        if ref is None:
            if density_g_cm3 is not None:
                return float(density_g_cm3), None
            ref = material
        if ref is None:
            if not required:
                return 1.0, None
            raise CadError(
                "E_PARAM_MISSING",
                "no material or density for the mass",
                "pass material=material:pla or density_g_cm3=1.24",
                param="material",
                retry={"material": "material:pla"},
            )
        if ref not in cache:
            value = ctx.profile(ref)["density_g_cm3"]
            cache[ref] = float(value)
        return cache[ref], ref

    return resolve
