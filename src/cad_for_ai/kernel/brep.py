"""B-rep kernel (section 4.10.4): OpenCascade shapes with history-based face names; OCP and build123d are imported
inside methods only.

Face ids are the order of TopExp.MapShapes_s(shape, TopAbs_FACE, map), 0-based; edge ids the same order of the
non-degenerate edges; vertex ids the order of the vertices. After each operation the adapter reads the result's
ShapeHistory: untouched and modified faces inherit their name, faces generated from a sub-shape S get
"<feature>.<role>[<name of S>]", removed faces drop their name (kernel.carry then reports W_TAG_LOST / W_INTENT_LOST
for tags and intents that depended on it), faces without history get geometric role rules, then
"<feature>.face~k". A name that ends up on several faces is numbered "~1", "~2", ... by area-weighted centroid (x,
then y, then z, rounded to 1e-6 mm). The numbers stay as they were when every face of the name comes over one to one:
an edit elsewhere, a move, a turn or a mirror renames nothing. kernel.trace is told which face became which.

Edges are named by their two adjacent faces (2.6): "a^b" sorted byte-wise, seams "f^f", free edges their stored
name or "f^free", several edges of one face pair "~~k" by midpoint; degenerate edges have no id and no name. Vertices
are named by three face names (a face whose seam ends there is listed twice).

save()/version_hash() use BRepTools.Write_s(shape, stream, False, False, TopTools_FormatVersion_VERSION_1): no
triangles or normals, a fixed format version, and the run-time shape flags (Modified, Checked) normalised, so
identical shapes give identical files and ids whatever the process tessellated or checked before. A loaded model
keeps the bytes it was read from as its canonical text (OCCT prints location matrices with 15 digits, so writing a
re-read rotated location could change its last digit).
"""

from __future__ import annotations

import dataclasses
import io
import math
import re
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal

import numpy as np

from cad_for_ai.core.errors import CadError, register_error, register_finding
from cad_for_ai.core.types import Vec3
from cad_for_ai.kernel.model import (
    EdgeProps,
    FaceProps,
    Model,
    Provenance,
    atomic_write_bytes,
    register_model_kind,
)
from cad_for_ai.kernel.names import Fingerprint, Name, NameTable, edge_name, piece_base, rematch, sort_names
from cad_for_ai.kernel.trace import note, rows

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.core.result import Finding
    from cad_for_ai.kernel.mesh import MeshModel

__all__ = [
    "BrepModel",
    "FaceOrigin",
    "RoleFn",
    "SheetParams",
    "edge_polyline",
    "face_centroid",
    "face_props",
    "placed_shape",
    "unwrap_shape",
]

# Finding codes of BrepModel.check() (domain "solid", B-rep specific names so they never clash with check.solid).
register_finding("SOLID_BREP_INVALID", unit="count", doc="BRepCheck_Analyzer reports an invalid B-rep sub-shape")
register_finding("SOLID_BREP_SELF_INTERSECTION", unit="count", doc="the B-rep intersects itself")
register_finding("SOLID_BREP_SMALL_EDGE", unit="count", doc="a B-rep edge is shorter than its tolerance")
register_finding("SOLID_BREP_INSIDE_OUT", unit="count", doc="a B-rep solid's faces point inwards (negative volume)")
register_error(
    "W_BREP_REORIENTED",
    exit=0,
    fix="check the source of the shape; the geometry is unchanged",
    doc="an inside-out B-rep solid (faces pointing inwards) was turned outward (BrepModel.outward)",
)

_FIX_SHAPE = "pass a TopoDS_Shape, a build123d or CadQuery shape, or a CadQuery Workplane"
_ROUND = 6  # centroid rounding (mm) for ~k and ~~k numbering


@dataclass(frozen=True)
class FaceOrigin:
    """Where a face of an operation's result came from (ShapeHistory)."""

    kind: Literal["untouched", "modified", "generated", "new"]
    from_name: str | None  # source face/edge/vertex name, e.g. "plate.side[e]^plate.side[n]"
    from_kind: Literal["face", "edge", "vertex"] | None


# (face id, TopoDS_Face, origin) -> (role, key); may return None for "no role" (default naming)
RoleFn = Callable[[int, Any, FaceOrigin], tuple[str, str | None]]

_SURFACES = ("inside", "outside", "mid", "neutral")


