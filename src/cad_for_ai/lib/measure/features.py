"""Feature recognition on an attributed face-adjacency graph (networkx): holes with counterbores and countersinks,
fillets, chamfers, pockets, bosses, ribs and slots.

The graph is built from a B-rep (exact face and edge geometry: FaceProps, EdgeProps convexity and dihedral angles,
UV spans) or from a mesh (label groups typed by the kernel's primitive fits; convexity from the triangles on both
sides of each label boundary). Recognisers only read the graph, so both kernels share them; tolerances differ
(meshes: tangent below the kernel's facet angle, fitted sizes)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

KINDS = ("holes", "fillets", "chamfers", "pockets", "bosses", "ribs", "slots")
FULL_TURN_DEG = 359.0  # a cylinder or cone spanning at least this much around its axis is a full turn

# ISO 261 coarse pitch series, first and second choice sizes M1.6 to M36: nominal diameter -> pitch (mm). A hole of
# diameter D - P (the usual tap drill, ISO 2306 practice for class 6H) matches thread "M<D>".
ISO_261_COARSE = {
    1.6: 0.35,
    2.0: 0.4,
    2.5: 0.45,
    3.0: 0.5,
    3.5: 0.6,
    4.0: 0.7,
    5.0: 0.8,
    6.0: 1.0,
    8.0: 1.25,
    10.0: 1.5,
    12.0: 1.75,
    14.0: 2.0,
    16.0: 2.0,
    18.0: 2.5,
    20.0: 2.5,
    22.0: 2.5,
    24.0: 3.0,
    27.0: 3.0,
    30.0: 3.5,
    33.0: 3.5,
    36.0: 4.0,
}
THREAD_TOL_MM = 0.05


@dataclass
class Face:
    """One node of the graph: a B-rep face or a mesh label group."""

    id: int
    name: str | None
    type: str
    area: float
    centroid: np.ndarray
    normal: np.ndarray | None = None  # planes, outward
    axis: np.ndarray | None = None  # cyl, cone, torus: unit, sign-normalised
    axis_point: np.ndarray | None = None
    radius: float | None = None
    half_angle: float | None = None
    convex: bool | None = None
    span_deg: float | None = None  # angular span around the axis (360 = a full turn)
    points: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))  # boundary samples or vertices
    rms: float = 0.0


@dataclass
class Link:
    """A boundary between two faces: convex (True), concave (False) or smooth (None, tangent)."""

    a: int
    b: int
    convex: bool | None
    dihedral: float
    closed: bool
    kind: str
    points: np.ndarray
    length: float


@dataclass
class Graph:
    """The attributed face-adjacency graph and the tolerances of its kernel."""

    g: Any  # networkx.MultiGraph: nodes carry "face", edges carry "link"
    smooth_deg: float
    angle_tol_deg: float
    tol_mm: float
    size_mm: float
    exact: bool
    namer: Any = None  # face id -> ref for faces without a name (raw refs)

    @property
    def faces(self) -> dict[int, Face]:
        return {n: d["face"] for n, d in self.g.nodes(data=True)}

    def face(self, i: int) -> Face:
        return self.g.nodes[i]["face"]

    def links(self, i: int) -> list[tuple[int, Link]]:
        """(neighbour, link) of face i, in a stable order."""
        out = [(int(v), d["link"]) for _, v, d in self.g.edges(i, data=True)]
        return sorted(out, key=lambda x: (x[0], x[1].length))

    def name(self, i: int) -> str:
        nm = self.face(i).name
        if nm:
            return nm
        return self.namer(i) if self.namer is not None else f"face:{i}"


def _graph(faces: list[Face], links: list[Link], **kw: Any) -> Graph:
    import networkx as nx

    g = nx.MultiGraph()
    for f in faces:
        g.add_node(f.id, face=f)
    for lk in links:
        g.add_edge(lk.a, lk.b, link=lk)
    return Graph(g=g, **kw)


# --- building the graph from a B-rep -----------------------------------------------------------------------------


def _sample_edge(edge: Any, sagitta_mm: float = 0.01, max_step_deg: float = 5.0) -> np.ndarray:
    """Points along a B-rep edge: lines by their ends, circles in equal steps, other curves by deflection."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line

    ad = BRepAdaptor_Curve(edge)
    u0, u1 = float(ad.FirstParameter()), float(ad.LastParameter())
    kind = ad.GetType()
    if kind == GeomAbs_Line:
        params = [u0, u1]
    elif kind == GeomAbs_Circle:
        r = float(ad.Circle().Radius())
        step = math.radians(max_step_deg)
        if r > sagitta_mm:
            step = min(step, 2.0 * math.acos(1.0 - sagitta_mm / r))
        params = list(np.linspace(u0, u1, max(2, math.ceil(abs(u1 - u0) / step - 1e-9)) + 1))
    else:
        disc = GCPnts_QuasiUniformDeflection(ad, sagitta_mm, u0, u1)
        params = [disc.Parameter(i) for i in range(1, disc.NbPoints() + 1)] if disc.IsDone() else [u0, u1]
    pts = []
    for t in params:
        p = ad.Value(t)
        pts.append((p.X(), p.Y(), p.Z()))
    return np.asarray(pts, dtype=np.float64)


