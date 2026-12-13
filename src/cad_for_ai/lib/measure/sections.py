"""Planar section properties (section 8.9 measure.section) from kernel.sections.planar_section, the one section
implementation: area, perimeter, regions and holes, centroid, second moments of area about the centroidal axes
parallel to the plane's x and y directions, principal moments, polar moment and width, plus the section as a flat
model (layer SECTION) for io.write.

Integrals (Green's theorem over every closed loop, outer loops counter-clockwise, holes clockwise) are exact for the
polygon loops of mesh sections. Polyline loops with exact arcs (section_props without `exact`): each chord of an arc
adds the circular segment between chord and arc, i.e. the signed integrals of the sector (centre, P, Q) minus those of
the triangle (centre, P, Q), so circles and arcs are exact too (a tube 12/8 gives 20 pi); other curves stay
polylines at the section's 0.01 mm sagitta (an ellipse loses 2e-3 of its area). B-rep sections therefore take their
integrals from the exact section faces (brep_section_exact: BRepGProp surface properties, exact for ellipses and
B-splines too, edge lengths by GCPnts_AbscissaPoint), the same common of solid() and the plane that
kernel.sections.planar_section builds. Second moments: ixx = int y'^2 dA, iyy = int x'^2 dA, ixy = int x' y' dA
about the centroid (x', y' along the plane's x and y), principal i1 <= i2 (section 2.5: ascending), j = ixx + iyy.
The width is the smallest distance between two parallel lines enclosing the section (rotating calipers on its convex
hull; curves sampled at 1e-5 mm sagitta, so the width is good to 2e-5 mm).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

__all__ = [
    "WIDTH_ABS_MM",
    "ExactSection",
    "SectionProps",
    "arc_segment_integrals",
    "brep_section_exact",
    "loop_integrals",
    "section_entities",
    "section_props",
    "sector_integrals",
]

_FINE_SAGITTA_MM = 1e-5
WIDTH_ABS_MM = 2.0 * _FINE_SAGITTA_MM  # an inscribed polygon at sagitta s narrows a width by up to 2 s


@dataclass(frozen=True)
class SectionProps:
    """Properties of a planar section (lengths mm, areas mm2, second moments mm4); centroid_2d in plane coordinates,
    centroid_mm in the model frame."""

    area_mm2: float
    perimeter_mm: float
    regions: int
    holes: int
    centroid_2d: np.ndarray
    centroid_mm: np.ndarray
    ixx_mm4: float
    iyy_mm4: float
    ixy_mm4: float
    i1_mm4: float
    i2_mm4: float
    j_mm4: float
    min_width_mm: float
    principal_angle_deg: float


def loop_integrals(p: np.ndarray) -> np.ndarray:
    """[A, int x dA, int y dA, int x^2 dA, int y^2 dA, int x y dA] of a closed polygon (first point not repeated;
    counter-clockwise positive), by Green's theorem."""
    q = np.asarray(p, dtype=float).reshape(-1, 2)
    if len(q) < 3:
        return np.zeros(6)
    x0, y0 = q[:, 0], q[:, 1]
    x1, y1 = np.roll(x0, -1), np.roll(y0, -1)
    c = x0 * y1 - x1 * y0
    return np.array(
        [
            c.sum() / 2.0,
            ((x0 + x1) * c).sum() / 6.0,
            ((y0 + y1) * c).sum() / 6.0,
            ((x0 * x0 + x0 * x1 + x1 * x1) * c).sum() / 12.0,
            ((y0 * y0 + y0 * y1 + y1 * y1) * c).sum() / 12.0,
            ((x0 * y1 + 2 * x0 * y0 + 2 * x1 * y1 + x1 * y0) * c).sum() / 24.0,
        ]
    )


def sector_integrals(c: Sequence[float], r: float, a: float, b: float) -> np.ndarray:
    """The integrals of loop_integrals over the circular sector of centre c and radius r from angle a to b (rad),
    signed by the direction (b < a: negative)."""
    cx, cy = float(c[0]), float(c[1])
    d = b - a
    area = 0.5 * r * r * d
    s1 = r**3 / 3.0 * (math.sin(b) - math.sin(a))  # int r cos(phi) over the sector, without the centre
    c1 = r**3 / 3.0 * (math.cos(a) - math.cos(b))  # int r sin(phi)
    cos2 = d / 2.0 + (math.sin(2 * b) - math.sin(2 * a)) / 4.0
    sin2 = d / 2.0 - (math.sin(2 * b) - math.sin(2 * a)) / 4.0
    cs = (math.sin(b) ** 2 - math.sin(a) ** 2) / 2.0
    r4 = r**4 / 4.0
    return np.array(
        [
            area,
            cx * area + s1,
            cy * area + c1,
            cx * cx * area + 2 * cx * s1 + r4 * cos2,
            cy * cy * area + 2 * cy * c1 + r4 * sin2,
            cx * cy * area + cx * c1 + cy * s1 + r4 * cs,
        ]
    )


