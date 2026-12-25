"""Exact B-rep features of the part.* ops (section 8.4) on OCP / build123d, named by section 2.6.

Every builder returns a BrepModel: creating features (primitive, extrude, revolve, sweep, loft) name their faces
from the algorithm's own record (BRepPrimAPI_MakePrism / MakeRevol, BRepOffsetAPI_MakePipeShell / ThruSections:
FirstShape, LastShape and the faces Generated from each profile edge); modifying features go through
BrepModel.derive with the operation's ShapeHistory (build123d `_history`, or ShapeHistory.from_algorithm /
from_boolean on the raw OCP algorithm), so untouched and modified faces keep their names and new faces get the roles
of lib/part/roles.py. Tool bodies (extrude/revolve into a model, holes, patterns, mirror images, cutters) are
BrepModels whose named faces are passed to derive as `inputs`, so the faces they leave in the result keep the tool's
names. Every result passes BRepCheck_Analyzer (lib/part/failures.check_result).

OCP and build123d are imported inside the functions (section 2.2).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.drill import point_depth
from cad_for_ai.kernel.trace import note, note_move
from cad_for_ai.lib.part import failures, roles
from cad_for_ai.lib.part.frame import FaceFrame, face_frame_of, inside_face

if TYPE_CHECKING:
    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.sketch import SketchModel

__all__ = [
    "BOOLEAN_FIX",
    "as_sketch",
    "boolean",
    "chamfer",
    "changed_volumes",
    "combine",
    "defeature",
    "draft",
    "edge_key",
    "extrude",
    "fillet",
    "heal",
    "hole_tools",
    "loft",
    "mirror",
    "offset",
    "pattern_copies",
    "primitive",
    "profile_faces",
    "revolve",
    "shell",
    "split",
    "sweep",
    "volume_of",
]

BOOLEAN_FIX = "check that the bodies overlap and are valid solids (part.heal), or move the tool"
_DIRS = {
    "x": (1.0, 0.0, 0.0),
    "y": (0.0, 1.0, 0.0),
    "z": (0.0, 0.0, 1.0),
    "+x": (1.0, 0.0, 0.0),
    "+y": (0.0, 1.0, 0.0),
    "+z": (0.0, 0.0, 1.0),
    "-x": (-1.0, 0.0, 0.0),
    "-y": (0.0, -1.0, 0.0),
    "-z": (0.0, 0.0, -1.0),
}


# --- small helpers ---------------------------------------------------------------------------------------------------


def _shapes(lst: Any) -> list[Any]:
    """A Python list of the shapes in an OCP list (TopTools_ListOfShape)."""
    try:
        return list(lst)
    except TypeError:  # pragma: no cover - older OCP lists are not iterable
        from build123d.topology.kernel import list_shapes

        return list(list_shapes(lst))


GPROP_EPS = 1e-7  # relative precision of the adaptive BRepGProp integration (the declared accuracy is rel 1e-6)


def volume_of(shape: Any) -> float:
    """Volume of the solids of a shape (adaptive BRepGProp.VolumeProperties_s to GPROP_EPS: the default
    integration is off by a few 1e-6 on helical B-spline faces; 0 for shells and faces)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    if failures.count_solids(shape) == 0:
        return 0.0
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props, GPROP_EPS)
    return float(props.Mass())


def changed_volumes(source: Any, edited: Any, before: float, after: float) -> tuple[float, float]:
    """Measure material on each side of an edit without cancelling equal additions and removals."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common

    fix = "Review the source solid and select a smaller feature group."
    with failures.kernel_errors("the material change audit", fix):
        common = BRepAlgoAPI_Common()
        common.SetNonDestructive(True)
        common.SetArguments(_shape_list([source]))
        common.SetTools(_shape_list([edited]))
        common.Build()
        if not common.IsDone() or common.Shape().IsNull():
            raise CadError("E_GEOM_OP_FAILED", "Could not intersect the original and edited solids.", fix)
        retained = volume_of(common.Shape())
    if not 0 < retained <= min(before, after) + GPROP_EPS * max(before, after):
        raise CadError("E_GEOM_OP_FAILED", "Could not verify the retained material.", fix)
    retained = min(retained, before, after)
    return after - retained, before - retained


def area_of(shape: Any) -> float:
    """Total face area of a shape (adaptive BRepGProp.SurfaceProperties_s to GPROP_EPS)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, props, GPROP_EPS)
    return float(props.Mass())


def _unit(v: Sequence[float], what: str = "direction") -> np.ndarray:
    a = np.asarray(v, dtype=float)
    n = float(np.linalg.norm(a))
    if not (math.isfinite(n) and n > 0):
        raise CadError("E_PARAM_RANGE", f"the {what} has zero length", f"pass a non-zero {what}")
    return a / n


def direction(value: Any, what: str = "direction", *, param: str | None = None) -> np.ndarray:
    """A unit vector from a token (+x -x x ... +z) or three finite numbers."""
    fix = "use +x -x +y -y +z -z or [x, y, z]"
    if isinstance(value, str):
        key = value.strip().lower()
        if key not in _DIRS:
            raise CadError("E_PARAM_RANGE", f"{what} {value!r} is not a direction", fix, param=param)
        return np.asarray(_DIRS[key], dtype=float)
    try:
        vals = [float(v) for v in value if not isinstance(v, bool)]
    except (TypeError, ValueError) as exc:
        raise CadError("E_PARAM_TYPE", f"{what} needs three numbers, not {value!r}", fix, param=param) from exc
    if len(vals) != 3 or not all(math.isfinite(v) for v in vals):
        raise CadError("E_PARAM_TYPE", f"{what} needs three finite numbers", fix, param=param)
    return _unit(vals, what)


def _pnt(p: Sequence[float]) -> Any:
    from OCP.gp import gp_Pnt

    return gp_Pnt(float(p[0]), float(p[1]), float(p[2]))


def _dir(v: Sequence[float]) -> Any:
    from OCP.gp import gp_Dir

    return gp_Dir(float(v[0]), float(v[1]), float(v[2]))


def _vec(v: Sequence[float]) -> Any:
    from OCP.gp import gp_Vec

    return gp_Vec(float(v[0]), float(v[1]), float(v[2]))


def _transformed(shape: Any, trsf: Any) -> Any:
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform

    return BRepBuilderAPI_Transform(shape, trsf, True).Shape()


def _b3d(shape: Any) -> Any:
    from build123d import Shape

    return Shape.cast(shape)


def _model(shape: Any, feature: str, role_fn: Callable[..., Any] | None) -> BrepModel:
    from cad_for_ai.kernel.brep import BrepModel

    return BrepModel.from_shape(shape, feature=feature, roles=role_fn)


def _size(model: BrepModel) -> float:
    return max(float(model.size_mm()), 1e-6)


# --- profiles --------------------------------------------------------------------------------------------------------


def as_sketch(model: Any) -> SketchModel:
    """A SketchModel of a sketch or flat profile (flats: the CUT layer, or their only layer, on the XY plane)."""
    from cad_for_ai.kernel.sketch import SketchModel

    if getattr(model, "kind", None) == "sketch":
        return model  # type: ignore[no-any-return]
    if getattr(model, "kind", None) == "flat":
        layers = dict(model.layers)
        layer = "CUT" if "CUT" in layers else (next(iter(layers)) if len(layers) == 1 else None)
        if layer is None:
            raise CadError(
                "E_PARAM_RANGE",
                f"the flat has layers {sorted(layers)} and no CUT layer",
                "pass a flat with a CUT layer (or one layer), or a sketch",
                param="profile",
            )
        keep = ("line", "arc", "circle", "polyline", "spline")
        ents = [dict(e) for e in layers[layer] if e.get("type") in keep]
        return SketchModel(entities=ents)
    raise CadError(
        "E_KERNEL_MISMATCH",
        f"a profile must be a sketch or a flat, not a {getattr(model, 'kind', type(model).__name__)}",
        "pass a sketch (sketch.* ops) or a flat",
        param="profile",
    )


def _sketch_entity(sketch: SketchModel, eid: str) -> Mapping[str, Any] | None:
    for e in sketch.entities:
        if str(e.get("id")) == eid:
            return e
    return None


def edge_key(sketch: SketchModel, edge: Any) -> str:
    """The side key of a profile edge: the key (lib/part/roles.entity_key) of the sketch entity nearest to the
    edge's midpoint, projected onto the sketch plane."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve

    ad = BRepAdaptor_Curve(edge)
    p = ad.Value(0.5 * (ad.FirstParameter() + ad.LastParameter()))
    o, x, n = (np.asarray(v, dtype=float) for v in sketch.plane)
    y = np.cross(n, x)
    d = np.array([p.X(), p.Y(), p.Z()]) - o
    eid = str(sketch.edge_of(np.array([[float(d @ x), float(d @ y)]]))[0])
    ent = _sketch_entity(sketch, eid)
    return roles.entity_key(ent) if ent is not None else eid


def profile_faces(sketch: SketchModel) -> list[Any]:
    """The build123d faces of a sketch's closed profiles (true arcs), on its plane; E_GEOM_EMPTY without one.
    Loops that cross are filled even-odd (what sketch areas and mesh.extrude use): SketchModel.to_faces gives one
    face per outer loop, so overlapping faces are combined by symmetric difference (a repeated face counts once)."""
    with failures.kernel_errors("building the profile face", "close the outline; avoid self-intersections"):
        faces = list(sketch.to_faces())
        if len(faces) > 1:
            faces = _even_odd(faces, np.asarray(sketch.plane[2], dtype=float))
    if not faces:
        raise CadError("E_GEOM_EMPTY", "the sketch has no closed profile", "close the outline", param="profile")
    return faces


def _overlap_area(a: Any, b: Any) -> float:
    """Area of the common part of two coplanar faces (BRepAlgoAPI_Common); 0 for disjoint bounding boxes."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common

    ba, bb = a.bounding_box(), b.bounding_box()
    lo_a, hi_a = (ba.min.X, ba.min.Y, ba.min.Z), (ba.max.X, ba.max.Y, ba.max.Z)
    lo_b, hi_b = (bb.min.X, bb.min.Y, bb.min.Z), (bb.max.X, bb.max.Y, bb.max.Z)
    if any(lo_a[k] > hi_b[k] or lo_b[k] > hi_a[k] for k in range(3)):
        return 0.0
    op = BRepAlgoAPI_Common(a.wrapped, b.wrapped)
    op.Build()
    return area_of(op.Shape()) if op.IsDone() else 0.0


def _even_odd(faces: list[Any], normal: np.ndarray) -> list[Any]:
    """Faces filled by the even-odd rule: unchanged when no two overlap; else the symmetric difference of all of
    them (duplicates dropped first), merged where coplanar pieces share edges, oriented along `normal`."""
    import build123d as bd
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain

    areas = [float(f.area) for f in faces]
    tol = 1e-9 * max(sum(areas), 1.0)
    keep = list(range(len(faces)))
    overlap = False
    for i in range(len(faces)):
        for j in range(i + 1, len(faces)):
            if i not in keep or j not in keep:
                continue
            common = _overlap_area(faces[i], faces[j])
            if common <= tol:
                continue
            if abs(common - areas[i]) <= 1e-6 * areas[i] and abs(common - areas[j]) <= 1e-6 * areas[j]:
                keep.remove(j)  # the same loop drawn twice counts once
            else:
                overlap = True
    faces = [faces[k] for k in keep]
    if not overlap:
        return faces
    acc = faces[0].wrapped
    for f in faces[1:]:
        both = BRepAlgoAPI_Common(acc, f.wrapped)
        both.Build()
        union = BRepAlgoAPI_Fuse(acc, f.wrapped)
        union.Build()
        acc = union.Shape()
        if both.IsDone() and area_of(both.Shape()) > tol:
            cut = BRepAlgoAPI_Cut(acc, both.Shape())
            cut.Build()
            acc = cut.Shape()
    unify = ShapeUpgrade_UnifySameDomain(acc, True, True, True)
    unify.Build()
    out = []
    for topo in _faces_of(unify.Shape()):
        face = bd.Face(topo)
        if area_of(topo) <= tol:
            continue
        n = face.normal_at()
        if float(np.dot([n.X, n.Y, n.Z], normal)) < 0:
            face = bd.Face(topo.Reversed())
        out.append(face)
    return out


def _edges_of(shape: Any) -> list[Any]:
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    out = []
    seen: list[Any] = []
    ex = TopExp_Explorer(shape, TopAbs_EDGE)
    while ex.More():
        e = TopoDS.Edge(ex.Current())
        if not any(e.IsSame(s) for s in seen):
            seen.append(e)
            out.append(e)
        ex.Next()
    return out


def _faces_of(shape: Any) -> list[Any]:
    from cad_for_ai.kernel.brep import _Topo

    return list(_Topo(shape).faces)


def _fuse_all(shapes: Sequence[Any]) -> Any:
    """One compound of several solids (no history needed: the faces of the inputs are named afterwards by IsSame).
    The solids of one sketch do not overlap: profile_faces fills crossing loops even-odd, so they touch at most."""
    if len(shapes) == 1:
        return shapes[0]
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    comp = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(comp)
    for s in shapes:
        builder.Add(comp, s)
    return comp


# --- primitives ------------------------------------------------------------------------------------------------------


