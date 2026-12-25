"""Sketch entities (section 4.10.5) for the sketch package: validation of entity dicts, named points, and exact
primitives (line segments and circular arcs) with lengths, tangents, offsets, intersections and exact areas.

Entity dicts follow kernel.sketch: {"id": "e0", "type": "line", "p0": [x, y], "p1": [x, y]}; arc: c, r, a0_deg, a1_deg
(counter-clockwise from a0 to a1); circle: c, r; point: p; polyline: pts, closed; spline: pts (fit points), closed.
Optional keys: "construction": true (helper geometry, never part of a profile) and "key" (the edge name extrusions use
for side faces, e.g. "n" for the north edge of sketch.rect; the id when absent).

Named points (constraint refs "e0.p1"): line p0 p1; arc p0 (start) p1 (end) c; circle c; point p; polyline and
spline p0 .. p<k>. A Prim is one exact piece of an outline: a segment, or a circular arc with a signed sweep
(radians, positive counter-clockwise); a full circle is an arc from a point back to itself with sweep 2 pi.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.sketch.diagnostics import CODES, FINDINGS  # noqa: F401 - keep the existing module exports

__all__ = [
    "DEFAULT_TOL_MM",
    "ENTITY_TYPES",
    "JOIN_MM",
    "PROFILE_TYPES",
    "Prim",
    "arc_points_tol",
    "entity_key",
    "entity_names",
    "entity_prims",
    "intersect",
    "named_points",
    "next_id",
    "normalise_entities",
    "note_drawing",
    "point_names",
    "prims_to_entities",
    "transform_entities",
]

DEFAULT_TOL_MM = 0.01  # sagitta of arc discretisation, as kernel.sketch profiles
JOIN_MM = 1e-6  # end points closer than this are one vertex (kernel.sketch chains with the same tolerance)
ENTITY_TYPES = ("line", "arc", "circle", "point", "polyline", "spline")
PROFILE_TYPES = ("line", "arc", "circle", "polyline", "spline")
TWO_PI = 2.0 * math.pi
_EPS = 1e-12


# --- validation ---------------------------------------------------------------------------------------------------


def _vec2(value: Any) -> tuple[float, float] | None:
    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            x, y = float(value[0]), float(value[1])
        except (TypeError, ValueError):
            return None
        if math.isfinite(x) and math.isfinite(y):
            return (x + 0.0, y + 0.0)
    return None


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v + 0.0 if math.isfinite(v) else None


def next_id(used: Iterable[str]) -> str:
    """The smallest free entity id e<k>."""
    taken = {int(u[1:]) for u in used if isinstance(u, str) and u[:1] == "e" and u[1:].isdigit()}
    k = 0
    while k in taken:
        k += 1
    return f"e{k}"


def normalise_entities(raw: Sequence[Any], *, param: str = "entities") -> list[dict[str, Any]]:
    """Validated entity dicts with float coordinates and ids e<k> (missing ids are assigned in order).

    Raises E_PARAM_TYPE (param `param`) listing every problem: unknown type, missing or non-numeric fields, a
    non-positive radius, a zero-length line, a polyline with fewer than 2 points, a bad or duplicated id."""
    if not isinstance(raw, (list, tuple)):
        raise CadError("E_PARAM_TYPE", f"{param} must be a list of entity objects", "pass a JSON list", param=param)
    problems: list[str] = []
    given = [e.get("id") for e in raw if isinstance(e, Mapping) and e.get("id") is not None]
    used: set[str] = set()
    for gid in given:
        if not (isinstance(gid, str) and gid[:1] == "e" and gid[1:].isdigit()):
            problems.append(f"id {gid!r} is not e<k>")
        elif gid in used:
            problems.append(f"id {gid} is used twice")
        used.add(str(gid))
    out: list[dict[str, Any]] = []
    for i, ent in enumerate(raw):
        where = f"entity {i}"
        if not isinstance(ent, Mapping):
            problems.append(f"{where} is not an object")
            continue
        etype = ent.get("type")
        eid = ent.get("id")
        if eid is None:
            eid = next_id(used)
            used.add(eid)
        else:
            where = f"entity {eid}"
        rec: dict[str, Any] = {"id": str(eid), "type": etype}
        if etype == "line":
            p0, p1 = _vec2(ent.get("p0")), _vec2(ent.get("p1"))
            if p0 is None or p1 is None:
                problems.append(f"{where}: a line needs p0 and p1 as [x, y]")
                continue
            if math.dist(p0, p1) <= _EPS:
                problems.append(f"{where}: zero-length line")
                continue
            rec.update(p0=list(p0), p1=list(p1))
        elif etype in ("arc", "circle"):
            c, r = _vec2(ent.get("c")), _num(ent.get("r"))
            if c is None or r is None or r <= 0:
                problems.append(f"{where}: an {etype} needs c as [x, y] and r > 0")
                continue
            rec.update(c=list(c), r=r)
            if etype == "arc":
                a0, a1 = _num(ent.get("a0_deg")), _num(ent.get("a1_deg"))
                if a0 is None or a1 is None:
                    problems.append(f"{where}: an arc needs a0_deg and a1_deg (counter-clockwise from a0 to a1)")
                    continue
                rec.update(a0_deg=a0, a1_deg=a1)
        elif etype == "point":
            p = _vec2(ent.get("p"))
            if p is None:
                problems.append(f"{where}: a point needs p as [x, y]")
                continue
            rec["p"] = list(p)
        elif etype in ("polyline", "spline"):
            pts = ent.get("pts")
            vals = [_vec2(p) for p in pts] if isinstance(pts, (list, tuple)) else []
            if len(vals) < 2 or any(v is None for v in vals):
                problems.append(f"{where}: a {etype} needs pts as a list of at least 2 [x, y] points")
                continue
            rec["pts"] = [list(v) for v in vals if v is not None]
            rec["closed"] = bool(ent.get("closed", False))
        else:
            problems.append(f"{where}: type {etype!r} is not one of {'|'.join(ENTITY_TYPES)}")
            continue
        if ent.get("construction"):
            rec["construction"] = True
        key = ent.get("key")
        if key is not None:
            if not isinstance(key, str) or not key or not key.isascii() or any(ch in key for ch in "[]^~ "):
                problems.append(f"{where}: key {key!r} must be a short ASCII name without brackets, ^, ~ or spaces")
                continue
            rec["key"] = key
        out.append(rec)
    if problems:
        shown = "; ".join(problems[:3]) + (f"; +{len(problems) - 3} more" if len(problems) > 3 else "")
        raise CadError(
            "E_PARAM_TYPE",
            f"{param}: {shown}",
            "line p0 p1; arc c r a0_deg a1_deg; circle c r; point p; polyline pts closed; ids e0, e1, ...",
            param=param,
        )
    return out


def entity_key(ent: Mapping[str, Any]) -> str:
    """The side key of an entity: its "key" when given, else its id."""
    return str(ent.get("key") or ent.get("id", ""))


# --- named points -------------------------------------------------------------------------------------------------


def point_names(ent: Mapping[str, Any]) -> list[str]:
    """The named points of an entity (constraint refs "<id>.<name>")."""
    t = ent.get("type")
    if t == "line":
        return ["p0", "p1"]
    if t == "arc":
        return ["p0", "p1", "c"]
    if t == "circle":
        return ["c"]
    if t == "point":
        return ["p"]
    if t in ("polyline", "spline"):
        return [f"p{i}" for i in range(len(ent.get("pts", ())))]
    return []


def named_points(ent: Mapping[str, Any]) -> dict[str, tuple[float, float]]:
    """name -> (x, y) of every named point of an entity."""
    t = ent.get("type")
    if t == "line":
        return {"p0": tuple(ent["p0"]), "p1": tuple(ent["p1"])}  # type: ignore[dict-item]
    if t == "arc":
        c, r = ent["c"], float(ent["r"])
        a0, a1 = math.radians(float(ent["a0_deg"])), math.radians(float(ent["a1_deg"]))
        return {
            "p0": (c[0] + r * math.cos(a0), c[1] + r * math.sin(a0)),
            "p1": (c[0] + r * math.cos(a1), c[1] + r * math.sin(a1)),
            "c": (float(c[0]), float(c[1])),
        }
    if t == "circle":
        return {"c": (float(ent["c"][0]), float(ent["c"][1]))}
    if t == "point":
        return {"p": (float(ent["p"][0]), float(ent["p"][1]))}
    if t in ("polyline", "spline"):
        return {f"p{i}": (float(p[0]), float(p[1])) for i, p in enumerate(ent.get("pts", ()))}
    return {}


# --- primitives ---------------------------------------------------------------------------------------------------


def arc_points_tol(r: float, sweep: float, tol: float) -> int:
    """Segments of an arc of radius r and |sweep| radians at sagitta tol (the kernel.sketch rule: at least 2)."""
    step = 2.0 * math.acos(max(-1.0, 1.0 - tol / r)) if r > tol else math.radians(45.0)
    return max(2, math.ceil(abs(sweep) / max(step, 1e-9) - 1e-9))


@dataclass(frozen=True)
class Prim:
    """An exact outline piece from a to b: a segment, or an arc of centre c, radius r and signed sweep (radians,
    positive counter-clockwise). src is the entity id it came from, key its side key."""

    kind: str
    a: tuple[float, float]
    b: tuple[float, float]
    c: tuple[float, float] = (0.0, 0.0)
    r: float = 0.0
    sweep: float = 0.0
    src: str = ""
    key: str = ""

    # -- geometry ------------------------------------------------------------------------------------------------
    @property
    def is_arc(self) -> bool:
        return self.kind == "arc"

    @property
    def closed(self) -> bool:
        """A full circle."""
        return self.kind == "arc" and abs(abs(self.sweep) - TWO_PI) < 1e-12

    def phi0(self) -> float:
        return math.atan2(self.a[1] - self.c[1], self.a[0] - self.c[0])

    def length(self) -> float:
        if self.kind == "line":
            return math.dist(self.a, self.b)
        return self.r * abs(self.sweep)

    def point_at(self, t: float) -> tuple[float, float]:
        """The point at parameter t in [0, 1] (arcs by angle)."""
        if self.kind == "line":
            return (self.a[0] + t * (self.b[0] - self.a[0]), self.a[1] + t * (self.b[1] - self.a[1]))
        if t <= 0.0:
            return self.a
        if t >= 1.0:
            return self.b
        ang = self.phi0() + t * self.sweep
        return (self.c[0] + self.r * math.cos(ang), self.c[1] + self.r * math.sin(ang))

    def tangent_at(self, t: float) -> tuple[float, float]:
        """Unit tangent in the direction of travel at parameter t."""
        if self.kind == "line":
            dx, dy = self.b[0] - self.a[0], self.b[1] - self.a[1]
            n = math.hypot(dx, dy) or 1.0
            return (dx / n, dy / n)
        ang = self.phi0() + t * self.sweep
        s = 1.0 if self.sweep > 0 else -1.0
        return (-s * math.sin(ang), s * math.cos(ang))

    def tangent_start(self) -> tuple[float, float]:
        return self.tangent_at(0.0)

    def tangent_end(self) -> tuple[float, float]:
        return self.tangent_at(1.0)

    def curvature(self) -> float:
        """Signed curvature (positive: turning left)."""
        if self.kind == "line":
            return 0.0
        return (1.0 if self.sweep > 0 else -1.0) / self.r

    def reversed(self) -> Prim:
        return Prim(self.kind, self.b, self.a, self.c, self.r, -self.sweep, self.src, self.key)

    def green(self, o: Sequence[float] = (0.0, 0.0)) -> float:
        """This piece's share of the signed enclosed area (Green's theorem) about the point o: the chord's
        ((a - o) x (b - o)) / 2, plus for arcs the circular segment r^2/2 (sweep - sin sweep)."""
        ax, ay, bx, by = self.a[0] - o[0], self.a[1] - o[1], self.b[0] - o[0], self.b[1] - o[1]
        chord = 0.5 * (ax * by - bx * ay)
        if self.kind == "line":
            return chord
        s = self.sweep
        if abs(s) < 0.1:  # s - sin s cancels for flat arcs: its series, exact to 1e-17 relative here
            s2 = s * s
            excess = s * s2 / 6.0 * (1.0 - s2 / 20.0 * (1.0 - s2 / 42.0 * (1.0 - s2 / 72.0 * (1.0 - s2 / 110.0))))
        else:
            excess = s - math.sin(s)
        return chord + 0.5 * self.r * self.r * excess

    def points(self, tol: float = DEFAULT_TOL_MM) -> np.ndarray:
        """Discretised points from a to b inclusive (arcs at sagitta tol; the end points are exact)."""
        if self.kind == "line":
            return np.array([self.a, self.b], dtype=float)
        n = arc_points_tol(self.r, self.sweep, tol)
        ang = self.phi0() + np.linspace(0.0, self.sweep, n + 1)
        pts = np.column_stack([self.c[0] + self.r * np.cos(ang), self.c[1] + self.r * np.sin(ang)])
        pts[0] = self.a
        pts[-1] = self.b
        return pts

    def bbox(self) -> tuple[float, float, float, float]:
        xs, ys = [self.a[0], self.b[0]], [self.a[1], self.b[1]]
        if self.kind == "arc":
            p0 = self.phi0()
            for k in range(-4, 9):
                ang = k * math.pi / 2
                if self._within(ang, p0):
                    xs.append(self.c[0] + self.r * math.cos(ang))
                    ys.append(self.c[1] + self.r * math.sin(ang))
        return (min(xs), min(ys), max(xs), max(ys))

    def _within(self, ang: float, p0: float | None = None) -> bool:
        """True when angle `ang` lies on the arc's sweep."""
        p0 = self.phi0() if p0 is None else p0
        if self.closed:
            return True
        d = (ang - p0) % TWO_PI if self.sweep > 0 else (p0 - ang) % TWO_PI
        return d <= abs(self.sweep) + 1e-12

    def param_of(self, p: Sequence[float]) -> float:
        """The parameter of the point of this piece nearest to p (clamped to [0, 1])."""
        if self.kind == "line":
            dx, dy = self.b[0] - self.a[0], self.b[1] - self.a[1]
            dd = dx * dx + dy * dy
            t = ((p[0] - self.a[0]) * dx + (p[1] - self.a[1]) * dy) / dd if dd > 0 else 0.0
            return min(1.0, max(0.0, t))
        ang = math.atan2(p[1] - self.c[1], p[0] - self.c[0])
        p0 = self.phi0()
        d = (ang - p0) % TWO_PI if self.sweep > 0 else (p0 - ang) % TWO_PI
        span = abs(self.sweep)
        if d <= span:
            return d / span
        # outside the sweep: the nearer end
        return 1.0 if (d - span) < (TWO_PI - d) else 0.0

    def distance(self, p: Sequence[float]) -> float:
        """Distance from p to this piece."""
        if self.kind == "arc" and self._within(math.atan2(p[1] - self.c[1], p[0] - self.c[0])):
            return abs(math.dist(p, self.c) - self.r)
        q = self.point_at(self.param_of(p))
        return math.dist(p, q)

    def sub(self, t0: float, t1: float) -> Prim:
        """The piece between parameters t0 and t1 (t1 < t0 gives the reversed piece)."""
        a, b = self.point_at(t0), self.point_at(t1)
        if self.kind == "line":
            return Prim("line", a, b, src=self.src, key=self.key)
        return Prim("arc", a, b, self.c, self.r, (t1 - t0) * self.sweep, self.src, self.key)

    def with_ends(self, a: tuple[float, float] | None = None, b: tuple[float, float] | None = None) -> Prim:
        """The same curve with new end points (arcs keep their centre, radius and direction; the sweep follows the
        new ends the short way in the arc's direction, or the whole circle when they coincide)."""
        na = self.a if a is None else (float(a[0]), float(a[1]))
        nb = self.b if b is None else (float(b[0]), float(b[1]))
        if self.kind == "line":
            return Prim("line", na, nb, src=self.src, key=self.key)
        ang0 = math.atan2(na[1] - self.c[1], na[0] - self.c[0])
        ang1 = math.atan2(nb[1] - self.c[1], nb[0] - self.c[0])
        if self.sweep > 0:
            sweep = (ang1 - ang0) % TWO_PI
        else:
            sweep = -((ang0 - ang1) % TWO_PI)
        if abs(sweep) < 1e-12 and abs(self.sweep) > math.pi:
            sweep = TWO_PI if self.sweep > 0 else -TWO_PI
        return Prim("arc", na, nb, self.c, self.r, sweep, self.src, self.key)

    def offset(self, d: float) -> Prim | None:
        """This piece moved d to the right of its direction of travel (arcs change radius); None when an arc
        collapses (radius <= 0)."""
        if self.kind == "line":
            tx, ty = self.tangent_start()
            nx, ny = ty, -tx
            return Prim(
                "line",
                (self.a[0] + d * nx, self.a[1] + d * ny),
                (self.b[0] + d * nx, self.b[1] + d * ny),
                src=self.src,
                key=self.key,
            )
        r = self.r + d if self.sweep > 0 else self.r - d
        if r <= 1e-12:
            return None
        p0 = self.phi0()
        a = (self.c[0] + r * math.cos(p0), self.c[1] + r * math.sin(p0))
        if self.closed:
            b = a
        else:
            p1 = p0 + self.sweep
            b = (self.c[0] + r * math.cos(p1), self.c[1] + r * math.sin(p1))
        return Prim("arc", a, b, self.c, r, self.sweep, self.src, self.key)

    def to_entity(self, eid: str) -> dict[str, Any]:
        """An entity dict for this piece: line, arc (counter-clockwise a0 -> a1) or circle."""
        rec: dict[str, Any]
        if self.kind == "line":
            rec = {"id": eid, "type": "line", "p0": [self.a[0], self.a[1]], "p1": [self.b[0], self.b[1]]}
        elif self.closed:
            rec = {"id": eid, "type": "circle", "c": [self.c[0], self.c[1]], "r": self.r}
        else:
            start = self.a if self.sweep > 0 else self.b
            a0 = math.degrees(math.atan2(start[1] - self.c[1], start[0] - self.c[0]))
            a1 = a0 + math.degrees(abs(self.sweep))
            rec = {"id": eid, "type": "arc", "c": [self.c[0], self.c[1]], "r": self.r, "a0_deg": a0, "a1_deg": a1}
        if self.key and self.key != eid:
            rec["key"] = self.key
        return rec


