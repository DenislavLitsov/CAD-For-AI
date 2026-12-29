"""The one planar-section implementation (section 4.10.6) behind sketch.from_section, draw.section,
measure.section, check.laser and view.ascii.

One boundary rule on both kernels: the section is that of the solid's closure, so a face lying in the plane belongs to
it, whichever side its material is on (the top face of a cube at its own height, plane(<planar face>)). At a step the
outlines of both sides are united (under a boss the whole plate), bodies that touch or overlap count once, and an inner
step leaves no line in the outline.
B-rep: the common of the bodies and a large planar face on the section plane (BRepAlgoAPI, the same boolean core as
BRepAlgoAPI_Section) gives the section region as faces with true curves. At a step it returns the face of the part
and the cut through the material as neighbours, so pieces that meet are united (BRepAlgoAPI_Fuse,
ShapeUpgrade_UnifySameDomain) before the outline is read. Now and then the boolean loses a piece: _pieces notices it,
and _cut looks for it in other ways. The area is exact (BRepGProp), circle edges become exact
`arcs`, and every edge is also discretised into the `loops` polylines (sagitta <= 0.01 mm, at most 5 deg per segment).
Meshes: Manifold.slice after moving the plane to z = 0 (exact for the polyhedron); where faces lie in the plane, their
corners are set onto it and the slices just below and just above it united. The slits that the rounding of a file leaves
between bodies that touch are closed. Plane frames:
"xy" / "plane:z=c" origin (0, 0, c), x_dir +x, normal +z; "yz" / "plane:x=c" origin (c, 0, 0), x_dir +y, normal +x;
"xz" / "plane:y=c" origin (0, c, 0), x_dir +x, normal -y (the front view, looking along +y); plane(<planar face>)
origin at the face's area-weighted centroid, normal the outward face normal, x_dir +x for faces parallel to XY,
else local y = +z projected onto the plane and x = y x n (the part.hole face frame).
"""

from __future__ import annotations

import itertools
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError, wrap
from cad_for_ai.core.types import Vec3

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.model import Model, Selection

__all__ = ["Section2D", "planar_section", "plane_frame"]

