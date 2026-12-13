"""Projected views of solids (section 8.3, draw.views): view frames, hidden-line removal of B-reps, conversion of
projected edges to flat entities, and the first-angle layout of several views.

Directions follow section 2.5 rule 7 (ISO first-angle projection): front looks along +y, back along -y, top along
-z, bottom along +z, right along -x, left along +x; iso looks along (-1, 1, -1) (from the front-right-top corner).
A view's horizontal axis is right = forward x up and its vertical axis is up (+z for front, back, left, right and
iso; +y for top; -y for bottom), so a view coordinate is the dot product of the model point with each axis.

B-rep views use build123d's hidden-line removal (Shape.drawing_view, named project_to_viewport before build123d
0.14) from far away on the view axis through the origin: it returns each visible line once, drops hidden lines lying
under visible ones and merges the pieces HLR splits. Lines, circles and arcs stay exact; other curves become
polylines at 0.01 mm sagitta.

Layout (first angle): the top view sits below the front view, the bottom view above it, the right view on its left,
the left view on its right, the back view right of the left view, and iso right of everything, top-aligned; views
are gap_mm apart and keep the front view's projection lines (x for top and bottom, height for the side views).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

__all__ = ["VIEWS", "brep_view_edges", "entity_bbox", "entity_length", "layout", "view_frame"]

VIEWS = ("front", "back", "top", "bottom", "left", "right", "iso")
_DIRS: dict[str, tuple[tuple[float, float, float], tuple[float, float, float]]] = {
    "front": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    "back": ((0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),
    "top": ((0.0, 0.0, -1.0), (0.0, 1.0, 0.0)),
    "bottom": ((0.0, 0.0, 1.0), (0.0, -1.0, 0.0)),
    "left": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    "right": ((-1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    "iso": ((-1.0, 1.0, -1.0), (0.0, 0.0, 1.0)),
}
SAGITTA_MM = 0.01


def view_frame(view: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(forward, right, up) unit vectors of a named view."""
    f, up = (np.asarray(v, dtype=float) for v in _DIRS[view])
    f = f / np.linalg.norm(f)
    up = up - np.dot(up, f) * f
    up = up / np.linalg.norm(up)
    right = np.cross(f, up)
    return f, right, up


def _clean(v: float) -> float:
    return 0.0 if abs(v) < 1e-12 else float(v) + 0.0


def _edge_entity(edge: Any) -> dict[str, Any] | None:
    """A flat entity body for one projected build123d edge (z = 0 in view coordinates)."""
    from build123d import GeomType

    gt = edge.geom_type
    p0, p1 = edge.position_at(0), edge.position_at(1)
    if gt == GeomType.LINE:
        if math.hypot(p1.X - p0.X, p1.Y - p0.Y) <= 1e-12:
            return None
        return {"type": "line", "p0": [_clean(p0.X), _clean(p0.Y)], "p1": [_clean(p1.X), _clean(p1.Y)]}
    if gt == GeomType.CIRCLE:
        c = edge.arc_center
        r = float(edge.radius)
        if edge.is_closed:
            return {"type": "circle", "c": [_clean(c.X), _clean(c.Y)], "r": r}
        pm = edge.position_at(0.5)
        a_s = math.degrees(math.atan2(p0.Y - c.Y, p0.X - c.X))
        a_e = math.degrees(math.atan2(p1.Y - c.Y, p1.X - c.X))
        a_m = math.degrees(math.atan2(pm.Y - c.Y, pm.X - c.X))
        span = (a_e - a_s) % 360.0
        if (a_m - a_s) % 360.0 <= span:
            a0, a1 = a_s, a_s + span
        else:
            a0, a1 = a_e, a_e + (360.0 - span)
        return {"type": "arc", "c": [_clean(c.X), _clean(c.Y)], "r": r, "a0_deg": a0, "a1_deg": a1}
    pts = _discretise(edge)
    if len(pts) < 2:
        return None
    return {"type": "polyline", "pts": [[_clean(x), _clean(y)] for x, y in pts], "closed": False}


def _discretise(edge: Any) -> list[tuple[float, float]]:
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection

    ad = BRepAdaptor_Curve(edge.wrapped)
    u0, u1 = float(ad.FirstParameter()), float(ad.LastParameter())
    disc = GCPnts_QuasiUniformDeflection(ad, SAGITTA_MM, u0, u1)
    if disc.IsDone() and disc.NbPoints() >= 2:
        params = [disc.Parameter(i) for i in range(1, disc.NbPoints() + 1)]
    else:
        params = list(np.linspace(u0, u1, 33))
    out = []
    for t in params:
        p = ad.Value(t)
        out.append((float(p.X()), float(p.Y())))
    return out


def brep_view_edges(model: Any, view: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], float]:
    """(visible entity bodies, hidden entity bodies, total hidden length in mm) of a B-rep model in a view."""
    from build123d import Shape

    shape = Shape.cast(model.solid())
    f, _right, up = view_frame(view)
    lo, hi = model.bbox()
    dist = 10.0 * (float(np.linalg.norm(np.subtract(hi, lo))) + float(np.linalg.norm(lo)) + float(np.linalg.norm(hi)))
    eye = tuple(float(v) for v in (-f * (dist + 100.0)))
    project = getattr(shape, "drawing_view", None) or shape.project_to_viewport
    visible, hidden = project(eye, tuple(float(v) for v in up), (0.0, 0.0, 0.0))
    vis = [b for b in (_edge_entity(e) for e in visible) if b is not None]
    hid = [b for b in (_edge_entity(e) for e in hidden) if b is not None]
    hidden_len = float(sum(e.length for e in hidden))
    return vis, hid, hidden_len