def entity_prims(ent: Mapping[str, Any]) -> list[Prim]:
    """The exact pieces of a profile entity (splines as the polyline through their fit points, as kernel.sketch
    profiles read them); [] for points and construction geometry."""
    if ent.get("construction"):
        return []
    t = ent.get("type")
    eid = str(ent.get("id", ""))
    key = entity_key(ent)
    if t == "line":
        return [Prim("line", _t2(ent["p0"]), _t2(ent["p1"]), src=eid, key=key)]
    if t == "arc":
        c, r = _t2(ent["c"]), float(ent["r"])
        a0 = float(ent["a0_deg"])
        sweep_deg = (float(ent["a1_deg"]) - a0) % 360.0
        if sweep_deg == 0.0:
            sweep_deg = 360.0
        a0r, a1r = math.radians(a0), math.radians(a0 + sweep_deg)
        a = (c[0] + r * math.cos(a0r), c[1] + r * math.sin(a0r))
        b = a if sweep_deg == 360.0 else (c[0] + r * math.cos(a1r), c[1] + r * math.sin(a1r))
        return [Prim("arc", a, b, c, r, math.radians(sweep_deg), eid, key)]
    if t == "circle":
        c, r = _t2(ent["c"]), float(ent["r"])
        a = (c[0] + r, c[1])
        return [Prim("arc", a, a, c, r, TWO_PI, eid, key)]
    if t in ("polyline", "spline"):
        pts = [_t2(p) for p in ent.get("pts", ())]
        closed = bool(ent.get("closed", False))
        if closed and len(pts) > 2 and math.dist(pts[0], pts[-1]) <= 1e-12:
            pts = pts[:-1]
        if closed and len(pts) > 2:
            pts = [*pts, pts[0]]
        return [Prim("line", p, q, src=eid, key=key) for p, q in itertools.pairwise(pts) if math.dist(p, q) > 0]
    return []