_SAGITTA_MM = 0.01
_MAX_STEP_DEG = 5.0
# A face lies in the plane when it is no farther away than this: where OCCT takes two points for one, and how far the
# float32 numbers of an STL file set a corner off its face, relative to the largest coordinate.
_IN_PLANE_MM = 1e-7
_FLOAT32 = 2.0**-22
# A file with three or four decimals is coarser, and the plane of one face misses others on the same level by a little more. It
# counts for plane(<face>) alone, where the face shows how coarse the file is; the second value is for a face that cannot.
_FEW_DIGITS_MM = (1e-2, 2e-3)
_TILTED_DEG = 0.1  # rounding tilts the triangles of a face less, the first strip of a round is tilted more
_FLAT_MM = 1e-9  # what the turn of an exact mesh leaves
# Gaps and overlaps of two bodies up to about 0.0001 mm are rounding: their walls coincide. A sketch could not hold such a
# gap either. The finer value is for bodies that the first one distorts. Odd numbers on purpose: with two edges exactly
# as far apart as the limit the kernel never comes back, and files hold round numbers.
_SAME_WALL_MM = (1.0987654e-4, 1.2345678e-6)
_SLIT_MM = 1e-2  # closing the gaps of an outline that has none changes its length by less
# How a section is looked for that the kernel loses: how coarse it takes the part (never beyond so many times what the part
# says of itself), how far beside the plane it cuts, and how far the part is tilted, in radians.
_COARSE_MM, _AT_MOST = (_SAME_WALL_MM[0], 1.0987654e-3, 1.0987654e-2), 30
_BROKEN = 0.02  # a part is not coarse but broken when its edges miss each other by more than this share of its size
_BESIDE_MM = (2e-7, 1e-6)
_TILTS = (1e-7, 1e-6)
# A flat face lies in the plane when it is no farther off than the first value. In a coarse part the faces of one level lie up
# to so many times its coarseness apart, but one that is farther off than the last value is a step.
_IN_FACE_MM, _LEVEL, _STEP_MM = 1e-5, 5, 5e-3
_ASIDE_MM = (1e-2, 0.3)  # places so far from an edge tell whether there is material beside it
_BESIDE_EDGE_MM = (0.3, 0.1, 0.03, 0.01)  # and so far whether a cut is right there
_INSIDE_MM = 0.05  # and so far inside its rim whether a face is covered: farther than the parts are coarse
_ALONG = 0.9998  # cosine of 1 degree: a wall that leaves an edge so close to the plane may bend to either side of it
_PARALLEL = 1 - 1e-8  # cosine of 0.008 degrees: the normals of a flat face from a coarse file differ by less
# An outline this long encloses nothing: what is left where a gap was closed, or where the plane touches a ball.
_SPECK_MM = 1e-3
# Ends of an outline farther apart than the first value are brought together (OCCT joins what lies within 1e-7), two arcs up to
# the second one. Farther apart they get a straight piece between them; a shorter piece than that would spoil a solid.
_MEET_MM = (1e-8, 1e-4)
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
    tol_mm2: float = 0.0  # what the loops may miss: chords of curves without an arc, the rounding of a mesh from a file

    def outline_area_mm2(self) -> float:
        """The area inside the loops: exact for straight lines and arcs, other curves count as their chords."""
        area = sum(_signed_area(p) for p in self.loops)
        for arc in self.arcs:  # between the arc and its chords, which step evenly
            k = arc["span"][1] - arc["span"][0]
            step = math.radians(arc["a1_deg"] - arc["a0_deg"]) / k
            area += 0.5 * k * arc["r"] ** 2 * (step - math.sin(step))
        return float(area)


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
    (exact). Both are sections of the solid's closure: a face lying in the plane is part of the section, on whichever
    side its material is, and bodies that meet count once. An empty section has no loops and area 0."""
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


def _length(loops: list[np.ndarray]) -> float:
    return sum(float(np.linalg.norm(np.roll(p, -1, axis=0) - p, axis=1).sum()) for p in loops)


def _sizes(loops: list[np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    """The signed area and the length of every loop, all at once: an outline may have some ten thousand."""
    if not loops:
        return np.zeros(0), np.zeros(0)
    at, first = np.concatenate(loops), np.cumsum([0, *map(len, loops)])
    after = np.arange(1, len(at) + 1)
    after[first[1:] - 1] = first[:-1]
    x, y = (at[after] - at).T
    areas = 0.5 * np.add.reduceat(at[:, 0] * y - at[:, 1] * x, first[:-1])
    return areas, np.add.reduceat(np.hypot(x, y), first[:-1])


def _mesh_section(model: Model, frame: tuple[Vec3, Vec3, Vec3]) -> Section2D:
    o, x, n = (np.asarray(v, dtype=float) for v in frame)
    y = np.cross(n, x)
    rot = np.vstack([x, y, n])
    m34 = np.hstack([rot, (-rot @ o)[:, None]])
    moved = model.manifold.transform(m34)  # type: ignore[attr-defined]
    cs, tol = _closed_slice(moved, _heights_in_plane(model, frame, moved.to_mesh64()))
    cs, closed = _without_slits(cs, len(model.body_manifolds()))  # type: ignore[attr-defined]
    loops = [np.asarray(p, dtype=float) for p in cs.to_polygons() if len(p) >= 3]
    return Section2D(plane=frame, loops=loops, arcs=[], area_mm2=float(cs.area()), tol_mm2=tol + closed)


def _without_slits(cs: Any, bodies: int) -> tuple[Any, float]:
    """The section with walls that touch as one, and the area that this adds. The corners of a file are rounded, each body by
    itself, and between a bolt and its hole that leaves dozens of slits, each of them a hole. They are looked for in a part with
    several bodies, or when loops that enclose next to nothing are a part of the outline that counts: a pin that fits may be
    joined to its hole. Any other outline stays as it is, and one with a million corners costs no more time."""
    from manifold3d import JoinType

    width = _SAME_WALL_MM[0]
    areas, lengths = _sizes([np.asarray(p, dtype=float) for p in cs.to_polygons()])
    if bodies < 2 and lengths[np.abs(areas) < width * lengths].sum() <= 1e-3 * lengths.sum():
        return cs, 0.0
    joined = cs.offset(0.5 * width, JoinType.Miter).offset(-0.5 * width, JoinType.Miter)
    if lengths.sum() - _length([np.asarray(p, dtype=float) for p in joined.to_polygons()]) < _SLIT_MM:
        return cs, 0.0
    return joined, abs(float(joined.area() - cs.area()))


def _closed_slice(moved: Any, heights: np.ndarray) -> tuple[Any, float]:
    """The section of the closed solid at z = 0, and what the rounding of its corners may change in the area. heights: those of
    the corners of what lies in the plane. Without any it is Manifold.slice, which alone gives the upper side: nothing at a
    top face, the smaller outline at a step. With them it is what lies just below the plane united with what lies just above
    it. The corners of a face from a file are scattered about its plane, and a slice through them returns shreds of the
    face, so they are set onto the plane first. All else is cut where it is."""
    if not len(heights):
        return moved.slice(0.0), 0.0
    if heights.any():

        def onto_plane(corners: np.ndarray) -> np.ndarray:
            corners = np.array(corners)
            corners[np.isin(corners[:, 2], heights), 2] = 0.0
            return corners

        moved = moved.warp_batch(onto_plane)
    # a slice counts the corners at its own height as below it; -1e-300 because the next number below 0 is a denormal
    cs = moved.slice(0.0) + moved.slice(-1e-300)
    rounding = float(np.abs(heights).max())
    if rounding <= _FLAT_MM:
        return cs, 0.0
    # The first strips of a round beside the face may go in and out of the plane by chance, which leaves slits in the section.
    # With all that lies within the rounding it has none, and the difference shows how much is uncertain.
    wide = moved.slice(2 * rounding) + moved.slice(-2 * rounding)
    length, plain = (_length([np.asarray(p, dtype=float) for p in q.to_polygons()]) for q in (wide, cs))
    more = float(
        wide.area() - cs.area()
    )  # less than nothing where the outline is widest in the plane, like a V-shaped rim
    if more > 0 and length < 0.999 * plain:
        return wide, 2 * more + rounding * length
    return cs, abs(more) + rounding * plain


def _heights_in_plane(model: Model, frame: tuple[Vec3, Vec3, Vec3], mm: Any) -> np.ndarray:
    """The heights over the plane z = 0 of the corners of what lies in it, empty when nothing does. mm: the mesh of the model
    in the frame of the plane. A triangle lies in the plane when its corners do up to the rounding of float32 numbers. The
    corners of a coarser file may be farther off."""
    from cad_for_ai.kernel.mesh import _face_ids

    pts = np.asarray(mm.vert_properties, dtype=float)[:, :3]
    tris = np.asarray(mm.tri_verts, dtype=np.int64).reshape(-1, 3)
    off = np.abs(pts[:, 2])[tris].max(axis=1)
    farthest = float(np.linalg.norm(np.abs(np.asarray(model.bbox(), dtype=float)).max(axis=0)))  # type: ignore[attr-defined]
    tol = max(_IN_PLANE_MM, _FLOAT32 * farthest)
    flat, near = off <= tol, off <= _FEW_DIGITS_MM[0]
    if (near & ~flat).any():
        labels = _face_ids(mm)
        own = _corners_of_face(model, frame, pts[tris[near]], labels[near])
        wide = _coarse(own, frame, tol) if own is not None else 0.0
        if wide:
            flat |= _level(pts[tris], labels, off <= wide)
    return np.unique(pts[tris[flat], 2])


def _level(corners: np.ndarray, labels: np.ndarray, near: np.ndarray) -> np.ndarray:
    """Which of the triangles near the plane z = 0 lie in it, where the corners are scattered about it: those of a face that is
    near as a whole, and those that are hardly tilted, for in a file a flat with rounded edges is no face of its own. The
    first strip of such a round is as near, but it is neither. corners (k, 3, 3), labels: the triangles and their faces."""
    flat = near & ~np.isin(labels, np.unique(labels[~near]))
    p = corners[near]
    area = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    flat[near] |= np.abs(area[:, 2]) > math.cos(math.radians(_TILTED_DEG)) * np.linalg.norm(area, axis=1)
    return flat


def _corners_of_face(
    model: Model, frame: tuple[Vec3, Vec3, Vec3], near: np.ndarray, labels: np.ndarray
) -> np.ndarray | None:
    """The corners of the face from which the plane was taken, plane(<face>): the centre of the face is the origin of the
    plane. near (k, 3, 3), labels: the triangles near the plane, in its frame, and their faces."""
    area = np.linalg.norm(np.cross(near[:, 1] - near[:, 0], near[:, 2] - near[:, 0]), axis=1)
    label, of = np.unique(labels, return_inverse=True)
    moment = np.column_stack([np.bincount(of, area * near[:, :, k].mean(axis=1)) for k in range(3)])
    for k in label[np.abs(moment).max(axis=1) <= 1e-7 * np.bincount(of, area)].tolist():
        f = model.face_props(k)  # type: ignore[attr-defined]
        if (
            f.type == "plane"
            and math.dist(f.centroid_mm, frame[0]) < 1e-7
            and abs(np.dot(f.normal, frame[2])) > 1 - 1e-12
        ):
            corners, tris, _ = model.arrays()  # type: ignore[attr-defined]
            return np.asarray(corners[np.unique(tris[model.label_groups()[k]])])  # type: ignore[attr-defined]
    return None


def _coarse(corners: np.ndarray, frame: tuple[Vec3, Vec3, Vec3], float32: float) -> float:
    """How far off the plane of this face the corners of the faces on its level may be, as far as the face tells. Much when its
    own corners are farther off than float32 numbers set them, or when it is askew and yet its numbers end after four
    decimals. A little when they are off at all, or when it is askew and has but four corners with the numbers of a file, which
    may be flat by chance. Else nothing: the mesh is exact, or the plane lies along the axes and all is rounded alike."""
    off = float(np.abs((corners - frame[0]) @ frame[2]).max())
    askew = max(map(abs, frame[2])) < 1 - 1e-9

    def ends_after(decimals: int) -> bool:
        scaled = corners * 10.0**decimals
        return bool(np.abs(scaled - np.rint(scaled)).max() < 1e-6)

    if off > float32 or (askew and ends_after(4)):
        return _FEW_DIGITS_MM[0]
    of_a_file = askew and len(corners) < 5 and (ends_after(6) or bool((corners == corners.astype(np.float32)).all()))
    return _FEW_DIGITS_MM[1] if off > _FLAT_MM or of_a_file else 0.0


def _brep_section(model: Model, frame: tuple[Vec3, Vec3, Vec3]) -> Section2D:
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pln, gp_Pnt
    from OCP.TopAbs import TopAbs_SOLID

    from cad_for_ai.kernel.brep import _imap

    shape = model.solid()  # type: ignore[attr-defined]
    o, x, n = frame
    lo, hi = model.bbox()  # type: ignore[attr-defined]
    centre = 0.5 * (np.asarray(lo) + np.asarray(hi))
    half = math.dist(lo, hi) + float(np.linalg.norm(centre - np.asarray(o))) + 1.0
    pln = gp_Pln(gp_Ax3(gp_Pnt(*o), gp_Dir(*n), gp_Dir(*x)))
    big = BRepBuilderAPI_MakeFace(pln, -half, half, -half, half).Face()
    solids = _imap(shape, TopAbs_SOLID)
    bodies = [solids.FindKey(k) for k in range(1, solids.Extent() + 1)] or [shape]
    return _cut(_apart(bodies, pln), big, pln, frame, half)


def _outlined(faces: list[Any], frame: tuple[Vec3, Vec3, Vec3]) -> Section2D:
    """The section with these faces: their outlines as loops and arcs, which have to hold their area."""
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_WIRE

    loops: list[np.ndarray] = []
    arcs: list[dict[str, Any]] = []
    chord_mm = 0.0
    for face in faces:
        outer = BRepTools.OuterWire_s(face)
        for wire in _explore(face, TopAbs_WIRE):
            chord_mm += _add_loop(wire, face, frame, wire.IsSame(outer), loops, arcs)
    areas = [_area([face], curved=chord_mm > 0) for face in faces]
    # the kernel may give a piece the rim of its hole twice, for the one that it lacks round itself; a sliver may be inside out, too
    if any(area < -_SAGITTA_MM * _rim([face]) for area, face in zip(areas, faces)):
        raise _section_failed("the kernel returned a hole for a piece of it")
    sec = Section2D(
        plane=frame,
        loops=loops,
        arcs=arcs,
        area_mm2=sum(areas),
        faces=tuple(faces),
        tol_mm2=_SAGITTA_MM * chord_mm,
    )
    _check_outline(sec)
    return sec


def _section_failed(why: str) -> CadError:
    return CadError(
        "E_GEOM_OP_FAILED",
        f"the planar section failed: {why}",
        "heal the model with part.heal, or section its mesh (model.convert to=mesh)",
    )


def _explore(shape: Any, kind: Any) -> list[Any]:
    """The faces, wires or edges of a shape with the orientation they have in it."""
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_WIRE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    cast = {TopAbs_FACE: TopoDS.Face, TopAbs_WIRE: TopoDS.Wire, TopAbs_EDGE: TopoDS.Edge}[kind]
    out = []
    ex = TopExp_Explorer(shape, kind)
    while ex.More():
        out.append(cast(ex.Current()))
        ex.Next()
    return out


def _apart(bodies: list[Any], pln: Any) -> list[list[Any]]:
    """The bodies that reach the plane, in groups within which no two meet. One cut through bodies that touch or overlap
    counts their contact twice or loses it; a cut per group returns every piece."""
    if len(bodies) < 2:
        return [bodies]
    groups: list[tuple[list[Any], list[Any]]] = []
    for body in bodies:
        box = _box(body)
        if box.IsOut(pln):
            continue
        for group, boxes in groups:
            if all(box.IsOut(other) for other in boxes):
                group.append(body)
                boxes.append(box)
                break
        else:
            groups.append(([body], [box]))
    return [group for group, _ in groups]


def _box(shape: Any, wider: float = _SAME_WALL_MM[0]) -> Any:
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box, False)
    box.Enlarge(wider)
    return box


def _cut(groups: list[list[Any]], big: Any, pln: Any, frame: tuple[Vec3, Vec3, Vec3], half: float) -> Section2D:
    """The section of all bodies. Now and then the kernel misses that an edge crosses the plane: at the axis of a
    round notch in a wedge, or in a part from a file with few decimals, whose edges end a little beside its walls. Then it
    leaves out that piece of the section without a word. It finds the piece when it takes the part for coarse; or a little
    beside the plane, where the section is what lies just below united with what lies just above; or with the part tilted
    by nothing that counts, because it stumbles over a bar whose axis is all but the normal of the plane."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_VERTEX

    bodies = [body for group in groups for body in group]
    coarse = max((BRep_Tool.MaxTolerance_s(b, k) for b in bodies for k in (TopAbs_EDGE, TopAbs_VERTEX)), default=0.0)
    if coarse > _BROKEN * half:  # nothing that is checked below would tell of a loss
        raise _section_failed(f"edges of the part miss each other by up to {coarse:.2g} mm")
    ways: list[tuple[float, tuple[float, ...], float]] = [(0.0, (0.0,), 0.0)]
    ways += [(wide, (0.0,), 0.0) for wide in _COARSE_MM if wide <= max(_COARSE_MM[0], _AT_MOST * coarse)]
    ways += [(0.0, (step, -step), 0.0) for step in _BESIDE_MM]
    ways += [(0.0, (0.0,), tilt) for tilt in _TILTS]
    failed = _section_failed("the kernel lost a piece of it")
    near = max(_IN_FACE_MM, min(_LEVEL * coarse, _STEP_MM))  # flat faces of one level lie so far apart
    askew = max(_IN_FACE_MM, _AT_MOST * coarse)
    found: list[tuple[float, Section2D]] = []
    for wide, steps, tilt in ways:
        if wide > _STEP_MM and _uncovered([], bodies, pln, frame, askew, _STEP_MM) < wide:
            continue  # it would take a step beside the plane for a face in it
        if tilt:
            level, clear = _uncovered([], bodies, pln, frame, askew), _BESIDE_MM[1] + tilt * half
            if _IN_FACE_MM <= level < clear:  # a face beside the plane, which the tilted cut would cross
                continue
            if level < _IN_FACE_MM:
                steps = (clear, -clear)  # below and above a face in the plane: none of its corners is on the wrong side
        try:
            pieces: list[list[Any] | None] = []
            for group in groups:
                cuts = [_common(group, big, pln, wide, step, tilt) for step in steps]
                for cut in cuts:
                    rest = [face for other in cuts if other is not cut for face in other[1]]
                    pieces.append(_pieces(*cut, pln, frame, max(coarse, wide), rest))
            if None in pieces:
                continue
            sec = _outlined(_united([_no_specks(piece) for piece in pieces if piece], pln, frame), frame)
        except Exception as err:  # the kernel gives up, the pieces do not join, or their outline does not close
            if wrap(err, op="section").code != "E_GEOM_OP_FAILED":
                raise
            failed = err if isinstance(err, CadError) else _section_failed(f"the kernel gave up ({type(err).__name__})")
            continue
        off = _uncovered(sec.loops, bodies, pln, frame, max(askew, 3 * wide))  # so close _pieces sees nothing
        if off > near:
            return sec
        found.append((off, sec))
    if found:
        off, sec = max(found, key=lambda one: one[0])
        if off > _IN_FACE_MM:  # the face that is left out lies beside the plane after all
            return sec
    raise failed