def arc_segment_integrals(c: Sequence[float], r: float, p: np.ndarray, q: np.ndarray) -> tuple[np.ndarray, float]:
    """(integrals, length change) of replacing the chord p -> q by the arc of centre c through them (the shorter
    way, as section loops step at most 5 deg): sector minus triangle (Green's theorem), and r |delta| - |q - p|."""
    cc = np.asarray(c, dtype=float)
    v0, v1 = np.asarray(p, dtype=float) - cc, np.asarray(q, dtype=float) - cc
    a = math.atan2(v0[1], v0[0])
    delta = math.atan2(v0[0] * v1[1] - v0[1] * v1[0], v0[0] * v1[0] + v0[1] * v1[1])
    sector = sector_integrals(cc, r, a, a + delta)
    tri = loop_integrals(np.array([cc, p, q]))
    return sector - tri, r * abs(delta) - float(np.linalg.norm(np.asarray(q) - np.asarray(p)))


def _loop_arcs(sec: Any) -> dict[int, list[Mapping[str, Any]]]:
    out: dict[int, list[Mapping[str, Any]]] = {}
    for arc in sec.arcs:
        out.setdefault(int(arc["loop"]), []).append(arc)
    return out


@dataclass(frozen=True)
class ExactSection:
    """The integrals of a B-rep section from its exact faces: ints = [A, int x dA, int y dA, int x^2 dA, int y^2 dA,
    int x y dA] in plane coordinates (about the plane origin), the boundary length and boundary points at 1e-5 mm
    sagitta (plane coordinates, for the width)."""

    ints: np.ndarray
    perimeter_mm: float
    boundary: np.ndarray