def _t2(v: Sequence[Any]) -> tuple[float, float]:
    return (float(v[0]) + 0.0, float(v[1]) + 0.0)


def prims_to_entities(loops: Sequence[Sequence[Prim]], *, start: int = 0) -> list[dict[str, Any]]:
    """Entity dicts (ids e<start>, e<start+1>, ...) for the pieces of several loops; consecutive collinear lines of
    one source are kept separate (each piece is one entity)."""
    out: list[dict[str, Any]] = []
    k = start
    for loop in loops:
        for prim in loop:
            out.append(prim.to_entity(f"e{k}"))
            k += 1
    return out


def transform_entities(
    entities: Sequence[Mapping[str, Any]],
    *,
    angle_deg: float = 0.0,
    offset: Sequence[float] = (0.0, 0.0),
    scale: float = 1.0,
) -> list[dict[str, Any]]:
    """Entities rotated by angle_deg about the origin, scaled, then moved by offset (scale > 0)."""
    ca, sa = math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg))
    ox, oy = float(offset[0]), float(offset[1])

    def tp(p: Sequence[float]) -> list[float]:
        x, y = float(p[0]) * scale, float(p[1]) * scale
        return [ca * x - sa * y + ox + 0.0, sa * x + ca * y + oy + 0.0]

    out = []
    for ent in entities:
        rec = dict(ent)
        t = ent.get("type")
        if t == "line":
            rec["p0"], rec["p1"] = tp(ent["p0"]), tp(ent["p1"])
        elif t in ("arc", "circle"):
            rec["c"], rec["r"] = tp(ent["c"]), float(ent["r"]) * scale
            if t == "arc":
                rec["a0_deg"] = float(ent["a0_deg"]) + angle_deg
                rec["a1_deg"] = float(ent["a1_deg"]) + angle_deg
        elif t == "point":
            rec["p"] = tp(ent["p"])
        elif t in ("polyline", "spline"):
            rec["pts"] = [tp(p) for p in ent["pts"]]
        out.append(rec)
    return out