def _common(
    bodies: list[Any], big: Any, pln: Any, wide: float, step: float, tilt: float
) -> tuple[Any, list[Any], list[Any], list[Any]]:
    """The boolean, the faces that bodies have in common with the cutting face, and the bodies: the copies that were cut, to
    which the boolean refers, and untouched. wide: the least tolerance of their edges and corners, step: how far they are
    moved along the normal of the plane, tilt: how far they are turned about its x axis."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.gp import gp_Trsf, gp_Vec
    from OCP.ShapeFix import ShapeFix_ShapeTolerance
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopLoc import TopLoc_Location

    if step or tilt:
        move, turn = gp_Trsf(), gp_Trsf()
        move.SetTranslation(gp_Vec(pln.Axis().Direction()).Multiplied(step))
        turn.SetRotation(pln.XAxis(), tilt)
        bodies = [body.Moved(TopLoc_Location(move.Multiplied(turn))) for body in bodies]
    own = [_own(body) for body in bodies]
    if wide:
        for body in own:
            ShapeFix_ShapeTolerance().LimitTolerance(body, wide)
    op = BRepAlgoAPI_Common()
    faces = _explore(_boolean(op, own, [big]), TopAbs_FACE)
    if faces and not all(op.IsDeleted(edge) for edge in _explore(big, TopAbs_EDGE)):  # it reaches beyond the part
        raise CadError(
            "E_MODEL_INVALID",
            "a solid of the B-rep is inside out (its faces point inwards)",
            "reorient the faces with part.heal",
            param="model",
        )
    return op, faces, own, bodies


def _pieces(
    op: Any,
    faces: list[Any],
    own: list[Any],
    bodies: list[Any],
    pln: Any,
    frame: tuple[Vec3, Vec3, Vec3],
    coarse: float,
    rest: list[Any],
) -> list[Any] | None:
    """The pieces of the section in the faces of a cut (_common), None when one is missing or wrong. That shows by an outline that
    does not hold the area of its face (the kernel took corners for one that lie apart) or has an edge far coarser than the
    part (a line that stands for an arc); by an edge or a wall of a body that goes through the plane where no outline passes;
    by an edge that has material on one side alone, be it one of the section in no face or inside one, one of the part in the
    plane, or one between two pieces; by a place beside an edge near the plane; or by material beside the outline. The kernel may
    also return the inside of a hole as a face: without material it is no piece. rest: the faces of the other cut of the same
    bodies, on the other side of the plane, which has what this one lacks."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as IndexedMap
    from OCP.GeomAbs import GeomAbs_BSplineCurve
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_IN, TopAbs_ON, TopAbs_VERTEX
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS

    from cad_for_ai.kernel.brep import _imap, _vec

    clear = max(1e-5, 3 * coarse)  # an edge that ends closer to the plane ends in it
    material = _Material(op, own, bodies, pln, clear)
    faces = [face for face in faces if not _in_a_hole(face, material, pln, clear)]
    rough = [edge for edge in _edges(faces) if BRep_Tool.Tolerance_s(edge) > max(1e-3, 10 * coarse)]
    if any(BRepAdaptor_Curve(edge).GetType() != GeomAbs_BSplineCurve for edge in rough):
        return None  # a spline may be as rough as that, where it follows a wavy wall
    for face in faces:
        if BRep_Tool.MaxTolerance_s(face, TopAbs_VERTEX) > max(1e-3, clear):
            held, length = _covered([_laid_on(face, pln)], frame)
            if abs(held - _area([face], curved=True)) > _SAGITTA_MM * length:
                return None
    outline = IndexedMap()
    for edge in _edges(faces):
        outline.Add(edge)
        if _bounds(edge):  # a corner may also lie inside a face, all that is left of a bore whose circle is lost
            TopExp.MapShapes_s(edge, TopAbs_VERTEX, outline)
    o, n = _vec(pln.Location()), _vec(pln.Axis().Direction())
    normal = pln.Axis().Direction().XYZ()
    level = pln.Location().XYZ().Dot(normal)
    lying: list[Any] = []  # edges of the bodies that neither cross the plane nor stay clear of it
    for body in own:
        edges = _imap(body, TopAbs_EDGE)
        for k in range(1, edges.Extent() + 1):
            edge = TopoDS.Edge(edges.FindKey(k))
            corners = _listed(op.Generated(edge))
            start = BRep_Tool.Pnt_s(TopExp.FirstVertex_s(edge)).XYZ().Dot(normal) - level
            end = BRep_Tool.Pnt_s(TopExp.LastVertex_s(edge)).XYZ().Dot(normal) - level
            if not corners and min(start, end) < -clear and max(start, end) > clear:
                return None
            if max(abs(start), abs(end)) <= clear:  # with a corner on it as well: it may stand for the whole edge
                lying.append(edge)
            for corner in corners:
                if not outline.Contains(corner):
                    at = BRep_Tool.Pnt_s(TopoDS.Vertex(corner))
                    if not _on_a_rim(at, faces) and _goes_through(edge, at, o, n):
                        return None
    made = IndexedMap()
    for edge in [*_listed(op.SectionEdges()), *(edge for _, known in material.walls for edge in known)]:
        made.Add(edge)
    inner = [edge for edge in _edges(faces) if not _bounds(edge)]
    loose = [edge for edge in map(made.FindKey, range(1, made.Extent() + 1)) if not outline.Contains(edge)]
    if any(_ends_material(edge, [], material, pln, clear) for edge in inner):
        return None
    if any(_ends_material(TopoDS.Edge(edge), faces, material, pln, clear) for edge in loose):
        return None
    for edge in lying:
        middle, *sides = _beside(edge, pln, material.aside[0])
        off = abs(middle.XYZ().Dot(normal) - level)  # more for a circle that only stands on the plane
        drawn = any(outline.Contains(left) for left in _listed(op.Modified(edge)) or [edge])
        if off <= clear and not drawn and _rim([edge]) > clear:  # a shorter one may as well run down from the plane
            if off > _IN_FACE_MM and material.passed(edge, middle, outline):
                continue
            where = [BRepClass_FaceClassifier(face, middle, 1e-4).State() for face in faces]
            if TopAbs_ON in where:
                continue
            if off > _IN_FACE_MM:
                if _wrong_beside(edge, faces, rest, material, clear):
                    return None
                continue
            shares = material.beside(edge, clear)
            if 0 in shares:
                if 0.5 in shares and TopAbs_IN in where:  # where it is outside, a flat face is left out: see _uncovered
                    return None
                if any(share == 1 and material.filled(side, clear, -clear) for share, side in zip(shares, sides)):
                    return None
    if any(_misses_a_loop(wall, known, faces, pln, clear) for wall, known in material.walls):
        return None
    once, twice = IndexedMap(), IndexedMap()
    for edge in filter(_bounds, _edges(faces)):
        (twice if once.Contains(edge) else once).Add(edge)
    for edge in map(TopoDS.Edge, map(twice.FindKey, range(1, twice.Extent() + 1))):
        for share, side in zip(material.beside(edge, math.inf), _beside(edge, pln, material.aside[0])[1:]):
            # one of both covers a hole, unless the walls do not know of a flat face whose own rim runs a hair beside the edge
            if share == 0 and not material.filled(side, clear, -clear):
                return None
    single = [edge for edge in map(once.FindKey, range(1, once.Extent() + 1)) if not twice.Contains(edge)]
    # beside an edge that a wall made the material ends, but for a wall that runs along the plane, like the round at the foot of a boss
    single = [
        edge for edge in map(TopoDS.Edge, single) if not made.Contains(edge) or 0 not in material.beside(edge, clear)
    ]
    boxed = [(face, _box(face)) for face in faces] if single else []
    return None if any(_lacks_a_neighbour(edge, boxed, material, pln, clear) for edge in single) else faces