def entity_length(ent: Mapping[str, Any]) -> float:
    """Length of a line, arc, circle or polyline entity body."""
    t = ent.get("type")
    if t == "line":
        return math.dist(ent["p0"], ent["p1"])
    if t == "circle":
        return 2.0 * math.pi * float(ent["r"])
    if t == "arc":
        return math.radians((float(ent["a1_deg"]) - float(ent["a0_deg"])) % 360.0 or 360.0) * float(ent["r"])
    if t == "polyline":
        pts = np.asarray(ent["pts"], dtype=float)
        if ent.get("closed"):
            pts = np.vstack([pts, pts[:1]])
        return float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum())
    return 0.0


def entity_bbox(ent: Mapping[str, Any]) -> tuple[float, float, float, float] | None:
    """(xmin, ymin, xmax, ymax) of an entity body (arcs exact); None for text and points without size."""
    t = ent.get("type")
    if t == "line":
        xs, ys = [ent["p0"][0], ent["p1"][0]], [ent["p0"][1], ent["p1"][1]]
        return (min(xs), min(ys), max(xs), max(ys))
    if t == "circle":
        (cx, cy), r = ent["c"], float(ent["r"])
        return (cx - r, cy - r, cx + r, cy + r)
    if t == "arc":
        (cx, cy), r = ent["c"], float(ent["r"])
        a0 = float(ent["a0_deg"])
        span = (float(ent["a1_deg"]) - a0) % 360.0 or 360.0
        angs = [a0, a0 + span] + [k * 90.0 for k in range(-8, 13) if 0.0 <= (k * 90.0 - a0) % 360.0 <= span]
        xs = [cx + r * math.cos(math.radians(a)) for a in angs]
        ys = [cy + r * math.sin(math.radians(a)) for a in angs]
        return (min(xs), min(ys), max(xs), max(ys))
    if t in ("polyline", "spline"):
        pts = np.asarray(ent["pts"], dtype=float)
        return (float(pts[:, 0].min()), float(pts[:, 1].min()), float(pts[:, 0].max()), float(pts[:, 1].max()))
    if t == "dim":
        xs, ys = [ent["p0"][0], ent["p1"][0]], [ent["p0"][1], ent["p1"][1]]
        return (min(xs), min(ys), max(xs), max(ys))
    return None


def _union(boxes: Sequence[tuple[float, float, float, float] | None]) -> tuple[float, float, float, float] | None:
    got = [b for b in boxes if b is not None]
    if not got:
        return None
    arr = np.asarray(got)
    return (float(arr[:, 0].min()), float(arr[:, 1].min()), float(arr[:, 2].max()), float(arr[:, 3].max()))


def bbox_of(entities: Sequence[Mapping[str, Any]]) -> tuple[float, float, float, float] | None:
    """The bounding box of entity bodies, or None when they have none."""
    return _union([entity_bbox(e) for e in entities])


def layout(boxes: Mapping[str, tuple[float, float, float, float] | None], gap: float) -> dict[str, tuple[float, float]]:
    """Offsets (dx, dy) placing each view's box in first-angle projection around the front view (see module doc);
    without a front view the views are placed left to right in the given order."""
    offsets: dict[str, tuple[float, float]] = {}
    present = {v: b for v, b in boxes.items() if b is not None}
    empty = (0.0, 0.0, 0.0, 0.0)
    if "front" not in present:
        x = 0.0
        for v in boxes:
            b = present.get(v, empty)
            offsets[v] = (x - b[0], -b[1])
            x += (b[2] - b[0]) + gap
        return offsets
    fr = present["front"]
    offsets["front"] = (0.0, 0.0)
    placed = {"front": fr}

    def moved(v: str) -> tuple[float, float, float, float]:
        b = present.get(v, empty)
        dx, dy = offsets[v]
        return (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy)

    for v in boxes:
        if v in ("front", "iso", "back"):
            continue
        b = present.get(v, empty)
        if v == "top":
            offsets[v] = (0.0, fr[1] - gap - b[3])
        elif v == "bottom":
            offsets[v] = (0.0, fr[3] + gap - b[1])
        elif v == "right":
            offsets[v] = (fr[0] - gap - b[2], 0.0)
        elif v == "left":
            offsets[v] = (fr[2] + gap - b[0], 0.0)
        placed[v] = moved(v)
    if "back" in boxes:
        b = present.get("back", empty)
        anchor = placed.get("left", fr)
        offsets["back"] = (anchor[2] + gap - b[0], 0.0)
        placed["back"] = moved("back")
    if "iso" in boxes:
        b = present.get("iso", empty)
        right_edge = max(p[2] for p in placed.values())
        top_edge = max(p[3] for p in placed.values())
        offsets["iso"] = (right_edge + gap - b[0], top_edge - b[3])
    return offsets


def move_entity(ent: Mapping[str, Any], scale: float, dx: float, dy: float) -> dict[str, Any]:
    """An entity body scaled about the origin, then moved by (dx, dy)."""

    def tp(p: Sequence[float]) -> list[float]:
        return [_clean(float(p[0]) * scale + dx), _clean(float(p[1]) * scale + dy)]

    rec = dict(ent)
    t = ent.get("type")
    if t in ("line", "dim"):
        rec["p0"], rec["p1"] = tp(ent["p0"]), tp(ent["p1"])
    elif t in ("arc", "circle"):
        rec["c"], rec["r"] = tp(ent["c"]), float(ent["r"]) * scale
    elif t in ("polyline", "spline"):
        rec["pts"] = [tp(p) for p in ent["pts"]]
    elif t == "text":
        rec["at"] = tp(ent["at"])
    return rec