# --- intersections ------------------------------------------------------------------------------------------------


def _line_line(p: Prim, q: Prim) -> list[tuple[float, float]]:
    d1 = (p.b[0] - p.a[0], p.b[1] - p.a[1])
    d2 = (q.b[0] - q.a[0], q.b[1] - q.a[1])
    den = d1[0] * d2[1] - d1[1] * d2[0]
    n1, n2 = math.hypot(*d1), math.hypot(*d2)
    if abs(den) <= 1e-14 * n1 * n2:
        return []
    wx, wy = q.a[0] - p.a[0], q.a[1] - p.a[1]
    t = (wx * d2[1] - wy * d2[0]) / den
    return [(p.a[0] + t * d1[0], p.a[1] + t * d1[1])]


def _line_circle(p: Prim, c: tuple[float, float], r: float) -> list[tuple[float, float]]:
    dx, dy = p.b[0] - p.a[0], p.b[1] - p.a[1]
    n = math.hypot(dx, dy)
    ux, uy = dx / n, dy / n
    fx, fy = p.a[0] - c[0], p.a[1] - c[1]
    t0 = -(fx * ux + fy * uy)  # foot of the perpendicular from c
    hx, hy = fx + t0 * ux, fy + t0 * uy
    h2 = hx * hx + hy * hy
    disc = r * r - h2
    if disc < -1e-12 * r * r:
        return []
    if disc <= 1e-12 * r * r:
        return [(p.a[0] + t0 * ux, p.a[1] + t0 * uy)]
    s = math.sqrt(disc)
    return [(p.a[0] + (t0 - s) * ux, p.a[1] + (t0 - s) * uy), (p.a[0] + (t0 + s) * ux, p.a[1] + (t0 + s) * uy)]