def brep_graph(model: Any) -> Graph:
    """The face graph of a B-rep: FaceProps per face, angular spans from the UV bounds of cylinders, cones and
    tori, boundary samples per face; EdgeProps convexity and dihedral per manifold edge (seams skipped)."""
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer

    from cad_for_ai.lib.measure.deviation import BrepTopo

    topo = BrepTopo(model)
    edges = topo.edges
    polylines = [_sample_edge(e) for e in edges]
    faces: list[Face] = []
    for i, occ in enumerate(topo.faces):
        p = model.face_props(i)
        span = None
        if p.type in ("cyl", "cone", "torus"):
            u0, u1, _, _ = BRepTools.UVBounds_s(occ)
            span = math.degrees(abs(u1 - u0))
        pts: list[np.ndarray] = []
        ex = TopExp_Explorer(occ, TopAbs_EDGE)
        while ex.More():
            eid = topo.edge_id(ex.Current())
            if eid >= 0:
                pts.append(polylines[eid])
            ex.Next()
        faces.append(
            Face(
                id=i,
                name=p.name,
                type=p.type,
                area=float(p.area_mm2),
                centroid=np.asarray(p.centroid_mm, dtype=np.float64),
                normal=None if p.normal is None else np.asarray(p.normal, dtype=np.float64),
                axis=None if p.axis is None else np.asarray(p.axis, dtype=np.float64),
                axis_point=None if p.axis_point_mm is None else np.asarray(p.axis_point_mm, dtype=np.float64),
                radius=p.radius_mm,
                half_angle=p.half_angle_deg,
                convex=p.convex,
                span_deg=span,
                points=np.concatenate(pts) if pts else np.asarray([p.centroid_mm], dtype=np.float64),
            )
        )
    links: list[Link] = []
    for i, fids in enumerate(topo.edge_faces):
        distinct = sorted(set(fids))
        if len(distinct) != 2:
            continue  # seams and free edges join no two faces
        ep = model.edge_props(i)
        dihedral = float(ep.dihedral_deg) if ep.dihedral_deg is not None else 0.0
        links.append(
            Link(
                a=distinct[0],
                b=distinct[1],
                convex=ep.convex,
                dihedral=dihedral,
                closed=bool(model.edge_closed(i)),
                kind=str(ep.type),
                points=polylines[i],
                length=float(ep.length_mm),
            )
        )
    lo, hi = (np.asarray(c, dtype=np.float64) for c in model.bbox())
    size = float(np.linalg.norm(hi - lo)) or 1.0
    from cad_for_ai.kernel.model import raw_ref

    return _graph(
        faces,
        links,
        smooth_deg=1.0,
        angle_tol_deg=0.5,
        tol_mm=max(1e-6 * size, 1e-9),
        size_mm=size,
        exact=True,
        namer=lambda i: raw_ref(model, "face", i),
    )


# --- building the graph from a mesh ------------------------------------------------------------------------------


def _span_deg(corners: np.ndarray, axis: np.ndarray, axis_point: np.ndarray) -> float:
    """Angular coverage around an axis of a set of triangles (m, 3, 3): the union of the sectors their corners
    span (each under half a turn), so a closed band of facets covers 360 whatever its segment count."""
    d = axis / np.linalg.norm(axis)
    w = corners.reshape(-1, 3) - axis_point
    w = w - np.outer(w @ d, d)
    radial = np.linalg.norm(w, axis=1)
    if not len(w) or float(radial.max()) <= 1e-12:
        return 0.0
    ref = w[int(np.argmax(radial))] / float(radial.max())
    other = np.cross(d, ref)
    ang = np.arctan2(w @ other, w @ ref).reshape(-1, 3)
    base = ang[:, :1]
    rel = np.mod(ang - base + math.pi, 2.0 * math.pi) - math.pi  # corners relative to the first, in (-pi, pi]
    lo = np.mod(base[:, 0] + rel.min(axis=1), 2.0 * math.pi)
    width = rel.max(axis=1) - rel.min(axis=1)
    intervals = sorted(zip(lo.tolist(), (lo + width).tolist()))
    covered, cur_lo, cur_hi = 0.0, None, None
    for a, b in intervals + [(a + 2.0 * math.pi, b + 2.0 * math.pi) for a, b in intervals]:
        if cur_hi is None or a > cur_hi + 1e-9:
            if cur_hi is not None:
                covered += cur_hi - cur_lo  # type: ignore[operator]
            cur_lo, cur_hi = a, b
        else:
            cur_hi = max(cur_hi, b)
    if cur_hi is not None:
        covered += cur_hi - cur_lo  # type: ignore[operator]
    return float(min(360.0, math.degrees(covered / 2.0)))