def brep_section_exact(model: Any, frame: Any) -> ExactSection | None:
    """The exact integrals of the planar section of a B-rep on `frame` (origin, x_dir, normal): the common of
    solid() and a planar face covering the model (as kernel.sections builds it), then BRepGProp surface properties
    of its faces (area, centre and inertia about it, turned into plane coordinates), edge lengths by
    GCPnts_AbscissaPoint to 1e-10 and edges sampled at 1e-5 mm sagitta. None when the section is empty."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepGProp import BRepGProp
    from OCP.GCPnts import GCPnts_AbscissaPoint, GCPnts_QuasiUniformDeflection
    from OCP.GeomAbs import GeomAbs_Line
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pln, gp_Pnt
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    from cad_for_ai.core.errors import CadError

    o, x, n = (np.asarray(v, dtype=float) for v in frame)
    y = np.cross(n, x)
    lo, hi = (np.asarray(v, dtype=float) for v in model.bbox())
    half = float(np.linalg.norm(hi - lo)) + float(np.linalg.norm(0.5 * (lo + hi) - o)) + 1.0
    pln = gp_Pln(gp_Ax3(gp_Pnt(*map(float, o)), gp_Dir(*map(float, n)), gp_Dir(*map(float, x))))
    big = BRepBuilderAPI_MakeFace(pln, -half, half, -half, half).Face()
    common = BRepAlgoAPI_Common(model.solid(), big)
    if not common.IsDone():
        raise CadError("E_GEOM_OP_FAILED", "the planar section failed", "check the model with part.heal")
    result = common.Shape()
    total = GProp_GProps()
    perimeter = 0.0
    pts: list[np.ndarray] = []
    faces = TopExp_Explorer(result, TopAbs_FACE)
    found = False
    while faces.More():
        face = TopoDS.Face(faces.Current())
        faces.Next()
        props = GProp_GProps()
        BRepGProp.SurfaceProperties_s(face, props, 1e-12)
        total.Add(props)
        found = True
        edges = TopExp_Explorer(face, TopAbs_EDGE)
        while edges.More():
            ad = BRepAdaptor_Curve(TopoDS.Edge(edges.Current()))
            edges.Next()
            u0, u1 = float(ad.FirstParameter()), float(ad.LastParameter())
            perimeter += float(GCPnts_AbscissaPoint.Length_s(ad, u0, u1, 1e-10))
            if ad.GetType() == GeomAbs_Line:
                params = [u0, u1]
            else:
                disc = GCPnts_QuasiUniformDeflection(ad, _FINE_SAGITTA_MM, u0, u1)
                params = [disc.Parameter(i) for i in range(1, disc.NbPoints() + 1)] if disc.IsDone() else [u0, u1]
            p3 = np.array([[ad.Value(t).X(), ad.Value(t).Y(), ad.Value(t).Z()] for t in params]) - o
            pts.append(np.column_stack([p3 @ x, p3 @ y]))
    area = float(total.Mass()) if found else 0.0
    if area <= 0.0:
        return None
    c3 = total.CentreOfMass()
    c = np.array([c3.X(), c3.Y(), c3.Z()]) - o
    cx, cy = float(c @ x), float(c @ y)
    mat = total.MatrixOfInertia()
    tensor = np.array([[mat.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)], dtype=float)
    rot = np.vstack([x, y, n])
    local = rot @ tensor @ rot.T  # about the centroid, plane axes: [[int y'^2, -int x'y', .], [., int x'^2, .], ...]
    ixx_c, iyy_c, ixy_c = float(local[0, 0]), float(local[1, 1]), -0.5 * float(local[0, 1] + local[1, 0])
    ints = np.array(
        [area, area * cx, area * cy, iyy_c + area * cx * cx, ixx_c + area * cy * cy, ixy_c + area * cx * cy]
    )
    return ExactSection(ints, perimeter, np.vstack(pts) if pts else np.zeros((0, 2)))


def section_props(sec: Any, exact: ExactSection | None = None) -> SectionProps:
    """The properties of a kernel.sections.Section2D (exact for polygons, lines and circular arcs); with `exact`
    (brep_section_exact of the same section) the integrals, perimeter and width points come from it and the loops
    only count regions and holes."""
    from cad_for_ai.lib.measure.obb import hull2d, width2d

    totals = np.zeros(6)
    perimeter = 0.0
    regions = holes = 0
    arcs = _loop_arcs(sec)
    hull_pts: list[np.ndarray] = []
    for k, loop in enumerate(sec.loops):
        pts = np.asarray(loop, dtype=float).reshape(-1, 2)
        if len(pts) < 3:
            continue
        ints = loop_integrals(pts)
        seg = np.linalg.norm(np.roll(pts, -1, axis=0) - pts, axis=1)
        length = float(seg.sum())
        n = len(pts)
        for arc in arcs.get(k, ()):
            i0, i1 = int(arc["span"][0]), int(arc["span"][1])
            for j in range(i0, i1):
                pj, pk = pts[j % n], pts[(j + 1) % n]
                extra, dl = arc_segment_integrals(arc["c"], float(arc["r"]), pj, pk)
                ints = ints + extra
                length += dl
            hull_pts.append(_arc_points(arc))
        totals += ints
        perimeter += length
        if ints[0] > 0:
            regions += 1
        else:
            holes += 1
        hull_pts.append(pts)
    if exact is not None:
        totals = np.asarray(exact.ints, dtype=float)
        perimeter = float(exact.perimeter_mm)
        hull_pts = [exact.boundary] if len(exact.boundary) else hull_pts
    area = float(totals[0])
    o, x_dir, normal = (np.asarray(v, dtype=float) for v in sec.plane)
    y_dir = np.cross(normal, x_dir)
    if area <= 0:
        zero = np.zeros(2)
        return SectionProps(0.0, perimeter, regions, holes, zero, o.copy(), 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    cx, cy = totals[1] / area, totals[2] / area
    ixx = float(totals[4] - area * cy * cy)
    iyy = float(totals[3] - area * cx * cx)
    ixy = float(totals[5] - area * cx * cy)
    # section 2.5 rule 6: values below 1e-9 of their scale are rounding noise and written as 0 (a symmetric
    # section's ixy is -6e-13 on one kernel and +4e-13 on the other)
    scale = abs(ixx) + abs(iyy)
    ixy = _snap(ixy, scale)
    ixx, iyy = _snap(ixx, scale), _snap(iyy, scale)
    mean = 0.5 * (ixx + iyy)
    rad = _snap(math.hypot(0.5 * (ixx - iyy), ixy), scale)
    i1, i2 = mean - rad, mean + rad
    angle = 0.5 * math.degrees(math.atan2(-2.0 * ixy, ixx - iyy)) if rad > 0 else 0.0
    size = math.sqrt(area)
    cx, cy = _snap(cx, size), _snap(cy, size)
    width = width2d(hull2d(np.vstack(hull_pts)))[0] if hull_pts else 0.0
    centre3 = o + cx * x_dir + cy * y_dir
    return SectionProps(
        area_mm2=area,
        perimeter_mm=perimeter,
        regions=regions,
        holes=holes,
        centroid_2d=np.array([cx, cy]),
        centroid_mm=centre3,
        ixx_mm4=ixx,
        iyy_mm4=iyy,
        ixy_mm4=ixy,
        i1_mm4=i1,
        i2_mm4=i2,
        j_mm4=ixx + iyy,
        min_width_mm=width,
        principal_angle_deg=angle,
    )


def _snap(value: float, scale: float) -> float:
    """0.0 when |value| <= 1e-9 x scale (section 2.5 rule 6), else the value; never -0.0."""
    return 0.0 if abs(value) <= 1e-9 * scale else float(value) + 0.0


def _arc_points(arc: Mapping[str, Any]) -> np.ndarray:
    """Points along an exact section arc at 1e-5 mm sagitta (for the width)."""
    r = float(arc["r"])
    a0, a1 = math.radians(float(arc["a0_deg"])), math.radians(float(arc["a1_deg"]))
    step = 2 * math.acos(max(-1.0, 1 - _FINE_SAGITTA_MM / r)) if r > _FINE_SAGITTA_MM else 0.1
    n = max(2, min(20000, math.ceil(abs(a1 - a0) / max(step, 1e-9))))
    t = np.linspace(a0, a1, n + 1)
    c = arc["c"]
    return np.column_stack([float(c[0]) + r * np.cos(t), float(c[1]) + r * np.sin(t)])


def section_entities(sec: Any) -> list[dict[str, Any]]:
    """The section's loops as flat entities in plane coordinates (ids e0, e1, ...): exact arcs ("arc", counter-
    clockwise from a0_deg to a1_deg) and circles where the B-rep section has them, polylines elsewhere (closed for
    loops without arcs)."""
    out: list[dict[str, Any]] = []
    arcs = _loop_arcs(sec)

    def add(ent: dict[str, Any]) -> None:
        ent["id"] = f"e{len(out)}"
        out.append(ent)

    def pts_of(a: np.ndarray) -> list[list[float]]:
        return [[float(v[0]) + 0.0, float(v[1]) + 0.0] for v in a]

    for k, loop in enumerate(sec.loops):
        pts = np.asarray(loop, dtype=float).reshape(-1, 2)
        n = len(pts)
        if n < 3:
            continue
        spans = sorted(arcs.get(k, ()), key=lambda a: int(a["span"][0]))
        if not spans:
            add({"type": "polyline", "pts": pts_of(pts), "closed": True})
            continue
        if len(spans) == 1 and int(spans[0]["span"][1]) - int(spans[0]["span"][0]) >= n:
            arc = spans[0]
            add({"type": "circle", "c": [float(v) for v in arc["c"]], "r": float(arc["r"])})
            continue
        start = int(spans[0]["span"][0])
        pos = start
        for i, arc in enumerate(spans):
            i0, i1 = int(arc["span"][0]), int(arc["span"][1])
            if i0 > pos:
                add({"type": "polyline", "pts": pts_of(pts[pos : i0 + 1]), "closed": False})
            a0, a1 = float(arc["a0_deg"]), float(arc["a1_deg"])
            if a1 < a0:
                a0, a1 = a1, a0  # flat arcs run counter-clockwise from a0 to a1
            add({"type": "arc", "c": [float(v) for v in arc["c"]], "r": float(arc["r"]), "a0_deg": a0, "a1_deg": a1})
            pos = i1
            if i == len(spans) - 1 and (pos % n) != start:
                tail = [pts[j % n] for j in range(pos, start + n + 1)] if start + n > pos else []
                if len(tail) >= 2:
                    add({"type": "polyline", "pts": pts_of(np.array(tail)), "closed": False})
    return out