def _circle_circle(c1: tuple[float, float], r1: float, c2: tuple[float, float], r2: float) -> list[tuple[float, float]]:
    dx, dy = c2[0] - c1[0], c2[1] - c1[1]
    d = math.hypot(dx, dy)
    if d <= 1e-14 or d > r1 + r2 + 1e-12 * (r1 + r2) or d < abs(r1 - r2) - 1e-12 * (r1 + r2):
        return []
    a = (d * d + r1 * r1 - r2 * r2) / (2 * d)
    h2 = r1 * r1 - a * a
    mx, my = c1[0] + a * dx / d, c1[1] + a * dy / d
    if h2 <= 1e-12 * r1 * r1:
        return [(mx, my)]
    h = math.sqrt(h2)
    return [(mx - h * dy / d, my + h * dx / d), (mx + h * dy / d, my - h * dx / d)]


def intersect(p: Prim, q: Prim, *, extend: bool = False, tol: float = 1e-9) -> list[tuple[float, float]]:
    """Intersection points of two pieces (of their full lines and circles when extend=True), within tol of both."""
    if p.kind == "line" and q.kind == "line":
        cands = _line_line(p, q)
    elif p.kind == "line":
        cands = _line_circle(p, q.c, q.r)
    elif q.kind == "line":
        cands = _line_circle(q, p.c, p.r)
    else:
        cands = _circle_circle(p.c, p.r, q.c, q.r)
    if extend:
        return cands
    return [x for x in cands if p.distance(x) <= tol and q.distance(x) <= tol]


# --- ops helpers --------------------------------------------------------------------------------------------------

ANNOTATION_LAYERS = ("DIM", "HATCH", "TEXT")


def plane_frame_of(ctx: Any, plane: str) -> tuple[tuple[float, float, float], ...]:
    """(origin, x_dir, normal) of a PlaneSpec value on an op without a model parameter (xy, plane:z=5,
    "<model>::plane(<face>)")."""
    from cad_for_ai.kernel.sections import plane_frame

    sel = ctx.entities(plane)
    return plane_frame(None, sel)


def model_entities(model: Any) -> tuple[list[dict[str, Any]], tuple[Any, Any, Any]]:
    """(profile entities, plane) of a SketchIn / FlatIn model: a sketch's entities and plane; a flat's CUT layer
    (else its other layers except annotations and hidden lines, renumbered e0, e1, ...) on the XY plane."""
    xy = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    if model.kind == "sketch":
        return [dict(e) for e in model.entities], tuple(model.plane)  # type: ignore[return-value]
    if model.kind != "flat":
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"a sketch or flat model is needed, not {model.kind}",
            "make a sketch with sketch.* or a drawing with draw.*, or section a solid with sketch.from_section",
        )
    layers = model.layers
    if "CUT" in layers:
        return [dict(e) for e in layers["CUT"]], xy
    out: list[dict[str, Any]] = []
    for name in _profile_layers(model):
        for e in layers[name]:
            rec = dict(e)
            rec["id"] = f"e{len(out)}"
            out.append(rec)
    return out, xy


def _profile_layers(flat: Any) -> list[str]:
    if "CUT" in flat.layers:
        return ["CUT"]
    return [n for n in sorted(flat.layers) if n not in ANNOTATION_LAYERS and not n.startswith("HIDDEN_")]


def entity_names(model: Any) -> dict[str, str]:
    """Id in model_entities(model) -> what selects the entity on the model: "e3", in a flat "CUT/e3"."""
    ids = [str(e["id"]) for e in model_entities(model)[0]]
    if model.kind == "sketch":
        return dict(zip(ids, ids))
    return dict(zip(ids, (f"{name}/{e['id']}" for name in _profile_layers(model) for e in model.layers[name])))


def _b3d_edge_entity(edge: Any, tol: float) -> dict[str, Any] | None:
    """An entity body for one planar build123d edge (z ignored): line, arc, circle, or a spline through points
    sampled at sagitta tol."""
    from build123d import GeomType

    p0, p1 = edge.position_at(0), edge.position_at(1)
    if edge.geom_type == GeomType.LINE:
        return {"type": "line", "p0": [p0.X + 0.0, p0.Y + 0.0], "p1": [p1.X + 0.0, p1.Y + 0.0]}
    if edge.geom_type == GeomType.CIRCLE:
        c, r = edge.arc_center, float(edge.radius)
        if edge.is_closed:
            return {"type": "circle", "c": [c.X + 0.0, c.Y + 0.0], "r": r}
        pm = edge.position_at(0.5)
        a_s = math.degrees(math.atan2(p0.Y - c.Y, p0.X - c.X))
        a_e = math.degrees(math.atan2(p1.Y - c.Y, p1.X - c.X))
        a_m = math.degrees(math.atan2(pm.Y - c.Y, pm.X - c.X))
        span = (a_e - a_s) % 360.0
        a0, a1 = (a_s, a_s + span) if (a_m - a_s) % 360.0 <= span else (a_e, a_e + 360.0 - span)
        return {"type": "arc", "c": [c.X + 0.0, c.Y + 0.0], "r": r, "a0_deg": a0, "a1_deg": a1}
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection

    ad = BRepAdaptor_Curve(edge.wrapped)
    u0, u1 = float(ad.FirstParameter()), float(ad.LastParameter())
    disc = GCPnts_QuasiUniformDeflection(ad, tol, u0, u1)
    params = [disc.Parameter(i) for i in range(1, disc.NbPoints() + 1)] if disc.IsDone() else [u0, u1]
    pts = [[float(ad.Value(t).X()) + 0.0, float(ad.Value(t).Y()) + 0.0] for t in params]
    if edge.is_closed and len(pts) > 2:
        return {"type": "spline", "pts": pts[:-1], "closed": True}
    if len(pts) < 2:
        return None
    return {"type": "spline", "pts": pts, "closed": False}