def primitive(
    shape: str,
    *,
    size: Sequence[float] | None,
    r: float | None,
    h: float | None,
    r2: float | None,
    minor_r: float | None,
    align: str,
    feature: str,
) -> BrepModel:
    """A box, cylinder, sphere, cone or torus centred at the origin (align center) or with its bounding-box minimum
    at the origin (align min); roles of lib/part/roles.primitive_roles."""
    import build123d as bd

    def need(name: str, value: Any) -> Any:
        if value is None:
            raise CadError("E_PARAM_MISSING", f"shape={shape} needs {name}", f"pass {name}", param=name)
        return value

    al = (bd.Align.CENTER,) * 3 if align == "center" else (bd.Align.MIN,) * 3
    with failures.kernel_errors(f"building the {shape}", "check the dimensions"):
        if shape == "box":
            x, y, z = (float(v) for v in need("size_mm", size))
            if min(x, y, z) <= 0:
                raise CadError(
                    "E_PARAM_RANGE", "size_mm must be > 0 in x, y and z", "pass positive sizes", param="size_mm"
                )
            solid = bd.Box(x, y, z, align=al)
        elif shape == "cylinder":
            solid = bd.Cylinder(float(need("r_mm", r)), float(need("h_mm", h)), align=al)
        elif shape == "cone":
            r1, top = float(need("r_mm", r)), float(r2 or 0.0)
            if abs(r1 - top) < 1e-9:
                raise CadError(
                    "E_PARAM_RANGE", "r2_mm equals r_mm: that is a cylinder", "use shape=cylinder", param="r2_mm"
                )
            solid = bd.Cone(r1, top, float(need("h_mm", h)), align=al)
        elif shape == "sphere":
            solid = bd.Sphere(float(need("r_mm", r)), align=al)
        elif shape == "torus":
            big, small = float(need("r_mm", r)), float(need("minor_r_mm", minor_r))
            if small >= big:
                raise CadError(
                    "E_PARAM_RANGE",
                    "minor_r_mm must be < r_mm (the major radius)",
                    "pass a smaller minor_r_mm",
                    param="minor_r_mm",
                )
            solid = bd.Torus(big, small, align=al)
        else:  # pragma: no cover - the Literal annotation rejects it first
            raise CadError("E_PARAM_RANGE", f"unknown shape {shape!r}", "use box cylinder sphere cone torus")
    topo = failures.check_result(solid, f"part.primitive {shape}", "check the dimensions")
    return _model(topo, feature, roles.primitive_roles(shape))


# --- extrude ---------------------------------------------------------------------------------------------------------


def _prism(face: Any, vec: np.ndarray, sketch: SketchModel, table: roles.RoleTable) -> Any:
    """BRepPrimAPI_MakePrism of one face; records start, end and side[<key>] in `table`."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism

    mk = BRepPrimAPI_MakePrism(face, _vec(vec), False, True)
    mk.Build()
    solid = mk.Shape()
    table.add(mk.FirstShape(), "start")
    table.add(mk.LastShape(), "end")
    for e in _edges_of(face):
        key = edge_key(sketch, e)
        table.add_all(_shapes(mk.Generated(e)), "side", key)
    return solid


def _tapered(face: Any, vec: np.ndarray, taper_deg: float, sketch: SketchModel, table: roles.RoleTable) -> Any:
    """A tapered prism: BRepPrimAPI_MakePrism, then BRepOffsetAPI_DraftAngle on its sides about the profile plane
    (pull = the extrusion direction; a positive angle narrows the solid away from the profile, holes widen). The
    roles follow the prism's record through the draft's Modified answers."""
    from OCP.BRepOffsetAPI import BRepOffsetAPI_DraftAngle
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Pln
    from OCP.TopoDS import TopoDS

    d = _unit(vec)
    fix = "reduce taper_deg or distance_mm (the taper must not close the profile); sides must be lines or arcs"
    with failures.kernel_errors(f"a {taper_deg:g} deg taper", fix, param="taper_deg"):
        mk = BRepPrimAPI_MakePrism(face, _vec(vec), False, True)
        mk.Build()
        prism = mk.Shape()
        sides = [(TopoDS.Face(f), edge_key(sketch, e)) for e in _edges_of(face) for f in _shapes(mk.Generated(e))]
        draft = BRepOffsetAPI_DraftAngle(prism)
        pln = gp_Pln(_pnt(_face_point(face)), _dir(d))
        for f, _key in sides:
            draft.Add(f, _dir(d), math.radians(float(taper_deg)), pln, True)
            if not draft.AddDone():
                raise CadError(
                    "E_GEOM_OP_FAILED", f"a {taper_deg:g} deg taper cannot tilt a side", fix, param="taper_deg"
                )
        draft.Build()
        if not draft.IsDone():
            raise CadError("E_GEOM_OP_FAILED", f"a {taper_deg:g} deg taper failed", fix, param="taper_deg")
        result = draft.Shape()

    def final(f: Any) -> list[Any]:
        # DraftAngle reports drafted faces as Generated, other rebuilt faces as Modified
        return _shapes(draft.Modified(f)) or _shapes(draft.Generated(f)) or [f]

    for f, key in sides:
        table.add_all(final(f), "side", key)
    table.add_all(final(mk.FirstShape()), "start")
    table.add_all(final(mk.LastShape()), "end")
    return result


def _face_point(face: Any) -> np.ndarray:
    from cad_for_ai.kernel.brep import _face_centroid

    return np.asarray(_face_centroid(face), dtype=float)


def _planar_offset(face: Any, d: np.ndarray, origin: np.ndarray) -> float | None:
    """For a planar face perpendicular to d: its signed distance from `origin` along d; else None."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane

    ad = BRepAdaptor_Surface(face, True)
    if ad.GetType() != GeomAbs_Plane:
        return None
    ax = ad.Plane().Axis()
    n = np.array([ax.Direction().X(), ax.Direction().Y(), ax.Direction().Z()])
    if abs(abs(float(n @ d)) - 1.0) > 1e-9:
        return None
    loc = ax.Location()
    return float(np.dot(np.array([loc.X(), loc.Y(), loc.Z()]) - origin, d))


def extrude(
    sketch: SketchModel,
    distance: float,
    *,
    both: bool,
    taper_deg: float,
    feature: str,
    until: tuple[Any, Any] | None = None,
) -> BrepModel:
    """Extrude every closed profile of `sketch` along its normal by `distance` (negative: the other way); both=True
    extrudes distance to each side; taper_deg narrows positive tapers away from the profile; until=(face, frame)
    runs up to the plane of a planar face instead (distance gives only the direction). Roles start end
    side[<key>]."""
    if distance == 0:
        raise CadError("E_PARAM_RANGE", "distance_mm must not be 0", "pass a non-zero distance", param="distance_mm")
    faces = profile_faces(sketch)
    n = np.asarray(sketch.plane[2], dtype=float)
    sign = 1.0 if distance > 0 else -1.0
    d = sign * n
    table = roles.RoleTable()
    solids = []
    if until is not None:
        if both:
            raise CadError(
                "E_PARAM_CONFLICT", "until and both=true exclude each other", "drop both, or drop until", param="both"
            )
        length = _until_length(faces, d, until)
    else:
        length = abs(float(distance))
    for face in faces:
        topo_face = face.wrapped
        if both:
            from OCP.gp import gp_Trsf

            tr = gp_Trsf()
            tr.SetTranslation(_vec(-length * d))
            topo_face = _transformed(topo_face, tr)
        total = 2.0 * length if both else length
        vec = total * d
        if taper_deg:
            if both:
                raise CadError(
                    "E_PARAM_CONFLICT",
                    "taper_deg with both=true is not supported",
                    "extrude each side with its own taper (two part.extrude calls with op=union)",
                    param="taper_deg",
                )
            solids.append(_tapered(topo_face, vec, taper_deg, sketch, table))
        else:
            with failures.kernel_errors("the extrusion", "check that the profile is closed and planar"):
                solids.append(_prism(topo_face, vec, sketch, table))
    shape = _fuse_all(solids)
    model = _model(shape, feature, table)
    if until is not None:
        model = _cut_beyond(model, until, d, feature)
    topo = failures.check_result(model.shape, "part.extrude", "check the profile, distance_mm and taper_deg")
    return model if topo is model.shape else model.evolve(shape=topo)


def _boundary_points(face: Any, n: int = 64) -> list[np.ndarray]:
    """Points on every edge of a face (n + 1 per edge, ends included)."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve

    pts = []
    for e in _edges_of(face):
        ad = BRepAdaptor_Curve(e)
        t0, t1 = ad.FirstParameter(), ad.LastParameter()
        for k in range(n + 1):
            p = ad.Value(t0 + (t1 - t0) * k / n)
            pts.append(np.array([p.X(), p.Y(), p.Z()]))
    return pts


def _bbox_corners(shape: Any) -> np.ndarray:
    """The 8 corners of a shape's bounding box (BRepBndLib, enlarged by its tolerance: an outer bound)."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box)
    lo, hi = box.CornerMin(), box.CornerMax()
    x0, y0, z0, x1, y1, z1 = lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z()
    return np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)], dtype=float)


def _until_length(faces: Sequence[Any], d: np.ndarray, until: tuple[Any, Any]) -> float:
    """An extrusion length that takes every point of the profiles past the plane of the until face (the run is
    linear in the point, so the corners of the profiles' bounding box bound it; plus a margin); the plane must lie
    ahead of some point of the profile boundary."""
    _face, frame = until
    c, nu = np.asarray(frame.origin, dtype=float), np.asarray(frame.normal, dtype=float)
    dn = float(d @ nu)
    if abs(dn) < 1e-9:
        raise CadError(
            "E_PARAM_RANGE",
            "the until face is parallel to the extrusion direction",
            "pick a face the extrusion runs into",
            param="until",
        )
    ahead = [float((c - p) @ nu) / dn for f in faces for p in _boundary_points(f.wrapped)]
    if not ahead or max(ahead) <= 1e-9:
        raise CadError(
            "E_PARAM_RANGE",
            "the until face lies behind the profile",
            "flip the sign of distance_mm, or pick a face ahead of the profile",
            param="until",
        )
    run = max(float((c - p) @ nu) / dn for f in faces for p in _bbox_corners(f.wrapped))
    run = max(run, max(ahead))
    return run + max(1.0, 0.1 * run)


def _cut_beyond(model: BrepModel, until: tuple[Any, Any], d: np.ndarray, feature: str) -> BrepModel:
    """Cut away the part of an extrusion beyond the plane of the until face: the cut face is `end`."""
    _face, frame = until
    nu = np.asarray(frame.normal, dtype=float)
    # the half-space on the far side of the plane, seen along d
    away = nu if float(d @ nu) > 0 else -nu
    tool = halfspace(frame.origin, away, model.bbox(), feature, "end")
    return boolean(model, [tool], "cut", feature=feature, role_fn=roles.constant("end"))