class _Material:
    """Where there is material beside the plane of a cut. The walls that meet at an edge in the plane tell it, for they face away
    from the material. The inside test of the kernel takes 10 ms for a point at spline walls, and it denies the crests of whole
    threads. It is asked where the walls do not tell, and before a section is refused because of material that they promise:
    another wall may touch them there, like the side of a plate that a hole just reaches."""

    def __init__(self, op: Any, own: list[Any], bodies: list[Any], pln: Any, clear: float) -> None:
        from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as IndexedMap
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE

        self.op, self.bodies, self.pln = op, bodies, pln
        self.aside = [mm for mm in _ASIDE_MM if mm > clear] or [_ASIDE_MM[-1]]  # farther than the part is coarse
        self.walls: list[tuple[Any, list[Any]]] = []  # those of the bodies, each with the edges that the cut made on it
        self.edges, self.whole = IndexedMap(), False  # whole: with the edges of the bodies themselves
        self.meet: list[list[tuple[Any, int]]] = []  # what meets at each of the edges, see _at
        self.tests: list[tuple[Any, Any]] = []
        self.known, self.cuts = IndexedMap(), {}  # the walls by number, and what the cut made on them
        self.chords: dict[int, tuple[np.ndarray, np.ndarray]] = {}  # of the outline on a wall, see passed
        for wall in (wall for body in own for wall in _explore(body, TopAbs_FACE)):
            made = [edge for edge in _listed(op.Generated(wall)) if edge.ShapeType() == TopAbs_EDGE]
            self.walls.append((wall, made))
            self.cuts.setdefault(self.known.Add(wall), []).extend(made)
            for edge in made:
                self._note(edge, wall, 0)

    def _note(self, edge: Any, wall: Any, sense: int) -> None:
        k = self.edges.Add(edge)
        if k > len(self.meet):
            self.meet.append([])
        self.meet[k - 1].append((wall, sense))

    def _at(self, edge: Any) -> list[tuple[Any, int]]:
        """The walls that meet at an edge of the cut, and how it runs round each of them: 1 in its own direction, -1 against it,
        0 when the wall goes on on both sides, as where the cut made the edge."""
        from OCP.BOPTools import BOPTools_AlgoTools
        from OCP.IntTools import IntTools_Context
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FORWARD, TopAbs_REVERSED

        if not self.whole and not self.edges.Contains(edge):
            self.whole, context = True, IntTools_Context()
            for wall, _ in self.walls:
                for own in _explore(wall, TopAbs_EDGE):
                    sense = {TopAbs_FORWARD: 1, TopAbs_REVERSED: -1}.get(own.Orientation(), 0)
                    own = own.Oriented(TopAbs_FORWARD)
                    for left in _listed(self.op.Modified(own)) or [own]:  # what the cut left of it, or put in its place
                        against = left is not own and BOPTools_AlgoTools.IsSplitToReverse_s(
                            left.Oriented(TopAbs_FORWARD), own, context, 0
                        )
                        self._note(left, wall, -sense if against else sense)
        k = self.edges.FindIndex(edge)
        return self.meet[k - 1] if k else []

    def beside(self, edge: Any, within: float) -> tuple[float | None, float | None]:
        """What the walls at an edge in the plane tell about its right and its left (as in _beside), close to its middle: 1 in the
        midst of the material, 0.5 where a flat wall lies in the plane, no farther off than within, 0 where there is none; None
        when they do not tell, as where a round one touches the plane."""
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.gp import gp_Pnt, gp_Vec

        curve = BRepAdaptor_Curve(edge)
        first, last = curve.FirstParameter(), curve.LastParameter()
        along, up = gp_Vec(), gp_Vec(self.pln.Axis().Direction())
        curve.D1(0.5 * (first + last), gp_Pnt(), along)
        if along.Crossed(up).Magnitude() < max(1e-12, 1e-3 * along.Magnitude()):
            return None, None
        far = [mm * min(1.0, along.Magnitude() * (last - first)) for mm in self.aside]
        ways = []  # the direction in which a wall leaves the edge, with its places on that way
        for wall, sense in self._at(edge):
            halves = [_across(wall, edge, 0.5 * (first + last), turn, far) for turn in ([sense] if sense else [1, -1])]
            # a wall that the plane cuts may end so close to it that only its other half tells anything
            for places in [half for half in halves if half] or [[]]:
                into = along.Crossed(gp_Vec(places[0][0], places[1][0])).Crossed(along) if places else gp_Vec()
                if into.Magnitude() < 1e-12:
                    return None, None
                ways.append((into.Normalized(), places, wall))
        if not ways:
            return None, None

        def toward(aside: Any) -> float | None:
            """The wall that leaves the edge closest to a direction in the plane has the material on one side of it."""
            into, places, wall = max(ways, key=lambda way: way[0].Dot(aside))
            if into.Dot(aside) < -_ALONG:  # a knife edge or a notch without width
                return None
            if into.Dot(aside) < _ALONG:
                return float(places[1][1].Dot(aside) < 0)
            # it leaves along the plane: farther on it rises above the plane or sinks below it, or it lies in the plane
            for place, outward in places[1:]:
                height = gp_Vec(self.pln.Location(), place).Dot(up)
                if abs(height) > within:
                    return float(height * outward.Dot(up) > 0)
            return 0.5 if _flat(wall) else None

        right = along.Normalized().Crossed(up)
        return toward(right), toward(right.Reversed())

    def passed(self, edge: Any, middle: Any, outline: Any) -> bool:
        """Whether the outline passes beside the middle of an edge of the part, on one of the walls that meet there. A slanted or a
        round wall takes it there when the edge lies a little beside the plane. What passes farther off than the edge is long
        belongs to its neighbours. On a flat face that is all but parallel to the plane an outline tells nothing: there the plane
        ends in the midst of the face, as the rounding of a file may have it."""
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.TopoDS import TopoDS

        from cad_for_ai.kernel.brep import _vec

        close = _ASIDE_MM[-1] * min(1.0, _rim([edge]))
        for k in {self.known.FindIndex(wall) for wall, _ in self._at(edge)}:
            if k not in self.chords:
                flat, up = _flat(TopoDS.Face(self.known.FindKey(k))), _vec(self.pln.Axis().Direction())
                steep = flat is None or abs(float(flat[1] @ up)) < _ALONG
                curves = [
                    BRepAdaptor_Curve(TopoDS.Edge(own)) for own in self.cuts[k] if steep and outline.Contains(own)
                ]
                along = [np.linspace(curve.FirstParameter(), curve.LastParameter(), 33).tolist() for curve in curves]
                lines = [np.array([_vec(curve.Value(t)) for t in ts]) for curve, ts in zip(curves, along)]
                starts, steps = [line[:-1] for line in lines], [np.diff(line, axis=0) for line in lines]
                self.chords[k] = np.array(starts).reshape(-1, 3), np.array(steps).reshape(-1, 3)
            start, step = self.chords[k][0] - _vec(middle), self.chords[k][1]
            part = np.clip(-(start * step).sum(axis=1) / np.maximum((step**2).sum(axis=1), 1e-300), 0.0, 1.0)
            if (np.linalg.norm(start + part[:, None] * step, axis=1) < close).any():
                return True
        return False

    def filled(self, at: Any, *heights: float) -> bool:
        """Whether there is material at one of these heights over a point of the plane, as the inside test of the kernel says. It
        looks at the untouched bodies: a cut may widen the corners of its copy until all lies "on" them."""
        from OCP.BRepClass3d import BRepClass3d_SolidClassifier
        from OCP.gp import gp_Vec
        from OCP.TopAbs import TopAbs_IN

        self.tests = self.tests or [(BRepClass3d_SolidClassifier(body), _box(body)) for body in self.bodies]
        up = gp_Vec(self.pln.Axis().Direction())
        for test, box in self.tests:
            if box.IsOut(at):
                continue
            for height in heights:
                test.Perform(at.Translated(up.Multiplied(height)), 1e-7)
                if test.State() == TopAbs_IN:
                    return True
        return False