def text_outlines(
    text: str, size_mm: float, font: str, font_path: str | None, stroke_mm: float, tol: float
) -> tuple[list[dict[str, Any]], float, int, tuple[float, float, float, float]]:
    """(entities, exact face area, loops, (xmin, ymin, xmax, ymax)) of text outlines from build123d: a single-line
    font is stroked stroke_mm wide (offset outlines); an outline font file gives its glyph contours."""
    from build123d import Compound

    missing = missing_glyphs(text, font, font_path)
    if missing:
        import unicodedata

        shown = ", ".join(f"U+{ord(ch):04X} {unicodedata.name(ch, '')}".strip() for ch in missing[:4])
        raise CadError(
            "E_PARAM_RANGE",
            f"text: {len(missing)} character(s) not in the font: {shown}",
            "use characters the font has (the default font has Latin-1) or pass a .ttf/.otf font that has them",
            param="text",
        )
    if font_path is not None:
        comp = Compound.make_text(text, size_mm, font="", font_path=font_path)
    else:
        comp = Compound.make_text(text, size_mm, font=font, single_line_width=stroke_mm)
    faces = comp.faces()
    if not faces:
        raise CadError("E_GEOM_EMPTY", f"the text {text!r} gave no outlines", "use visible characters", param="text")
    ents: list[dict[str, Any]] = []
    loops = 0
    for face in faces:
        for wire in face.wires():
            loops += 1
            for edge in wire.edges():
                body = _b3d_edge_entity(edge, tol)
                if body is not None:
                    ents.append({"id": f"e{len(ents)}", **body})
    bb = comp.bounding_box()
    box = (float(bb.min.X), float(bb.min.Y), float(bb.max.X), float(bb.max.Y))
    return weld_ends(ents, WELD_MM), float(sum(f.area for f in faces)), loops, box


WELD_MM = 1e-4  # glyph edges of a font meet within OCCT's edge tolerance (1e-6 mm and more), not within JOIN_MM


def weld_ends(ents: list[dict[str, Any]], tol: float) -> list[dict[str, Any]]:
    """Entities whose end points closer than tol become one point: line and polyline/spline ends move onto an arc's
    end there (an arc's ends follow from its centre and angles), else onto the first end found; a line or arc whose
    two ends weld together (a piece shorter than tol) is dropped. Glyph outlines come from separate B-rep edges whose
    ends can miss each other by more than JOIN_MM, and fonts have such tiny edges, which would leave contours open."""
    ends: list[tuple[int, str, tuple[float, float]]] = []
    for k, e in enumerate(ents):
        t = e.get("type")
        if t == "line":
            ends += [(k, "p0", tuple(e["p0"])), (k, "p1", tuple(e["p1"]))]  # type: ignore[list-item]
        elif t in ("polyline", "spline") and not e.get("closed"):
            ends += [(k, "first", tuple(e["pts"][0])), (k, "last", tuple(e["pts"][-1]))]  # type: ignore[list-item]
        elif t == "arc":
            pts = named_points(e)
            ends += [(k, "arc", pts["p0"]), (k, "arc", pts["p1"])]
    if not ends:
        return ents
    pts = np.array([p for _k, _w, p in ends], dtype=float)
    order = np.argsort(pts[:, 0], kind="stable")
    target: dict[int, tuple[float, float]] = {}
    for oi, i in enumerate(order):
        if int(i) in target:
            continue
        group = [int(i)]
        for j in order[oi + 1 :]:
            if pts[j, 0] - pts[i, 0] > tol:
                break
            if int(j) not in target and math.dist(pts[i], pts[j]) <= tol:
                group.append(int(j))
        anchor = next((g for g in group if ends[g][1] == "arc"), group[0])
        for g in group:
            target[g] = ends[anchor][2]
    out = [dict(e) for e in ents]
    group_of: dict[int, list[tuple[float, float]]] = {}
    for g, (k, _where, _p) in enumerate(ends):
        group_of.setdefault(k, []).append(target[g])
    tiny = {k for k, ts in group_of.items() if len(ts) == 2 and ts[0] == ts[1] and out[k].get("type") != "spline"}
    for g, (k, where, p) in enumerate(ends):
        q = [float(target[g][0]), float(target[g][1])]
        if where == "arc" or q == list(p):
            continue
        if where in ("p0", "p1"):
            out[k][where] = q
        else:
            pts_k = [list(v) for v in out[k]["pts"]]
            pts_k[0 if where == "first" else -1] = q
            out[k]["pts"] = pts_k
    kept = [e for k, e in enumerate(out) if k not in tiny]  # a piece shorter than tol between welded ends
    return [e for e in kept if e.get("type") != "line" or math.dist(e["p0"], e["p1"]) > 1e-12]


