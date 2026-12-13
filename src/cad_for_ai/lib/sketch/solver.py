"""The constraint solver of sketch.create (section 8.3).

Unknowns are point coordinates (lines, points, polyline and spline points), centres and radii (arcs, circles) and
arc angles (radians). Each constraint adds residual rows in mm (angles are scaled by the sketch's size); the rows are
solved with scipy.optimize.least_squares (trf, xtol 1e-12) from the given coordinates, with an exact Jacobian
(forward-mode dual numbers). Then dof = unknowns - rank(J) (SVD, tolerance 1e-9 x the largest singular value),
redundant constraints come from QR with column pivoting on J^T, and a residual above 1e-6 mm after solving is a
conflict whose minimal set (greedy removal) is raised as E_SKETCH_CONFLICT.

Constraints: {"id": "c0", "type": T, "refs": [...], "value_mm" | "value_deg": number or the name of a dims entry,
"at_mm": [x, y] (fix), "axis": "x" | "y" (distance)}. A ref is an entity "e3" or a named point "e3.p0" (line p0 p1;
arc p0 p1 c; circle c; point p; polyline p<i>); where a point is expected an arc or circle stands for its centre and
a point entity for its point.

| type | refs | rows |
|---|---|---|
| coincident | pt, pt (or pt, line/circle: on) | 2 |
| horizontal / vertical | line, or pt, pt | 1 |
| parallel / perpendicular | line, line | 1 |
| tangent | line, circle; circle, circle (external or internal as drawn); at the end a coincident joins | 1 |
| equal | line, line (lengths); circle, circle (radii) | 1 |
| concentric | circle (or pt), circle (or pt) | 2 |
| symmetric | pt, pt, line (mirror line) | 2 |
| midpoint | pt, line | 2 |
| fix | pt (at_mm, default as drawn), or an entity (all its unknowns as drawn) | 2+ |
| distance | pt, pt (axis x/y: signed b - a); pt, line; line, line (parallel lines) | 1 |
| angle | line, line (unsigned, 0..180); line (from +x) | 1 |
| radius / diameter | circle | 1 |
| length | line, arc or polyline | 1 |
| on | pt, line (infinite); pt, circle; pt, pt | 1-2 |
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.sketch import dof as dofmod
from cad_for_ai.lib.sketch.entities import point_names

__all__ = ["CONSTRAINT_TYPES", "RESIDUAL_MM", "Solution", "normalise_constraints", "solve"]

CONSTRAINT_TYPES = (
    "coincident",
    "horizontal",
    "vertical",
    "parallel",
    "perpendicular",
    "tangent",
    "equal",
    "concentric",
    "symmetric",
    "midpoint",
    "fix",
    "distance",
    "angle",
    "radius",
    "diameter",
    "length",
    "on",
)
RESIDUAL_MM = 1e-6
_ANGLE_TYPES = ("angle",)
_LENGTH_TYPES = ("distance", "radius", "diameter", "length")
_FREE_TOL = 1e-6


# --- dual numbers (exact Jacobians) -------------------------------------------------------------------------------


class D:
    """A value with its gradient {unknown index: derivative}."""

    __slots__ = ("g", "v")

    def __init__(self, v: float, g: dict[int, float] | None = None) -> None:
        self.v = float(v)
        self.g = g if g is not None else {}

    def _lin(self, other: Any, ka: float, kb: float, v: float) -> D:
        o = _c(other)
        g = {k: ka * x for k, x in self.g.items()}
        for k, x in o.g.items():
            g[k] = g.get(k, 0.0) + kb * x
        return D(v, g)

    def __add__(self, other: Any) -> D:
        return self._lin(other, 1.0, 1.0, self.v + _c(other).v)

    __radd__ = __add__

    def __sub__(self, other: Any) -> D:
        return self._lin(other, 1.0, -1.0, self.v - _c(other).v)

    def __rsub__(self, other: Any) -> D:
        return _c(other) - self

    def __neg__(self) -> D:
        return D(-self.v, {k: -x for k, x in self.g.items()})

    def __mul__(self, other: Any) -> D:
        o = _c(other)
        return self._lin(o, o.v, self.v, self.v * o.v)

    __rmul__ = __mul__

    def __truediv__(self, other: Any) -> D:
        o = _c(other)
        inv = 1.0 / o.v
        return self._lin(o, inv, -self.v * inv * inv, self.v * inv)

    def __rtruediv__(self, other: Any) -> D:
        return _c(other) / self

    def scale(self, k: float) -> D:
        return D(self.v * k, {i: x * k for i, x in self.g.items()})


def _c(x: Any) -> D:
    return x if isinstance(x, D) else D(float(x))


def _sqrt(x: D) -> D:
    v = math.sqrt(max(x.v, 0.0))
    k = 0.5 / v if v > 1e-300 else 0.0
    return D(v, {i: k * g for i, g in x.g.items()})


def _sin(x: D) -> D:
    c = math.cos(x.v)
    return D(math.sin(x.v), {i: c * g for i, g in x.g.items()})


def _cos(x: D) -> D:
    s = -math.sin(x.v)
    return D(math.cos(x.v), {i: s * g for i, g in x.g.items()})


def _atan2(y: D, x: D) -> D:
    den = x.v * x.v + y.v * y.v
    if den <= 1e-300:
        return D(math.atan2(y.v, x.v))
    out = x.scale(-y.v / den)
    return out._lin(y, 1.0, x.v / den, math.atan2(y.v, x.v))


def _abs(x: D) -> D:
    return x if x.v >= 0 else -x


Pt = tuple[D, D]


def _sub(a: Pt, b: Pt) -> Pt:
    return (a[0] - b[0], a[1] - b[1])


def _cross(a: Pt, b: Pt) -> D:
    return a[0] * b[1] - a[1] * b[0]


def _dot(a: Pt, b: Pt) -> D:
    return a[0] * b[0] + a[1] * b[1]


def _norm(a: Pt) -> D:
    return _sqrt(a[0] * a[0] + a[1] * a[1])


# --- layout -------------------------------------------------------------------------------------------------------


@dataclass
class _Layout:
    ents: dict[str, dict[str, Any]]
    start: dict[str, int]
    n: int
    x0: np.ndarray
    size: float


def _layout(entities: Sequence[Mapping[str, Any]]) -> _Layout:
    ents: dict[str, dict[str, Any]] = {}
    start: dict[str, int] = {}
    x0: list[float] = []
    pts: list[tuple[float, float]] = []
    for ent in entities:
        eid, t = str(ent["id"]), ent["type"]
        ents[eid] = dict(ent)
        start[eid] = len(x0)
        if t == "line":
            x0 += [*ent["p0"], *ent["p1"]]
            pts += [tuple(ent["p0"]), tuple(ent["p1"])]
        elif t == "arc":
            a0 = float(ent["a0_deg"])
            sweep = (float(ent["a1_deg"]) - a0) % 360.0 or 360.0
            x0 += [*ent["c"], float(ent["r"]), math.radians(a0), math.radians(a0 + sweep)]
            c, r = ent["c"], float(ent["r"])
            pts += [(c[0] - r, c[1] - r), (c[0] + r, c[1] + r)]
        elif t == "circle":
            x0 += [*ent["c"], float(ent["r"])]
            c, r = ent["c"], float(ent["r"])
            pts += [(c[0] - r, c[1] - r), (c[0] + r, c[1] + r)]
        elif t == "point":
            x0 += list(ent["p"])
            pts.append(tuple(ent["p"]))
        else:  # polyline, spline
            for p in ent["pts"]:
                x0 += list(p)
                pts.append(tuple(p))
    size = 1.0
    if pts:
        arr = np.asarray(pts, dtype=float)
        size = max(1.0, float(np.linalg.norm(arr.max(axis=0) - arr.min(axis=0))))
    return _Layout(ents=ents, start=start, n=len(x0), x0=np.asarray(x0, dtype=float), size=size)


class _Vars:
    """Accessors of entity geometry as dual numbers over one unknown vector."""

    def __init__(self, lay: _Layout, x: np.ndarray) -> None:
        self.lay = lay
        self.v = [D(float(x[i]), {i: 1.0}) for i in range(len(x))]

    def at(self, eid: str, k: int) -> D:
        return self.v[self.lay.start[eid] + k]

    def point(self, eid: str, name: str | None) -> Pt:
        t = self.lay.ents[eid]["type"]
        if name is None:
            if t in ("arc", "circle"):
                name = "c"
            elif t == "point":
                name = "p"
            else:
                raise ValueError(eid)
        if t == "line":
            k = 0 if name == "p0" else 2
            return (self.at(eid, k), self.at(eid, k + 1))
        if t in ("arc", "circle"):
            if name == "c":
                return (self.at(eid, 0), self.at(eid, 1))
            r, ang = self.at(eid, 2), self.at(eid, 3 if name == "p0" else 4)
            return (self.at(eid, 0) + r * _cos(ang), self.at(eid, 1) + r * _sin(ang))
        if t == "point":
            return (self.at(eid, 0), self.at(eid, 1))
        i = int(name[1:])
        return (self.at(eid, 2 * i), self.at(eid, 2 * i + 1))

    def line(self, eid: str) -> tuple[Pt, Pt]:
        return self.point(eid, "p0"), self.point(eid, "p1")

    def radius(self, eid: str) -> D:
        return self.at(eid, 2)

    def unknowns(self, eid: str) -> list[D]:
        lay = self.lay
        end = lay.n
        for s in lay.start.values():
            if s > lay.start[eid]:
                end = min(end, s)
        return self.v[lay.start[eid] : end]


# --- constraints --------------------------------------------------------------------------------------------------


@dataclass
class _Con:
    id: str
    type: str
    refs: list[tuple[str, str | None]]
    value: float | None
    record: dict[str, Any]
    at: tuple[str, str] | None = None  # tangent at a joined end: (end point name on refs[0], on refs[1])


def _kind(lay_ents: Mapping[str, Mapping[str, Any]], ref: tuple[str, str | None]) -> str:
    """pt | line | circle | curve (polyline/spline entity)."""
    eid, name = ref
    t = lay_ents[eid]["type"]
    if name is not None or t == "point":
        return "pt"
    if t == "line":
        return "line"
    if t in ("arc", "circle"):
        return "circle"
    return "curve"


_SIGNATURES: dict[str, list[tuple[str, ...]]] = {
    "coincident": [("pt", "pt"), ("pt", "line"), ("line", "pt"), ("pt", "circle"), ("circle", "pt")],
    "horizontal": [("line",), ("pt", "pt")],
    "vertical": [("line",), ("pt", "pt")],
    "parallel": [("line", "line")],
    "perpendicular": [("line", "line")],
    "tangent": [("line", "circle"), ("circle", "line"), ("circle", "circle")],
    "equal": [("line", "line"), ("circle", "circle")],
    "concentric": [("circle", "circle"), ("pt", "circle"), ("circle", "pt"), ("pt", "pt")],
    "symmetric": [
        ("pt", "pt", "line"),
        ("circle", "circle", "line"),
        ("pt", "circle", "line"),
        ("circle", "pt", "line"),
    ],
    "midpoint": [("pt", "line")],
    "fix": [("pt",), ("line",), ("circle",), ("curve",)],
    "distance": [
        ("pt", "pt"),
        ("pt", "line"),
        ("line", "pt"),
        ("line", "line"),
        ("circle", "circle"),
        ("pt", "circle"),
        ("circle", "pt"),
    ],
    "angle": [("line", "line"), ("line",)],
    "radius": [("circle",)],
    "diameter": [("circle",)],
    "length": [("line",), ("circle",), ("curve",)],
    "on": [("pt", "line"), ("pt", "circle"), ("pt", "pt")],
}


def _close_matches(word: str, choices: Sequence[str], n: int = 1) -> list[str]:
    import difflib  # only for error messages: kept out of the import time of every sketch op

    return difflib.get_close_matches(word, list(choices), n=n)


def normalise_constraints(
    raw: Sequence[Any], entities: Sequence[Mapping[str, Any]], dims: Mapping[str, float]
) -> tuple[list[dict[str, Any]], list[_Con]]:
    """(stored constraint records, parsed constraints); E_PARAM_TYPE (param constraints) lists every problem."""
    if not isinstance(raw, (list, tuple)):
        raise CadError("E_PARAM_TYPE", "constraints must be a list of objects", "pass a JSON list", param="constraints")
    ents = {str(e["id"]): e for e in entities}
    problems: list[str] = []
    records: list[dict[str, Any]] = []
    cons: list[_Con] = []
    used = {str(c.get("id")) for c in raw if isinstance(c, Mapping) and c.get("id") is not None}
    k = 0
    for i, c in enumerate(raw):
        if not isinstance(c, Mapping):
            problems.append(f"constraint {i} is not an object")
            continue
        cid = c.get("id")
        if cid is None:
            while f"c{k}" in used:
                k += 1
            cid = f"c{k}"
            used.add(cid)
        cid = str(cid)
        ctype = c.get("type")
        if ctype not in CONSTRAINT_TYPES:
            close = _close_matches(str(ctype), CONSTRAINT_TYPES, n=1)
            hint = f" (did you mean {close[0]}?)" if close else ""
            problems.append(f"{cid}: type {ctype!r} is unknown{hint}")
            continue
        refs_raw = c.get("refs")
        if isinstance(refs_raw, str):
            refs_raw = [refs_raw]
        if not isinstance(refs_raw, (list, tuple)) or not refs_raw:
            problems.append(f"{cid}: refs must list entity ids or named points such as e0.p1")
            continue
        refs: list[tuple[str, str | None]] = []
        bad = False
        for r in refs_raw:
            eid, _, name = str(r).partition(".")
            if eid not in ents:
                close = _close_matches(eid, list(ents), n=1)
                problems.append(f"{cid}: no entity {eid!r}" + (f" (did you mean {close[0]}?)" if close else ""))
                bad = True
                break
            if name and name not in point_names(ents[eid]):
                problems.append(f"{cid}: {eid} has no point {name!r} (it has {', '.join(point_names(ents[eid]))})")
                bad = True
                break
            refs.append((eid, name or None))
        if bad:
            continue
        sig = tuple(_kind(ents, r) for r in refs)
        if sig not in _SIGNATURES[ctype]:
            want = " or ".join("[" + ", ".join(s) + "]" for s in _SIGNATURES[ctype])
            problems.append(f"{cid}: {ctype} takes {want}, got [{', '.join(sig)}]")
            continue
        rec: dict[str, Any] = {"id": cid, "type": ctype, "refs": [str(r) for r in refs_raw]}
        value: float | None = None
        if ctype in _LENGTH_TYPES or ctype in _ANGLE_TYPES:
            key = "value_deg" if ctype in _ANGLE_TYPES else "value_mm"
            got = c.get(key, c.get("value"))
            if got is None:
                problems.append(f"{cid}: {ctype} needs {key} (a number or the name of a dims entry)")
                continue
            if isinstance(got, str):
                if got not in dims:
                    close = _close_matches(got, list(dims), n=1)
                    problems.append(f"{cid}: no dims entry {got!r}" + (f" (did you mean {close[0]}?)" if close else ""))
                    continue
                value = float(dims[got])
            elif isinstance(got, (int, float)) and not isinstance(got, bool) and math.isfinite(float(got)):
                value = float(got)
            else:
                problems.append(f"{cid}: {key} must be a number or a dims name")
                continue
            if ctype in ("radius", "diameter", "length") and value <= 0:
                problems.append(f"{cid}: {key} must be > 0")
                continue
            if ctype == "distance" and value < 0 and c.get("axis") not in ("x", "y"):
                problems.append(f"{cid}: a distance is >= 0 (signed values need axis x or y)")
                continue
            if ctype == "distance" and value == 0 and c.get("axis") is None and "line" not in sig:
                # |b - a| = 0 has no gradient at its root: the solve would stall and report a wrong dof
                same = "concentric" if "circle" in sig else "coincident"
                problems.append(f"{cid}: a distance of 0 between two points or centres is a {same} constraint")
                continue
            rec[key] = got
            if ctype == "angle":
                value = math.radians(value)
        if ctype == "distance" and c.get("axis") is not None:
            if c.get("axis") not in ("x", "y") or sig != ("pt", "pt"):
                problems.append(f"{cid}: axis must be x or y, between two points")
                continue
            rec["axis"] = c["axis"]
        if ctype == "fix" and c.get("at_mm") is not None:
            at = c.get("at_mm")
            if sig != ("pt",) or not (isinstance(at, (list, tuple)) and len(at) == 2):
                problems.append(f"{cid}: at_mm is [x, y] and fixes a point")
                continue
            rec["at_mm"] = [float(at[0]), float(at[1])]
        records.append(rec)
        cons.append(_Con(id=cid, type=ctype, refs=refs, value=value, record=rec))
    if problems:
        shown = "; ".join(problems[:3]) + (f"; +{len(problems) - 3} more" if len(problems) > 3 else "")
        raise CadError(
            "E_PARAM_TYPE",
            f"constraints: {shown}",
            "each constraint: type, refs (e0 or e0.p1) and value_mm / value_deg where needed",
            param="constraints",
        )
    return records, cons


def _residuals(con: _Con, var: _Vars, lay: _Layout, x0: np.ndarray, init: Mapping[str, float]) -> list[D]:
    t, refs, v = con.type, con.refs, con.value
    kinds = [_kind(lay.ents, r) for r in refs]
    scale = lay.size

    def pt(i: int) -> Pt:
        eid, name = refs[i]
        return var.point(eid, name)

    if t in ("coincident", "on") and kinds[1] == "line" or (t == "coincident" and kinds[0] == "line"):
        i_pt, i_ln = (0, 1) if kinds[1] == "line" else (1, 0)
        p = pt(i_pt)
        a, b = var.line(refs[i_ln][0])
        d = _sub(b, a)
        return [_cross(d, _sub(p, a)) / _norm(d)]
    if t in ("coincident", "on") and "circle" in kinds and "pt" in kinds:
        i_pt = kinds.index("pt")
        i_c = 1 - i_pt
        p = pt(i_pt)
        c = var.point(refs[i_c][0], "c")
        return [_norm(_sub(p, c)) - var.radius(refs[i_c][0])]
    if t in ("coincident", "on", "concentric"):
        a = pt(0) if kinds[0] == "pt" else var.point(refs[0][0], "c")
        b = pt(1) if kinds[1] == "pt" else var.point(refs[1][0], "c")
        return [a[0] - b[0], a[1] - b[1]]
    if t in ("horizontal", "vertical"):
        if kinds == ["line"]:
            a, b = var.line(refs[0][0])
        else:
            a, b = pt(0), pt(1)
        k = 1 if t == "horizontal" else 0
        return [b[k] - a[k]]
    if t in ("parallel", "perpendicular"):
        a1, b1 = var.line(refs[0][0])
        a2, b2 = var.line(refs[1][0])
        d1, d2 = _sub(b1, a1), _sub(b2, a2)
        return [(_cross(d1, d2) if t == "parallel" else _dot(d1, d2)) / _norm(d2)]
    if t == "tangent" and con.at is not None:
        (e0, _n0), (e1, _n1) = refs
        if "line" in kinds:
            i_ln = kinds.index("line")
            arc, end = refs[1 - i_ln][0], con.at[1 - i_ln]
            a, b = var.line(refs[i_ln][0])
            d = _sub(b, a)
            return [_dot(d, _sub(var.point(arc, end), var.point(arc, "c"))) / _norm(d)]
        u0 = _sub(var.point(e0, con.at[0]), var.point(e0, "c"))
        u1 = _sub(var.point(e1, con.at[1]), var.point(e1, "c"))
        return [_cross(u0, u1) / _norm(u1)]
    if t == "tangent":
        if "line" in kinds:
            i_ln = kinds.index("line")
            i_c = 1 - i_ln
            a, b = var.line(refs[i_ln][0])
            c = var.point(refs[i_c][0], "c")
            d = _sub(b, a)
            s = _cross(d, _sub(c, a)) / _norm(d)
            sign = 1.0 if init[con.id] >= 0 else -1.0
            return [s * sign - var.radius(refs[i_c][0])]
        c1, c2 = var.point(refs[0][0], "c"), var.point(refs[1][0], "c")
        r1, r2 = var.radius(refs[0][0]), var.radius(refs[1][0])
        dc = _norm(_sub(c1, c2))
        mode = init[con.id]
        if mode == 0.0:
            return [dc - (r1 + r2)]
        return [dc - (r1 - r2)] if mode > 0 else [dc - (r2 - r1)]
    if t == "equal":
        if kinds == ["line", "line"]:
            a1, b1 = var.line(refs[0][0])
            a2, b2 = var.line(refs[1][0])
            return [_norm(_sub(b1, a1)) - _norm(_sub(b2, a2))]
        return [var.radius(refs[0][0]) - var.radius(refs[1][0])]
    if t == "symmetric":
        a = pt(0) if kinds[0] == "pt" else var.point(refs[0][0], "c")
        b = pt(1) if kinds[1] == "pt" else var.point(refs[1][0], "c")
        p0, p1 = var.line(refs[2][0])
        d = _sub(p1, p0)
        m = ((a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5)
        nd = _norm(d)
        return [_cross(d, _sub(m, p0)) / nd, _dot(d, _sub(b, a)) / nd]
    if t == "midpoint":
        p = pt(0)
        a, b = var.line(refs[1][0])
        return [p[0] - (a[0] + b[0]) * 0.5, p[1] - (a[1] + b[1]) * 0.5]
    if t == "fix":
        if kinds == ["pt"]:
            p = pt(0)
            at = con.record.get("at_mm")
            if at is None:
                eid, name = refs[0]
                base = _Vars(lay, x0).point(eid, name)
                at = (base[0].v, base[1].v)
            return [p[0] - at[0], p[1] - at[1]]
        eid = refs[0][0]
        s0 = lay.start[eid]
        rows = []
        r0 = float(lay.ents[eid].get("r", 1.0))
        for k, u in enumerate(var.unknowns(eid)):
            target = float(x0[s0 + k])
            is_angle = lay.ents[eid]["type"] == "arc" and k >= 3
            rows.append((u - target).scale(r0) if is_angle else u - target)
        return rows
    if t == "distance":
        assert v is not None
        if kinds == ["pt", "pt"]:
            a, b = pt(0), pt(1)
            axis = con.record.get("axis")
            if axis is not None:
                k = 0 if axis == "x" else 1
                return [b[k] - a[k] - v]
            return [_norm(_sub(b, a)) - v]
        if "circle" in kinds:
            a = pt(0) if kinds[0] == "pt" else var.point(refs[0][0], "c")
            b = pt(1) if kinds[1] == "pt" else var.point(refs[1][0], "c")
            return [_norm(_sub(b, a)) - v]
        if kinds == ["line", "line"]:
            a, b = var.line(refs[0][0])
            p = var.point(refs[1][0], "p0")
        else:
            i_ln = kinds.index("line")
            a, b = var.line(refs[i_ln][0])
            p = pt(1 - i_ln)
        d = _sub(b, a)
        s = _cross(d, _sub(p, a)) / _norm(d)
        sign = 1.0 if init[con.id] >= 0 else -1.0
        return [s * sign - v]
    if t == "angle":
        assert v is not None
        if kinds == ["line"]:
            a, b = var.line(refs[0][0])
            ang = _atan2(b[1] - a[1], b[0] - a[0])
            diff = ang - v
            diff = diff - _wrap2pi(diff.v)
            return [diff.scale(scale)]
        a1, b1 = var.line(refs[0][0])
        a2, b2 = var.line(refs[1][0])
        d1, d2 = _sub(b1, a1), _sub(b2, a2)
        ang = _atan2(_abs(_cross(d1, d2)), _dot(d1, d2))
        return [(ang - v).scale(scale)]
    if t in ("radius", "diameter"):
        assert v is not None
        r = var.radius(refs[0][0])
        return [r - v] if t == "radius" else [r * 2.0 - v]
    if t == "length":
        assert v is not None
        eid = refs[0][0]
        et = lay.ents[eid]["type"]
        if et == "line":
            a, b = var.line(eid)
            return [_norm(_sub(b, a)) - v]
        if et == "arc":
            return [var.radius(eid) * (var.at(eid, 4) - var.at(eid, 3)) - v]
        if et == "circle":
            return [var.radius(eid) * (2.0 * math.pi) - v]
        npts = len(lay.ents[eid]["pts"])
        total: D = D(0.0)
        for i in range(npts - 1):
            total = total + _norm(_sub(var.point(eid, f"p{i + 1}"), var.point(eid, f"p{i}")))
        if lay.ents[eid].get("closed"):
            total = total + _norm(_sub(var.point(eid, "p0"), var.point(eid, f"p{npts - 1}")))
        return [total - v]
    raise AssertionError(t)


def _wrap2pi(value: float) -> float:
    """The multiple of 2 pi nearest to value (angle residuals are wrapped to (-pi, pi])."""
    return 2.0 * math.pi * round(value / (2.0 * math.pi))


def _initial_modes(cons: Sequence[_Con], lay: _Layout) -> dict[str, float]:
    """Branch choices read from the drawn geometry: the side of a line a tangent circle or a distance point lies
    on, and external (0) or internal (+1: first circle larger, -1: second larger) tangency of two circles."""
    var = _Vars(lay, lay.x0)
    out: dict[str, float] = {}
    for con in cons:
        kinds = [_kind(lay.ents, r) for r in con.refs]
        if con.type == "tangent" and "line" in kinds:
            i_ln = kinds.index("line")
            a, b = var.line(con.refs[i_ln][0])
            c = var.point(con.refs[1 - i_ln][0], "c")
            out[con.id] = _cross(_sub(b, a), _sub(c, a)).v
        elif con.type == "tangent":
            c1, c2 = var.point(con.refs[0][0], "c"), var.point(con.refs[1][0], "c")
            r1, r2 = var.radius(con.refs[0][0]).v, var.radius(con.refs[1][0]).v
            dc = _norm(_sub(c1, c2)).v
            out[con.id] = 0.0 if dc >= max(r1, r2) else (1.0 if r1 >= r2 else -1.0)
        elif con.type == "distance" and "line" in kinds:
            if kinds == ["line", "line"]:
                a, b = var.line(con.refs[0][0])
                p = var.point(con.refs[1][0], "p0")
            else:
                i_ln = kinds.index("line")
                a, b = var.line(con.refs[i_ln][0])
                p = var.point(*con.refs[1 - i_ln])
            out[con.id] = _cross(_sub(b, a), _sub(p, a)).v
    return out


# --- solving ------------------------------------------------------------------------------------------------------


@dataclass
class Solution:
    """The solved sketch: entities with solved coordinates, status (well | under | over), dof, the largest
    residual, free entities or named points, redundant constraint ids."""

    entities: list[dict[str, Any]]
    constraints: list[dict[str, Any]]
    status: str
    dof: int
    residual_mm: float
    free: list[str]
    redundant: list[str]
    unknowns: int


def _system(lay: _Layout, cons: Sequence[_Con], modes: Mapping[str, float]) -> Callable[[np.ndarray], Any]:
    cache: dict[bytes, tuple[np.ndarray, np.ndarray, list[int]]] = {}

    def evaluate(x: np.ndarray) -> tuple[np.ndarray, np.ndarray, list[int]]:
        key = np.asarray(x, dtype=float).tobytes()
        got = cache.get(key)
        if got is not None:
            return got
        var = _Vars(lay, np.asarray(x, dtype=float))
        rows: list[D] = []
        owners: list[int] = []
        for ci, con in enumerate(cons):
            rs = _residuals(con, var, lay, lay.x0, modes)
            rows.extend(rs)
            owners.extend([ci] * len(rs))
        f = np.array([r.v for r in rows], dtype=float)
        jac = np.zeros((len(rows), lay.n))
        for k, r in enumerate(rows):
            for i, g in r.g.items():
                jac[k, i] += g
        cache.clear()
        cache[key] = (f, jac, owners)
        return f, jac, owners

    return evaluate


def _run(
    lay: _Layout,
    cons: Sequence[_Con],
    modes: Mapping[str, float],
    start: np.ndarray | None = None,
    max_nfev: int | None = None,
    tol: float = 1e-14,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[int]]:
    """(x, residuals, Jacobian, row owners) after solving from the drawn geometry (or from `start`, with at most
    max_nfev evaluations; tol is least squares' ftol and gtol, xtol stays 1e-12 or tol if larger)."""
    evaluate = _system(lay, cons, modes)
    x = (lay.x0 if start is None else start).copy()
    f, jac, owners = evaluate(x)
    if len(f) == 0 or float(np.max(np.abs(f))) <= 1e-13:
        return x, f, jac, owners
    from scipy.optimize import least_squares

    res = least_squares(
        lambda z: evaluate(z)[0],
        x,
        jac=lambda z: evaluate(z)[1],
        method="trf",
        xtol=max(1e-12, tol),
        ftol=tol,
        gtol=tol,
        x_scale="jac",
        max_nfev=max_nfev or max(200, 50 * lay.n),
    )
    x = res.x
    # a few Gauss-Newton polishing steps take consistent systems to machine precision
    for _ in range(4):
        f, jac, owners = evaluate(x)
        if len(f) == 0 or float(np.max(np.abs(f))) <= 1e-14 * lay.size:
            break
        step = np.linalg.lstsq(jac, -f, rcond=None)[0]
        x2 = x + step
        f2 = evaluate(x2)[0]
        if float(np.max(np.abs(f2))) >= float(np.max(np.abs(f))):
            break
        x = x2
    f, jac, owners = evaluate(x)
    return x, f, jac, owners


def _write_back(lay: _Layout, x: np.ndarray) -> list[dict[str, Any]]:
    out = []
    for eid, ent in lay.ents.items():
        s = lay.start[eid]
        rec = dict(ent)
        t = ent["type"]
        if t == "line":
            rec["p0"], rec["p1"] = [x[s] + 0.0, x[s + 1] + 0.0], [x[s + 2] + 0.0, x[s + 3] + 0.0]
        elif t in ("arc", "circle"):
            cx, cy, r = float(x[s]), float(x[s + 1]), float(x[s + 2])
            a0 = float(x[s + 3]) if t == "arc" else 0.0
            a1 = float(x[s + 4]) if t == "arc" else 0.0
            if r < 0:
                r, a0, a1 = -r, a0 + math.pi, a1 + math.pi
            rec["c"], rec["r"] = [cx + 0.0, cy + 0.0], r
            if t == "arc":
                shift = 360.0 * math.floor((math.degrees(a0) + 180.0) / 360.0)
                rec["a0_deg"] = math.degrees(a0) - shift + 0.0
                rec["a1_deg"] = math.degrees(a1) - shift + 0.0
        elif t == "point":
            rec["p"] = [x[s] + 0.0, x[s + 1] + 0.0]
        else:
            rec["pts"] = [[x[s + 2 * i] + 0.0, x[s + 2 * i + 1] + 0.0] for i in range(len(ent["pts"]))]
        out.append(rec)
    return out


def _free(lay: _Layout, x: np.ndarray, jac: np.ndarray) -> list[str]:
    """Entities (all named points and radius move) or named points that keep motion in the null space of J."""
    basis = dofmod.null_space(jac) if jac.size else np.eye(lay.n)
    if basis.shape[0] == 0:
        return []
    var = _Vars(lay, x)
    out: list[str] = []

    def motion(ds: Sequence[D]) -> float:
        rows = np.zeros((len(ds), lay.n))
        for k, d in enumerate(ds):
            for i, g in d.g.items():
                rows[k, i] = g
        return float(np.linalg.norm(rows @ basis.T))

    for eid, ent in lay.ents.items():
        feats: list[tuple[str, list[D]]] = [(nm, list(var.point(eid, nm))) for nm in point_names(ent)]
        if ent["type"] in ("arc", "circle"):
            feats.append(("r", [var.radius(eid)]))
        moving = [nm for nm, ds in feats if motion(ds) > _FREE_TOL]
        if not moving:
            continue
        if len(moving) == len(feats):
            out.append(eid)
        else:
            out.extend(f"{eid}.{nm}" for nm in moving)
    return out


_ENDS = ("p0", "p1")


def _joined_tangents(cons: Sequence[_Con], lay: _Layout) -> list[_Con]:
    """Tangents of a line or arc to an arc whose end points one coincident constraint joins become tangency at that
    end: the arc's radius there is perpendicular to the line (or the two arcs' radii are parallel). The distance
    form (the centre at r from the line, or |c1 - c2| = r1 +- r2) has a double root at a joined end: its row repeats
    the coincident rows to first order, so the end seems free to slide along the tangent (a spurious dof) and least
    squares converges there only to about 1e-7 mm."""
    joins: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for con in cons:
        if con.type != "coincident":
            continue
        (ea, na), (eb, nb) = con.refs
        if ea != eb and na in _ENDS and nb in _ENDS:
            joins.setdefault((ea, eb), []).append((str(na), str(nb)))
            joins.setdefault((eb, ea), []).append((str(nb), str(na)))
    out: list[_Con] = []
    for con in cons:
        if con.type == "tangent" and all(name is None for _eid, name in con.refs):
            (ea, _na), (eb, _nb) = con.refs
            types = (lay.ents[ea]["type"], lay.ents[eb]["type"])
            found = joins.get((ea, eb), [])
            if set(types) <= {"line", "arc"} and "arc" in types and len(set(found)) == 1:
                con = _Con(con.id, con.type, con.refs, con.value, con.record, at=found[0])
        out.append(con)
    return out


def solve(entities: Sequence[Mapping[str, Any]], constraints: Sequence[Any], dims: Mapping[str, float]) -> Solution:
    """Solve the constraints from the drawn entities (validated by entities.normalise_entities); raises
    E_PARAM_TYPE for malformed constraints and E_SKETCH_CONFLICT for inconsistent ones."""
    records, cons = normalise_constraints(constraints, entities, dims)
    lay = _layout(entities)
    cons = _joined_tangents(cons, lay)
    modes = _initial_modes(cons, lay)
    x, f, jac, owners = _run(lay, cons, modes)
    residual = float(np.max(np.abs(f))) if len(f) else 0.0
    if residual > RESIDUAL_MM:
        _raise_conflict(lay, cons, modes, x, f, owners, residual)
    rank = dofmod.rank(jac) if jac.size else 0
    dof = lay.n - rank
    redundant_rows = dofmod.redundant_rows(jac) if jac.size else []
    redundant = []
    for row in redundant_rows:
        cid = cons[owners[row]].id
        if cid not in redundant:
            redundant.append(cid)
    order = {c.id: i for i, c in enumerate(cons)}
    redundant.sort(key=lambda c: order[c])
    free = _free(lay, x, jac) if dof > 0 else []
    status = "under" if dof > 0 else ("over" if redundant else "well")
    return Solution(
        entities=_write_back(lay, x),
        constraints=records,
        status=status,
        dof=dof,
        residual_mm=residual,
        free=free,
        redundant=redundant,
        unknowns=lay.n,
    )


def _gauss_newton(
    lay: _Layout, cons: Sequence[_Con], modes: Mapping[str, float], start: np.ndarray, iters: int = 60
) -> tuple[str, np.ndarray]:
    """("reached" when the constraints get within the 1e-6 mm residual, "stalled" at a stationary point with a
    larger residual (the Gauss-Newton direction -J+ f descends unless J^T f = 0: inconsistent near here), or
    "exhausted" while still descending; the last point), by Gauss-Newton steps from `start` with a halving line
    search."""
    evaluate = _system(lay, cons, modes)
    x = start.copy()
    f, jac, _o = evaluate(x)
    if not len(f):
        return "reached", x
    cost = float(f @ f)
    for _ in range(iters):
        if float(np.max(np.abs(f))) <= RESIDUAL_MM:
            return "reached", x
        step = np.linalg.lstsq(jac, -f, rcond=None)[0]
        t = 1.0
        while True:
            trial = x + t * step
            f2 = evaluate(trial)[0]
            cost2 = float(f2 @ f2)
            if cost2 < cost or t < 1e-6:
                break
            t *= 0.5
        if cost2 >= cost * (1.0 - 1e-9):
            return "stalled", x
        x, cost = trial, cost2
        f, jac, _o = evaluate(x)
    return ("reached" if float(np.max(np.abs(f))) <= RESIDUAL_MM else "exhausted"), x


CONFLICT_BUDGET_S = 20.0  # the conflict search stops reducing after this (the set named is still a conflict)


def _raise_conflict(
    lay: _Layout,
    cons: Sequence[_Con],
    modes: Mapping[str, float],
    x_all: np.ndarray,
    f: np.ndarray,
    owners: Sequence[int],
    residual: float,
) -> None:
    by_id = {c.id: c for c in cons}

    def inconsistent(ids: list[str]) -> bool:
        """The constraints cannot reach the 1e-6 mm residual from the drawing. Gauss-Newton reaching it from the
        full set's compromise or from the drawing proves consistency (most subsets of a conflict are consistent,
        and cheap to prove so); otherwise least squares from the drawing decides, as in the solve itself."""
        sub = [by_id[i] for i in ids]
        for start in (x_all, lay.x0):
            if _gauss_newton(lay, sub, modes, start, iters=20)[0] == "reached":
                return False
        _x, fs, _j, _o = _run(lay, sub, modes, tol=1e-10)
        return bool(len(fs)) and float(np.max(np.abs(fs))) > RESIDUAL_MM

    worst_row: dict[str, float] = {}
    for k, ci in enumerate(owners):
        worst_row[cons[ci].id] = max(worst_row.get(cons[ci].id, 0.0), abs(float(f[k])))
    ids = [c.id for c in cons]
    idle = [i for i in ids if worst_row.get(i, 0.0) <= 1e-9 * lay.size]
    if idle and len(idle) < len(ids) and inconsistent([i for i in ids if i not in idle]):
        ids = [i for i in ids if i not in idle]  # constraints the compromise satisfies exactly: dropped in one try
    ids.sort(key=lambda i: worst_row.get(i, 0.0))  # the least involved are tried first
    tried: list[str] = []

    def counted(sub: list[str]) -> bool:
        tried.append("")
        return inconsistent(sub)

    conflict = dofmod.minimal_conflict(ids, counted, budget_s=CONFLICT_BUDGET_S)
    order = {c.id: k for k, c in enumerate(cons)}
    conflict.sort(key=lambda i: order[i])
    rows = []
    for cid in sorted(conflict, key=lambda i: -worst_row.get(i, 0.0))[:5]:
        rec = by_id[cid].record
        value = rec.get("value_mm", rec.get("value_deg"))
        rows.append({"ref": cid, "type": rec["type"], "value": value, "residual_mm": round(worst_row.get(cid, 0.0), 6)})
    ranked = sorted(conflict, key=lambda i: -worst_row.get(i, 0.0))  # the largest residuals first
    names = ", ".join(ranked[:8]) + (f" (+{len(ranked) - 8} more)" if len(ranked) > 8 else "")
    partial = "" if len(tried) >= len(ids) - 1 else f"; not reduced further within {CONFLICT_BUDGET_S:g} s"
    raise CadError(
        "E_SKETCH_CONFLICT",
        f"constraints {names} contradict each other (residual {residual:.3g} mm{partial})",
        f"remove or change one of {', '.join(r['ref'] for r in rows)} (the largest residuals)",
        param="constraints",
        candidates=rows,
    )