def _flat(wall: Any, along: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray] | None:
    """A point and the normal of a wall that is a plane, also one that is written as a spline, whose corners in a file with few
    decimals need not lie in one plane; None for any other. along: a direction to which the normal has to be parallel."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere, GeomAbs_Torus

    from cad_for_ai.kernel.brep import _outward_normal, _vec

    surface = BRepAdaptor_Surface(wall, False)
    if surface.GetType() == GeomAbs_Plane:
        point, normal = _vec(surface.Plane().Location()), _vec(surface.Plane().Axis().Direction())
        return (point, normal) if along is None or abs(float(normal @ along)) > _PARALLEL else None
    if surface.GetType() in (GeomAbs_Cylinder, GeomAbs_Cone, GeomAbs_Sphere, GeomAbs_Torus):
        return None
    u0, u1, v0, v1 = BRepTools.UVBounds_s(wall)
    found = None
    for u, v in itertools.product(np.linspace(u0, u1, 4).tolist(), np.linspace(v0, v1, 4).tolist()):
        side = _outward_normal(wall, u, v, surface)
        if side is not None:
            along = side[1] if along is None else along
            if abs(float(side[1] @ along)) < _PARALLEL:
                return None
            found = found or side
    return found


def _across(wall: Any, edge: Any, at: float, sense: int, far: list[float]) -> list[tuple[Any, Any]]:
    """The place of an edge on a wall, and the points of the wall so far from it, straight into the wall, with their outward
    normals; nothing when they cannot be found. at: the place on the edge, sense: 1 when the edge runs round the wall in its own
    direction, else -1. What the wall does at the edge itself would not tell: with few decimals the end of a spline may point
    anywhere."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.gp import gp_Pnt, gp_Pnt2d, gp_Vec, gp_Vec2d
    from OCP.TopAbs import TopAbs_FORWARD, TopAbs_REVERSED
    from OCP.TopoDS import TopoDS

    as_in_wall = TopoDS.Edge(edge.Oriented(TopAbs_FORWARD if sense > 0 else TopAbs_REVERSED))  # a seam has two curves
    rim = BRep_Tool.CurveOnSurface_s(as_in_wall, wall, 0.0, 0.0)
    if rim is None:
        return []
    surface, back = BRepAdaptor_Surface(wall, False), wall.Orientation() == TopAbs_REVERSED
    place, along = gp_Pnt2d(), gp_Vec2d()
    rim.D1(at, place, along)
    across = along.GetNormal().Multiplied(1.0 if back == (sense > 0) else -1.0)  # a wall lies on the left of its edges
    most = math.inf  # half way to the end of the surface, for the same reason
    for x, way, first, last, endless in (
        (place.X(), across.X(), surface.FirstUParameter(), surface.LastUParameter(), surface.IsUPeriodic()),
        (place.Y(), across.Y(), surface.FirstVParameter(), surface.LastVParameter(), surface.IsVPeriodic()),
    ):
        if way and not endless:
            most = min(most, 0.5 * max(((last if way > 0 else first) - x) / way, 0.0))
    start, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
    surface.D1(place.X(), place.Y(), start, du, dv)
    pace = du.Multiplied(across.X()).Added(dv.Multiplied(across.Y())).Magnitude()

    def distance(step: float) -> float:
        return float(start.Distance(surface.Value(place.X() + step * across.X(), place.Y() + step * across.Y())))

    places: list[tuple[Any, Any]] = [(start, None)]
    for length in far:
        step, point = _grown_to(distance, length, length / max(pace, 1e-9), most), gp_Pnt()
        surface.D1(place.X() + step * across.X(), place.Y() + step * across.Y(), point, du, dv)
        outward = du.Crossed(dv)
        if start.Distance(point) < 1e-2 * far[0] or outward.Magnitude() < 1e-300:
            return []
        places.append((point, outward.Normalized().Multiplied(-1.0 if back else 1.0)))
    return places


def _grown_to(distance: Callable[[float], float], goal: float, step: float, most: float) -> float:
    """The step at which a distance reaches a goal, up to a factor of two; the largest step where it does not get there. The
    distance grows with a power of the step: with the square of it where the flank of a gear begins without speed."""
    step, less, more, before = min(step, most), 0.0, most, None
    for _ in range(30):
        reached = max(distance(step), 1e-300)
        if 0.5 * goal < reached < 2 * goal or (reached < goal and step >= most):
            break
        less, more = (step, more) if reached < goal else (less, step)
        power = math.log(reached / before[1]) / math.log(step / before[0]) if before and step != before[0] else 1.0
        before = step, reached
        step *= (goal / reached) ** (1 / min(max(power, 0.5), 5.0))
        if not less < step < more:
            step = math.sqrt(less * more) if less else 0.1 * more
    return step


def _in_a_hole(face: Any, material: _Material, pln: Any, clear: float) -> bool:
    """Whether a piece is the inside of a hole, which the kernel may return as a face in a part that is not exact: the walls at
    its rim have their material on the other side, and the kernel, asked at a point inside it, finds none either. (At a
    strip narrower than the places that `beside` looks at the walls alone may be wrong.)"""
    from OCP.TopAbs import TopAbs_EDGE

    down = _faces_down(face, pln)
    votes = 0
    for edge in filter(_bounds, _explore(face, TopAbs_EDGE)):
        share = material.beside(edge, clear)[_inner(edge, down)]
        votes += 0 if share is None else 1 if share else -1
        if abs(votes) > 1:
            break
    at = _midst(face, pln, down) if votes <= 0 else None
    return at is not None and not material.filled(at, 1e-6, -1e-6, clear, -clear)


def _listed(shapes: Any) -> list[Any]:
    """The shapes of a list of the kernel. Its own iterator takes half a millisecond to start, which adds up over the edges of
    a part."""
    from OCP.collections import List_TopoDS_Shape

    out = []
    if not shapes.IsEmpty():
        rest = List_TopoDS_Shape(shapes)
        while not rest.IsEmpty():
            out.append(rest.First().Oriented(rest.First().Orientation()))  # a copy that outlives its place in the list
            rest.RemoveFirst()
    return out


def _on_a_rim(at: Any, faces: list[Any], within: float = 1e-4) -> bool:
    """Whether the outline of one of the faces passes through a point."""
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.TopAbs import TopAbs_ON

    return any(BRepClass_FaceClassifier(face, at, within).State() == TopAbs_ON for face in faces)


def _misses_a_loop(wall: Any, known: list[Any], faces: list[Any], pln: Any, clear: float) -> bool:
    """Whether a wall goes through the plane where no outline of the faces passes. known: the edges that the cut made on it.
    Without any, a wall whose rim lies on both sides of the plane tells of a loss, unless it is so narrow that its cut has gone
    into a corner of the outline. Where a cut only dips into a round groove or a dome it crosses none of their edges, so the
    closed curve can be missing without a trace: such a wall is looked at on a grid."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane
    from OCP.gp import gp_Pnt2d
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_IN
    from OCP.TopoDS import TopoDS

    from cad_for_ai.kernel.brep import _vec

    o, n = _vec(pln.Location()), _vec(pln.Axis().Direction())
    box = _box(wall, 0.0)
    low, high = _vec(box.CornerMin()) - o, _vec(box.CornerMax()) - o
    if abs(float((low + high) @ n)) > float((high - low) @ np.abs(n)) - 2 * clear:
        return False  # it does not reach beyond the plane on both sides, like all the walls at the end of a part
    curves = [BRepAdaptor_Curve(TopoDS.Edge(edge)) for edge in known]
    if not curves:
        rim = [BRepAdaptor_Curve(edge) for edge in _explore(wall, TopAbs_EDGE) if not BRep_Tool.Degenerated_s(edge)]
        steps = [np.linspace(c.FirstParameter(), c.LastParameter(), 9) for c in rim]
        heights = [(np.array([_vec(c.Value(t)) for t in ts]) - o) @ n for c, ts in zip(rim, steps)]
        if heights and min(h.min() for h in heights) < -clear and max(h.max() for h in heights) > clear:
            through = []
            for c, ts, h in zip(rim, steps, heights):
                for k in np.flatnonzero(h[:-1] * h[1:] < 0).tolist():
                    low, high = (ts[k], ts[k + 1]) if h[k] < 0 else (ts[k + 1], ts[k])
                    for _ in range(40):
                        middle = 0.5 * (low + high)
                        low, high = (middle, high) if (_vec(c.Value(middle)) - o) @ n < 0 else (low, middle)
                    through.append(c.Value(low))
            if not through or not all(_on_a_rim(at, faces, max(1e-4, clear)) for at in through):
                return True
    surface = BRepAdaptor_Surface(wall)
    if surface.GetType() in (GeomAbs_Plane, GeomAbs_Cylinder, GeomAbs_Cone):
        return False  # a plane cuts these in curves that reach their edges
    u0, u1, v0, v1 = BRepTools.UVBounds_s(wall)
    places = np.array([[(u, v) for v in np.linspace(v0, v1, 17)] for u in np.linspace(u0, u1, 17)])
    grid = np.array([_vec(surface.Value(u, v)) for u, v in places.reshape(-1, 2).tolist()]).reshape(17, 17, 3)
    height = (grid - o) @ n
    height[np.abs(height) <= clear] = 0.0
    seen = np.array([_vec(c.Value(t)) for c in curves for t in np.linspace(c.FirstParameter(), c.LastParameter(), 33)])
    drawn = max([1e-4, *(BRep_Tool.Tolerance_s(TopoDS.Edge(edge)) for edge in known)])  # so far from the wall

    def place(low: np.ndarray, high: np.ndarray, level: float) -> list[float]:
        """Where between two places of the wall, one lower and one higher, it reaches a height over the plane."""
        for _ in range(40):
            middle = 0.5 * (low + high)
            below = (_vec(surface.Value(*middle.tolist())) - o) @ n < level
            low, high = (middle, high) if below else (low, middle)
        return [float(q) for q in middle]

    for first, second in ((np.s_[:-1], np.s_[1:]), (np.s_[:, :-1], np.s_[:, 1:])):
        for i, j in np.argwhere(height[first] * height[second] < 0).tolist():
            step = grid[second][i, j] - grid[first][i, j]
            about = grid[first][i, j] + height[first][i, j] / (height[first][i, j] - height[second][i, j]) * step
            if len(seen) and np.linalg.norm(seen - about, axis=1).min() < np.linalg.norm(step):
                continue
            low, high = places[first][i, j], places[second][i, j]
            if height[first][i, j] > 0:
                low, high = high, low
            sides = [gp_Pnt2d(*place(low, high, level)) for level in (-clear, clear)]  # not one: that is its own rim
            there = all(BRepClass_FaceClassifier(wall, side, 1e-9).State() == TopAbs_IN for side in sides)
            if there and not _on_a_rim(surface.Value(*place(low, high, 0.0)), faces, drawn):
                return True
    return False


def _wrong_beside(edge: Any, faces: list[Any], rest: list[Any], material: _Material, clear: float) -> bool:
    """Whether the faces are wrong about a place beside an edge of the part that runs along the plane, a little beside it. There a
    slanted or a round wall takes the outline away from the edge, so nothing is known but this: the faces must not cover a place
    without material, nor leave out one with material on both sides of the plane. rest: see _pieces."""
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.gp import gp_Vec
    from OCP.TopAbs import TopAbs_ON, TopAbs_OUT

    pln, coarse, length = material.pln, clear / 3, _rim([edge])
    up = gp_Vec(pln.Axis().Direction())
    near = min(clear, max(_STEP_MM, coarse))  # a face farther off the plane is a step

    def wrong(at: Any, left_out: bool) -> bool:
        over = gp_Vec(pln.Location(), at).Dot(up)  # it lies as far beside the plane as the edge
        at = at.Translated(up.Multiplied(-over))
        where = [BRepClass_FaceClassifier(face, at, max(1e-4, coarse)).State() for face in faces]
        if TopAbs_ON in where:  # the outline may as well pass on the other side of it
            return False
        if any(state != TopAbs_OUT for state in where):
            return not material.filled(at, 1e-6, -1e-6, near, -near)
        if not left_out or any(BRepClass_FaceClassifier(face, at, 1e-4).State() != TopAbs_OUT for face in rest):
            return False
        # and farther on, away from the edge: a file with few decimals sets a flat face a little off its own rim
        return all(material.filled(at, height) for height in (1e-6, -1e-6, math.copysign(clear, -over)))

    def told(mm: float, left_out: bool, shares: tuple[float | None, float | None] = (None, None)) -> bool:
        # by two neighbours: now and then the kernel is wrong about a place in line with a coarse corner
        places = [_beside(edge, pln, mm, part)[1:] for part in (0.5, 0.4)]
        sides = zip(shares, *places)
        return any(not share and wrong(at, left_out) and wrong(neighbour, left_out) for share, at, neighbour in sides)

    # Only the farthest tell of a piece that is left out: a round wall that just reaches the plane has material beside its crest, too.
    # The nearer ones are for grooves so narrow that the others lie beyond them. Beside a short edge all of them are closer. And they
    # are asked only where the walls at the edge do not tell of material: the kernel may be wrong all along an edge.
    far, *nearer = _BESIDE_EDGE_MM
    if far * length > 0.5 * clear and told(far, True):
        return True
    nearer = [mm for mm in nearer if mm * min(1.0, length) > clear]
    shares = material.beside(edge, clear) if nearer else (None, None)
    return any(told(mm, False, shares) for mm in nearer)


def _goes_through(edge: Any, at: Any, o: np.ndarray, n: np.ndarray) -> bool:
    """Whether an edge goes through the plane (o, n) at a point, and does not only touch it there."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve

    from cad_for_ai.kernel.brep import _vec

    curve = BRepAdaptor_Curve(edge)
    along = np.array([_vec(curve.Value(u)) for u in np.linspace(curve.FirstParameter(), curve.LastParameter(), 65)])
    k = int(np.argmin(np.linalg.norm(along - _vec(at), axis=1)))
    before, after = (along[[max(k - 1, 0), min(k + 1, 64)]] - o) @ n
    return bool(before * after < 0)