def missing_glyphs(text: str, font: str, font_path: str | None) -> list[str]:
    """The characters of `text` (whitespace aside) that the font build123d resolves has no glyph for, by FreeType
    through OCCT (Font_FTFont.HasSymbol). Without this check OCCT draws them from whatever system font has them, or
    as the font's missing-glyph box, so results would depend on the machine. [] when the font cannot be read here."""
    from build123d import Compound

    try:
        from OCP.Font import Font_FTFont, Font_FTFontParams
        from OCP.TCollection import TCollection_AsciiString

        _name, path, _system = Compound.resolve_font(font, font_path)
        face = Font_FTFont()
        if not face.Init(TCollection_AsciiString(path), Font_FTFontParams(), 0):
            return []
        return sorted({ch for ch in text if not ch.isspace() and not face.HasSymbol(ch)})
    except Exception:  # noqa: BLE001 - an unreadable font or an older build123d: make_text reports it
        return []


def resolve_file(ctx: Any, value: str) -> Any:
    """The path of a file parameter: the workspace's rule (relative to the root, else the current directory;
    confined inside core.workspace.confined), or the value itself for a Ctx without a workspace."""
    from pathlib import Path

    try:
        ws = ctx.workspace
    except NotImplementedError:
        return Path(value)
    return ws.file_path(value)


def save_derived(ctx: Any, model_param: Any, produced: Any, suffix: str) -> Any:
    """Save the out model of an op that makes a drawing or sketch from a solid under "<input name>-<suffix>"
    (blockb -> blockb-views, fixture:box -> box-section; save_as when given), so the input's name keeps meaning
    the solid: the core's default (section 4.11) would save it as a new version of the input's name because the op
    has a `model` parameter. Returns the model for Result.models (the core keeps the saved version)."""
    from cad_for_ai.core.ctx import default_name

    if getattr(ctx, "save_as", None):
        return produced  # the core saves it under save_as
    ctx.save(produced, "out", name=default_name(ctx.op, ctx.feature, None, model_param, suffix))
    return produced


FIXED = {"status": "well", "dof": 0, "residual_mm": 0.0, "free": [], "redundant": []}


def fixed_sketch(ctx: Any, plane: str, entities: list[dict[str, Any]], *, param: str, **meta: Any) -> Any:
    """A sketch whose entities are fixed by an op's parameters (solve status well, dof 0); entity problems (such as
    a non-finite coordinate) are E_PARAM_TYPE naming `param`, the op parameter the entities came from."""
    from cad_for_ai.kernel.sketch import SketchModel

    return SketchModel(
        plane=plane_frame_of(ctx, plane),  # type: ignore[arg-type]
        entities=normalise_entities(entities, param=param),
        solve=FIXED,
        meta=meta,
    )