def halfspace(
    origin: Sequence[float],
    normal: Sequence[float],
    around: tuple[Sequence[float], Sequence[float]],
    feature: str,
    role: str,
) -> BrepModel:
    """A box standing on the plane (origin, normal) on the side of `normal` that holds every point of the bounding
    box `around` = (lo, hi) on that side: centred on the box centre's projection onto the plane, as wide as twice
    the box diagonal and as tall as the centre's distance from the plane plus the diagonal. Every face is
    <feature>.<role>."""
    import build123d as bd

    n = _unit(normal, "plane normal")
    o = np.asarray(origin, dtype=float)
    lo, hi = np.asarray(around[0], dtype=float), np.asarray(around[1], dtype=float)
    mid = 0.5 * (lo + hi)
    diag = max(float(np.linalg.norm(hi - lo)), 1.0)
    rise = float((mid - o) @ n)
    centre = mid - rise * n
    half = 2.0 * diag
    height = abs(rise) + 2.0 * diag
    ref = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    x = np.cross(n, ref)
    x /= np.linalg.norm(x)
    plane = bd.Plane(origin=tuple(float(v) for v in centre), x_dir=tuple(float(v) for v in x), z_dir=tuple(n))
    box = plane * bd.Box(2 * half, 2 * half, height, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    return _model(box.wrapped, feature, roles.constant(role))


# --- revolve ---------------------------------------------------------------------------------------------------------


def revolve_axis(sketch: SketchModel, axis: str) -> tuple[np.ndarray, np.ndarray]:
    """(point, unit direction) of a revolve axis: a direction token (x y z, +x ... -z: a global axis through the
    origin) or the id, key or name of a line entity of the sketch (its direction from p0 to p1)."""
    key = axis.strip()
    if key.lower() in _DIRS:
        return np.zeros(3), np.asarray(_DIRS[key.lower()], dtype=float)
    for ent in sketch.entities:
        if key in (str(ent.get("id")), str(ent.get("key", "")), str(ent.get("name", ""))):
            if ent.get("type") != "line":
                raise CadError(
                    "E_PARAM_TYPE",
                    f"axis {axis!r} is a {ent.get('type')}, not a line",
                    "pick a line entity",
                    param="axis",
                )
            p0 = sketch.to_model(np.asarray(ent["p0"], dtype=float))
            p1 = sketch.to_model(np.asarray(ent["p1"], dtype=float))
            return np.asarray(p0, dtype=float), _unit(np.asarray(p1) - np.asarray(p0), "axis line")
    raise CadError(
        "E_PARAM_RANGE",
        f"axis {axis!r} is neither x, y, z (+x ... -z) nor a line of the sketch",
        "use x, y or z, or the id of a (construction) line in the sketch",
        param="axis",
    )


def revolve(sketch: SketchModel, axis: str, angle_deg: float, *, feature: str) -> BrepModel:
    """Revolve the closed profiles about `axis` by angle_deg (360: a full revolution without start and end faces).
    Roles face[<key>] (faces generated from each profile edge), start and end."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1

    a = float(angle_deg)
    if not 0 < abs(a) <= 360:
        raise CadError("E_PARAM_RANGE", "angle_deg must lie in (0, 360]", "pass 360 for a full turn", param="angle_deg")
    point, dirn = revolve_axis(sketch, axis)
    _axis_in_plane(sketch, axis, point, dirn)
    faces = profile_faces(sketch)
    table = roles.RoleTable()
    solids = []
    ax = gp_Ax1(_pnt(point), _dir(dirn))
    for face in faces:
        with failures.kernel_errors("the revolution", "keep the profile on one side of the axis"):
            if abs(abs(a) - 360.0) < 1e-12:
                mk = BRepPrimAPI_MakeRevol(face.wrapped, ax)
            else:
                mk = BRepPrimAPI_MakeRevol(face.wrapped, ax, math.radians(a))
            mk.Build()
            solid = mk.Shape()
        if abs(abs(a) - 360.0) >= 1e-12:
            table.add(mk.FirstShape(), "start")
            table.add(mk.LastShape(), "end")
        profile_edges = [(e, edge_key(sketch, e)) for e in _edges_of(face.wrapped)]
        for e, key in profile_edges:
            table.add_all(_shapes(mk.Generated(e)), "face", key)
        _claim_by_edge_midpoints(table, solid, profile_edges, "face")
        solids.append(solid)
    shape = _fuse_all(solids)
    topo = failures.check_result(
        shape, "part.revolve", "keep the profile on one side of the axis", empty_fix=_AXIS_PLANE_FIX
    )
    return _model(topo, feature, table)


_AXIS_PLANE_FIX = "sketch on a plane that contains the axis (xz or yz to revolve about z), or pick a sketch line"


def _axis_in_plane(sketch: SketchModel, axis: str, point: np.ndarray, dirn: np.ndarray) -> None:
    """A revolve axis must lie in the sketch plane: an axis across the plane sweeps the profile into a flat disc
    (zero volume); E_PARAM_RANGE otherwise."""
    o, _x, n = (np.asarray(v, dtype=float) for v in sketch.plane)
    off = abs(float((point - o) @ n))
    if abs(float(dirn @ n)) > 1e-9 or off > 1e-9 * max(1.0, float(np.linalg.norm(point - o))):
        raise CadError(
            "E_PARAM_RANGE",
            f"axis {axis!r} does not lie in the sketch plane (normal {_fmt_vec(n)}): the revolution has no volume",
            _AXIS_PLANE_FIX,
            param="axis",
        )


def _fmt_vec(v: Sequence[float]) -> str:
    return "[" + ", ".join(f"{float(c) + 0.0:.6g}" for c in v) + "]"


def _claim_by_edge_midpoints(table: roles.RoleTable, solid: Any, edges: Sequence[tuple[Any, str]], role: str) -> None:
    """Name faces the algorithm's record left out (BRepPrimAPI_MakeRevol reports no face for a profile edge square
    to the axis in a full turn): a face through the midpoint of a profile edge was swept from it."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex

    for f in _faces_of(solid):
        if table.lookup(f) is not None:
            continue
        for e, key in edges:
            ad = BRepAdaptor_Curve(e)
            mid = ad.Value(0.5 * (ad.FirstParameter() + ad.LastParameter()))
            if _distance_shapes(BRepBuilderAPI_MakeVertex(mid).Vertex(), f) < 1e-7:
                table.add(f, role, key)
                break


def _distance_shapes(a: Any, b: Any) -> float:
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    d = BRepExtrema_DistShapeShape(a, b)
    return float(d.Value()) if d.IsDone() else math.inf


# --- sweep and loft --------------------------------------------------------------------------------------------------


def _wire_of_edges(edges: Sequence[Any]) -> Any:
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeWire

    mk = BRepBuilderAPI_MakeWire()
    for e in edges:
        mk.Add(e)
    if not mk.IsDone():
        raise CadError(
            "E_GEOM_OP_FAILED",
            "the path edges do not join into one wire",
            "select edges that join end to end",
            param="path",
        )
    return mk.Wire()


def path_wire(selection: Any) -> Any:
    """The sweep path of a selection: sketch entities (on the sketch plane) or edges of a B-rep, joined into one
    wire."""
    from cad_for_ai.kernel.sketch import _b3d_edges

    model = selection.model
    if model is None:
        raise CadError(
            "E_PARAM_TYPE", "the path selects no model", "use rail::e0+e1 or model::edges(...)", param="path"
        )
    if model.kind in ("sketch", "flat"):
        from build123d import Plane, Vector

        sk = as_sketch(model) if model.kind == "flat" else model
        o, x, n = sk.plane
        place = Plane(origin=Vector(*o), x_dir=Vector(*x), z_dir=Vector(*n)).location
        edges = []
        for name in selection.names:
            ent = _sketch_entity(sk, name.split("/")[-1])
            if ent is None:
                continue
            edges += [(place * e).wrapped for e in _b3d_edges(ent)]
        if not edges:
            raise CadError("E_REF_NOT_FOUND", "the path selects no sketch edge", "select lines or arcs", param="path")
        return _wire_of_edges(edges)
    if model.kind == "brep":
        if selection.kind != "edge":
            raise CadError("E_PARAM_TYPE", f"the path selects {selection.kind}s", "select edges", param="path")
        all_edges = model.edges()
        return _wire_of_edges([all_edges[i] for i in selection.ids])
    raise CadError(
        "E_KERNEL_MISMATCH",
        f"a {model.kind} cannot give a sweep path",
        "use sketch entities or B-rep edges",
        param="path",
    )


def _wires_of_face(face: Any) -> tuple[Any, list[Any]]:
    """(outer wire, inner wires) of a build123d face."""
    return face.outer_wire().wrapped, [w.wrapped for w in face.inner_wires()]