def mesh_graph(model: Any) -> Graph:
    """The face graph of a mesh: label groups typed by the kernel's fits; links between label groups with the
    convexity of their boundary triangles (length-weighted) and the mean angle between their normals."""
    from cad_for_ai.kernel.mesh import FACET_DEG, FIT_TOL_MM

    verts, tris, labels = model.arrays()
    t = np.asarray(tris, dtype=np.int64)
    lab = np.asarray(labels, dtype=np.int64)
    groups = model.label_groups()
    faces: list[Face] = []
    rms_max = 0.0
    for label in sorted(groups):
        p = model.face_props(label)
        pts = verts[np.unique(t[groups[label]].ravel())]
        span = None
        if p.type in ("cyl", "cone") and p.axis is not None and p.axis_point_mm is not None:
            corners = verts[t[groups[label]]]
            span = _span_deg(
                corners, np.asarray(p.axis, dtype=np.float64), np.asarray(p.axis_point_mm, dtype=np.float64)
            )
        rms = float(p.fit_rms_mm or 0.0)
        rms_max = max(rms_max, rms)
        faces.append(
            Face(
                id=int(label),
                name=p.name,
                type=p.type,
                area=float(p.area_mm2),
                centroid=np.asarray(p.centroid_mm, dtype=np.float64),
                normal=None if p.normal is None else np.asarray(p.normal, dtype=np.float64),
                axis=None if p.axis is None else np.asarray(p.axis, dtype=np.float64),
                axis_point=None if p.axis_point_mm is None else np.asarray(p.axis_point_mm, dtype=np.float64),
                radius=p.radius_mm,
                half_angle=p.half_angle_deg,
                convex=p.convex,
                span_deg=span,
                points=pts,
                rms=rms,
            )
        )
    links = _mesh_links(verts, t, lab)
    lo, hi = (np.asarray(c, dtype=np.float64) for c in model.bbox())
    size = float(np.linalg.norm(hi - lo)) or 1.0
    tol = max(2.0 * rms_max, 1e-6 * size, FIT_TOL_MM / 10.0)
    from cad_for_ai.kernel.model import raw_ref

    return _graph(
        faces,
        links,
        smooth_deg=FACET_DEG,
        angle_tol_deg=2.0,
        tol_mm=tol,
        size_mm=size,
        exact=False,
        namer=lambda i: raw_ref(model, "face", i),
    )


def _mesh_links(verts: np.ndarray, t: np.ndarray, lab: np.ndarray) -> list[Link]:
    """Links between label groups from the triangle pairs along their shared edges."""
    a, b, c = verts[t[:, 0]], verts[t[:, 1]], verts[t[:, 2]]
    n = np.cross(b - a, c - a)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)
    corner = np.array([[0, 1, 2], [1, 2, 0], [2, 0, 1]])
    e0 = np.concatenate([t[:, k[0]] for k in corner])
    e1 = np.concatenate([t[:, k[1]] for k in corner])
    opp = np.concatenate([t[:, k[2]] for k in corner])
    tri = np.tile(np.arange(len(t)), 3)
    lo_v, hi_v = np.minimum(e0, e1), np.maximum(e0, e1)
    order = np.lexsort((hi_v, lo_v))
    lo_v, hi_v, opp, tri = lo_v[order], hi_v[order], opp[order], tri[order]
    same = (lo_v[:-1] == lo_v[1:]) & (hi_v[:-1] == hi_v[1:])
    i = np.flatnonzero(same)
    t1, t2 = tri[i], tri[i + 1]
    boundary = lab[t1] != lab[t2]
    i, t1, t2 = i[boundary], t1[boundary], t2[boundary]
    v0, v1 = lo_v[i], hi_v[i]
    p_opp2 = verts[opp[i + 1]]
    side = np.einsum("ij,ij->i", p_opp2 - verts[v0], n[t1])
    cosang = np.clip(np.einsum("ij,ij->i", n[t1], n[t2]), -1.0, 1.0)
    dihedral = np.degrees(np.arccos(cosang))
    length = np.linalg.norm(verts[v1] - verts[v0], axis=1)
    la, lb = lab[t1], lab[t2]
    key_a, key_b = np.minimum(la, lb), np.maximum(la, lb)
    links: list[Link] = []
    pair_order = np.lexsort((key_b, key_a))
    pairs = np.stack([key_a[pair_order], key_b[pair_order]], axis=1)
    cuts = np.flatnonzero(np.any(np.diff(pairs, axis=0) != 0, axis=1)) + 1
    for chunk in np.split(pair_order, cuts):
        if not len(chunk):
            continue
        w = length[chunk]
        total = float(w.sum()) or 1.0
        mean_dihedral = float((dihedral[chunk] * w).sum() / total)
        score = float((np.sign(-side[chunk]) * w).sum() / total)
        convex: bool | None = bool(score > 0)
        ends = np.concatenate([v0[chunk], v1[chunk]])
        _, counts = np.unique(ends, return_counts=True)
        closed = bool(np.all(counts == 2))
        pts = verts[np.unique(ends)]
        links.append(
            Link(
                a=int(key_a[chunk[0]]),
                b=int(key_b[chunk[0]]),
                convex=convex,
                dihedral=mean_dihedral,
                closed=closed,
                kind="other",
                points=pts,
                length=total,
            )
        )
    return links


# --- geometric helpers -----------------------------------------------------------------------------------------------


def _parallel(u: np.ndarray, v: np.ndarray, tol_deg: float) -> bool:
    return abs(float(u @ v)) >= math.cos(math.radians(tol_deg))


def _anti(u: np.ndarray, v: np.ndarray, tol_deg: float) -> bool:
    return float(u @ v) <= -math.cos(math.radians(tol_deg))