def sketch_findings(summary: Any, plane_point: Any) -> list[Any]:
    """Crossings (also touches and overlaps), open chain ends (size = gap to the next end) and branch points of a
    sketch's outline, at model positions."""
    from cad_for_ai.core.result import Finding

    found = [
        Finding(
            "SKETCH_SELF_INTERSECTION",
            "warn",
            at=tuple(float(v) for v in plane_point(x)),  # type: ignore[arg-type]
            hint=summary.graph.crossing_hint,
        )
        for x in summary.graph.crossings
    ]
    ends = summary.graph.open_ends
    for p in ends:
        gaps = [((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2) ** 0.5 for q in ends if q != p]
        at = tuple(float(v) for v in plane_point(p))
        found.append(
            Finding(
                "SKETCH_OPEN_END",
                "warn",
                at=at,  # type: ignore[arg-type]
                size=min(gaps) if gaps else None,
                hint="join this end to the next entity, or mark the chain construction",
            )
        )
    for p in summary.graph.branch_points:
        at = tuple(float(v) for v in plane_point(p))
        found.append(
            Finding(
                "SKETCH_BRANCH",
                "warn",
                at=at,  # type: ignore[arg-type]
                hint="3+ entities meet here: split the outline or mark helpers construction",
            )
        )
    return found


# --- shapes and fixtures ------------------------------------------------------------------------------------------


def rect_entities(w: float, h: float, cx: float = 0.0, cy: float = 0.0, r: float = 0.0) -> list[dict[str, Any]]:
    """A w x h rectangle centred at (cx, cy) with corner radius r (<= min(w, h) / 2): lines e0..e3 keyed n e s w
    (zero-length sides omitted), corner arcs e4..e7 keyed ne nw se sw. A radius of at most JOIN_MM gives sharp
    corners (an arc whose ends are one vertex is no outline piece)."""
    if r <= JOIN_MM:
        r = 0.0
    hw, hh = w / 2.0, h / 2.0
    x0, x1, y0, y1 = cx - hw, cx + hw, cy - hh, cy + hh
    ents: list[dict[str, Any]] = []
    sides = [
        ("e0", "n", (x1 - r, y1), (x0 + r, y1)),
        ("e1", "e", (x1, y0 + r), (x1, y1 - r)),
        ("e2", "s", (x0 + r, y0), (x1 - r, y0)),
        ("e3", "w", (x0, y1 - r), (x0, y0 + r)),
    ]
    for eid, key, p0, p1 in sides:
        if math.dist(p0, p1) > 1e-12:
            ents.append({"id": eid, "type": "line", "p0": list(p0), "p1": list(p1), "key": key})
    if r > 0:
        corners = [
            ("e4", "ne", (x1 - r, y1 - r), 0.0),
            ("e5", "nw", (x0 + r, y1 - r), 90.0),
            ("e6", "se", (x1 - r, y0 + r), 270.0),
            ("e7", "sw", (x0 + r, y0 + r), 180.0),
        ]
        for eid, key, c, a0 in corners:
            ents.append({"id": eid, "type": "arc", "c": list(c), "r": r, "a0_deg": a0, "a1_deg": a0 + 90.0, "key": key})
    return ents


def slot_entities(
    length: float, width: float, cx: float = 0.0, cy: float = 0.0, angle_deg: float = 0.0
) -> list[dict[str, Any]]:
    """A slot of overall length `length` and width `width` along angle_deg: lines e0 (s0), e2 (s1) and end arcs
    e1 (a0), e3 (a1); the lines are omitted when length == width."""
    r = width / 2.0
    half = max(0.0, (length - width) / 2.0)
    ang = math.radians(angle_deg)
    ca, sa = math.cos(ang), math.sin(ang)

    def at(u: float, v: float) -> list[float]:
        return [cx + ca * u - sa * v, cy + sa * u + ca * v]

    ents: list[dict[str, Any]] = []
    if half > 0:
        ents.append({"id": "e0", "type": "line", "p0": at(-half, -r), "p1": at(half, -r), "key": "s0"})
    ents.append(
        {
            "id": "e1",
            "type": "arc",
            "c": at(half, 0.0),
            "r": r,
            "a0_deg": angle_deg - 90.0,
            "a1_deg": angle_deg + 90.0,
            "key": "a0",
        }
    )
    if half > 0:
        ents.append({"id": "e2", "type": "line", "p0": at(half, r), "p1": at(-half, r), "key": "s1"})
    ents.append(
        {
            "id": "e3",
            "type": "arc",
            "c": at(-half, 0.0),
            "r": r,
            "a0_deg": angle_deg + 90.0,
            "a1_deg": angle_deg + 270.0,
            "key": "a1",
        }
    )
    return ents


def _register_fixtures() -> None:
    from cad_for_ai.kernel.fixtures import fixture

    @fixture("sketch_rect", kernels=("sketch",))
    def sketch_rect(kernel: str, w_mm: float = 40, h_mm: float = 20, r_mm: float = 0) -> tuple[Any, dict[str, float]]:
        """A w x h rectangle sketch (sketch.rect, keys n e s w) centred on the origin: A = w h - (4 - pi) r^2,
        P = 2 (w + h) - 8 r + 2 pi r."""
        from cad_for_ai.kernel.sketch import SketchModel

        w, h, r = float(w_mm), float(h_mm), float(r_mm)
        sk = SketchModel(entities=rect_entities(w, h, r=r), solve=FIXED)
        return sk, {"area_mm2": w * h - (4 - math.pi) * r * r, "perimeter_mm": 2 * (w + h) - 8 * r + 2 * math.pi * r}

    @fixture("sketch_circle", kernels=("sketch",))
    def sketch_circle(kernel: str, r_mm: float = 5, x_mm: float = 0, y_mm: float = 0) -> tuple[Any, dict[str, float]]:
        """A circle sketch of radius r centred at (x, y): A = pi r^2, P = 2 pi r."""
        from cad_for_ai.kernel.sketch import SketchModel

        r = float(r_mm)
        ent = {"id": "e0", "type": "circle", "c": [float(x_mm), float(y_mm)], "r": r, "key": "c"}
        return SketchModel(entities=[ent], solve=FIXED), {"area_mm2": math.pi * r * r, "perimeter_mm": 2 * math.pi * r}

    @fixture("sketch_plate", kernels=("sketch",))
    def sketch_plate(kernel: str, w_mm: float = 60, h_mm: float = 40, d_mm: float = 10) -> tuple[Any, dict[str, float]]:
        """A w x h rectangle with a hole of diameter d centred at (w / 4, 0): A = w h - pi d^2 / 4, 2 loops."""
        from cad_for_ai.kernel.sketch import SketchModel

        w, h, d = float(w_mm), float(h_mm), float(d_mm)
        hole = {"id": "e8", "type": "circle", "c": [w / 4, 0.0], "r": d / 2, "key": "hole"}
        sk = SketchModel(entities=[*rect_entities(w, h), hole], solve=FIXED)
        return sk, {"area_mm2": w * h - math.pi * d * d / 4, "perimeter_mm": 2 * (w + h) + math.pi * d}

    @fixture("flat_square", kernels=("flat",))
    def flat_square(kernel: str, a_mm: float = 50) -> tuple[Any, dict[str, float]]:
        """A flat drawing with an a x a square (lines) on layer CUT, corner at the origin: A = a^2."""
        from cad_for_ai.kernel.flat import FlatModel

        a = float(a_mm)
        pts = [(0.0, 0.0), (a, 0.0), (a, a), (0.0, a)]
        cut = [{"id": f"e{k}", "type": "line", "p0": list(pts[k]), "p1": list(pts[(k + 1) % 4])} for k in range(4)]
        return FlatModel(layers={"CUT": cut}), {"area_mm2": a * a, "perimeter_mm": 4 * a}


_register_fixtures()


def model_layers(model: Any) -> dict[str, list[dict[str, Any]]]:
    """The layers of a flat model, or a sketch's profile entities as layer CUT (FlatIn values)."""
    if model.kind == "flat":
        return {name: [dict(e) for e in ents] for name, ents in model.layers.items()}
    ents, _plane = model_entities(model)
    return {"CUT": [e for e in ents if e.get("type") != "point"]}


def note_drawing(
    out: Any, model: Any, pairs: Iterable[tuple[str, str]] | None = None, placed: np.ndarray | None = None
) -> None:
    """Tell kernel.trace which entities of `model` (a FlatIn value) the drawing `out` has: `pairs` of names there and
    here, else everything in model_layers(model). placed: 4x4 matrix when the drawing was moved or scaled."""
    from cad_for_ai.kernel.select import entity_ids
    from cad_for_ai.kernel.trace import note_entities

    if pairs is None:
        pairs = ((name, name if "/" in name else f"CUT/{name}") for name in entity_ids(model))
    move = np.eye(4) if placed is None else placed
    if model.kind == "sketch":  # the drawing has the coordinates of the sketch on its plane
        o, x, n = (np.asarray(v, dtype=float) for v in model.plane)
        on_plane = np.eye(4)
        on_plane[:3, :3] = [x, np.cross(n, x), n]
        on_plane[:3, 3] = -on_plane[:3, :3] @ o
        move = move @ on_plane
    note_entities(out, (model, pairs), move=None if np.array_equal(move, np.eye(4)) else move)