def sweep(sketch: SketchModel, spine: Any, *, frenet: bool, feature: str) -> BrepModel:
    """Sweep each closed profile along the spine wire (BRepOffsetAPI_MakePipeShell; frenet=True keeps the Frenet
    frame, else the corrected Frenet frame; sharp corners of the path are mitred); holes are swept and cut. Roles
    start end side[<key>]."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepBuilderAPI import BRepBuilderAPI_RightCorner
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipeShell

    faces = profile_faces(sketch)
    table = roles.RoleTable()
    solids = []

    def pipe(wire: Any) -> Any:
        mk = BRepOffsetAPI_MakePipeShell(spine)
        mk.SetMode(bool(frenet))  # False: corrected Frenet
        mk.SetTransitionMode(BRepBuilderAPI_RightCorner)  # sharp path corners: mitred joints
        mk.Add(wire, False, False)
        mk.Build()
        if not mk.IsDone():
            raise CadError("E_GEOM_OP_FAILED", "the sweep failed", "check that the profile fits along the path")
        mk.MakeSolid()
        table.add(mk.FirstShape(), "start")
        table.add(mk.LastShape(), "end")
        for e in _edges_of(wire):
            table.add_all(_shapes(mk.Generated(e)), "side", edge_key(sketch, e))
        return mk.Shape()

    for face in faces:
        outer, inner = _wires_of_face(face)
        with failures.kernel_errors("the sweep", "keep the profile small against the path's curvature; try frenet"):
            body = pipe(outer)
            for w in inner:
                hole = pipe(w)
                cut = BRepAlgoAPI_Cut(body, hole)
                cut.Build()
                table.carry(cut)  # the holed caps keep start / end
                body = cut.Shape()
        solids.append(body)
    shape = _fuse_all(solids)
    topo = failures.check_result(
        shape,
        "part.sweep",
        "keep the profile small against the path's curvature",
        empty_fix="draw the profile across the path (its plane normal to the path's start), not in the path's plane",
    )
    out = _model(topo, feature, table)
    return out


def path_gap(faces: Sequence[Any], spine: Any) -> tuple[float, np.ndarray, float]:
    """(distance from the path's start point to the nearest profile face, that start point, profile size): a
    profile far from its path is swept "as placed", away from the path."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepTools import BRepTools_WireExplorer

    ex = BRepTools_WireExplorer(spine)
    vertex = ex.CurrentVertex()
    from OCP.BRep import BRep_Tool

    p = BRep_Tool.Pnt_s(vertex)
    start = np.array([p.X(), p.Y(), p.Z()])
    probe = BRepBuilderAPI_MakeVertex(p).Vertex()
    gap = min(_distance_shapes(probe, f.wrapped) for f in faces)
    corners = np.vstack([_bbox_corners(f.wrapped) for f in faces])
    size = float(np.linalg.norm(corners.max(axis=0) - corners.min(axis=0)))
    return gap, start, size


def loft(sketches: Sequence[SketchModel], *, ruled: bool, feature: str) -> BrepModel:
    """Loft through one closed profile per sketch (BRepOffsetAPI_ThruSections, solid); profiles with the same
    number of holes loft their holes too. Roles start end side[k] (k = edge index in the first profile: its outer
    wire first, then each hole's wire)."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections

    if len(sketches) < 2:
        raise CadError("E_PARAM_RANGE", "a loft needs at least two profiles", "pass two or more", param="profiles")
    sections = []
    for i, sk in enumerate(sketches):
        faces = profile_faces(sk)
        if len(faces) != 1:
            raise CadError(
                "E_PARAM_RANGE",
                f"profiles[{i}] has {len(faces)} closed profiles; a loft section needs exactly one",
                "split the sketch, one outline per section",
                param="profiles",
            )
        sections.append(_wires_of_face(faces[0]))
    holes = {len(inner) for _o, inner in sections}
    if len(holes) != 1:
        raise CadError(
            "E_PARAM_RANGE",
            "the profiles have different numbers of holes",
            "give every section the same holes, or loft the outlines and cut the holes",
            param="profiles",
        )
    table = roles.RoleTable()

    def thru(wires: Sequence[Any], k0: int, caps: bool) -> tuple[Any, int]:
        mk = BRepOffsetAPI_ThruSections(True, bool(ruled), 1e-6)
        for w in wires:
            mk.AddWire(w)
        mk.Build()
        if not mk.IsDone():
            raise CadError("E_GEOM_OP_FAILED", "the loft failed", "check the section order and orientation")
        if caps:
            table.add(mk.FirstShape(), "start")
            table.add(mk.LastShape(), "end")
        edges = _ordered_wire_edges(wires[0])
        for k, e in enumerate(edges):
            table.add_all(_shapes(mk.Generated(e)), "side", str(k0 + k))
        return mk.Shape(), len(edges)

    with failures.kernel_errors("the loft", "check that the sections do not cross; try ruled=true"):
        body, k = thru([outer for outer, _i in sections], 0, True)
        for j in range(next(iter(holes))):
            hole, nk = thru([inner[j] for _o, inner in sections], k, False)  # bore walls continue the side index
            k += nk
            cut = BRepAlgoAPI_Cut(body, hole)
            cut.Build()
            table.carry(cut)  # the holed caps keep start / end
            body = cut.Shape()
    topo = failures.check_result(
        body,
        "part.loft",
        "check that the sections do not cross; try ruled=true",
        empty_fix="place the sections apart along the loft (each sketch on its own plane, e.g. part_rect z_mm)",
    )
    return _model(topo, feature, table)


def _ordered_wire_edges(wire: Any) -> list[Any]:
    from OCP.BRepTools import BRepTools_WireExplorer

    out = []
    ex = BRepTools_WireExplorer(wire)
    while ex.More():
        out.append(ex.Current())
        ex.Next()
    return out


# --- booleans --------------------------------------------------------------------------------------------------------


def boolean(
    a: BrepModel,
    tools: Sequence[BrepModel],
    op: str,
    *,
    feature: str,
    role_fn: Callable[..., Any] | None = None,
    ctx: Any = None,
    solid: bool = True,
    warn_no_effect: bool = False,
) -> BrepModel:
    """a op tools (union: fuse, cut, intersect: common one tool after the other) with build123d's recorded history
    and clean-up; faces of `a` and of the tools keep their names. warn_no_effect: a union or cut that leaves the
    volume unchanged warns W_PART_NO_EFFECT to ctx (the tool misses the model, or lies inside it)."""
    import build123d as bd

    if not tools:
        raise CadError("E_PARAM_MISSING", "no tool body", "pass at least one tool", param="b")
    base = a.b3d()
    others = [t.b3d() for t in tools]
    with failures.kernel_errors(f"the {op}", BOOLEAN_FIX):
        if op == "union":
            res = base.fuse(*others)
            hist = getattr(res, "_history", None)
        elif op == "cut":
            res = base.cut(*others)
            hist = getattr(res, "_history", None)
        elif op == "intersect":
            shape, hist = _common(a.shape, [t.shape for t in tools])
            res = bd.Shape.cast(shape) if shape is not None and not shape.IsNull() else None
        else:  # pragma: no cover - Literal-checked
            raise CadError("E_PARAM_RANGE", f"unknown boolean op {op!r}", "use union cut intersect", param="op")
    if res is None or res.wrapped is None or res.wrapped.IsNull():
        raise CadError("E_GEOM_EMPTY", f"the {op} left nothing", "make the bodies overlap")
    if solid and failures.count_solids(res.wrapped) == 0:
        raise CadError(
            "E_GEOM_EMPTY",
            f"the {op} left no solid",
            "the tool removed everything or the bodies do not overlap: move the tool",
        )
    topo = failures.check_result(res.wrapped, f"the {op}", BOOLEAN_FIX, solid=solid)
    if warn_no_effect and ctx is not None and op in ("union", "cut"):
        before, after = volume_of(a.shape), volume_of(topo)
        if abs(after - before) <= 1e-9 * max(abs(before), 1.0):
            where = "misses the model" if op == "cut" else "lies inside the model"
            ctx.warn(
                "W_PART_NO_EFFECT",
                f"the {op} left the volume unchanged ({before:.6g} mm3): the tool {where}",
                op=op,
                volume_mm3=before,
            )
    return a.derive(topo, hist, feature=feature, roles=role_fn, inputs=list(tools), ctx=ctx)


def _common(shape: Any, tools: Sequence[Any]) -> tuple[Any, Any]:
    """shape intersected with each tool in turn (BRepAlgoAPI_Common), then cleaned (UnifySameDomain); the history of
    every step merged (build123d's intersect records none)."""
    from build123d.topology.history import ShapeHistory
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain

    current = shape
    hist = None
    for tool in tools:
        op = BRepAlgoAPI_Common()
        op.SetArguments(_shape_list([current]))
        op.SetTools(_shape_list([tool]))
        op.Build()
        if not op.IsDone():
            raise CadError("E_GEOM_OP_FAILED", "the intersection failed", BOOLEAN_FIX)
        step = ShapeHistory.from_boolean(op, before=[current], brought=[tool])
        hist = step if hist is None else hist.merge(step)
        current = op.Shape()
    up = ShapeUpgrade_UnifySameDomain(current, True, True, True)
    up.Build()
    if hist is not None:
        hist.merge(ShapeHistory.from_unify(up))
    return up.Shape(), hist


def combine(model: BrepModel | None, tool: BrepModel, op: str, *, feature: str, ctx: Any = None) -> BrepModel:
    """op new: the tool itself; union/cut: model op tool, the tool's faces keeping their names."""
    if op == "new":
        return tool
    if model is None:
        raise CadError(
            "E_PARAM_MISSING", f"op={op} needs model", "pass model (the body to add to or cut from)", param="model"
        )
    return boolean(model, [tool], op, feature=feature, ctx=ctx, warn_no_effect=True)


# --- fillet and chamfer ----------------------------------------------------------------------------------------------


def _faulty_edges(mk: Any) -> list[Any]:
    """The selected edges in faulty contours of a failed BRepFilletAPI_MakeFillet (guarded: contours past
    NbContours have no spine)."""
    out = []
    try:
        for i in range(1, mk.NbFaultyContours() + 1):
            c = mk.FaultyContour(i)
            if not 1 <= c <= mk.NbContours():
                continue
            for j in range(1, mk.NbEdges(c) + 1):
                out.append(mk.Edge(c, j))
    except Exception:  # noqa: BLE001
        return out
    return out


def _edge_names(model: BrepModel, edges: Sequence[Any]) -> list[str]:
    topo = model._topo()
    names = []
    for e in edges:
        i = topo.edge_id(e)
        if i >= 0:
            names.append(model.edge_name(i) or f"edge:{i}")
    return names


def _upper_radius(model: BrepModel, r: float) -> float:
    return max(2.0 * r, _size(model))


def fillet(
    model: BrepModel,
    edge_ids: Sequence[int],
    radius: float,
    *,
    feature: str,
    ctx: Any = None,
    want_max: bool = True,
) -> tuple[BrepModel, float | None]:
    """Round the edges with `radius` (BRepFilletAPI_MakeFillet); roles blend[<edge name>] (corner patches
    blend[<vertex name>]). Returns (model, the largest radius that works on these edges within 0.01 mm, or None
    with want_max=False). A failure raises E_GEOM_OP_FAILED naming the failing edges, with retry.radius_mm = 0.95 x
    the largest radius that works."""
    from build123d.topology.history import ShapeHistory
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet

    solid = model.shape
    all_edges = model.edges()
    edges = [all_edges[i] for i in edge_ids]
    check = getattr(ctx, "check_cancel", None)
    mk = BRepFilletAPI_MakeFillet(solid)
    for e in edges:
        mk.Add(float(radius), e)
    ok = False
    try:
        mk.Build()
        ok = bool(mk.IsDone()) and bool(BRepCheck_Analyzer(mk.Shape()).IsValid())
    except Exception:  # noqa: BLE001
        ok = False
    if not ok:
        bad = _edge_names(model, _faulty_edges(mk))
        limit = failures.max_radius(
            lambda r: failures.fillet_works(solid, edges, r), lo=0.0, hi=float(radius), tol_mm=0.01, check=check
        )
        where = f" on edge {bad[0]}" + (f" (+{len(bad) - 1} more)" if len(bad) > 1 else "") if bad else ""
        if limit <= 0.01:
            raise CadError(
                "E_GEOM_OP_FAILED",
                f"radius_mm={radius:g} failed{where}: no radius works on these edges",
                "fillet fewer edges at once, or fillet before the features that crowd them",
                param="radius_mm",
            )
        retry = failures.retry_value(limit)
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"radius_mm={radius:g} failed{where}: the largest radius that works is {limit:.3f} mm",
            f"use radius_mm <= {retry:g}, or fillet before the features that crowd the edges",
            param="radius_mm",
            retry={"radius_mm": retry},
        )
    result = mk.Shape()
    hist = ShapeHistory.from_algorithm(mk, [solid], result)
    out = model.derive(result, hist, feature=feature, roles=roles.from_generated("blend"), ctx=ctx)
    best = None
    if want_max:
        hi = _upper_radius(model, float(radius))
        best = failures.max_radius(
            lambda r: failures.fillet_works(solid, edges, r), lo=float(radius), hi=hi, tol_mm=0.01, check=check
        )
    return out, best


def blend_edges(model: BrepModel, edge_ids: Sequence[int]) -> tuple[list[int], list[str]]:
    """(edge ids between two distinct faces, names of the others): seams (a face meeting itself) and free edges
    cannot be rounded; OCCT skips them. E_PARAM_TYPE when no edge is left."""
    topo = model._topo()
    kept, skipped = [], []
    for i in edge_ids:
        if len(set(topo.edge_faces[i])) >= 2:
            kept.append(i)
        else:
            skipped.append(model.edge_name(i) or f"edge:{i}")
    if not kept:
        raise CadError(
            "E_PARAM_TYPE",
            f"edge {skipped[0]} joins no two faces (a seam or a free edge): it cannot be rounded",
            "pick edges between two faces (no seams, no free edges)",
            param="edges",
        )
    return kept, skipped


def chamfer_faces(model: BrepModel, edge_ids: Sequence[int]) -> list[Any]:
    """For each edge, the face distance_mm is measured on: the first of its two faces in byte-wise name order (the
    first operand of the edge name)."""
    topo = model._topo()
    out = []
    for i in edge_ids:
        fids = sorted(set(topo.edge_faces[i]), key=lambda f: (model.names.name(f) or "~").encode("utf-8"))
        if len(fids) < 2:
            raise CadError(
                "E_PARAM_TYPE",
                f"edge {model.edge_name(i) or i} has {len(fids)} face(s); chamfers need edges between two faces",
                "pick edges between two faces (no seams, no free edges)",
                param="edges",
            )
        out.append(topo.faces[fids[0]])
    return out


def chamfer(
    model: BrepModel,
    edge_ids: Sequence[int],
    distance: float,
    *,
    distance2: float | None,
    angle_deg: float | None,
    feature: str,
    ctx: Any = None,
) -> BrepModel:
    """Bevel the edges (BRepFilletAPI_MakeChamfer): equal distances, two distances (distance on the first face of
    the edge name, distance2 on the second) or a distance and an angle (AddDA: the bevel at angle_deg to the first
    face, so the second setback is d sin a / sin(phi + a) on an edge of dihedral angle phi); roles
    bevel[<edge name>]. A failure raises E_GEOM_OP_FAILED with retry.distance_mm = 0.95 x the largest distance
    that works (distance2_mm scaled with it, the angle kept)."""
    from build123d.topology.history import ShapeHistory
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer

    solid = model.shape
    all_edges = model.edges()
    edges = [all_edges[i] for i in edge_ids]
    faces = chamfer_faces(model, edge_ids)
    angle = None
    if angle_deg is not None:
        if not 0.0 < float(angle_deg) < 90.0:
            raise CadError("E_PARAM_RANGE", "angle_deg must lie in (0, 90)", "pass 45", param="angle_deg")
        angle = math.radians(float(angle_deg))
    ratio = float(distance2) / float(distance) if distance2 is not None else 1.0

    def build(d: float) -> Any:
        mk = BRepFilletAPI_MakeChamfer(solid)
        for e, f in zip(edges, faces):
            if angle is not None:
                mk.AddDA(float(d), angle, e, f)
            elif distance2 is None:
                mk.Add(float(d), e)
            else:
                mk.Add(float(d), float(d) * ratio, e, f)
        mk.Build()
        return mk

    ok = False
    mk = None
    try:
        mk = build(float(distance))
        ok = bool(mk.IsDone()) and bool(BRepCheck_Analyzer(mk.Shape()).IsValid())
    except Exception:  # noqa: BLE001
        ok = False
    if not ok or mk is None:

        def works(d: float) -> bool:
            try:
                m = build(d)
                return bool(m.IsDone()) and bool(BRepCheck_Analyzer(m.Shape()).IsValid())
            except Exception:  # noqa: BLE001
                return False

        limit = failures.max_radius(
            works, lo=0.0, hi=float(distance), tol_mm=0.01, check=getattr(ctx, "check_cancel", None)
        )
        if limit <= 0.01:
            raise CadError(
                "E_GEOM_OP_FAILED",
                f"distance_mm={distance:g} failed: no chamfer works on these edges",
                "chamfer fewer edges at once, or chamfer before the features that crowd them",
                param="distance_mm",
            )
        retry = failures.retry_value(limit)
        patch: dict[str, float] = {"distance_mm": retry}
        fix = f"use distance_mm <= {retry:g}"
        if distance2 is not None:
            # the bisection kept distance2 / distance fixed: so does the patch
            patch["distance2_mm"] = math.floor(retry * ratio * 1000.0) / 1000.0
            fix += f" with distance2_mm <= {patch['distance2_mm']:g} (the same ratio)"
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"distance_mm={distance:g} failed: the largest distance that works is {limit:.3f} mm",
            fix,
            param="distance_mm",
            retry=patch,
        )
    result = mk.Shape()
    hist = ShapeHistory.from_algorithm(mk, [solid], result)
    return model.derive(result, hist, feature=feature, roles=roles.from_generated("bevel"), ctx=ctx)


# --- shell, offset, draft --------------------------------------------------------------------------------------------


def _shape_list(shapes: Sequence[Any]) -> Any:
    """An OCP list of shapes (TopTools_ListOfShape) for the offset and draft algorithms."""
    try:
        from OCP.collections import List_TopoDS_Shape as ShapeList  # OCP 8
    except ImportError:  # pragma: no cover - OCP 7.x
        from OCP.TopTools import TopTools_ListOfShape as ShapeList  # type: ignore[attr-defined,no-redef]

    lst = ShapeList()
    for s in shapes:
        lst.Append(s)
    return lst


def shell(
    model: BrepModel,
    open_ids: Sequence[int],
    thickness: float,
    *,
    inward: bool,
    feature: str,
    ctx: Any = None,
) -> BrepModel:
    """Hollow a solid to walls of `thickness` (BRepOffsetAPI_MakeThickSolid, intersection joins), opening the faces
    in open_ids; without open faces the result is a closed solid with an inner void (the model minus its inward
    offset). Roles inner[<face name>]."""
    from build123d.topology.history import ShapeHistory
    from OCP.BRepOffset import BRepOffset_Skin
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid
    from OCP.GeomAbs import GeomAbs_Arc, GeomAbs_Intersection

    t = float(thickness)
    fix = "use a smaller thickness_mm (walls must not meet), or open other faces"
    if not open_ids:
        inner = _offset_shape(model.shape, -t if inward else t, arc=not inward)
        if failures.count_solids(inner) == 0:
            raise CadError("E_GEOM_OP_FAILED", "the offset for the void failed", fix, param="thickness_mm")
        if inward:
            cutter = _named_offset(model, inner, feature, "inner")
            return boolean(model, [cutter], "cut", feature=feature, ctx=ctx)
        grown = _named_offset(model, inner, feature, "outer")
        inside = model.evolve(names=roles.renamed(model, lambda n: roles.copy_name(n, feature, role="inner")).names)
        return boolean(grown, [inside], "cut", feature=feature, ctx=ctx)
    faces = model.faces()
    closing = [faces[i] for i in open_ids]
    mk = BRepOffsetAPI_MakeThickSolid()
    with failures.kernel_errors(f"a {t:g} mm shell", fix, param="thickness_mm"):
        mk.MakeThickSolidByJoin(
            model.shape,
            _shape_list(closing),
            -t if inward else t,
            1e-4,
            BRepOffset_Skin,
            False,
            False,
            GeomAbs_Intersection if inward else GeomAbs_Arc,
        )
        mk.Build()
        if not mk.IsDone():
            raise CadError("E_GEOM_OP_FAILED", f"a {t:g} mm shell failed", fix, param="thickness_mm")
        result = mk.Shape()
    topo = failures.check_result(result, f"a {t:g} mm shell", fix)
    before, after = volume_of(model.shape), volume_of(topo)
    # OCCT returns the input unchanged when the inner offset collapses (walls that would meet). A shell's volume is
    # its walls, so only an inward shell must come out smaller than the solid; an outward one may be either.
    unchanged = topo.IsSame(model.shape) or abs(after - before) <= 1e-9 * max(before, 1.0)
    if unchanged or (inward and after >= before):
        raise CadError("E_GEOM_OP_FAILED", f"a {t:g} mm shell left the solid unchanged", fix, param="thickness_mm")
    hist = ShapeHistory.from_algorithm(mk, [model.shape], topo)
    return model.derive(topo, hist, feature=feature, roles=join_roles(model, "inner", "blend"), ctx=ctx)