def _coaxial(f: Face, h: Face, gr: Graph) -> bool:
    if f.axis is None or h.axis is None or f.axis_point is None or h.axis_point is None:
        return False
    if not _parallel(f.axis, h.axis, gr.angle_tol_deg):
        return False
    w = h.axis_point - f.axis_point
    off = w - (w @ f.axis) * f.axis
    return float(np.linalg.norm(off)) <= max(gr.tol_mm, 1e-4 * max(f.radius or 0.0, h.radius or 0.0))


def _smooth(lk: Link, gr: Graph) -> bool:
    return lk.convex is None or lk.dihedral < gr.smooth_deg


def _min_caliper(points2: np.ndarray) -> float:
    """The smallest width of a 2D point set over all directions (rotating calipers on the convex hull)."""
    from scipy.spatial import ConvexHull, QhullError

    pts = np.unique(np.round(points2, 12), axis=0)
    if len(pts) < 3:
        return 0.0
    try:
        hull = pts[ConvexHull(pts).vertices]
    except QhullError:
        return 0.0
    best = math.inf
    for k in range(len(hull)):
        p, q = hull[k], hull[(k + 1) % len(hull)]
        d = q - p
        length = float(np.hypot(d[0], d[1]))
        if length <= 0:
            continue
        nrm = np.array([-d[1], d[0]]) / length
        best = min(best, float(np.max(np.abs((hull - p) @ nrm))))
    return best if math.isfinite(best) else 0.0


