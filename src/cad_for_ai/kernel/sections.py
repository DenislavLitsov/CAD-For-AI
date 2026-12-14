"""The one planar-section implementation (section 4.10.6) behind sketch.from_section, draw.section,
measure.section, check.laser and view.ascii.

B-rep: the common of the solid and a large planar face on the section plane (BRepAlgoAPI, the same boolean core as
BRepAlgoAPI_Section) gives the section region as faces with true curves: the area is exact (BRepGProp), circle edges
become exact `arcs`, and every edge is also discretised into the `loops` polylines (sagitta <= 0.01 mm, at most 5 deg
per segment). Meshes: Manifold.slice after moving the plane to z = 0 (exact for the polyhedron). One boundary rule
on both kernels: the section is that of the solid's closure, so a face lying in the plane belongs to it (the top
face of a cube at its own height, plane(<planar face>)); on meshes the triangles in the plane are added to the
slice, which alone would be empty at a top face and full at a bottom face. Plane frames:
"xy" / "plane:z=c" origin (0, 0, c), x_dir +x, normal +z; "yz" / "plane:x=c" origin (c, 0, 0), x_dir +y, normal +x;
"xz" / "plane:y=c" origin (0, c, 0), x_dir +x, normal -y (the front view, looking along +y); plane(<planar face>)
origin at the face's area-weighted centroid, normal the outward face normal, x_dir +x for faces parallel to XY,
else local y = +z projected onto the plane and x = y x n (the part.hole face frame).
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.types import Vec3

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.model import Model, Selection

__all__ = ["Section2D", "planar_section", "plane_frame"]

_SAGITTA_MM = 0.01
_MAX_STEP_DEG = 5.0
_AXIS_PLANE = re.compile(r"^\s*plane:\s*([xyz])\s*=\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*$")


@dataclass(frozen=True)
class Section2D:
    """A planar section in plane coordinates: closed loops (outer CCW, holes CW), exact arcs from B-rep input, area.

    From B-rep input `faces` holds the section faces themselves (OCCT TopoDS_Face, in model space): curves other than
    circles (the ellipse of a tilted cylinder, B-splines) are polylines in `loops`, so exact moments, perimeters and
    widths integrate the faces (BRepGProp) instead of computing the section again (core issue fix-measure-a/C2)."""

    plane: tuple[Vec3, Vec3, Vec3]  # origin_mm, x_dir, normal
    loops: list[np.ndarray]  # closed polylines in plane coordinates; outer CCW, holes CW (first point not repeated)
    arcs: list[Mapping[str, Any]]  # exact arcs from B-rep input: {"loop", "span", "c", "r", "a0_deg", "a1_deg"}
    area_mm2: float
    faces: tuple[Any, ...] = ()  # B-rep input: the exact section faces (TopoDS_Face); () for meshes


def _frame(origin: Sequence[float], x_dir: Sequence[float], normal: Sequence[float]) -> tuple[Vec3, Vec3, Vec3]:
    o = np.asarray(origin, dtype=float)
    n = np.asarray(normal, dtype=float)
    n = n / np.linalg.norm(n)
    x = np.asarray(x_dir, dtype=float)
    x = x - np.dot(x, n) * n
    if np.linalg.norm(x) < 1e-9:
        raise CadError("E_PARAM_RANGE", "the plane's x direction is parallel to its normal", "pass another plane")
    x = x / np.linalg.norm(x)

    def t(v: np.ndarray) -> Vec3:
        a, b, c = (float(q) + 0.0 for q in v)
        return (a, b, c)

    return t(o), t(x), t(n)


def face_frame(centroid: Sequence[float], normal: Sequence[float]) -> tuple[Vec3, Vec3, Vec3]:
    """The frame of a planar face (part.hole convention): x = +x for faces parallel to XY, else y = +z projected onto
    the face and x = y x n."""
    n = np.asarray(normal, dtype=float)
    n = n / np.linalg.norm(n)
    if abs(n[2]) > 0.999:
        x = np.array([1.0, 0.0, 0.0])
    else:
        y = np.array([0.0, 0.0, 1.0]) - n[2] * n
        y /= np.linalg.norm(y)
        x = np.cross(y, n)
    return _frame(centroid, x, n)


def plane_frame(model: Model | None, plane: Selection | str, *, ctx: Ctx | None = None) -> tuple[Vec3, Vec3, Vec3]:
    """(origin_mm, x_dir, normal) of a plane spec: "xy", "yz", "xz", "plane:z=5", "plane(<planar face selector>)" or
    a plane Selection (geometry origin_mm, normal, optional x_dir)."""
    if isinstance(plane, str):
        text = plane.strip()
        if text == "xy":
            return _frame((0, 0, 0), (1, 0, 0), (0, 0, 1))
        if text == "yz":
            return _frame((0, 0, 0), (0, 1, 0), (1, 0, 0))
        if text == "xz":
            return _frame((0, 0, 0), (1, 0, 0), (0, -1, 0))
        m = _AXIS_PLANE.match(text)
        if m:
            axis, value = m.group(1), float(m.group(2))
            if axis == "z":
                return _frame((0, 0, value), (1, 0, 0), (0, 0, 1))
            if axis == "x":
                return _frame((value, 0, 0), (0, 1, 0), (1, 0, 0))
            return _frame((0, value, 0), (1, 0, 0), (0, -1, 0))
        if model is None:
            raise CadError("E_REF_SYNTAX", f"not a plane: {plane!r}", "use xy, yz, xz, plane:z=5 or plane(<face>)")
        from cad_for_ai.kernel.select import select

        plane = select(model, text, ctx=ctx)
    sel = plane
    if getattr(sel, "kind", None) != "plane":
        raise CadError(
            "E_PARAM_TYPE",
            f"a {getattr(sel, 'kind', type(sel).__name__)} selection is not a plane",
            "use xy, yz, xz, plane:z=5 or plane(<planar face>)",
        )
    geo = sel.geometry
    if "x_dir" in geo:
        return _frame(geo["origin_mm"], geo["x_dir"], geo["normal"])
    return face_frame(geo["origin_mm"], geo["normal"])


def planar_section(model: Model, plane: Selection | str, *, ctx: Ctx | None = None) -> Section2D:
    """B-rep: BRepAlgoAPI section of solid() with true arcs; meshes: Manifold.slice after moving the plane to z
    (exact). Both are sections of the solid's closure: a face lying in the plane is part of the section. An empty
    section has no loops and area 0."""
    frame = plane_frame(model, plane, ctx=ctx)
    kind = model.kind
    if kind == "brep":
        return _brep_section(model, frame)
    if kind == "mesh":
        return _mesh_section(model, frame)
    if kind == "surface":
        raise CadError(
            "E_KERNEL_MISMATCH",
            "open surfaces have no planar section region",
            "repair the surface into a solid with mesh.repair",
        )
    raise CadError(
        "E_KERNEL_MISMATCH",
        f"planar sections need a brep or mesh model, not {kind}",
        "section the parts of an assembly one by one, or convert the model with model.convert",
    )


def _to_plane(points: np.ndarray, frame: tuple[Vec3, Vec3, Vec3]) -> np.ndarray:
    o, x, n = (np.asarray(v, dtype=float) for v in frame)
    y = np.cross(n, x)
    d = np.atleast_2d(points) - o
    return np.column_stack([d @ x, d @ y])


def _signed_area(p: np.ndarray) -> float:
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y))


def _mesh_section(model: Model, frame: tuple[Vec3, Vec3, Vec3]) -> Section2D:
    o, x, n = (np.asarray(v, dtype=float) for v in frame)
    y = np.cross(n, x)
    rot = np.vstack([x, y, n])
    m34 = np.hstack([rot, (-rot @ o)[:, None]])
    moved = model.manifold.transform(m34)  # type: ignore[attr-defined]
    cs = _with_faces_on_plane(moved, moved.slice(0.0))
    loops = [np.asarray(p, dtype=float) for p in cs.to_polygons() if len(p) >= 3]
    return Section2D(plane=frame, loops=loops, arcs=[], area_mm2=float(cs.area()))


def _with_faces_on_plane(moved: Any, cs: Any) -> Any:
    """The section of the solid's closure: Manifold.slice at z = 0 plus the triangles lying in z = 0 (within 1e-9 x
    the model size), as the B-rep common includes a face on the plane. Manifold.slice alone returns nothing at a top
    face and the full face at a bottom face; with this both give the face, like the B-rep path."""
    import manifold3d

    mm = moved.to_mesh64()
    verts = np.asarray(mm.vert_properties, dtype=float)[:, :3]
    if len(verts) == 0:
        return cs
    eps = 1e-9 * max(1.0, float(np.linalg.norm(verts.max(axis=0) - verts.min(axis=0))))
    on = np.abs(verts[:, 2]) <= eps
    if not on.any():
        return cs
    tris = np.asarray(mm.tri_verts, dtype=np.int64).reshape(-1, 3)
    flat = tris[on[tris].all(axis=1)]
    if len(flat) == 0:
        return cs
    pts = verts[:, :2][flat]  # (k, 3 corners, 2)
    e1, e2 = pts[:, 1] - pts[:, 0], pts[:, 2] - pts[:, 0]
    twice_area = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
    keep = np.abs(twice_area) > 0
    pts, twice_area = pts[keep], twice_area[keep]
    if len(pts) == 0:
        return cs
    pts[twice_area < 0] = pts[twice_area < 0][:, ::-1]  # every triangle counter-clockwise: non_zero = their union
    faces = manifold3d.CrossSection.non_zero([np.ascontiguousarray(p) for p in pts])
    return faces if cs.is_empty() else cs + faces


def _brep_section(model: Model, frame: tuple[Vec3, Vec3, Vec3]) -> Section2D:
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pln, gp_Pnt
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_FACE, TopAbs_WIRE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    from cad_for_ai.kernel.brep import _bbox

    solid = model.solid()  # type: ignore[attr-defined]
    o, x, n = frame
    lo, hi = _bbox(solid)
    centre = 0.5 * (np.asarray(lo) + np.asarray(hi))
    half = math.dist(lo, hi) + float(np.linalg.norm(centre - np.asarray(o))) + 1.0
    pln = gp_Pln(gp_Ax3(gp_Pnt(*o), gp_Dir(*n), gp_Dir(*x)))
    big = BRepBuilderAPI_MakeFace(pln, -half, half, -half, half).Face()
    common = BRepAlgoAPI_Common(solid, big)
    if not common.IsDone():
        raise CadError("E_GEOM_OP_FAILED", "the planar section failed", "check the model with part.heal")
    result = common.Shape()
    loops: list[np.ndarray] = []
    arcs: list[dict[str, Any]] = []
    area = 0.0
    ex = TopExp_Explorer(result, TopAbs_FACE)
    faces = []
    while ex.More():
        faces.append(TopoDS.Face(ex.Current()))
        ex.Next()
    for face in faces:
        props = GProp_GProps()
        BRepGProp.SurfaceProperties_s(face, props)
        area += float(props.Mass())
        outer = BRepTools.OuterWire_s(face)
        wex = TopExp_Explorer(face, TopAbs_WIRE)
        while wex.More():
            wire = TopoDS.Wire(wex.Current())
            is_outer = wire.IsSame(outer)
            _add_loop(wire, face, frame, is_outer, loops, arcs)
            wex.Next()
    return Section2D(plane=frame, loops=loops, arcs=arcs, area_mm2=area, faces=tuple(faces))


def _add_loop(
    wire: Any,
    face: Any,
    frame: tuple[Vec3, Vec3, Vec3],
    outer: bool,
    loops: list[np.ndarray],
    arcs: list[dict[str, Any]],
) -> None:
    from OCP.BRepTools import BRepTools_WireExplorer
    from OCP.TopAbs import TopAbs_REVERSED

    steps: list[tuple[Any, bool]] = []
    wex = BRepTools_WireExplorer(wire, face)
    while wex.More():
        e = wex.Current()
        steps.append((e, e.Orientation() != TopAbs_REVERSED))
        wex.Next()
    if not steps:
        return
    pts, spans = _discretise(steps, frame)
    want_ccw = outer
    if (_signed_area(pts) > 0) != want_ccw:
        steps = [(e, not fwd) for e, fwd in reversed(steps)]
        pts, spans = _discretise(steps, frame)
    k = len(loops)
    loops.append(pts)
    for span in spans:
        span["loop"] = k
        arcs.append(span)


def _discretise(steps: list[tuple[Any, bool]], frame: tuple[Vec3, Vec3, Vec3]) -> tuple[np.ndarray, list[dict]]:
    """The loop polyline (first point not repeated) and the exact arcs with their point spans."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line

    from cad_for_ai.kernel.brep import _vec

    o, xd, nd = (np.asarray(v, dtype=float) for v in frame)
    yd = np.cross(nd, xd)
    pts: list[np.ndarray] = []
    spans: list[dict[str, Any]] = []
    for edge, forward in steps:
        ad = BRepAdaptor_Curve(edge)
        u0, u1 = float(ad.FirstParameter()), float(ad.LastParameter())
        kind = ad.GetType()
        if kind == GeomAbs_Line:
            params = [u0, u1]
        elif kind == GeomAbs_Circle:
            r = float(ad.Circle().Radius())
            step = min(math.radians(_MAX_STEP_DEG), 2 * math.acos(max(-1.0, 1 - _SAGITTA_MM / r)) if r > 0 else 1.0)
            k = max(2, math.ceil(abs(u1 - u0) / step - 1e-9))  # a 90 deg arc in 5 deg steps is 18, also after a load
            params = list(np.linspace(u0, u1, k + 1))
        else:
            disc = GCPnts_QuasiUniformDeflection(ad, _SAGITTA_MM, u0, u1)
            params = [disc.Parameter(i) for i in range(1, disc.NbPoints() + 1)] if disc.IsDone() else [u0, u1]
        if not forward:
            params = params[::-1]
        p3 = np.array([_vec(ad.Value(t)) for t in params])
        p2 = np.column_stack([(p3 - o) @ xd, (p3 - o) @ yd])
        start = len(pts)
        pts.extend(p2[:-1])  # the last point is the next edge's first
        if kind == GeomAbs_Circle:
            circ = ad.Circle()
            c3 = _vec(circ.Location())
            c2 = np.array([(c3 - o) @ xd, (c3 - o) @ yd])
            a0 = math.degrees(math.atan2(p2[0, 1] - c2[1], p2[0, 0] - c2[0]))
            sweep = math.degrees(u1 - u0)
            # the circle's own sense in plane coordinates: its axis along +normal is counter-clockwise
            sense = 1.0 if float(np.dot(_vec(circ.Axis().Direction()), nd)) > 0 else -1.0
            if not forward:
                sense = -sense
            spans.append(
                {
                    "span": [start, start + len(p2) - 1],
                    "c": [float(c2[0]) + 0.0, float(c2[1]) + 0.0],
                    "r": float(circ.Radius()),
                    "a0_deg": a0,
                    "a1_deg": a0 + sense * sweep,
                }
            )
    arr = np.array(pts) if pts else np.zeros((0, 2))
    n = len(arr)
    for s in spans:  # spans ending at the closing point wrap to index 0, written as len(loop)
        s["span"] = [s["span"][0], min(s["span"][1], n)]
    return arr, spans