def _offset_shape(shape: Any, distance: float, *, arc: bool) -> Any:
    from OCP.BRepOffset import BRepOffset_Skin
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape
    from OCP.GeomAbs import GeomAbs_Arc, GeomAbs_Intersection

    mk = BRepOffsetAPI_MakeOffsetShape()
    mk.PerformByJoin(
        shape, float(distance), 1e-4, BRepOffset_Skin, False, False, GeomAbs_Arc if arc else GeomAbs_Intersection
    )
    if not mk.IsDone():
        raise CadError("E_GEOM_OP_FAILED", f"offset by {distance:g} mm failed", "use a smaller distance")
    shape_out = mk.Shape()
    return _solidify(shape_out)


def _solidify(shape: Any) -> Any:
    """A shell result of an offset made into a solid (MakeOffsetShape returns a shell for solids)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
    from OCP.ShapeFix import ShapeFix_Solid
    from OCP.TopAbs import TopAbs_SHELL
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    if failures.count_solids(shape) > 0:
        return shape
    ex = TopExp_Explorer(shape, TopAbs_SHELL)
    if not ex.More():
        return shape
    mk = BRepBuilderAPI_MakeSolid(TopoDS.Shell(ex.Current()))
    fixer = ShapeFix_Solid(mk.Solid())
    fixer.Perform()
    return fixer.Solid()


def _named_offset(model: BrepModel, shape: Any, feature: str, role: str) -> BrepModel:
    """An offset body named face by face after the model face it was offset from (nearest by fingerprint):
    <feature>.<role>[<face name>]."""
    from cad_for_ai.kernel.brep import BrepModel as _BM
    from cad_for_ai.kernel.names import NameTable

    tmp = _model(shape, feature, None)
    table = NameTable()
    src = [(model.names.name(i) or f"face{i}", model.face_props(i)) for i in range(len(model.faces()))]
    for j in range(len(tmp.faces())):
        p = tmp.face_props(j)
        best, best_d = None, math.inf
        for nm, q in src:
            if q.type != p.type:
                continue
            if p.normal is not None and q.normal is not None and float(np.dot(p.normal, q.normal)) < 0.999:
                continue
            if p.axis is not None and q.axis is not None and abs(float(np.dot(p.axis, q.axis))) < 0.999:
                continue
            d = math.dist(p.centroid_mm, q.centroid_mm)
            if d < best_d:
                best, best_d = nm, d
        join = None if best is not None else attribute_join(model, p)
        if best is not None:
            table.add(roles.copy_name(best, feature, role=role), [j])
        elif join is not None:
            table.add(f"{feature}.blend[{join}]", [j])
        else:
            table.add(f"{feature}.{role}", [j])
    return _BM(shape=tmp.shape, names=table)


def attribute_join(model: BrepModel, p: Any) -> str | None:
    """The source edge or vertex a rounded join of an offset grew from, by geometry: a cylinder whose axis is a
    straight edge, a sphere centred on a vertex, a torus about a circular edge (same centre and axis)."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve

    tol = 1e-6 * _size(model) + 1e-9
    if p.type == "cyl" and p.axis is not None and p.axis_point_mm is not None:
        a, o = np.asarray(p.axis, dtype=float), np.asarray(p.axis_point_mm, dtype=float)
        for i in range(len(model.edges())):
            ep = model.edge_props(i)
            if ep.type != "line" or ep.dir is None or abs(float(np.dot(ep.dir, a))) < 1 - 1e-9:
                continue
            m = np.asarray(ep.midpoint_mm, dtype=float) - o
            if float(np.linalg.norm(m - float(m @ a) * a)) <= tol:
                return model.edge_name(i) or None
    if p.type == "sphere" and p.axis_point_mm is not None:
        c = np.asarray(p.axis_point_mm, dtype=float)
        for k in range(len(model.vertices())):
            if math.dist(model.vertex_point(k), c) <= tol:
                return model.vertex_name(k) or None
    if p.type == "torus" and p.axis is not None and p.axis_point_mm is not None:
        a, c = np.asarray(p.axis, dtype=float), np.asarray(p.axis_point_mm, dtype=float)
        edges = model.edges()
        for i in range(len(edges)):
            ep = model.edge_props(i)
            if ep.type != "circle" or ep.dir is None or abs(float(np.dot(ep.dir, a))) < 1 - 1e-9:
                continue
            loc = BRepAdaptor_Curve(edges[i]).Circle().Location()
            if math.dist((loc.X(), loc.Y(), loc.Z()), c) <= tol:
                return model.edge_name(i) or None
    return None


def join_roles(model: BrepModel, face_role: str | None, join_role: str) -> Callable[..., Any]:
    """Roles of offset-like results: faces generated from an edge or vertex -> join_role[<its name>]; from a face
    -> face_role[<its name>] (when given); other new faces -> join_role[<edge or vertex>] by geometry
    (attribute_join), else the kernel default."""

    def role_fn(i: int, face: Any, origin: Any) -> tuple[str, str | None] | None:
        kind = getattr(origin, "kind", None)
        if kind == "generated" and origin.from_name:
            if origin.from_kind in ("edge", "vertex"):
                return (join_role, str(origin.from_name))
            if origin.from_kind == "face" and face_role is not None:
                return (face_role, str(origin.from_name))
        name = attribute_join(model, _props(face, i))
        return (join_role, name) if name else None

    return role_fn


def offset(model: BrepModel, distance: float, *, feature: str, ctx: Any = None) -> BrepModel:
    """Offset every face by `distance` (BRepOffsetAPI_MakeOffsetShape, arc joins: growing a box rounds its edges
    and corners, Steiner's formula; shrinking keeps sharp edges). Faces keep their names; the rounded joins are
    blend[<edge or vertex name>]."""
    from OCP.BRepOffset import BRepOffset_Skin
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape
    from OCP.GeomAbs import GeomAbs_Arc, GeomAbs_Intersection

    d = float(distance)
    if d == 0:
        raise CadError("E_PARAM_RANGE", "distance_mm must not be 0", "pass a non-zero distance", param="distance_mm")
    fix = "use a smaller distance (inward offsets must not close the part)"
    mk = BRepOffsetAPI_MakeOffsetShape()
    with failures.kernel_errors(f"an offset by {d:g} mm", fix, param="distance_mm"):
        mk.PerformByJoin(
            model.shape, d, 1e-4, BRepOffset_Skin, False, False, GeomAbs_Arc if d > 0 else GeomAbs_Intersection
        )
        if not mk.IsDone():
            raise CadError("E_GEOM_OP_FAILED", f"an offset by {d:g} mm failed", fix, param="distance_mm")
        raw = mk.Shape()
    result = _solidify(raw)
    topo = failures.check_result(result, f"an offset by {d:g} mm", fix)
    before, after = volume_of(model.shape), volume_of(topo)
    if (after <= before) if d > 0 else (after >= before or after <= 0):
        raise CadError(
            "E_GEOM_OP_FAILED", f"an offset by {d:g} mm did not grow or shrink the solid", fix, param="distance_mm"
        )
    hist = rebuilt_history(mk, [model.shape], raw)
    return model.derive(topo, hist, feature=feature, roles=join_roles(model, None, "blend"), ctx=ctx)


def draft(
    model: BrepModel,
    face_ids: Sequence[int],
    angle_deg: float,
    *,
    pull: Sequence[float],
    neutral: tuple[Sequence[float], Sequence[float]] | None,
    feature: str,
    ctx: Any = None,
) -> BrepModel:
    """Tilt faces by angle_deg about the neutral plane (BRepOffsetAPI_DraftAngle): a positive angle opens the faces
    toward `pull` (the part narrows along pull, as a mould needs). The neutral plane defaults to the plane normal to
    pull through the model's lowest point along pull. Drafted faces keep their names."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepOffsetAPI import BRepOffsetAPI_DraftAngle
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane
    from OCP.gp import gp_Pln

    a = float(angle_deg)
    if not -89.0 < a < 89.0 or a == 0:
        raise CadError(
            "E_PARAM_RANGE", "angle_deg must lie in (-89, 89) and not be 0", "pass 1 to 5", param="angle_deg"
        )
    p = direction(pull, "pull")
    if neutral is None:
        lo, hi = model.bbox()
        corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        lowest = corners[int(np.argmin(corners @ p))]
        origin, normal = lowest, p
    else:
        origin, normal = np.asarray(neutral[0], dtype=float), _unit(neutral[1], "neutral normal")
    faces = model.faces()
    mk = BRepOffsetAPI_DraftAngle(model.shape)
    pln = gp_Pln(_pnt(origin), _dir(normal))
    for i in face_ids:
        t = BRepAdaptor_Surface(faces[i], True).GetType()
        if t not in (GeomAbs_Plane, GeomAbs_Cylinder, GeomAbs_Cone):
            raise CadError(
                "E_PARAM_TYPE",
                f"face {model.names.name(i) or i} is not a plane, cylinder or cone",
                "draft planar, cylindrical or conical faces only",
                param="faces",
            )
        mk.Add(faces[i], _dir(p), math.radians(a), pln, True)
        if not mk.AddDone():
            raise CadError(
                "E_GEOM_OP_FAILED",
                f"the draft cannot be applied to face {model.names.name(i) or i}",
                "a face whose normal is along pull (a top or bottom) cannot be drafted: pick the walls "
                "(faces(parallel=z) for pull +z), or another neutral plane",
                param="faces",
            )
    with failures.kernel_errors("the draft", "use a smaller angle_deg or another neutral plane", param="angle_deg"):
        mk.Build()
        if not mk.IsDone():
            raise CadError("E_GEOM_OP_FAILED", "the draft failed", "use a smaller angle_deg", param="angle_deg")
        result = mk.Shape()
    topo = failures.check_result(result, "the draft", "use a smaller angle_deg or another neutral plane")
    return model.derive(topo, rebuilt_history(mk, [model.shape], topo), feature=feature, ctx=ctx)


def rebuilt_history(algo: Any, inputs: Sequence[Any], result: Any) -> Any:
    """A ShapeHistory of an algorithm that reports rebuilt sub-shapes as Generated from a sub-shape of the same kind
    (BRepOffsetAPI_DraftAngle reports each drafted face so): those count as modified, so the faces keep their
    names; generated shapes of other kinds stay generated."""
    from build123d.topology.history import ShapeHistory, tracked_subshapes
    from OCP.collections import Map_TopoDS_Shape_TopTools_ShapeMapHasher as ShapeMap

    hist = ShapeHistory(before=list(inputs))
    present = ShapeMap()
    for sub in tracked_subshapes([result]):
        present.Add(sub)
    for sub in tracked_subshapes(inputs):
        try:
            mods = _shapes(algo.Modified(sub))
        except Exception:  # noqa: BLE001
            mods = []
        try:
            gens = _shapes(algo.Generated(sub))
        except Exception:  # noqa: BLE001
            gens = []
        same = [g for g in gens if g.ShapeType() == sub.ShapeType()]
        for m in mods + same:
            hist.wrapped.AddModified(sub, m)
        for g in gens:
            if g.ShapeType() != sub.ShapeType():
                hist.wrapped.AddGenerated(sub, g)
        if not mods and not same and not present.Contains(sub):
            hist.wrapped.Remove(sub)
    return hist


# --- holes -----------------------------------------------------------------------------------------------------------


def hole_frame(model: BrepModel, face_id: int) -> FaceFrame:
    """The part.hole frame of a planar face (E_PARAM_TYPE for other faces)."""
    p = model.face_props(face_id)
    if p.type != "plane" or p.normal is None:
        raise CadError(
            "E_PARAM_TYPE",
            f"face {p.name or face_id} is a {p.type}, not a plane: holes go on planar faces",
            "pick a planar face, or cut a cylinder with part.boolean",
            param="face",
        )
    return face_frame_of(p.centroid_mm, p.normal)


def hole_clearances(model: BrepModel, face_id: int, points: Sequence[np.ndarray]) -> list[float]:
    """The distance from each hole centre (on the face) to the face's boundary (every wire, other holes included):
    a hole wider than twice this breaks out of the face."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex

    edges = _edges_of(model.faces()[face_id])
    out = []
    for p in points:
        v = BRepBuilderAPI_MakeVertex(_pnt(p)).Vertex()
        out.append(min((_distance_shapes(v, e) for e in edges), default=math.inf))
    return out