@dataclass(frozen=True)
class SheetParams:
    """build123d SheetMetalParameters with units in the names; stored in meta["sheet"] with these keys."""

    thickness_mm: float
    bend_radius_mm: float
    k_factor: float
    surface: Literal["inside", "outside", "mid", "neutral"]

    def __post_init__(self) -> None:
        problems = []
        if not float(self.thickness_mm) > 0:
            problems.append(f"thickness_mm must be > 0, not {self.thickness_mm!r}")
        if not float(self.bend_radius_mm) >= 0:
            problems.append(f"bend_radius_mm must be >= 0, not {self.bend_radius_mm!r}")
        if not 0.0 <= float(self.k_factor) <= 1.0:
            problems.append(f"k_factor must lie in [0, 1], not {self.k_factor!r}")
        if self.surface not in _SURFACES:
            problems.append(f"surface must be one of {list(_SURFACES)}, not {self.surface!r}")
        if problems:
            raise CadError("E_PARAM_RANGE", "bad sheet parameters: " + "; ".join(problems), "pass valid sheet values")
        object.__setattr__(self, "thickness_mm", float(self.thickness_mm))
        object.__setattr__(self, "bend_radius_mm", float(self.bend_radius_mm))
        object.__setattr__(self, "k_factor", float(self.k_factor))

    def to_dict(self) -> dict[str, Any]:
        """The meta["sheet"] record."""
        return {
            "thickness_mm": self.thickness_mm,
            "bend_radius_mm": self.bend_radius_mm,
            "k_factor": self.k_factor,
            "surface": self.surface,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> SheetParams:
        """Inverse of to_dict (bend_radius_mm defaults to the thickness, k_factor to 0.5, surface to inside)."""
        t = float(d["thickness_mm"])
        r = d.get("bend_radius_mm")
        return cls(
            thickness_mm=t,
            bend_radius_mm=t if r is None else float(r),
            k_factor=float(d.get("k_factor", 0.5)),
            surface=str(d.get("surface", "inside")),  # type: ignore[arg-type]
        )


# --- OCP helpers -----------------------------------------------------------------------------------------------------


def unwrap_shape(shape: Any) -> Any:
    """The TopoDS_Shape of a TopoDS_Shape, build123d Shape (.wrapped), CadQuery Shape (.wrapped) or Workplane
    (.val().wrapped); E_PARAM_TYPE otherwise."""
    from OCP.TopoDS import TopoDS_Shape

    if isinstance(shape, TopoDS_Shape):
        out = shape
    elif isinstance(getattr(shape, "wrapped", None), TopoDS_Shape):
        out = shape.wrapped
    elif callable(getattr(shape, "val", None)) and isinstance(getattr(shape.val(), "wrapped", None), TopoDS_Shape):
        out = shape.val().wrapped
    else:
        raise CadError("E_PARAM_TYPE", f"not a B-rep shape: {type(shape).__name__}", _FIX_SHAPE)
    if out.IsNull():
        raise CadError("E_GEOM_EMPTY", "the B-rep shape is null", "check the operation that produced it")
    return out


def _inside_out(solid: Any) -> bool:
    """True when a closed solid's faces point inwards: the point at infinity classifies as inside (the test
    BRepLib::OrientClosedSolid uses); such a solid has a negative volume."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN

    try:
        classifier = BRepClass3d_SolidClassifier(solid)
        classifier.PerformInfinitePoint(1e-7)
        return bool(classifier.State() == TopAbs_IN)
    except Exception:  # noqa: BLE001 - an unclassifiable (open, invalid) solid is left to check()
        return False


def _outward(shape: Any) -> tuple[Any, int]:
    """(the shape with its inside-out solids reversed, how many were): a solid, or the solids among a compound's
    direct children. Other shapes are returned as they are (check() reports deeper ones)."""
    from OCP.BRep import BRep_Builder
    from OCP.TopAbs import TopAbs_COMPOUND, TopAbs_SOLID
    from OCP.TopoDS import TopoDS_Compound, TopoDS_Iterator

    kind = shape.ShapeType()
    if kind == TopAbs_SOLID:
        return (shape.Reversed(), 1) if _inside_out(shape) else (shape, 0)
    if kind != TopAbs_COMPOUND:
        return shape, 0
    children = []
    it = TopoDS_Iterator(shape)
    while it.More():
        children.append(it.Value())
        it.Next()
    flipped = [c.ShapeType() == TopAbs_SOLID and _inside_out(c) for c in children]
    if not any(flipped):
        return shape, 0
    builder = BRep_Builder()
    out = TopoDS_Compound()
    builder.MakeCompound(out)
    for child, flip in zip(children, flipped):
        builder.Add(out, child.Reversed() if flip else child)
    return out, sum(flipped)


def _imap(shape: Any, kind: Any) -> Any:
    from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as IndexedMap
    from OCP.TopExp import TopExp

    m = IndexedMap()
    TopExp.MapShapes_s(shape, kind, m)
    return m


def _vec(v: Any) -> np.ndarray:
    return np.array([v.X(), v.Y(), v.Z()], dtype=float)


def _clean(v: Iterable[float], eps: float = 1e-12) -> Vec3:
    a, b, c = (0.0 if abs(float(x)) < eps else float(x) + 0.0 for x in v)
    return (a, b, c)


def _unit(v: np.ndarray) -> np.ndarray | None:
    n = float(np.linalg.norm(v))
    return None if n < 1e-300 else v / n


def _sign_normalised(v: np.ndarray) -> np.ndarray:
    """Axes have no sign: make the largest-magnitude component positive."""
    i = int(np.argmax(np.abs(v)))
    return -v if v[i] < 0 else v


def _centroid_key(c: Sequence[float]) -> tuple[float, float, float]:
    x, y, z = (round(float(t), _ROUND) + 0.0 for t in c)
    return (x, y, z)


class _Topo:
    """Faces, non-degenerate edges, vertices and their adjacency for one shape (cached per model)."""

    def __init__(self, shape: Any) -> None:
        from OCP.BRep import BRep_Tool
        from OCP.collections import IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher as DMap
        from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as IndexedMap
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
        from OCP.TopExp import TopExp
        from OCP.TopoDS import TopoDS

        self.shape = shape
        self.face_map = _imap(shape, TopAbs_FACE)
        self.faces = [TopoDS.Face(self.face_map.FindKey(i)) for i in range(1, self.face_map.Extent() + 1)]
        all_edges = _imap(shape, TopAbs_EDGE)
        self.edges = []
        self.edge_map = IndexedMap()
        for i in range(1, all_edges.Extent() + 1):
            e = TopoDS.Edge(all_edges.FindKey(i))
            if not BRep_Tool.Degenerated_s(e):
                self.edges.append(e)
                self.edge_map.Add(e)
        self.vertex_map = _imap(shape, TopAbs_VERTEX)
        self.vertices = [TopoDS.Vertex(self.vertex_map.FindKey(i)) for i in range(1, self.vertex_map.Extent() + 1)]
        ef = DMap()
        TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, ef)
        self.edge_faces: list[list[int]] = []
        for e in self.edges:
            ids = [self.face_map.FindIndex(f) - 1 for f in ef.FindFromKey(e)] if ef.Contains(e) else []
            self.edge_faces.append([i for i in ids if i >= 0])
        self._vertex_faces: list[list[int]] | None = None
        self._vertex_edges: list[list[int]] | None = None

    def face_id(self, f: Any) -> int:
        return self.face_map.FindIndex(f) - 1

    def edge_id(self, e: Any) -> int:
        return self.edge_map.FindIndex(e) - 1

    def vertex_id(self, v: Any) -> int:
        return self.vertex_map.FindIndex(v) - 1

    def vertex_adjacency(self) -> tuple[list[list[int]], list[list[int]]]:
        """(faces of each vertex, non-degenerate edges of each vertex), unique."""
        if self._vertex_faces is None or self._vertex_edges is None:
            from OCP.collections import (
                IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher as DMap,
            )
            from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
            from OCP.TopExp import TopExp

            vf = DMap()
            TopExp.MapShapesAndUniqueAncestors_s(self.shape, TopAbs_VERTEX, TopAbs_FACE, vf)
            ve = DMap()
            TopExp.MapShapesAndUniqueAncestors_s(self.shape, TopAbs_VERTEX, TopAbs_EDGE, ve)
            faces, edges = [], []
            for v in self.vertices:
                fl = sorted({self.face_id(f) for f in vf.FindFromKey(v)} - {-1}) if vf.Contains(v) else []
                el = sorted({self.edge_id(e) for e in ve.FindFromKey(v)} - {-1}) if ve.Contains(v) else []
                faces.append(fl)
                edges.append(el)
            self._vertex_faces, self._vertex_edges = faces, edges
        return self._vertex_faces, self._vertex_edges


def _surface_type(ad: Any) -> str:
    from OCP.GeomAbs import (
        GeomAbs_BezierSurface,
        GeomAbs_BSplineSurface,
        GeomAbs_Cone,
        GeomAbs_Cylinder,
        GeomAbs_Plane,
        GeomAbs_Sphere,
        GeomAbs_Torus,
    )

    t = ad.GetType()
    if t == GeomAbs_Plane:
        return "plane"
    if t == GeomAbs_Cylinder:
        return "cyl"
    if t == GeomAbs_Cone:
        return "cone"
    if t == GeomAbs_Sphere:
        return "sphere"
    if t == GeomAbs_Torus:
        return "torus"
    if t in (GeomAbs_BSplineSurface, GeomAbs_BezierSurface):
        return "bspline"
    return "other"


def _curve_type(ad: Any) -> str:
    from OCP.GeomAbs import GeomAbs_BezierCurve, GeomAbs_BSplineCurve, GeomAbs_Circle, GeomAbs_Ellipse, GeomAbs_Line

    t = ad.GetType()
    if t == GeomAbs_Line:
        return "line"
    if t == GeomAbs_Circle:
        return "circle"
    if t == GeomAbs_Ellipse:
        return "ellipse"
    if t in (GeomAbs_BSplineCurve, GeomAbs_BezierCurve):
        return "bspline"
    return "other"


def _outward_normal(face: Any, u: float, v: float, ad: Any | None = None) -> tuple[np.ndarray, np.ndarray] | None:
    """(point, outward unit normal) of a face at (u, v), honouring the face orientation."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.gp import gp_Pnt, gp_Vec
    from OCP.TopAbs import TopAbs_REVERSED

    ad = ad if ad is not None else BRepAdaptor_Surface(face, True)
    p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
    ad.D1(u, v, p, du, dv)
    n = _unit(_vec(du.Crossed(dv)))
    if n is None:
        return None
    if face.Orientation() == TopAbs_REVERSED:
        n = -n
    return _vec(p), n


def _face_sample_uv(face: Any) -> tuple[float, float]:
    """A (u, v) inside the face: the middle of its UV bounds when that is in the face, else a scanned grid point."""
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Pnt2d
    from OCP.TopAbs import TopAbs_IN

    u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
    cands = [(0.5, 0.5)] + [(a / 8, b / 8) for a in range(1, 8) for b in range(1, 8)]
    for a, b in cands:
        u, v = u0 + a * (u1 - u0), v0 + b * (v1 - v0)
        try:
            if BRepClass_FaceClassifier(face, gp_Pnt2d(u, v), 1e-9).State() == TopAbs_IN:
                return u, v
        except Exception:  # noqa: BLE001  OCP raises bare Standard_Failure subclasses
            break
    return 0.5 * (u0 + u1), 0.5 * (v0 + v1)


def _face_props(face: Any, i: int, name: str | None) -> FaceProps:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    area = float(props.Mass())
    c = props.CentreOfMass()
    centroid = np.array([c.X(), c.Y(), c.Z()])
    ad = BRepAdaptor_Surface(face, True)
    kind = _surface_type(ad)
    normal = axis = axis_point = None
    radius = half_angle = None
    convex = None
    u, v = _face_sample_uv(face)
    pn = _outward_normal(face, u, v, ad)
    if kind == "plane":
        if pn is not None:
            normal = _clean(pn[1])
    elif kind in ("cyl", "cone", "torus"):
        if kind == "cyl":
            g = ad.Cylinder()
            ax = g.Axis()
        elif kind == "cone":
            g = ad.Cone()
            ax = g.Axis()
        else:
            g = ad.Torus()
            ax = g.Axis()
        d = _vec(ax.Direction())
        loc = _vec(ax.Location())
        h = float(np.dot(centroid - loc, d))
        foot = loc + h * d
        if kind == "cyl":
            radius = float(g.Radius())
        elif kind == "cone":
            semi = float(g.SemiAngle())
            half_angle = abs(math.degrees(semi))
            radius = abs(float(g.RefRadius()) + h * math.tan(semi))
        else:
            radius = float(g.MinorRadius())
            foot = loc
        axis = _clean(_sign_normalised(d))
        axis_point = _clean(foot if kind != "torus" else loc)
        if pn is not None:
            p, n = pn
            if kind == "torus":
                # the tube centre nearest to p: on the major circle
                w = p - loc - float(np.dot(p - loc, d)) * d
                wn = _unit(w)
                q = loc + (float(g.MajorRadius()) * wn if wn is not None else 0.0)
                radial = p - q
            else:
                radial = p - (loc + float(np.dot(p - loc, d)) * d)
            convex = bool(float(np.dot(radial, n)) > 0.0)
    elif kind == "sphere":
        g = ad.Sphere()
        radius = float(g.Radius())
        axis_point = _clean(_vec(g.Location()))  # the centre, as on meshes
        if pn is not None:
            p, n = pn
            convex = bool(float(np.dot(p - _vec(g.Location()), n)) > 0.0)
    return FaceProps(
        id=i,
        name=name,
        type=kind,  # type: ignore[arg-type]
        area_mm2=area,
        centroid_mm=_clean(centroid),
        normal=normal,
        axis=axis,
        axis_point_mm=axis_point,
        radius_mm=radius,
        half_angle_deg=half_angle,
        convex=convex,
        fit_rms_mm=None,
    )


def _edge_geometry(edge: Any) -> dict[str, Any]:
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GCPnts import GCPnts_AbscissaPoint

    ad = BRepAdaptor_Curve(edge)
    kind = _curve_type(ad)
    u0, u1 = float(ad.FirstParameter()), float(ad.LastParameter())
    try:
        length = float(GCPnts_AbscissaPoint.Length_s(ad))
    except Exception:  # noqa: BLE001
        length = 0.0
    umid = 0.5 * (u0 + u1)
    if length > 0:
        umid = _half_length_parameter(ad, length, u0, umid)
    mid = _vec(ad.Value(umid))
    direction = radius = None
    if kind == "line":
        direction = _clean(_sign_normalised(_vec(ad.Line().Direction())))
    elif kind == "circle":
        circ = ad.Circle()
        radius = float(circ.Radius())
        direction = _clean(_sign_normalised(_vec(circ.Axis().Direction())))
    elif kind == "ellipse":
        direction = _clean(_sign_normalised(_vec(ad.Ellipse().Axis().Direction())))
    return {
        "type": kind,
        "length": length,
        "mid": mid,
        "umid": umid,
        "u0": u0,
        "u1": u1,
        "dir": direction,
        "radius": radius,
        "closed": bool(ad.IsClosed()) if kind in ("circle", "ellipse") else False,
    }


def _edge_polyline(edge: Any, sagitta_mm: float = 0.01, max_step_deg: float = 5.0) -> np.ndarray:
    """Points along an edge in its parameter direction: lines by their ends, circles in equal steps (sagitta <=
    sagitta_mm, at most max_step_deg), other curves by GCPnts_QuasiUniformDeflection; a closed edge ends where it
    starts."""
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
            step = min(step, 2 * math.acos(1 - sagitta_mm / r))
        params = list(np.linspace(u0, u1, max(2, math.ceil(abs(u1 - u0) / step - 1e-9)) + 1))  # 90/5 = 18 steps
    else:
        disc = GCPnts_QuasiUniformDeflection(ad, sagitta_mm, u0, u1)
        params = [disc.Parameter(i) for i in range(1, disc.NbPoints() + 1)] if disc.IsDone() else [u0, u1]
    pts = np.array([_vec(ad.Value(t)) for t in params])
    if bool(ad.IsClosed()) and len(pts) > 2:
        pts[-1] = pts[0]
    return pts


def _half_length_parameter(ad: Any, length: float, u0: float, fallback: float) -> float:
    """The curve parameter at half the arc length (GCPnts_AbscissaPoint), or `fallback` when OCCT cannot say."""
    from OCP.GCPnts import GCPnts_AbscissaPoint

    try:
        ap = GCPnts_AbscissaPoint(ad, 0.5 * length, u0)
        return float(ap.Parameter()) if ap.IsDone() else fallback
    except Exception:  # noqa: BLE001  OCP failures have no common base class
        return fallback


def _edge_in_face(edge: Any, face: Any) -> Any | None:
    """The occurrence of `edge` in `face` (with its orientation relative to the face), or None."""
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    ex = TopExp_Explorer(face, TopAbs_EDGE)
    while ex.More():
        cur = ex.Current()
        if cur.IsSame(edge):
            return TopoDS.Edge(cur)
        ex.Next()
    return None


def _edge_side(edge: Any, face: Any, t: float) -> tuple[np.ndarray, np.ndarray] | None:
    """(outward normal of `face`, in-face direction normal to the edge) at edge parameter t."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Curve2d
    from OCP.gp import gp_Pnt, gp_Vec
    from OCP.TopAbs import TopAbs_REVERSED

    occ = _edge_in_face(edge, face)
    if occ is None:
        return None
    uv = BRepAdaptor_Curve2d(occ, face).Value(t)
    pn = _outward_normal(face, uv.X(), uv.Y())
    if pn is None:
        return None
    p, tv = gp_Pnt(), gp_Vec()
    BRepAdaptor_Curve(edge).D1(t, p, tv)
    tan = _unit(_vec(tv))
    if tan is None:
        return None
    if occ.Orientation() == TopAbs_REVERSED:
        tan = -tan
    n = pn[1]
    return n, np.cross(n, tan)


def _convexity(edge: Any, f1: Any, f2: Any, t: float) -> tuple[bool | None, float | None]:
    """(convex, dihedral angle between the face normals in deg) of a manifold edge at parameter t."""
    try:
        s1 = _edge_side(edge, f1, t)
        s2 = _edge_side(edge, f2, t)
    except Exception:  # noqa: BLE001
        return None, None
    if s1 is None or s2 is None:
        return None, None
    n1, d1 = s1
    n2, d2 = s2
    dihedral = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(n1, n2))))))
    if dihedral < 0.01:
        return None, dihedral  # smooth (tangent) edge: neither convex nor concave
    s = float(np.dot(d1, n2) + np.dot(d2, n1))
    return bool(s < 0.0), dihedral


def _brep_text(shape: Any) -> bytes:
    """Canonical OCCT BREP text: VERSION_1, no triangles or normals, Modified/Checked flags normalised."""
    from OCP.BRepTools import BRepTools
    from OCP.TopTools import TopTools_FormatVersion_VERSION_1

    buf = io.BytesIO()
    BRepTools.Write_s(shape, buf, False, False, TopTools_FormatVersion_VERSION_1)
    raw = buf.getvalue()
    i = raw.find(b"\nTShapes ")
    if i < 0:
        return raw
    return raw[:i] + _FLAGS.sub(_flag_fix, raw[i:])


# Shape flags line of the TShapes section: Free Modified Checked Orientable Closed Infinite Convex.
_FLAGS = re.compile(rb"\n\n([01])[01][01]([01]{4})\n")


def _flag_fix(m: re.Match[bytes]) -> bytes:
    return b"\n\n" + m.group(1) + b"10" + m.group(2) + b"\n"


def _read_brep(data: bytes) -> Any:
    from OCP.BRep import BRep_Builder
    from OCP.BRepTools import BRepTools
    from OCP.TopoDS import TopoDS_Shape

    shape = TopoDS_Shape()
    try:
        BRepTools.Read_s(shape, io.BytesIO(data), BRep_Builder())
    except Exception as exc:
        raise CadError("E_MODEL_LOAD", f"unreadable BREP data: {exc}", "save the model again") from exc
    if shape.IsNull():
        raise CadError("E_MODEL_LOAD", "the BREP file holds no shape", "save the model again")
    return shape


def _read_file(path: Path) -> bytes:
    delay = 0.01
    for attempt in range(8):
        try:
            return Path(path).read_bytes()
        except FileNotFoundError as exc:
            raise CadError("E_MODEL_LOAD", f"missing model file {Path(path).name}", "save the model again") from exc
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(delay)
            delay = min(delay * 2.0, 1.0)
    raise AssertionError("unreachable")  # pragma: no cover


def placed_shape(shape: Any, frame: np.ndarray | None) -> Any:
    """Apply a rigid placement without copying the underlying shape or losing partner identity."""
    if frame is None or np.array_equal(frame, np.eye(4)):
        return shape
    from OCP.gp import gp_Trsf
    from OCP.TopLoc import TopLoc_Location

    m = np.asarray(frame, dtype=float)
    transform = gp_Trsf()
    transform.SetValues(*[float(m[r, c]) for r in range(3) for c in range(4)])
    return shape.Moved(TopLoc_Location(transform))


def _bbox(shape: Any) -> tuple[Vec3, Vec3]:
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box, False, False)
    if box.IsVoid():
        return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
    lo, hi = box.CornerMin(), box.CornerMax()
    return _clean(_vec(lo)), _clean(_vec(hi))


def _kernel_versions() -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        import OCP

        out["OCP"] = str(getattr(OCP, "__version__", "8"))
    except ImportError:  # pragma: no cover
        pass
    from importlib.metadata import PackageNotFoundError, version

    try:
        out["build123d"] = version("build123d")
    except PackageNotFoundError:  # pragma: no cover
        out["build123d"] = "missing"
    import manifold3d

    out["manifold3d"] = str(getattr(manifold3d, "__version__", "4"))
    return out


def _history_of(history: Any) -> Any:
    """A build123d ShapeHistory from a ShapeHistory, an OCP BRepTools_History, or a shape carrying `_history`."""
    if history is None:
        return None
    if hasattr(history, "modified") and hasattr(history, "generated") and hasattr(history, "is_removed"):
        return history
    from build123d.topology.history import ShapeHistory

    if type(history).__name__ == "BRepTools_History":
        return ShapeHistory(history)
    inner = getattr(history, "_history", None)
    if inner is not None:
        return _history_of(inner)
    raise CadError(
        "E_PARAM_TYPE",
        f"not a shape history: {type(history).__name__}",
        "pass result._history, a build123d ShapeHistory, a BRepTools_History or None",
    )


# --- the model -------------------------------------------------------------------------------------------------------


@dataclass(frozen=True, eq=False, kw_only=True)
class BrepModel(Model):
    """A TopoDS_Shape with solids, or a sheet-metal zero-thickness reference shell plus `sheet`."""

    kind = "brep"
    shape: Any  # OCP.TopoDS.TopoDS_Shape: solids, or a sheet's zero-thickness reference shell
    sheet: SheetParams | None = None  # set for sheet-metal models (stored in meta["sheet"])

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "_c", {})
        meta_sheet = self.meta.get("sheet")
        if self.sheet is not None:
            if not isinstance(self.sheet, SheetParams):
                object.__setattr__(self, "sheet", SheetParams.from_dict(self.sheet))  # type: ignore[arg-type]
            record = self.sheet.to_dict()  # type: ignore[union-attr]
            if meta_sheet != record:
                object.__setattr__(self, "meta", MappingProxyType({**self.meta, "sheet": record}))
        elif meta_sheet is not None:
            object.__setattr__(self, "sheet", SheetParams.from_dict(meta_sheet))

    # --- construction ----------------------------------------------------------------------------------------------

    @classmethod
    def from_shape(
        cls, shape: Any, *, feature: str, roles: RoleFn | None = None, sheet: SheetParams | None = None
    ) -> BrepModel:
        """Wrap a TopoDS_Shape, build123d Shape (.wrapped), CadQuery Shape (.wrapped) or Workplane (.val().wrapped);
        faces named roles(...) or "<feature>.face~k"."""
        topo_shape = unwrap_shape(shape)
        topo = _Topo(topo_shape)
        base: dict[int, Name] = {}
        new = FaceOrigin("new", None, None)
        for i, f in enumerate(topo.faces):
            base[i] = _role_name(feature, roles, i, f, new)
        names = _numbered(base, topo.faces)
        model = cls(shape=topo_shape, names=NameTable(names), sheet=sheet)
        model._c["topo"] = topo
        return model

    def derive(
        self,
        new_shape: Any,
        history: Any | None,
        *,
        feature: str,
        roles: RoleFn | None = None,
        inputs: Sequence[BrepModel] = (),
        ctx: Ctx | None = None,
    ) -> BrepModel:
        """The result of an operation on this model, named by section 2.6: untouched/modified inherit, generated ->
        roles(...), removed -> dropped (kernel.carry reports the tags and intents that lose targets), history None ->
        fingerprint rematch against self and inputs (names rebound only at confidence >= 0.9) with W_REF_UNSTABLE
        (to `ctx`, else kernel.guards.warn) saying how many names were rebound and how many were not.

        The result keeps this model's `sheet` and meta; tags and intents are carried by kernel.carry."""
        topo_shape = unwrap_shape(new_shape)
        topo = _Topo(topo_shape)
        hist = _history_of(history)
        sources: list[BrepModel] = [self, *inputs]
        base: dict[int, Name] = {}
        origins: dict[int, FaceOrigin] = {}
        became: list[list[tuple[int, int]]] = [[] for _ in sources]  # per source: (its face id, face id here)
        merged: list[list[tuple[int, int]]] = [[] for _ in sources]  # likewise: faces that went into another one
        if hist is not None:
            self._claim_by_history(hist, topo, sources, base, origins, became, merged)
        else:
            rebound, unbound, lowest = self._claim_by_fingerprint(topo, sources, base, origins, became)
            if rebound or unbound:
                from cad_for_ai.kernel.guards import warn

                low = f" (lowest confidence {lowest:.3f})" if rebound else ""
                warn(
                    "W_REF_UNSTABLE",
                    f"{feature}: no shape history; {rebound} face names re-matched by fingerprint{low}, "
                    f"{unbound} not re-matched (confidence < 0.9)",
                    ctx=ctx,
                    feature=feature,
                    rebound=rebound,
                    unbound=unbound,
                )
        for i, f in enumerate(topo.faces):
            if i in base:
                continue
            origin = origins.get(i, FaceOrigin("new", None, None))
            base[i] = _role_name(feature, roles, i, f, origin)
        names = NameTable(_numbered(base, topo.faces, _unchanged_names(base, sources, became)))
        if hist is not None:
            _carry_edge_names(sources, hist, topo, names)
        out = dataclasses.replace(
            self, shape=topo_shape, names=names, tags=MappingProxyType({}), intents=(), provenance=None
        )
        out._c["topo"] = topo
        note(out, *((src, rows(pairs), rows(rest)) for src, pairs, rest in zip(sources, became, merged)))
        return out

    def _claim_by_history(
        self,
        hist: Any,
        topo: _Topo,
        sources: Sequence[BrepModel],
        base: dict[int, Name],
        origins: dict[int, FaceOrigin],
        became: list[list[tuple[int, int]]],
        merged: list[list[tuple[int, int]]],
    ) -> None:
        # Pass 1: untouched and modified faces inherit their names (first source wins, self first).
        rank: dict[int, int] = {}  # 0 untouched, 1 modified
        owner: dict[int, int] = {}  # the source whose name a face got
        claims: list[tuple[int, int, int, Name]] = []  # source, its face id, face id here, name
        for k, src in enumerate(sources):
            st = src._topo()
            for fid, f in enumerate(st.faces):
                nm = src.names.name(fid)
                if nm is None:
                    continue
                parsed = Name.parse(nm).base
                mods = hist.modified(f)
                if mods:
                    for g in mods:
                        j = topo.face_id(g)
                        if j < 0:
                            continue
                        claims.append((k, fid, j, parsed))
                        if rank.get(j, 9) > 1:
                            base[j], rank[j], owner[j] = parsed, 1, k
                            origins[j] = FaceOrigin("modified", nm, "face")
                else:
                    j = topo.face_id(f)
                    if j >= 0 and not hist.is_removed(f):
                        claims.append((k, fid, j, parsed))
                        if rank.get(j, 9) > 0:
                            base[j], rank[j], owner[j] = parsed, 0, k
                            origins[j] = FaceOrigin("untouched", nm, "face")
        # A face made of several goes on as the one whose name it has.
        for k, fid, j, parsed in claims:
            (became if owner[j] == k and base[j] == parsed else merged)[k].append((fid, j))
        # Pass 2: faces generated from a face, an edge or a vertex of a source get roles(...) later.
        for src in sources:
            st = src._topo()
            groups: list[tuple[str, list[Any], Callable[[int], str | None]]] = [
                ("face", st.faces, src.names.name),
                ("edge", st.edges, src.edge_name),
                ("vertex", st.vertices, src.vertex_name),
            ]
            for from_kind, shapes, namer in groups:
                for sid, s in enumerate(shapes):
                    gens = hist.generated(s)
                    if not gens:
                        continue
                    for g in gens:
                        j = topo.face_id(g)
                        if j < 0 or j in base or j in origins:
                            continue
                        origins[j] = FaceOrigin("generated", namer(sid), from_kind)  # type: ignore[arg-type]

    def _claim_by_fingerprint(
        self,
        topo: _Topo,
        sources: Sequence[BrepModel],
        base: dict[int, Name],
        origins: dict[int, FaceOrigin],
        became: list[list[tuple[int, int]]],
    ) -> tuple[int, int, float]:
        """Names of the sources re-matched by fingerprint (2.6); returns (names rebound, names not rebound, lowest
        confidence of the rebound ones)."""
        old: list[tuple[str, Fingerprint]] = []
        seen: dict[str, tuple[int, int]] = {}  # name -> source, its face id
        for k, src in enumerate(sources):
            for fid in range(len(src.faces())):
                nm = src.names.name(fid)
                if nm is None or nm in seen:
                    continue
                seen[nm] = k, fid
                old.append((nm, src.face_props(fid).fingerprint()))
        if not old:
            return 0, 0, 1.0
        new = [(i, _face_props(f, i, None).fingerprint()) for i, f in enumerate(topo.faces)]
        lo, hi = _bbox(topo.shape)
        size = math.dist(lo, hi) or 1.0
        matched = rematch(old, new, size_mm=size)
        lowest = 1.0
        for nm, (ids, conf) in sorted(matched.items()):
            parsed = Name.parse(nm).base
            lowest = min(lowest, float(conf))
            k, fid = seen[nm]
            for j in ids:
                if j not in base:
                    base[j] = parsed
                    origins[j] = FaceOrigin("modified", nm, "face")
                    became[k].append((fid, j))
        return len(matched), len(old) - len(matched), lowest

    def evolve(self, **changes: Any) -> BrepModel:
        """A copy sharing the geometry, with changed fields; keeps the canonical text and topology caches when the
        shape does not change."""
        out = dataclasses.replace(self, **changes)
        if "shape" not in changes:
            keep = ["brep", "topo", "edge_geo"]
            if "sheet" not in changes and "meta" not in changes:
                keep += ["solid", "bbox"]
            if "names" not in changes:
                keep += ["face_props"]
            for key in keep:
                if key in self._c:
                    out._c[key] = self._c[key]
        note(out, (self, None))
        return out

    # --- geometry access ---------------------------------------------------------------------------------------------

    def _topo(self) -> _Topo:
        topo = self._c.get("topo")
        if topo is None:
            topo = _Topo(self.shape)
            self._c["topo"] = topo
        return topo

    def solid(self) -> Any:
        """The shape every measuring, checking, tessellating or exporting op uses: build123d thicken(reference
        shell, SheetMetalParameters) for sheets, cached per version; otherwise `shape`."""
        if self.sheet is None:
            return self.shape
        cached = self._c.get("solid")
        if cached is None:
            from cad_for_ai.kernel.sheet import thicken

            cached = thicken(self.shape, self.sheet)
            self._c["solid"] = cached
        return cached

    def faces(self) -> list[Any]:
        """TopoDS_Faces in face-id order."""
        return list(self._topo().faces)

    def edges(self) -> list[Any]:
        """TopoDS_Edges in edge-id order; degenerate edges excluded."""
        return list(self._topo().edges)

    def vertices(self) -> list[Any]:
        """TopoDS_Vertices in vertex-id order."""
        return list(self._topo().vertices)

    # --- orientation (core issue fix-measure-a/C3) ------------------------------------------------------------------

    def inside_out(self) -> list[int]:
        """Body ids (TopExp order of the solids of `shape`) of the solids whose faces point inwards: their volume
        integrates negative. Such a model is not a valid solid (check() reports SOLID_BREP_INSIDE_OUT; MeshModel
        rejects inside-out meshes); measuring ops report it invalid, outward() repairs it."""
        from OCP.TopAbs import TopAbs_SOLID

        solids = _imap(self.shape, TopAbs_SOLID)
        return [k - 1 for k in range(1, solids.Extent() + 1) if _inside_out(solids.FindKey(k))]

    def outward(self, *, ctx: Ctx | None = None) -> BrepModel:
        """This model with its inside-out solids turned outward (a solid, or the solids among a compound's direct
        children), names, tags and intents kept (the faces are the same, reversed), W_BREP_REORIENTED when any was;
        self when none was."""
        fixed, count = _outward(self.shape)
        if not count:
            return self
        from cad_for_ai.kernel.guards import warn

        warn(
            "W_BREP_REORIENTED",
            f"{count} inside-out solid(s) turned outward (their faces pointed inwards)",
            ctx=ctx,
            count=count,
        )
        return self.evolve(shape=fixed)  # type: ignore[return-value]

    # --- adjacency and shape -> id lookups (public; core issues fix-measure-b/mb-2, impl-part/C2) ------------------

    def face_id(self, face: Any) -> int:
        """The face id of a TopoDS_Face (or build123d Face) of this model's shape (IsSame), -1 when it is none of
        them: name the faces an algorithm returns."""
        return self._topo().face_id(unwrap_shape(face))

    def edge_id(self, edge: Any) -> int:
        """The edge id of a TopoDS_Edge of this model's shape, -1 when it is none of them (or degenerate)."""
        return self._topo().edge_id(unwrap_shape(edge))

    def vertex_id(self, vertex: Any) -> int:
        """The vertex id of a TopoDS_Vertex of this model's shape, -1 when it is none of them."""
        return self._topo().vertex_id(unwrap_shape(vertex))

    def edge_faces(self, i: int) -> list[int]:
        """The ids of the faces edge i bounds (two for a manifold edge, one for a free edge or a seam's face)."""
        faces = self._topo().edge_faces
        if not 0 <= int(i) < len(faces):
            raise CadError("E_REF_NOT_FOUND", f"edge {i} does not exist ({len(faces)} edges)", "use model.edges")
        return list(faces[int(i)])

    def vertex_faces(self, i: int) -> list[int]:
        """The ids of the faces meeting at vertex i (sorted, unique)."""
        faces = self._topo().vertex_adjacency()[0]
        if not 0 <= int(i) < len(faces):
            raise CadError("E_REF_NOT_FOUND", f"vertex {i} does not exist ({len(faces)} vertices)", "use model.edges")
        return list(faces[int(i)])

    def vertex_edges(self, i: int) -> list[int]:
        """The ids of the non-degenerate edges ending at vertex i (sorted, unique)."""
        edges = self._topo().vertex_adjacency()[1]
        if not 0 <= int(i) < len(edges):
            raise CadError("E_REF_NOT_FOUND", f"vertex {i} does not exist ({len(edges)} vertices)", "use model.edges")
        return list(edges[int(i)])

    def solid_faces(self) -> list[list[int]]:
        """The face ids of each body of `shape`, in TopExp order of its solids (of its shells when it has no solid,
        as sheets and open shells): bodies are numbered like the `body` selector's on non-sheet models."""
        from OCP.TopAbs import TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID

        bodies = _imap(self.shape, TopAbs_SOLID)
        if bodies.Extent() == 0:
            bodies = _imap(self.shape, TopAbs_SHELL)
        topo = self._topo()
        out = []
        for k in range(1, bodies.Extent() + 1):
            fmap = _imap(bodies.FindKey(k), TopAbs_FACE)
            ids = {topo.face_id(fmap.FindKey(j)) for j in range(1, fmap.Extent() + 1)}
            out.append(sorted(ids - {-1}))
        return out

    def b3d(self) -> Any:
        """The build123d wrapper of `shape` (imports build123d)."""
        from build123d import Shape

        return Shape.cast(self.shape)

    def face_props(self, i: int) -> FaceProps:
        """Properties of face i (BRepAdaptor_Surface + BRepGProp.SurfaceProperties_s); centroids area-weighted."""
        cache = self._c.setdefault("face_props", {})
        props = cache.get(i)
        if props is None:
            faces = self._topo().faces
            if not 0 <= i < len(faces):
                raise CadError("E_REF_NOT_FOUND", f"face {i} does not exist ({len(faces)} faces)", "use model.faces")
            props = _face_props(faces[i], i, self.names.name(i))
            cache[i] = props
        return props

    def fingerprint(self, i: int) -> Fingerprint:
        """The re-matching fingerprint of face i (2.6)."""
        return self.face_props(i).fingerprint()

    def _edge_geo(self, i: int) -> dict[str, Any]:
        cache = self._c.setdefault("edge_geo", {})
        geo = cache.get(i)
        if geo is None:
            edges = self._topo().edges
            if not 0 <= i < len(edges):
                raise CadError("E_REF_NOT_FOUND", f"edge {i} does not exist ({len(edges)} edges)", "use model.edges")
            geo = _edge_geometry(edges[i])
            cache[i] = geo
        return geo

    def edge_props(self, i: int) -> EdgeProps:
        """Properties of edge i: type, length, midpoint (at half the arc length), direction (lines) or axis
        (circles, ellipses), radius, convexity and the dihedral angle between the face normals at the midpoint."""
        cache = self._c.setdefault("edge_props", {})
        props = cache.get(i)
        if props is not None:
            return props
        geo = self._edge_geo(i)
        topo = self._topo()
        fids = topo.edge_faces[i]
        convex: bool | None = None
        dihedral: float | None = None
        distinct = sorted(set(fids))
        if len(fids) == 2 and len(distinct) == 1:
            dihedral = 0.0  # seam: the same face on both sides
        elif len(distinct) == 2:
            convex, dihedral = _convexity(topo.edges[i], topo.faces[distinct[0]], topo.faces[distinct[1]], geo["umid"])
        props = EdgeProps(
            id=i,
            name=self.edge_name(i),
            type=geo["type"],
            length_mm=geo["length"],
            midpoint_mm=_clean(geo["mid"]),
            dir=geo["dir"],
            radius_mm=geo["radius"],
            convex=convex,
            dihedral_deg=dihedral,
        )
        cache[i] = props
        return props

    def edge_closed(self, i: int) -> bool:
        """True for a closed circle or ellipse edge (a full circle), False for arcs and other edges."""
        return bool(self._edge_geo(i)["closed"])

    def edge_name_list(self) -> list[str | None]:
        """The name of every edge in edge-id order (None when an adjacent face is unnamed)."""
        cached = self._c.get("edge_names")
        if cached is None:
            cached = self._compute_edge_names()
            self._c["edge_names"] = cached
        return list(cached)

    def edge_names(self) -> dict[str, np.ndarray]:
        """Edge name -> polyline (k, 3) along the edge (sagitta <= 0.01 mm, at most 5 deg per step on circles;
        closed edges repeat their first point at the end), the form MeshModel.edge_names() has, so code that handles
        either kernel reads both alike. Edges with an unnamed face are left out; edge_name_list() gives the names by
        edge id."""
        cached = self._c.get("edge_polylines")
        if cached is None:
            edges = self._topo().edges
            cached = {n: _edge_polyline(edges[i]) for i, n in enumerate(self.edge_name_list()) if n}
            self._c["edge_polylines"] = cached
        return dict(cached)

    def _compute_edge_names(self) -> list[str | None]:
        topo = self._topo()
        raw: list[str | None] = []
        for i, fids in enumerate(topo.edge_faces):
            stored = self.names.edge_name(i)
            if stored is not None:
                raw.append(stored)
                continue
            fnames = [self.names.name(f) for f in fids]
            if not fnames or any(n is None for n in fnames):
                raw.append(None)
                continue
            distinct = sort_names(set(fnames))  # type: ignore[arg-type]
            if len(fnames) == 1:
                raw.append(edge_name(distinct, free=True))
            elif len(distinct) == 1:
                raw.append(edge_name([distinct[0], distinct[0]]))
            else:
                raw.append(edge_name(distinct[:2]))
        return _number_shared(raw, lambda i: self.names.place(self._edge_geo(i)["mid"]))

    def edge_name(self, i: int) -> str:
        """The name of edge i (2.6) via TopExp.MapShapesAndAncestors_s; "" when an adjacent face has no name."""
        names = self._c.get("edge_names")
        if names is None:
            names = self.edge_name_list()
        if not 0 <= i < len(names):
            raise CadError("E_REF_NOT_FOUND", f"edge {i} does not exist ({len(names)} edges)", "use model.edges")
        return names[i] or ""

    def vertex_point(self, i: int) -> Vec3:
        """The position of vertex i."""
        from OCP.BRep import BRep_Tool

        vs = self._topo().vertices
        if not 0 <= i < len(vs):
            raise CadError("E_REF_NOT_FOUND", f"vertex {i} does not exist ({len(vs)} vertices)", "use model.edges")
        return _clean(_vec(BRep_Tool.Pnt_s(vs[i])))

    def vertex_names(self) -> list[str | None]:
        """The name of every vertex (three face names, sorted; a face whose seam ends there is listed twice)."""
        cached = self._c.get("vertex_names")
        if cached is None:
            cached = self._compute_vertex_names()
            self._c["vertex_names"] = cached
        return list(cached)

    def _compute_vertex_names(self) -> list[str | None]:
        topo = self._topo()
        vfaces, vedges = topo.vertex_adjacency()
        raw: list[str | None] = []
        for vf, ve in zip(vfaces, vedges):
            fnames = [self.names.name(f) for f in vf]
            if not fnames or any(n is None for n in fnames):
                raw.append(None)
                continue
            ops: list[str] = list(fnames)  # type: ignore[arg-type]
            free = False
            for e in ve:
                fids = topo.edge_faces[e]
                if len(fids) == 2 and fids[0] == fids[1]:
                    ops.append(self.names.name(fids[0]))  # type: ignore[arg-type]  # a seam ends here
                elif len(fids) == 1:
                    free = True
            ops = sort_names(ops)
            while len(ops) < 3:
                ops.append(ops[0])
            raw.append(edge_name(sort_names(ops)[:3], free=free))
        return _number_shared(raw, lambda i: self.names.place(self.vertex_point(i)))

    def vertex_name(self, i: int) -> str:
        """The name of vertex i ("" when an adjacent face has no name)."""
        names = self.vertex_names()
        if not 0 <= i < len(names):
            raise CadError("E_REF_NOT_FOUND", f"vertex {i} does not exist ({len(names)} vertices)", "use model.edges")
        return names[i] or ""

    # --- conversion and checks ---------------------------------------------------------------------------------------

    def tessellate(self, tol_mm: float, angle_deg: float) -> MeshModel:
        """A labelled mesh from a BRepBuilderAPI_Copy of solid(), so no triangulation is ever attached to a stored
        shape; labels = face names (label = face id + 1; for sheets every face of the thickened solid carries the
        name of the nearest reference-shell face). Tags, intents and meta (except `sheet`) are kept;
        provenance.tess records the tolerances."""
        return self._tessellate(tol_mm, angle_deg, None)

    def _tessellate(self, tol_mm: float, angle_deg: float, meshed: tuple[Any, Any, int] | None) -> MeshModel:
        from cad_for_ai.kernel.mesh import MeshModel

        if not (math.isfinite(tol_mm) and tol_mm > 0):
            raise CadError("E_PARAM_RANGE", f"tol_mm must be > 0, not {tol_mm!r}", "pass tol_mm > 0", param="tol_mm")
        if not (math.isfinite(angle_deg) and 0 < angle_deg < 90):
            raise CadError(
                "E_PARAM_RANGE", f"angle_deg must lie in (0, 90), not {angle_deg!r}", "pass 2", param="angle_deg"
            )
        solid = self.solid()
        verts, tris, face_of = _triangulate(solid, float(tol_mm), float(angle_deg), meshed)
        if self.sheet is None:
            labels = np.array([f + 1 if self.names.name(int(f)) is not None else 0 for f in face_of], dtype=np.uint32)
        else:
            label_of = self._sheet_labels(solid)
            labels = np.array([label_of.get(int(f), 0) for f in face_of], dtype=np.uint32)
        table = NameTable({i + 1: n for i, n in self.names.items()}, turn=self.names.turn)
        manifold = _manifold_from_arrays(verts, tris, labels)
        meta = {k: v for k, v in self.meta.items() if k != "sheet"}
        out = MeshModel(
            manifold=manifold,
            names=table,
            tags=self.tags,
            intents=self.intents,
            meta=meta,
            provenance=self._tess_provenance(float(tol_mm), float(angle_deg)),
        )
        note(out, (self, rows((i, i + 1) for i, _ in self.names.items())))
        return out

    def _sheet_labels(self, solid: Any) -> dict[int, int]:
        """Face of the thickened solid -> label (reference face id + 1) of the nearest reference-shell face."""
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape
        from OCP.BRepGProp import BRepGProp
        from OCP.gp import gp_Pnt
        from OCP.GProp import GProp_GProps

        stopo = _Topo(solid)
        ref = self._topo().faces
        out: dict[int, int] = {}
        for j, sf in enumerate(stopo.faces):
            props = GProp_GProps()
            BRepGProp.SurfaceProperties_s(sf, props)
            c = props.CentreOfMass()
            v = BRepBuilderAPI_MakeVertex(gp_Pnt(c.X(), c.Y(), c.Z())).Vertex()
            best, best_d = -1, math.inf
            for i, rf in enumerate(ref):
                if self.names.name(i) is None:
                    continue
                dist = BRepExtrema_DistShapeShape(v, rf)
                if dist.IsDone() and dist.Value() < best_d - 1e-12:
                    best, best_d = i, float(dist.Value())
            if best >= 0:
                out[j] = best + 1
        return out

    def _tess_provenance(self, tol_mm: float, angle_deg: float) -> Provenance:
        tess = MappingProxyType({"tol_mm": tol_mm, "angle_deg": angle_deg})
        if self.provenance is not None:
            return dataclasses.replace(self.provenance, tess=tess)
        return Provenance(
            op="model.convert",
            params_hash="",
            inputs=(self.version_hash(),),
            kernels=MappingProxyType(_kernel_versions()),
            tess=tess,
        )

    def check(self) -> list[Finding]:
        """Validity findings from BRepCheck_Analyzer + BOPAlgo_ArgumentAnalyzer (self-intersections, small edges);
        an empty list for a valid shape."""
        from OCP.BOPAlgo import BOPAlgo_ArgumentAnalyzer
        from OCP.BRepCheck import BRepCheck_Analyzer

        from cad_for_ai.core.result import Finding

        findings: list[Finding] = []
        shape = self.shape
        topo = self._topo()
        if not BRepCheck_Analyzer(shape).IsValid():
            bad = [i for i, f in enumerate(topo.faces) if not BRepCheck_Analyzer(f).IsValid()]
            for i in bad:
                p = self.face_props(i)
                findings.append(
                    Finding(
                        code="SOLID_BREP_INVALID",
                        sev="fail",
                        at=p.centroid_mm,
                        size=1,
                        ref=self.names.name(i),
                        hint="invalid face: heal it with part.heal",
                    )
                )
            if not bad:
                findings.append(
                    Finding(code="SOLID_BREP_INVALID", sev="fail", size=1, hint="invalid shape: heal it with part.heal")
                )
        from OCP.TopAbs import TopAbs_SOLID
        from OCP.TopExp import TopExp_Explorer

        explorer = TopExp_Explorer(shape, TopAbs_SOLID)
        while explorer.More():
            if _inside_out(explorer.Current()):
                findings.append(
                    Finding(
                        code="SOLID_BREP_INSIDE_OUT",
                        sev="fail",
                        size=1,
                        hint="the solid's faces point inwards: BrepModel.outward() turns it outward",
                    )
                )
            explorer.Next()
        ana = BOPAlgo_ArgumentAnalyzer()
        ana.SetShape1(shape)
        ana.SelfInterMode = True
        ana.SmallEdgeMode = True
        ana.RebuildFaceMode = False
        try:
            ana.Perform()
            faulty = ana.HasFaulty()
        except Exception:  # noqa: BLE001  OCP failures have no common base class
            faulty = False
        if faulty:
            findings.extend(self._argument_findings(ana))
        return findings

    def _argument_findings(self, ana: Any) -> list[Finding]:
        from OCP.BOPAlgo import BOPAlgo_SelfIntersect, BOPAlgo_TooSmallEdge

        from cad_for_ai.core.result import Finding

        topo = self._topo()
        out: list[Finding] = []
        for res in ana.GetCheckResult():
            status = res.GetCheckStatus()
            if status == BOPAlgo_SelfIntersect:
                code, hint = "SOLID_BREP_SELF_INTERSECTION", "self-intersecting faces: rebuild the feature"
            elif status == BOPAlgo_TooSmallEdge:
                code, hint = "SOLID_BREP_SMALL_EDGE", "edge shorter than its tolerance: heal it with part.heal"
            else:
                code, hint = "SOLID_BREP_INVALID", "invalid sub-shape: heal it with part.heal"
            ref = at = None
            for s in res.GetFaultyShapes1():
                j = topo.face_id(s)
                if j >= 0:
                    ref = self.names.name(j)
                    at = self.face_props(j).centroid_mm
                    break
                k = topo.edge_id(s)
                if k >= 0:
                    ref = self.edge_name(k) or None
                    at = self.edge_props(k).midpoint_mm
                    break
            out.append(Finding(code=code, sev="fail", at=at, size=1, ref=ref, hint=hint))
        return out

    # --- storage -------------------------------------------------------------------------------------------------

    def brep_bytes(self) -> bytes:
        """The canonical BREP text of `shape` (what save() writes and version_hash() hashes)."""
        data = self._c.get("brep")
        if data is None:
            data = _brep_text(self.shape)
            self._c["brep"] = data
        return data

    def version_hash(self) -> str:
        """sha256 over the canonical BREP text (no triangulation) + names + tags + intents + meta."""
        h = self._c.get("hash")
        if h is None:
            h = self.hash_with(self.brep_bytes())
            self._c["hash"] = h
        return h

    def bbox(self) -> tuple[Vec3, Vec3]:
        """(min corner, max corner) in mm of solid() (BRepBndLib.AddOptimal, without triangulation)."""
        box = self._c.get("bbox")
        if box is None:
            box = _bbox(self.solid())
            self._c["bbox"] = box
        return box

    def size_mm(self) -> float:
        """The bounding-box diagonal of solid()."""
        lo, hi = self.bbox()
        return math.dist(lo, hi)

    def save(self, stem: Path) -> list[Path]:
        """<stem>.brep (canonical OCCT text without triangulation) + <stem>.meta.json, atomic."""
        stem = Path(stem)
        path = atomic_write_bytes(stem.with_name(stem.name + ".brep"), self.brep_bytes())
        meta = self.write_meta(stem, {"brep_format": "occt-brep-v1"})
        return [path, meta]

    @classmethod
    def load(cls, stem: Path) -> BrepModel:
        """Read a B-rep written by save() (BRepTools.Read_s); the file bytes stay its canonical text."""
        stem = Path(stem)
        record = cls.read_meta(stem)
        if record.get("kind") != cls.kind:
            raise CadError("E_MODEL_LOAD", f"{stem.name} holds a {record.get('kind')!r} model, not brep", "use io.read")
        data = _read_file(stem.with_name(stem.name + ".brep"))
        model = cls(shape=_read_brep(data), **cls.base_fields(record))
        model._c["brep"] = data
        return model


# --- naming helpers --------------------------------------------------------------------------------------------------


def _role_name(feature: str, roles: RoleFn | None, i: int, face: Any, origin: FaceOrigin) -> Name:
    """The base name of a face that inherits nothing: roles(...) when it gives one, else the defaults
    "<feature>.face[<source>]" (generated) and "<feature>.face" (new)."""
    if roles is not None:
        got = roles(i, face, origin)
        if got is not None:
            role, key = got
            return Name(feature, role, None if key is None else str(key))
    if origin.kind == "generated" and origin.from_name:
        return Name(feature, "face", origin.from_name)
    return Name(feature, "face")


def _unchanged_names(
    base: Mapping[int, Name], sources: Sequence[BrepModel], became: Sequence[Sequence[tuple[int, int]]]
) -> dict[int, str]:
    """Face id -> its name so far (with ~k), for every name whose faces all came over from one source, one to one,
    without a new, lost or merged one."""
    here: dict[str, list[int]] = {}
    for j, nm in base.items():
        here.setdefault(str(nm), []).append(j)
    out: dict[int, str] = {}
    for src, pairs in zip(sources, became):
        there: dict[str, set[int]] = {}
        for fid, nm in src.names.items():
            there.setdefault(piece_base(nm), set()).add(fid)
        came: dict[str, list[tuple[int, int]]] = {}
        for fid, j in pairs:
            came.setdefault(str(base[j]), []).append((fid, j))
        for text, moves in came.items():
            old, new = {fid for fid, _ in moves}, {j for _, j in moves}
            if len(old) == len(new) == len(moves) and old == there.get(text) and len(new) == len(here[text]):
                names = {j: str(src.names.name(fid)) for fid, j in moves}
                if len(set(names.values())) == len(names):  # a copy of a part can have pieces without numbers
                    out.update(names)
    return out


def _numbered(
    base: Mapping[int, Name], faces: Sequence[Any], unchanged: Mapping[int, str] = MappingProxyType({})
) -> dict[int, str]:
    """Face id -> final name: a base name held by several faces is numbered ~1, ~2, ... by area-weighted centroid
    (x, then y, then z, rounded to 1e-6 mm); `unchanged` faces keep the names given there."""
    groups: dict[str, list[int]] = {}
    for i in sorted(base):
        if i not in unchanged:
            groups.setdefault(str(base[i]), []).append(i)
    out: dict[int, str] = dict(unchanged)
    cents: dict[int, tuple[float, float, float]] = {}
    for key, ids in groups.items():
        if len(ids) == 1:
            out[ids[0]] = key
            continue
        for i in ids:
            if i not in cents:
                cents[i] = _centroid_key(_face_centroid(faces[i]))
        ids.sort(key=lambda i: (cents[i], i))
        nm = base[ids[0]]
        for k, i in enumerate(ids, 1):
            out[i] = str(Name(nm.feature, nm.role, nm.key, k))
    return out


def face_props(face: Any) -> FaceProps:
    """The properties (type, area, centroid, normal, radius, axis) of a loose face, one that belongs to no model yet
    (roles assigned while an algorithm's result is named); id -1, no name."""
    return _face_props(unwrap_shape(face), -1, None)


def face_centroid(face: Any) -> np.ndarray:
    """The area centroid of a face (BRepGProp), shape (3,)."""
    return _face_centroid(unwrap_shape(face))


def edge_polyline(edge: Any, sagitta_mm: float = 0.01, max_step_deg: float = 5.0) -> np.ndarray:
    """Points (k, 3) along an edge in its parameter direction: lines by their ends, circles in equal steps (sagitta <=
    sagitta_mm, at most max_step_deg), other curves by GCPnts_QuasiUniformDeflection; a closed edge ends where it
    starts."""
    return _edge_polyline(unwrap_shape(edge), sagitta_mm, max_step_deg)


def _face_centroid(face: Any) -> np.ndarray:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    c = props.CentreOfMass()
    return np.array([c.X(), c.Y(), c.Z()])


def _number_shared(raw: Sequence[str | None], where: Callable[[int], tuple[float, ...]]) -> list[str | None]:
    """Edge or vertex names shared by several entities get "~~k" in the order of `where` (NameTable.place)."""
    groups: dict[str, list[int]] = {}
    for i, n in enumerate(raw):
        if n is not None:
            groups.setdefault(n, []).append(i)
    out: list[str | None] = list(raw)
    for n, ids in groups.items():
        if len(ids) < 2:
            continue
        ids.sort(key=lambda i: (where(i), i))
        for k, i in enumerate(ids, 1):
            out[i] = f"{n}~~{k}"
    return out


def _carry_edge_names(sources: Sequence[BrepModel], hist: Any, topo: _Topo, names: NameTable) -> None:
    """Stored free-edge names follow their edges through untouched and modified states."""
    for src in sources:
        st = src._topo()
        for name in src.names.edge_names():
            for eid in src.names.edge_ids(name):
                if not 0 <= eid < len(st.edges):
                    continue
                e = st.edges[eid]
                targets = hist.modified(e) or ([e] if not hist.is_removed(e) else [])
                ids = [topo.edge_id(t) for t in targets]
                ids = [j for j in ids if j >= 0 and len(topo.edge_faces[j]) == 1 and names.edge_name(j) is None]
                if ids:
                    names.add_edge(name, ids)


# --- tessellation ----------------------------------------------------------------------------------------------------


def _mesh_copy(shape: Any, tol_mm: float, angle_deg: float) -> tuple[Any, Any, int]:
    """(copier, meshed BRepBuilderAPI_Copy of `shape`, triangle count): BRepMesh_IncrementalMesh, serial, on the
    copy only, so no triangulation is ever attached to a stored shape."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    copier = BRepBuilderAPI_Copy(shape, True, False)
    copy = copier.Shape()
    mesher = BRepMesh_IncrementalMesh(copy, tol_mm, False, math.radians(angle_deg), False)
    if not mesher.IsDone():
        raise CadError("E_GEOM_OP_FAILED", "BRepMesh failed on the shape", "check the model with part.heal")
    total = 0
    ex = TopExp_Explorer(copy, TopAbs_FACE)
    while ex.More():
        tri = BRep_Tool.Triangulation_s(TopoDS.Face(ex.Current()), TopLoc_Location())
        if tri is not None:
            total += tri.NbTriangles()
        ex.Next()
    return copier, copy, total


def _triangulate(
    shape: Any, tol_mm: float, angle_deg: float, meshed: tuple[Any, Any, int] | None = None
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(welded float64 vertices, int64 triangles, face id per triangle) of a BRepMesh_IncrementalMesh run on a
    BRepBuilderAPI_Copy of `shape` (serial; `meshed` reuses a copy _mesh_copy already meshed at these settings).
    Shared edge nodes are bitwise identical, so welding is exact."""
    from OCP.BRep import BRep_Tool
    from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as IndexedMap
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    copier, copy, _n = meshed if meshed is not None else _mesh_copy(shape, tol_mm, angle_deg)
    # copy face -> original face id, through the copier
    copies_of = IndexedMap()
    for f in _Topo(shape).faces:
        copies_of.Add(copier.ModifiedShape(f))
    pts_all: list[np.ndarray] = []
    tri_all: list[np.ndarray] = []
    face_all: list[np.ndarray] = []
    offset = 0
    cmap = _imap(copy, TopAbs_FACE)
    for k in range(1, cmap.Extent() + 1):
        f = TopoDS.Face(cmap.FindKey(k))
        fid = copies_of.FindIndex(f) - 1
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(f, loc)
        if tri is None:
            continue
        n = tri.NbNodes()
        m = tri.NbTriangles()
        if n == 0 or m == 0:
            continue
        pts = np.empty((n, 3))
        for j in range(1, n + 1):
            p = tri.Node(j)
            pts[j - 1] = (p.X(), p.Y(), p.Z())
        if not loc.IsIdentity():
            t = loc.Transformation()
            mat = np.array([[t.Value(r, c) for c in range(1, 5)] for r in range(1, 4)])
            pts = pts @ mat[:, :3].T + mat[:, 3]
        tris = np.empty((m, 3), dtype=np.int64)
        for j in range(1, m + 1):
            a, b, c = tri.Triangle(j).Get()
            tris[j - 1] = (a - 1, b - 1, c - 1)
        if f.Orientation() == TopAbs_REVERSED:
            tris = tris[:, [0, 2, 1]]
        pts_all.append(pts)
        tri_all.append(tris + offset)
        face_all.append(np.full(m, fid, dtype=np.int64))
        offset += n
    if not tri_all:
        raise CadError("E_GEOM_EMPTY", "the B-rep tessellated to no triangles", "check the model with model.info")
    verts = np.vstack(pts_all)
    tris = np.vstack(tri_all)
    faces = np.concatenate(face_all)
    uniq, inverse = np.unique(verts, axis=0, return_inverse=True)
    tris = inverse.reshape(-1)[tris]
    keep = (tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2]) & (tris[:, 0] != tris[:, 2])
    return uniq, tris[keep], faces[keep]