def _plane_frame(normal: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    helper = np.array([1.0, 0.0, 0.0]) if abs(normal[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(normal, helper)
    u /= np.linalg.norm(u)
    return u, np.cross(normal, u)


def thread_match(d_mm: float) -> str | None:
    """'M<D>' when d_mm is the tap drill D - P of an ISO 261 coarse thread M1.6 to M36 (within THREAD_TOL_MM: the
    common M12 drill 10.2 matches 12 - 1.75 = 10.25), else None."""
    for nominal, pitch in ISO_261_COARSE.items():
        if abs(d_mm - (nominal - pitch)) <= THREAD_TOL_MM + 1e-9:
            return f"M{nominal:g}"
    return None


def _straight(lk: Link, gr: Graph) -> bool:
    """A link along a straight line: a B-rep line edge, or (meshes) boundary points all within tolerance of the
    line through its two farthest points."""
    if lk.kind == "line":
        return True
    if lk.kind != "other" or len(lk.points) < 2:
        return False
    pts = lk.points
    a = pts[int(np.argmin(pts @ (pts[-1] - pts[0])))]
    b = pts[int(np.argmax(pts @ (pts[-1] - pts[0])))]
    d = b - a
    n = float(np.linalg.norm(d))
    if n <= gr.tol_mm:
        return False
    rel = pts - a
    off = rel - np.outer(rel @ (d / n), d / n)
    return float(np.linalg.norm(off, axis=1).max()) <= max(10.0 * gr.tol_mm, 1e-6 * n)


def _direction(lk: Link) -> np.ndarray | None:
    """The unit direction of a straight link (its extreme points)."""
    pts = lk.points
    if len(pts) < 2:
        return None
    d = pts[-1] - pts[0]
    far = pts[int(np.argmax(np.linalg.norm(pts - pts[0], axis=1)))] - pts[0]
    d = far if float(np.linalg.norm(far)) > float(np.linalg.norm(d)) else d
    n = float(np.linalg.norm(d))
    return None if n <= 0 else d / n


# --- recognisers -----------------------------------------------------------------------------------------------------


@dataclass
class Features:
    holes: list[dict[str, Any]] = field(default_factory=list)
    fillets: list[dict[str, Any]] = field(default_factory=list)
    chamfers: list[dict[str, Any]] = field(default_factory=list)
    pockets: list[dict[str, Any]] = field(default_factory=list)
    bosses: list[dict[str, Any]] = field(default_factory=list)
    ribs: list[dict[str, Any]] = field(default_factory=list)
    slots: list[dict[str, Any]] = field(default_factory=list)
    used: set[int] = field(default_factory=set)


def recognize(gr: Graph) -> Features:
    """Every feature kind, in an order that keeps a face in one feature: holes, pockets, slots, bosses, ribs,
    fillets, chamfers."""
    out = Features()
    hole_faces = _holes(gr, out)
    _pockets(gr, out, hole_faces)
    _slots(gr, out)
    _bosses(gr, out)
    _ribs(gr, out)
    _fillets(gr, out)
    _chamfers(gr, out)
    return out


def _is_hole_part(f: Face) -> bool:
    return f.type in ("cyl", "cone") and f.convex is False and (f.span_deg or 0.0) >= FULL_TURN_DEG


def _holes(gr: Graph, out: Features) -> set[int]:
    """Stacks of coaxial full concave cylinders and cones, joined directly or through planar steps normal to the
    axis (counterbore floors). The smallest cylinder is the bore; a wider cylinder or a cone at an open end is a
    counterbore or a countersink. An end is open when a convex link leaves the stack there."""
    faces = gr.faces
    parts = sorted(i for i, f in faces.items() if _is_hole_part(f))
    parent = {i: i for i in parts}

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[max(ri, rj)] = min(ri, rj)

    steps: dict[int, list[int]] = {}
    for i in parts:
        for j, _ in gr.links(i):
            if j in parent and _coaxial(faces[i], faces[j], gr):
                union(i, j)
            elif _is_step(faces[j], faces[i], gr):
                steps.setdefault(j, []).append(i)
    step_of: dict[int, int] = {}
    for p, members in steps.items():
        members = sorted(set(members))
        coax = [m for m in members if _coaxial(faces[members[0]], faces[m], gr)]
        if len(coax) >= 2:
            for m in coax[1:]:
                union(coax[0], m)
            step_of[p] = find(coax[0])
    stacks: dict[int, list[int]] = {}
    for i in parts:
        stacks.setdefault(find(i), []).append(i)
    used: set[int] = set()
    rows = []
    for root, members in stacks.items():
        floors = [p for p, r in step_of.items() if find(r) == root]
        row = _hole_row(gr, members, floors)
        if row is None:
            continue
        rows.append(row)
        used.update(members)
        used.update(floors)
    rows.sort(key=lambda r: r["_key"])
    for r in rows:
        r.pop("_key")
    out.holes = rows
    out.used |= used
    return used


def _is_step(plane: Face, part: Face, gr: Graph) -> bool:
    """A planar face normal to a hole part's axis (a counterbore floor when it joins two coaxial parts)."""
    if plane.type != "plane" or plane.normal is None or part.axis is None:
        return False
    return _parallel(plane.normal, part.axis, gr.angle_tol_deg)


def _hole_row(gr: Graph, members: list[int], floors: list[int]) -> dict[str, Any] | None:
    """One hole: the bore (smallest cylinder), its depth, whether both ends open, a counterbore [d, depth] and a
    countersink [d, angle] at an open end, and the matching thread. An end opens through a convex sharp link out of
    the stack, or through a rounded rim (a convex blend joined smoothly to the stack, e.g. a deburring fillet),
    whose far side then bounds the depth."""
    faces = gr.faces
    cyls = [m for m in members if faces[m].type == "cyl"]
    if not cyls:
        return None
    bore = min(cyls, key=lambda m: (faces[m].radius or math.inf, m))
    axis, origin = faces[bore].axis, faces[bore].axis_point
    if axis is None or origin is None:
        return None
    spans = {m: _axial(faces[m], origin, axis) for m in members}
    t_lo = min(s[0] for s in spans.values())
    t_hi = max(s[1] for s in spans.values())
    near = 10.0 * gr.tol_mm
    group = set(members) | set(floors)
    open_lo = open_hi = False
    ext_lo, ext_hi = t_lo, t_hi  # the hole's extent including rounded rims
    for m in members:
        for j, lk in gr.links(m):
            if j in group:
                continue
            if lk.convex is True and not _smooth(lk, gr):
                t = (lk.points - origin) @ axis
                open_lo |= float(t.min()) <= t_lo + near
                open_hi |= float(t.max()) >= t_hi - near
            elif _smooth(lk, gr) and faces[j].convex is True and faces[j].type != "plane":
                # a rounded rim (a convex blend, smooth to the bore) opens the hole onto the face beyond it
                lo_j, hi_j = _axial(faces[j], origin, axis)
                if lo_j <= t_lo + near:
                    open_lo, ext_lo = True, min(ext_lo, lo_j)
                if hi_j >= t_hi - near:
                    open_hi, ext_hi = True, max(ext_hi, hi_j)
    r_bore = float(faces[bore].radius or 0.0)
    open_ends = [e for e, is_open in ((t_lo, open_lo), (t_hi, open_hi)) if is_open]
    cbore = csk = None
    for m in members:
        f = faces[m]
        lo, hi = spans[m]
        if m == bore or not any(abs(lo - e) <= near or abs(hi - e) <= near for e in open_ends):
            continue
        if f.type == "cyl" and (f.radius or 0.0) > r_bore + gr.tol_mm:
            if cbore is None or 2.0 * float(f.radius or 0.0) > cbore[0]:
                cbore = [2.0 * float(f.radius or 0.0), hi - lo]
        elif f.type == "cone" and f.half_angle is not None:
            radial = f.points - origin
            radial = radial - np.outer(radial @ axis, axis)
            csk = [2.0 * float(np.linalg.norm(radial, axis=1).max()), 2.0 * float(f.half_angle)]
    through = open_lo and open_hi
    if through or not (open_lo or open_hi):
        depth = ext_hi - ext_lo
    elif open_hi:  # blind from the top: down to the end of the deepest cylinder (a drill point not counted)
        depth = ext_hi - min(spans[m][0] for m in cyls)
    else:
        depth = max(spans[m][1] for m in cyls) - ext_lo
    d = 2.0 * r_bore
    mid = np.asarray(origin) + axis * ((t_lo + t_hi) / 2.0)
    return {
        "ref": gr.name(bore),
        "d_mm": d,
        "depth_mm": depth,
        "through": bool(through),
        "cbore": cbore,
        "csk": csk,
        "thread_match": thread_match(d),
        "_key": tuple(round(float(x), 6) for x in mid),
    }


def _axial(f: Face, origin: np.ndarray, axis: np.ndarray) -> tuple[float, float]:
    """The extent of a face along an axis through origin."""
    t = (f.points - origin) @ axis
    return float(t.min()), float(t.max())


def _is_blend(f: Face) -> bool:
    """A fillet surface: a torus or a cylinder that is no full turn."""
    return f.type == "torus" or (f.type == "cyl" and (f.span_deg or 0.0) < FULL_TURN_DEG)


def _pockets(gr: Graph, out: Features, hole_faces: set[int]) -> None:
    """Planar floors whose every link (holes in the floor apart) leads into the pocket: concave to a wall, or smooth
    into a concave blend that rounds the floor into its walls. The side faces are gathered from the floor through
    concave links, smooth links into concave blends, and from a blend smoothly on to the wall it rounds into; the
    pocket must open outward (a side face with a convex link, or a smooth one to a convex blend, out of the pocket),
    so closed voids are no pockets. refs = the floor and its walls (blends that round them stay fillets); depth = the
    side faces' height above the floor along its normal; min_width = the smallest caliper width of the side faces
    seen along the floor normal (the pocket's outline, not the floor shrunk by its fillets)."""
    faces = gr.faces
    rows = []
    for i in sorted(faces):
        f = faces[i]
        if f.type != "plane" or f.normal is None or i in out.used:
            continue
        first: list[int] = []
        ok = True
        for j, lk in gr.links(i):
            if j in hole_faces:
                continue
            if (lk.convex is False and not _smooth(lk, gr)) or (_smooth(lk, gr) and faces[j].convex is False):
                first.append(j)
            else:
                ok = False
                break
        if not ok or not first:
            continue
        sides = _pocket_sides(gr, i, first, hole_faces)
        inside = {i, *sides}
        if not sides or not any(
            _leaves(gr, lk, k) for w in sides for k, lk in gr.links(w) if k not in inside | hole_faces
        ):
            continue  # a closed void: no side face reaches the outside
        n = f.normal
        base = float(f.centroid @ n)
        depth = max(float((faces[w].points @ n).max()) - base for w in sides)
        if depth <= gr.tol_mm:
            continue
        walls = [w for w in sorted(sides) if not (_is_blend(faces[w]) and faces[w].convex is False)]
        if not walls:
            continue
        u, v = _plane_frame(n)
        pts = np.concatenate([faces[w].points for w in sorted(sides)])
        rows.append(
            {
                "refs": [gr.name(i)] + [gr.name(w) for w in walls],
                "depth_mm": depth,
                "min_width_mm": _min_caliper(np.column_stack([pts @ u, pts @ v])),
                "_used": [i, *walls],
            }
        )
    for r in rows:
        out.used.update(r.pop("_used"))
    out.pockets = rows


def _leaves(gr: Graph, lk: Link, k: int) -> bool:
    """A link out of a pocket's side face onto its rim: convex and sharp, or smooth into a convex blend."""
    return (lk.convex is True and not _smooth(lk, gr)) or (_smooth(lk, gr) and gr.face(k).convex is True)


def _pocket_sides(gr: Graph, floor: int, first: list[int], hole_faces: set[int], limit: int = 400) -> set[int]:
    """The side faces of a pocket: from the floor's first ring through concave sharp links and smooth links into
    concave blends, and out of a concave blend smoothly onto the face it rounds into (not a convex blend: that is the
    rim). Empty when the region grows past `limit` faces (no pocket)."""
    faces = gr.faces
    sides: set[int] = set()
    queue = list(first)
    while queue:
        w = queue.pop()
        if w in sides or w == floor or w in hole_faces:
            continue
        sides.add(w)
        if len(sides) > limit:
            return set()
        fw = faces[w]
        out_of_blend = fw.convex is False and _is_blend(fw)
        for k, lk in gr.links(w):
            if k in sides or k == floor or k in hole_faces:
                continue
            concave = lk.convex is False and not _smooth(lk, gr)
            into_blend = _smooth(lk, gr) and (
                faces[k].convex is False or (out_of_blend and faces[k].convex is not True)
            )
            if concave or into_blend:
                queue.append(k)
    return sides


def _slots(gr: Graph, out: Features) -> None:
    """Two parallel planar walls facing each other, closed by two concave half-cylinders tangent to both (round
    ends) or two planar ends meeting both along concave links. width = the wall distance; length = the end axes'
    distance + width (round ends) or the end planes' distance."""
    faces = gr.faces
    planes = sorted(i for i, f in faces.items() if f.type == "plane" and f.normal is not None and i not in out.used)
    rows = []
    taken: set[int] = set()
    for a_i, a in enumerate(planes):
        fa = faces[a]
        for b in planes[a_i + 1 :]:
            fb = faces[b]
            if a in taken or b in taken or not _anti(fa.normal, fb.normal, gr.angle_tol_deg):  # type: ignore[arg-type]
                continue
            width = float(fa.normal @ (fb.centroid - fa.centroid))  # type: ignore[operator]
            if width <= gr.tol_mm:
                continue  # facing away (a rib or a wall) or coplanar
            ends_a = {j: lk for j, lk in gr.links(a)}
            ends_b = {j: lk for j, lk in gr.links(b)}
            common = sorted(set(ends_a) & set(ends_b) - out.used)
            round_ends = [
                j
                for j in common
                if faces[j].type == "cyl"
                and faces[j].convex is False
                and _smooth(ends_a[j], gr)
                and _smooth(ends_b[j], gr)
                and abs(2.0 * float(faces[j].radius or 0.0) - width) <= max(10 * gr.tol_mm, 1e-6 * width)
            ]
            flat_ends = [
                j
                for j in common
                if faces[j].type == "plane"
                and faces[j].normal is not None
                and ends_a[j].convex is False
                and ends_b[j].convex is False
                and abs(float(faces[j].normal @ fa.normal)) < math.sin(math.radians(gr.angle_tol_deg))  # type: ignore[operator]
            ]
            if len(round_ends) == 2:
                e0, e1 = (faces[j] for j in round_ends)
                gap = e1.axis_point - e0.axis_point  # type: ignore[operator]
                gap = gap - (gap @ fa.normal) * fa.normal - (gap @ e0.axis) * e0.axis  # type: ignore[operator]
                length = float(np.linalg.norm(gap)) + width
                ends = round_ends
            elif len(flat_ends) == 2:
                e0, e1 = (faces[j] for j in flat_ends)
                length = abs(float(e0.normal @ (e1.centroid - e0.centroid)))  # type: ignore[operator]
                ends = flat_ends
            else:
                continue
            rows.append({"ref": gr.name(a), "width_mm": width, "length_mm": length})
            taken.update([a, b, *ends])
    out.used |= taken
    out.slots = rows


def _bosses(gr: Graph, out: Features) -> None:
    """A full convex cylinder capped by a planar face normal to its axis (convex link) and standing on a planar
    face normal to its axis (concave link). d = 2 r, h = the distance between the cap and the base planes."""
    faces = gr.faces
    rows = []
    for i in sorted(faces):
        f = faces[i]
        if f.type != "cyl" or f.convex is not True or (f.span_deg or 0.0) < FULL_TURN_DEG or i in out.used:
            continue
        caps, bases = [], []
        for j, lk in gr.links(i):
            h = faces[j]
            if h.type != "plane" or h.normal is None or not _parallel(h.normal, f.axis, gr.angle_tol_deg):  # type: ignore[arg-type]
                continue
            if lk.convex is True and not _smooth(lk, gr):
                caps.append(j)
            elif lk.convex is False and not _smooth(lk, gr):
                bases.append(j)
        pairs = [(c, b) for c in caps for b in bases if float(faces[c].normal @ faces[b].normal) > 0]  # type: ignore[operator]
        if not pairs:
            continue
        cap, base = pairs[0]
        n = faces[cap].normal
        height = abs(float(n @ (faces[cap].centroid - faces[base].centroid)))  # type: ignore[operator]
        rows.append({"ref": gr.name(i), "d_mm": 2.0 * float(f.radius or 0.0), "h_mm": height})
        out.used.update([i, cap])
    out.bosses = rows


def _ribs(gr: Graph, out: Features) -> None:
    """Two parallel planar faces facing away from each other, closer than half their height, joined by a top face
    (convex links) and standing on a base face (concave links). thickness = their distance, height = top to base,
    length = their extent along the rib."""
    faces = gr.faces
    planes = sorted(i for i, f in faces.items() if f.type == "plane" and f.normal is not None and i not in out.used)
    rows = []
    taken: set[int] = set()
    for a_i, a in enumerate(planes):
        fa = faces[a]
        for b in planes[a_i + 1 :]:
            fb = faces[b]
            if a in taken or b in taken or not _anti(fa.normal, fb.normal, gr.angle_tol_deg):  # type: ignore[arg-type]
                continue
            thickness = float(fa.normal @ (fa.centroid - fb.centroid))  # type: ignore[operator]
            if thickness <= gr.tol_mm:
                continue
            la = {j: lk for j, lk in gr.links(a)}
            lb = {j: lk for j, lk in gr.links(b)}
            common = sorted(set(la) & set(lb))
            tops = [
                j
                for j in common
                if faces[j].type == "plane"
                and la[j].convex is True
                and lb[j].convex is True
                and abs(float(faces[j].normal @ fa.normal)) < math.sin(math.radians(gr.angle_tol_deg))  # type: ignore[operator]
            ]
            bases = [
                j
                for j in common
                if faces[j].type == "plane"
                and la[j].convex is False
                and lb[j].convex is False
                and not _smooth(la[j], gr)
            ]
            pairs = [(t, s) for t in tops for s in bases if float(faces[t].normal @ faces[s].normal) > 0]  # type: ignore[operator]
            if not pairs:
                continue
            top, base = pairs[0]
            n_top = faces[top].normal
            height = float(n_top @ (faces[top].centroid - faces[base].centroid))  # type: ignore[operator]
            if not thickness < 0.5 * height:
                continue
            along = np.cross(fa.normal, n_top)  # type: ignore[arg-type]
            along /= np.linalg.norm(along)
            proj = fa.points @ along
            rows.append(
                {
                    "ref": gr.name(top),
                    "thickness_mm": thickness,
                    "height_mm": height,
                    "length_mm": float(proj.max() - proj.min()),
                }
            )
            taken.update([a, b, top])
    out.used |= taken
    out.ribs = rows


def _fillets(gr: Graph, out: Features) -> None:
    """Partial cylinders and tori tangent to at least two faces; concave half-cylinders between two walls facing
    each other are slot ends, not fillets."""
    faces = gr.faces
    rows = []
    for i in sorted(faces):
        f = faces[i]
        if f.type not in ("cyl", "torus") or i in out.used:
            continue
        if f.type == "cyl" and (f.span_deg or 0.0) >= FULL_TURN_DEG:
            continue
        tangent = sorted({j for j, lk in gr.links(i) if _smooth(lk, gr) and j != i})
        if len(tangent) < 2:
            continue
        flat = [faces[j] for j in tangent if faces[j].type == "plane" and faces[j].normal is not None]
        if f.convex is False and len(flat) == 2 and _anti(flat[0].normal, flat[1].normal, gr.angle_tol_deg):  # type: ignore[arg-type]
            continue  # the round end of a slot
        rows.append({"ref": gr.name(i), "r_mm": float(f.radius or 0.0), "convex": f.convex})
        out.used.add(i)
    out.fillets = rows


NARROW = 0.9  # a bevel is narrower than this fraction of the wider face it replaces the edge of


def _chamfers(gr: Graph, out: Features) -> None:
    """Planar bevels: a plane joined to two planar faces along straight, parallel convex links that turn by less
    than 90 deg (and more than the tangent limit), whose two turns add up to the angle between those faces (the bevel
    replaces their common edge), and narrower than NARROW x the wider of them. A candidate whose neighbour across a
    bevel link is a candidate too (every side of a regular prism) is no chamfer. angle = the turn to the larger
    neighbour; width = the setback on it: the distance from the bevel's link on that face to the line where the two
    faces would meet (what part.chamfer's distance_mm sets: a 2 x 45 deg chamfer, 2 sqrt 2 wide, reads 2)."""
    faces = gr.faces
    cands: dict[int, tuple[float, float, int, int]] = {}
    for i in sorted(faces):
        f = faces[i]
        if f.type != "plane" or f.normal is None or i in out.used:
            continue
        links = [
            (j, lk)
            for j, lk in gr.links(i)
            if j != i
            and lk.convex is True
            and gr.smooth_deg <= lk.dihedral <= 90.0 - gr.angle_tol_deg
            and faces[j].type == "plane"
            and faces[j].normal is not None
            and _straight(lk, gr)
        ]
        for k, (j1, l1) in enumerate(links):
            got = next((b for j2, l2 in links[k + 1 :] if (b := _bevel(gr, j1, l1, j2, l2)) is not None), None)
            if got is not None:
                cands[i] = got
                break
    rows = []
    for i, (angle, width, j1, j2) in sorted(cands.items()):
        if j1 in cands or j2 in cands:
            continue
        rows.append({"ref": gr.name(i), "angle_deg": angle, "width_mm": width})
        out.used.add(i)
    out.chamfers = rows


def _bevel(gr: Graph, j1: int, l1: Link, j2: int, l2: Link) -> tuple[float, float, int, int] | None:
    """(angle to the larger neighbour, setback on it, j1, j2) when the face between links l1 (to j1) and l2 (to j2)
    is a bevel of their common edge (see _chamfers), else None."""
    faces = gr.faces
    if j1 == j2:
        return None
    d1, d2 = _direction(l1), _direction(l2)
    if d1 is None or d2 is None or not _parallel(d1, d2, gr.angle_tol_deg):
        return None
    f1, f2 = faces[j1], faces[j2]
    n1, n2 = f1.normal, f2.normal
    if n1 is None or n2 is None:
        return None
    between = math.degrees(math.acos(max(-1.0, min(1.0, float(n1 @ n2)))))
    if abs(l1.dihedral + l2.dihedral - between) > 2.0 * gr.angle_tol_deg:
        return None
    m1, m2 = l1.points.mean(axis=0), l2.points.mean(axis=0)
    gap = (m2 - m1) - float((m2 - m1) @ d1) * d1
    if not float(np.linalg.norm(gap)) < NARROW * max(_extent_across(f1, d1), _extent_across(f2, d1)):
        return None
    meet = _plane_meet(f1, f2)
    if meet is None:
        return None
    lk = l1 if f1.area >= f2.area else l2
    q = lk.points.mean(axis=0) - meet[0]
    setback = float(np.linalg.norm(q - float(q @ meet[1]) * meet[1]))
    return float(lk.dihedral), setback, j1, j2


def _extent_across(f: Face, d: np.ndarray) -> float:
    """A planar face's extent within its plane across direction d."""
    if f.normal is None:
        return 0.0
    e = np.cross(f.normal, d)
    n = float(np.linalg.norm(e))
    if n <= 0:
        return 0.0
    proj = f.points @ (e / n)
    return float(proj.max() - proj.min())


def _plane_meet(f1: Face, f2: Face) -> tuple[np.ndarray, np.ndarray] | None:
    """(point, unit direction) of the line where the planes of two planar faces meet; None when parallel."""
    n1, n2 = f1.normal, f2.normal
    if n1 is None or n2 is None:
        return None
    d = np.cross(n1, n2)
    s = float(np.linalg.norm(d))
    if s <= 1e-9:
        return None
    c1, c2, k = float(n1 @ f1.centroid), float(n2 @ f2.centroid), float(n1 @ n2)
    x0 = ((c1 - c2 * k) * n1 + (c2 - c1 * k) * n2) / (1.0 - k * k)
    return x0, d / s