def _inside(face: Any) -> Any:
    """A point inside a face; None when the kernel finds none."""
    from OCP.BOPTools import BOPTools_AlgoTools3D
    from OCP.gp import gp_Pnt, gp_Pnt2d
    from OCP.IntTools import IntTools_Context

    point = gp_Pnt()
    return None if BOPTools_AlgoTools3D.PointInFace_s(face, point, gp_Pnt2d(), IntTools_Context()) else point


def _midst(face: Any, pln: Any, down: bool) -> Any:
    """A point well inside a piece: its centre, the one that the kernel finds, or one beside an edge, whichever is farthest from
    its rim. The kernel's own may lie 0.0003 mm inside, where a hole with a rounded rim has not begun yet. down: _faces_down."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_IN

    from cad_for_ai.kernel.brep import _vec

    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    rim = _explore(face, TopAbs_EDGE)
    places = [props.CentreOfMass(), _inside(face)]
    for edge in rim[:: (len(rim) - 1) // 16 + 1]:
        places += _beside(edge, pln, _ASIDE_MM[-1])[1:][_inner(edge, down) :][:1]
    curves = [BRepAdaptor_Curve(edge) for edge in rim]
    ends = [np.linspace(curve.FirstParameter(), curve.LastParameter(), 17).tolist() for curve in curves]
    outline = np.array([_vec(curve.Value(t)) for curve, along in zip(curves, ends) for t in along])
    places = [at for at in places if at and BRepClass_FaceClassifier(face, at, 1e-4).State() == TopAbs_IN]
    return max(places, key=lambda at: np.linalg.norm(outline - _vec(at), axis=1).min(), default=None)


def _ends_material(edge: Any, faces: list[Any], material: _Material, pln: Any, clear: float) -> bool:
    """Whether an edge in the plane bounds the section of the bodies and the outline of none of the faces passes there: there
    is material just below or above the plane on one side of it and none on the other. A wall that only touches the plane has
    the same on both sides."""
    middle, *sides = _beside(edge, pln, _ASIDE_MM[0])
    if not sides or _on_a_rim(middle, faces) or _rim([edge]) < _SPECK_MM:
        return False
    shares = material.beside(edge, clear)
    if None in shares:
        shares = tuple(material.filled(side, 1e-6, -1e-6) for side in sides)
    return bool(shares[0]) != bool(shares[1])


def _lacks_a_neighbour(edge: Any, faces: list[tuple[Any, Any]], material: _Material, pln: Any, clear: float) -> bool:
    """Whether an edge in the plane has the midst of the material beside it, above and below the plane farther than clear, where
    there is none of the faces (with their boxes)."""
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.TopAbs import TopAbs_OUT

    shares = material.beside(edge, clear)
    if None not in shares and 1 not in shares:
        return False
    for mm in (mm for mm in _ASIDE_MM if mm > clear):
        for share, point in zip(shares, _beside(edge, pln, mm)[1:]):
            if (
                share in (1, None)
                and all(
                    box.IsOut(point) or BRepClass_FaceClassifier(face, point, 1e-4).State() == TopAbs_OUT
                    for face, box in faces
                )
                and material.filled(point, clear)
                and material.filled(point, -clear)
            ):
                return True
    return False


def _beside(edge: Any, pln: Any, mm: float, part: float = 0.5) -> list[Any]:
    """The middle of an edge in the plane, or another part of the way along it, and the points so far to its right and left,
    seen against the normal of the plane; the first alone for an edge without length or one that stands on the plane."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.gp import gp_Pnt, gp_Vec

    curve = BRepAdaptor_Curve(edge)
    u0, u1 = curve.FirstParameter(), curve.LastParameter()
    middle, along = gp_Pnt(), gp_Vec()
    curve.D1(u0 + part * (u1 - u0), middle, along)
    across = along.Crossed(gp_Vec(pln.Axis().Direction()))
    if across.Magnitude() < max(1e-12, 1e-3 * along.Magnitude()):
        return [middle]
    across.Normalize()
    across.Multiply(mm * min(1.0, along.Magnitude() * (u1 - u0)))
    return [middle, middle.Translated(across), middle.Translated(across.Reversed())]