def hole_tools(
    model: BrepModel,
    face_id: int,
    points: Sequence[np.ndarray],
    frame: FaceFrame,
    *,
    diameter: float,
    depth: float | None,
    kind: str,
    cbore_d: float | None,
    cbore_depth: float | None,
    csk_d: float | None,
    csk_angle_deg: float,
    tip_angle_deg: float,
    feature: str,
) -> list[BrepModel]:
    """One named tool body per hole position: wall[i] (the drill), floor[i] (flat bottom of a blind hole), tip[i]
    (the drill point of a blind tapped hole), cbore_wall[i] and cbore_floor[i], csk[i]; the tool starts a margin
    outside the face and runs depth (blind) or through the whole model (depth None)."""
    import build123d as bd

    face = model.faces()[face_id]
    size = _size(model)
    margin = max(0.01, 1e-3 * size)
    n = np.asarray(frame.normal, dtype=float)
    r = 0.5 * float(diameter)
    tools = []
    for i, p in enumerate(points):
        if not inside_face(face, p, max(1e-6, 1e-7 * size)):
            raise CadError(
                "E_PARAM_RANGE",
                f"at_mm[{i}] lies outside face {model.names.name(face_id) or face_id}",
                "pass positions on the face (Point2 in the face frame, Point3 projected along the normal)",
                param="at_mm",
            )
    for i, p in enumerate(points):
        through = depth is None
        length = (2.0 * size + margin) if through else float(depth)
        plane = bd.Plane(origin=tuple(float(v) for v in p), z_dir=tuple(float(v) for v in (-n)))
        parts: list[tuple[Any, str]] = []
        top = -margin  # tools start `margin` outside the face (local z along -n)
        start = 0.0
        if kind == "cbore":
            if cbore_d is None or cbore_depth is None:
                raise CadError(
                    "E_PARAM_MISSING",
                    "kind=cbore needs cbore_d_mm and cbore_depth_mm (or a spec)",
                    "pass cbore_d_mm and cbore_depth_mm, or spec",
                    param="cbore_d_mm",
                )
            if cbore_d <= diameter:
                raise CadError(
                    "E_PARAM_RANGE",
                    "cbore_d_mm must exceed the hole diameter",
                    "pass a larger cbore_d_mm",
                    param="cbore_d_mm",
                )
            if depth is not None and cbore_depth >= depth:
                raise CadError(
                    "E_PARAM_RANGE",
                    "cbore_depth_mm must be less than depth_mm",
                    "pass a shallower counterbore",
                    param="cbore_depth_mm",
                )
            parts.append(
                (
                    plane
                    * bd.Pos(0, 0, top)
                    * bd.Cylinder(
                        0.5 * cbore_d, cbore_depth + margin, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)
                    ),
                    "cbore",
                )
            )
            start = float(cbore_depth)
        elif kind == "csk":
            if csk_d is None:
                raise CadError(
                    "E_PARAM_MISSING", "kind=csk needs csk_d_mm (or a spec)", "pass csk_d_mm or spec", param="csk_d_mm"
                )
            if csk_d <= diameter:
                raise CadError(
                    "E_PARAM_RANGE",
                    "csk_d_mm must exceed the hole diameter",
                    "pass a larger csk_d_mm",
                    param="csk_d_mm",
                )
            if not 0 < csk_angle_deg < 180:
                raise CadError("E_PARAM_RANGE", "csk_angle_deg must lie in (0, 180)", "pass 90", param="csk_angle_deg")
            half = math.radians(0.5 * csk_angle_deg)
            cone_h = (0.5 * csk_d - r) / math.tan(half)
            if depth is not None and cone_h >= depth:
                raise CadError(
                    "E_PARAM_RANGE", "the countersink is deeper than depth_mm", "pass a deeper hole", param="csk_d_mm"
                )
            r_top = 0.5 * csk_d + margin * math.tan(half)
            parts.append(
                (
                    plane
                    * bd.Pos(0, 0, top)
                    * bd.Cone(r_top, r, cone_h + margin, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)),
                    "csk",
                )
            )
            start = cone_h
        body_top = top if kind not in ("cbore", "csk") else start - margin
        body_len = (length - body_top) if not through else length
        parts.append(
            (
                plane
                * bd.Pos(0, 0, body_top)
                * bd.Cylinder(r, body_len, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)),
                "wall",
            )
        )
        if not through and kind == "tapped":
            tip_h = point_depth(2 * r, tip_angle_deg)
            parts.append(
                (
                    plane
                    * bd.Pos(0, 0, float(depth))
                    * bd.Cone(r, 0.0, tip_h, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)),
                    "tip",
                )
            )
        tool_shape = parts[0][0]
        for s, _k in parts[1:]:
            tool_shape = tool_shape + s
        tools.append(_hole_tool_model(tool_shape.wrapped, i, p, n, r, through, kind, feature, start, depth))
    return tools


def _hole_tool_model(
    shape: Any,
    i: int,
    p: np.ndarray,
    n: np.ndarray,
    r: float,
    through: bool,
    kind: str,
    feature: str,
    start: float,
    depth: float | None,
) -> BrepModel:
    """Name the faces of one hole tool by geometry along the hole axis (local depth s = (q - p) . -n)."""

    def role_of(i_face: int, face: Any, origin: Any) -> tuple[str, str | None]:
        props = _props(face, i_face)
        c = np.asarray(props.centroid_mm, dtype=float)
        s = float((c - p) @ (-n))
        key = str(i)
        if props.type == "cyl":
            if abs(float(props.radius_mm or 0) - r) < 1e-6 * max(1.0, r):
                return ("wall", key)
            return ("cbore_wall", key)
        if props.type == "cone":
            if kind == "csk" and s < start + 1e-9:
                return ("csk", key)
            return ("tip", key)
        if props.type == "plane":
            if s < -1e-9 * max(1.0, abs(s)) or abs(s) < 1e-12:
                return ("cap", key)
            if kind == "cbore" and abs(s - start) < 1e-6 * max(1.0, start):
                return ("cbore_floor", key)
            if not through and depth is not None and abs(s - depth) < 1e-6 * max(1.0, depth):
                return ("floor", key)
            return ("cap", key)
        return ("wall", key)

    return _model(shape, feature, role_of)


def _props(face: Any, i: int) -> Any:
    from cad_for_ai.kernel.brep import _face_props

    return _face_props(face, i, None)


# --- patterns and mirrors --------------------------------------------------------------------------------------------


def pattern_copies(
    tool: BrepModel,
    *,
    linear: Mapping[str, Any] | None,
    polar: Mapping[str, Any] | None,
    include_original: bool,
    feature: str,
) -> list[BrepModel]:
    """The tool body copied to each pattern position (copy 0 = the tool where it is), renamed
    <feature>.<role>[<key>,<k>]; include_original=False leaves copy 0 out."""
    from OCP.gp import gp_Ax1, gp_Trsf

    from cad_for_ai.kernel.brep import BrepModel as _BM

    if (linear is None) == (polar is None):
        raise CadError(
            "E_PARAM_CONFLICT" if linear is not None else "E_PARAM_MISSING",
            "pass exactly one of linear and polar",
            'pass linear={"n": 3, "step_mm": 15, "dir": "+x"} or polar={"n": 6}',
            param="linear",
        )
    what = "linear" if linear is not None else "polar"
    spec = dict(linear if linear is not None else polar)  # type: ignore[arg-type]
    n = _count(spec.get("n"), f"{what}.n")
    copies = []
    if linear is not None:
        _known(spec, ("n", "step_mm", "dir"), "linear")
        step = _number(spec.get("step_mm"), "linear.step_mm", "mm")
        if step == 0 or abs(step) * (n - 1) > MAX_REACH_MM:
            raise CadError(
                "E_PARAM_RANGE",
                f"linear.step_mm {step:g} must be non-zero and keep the copies within {MAX_REACH_MM:g} mm",
                'pass a step such as {"n": 3, "step_mm": 15, "dir": "+x"}',
                param="linear",
            )
        d = direction(spec.get("dir", "+x"), "linear.dir", param="linear")
        trsfs = []
        for k in range(n):
            tr = gp_Trsf()
            tr.SetTranslation(_vec(k * step * d))
            trsfs.append(tr)
    else:
        _known(spec, ("n", "angle_deg", "axis", "center_mm"), "polar")
        ang = _number(spec.get("angle_deg", 360.0 / n), "polar.angle_deg", "deg")
        if ang == 0 and n > 1:
            raise CadError(
                "E_PARAM_RANGE",
                "polar.angle_deg must not be 0",
                "pass the angle between copies (default 360/n)",
                param="polar",
            )
        axis = direction(spec.get("axis", "+z"), "polar.axis", param="polar")
        raw = spec.get("center_mm", (0.0, 0.0, 0.0))
        if isinstance(raw, (str, bytes)) or not hasattr(raw, "__len__") or len(raw) != 3:
            raise CadError("E_PARAM_TYPE", "polar.center_mm needs three numbers", "pass [x, y, z]", param="polar")
        center = [_number(v, "polar.center_mm", "mm") for v in raw]
        if max(abs(v) for v in center) > MAX_REACH_MM:
            raise CadError(
                "E_PARAM_RANGE",
                f"polar.center_mm lies beyond {MAX_REACH_MM:g} mm",
                "pass a nearby centre",
                param="polar",
            )
        trsfs = []
        for k in range(n):
            tr = gp_Trsf()
            tr.SetRotation(gp_Ax1(_pnt(center), _dir(axis)), math.radians(k * ang))
            trsfs.append(tr)
    for k, tr in enumerate(trsfs):
        if k == 0 and not include_original:
            continue
        moved = _transformed(tool.shape, tr)
        renamed = roles.renamed(tool, lambda nm, k=k: roles.copy_name(nm, feature, copy=k))
        copies.append(_BM(shape=moved, names=renamed.names))
        if k == 0:
            note(copies[0], (tool, None))
    if not copies:
        raise CadError("E_PARAM_RANGE", "the pattern has no copies", "raise n, or include the original", param=what)
    return copies