def _manifold_from_arrays(verts: np.ndarray, tris: np.ndarray, labels: np.ndarray) -> Any:
    """A manifold3d.Manifold with face_id = labels, retried once on the copy Mesh64.merge() returns (vertices along
    open edges welded within 1e-7 x the size, far below any chord tolerance); E_GEOM_OP_FAILED when neither is a
    closed manifold (manifold3d 4.0 raises ManifoldError there; it never leaves this function)."""
    import manifold3d

    verts = np.ascontiguousarray(verts, dtype=np.float64)
    mesh = manifold3d.Mesh64(
        vert_properties=verts,
        tri_verts=np.ascontiguousarray(tris, dtype=np.uint64),
        face_id=np.ascontiguousarray(labels, dtype=np.uint64),
    )
    size = float(np.linalg.norm(verts.max(axis=0) - verts.min(axis=0))) if len(verts) else 0.0
    problem = "not manifold"
    for attempt in range(2):
        try:
            m = manifold3d.Manifold(mesh if attempt == 0 else mesh.merge(1e-7 * max(size, 1.0)))
        except manifold3d.ManifoldError as exc:
            problem = str(exc) or type(exc).__name__
            continue
        status = m.status()
        if status == manifold3d.Error.NoError:
            return m
        problem = str(getattr(status, "name", status))
    raise CadError(
        "E_GEOM_OP_FAILED",
        f"the tessellation is not a closed manifold ({problem}): the B-rep is not a closed solid",
        "tessellate closed solids only (an open face or shell has no mesh solid); check the model with part.heal",
    )


def _brep_to_mesh(model: Model) -> Model:
    from cad_for_ai.kernel.convert import to_mesh

    return to_mesh(model, tol_mm=0.01, angle_deg=2.0)


register_model_kind("brep", BrepModel, ext="brep", conversions={"mesh": _brep_to_mesh})