def _uncovered(
    loops: Sequence[np.ndarray],
    bodies: list[Any],
    pln: Any,
    frame: tuple[Vec3, Vec3, Vec3],
    askew: float,
    beyond: float = -1.0,
) -> float:
    """How far from the plane the nearest flat face of the bodies lies that is parallel to it and that the outline of the section
    does not hold: what the kernel may leave out. A face that crosses the plane lies in it when its rim is no farther off than
    askew, as the rounding of a file sets it. Farther off, it is a slight slope that the plane cuts. beyond: faces that are no
    farther off than this are passed over."""
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_IN

    from cad_for_ai.kernel.brep import _vec

    o, n = _vec(pln.Location()), _vec(pln.Axis().Direction())
    margin = 2 * _COARSE_MM[-1]
    ends = np.array([(loop.min(axis=0) - margin, loop.max(axis=0) + margin) for loop in loops]).reshape(-1, 2, 2)
    nearest = math.inf
    for face in (face for body in bodies for face in _explore(body, TopAbs_FACE)):
        flat = _flat(face, n)
        if flat is None or abs((flat[0] - o) @ n) > 0.1:
            continue
        # looked at in the middle and just inside its rim, at up to 16 places all round, for the kernel may take the half of it
        places = [point for point in [_inside(face)] if point is not None]
        rim, down = _explore(face, TopAbs_EDGE), _faces_down(face, pln)
        for edge in rim[:: (len(rim) - 1) // 16 + 1]:
            for k in range(max(1, 16 // len(rim))):
                points = _beside(edge, pln, _INSIDE_MM, (k + 0.5) / max(1, 16 // len(rim)))
                places += points[1:][_inner(edge, down) :][:1]
        if not places:
            continue
        at = np.array([_vec(point) for point in places])
        heights = (at - o) @ n
        crosses = heights.min() < 0 < heights.max()
        off = 0.0 if crosses else float(np.abs(heights).min())
        if not beyond < off < min(nearest, 2 * _COARSE_MM[-1]) or (crosses and np.abs(heights).max() > askew):
            continue
        here = _to_plane(at, frame)
        round_it = ((ends[:, 0] <= here.max(axis=0)) & (ends[:, 1] >= here.min(axis=0))).all(axis=1)
        out = np.flatnonzero(~_held(here, [loops[k] for k in np.flatnonzero(round_it)], margin)).tolist()
        if any(BRepClass_FaceClassifier(face, places[k], 1e-4).State() == TopAbs_IN for k in out):
            nearest = off
    return nearest


def _held(points: np.ndarray, loops: Sequence[np.ndarray], margin: float) -> np.ndarray:
    """Which points (k, 2) lie inside the outlines, holes running the other way round, or no farther than the margin beside one:
    the chords of an outline leave out a little."""
    around, near = np.zeros(len(points)), np.zeros(len(points), dtype=bool)
    for loop in loops:
        a = loop - points[:, None]
        b = np.roll(a, -1, axis=1)
        around += np.arctan2(a[:, :, 0] * b[:, :, 1] - a[:, :, 1] * b[:, :, 0], (a * b).sum(axis=2)).sum(axis=1)
        step = b - a
        part = np.clip(-(a * step).sum(axis=2) / np.maximum((step**2).sum(axis=2), 1e-300), 0.0, 1.0)
        near |= np.linalg.norm(a + part[:, :, None] * step, axis=2).min(axis=1) <= margin
    return near | (np.abs(around) > math.pi)


def _own(shape: Any) -> Any:
    """A copy for a boolean. The kernel widens tolerances in the shapes it is given, but a measurement must not change the
    model. (Its non destructive mode loses faces of a solid whose faces share no edges.)"""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy

    return BRepBuilderAPI_Copy(shape, False, False).Shape()


def _boolean(op: Any, objects: list[Any], tools: list[Any]) -> Any:
    from OCP.collections import List_TopoDS_Shape

    first, second = List_TopoDS_Shape(), List_TopoDS_Shape()
    for shapes, listed in ((objects, first), (tools, second)):
        for shape in shapes:
            listed.Append(shape)
    op.SetArguments(first)
    op.SetTools(second)
    op.Build()
    if not op.IsDone():
        raise _section_failed("the kernel cannot cut the model there")
    return op.Shape()


def _bounds(edge: Any) -> bool:
    """Whether an edge of a section face lies on its boundary. A wall or a groove that touches the plane and ends inside
    the section leaves its line there as an edge with the face on both sides."""
    from OCP.TopAbs import TopAbs_FORWARD, TopAbs_REVERSED

    return edge.Orientation() in (TopAbs_FORWARD, TopAbs_REVERSED)


def _united(cuts: list[list[Any]], pln: Any, frame: tuple[Vec3, Vec3, Vec3]) -> list[Any]:
    """The faces of the section: the pieces of every cut, those that meet joined into one. At a step the cut returns the
    face of the part and the material beside it as neighbours, and bodies that touch or overlap give a piece each: read
    one by one, their common edges would count as outline and the inner piece as a hole. Regions that lie apart stay as
    they were cut. The result has to cover what the pieces cover together."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
    from OCP.TopAbs import TopAbs_FACE

    cuts = [cut for cut in cuts if cut]
    pieces = [face for cut in cuts for face in cut]
    edges = _edges(pieces)
    whole = all(_bounds(edge) for edge in edges)
    if whole and len(cuts) < 2 and not _shared(edges):
        return pieces
    laid = [_laid_on(face, pln) for face in pieces]
    curved = any(BRepAdaptor_Curve(edge).GetType() not in (GeomAbs_Line, GeomAbs_Circle) for edge in edges)
    if len(cuts) < 2:  # the pieces of one cut do not cover each other
        covered = _area(pieces, curved)
        off = 1e-6 * covered
    else:
        covered, length = _covered(laid, frame)
        off = _SAGITTA_MM * length
    rim = _rim(laid)

    def right(faces: list[Any], width: float) -> bool:
        return not _shared(_edges(faces)) and abs(_area(faces, curved) - covered) <= off + width * rim

    for splines in (False, True):  # the union may miss that a hyperbola crosses a line, not that a spline does
        if splines and not curved:
            break
        if splines:
            laid = [_laid_on(face, pln, splines=True) for face in pieces]
        for width in _SAME_WALL_MM:
            fuse = BRepAlgoAPI_Fuse()
            fuse.SetFuzzyValue(width)
            joined = _boolean(fuse, laid[:1], laid[1:]) if len(laid) > 1 else laid[0]
            faces = _no_specks(_explore(joined, TopAbs_FACE))
            if whole and len(faces) == len(pieces) and right(faces, width) and right(pieces, width):
                return pieces
            faces = _no_specks(_merged(joined))
            if right(faces, width):
                return faces
    raise _section_failed("the pieces of a step do not join")


def _merged(joined: Any) -> list[Any]:
    """The faces of a union, neighbours in one plane as one. The parts of a divided line or arc become one edge too, unless the
    kernel gives up on that, as at the rim of helical teeth: the outline has a few points more then."""
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    from OCP.TopAbs import TopAbs_FACE

    merge = ShapeUpgrade_UnifySameDomain(joined, True, True, False)
    try:
        merge.Build()
    except Exception:  # noqa: BLE001  the exceptions of the kernel have no class in common
        merge = ShapeUpgrade_UnifySameDomain(joined, False, True, False)
        merge.Build()
    return _explore(merge.Shape(), TopAbs_FACE)


def _rim(shapes: list[Any]) -> float:
    """The length of edges, or of those of faces."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    length = 0.0
    for shape in shapes:
        props = GProp_GProps()
        BRepGProp.LinearProperties_s(shape, props)
        length += float(props.Mass())
    return length


def _covered(faces: list[Any], frame: tuple[Vec3, Vec3, Vec3]) -> tuple[float, float]:
    """The area that faces cover together, each place once, and the length of their outlines: from polygons, as an account
    apart from the kernel, which now and then returns two pieces that cover each other, or drops one."""
    from manifold3d import CrossSection
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_WIRE

    loops: list[np.ndarray] = []
    for face in faces:
        outer = BRepTools.OuterWire_s(face)
        for wire in _explore(face, TopAbs_WIRE):
            _add_loop(wire, face, frame, wire.IsSame(outer), loops, [])
    return float(CrossSection(loops).area()), _length(loops)  # filled where the outlines wind round it at least once


def _no_specks(faces: list[Any]) -> list[Any]:
    return [face for face in faces if abs(_area([face], curved=False)) > _SPECK_MM**2]


def _edges(faces: list[Any]) -> list[Any]:
    from OCP.TopAbs import TopAbs_EDGE

    return [edge for face in faces for edge in _explore(face, TopAbs_EDGE)]


def _shared(edges: list[Any]) -> bool:
    """Whether two faces have an edge in common."""
    from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as IndexedMap

    seen = IndexedMap()
    for edge in edges:
        seen.Add(edge)
    return bool(seen.Extent() < len(edges))


def _laid_on(face: Any, pln: Any, splines: bool = False) -> Any:
    """The boundary of a piece as a face of the section plane itself, seen from the side of its normal. The pieces come
    on the surface of the part (of any kind, seen from either side, as far off as the file is coarse) or on the cutting
    face, and only neighbours on one surface merge. splines: write its hyperbolas and the like as splines."""
    from OCP.BRep import BRep_Builder, BRep_Tool
    from OCP.Geom import Geom_Plane
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FORWARD, TopAbs_WIRE
    from OCP.TopoDS import TopoDS, TopoDS_Face, TopoDS_Wire

    face = TopoDS.Face(face.Oriented(TopAbs_FORWARD))
    turned = _faces_down(face, pln)
    builder = BRep_Builder()
    out = TopoDS_Face()
    builder.MakeFace(out, Geom_Plane(pln), BRep_Tool.Tolerance_s(face))
    for wire in _explore(face, TopAbs_WIRE):
        edges = [edge for edge in _explore(wire, TopAbs_EDGE) if _bounds(edge)]
        if edges:
            rim = TopoDS_Wire()
            builder.MakeWire(rim)
            for edge in edges:
                builder.Add(rim, _as_spline(edge) if splines else edge)
            builder.Add(out, rim.Reversed() if turned else rim)
    return out


def _faces_down(face: Any, pln: Any) -> bool:
    """Whether a piece is seen from the side to which the normal of the plane does not point."""
    from OCP.BRepTools import BRepTools

    from cad_for_ai.kernel.brep import _outward_normal, _vec

    u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
    side = _outward_normal(face, 0.5 * (u0 + u1), 0.5 * (v0 + v1))
    return side is not None and float(side[1] @ _vec(pln.Axis().Direction())) < 0


def _inner(edge: Any, down: bool) -> int:
    """On which side of one of its edges a face lies: 0 on the right, 1 on the left. down: whether it faces down (_faces_down)."""
    from OCP.TopAbs import TopAbs_FORWARD

    return int((edge.Orientation() == TopAbs_FORWARD) != down)


def _as_spline(edge: Any) -> Any:
    """An edge with a spline for its curve, which is the same curve; lines and circles stay, and an edge without a curve in space,
    which would bring the kernel down."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.Geom import Geom_TrimmedCurve
    from OCP.GeomAbs import GeomAbs_BSplineCurve, GeomAbs_Circle, GeomAbs_Line
    from OCP.GeomConvert import GeomConvert
    from OCP.TopAbs import TopAbs_FORWARD
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS

    ad, curve = BRepAdaptor_Curve(edge), BRep_Tool.Curve_s(edge, 0.0, 1.0)
    if curve is None or ad.GetType() in (GeomAbs_Line, GeomAbs_Circle, GeomAbs_BSplineCurve):
        return edge
    curve = Geom_TrimmedCurve(curve, ad.FirstParameter(), ad.LastParameter())
    forward = TopoDS.Edge(edge.Oriented(TopAbs_FORWARD))
    ends = TopExp.FirstVertex_s(forward), TopExp.LastVertex_s(forward)
    made = BRepBuilderAPI_MakeEdge(GeomConvert.CurveToBSplineCurve_s(curve), *ends)
    return made.Edge().Oriented(edge.Orientation()) if made.IsDone() else edge


def _area(faces: list[Any], curved: bool) -> float:
    """The area of plane faces; curved: some of their edges are neither lines nor arcs."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    area = 0.0
    for face in faces:
        props = GProp_GProps()
        if curved:  # the quick integration misses up to a fifth of the area inside a wavy spline
            BRepGProp.SurfaceProperties_s(face, props, 1e-12)
        else:
            BRepGProp.SurfaceProperties_s(face, props)
        area += float(props.Mass())
    return area


def _check_outline(sec: Section2D) -> None:
    """The loops have to hold the area of the faces they are read from, each place once. A loop that lacks a piece, or one taken for
    a hole, is an error of the kernel and must not become a number."""
    from manifold3d import CrossSection
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_VERTEX

    drawn = sec.outline_area_mm2()
    ends = [float(BRep_Tool.MaxTolerance_s(face, kind)) for face in sec.faces for kind in (TopAbs_EDGE, TopAbs_VERTEX)]
    off = min(max(ends, default=0.0), _COARSE_MM[-1])  # one corner of a part may be far coarser than its outline
    limit = 2 * sec.tol_mm2 + off * _length(sec.loops) + 1e-9 * sec.area_mm2
    if not abs(drawn - sec.area_mm2) <= limit:  # also when a number is none
        raise _section_failed(f"its outline holds {drawn:.6g} mm2, its faces {sec.area_mm2:.6g} mm2")
    if len(sec.faces) > 1:
        once, held = float(CrossSection(sec.loops).area()), sum(_signed_area(loop) for loop in sec.loops)
        # the chords of a shaft and of its hub may cross where a gap finer than they are lies between them
        if held - once > limit + _SAGITTA_MM * _length(sec.loops):
            raise _section_failed(f"its pieces cover {once:.6g} mm2 and have {held:.6g} mm2 together")


def _add_loop(
    wire: Any,
    face: Any,
    frame: tuple[Vec3, Vec3, Vec3],
    outer: bool,
    loops: list[np.ndarray],
    arcs: list[dict[str, Any]],
) -> float:
    """Adds the loop of a wire and its arcs; the length of the chords that stand for curves without an arc."""
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepTools import BRepTools_WireExplorer
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_REVERSED

    steps: list[tuple[Any, bool]] = []
    wex = BRepTools_WireExplorer(wire, face)
    while wex.More():
        e = wex.Current()
        steps.append((e, e.Orientation() != TopAbs_REVERSED))
        wex.Next()
    if not steps or len(steps) != len(_explore(wire, TopAbs_EDGE)):
        props = GProp_GProps()
        BRepGProp.LinearProperties_s(wire, props)
        if props.Mass() > _SPECK_MM:
            raise _section_failed("its outline does not close")
        return 0.0
    pts, spans, chord_mm = _discretise(steps, frame)
    want_ccw = outer
    if (_signed_area(pts) > 0) != want_ccw:
        steps = [(e, not fwd) for e, fwd in reversed(steps)]
        pts, spans, chord_mm = _discretise(steps, frame)
    k = len(loops)
    loops.append(pts)
    for span in spans:
        span["loop"] = k
        arcs.append(span)
    return chord_mm


def _chords(ad: Any, u0: float, u1: float) -> list[float]:
    """Parameters of points on a curve whose chords stay within 0.01 mm of it. The choice of the kernel runs across the
    waves of a spline, so every chord is looked at in three places and halved where the curve leaves it."""
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection

    disc = GCPnts_QuasiUniformDeflection(ad, _SAGITTA_MM, u0, u1)
    us = np.array([disc.Parameter(i) for i in range(1, disc.NbPoints() + 1)] if disc.IsDone() else [u0, u1])
    low, high = us[:-1], us[1:]
    while len(low):
        places = low[:, None] + (high - low)[:, None] * [0.0, 0.21, 0.47, 0.77, 1.0]
        at = np.array([(p.X(), p.Y(), p.Z()) for p in map(ad.Value, places.ravel().tolist())]).reshape(-1, 5, 3)
        chord, way = at[:, 4:] - at[:, :1], at[:, 1:4] - at[:, :1]
        along = np.clip((way * chord).sum(axis=2) / np.maximum((chord**2).sum(axis=2), 1e-300), 0.0, 1.0)
        off = np.linalg.norm(way - along[:, :, None] * chord, axis=2).max(axis=1)
        halve = (off > _SAGITTA_MM) & (high - low > 1e-6 * (u1 - u0))
        middle = 0.5 * (low + high)[halve]
        us = np.concatenate([us, middle])
        low, high = np.concatenate([low[halve], middle]), np.concatenate([middle, high[halve]])
    return np.sort(us).tolist()


def _begun_at(start: np.ndarray, points: np.ndarray) -> tuple[np.ndarray, dict[str, Any]]:
    """An arc that begins a little beside its first point: on the circle through the new start, its middle and its end."""
    middle, end = points[len(points) // 2] - start, points[-1] - start
    m, e = float(middle @ middle), float(end @ end)
    centre = np.array([end[1] * m - middle[1] * e, middle[0] * e - end[0] * m])
    centre = start + centre / (2 * (middle[0] * end[1] - middle[1] * end[0]))
    x, y = (np.vstack([start, points[1:]]) - centre).T
    around, r = np.unwrap(np.arctan2(y, x)), float(np.hypot(x[0], y[0]))
    turn = np.linspace(around[0], around[-1], len(points))
    arc = {"c": centre.tolist(), "r": r, "a0_deg": math.degrees(turn[0]), "a1_deg": math.degrees(turn[-1])}
    return centre + r * np.column_stack([np.cos(turn), np.sin(turn)]), arc


def _discretise(steps: list[tuple[Any, bool]], frame: tuple[Vec3, Vec3, Vec3]) -> tuple[np.ndarray, list[dict], float]:
    """The loop polyline (first point not repeated), the exact arcs with their point spans, and the length of the chords
    of other curves. In a part from a file with few digits an edge ends up to its tolerance beside the start of the next.
    An arc keeps its end, and what follows it starts there."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line

    from cad_for_ai.kernel.brep import _vec

    o, xd, nd = (np.asarray(v, dtype=float) for v in frame)
    yd = np.cross(nd, xd)
    runs: list[tuple[np.ndarray, dict[str, Any] | None]] = []  # the points of every edge, and its arc
    chord_mm = 0.0
    for edge, forward in steps:
        ad = BRepAdaptor_Curve(edge)
        u0, u1 = float(ad.FirstParameter()), float(ad.LastParameter())
        kind = ad.GetType()
        if kind == GeomAbs_Circle and abs(float(_vec(ad.Circle().Axis().Direction()) @ nd)) < 1 - 1e-6:
            kind = None  # a circle that stands on the plane and bounds the section where it touches it
        if kind == GeomAbs_Line:
            params = [u0, u1]
        elif kind == GeomAbs_Circle:
            if len(steps) == 1:  # the whole outline, also when it ends a little before it closes
                u1 = u0 + 2 * math.pi
            r = float(ad.Circle().Radius())
            step = min(math.radians(_MAX_STEP_DEG), 2 * math.acos(max(-1.0, 1 - _SAGITTA_MM / r)) if r > 0 else 1.0)
            k = max(2, math.ceil(abs(u1 - u0) / step - 1e-9))  # a 90 deg arc in 5 deg steps is 18, also after a load
            params = list(np.linspace(u0, u1, k + 1))
        else:
            params = _chords(ad, u0, u1)
        if not forward:
            params = params[::-1]
        p3 = np.array([(p.X(), p.Y(), p.Z()) for p in map(ad.Value, params)])
        p2 = np.column_stack([(p3 - o) @ xd, (p3 - o) @ yd])
        arc = None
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
            arc = {
                "c": [float(c2[0]) + 0.0, float(c2[1]) + 0.0],
                "r": float(circ.Radius()),
                "a0_deg": a0,
                "a1_deg": a0 + sense * sweep,
            }
            if sweep < 359 and abs(math.dist(p2[0], c2) - circ.Radius()) > _MEET_MM[0]:  # its plane is a little askew
                p2, arc = _begun_at(p2[0], p2)
        elif kind != GeomAbs_Line:
            chord_mm += float(np.linalg.norm(np.diff(p2, axis=0), axis=1).sum())
        runs.append((p2, arc))
    pts: list[np.ndarray] = []
    spans: list[dict[str, Any]] = []
    for i, (p2, arc) in enumerate(runs):
        before, arc_before = runs[i - 1]
        gap = math.dist(before[-1], p2[0]) if arc_before and len(runs) > 1 else 0.0
        if arc and gap > _MEET_MM[1]:
            pts.append(before[-1])
        elif arc and gap > _MEET_MM[0]:
            p2, arc = _begun_at(before[-1], p2)
        elif gap > _MEET_MM[0]:
            p2 = np.vstack([before[-1:], p2[1:]])
        if arc:
            spans.append({"span": [len(pts), len(pts) + len(p2) - 1], **arc})
        pts.extend(p2[:-1])  # the last point is the next edge's first
    arr = np.array(pts) if pts else np.zeros((0, 2))
    n = len(arr)
    for s in spans:  # spans ending at the closing point wrap to index 0, written as len(loop)
        s["span"] = [s["span"][0], min(s["span"][1], n)]
    return arr, spans, chord_mm