def coincident(shapes: Sequence[Any], tol: float) -> list[tuple[int, int]]:
    """Pairs (i, j), i < j, of shapes with the same volume centroid and bounding box within tol: copies that fall on
    each other (a tool on the polar axis, a repeated position)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    keys = []
    for s in shapes:
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(s, props)
        c = props.CentreOfMass()
        corners = _bbox_corners(s)
        keys.append(np.concatenate([[c.X(), c.Y(), c.Z()], corners.min(axis=0), corners.max(axis=0)]))
    return [
        (i, j)
        for i in range(len(keys))
        for j in range(i + 1, len(keys))
        if float(np.max(np.abs(keys[i] - keys[j]))) <= tol
    ]


def _known(spec: Mapping[str, Any], keys: Sequence[str], what: str) -> None:
    import difflib

    for k in spec:
        if k not in keys:
            raise CadError(
                "E_PARAM_UNKNOWN",
                f"{what} has no key {k!r}",
                f"use the keys {', '.join(keys)}",
                param=what,
                allowed=list(keys),
                did_you_mean=difflib.get_close_matches(str(k), list(keys), n=2, cutoff=0.6),
            )


MAX_REACH_MM = 1e6  # pattern copies and centres stay within 1 km (far larger values crash OCCT)


def _count(value: Any, what: str) -> int:
    param = what.split(".")[0]
    if value is None:
        raise CadError("E_PARAM_MISSING", f"the pattern needs {what}", f"pass {what} >= 1", param=param)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CadError("E_PARAM_TYPE", f"{what} must be an integer, not {value!r}", f"pass {what} >= 1", param=param)
    if not math.isfinite(float(value)) or int(value) != float(value) or not 1 <= int(value) <= 10000:
        raise CadError("E_PARAM_RANGE", f"{what} must be an integer in [1, 10000]", f"pass {what} >= 1", param=param)
    return int(value)


def _number(value: Any, what: str, unit: str) -> float:
    """A finite number in `unit` from a pattern dict value: numbers as given, strings with units converted."""
    from cad_for_ai.core.units import convert

    param = what.split(".")[0]
    if value is None:
        raise CadError("E_PARAM_MISSING", f"the pattern needs {what}", f"pass {what}", param=param)
    try:
        v, _note = convert(value, unit)
    except CadError as exc:
        raise CadError(exc.code, f"{what}: {exc.msg}", exc.fix, param=param) from exc
    if not math.isfinite(float(v)):
        raise CadError("E_PARAM_RANGE", f"{what} must be finite, not {v}", f"pass a number in {unit}", param=param)
    return float(v)


def mirror_copy(model: BrepModel, origin: Sequence[float], normal: Sequence[float], feature: str) -> BrepModel:
    """The mirror image of a model about the plane (origin, normal); face N becomes <feature>.mirror[N]."""
    from OCP.gp import gp_Ax2, gp_Trsf

    from cad_for_ai.kernel.brep import BrepModel as _BM
    from cad_for_ai.kernel.names import Name

    n = _unit(normal, "plane normal")
    tr = gp_Trsf()
    tr.SetMirror(gp_Ax2(_pnt(origin), _dir(n)))
    shape = _transformed(model.shape, tr)
    names = roles.renamed(model, lambda nm: roles.copy_name(nm, feature, role="mirror")).names
    keys = {i: Name.parse(nm).key for i, nm in names.items()}
    # from_shape numbers the pieces of one face (hole.wall~1, hole.wall~2), which have the same name here
    image = _BM.from_shape(shape, feature=feature, roles=lambda i, *_: ("mirror", keys[i]) if i in keys else None)
    m4 = np.eye(4)
    m4[:3, :3] -= 2.0 * np.outer(n, n)
    m4[:3, 3] = 2.0 * float(np.asarray(origin, dtype=float) @ n) * n
    note_move(image, model, m4)
    return image


def mirror(
    model: BrepModel,
    origin: Sequence[float],
    normal: Sequence[float],
    *,
    keep_original: bool,
    feature: str,
    ctx: Any = None,
) -> BrepModel:
    """Mirror about a plane: the image alone, or the union with the original (keep_original); image faces are
    <feature>.mirror[<face name>], original faces keep their names (faces merged across the plane keep the
    original's)."""
    image = mirror_copy(model, origin, normal, feature)
    if not keep_original:
        topo = failures.check_result(image.shape, "the mirror", "check the model")
        return image if topo is image.shape else image.evolve(shape=topo)
    return boolean(model, [image], "union", feature=feature, ctx=ctx)


# --- split -----------------------------------------------------------------------------------------------------------


def split(
    model: BrepModel, origin: Sequence[float], normal: Sequence[float], *, keep: str, feature: str, ctx: Any = None
) -> dict[str, BrepModel]:
    """Split by a plane: "above" is the side the normal points to, "below" the other (2.5 rule 7); the new faces
    are <feature>.cut. Returns the kept sides by role."""
    around = model.bbox()
    out: dict[str, BrepModel] = {}
    for side in ("above", "below"):
        if keep not in ("both", side):
            continue
        tool = halfspace(origin, normal, around, feature, "cut")
        op = "intersect" if side == "above" else "cut"
        try:
            out[side] = boolean(model, [tool], op, feature=feature, ctx=ctx)
        except CadError as exc:
            if exc.code == "E_GEOM_EMPTY":
                raise CadError(
                    "E_GEOM_EMPTY",
                    f"nothing of the model lies {side} the plane",
                    "move the plane through the model, or keep the other side",
                    param="plane",
                ) from exc
            raise
    return out


# --- heal and defeature ----------------------------------------------------------------------------------------------


def _free_edge_count(shape: Any) -> int:
    from cad_for_ai.kernel.brep import _Topo

    return sum(1 for fids in _Topo(shape).edge_faces if len(fids) == 1)


def _solids_of_closed_shells(shape: Any) -> Any | None:
    """A compound in which every closed shell of `shape` is made a solid (BRepBuilderAPI_MakeSolid + ShapeFix_Solid,
    which orients it outward); open shells and loose faces are kept. None when the shape has no closed shell."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
    from OCP.ShapeFix import ShapeFix_Solid
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SHELL
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS, TopoDS_Compound

    from cad_for_ai.kernel.brep import _Topo

    comp = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(comp)
    made = 0
    in_shells: list[Any] = []
    ex = TopExp_Explorer(shape, TopAbs_SHELL)
    while ex.More():
        sh = TopoDS.Shell(ex.Current())
        ex.Next()
        in_shells += list(_Topo(sh).faces)
        if any(len(fids) == 1 for fids in _Topo(sh).edge_faces):  # a free edge: the shell is open
            builder.Add(comp, sh)
            continue
        fixer = ShapeFix_Solid(BRepBuilderAPI_MakeSolid(sh).Solid())
        fixer.Perform()
        builder.Add(comp, fixer.Solid())
        made += 1
    ex = TopExp_Explorer(shape, TopAbs_FACE)
    while ex.More():
        f = ex.Current()
        ex.Next()
        if not any(f.IsSame(g) for g in in_shells):
            builder.Add(comp, f)
    return comp if made else None


def heal(model: BrepModel, tol: float, *, feature: str, ctx: Any = None) -> tuple[BrepModel, dict[str, Any]]:
    """Sew loose faces (BRepBuilderAPI_Sewing at tol; a shape without solids is always sewn, so faces that share
    edges become a shell), make every closed shell a solid, and fix the rest with ShapeFix_Shape at tol. Returns
    (model, {fixed_faces, fixed_edges, sewn, valid}); valid: BrepModel.check() finds no failure (BRepCheck_Analyzer
    and BOPAlgo_ArgumentAnalyzer, so self-intersections count), there is a solid, no free edge and a positive
    volume. Healing does not move faces, so after sewing (whose record loses located faces) the names are
    re-matched by fingerprint (2.6, confidence ~1, W_REF_UNSTABLE); without sewing they follow ShapeFix's record."""
    from build123d.topology.history import ShapeHistory
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing
    from OCP.ShapeFix import ShapeFix_Shape

    from cad_for_ai.kernel.brep import _Topo

    shape = model.shape
    before = _Topo(shape)
    free_before = sum(1 for fids in before.edge_faces if len(fids) == 1)
    hist = None
    sewn = 0
    current = shape
    sewed_any = bool(free_before) or failures.count_solids(shape) == 0
    if sewed_any:
        sewing = BRepBuilderAPI_Sewing(float(tol))
        sewing.Add(shape)
        sewing.Perform()
        sewed = sewing.SewedShape()
        current = sewed
        after = _Topo(sewed)
        free_after = sum(1 for fids in after.edge_faces if len(fids) == 1)
        sewn = max(0, free_before - free_after)
    if failures.count_solids(current) == 0:
        solids = _solids_of_closed_shells(current)
        if solids is not None:
            current = solids
            sewed_any = True
    fix = ShapeFix_Shape(current)
    fix.SetPrecision(float(tol))
    fix.SetMaxTolerance(max(float(tol), 1e-7) * 10.0)
    fix.Perform()
    fixed = fix.Shape()
    ctx_hist = None
    try:
        ctx_hist = fix.Context().History()
    except Exception:  # noqa: BLE001 - older OCCT: no ReShape history
        ctx_hist = None
    fixed_faces = fixed_edges = 0
    if ctx_hist is not None:
        mid = _Topo(current)
        fixed_faces = sum(1 for f in mid.faces if ctx_hist.IsRemoved(f) or not ctx_hist.Modified(f).IsEmpty())
        fixed_edges = sum(1 for e in mid.edges if ctx_hist.IsRemoved(e) or not ctx_hist.Modified(e).IsEmpty())
        if not sewed_any:
            hist = ShapeHistory(ctx_hist)
    if fixed is shape or (not sewed_any and not fixed_faces and not fixed_edges and fixed.IsSame(shape)):
        out = model
    else:
        out = model.derive(fixed, hist, feature=feature, ctx=ctx)  # hist None after sewing: fingerprint re-match
    valid = (
        failures.count_solids(fixed) > 0
        and _free_edge_count(fixed) == 0
        and volume_of(fixed) > 0
        and not any(f.sev == "fail" for f in out.check())
    )
    return out, {"fixed_faces": fixed_faces, "fixed_edges": fixed_edges, "sewn": sewn, "valid": valid}


def defeature(model: BrepModel, face_ids: Sequence[int], *, feature: str, ctx: Any = None) -> BrepModel:
    """Remove faces and let the neighbours grow over the gap (BRepAlgoAPI_Defeaturing): blends, chamfers, holes and
    bosses. The neighbours keep their names."""
    from build123d.topology.history import ShapeHistory
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Defeaturing

    faces = model.faces()
    algo = BRepAlgoAPI_Defeaturing()
    algo.SetShape(model.shape)
    for i in face_ids:
        algo.AddFaceToRemove(faces[i])
    algo.SetRunParallel(False)
    fix = "remove whole features (every face of a blend chain, hole or boss) or fewer faces"
    with failures.kernel_errors("the defeaturing", fix, param="faces"):
        algo.Build()
        if not algo.IsDone():
            raise CadError("E_GEOM_OP_FAILED", "the defeaturing failed", fix, param="faces")
        result = algo.Shape()
    topo = failures.check_result(result, "the defeaturing", fix)
    try:
        hist = ShapeHistory(algo.History())
    except Exception:  # noqa: BLE001
        hist = ShapeHistory.from_algorithm(algo, [model.shape], topo)
    kept = [model.names.name(i) or f"face:{i}" for i in face_ids if not hist.is_removed(faces[i])]
    if kept:
        # OCCT returns the shape unchanged when no neighbour can grow over a removed face
        raise CadError(
            "E_GEOM_OP_FAILED", f"the defeaturing could not remove {', '.join(kept[:3])}", fix, param="faces"
        )
    return model.derive(topo, hist, feature=feature, ctx=ctx)


# --- threads ---------------------------------------------------------------------------------------------------------


def axial_extent(model: BrepModel, face_id: int) -> tuple[np.ndarray, np.ndarray, float, float]:
    """(axis point, unit axis, s0, s1) of a cylindrical face: its extent along the axis (s measured from the axis
    point), from the face's vertices and a sample of its boundary."""
    p = model.face_props(face_id)
    if p.type != "cyl" or p.axis is None or p.axis_point_mm is None:
        raise CadError(
            "E_PARAM_TYPE",
            f"face {p.name or face_id} is a {p.type}, not a cylinder",
            "pick a cylindrical face (a hole wall or a round boss)",
            param="face",
        )
    a = np.asarray(p.axis, dtype=float)
    o = np.asarray(p.axis_point_mm, dtype=float)
    from cad_for_ai.kernel.brep import _edge_polyline

    face = model.faces()[face_id]
    pts = [pt for e in _edges_of(face) for pt in _edge_polyline(e)]
    s = [float((np.asarray(q) - o) @ a) for q in pts]
    return o, a, min(s), max(s)


def point_inside(shape: Any, point: Sequence[float], tol: float = 1e-7) -> bool:
    """True when a point lies strictly inside a solid (BRepClass3d_SolidClassifier)."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN

    return BRepClass3d_SolidClassifier(shape, _pnt(point), float(tol)).State() == TopAbs_IN


def thread_start(
    model: BrepModel, origin: np.ndarray, axis: np.ndarray, s0: float, s1: float, radius: float, internal: bool
) -> tuple[float, float]:
    """(axial position, direction +1/-1) of the open end of a threaded face, where the thread starts: the end with
    no material just beyond its rim. Both ends open: the upper (s1) end."""
    eps = max(1e-3, 1e-4 * (s1 - s0))
    if open_beyond(model, origin, axis, s1, 1.0, radius, internal, eps):
        return s1, -1.0
    if open_beyond(model, origin, axis, s0, -1.0, radius, internal, eps):
        return s0, 1.0
    return s1, -1.0


def open_beyond(
    model: BrepModel,
    origin: np.ndarray,
    axis: np.ndarray,
    s: float,
    sense: float,
    radius: float,
    internal: bool,
    eps: float,
) -> bool:
    """Probe the rim, since a conical bore bottom or a hollow shoulder can be empty on the axis."""
    ref = np.array([1.0, 0.0, 0.0]) if abs(axis[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    radial = np.cross(axis, ref)
    radial /= np.linalg.norm(radial)
    probe_r = radius - min(radius * 0.01, eps * 0.1)
    center = origin + (s + sense * eps) * axis
    cross = np.cross(axis, radial)
    return not any(point_inside(model.shape, center + probe_r * v) for v in (radial, -radial, cross, -cross))


def thread_profile(
    internal: bool, d: float, pitch: float, r_surface: float, margin: float
) -> tuple[list[tuple[float, float]], float, float]:
    """The groove a thread cuts, in the axial half-plane (r, z) about z = 0, from the ISO 68-1 basic profile
    (fundamental triangle H = sqrt(3)/2 P, 60 deg): internal threads cut outward from the hole wall to the major
    diameter d (flat P/8 there), external threads inward from the boss to the basic minor D1 = d - 5/4 H x 2
    (flat P/4). Returns (polygon points (r, z), area, centroid radius)."""
    h = math.sqrt(3.0) / 2.0 * pitch
    t30 = math.tan(math.radians(30.0))
    if internal:
        r_out = 0.5 * d
        r_in = r_surface - margin
        if r_in >= r_out:
            raise CadError(
                "E_PARAM_RANGE",
                f"the hole (d {2 * r_surface:.3f}) is not smaller than the thread's major diameter {d:g}",
                "drill the tap drill diameter first (part.hole kind=tapped)",
                param="face",
            )
        w_out = pitch / 8.0
        w_in = w_out + 2.0 * (r_out - r_in) * t30
        pts = [(r_in, -0.5 * w_in), (r_out, -0.5 * w_out), (r_out, 0.5 * w_out), (r_in, 0.5 * w_in)]
    else:
        r_in = 0.5 * d - 5.0 / 8.0 * h  # basic minor radius D1/2 = d/2 - 5H/8
        r_out = r_surface + margin
        if r_in >= r_surface:
            raise CadError(
                "E_PARAM_RANGE",
                f"the boss (d {2 * r_surface:.3f}) is smaller than the thread's minor diameter",
                "turn the boss to the thread's major diameter first",
                param="face",
            )
        w_in = pitch / 4.0
        w_out = w_in + 2.0 * (r_out - r_in) * t30
        if w_out >= pitch:
            raise CadError("E_GEOM_OP_FAILED", "the thread groove overlaps its next turn", "check the boss diameter")
        pts = [(r_in, -0.5 * w_in), (r_out, -0.5 * w_out), (r_out, 0.5 * w_out), (r_in, 0.5 * w_in)]
    # trapezoid area, and its centroid's radius (distance from the w_in side: h (a + 2b) / (3 (a + b)))
    height = r_out - r_in
    area = 0.5 * (w_in + w_out) * height
    rc = r_in + height * (w_in + 2.0 * w_out) / (3.0 * (w_in + w_out))
    return pts, area, rc


def groove_in_material(pts: Sequence[tuple[float, float]], r_surface: float, internal: bool) -> tuple[float, float]:
    """(area, centroid radius) of the part of a thread groove profile that lies in the material: outside the hole
    wall (internal) or inside the boss surface (external). The profile is the trapezoid of thread_profile, linear in
    r between its two parallel sides."""
    (r_a, za), (r_b, zb) = pts[0], pts[1]
    w_a, w_b = 2.0 * abs(za), 2.0 * abs(zb)

    def width(r: float) -> float:
        return w_a + (w_b - w_a) * (r - r_a) / (r_b - r_a)

    lo, hi = (r_surface, r_b) if internal else (r_a, r_surface)
    a, b, h = width(lo), width(hi), hi - lo
    area = 0.5 * (a + b) * h
    rc = lo + h * (a + 2.0 * b) / (3.0 * (a + b))
    return area, rc


def thread_cutter(
    pts: Sequence[tuple[float, float]],
    axis_point: np.ndarray,
    axis: np.ndarray,
    s0: float,
    length: float,
    pitch: float,
    feature: str,
    *,
    left_hand: bool = False,
) -> BrepModel:
    """The helical groove body: the profile swept along a helix of `pitch` with a fixed binormal (the axis), i.e.
    an exact screw motion, from s0 - pitch to s0 + length + pitch along the axis; faces <feature>.thread."""
    import build123d as bd
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipeShell

    r_mid = 0.5 * (pts[0][0] + pts[1][0])
    start = s0 - pitch
    height = length + 2.0 * pitch
    plane = bd.Plane(origin=tuple(axis_point + start * axis), z_dir=tuple(axis))
    helix = plane * bd.Helix(pitch, height, r_mid, lefthand=left_hand)
    # the profile in the plane through the axis and the helix start point (local x axis of `plane`)
    xd = np.array([plane.x_dir.X, plane.x_dir.Y, plane.x_dir.Z], dtype=float)
    o = axis_point + start * axis
    poly = [tuple(o + r * xd + z * axis) for r, z in pts]
    wire = bd.Wire.make_polygon([bd.Vector(*q) for q in poly], close=True)
    mk = BRepOffsetAPI_MakePipeShell(
        bd.Wire(helix.edges()).wrapped if not isinstance(helix, bd.Wire) else helix.wrapped
    )
    mk.SetMode(_dir(axis))
    mk.Add(wire.wrapped, False, False)
    with failures.kernel_errors("the helical sweep", "use a cosmetic thread (modelled=false)"):
        mk.Build()
        if not mk.IsDone():
            raise CadError("E_GEOM_OP_FAILED", "the helical sweep failed", "use a cosmetic thread (modelled=false)")
        mk.MakeSolid()
        body = mk.Shape()
    topo = failures.check_result(body, "the helical sweep", "use a cosmetic thread (modelled=false)")
    return _model(topo, feature, roles.constant("thread"))


# --- op helpers ------------------------------------------------------------------------------------------------------

ACCURACY = {"rel": 1e-6}  # BRepGProp integration on exact geometry (relative, volumes and areas)
SHEET_FIX = "part.* ops edit solids; edit a sheet part with sheet.* ops (its metal solid is what part ops would need)"


def load_brep(ctx: Any, ref: Any, *, param: str = "model", sheet_ok: bool = False) -> BrepModel:
    """A B-rep input of an op (E_KERNEL_MISMATCH for meshes, and for sheet-metal models unless sheet_ok)."""
    model = ctx.load(ref, "brep")
    if not sheet_ok and getattr(model, "sheet", None) is not None:
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"{param} is a sheet-metal model (a reference shell): {ctx.op} edits solids",
            SHEET_FIX,
            param=param,
        )
    return model  # type: ignore[no-any-return]


def selected(ctx: Any, text: str, model: Any, kind: str, param: str, *, one: bool = False) -> Any:
    """The entities a selector picks on `model` (a Selection of `kind`): E_PARAM_TYPE for other kinds, and
    E_PARAM_RANGE when the selector names another model. Edge selectors also find stored free-edge names
    (base.edge[e1], fl.edge[tip], with ~~k), which kernel.select reads as face names (core issue impl-part/C1)."""
    try:
        sel = ctx.entities(text, model, one=True if one else None)
    except CadError as exc:
        if kind == "edge" and exc.code in ("E_REF_NOT_FOUND", "E_REF_SYNTAX"):
            found = free_edges_named(model, text)
            if found is not None:
                return _edge_selection(model, found, one, param)
        raise
    other = sel.model is not None and sel.model is not model
    if other and sel.model.version_hash() != model.version_hash():
        raise CadError(
            "E_PARAM_RANGE",
            f"{param} selects entities of another model",
            f"select {kind}s of the op's model (a bare selector, without '<model>::')",
            param=param,
        )
    if sel.kind != kind:
        found = free_edges_named(model, text) if kind == "edge" else None
        if found is not None:
            return _edge_selection(model, found, one, param)
        raise CadError(
            "E_PARAM_TYPE",
            f"{param} selects {sel.kind}s, not {kind}s",
            f"use a {kind} selector such as {kind}s(...) or a {kind} name",
            param=param,
        )
    if not sel.ids:
        raise CadError("E_REF_NOT_FOUND", f"{param} selects no {kind}", f"check the {kind} selector", param=param)
    return sel


def free_edges_named(model: Any, text: str) -> list[int] | None:
    """Edge ids whose stored free-edge name is one of the '+'-joined names in `text` (a bare name also matches its
    ~~k copies); None when a term is not such a name."""
    if getattr(model, "kind", None) != "brep" or "::" in text or "(" in text:
        return None
    names = model.edge_name_list()
    stored = set(model.names.edge_names())
    out: list[int] = []
    for term in (t.strip() for t in _split_plus(text)):
        base = term.split("~~", 1)[0]
        if base not in stored:
            return None
        hits = [i for i, n in enumerate(names) if n == term or (n or "").split("~~", 1)[0] == term]
        if not hits:
            return None
        out += [i for i in hits if i not in out]
    return out or None


def _split_plus(text: str) -> list[str]:
    parts, depth, start = [], 0, 0
    for i, ch in enumerate(text):
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif ch == "+" and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    return [*parts, text[start:]]


def _edge_selection(model: Any, ids: Sequence[int], one: bool, param: str) -> Any:
    from cad_for_ai.kernel.model import Selection

    if one and len(ids) != 1:
        raise CadError(
            "E_REF_AMBIGUOUS",
            f"{param} matches {len(ids)} edges",
            "add ~~k to pick one",
            param=param,
            candidates=[{"ref": model.edge_name(i), "type": "edge"} for i in ids[:5]],
        )
    names = tuple(model.edge_name(i) for i in ids)
    return Selection(model=model, kind="edge", ids=tuple(ids), names=names)


def plane_of(ctx: Any, text: str, model: Any, param: str) -> tuple[np.ndarray, np.ndarray]:
    """(origin, unit normal) of a PlaneSpec value ("xy", "yz", "xz", "plane:z=5", "plane(<planar face>)")."""
    from cad_for_ai.kernel.sections import plane_frame

    sel = ctx.entities(text, model, one=True)
    if sel.kind != "plane":
        planar = sel.kind == "face" and len(sel.ids) == 1 and model.face_props(sel.ids[0]).type == "plane"
        raise CadError(
            "E_PARAM_TYPE",
            f"{param} is a {sel.kind}, not a plane",
            f"use plane({text})" if planar else "use xy, yz, xz, plane:z=5 or plane(<face>)",
            param=param,
            retry={param: f"plane({text})"} if planar else None,
        )
    o, _x, n = plane_frame(model, sel)
    return np.asarray(o, dtype=float), np.asarray(n, dtype=float)


def solid_count(model: BrepModel) -> int:
    """The number of solids of a model's measured shape."""
    return failures.count_solids(model.solid())


# --- fixtures of this package (4.15: domain fixtures register in their own modules) ---------------------------------


def rect_sketch(w: float, h: float, plane: tuple[Any, Any, Any] | None = None) -> SketchModel:
    """A w x h rectangle centred on the sketch origin; edges e0..e3 keyed s e n w (south, east, north, west)."""
    from cad_for_ai.kernel.sketch import SketchModel

    x, y = 0.5 * float(w), 0.5 * float(h)
    ents = [
        {"id": "e0", "type": "line", "p0": [-x, -y], "p1": [x, -y], "key": "s"},
        {"id": "e1", "type": "line", "p0": [x, -y], "p1": [x, y], "key": "e"},
        {"id": "e2", "type": "line", "p0": [x, y], "p1": [-x, y], "key": "n"},
        {"id": "e3", "type": "line", "p0": [-x, y], "p1": [-x, -y], "key": "w"},
    ]
    if plane is None:
        return SketchModel(entities=ents)
    return SketchModel(entities=ents, plane=plane)


def _register_fixtures() -> None:
    from cad_for_ai.kernel.fixtures import fixture

    @fixture("part_rect", kernels=("sketch",))
    def _part_rect(kernel: str, w_mm: float = 60, h_mm: float = 40, z_mm: float = 0) -> tuple[Any, dict[str, float]]:
        """A w x h rectangle sketch parallel to XY at height z, centred on the z axis, edges e0..e3 keyed s e n w:
        area w h."""
        if not (float(w_mm) > 0 and float(h_mm) > 0):
            raise CadError("E_PARAM_RANGE", "w_mm and h_mm must be > 0", "pass positive sizes", param="w_mm")
        plane = ((0.0, 0.0, float(z_mm)), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
        return rect_sketch(w_mm, h_mm, plane), {"area_mm2": float(w_mm) * float(h_mm)}

    @fixture("part_circle", kernels=("sketch",))
    def _part_circle(
        kernel: str, r_mm: float = 5, cx_mm: float = 0, cy_mm: float = 0, z_mm: float = 0
    ) -> tuple[Any, dict[str, float]]:
        """A circle of radius r centred at (cx, cy) on the plane parallel to XY at height z (entity e0 keyed c):
        area pi r^2."""
        from cad_for_ai.kernel.sketch import SketchModel

        if not float(r_mm) > 0:
            raise CadError("E_PARAM_RANGE", "r_mm must be > 0", "pass a positive radius", param="r_mm")
        ents = [{"id": "e0", "type": "circle", "c": [float(cx_mm), float(cy_mm)], "r": float(r_mm), "key": "c"}]
        plane = ((0.0, 0.0, float(z_mm)), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
        return SketchModel(entities=ents, plane=plane), {"area_mm2": math.pi * float(r_mm) ** 2}

    @fixture("part_ring_section", kernels=("sketch",))
    def _part_ring_section(
        kernel: str, r1_mm: float = 10, r2_mm: float = 20, h_mm: float = 5
    ) -> tuple[Any, dict[str, float]]:
        """The rectangle x r1..r2, z 0..h on the XZ plane (edges e0..e3 keyed bottom outer top inner): revolved
        360 deg about z it is a ring of V = pi (r2^2 - r1^2) h (Pappus)."""
        from cad_for_ai.kernel.sketch import SketchModel

        r1, r2, h = float(r1_mm), float(r2_mm), float(h_mm)
        if not (0 <= r1 < r2 and h > 0):
            raise CadError("E_PARAM_RANGE", "need 0 <= r1_mm < r2_mm and h_mm > 0", "fix the sizes", param="r1_mm")
        ents = [
            {"id": "e0", "type": "line", "p0": [r1, 0.0], "p1": [r2, 0.0], "key": "bottom"},
            {"id": "e1", "type": "line", "p0": [r2, 0.0], "p1": [r2, h], "key": "outer"},
            {"id": "e2", "type": "line", "p0": [r2, h], "p1": [r1, h], "key": "top"},
            {"id": "e3", "type": "line", "p0": [r1, h], "p1": [r1, 0.0], "key": "inner"},
        ]
        plane = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, -1.0, 0.0))
        exact = {"area_mm2": (r2 - r1) * h, "volume_mm3": math.pi * (r2 * r2 - r1 * r1) * h}
        return SketchModel(entities=ents, plane=plane), exact

    @fixture("part_plate", kernels=("brep",))
    def _part_plate(kernel: str, w_mm: float = 60, h_mm: float = 40, t_mm: float = 8) -> tuple[Any, dict[str, float]]:
        """The extrusion of part_rect (w x h) by t under feature plate: plate.start (z = 0), plate.end (z = t),
        plate.side[n|e|s|w]: V = w h t, A = 2 w h + 2 (w + h) t, 6 faces, 12 edges."""
        w, h, t = float(w_mm), float(h_mm), float(t_mm)
        if min(w, h, t) <= 0:
            raise CadError("E_PARAM_RANGE", "w_mm, h_mm and t_mm must be > 0", "pass positive sizes", param="w_mm")
        model = extrude(rect_sketch(w, h), t, both=False, taper_deg=0.0, feature="plate")
        exact = {
            "volume_mm3": w * h * t,
            "area_mm2": 2 * w * h + 2 * (w + h) * t,
            "com_z_mm": t / 2,
            "faces": 6.0,
            "edges": 12.0,
        }
        return model, exact

    @fixture("part_face", kernels=("brep",))
    def _part_face(kernel: str, w_mm: float = 20, h_mm: float = 30) -> tuple[Any, dict[str, float]]:
        """A single planar w x h face on XY centred at the origin (a B-rep without a solid, feature face): area w h."""
        import build123d as bd

        w, h = float(w_mm), float(h_mm)
        if min(w, h) <= 0:
            raise CadError("E_PARAM_RANGE", "w_mm and h_mm must be > 0", "pass positive sizes", param="w_mm")
        face = bd.Rectangle(w, h).face()
        return _model(face.wrapped, "face", roles.constant("face")), {"area_mm2": w * h}


_register_fixtures()
