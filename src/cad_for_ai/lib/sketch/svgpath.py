"""SVG path data to sketch entities (section 8.3): an in-house tokenizer and parser for the commands M L H V C S Q T
A Z, absolute (upper case) and relative (lower case), with implicit repetition (extra pairs after M are lines).

Coordinates are millimetres in the sketch plane, read as given (x right, y up: no flip), times `scale`. Lines
become line entities; circular arcs (rx = ry after the SVG radius correction) stay true arc entities; elliptical
arcs and cubic and quadratic Bezier curves become spline entities whose fit points are sampled so the polyline
through them deviates from the curve by at most tol_mm (B-rep profiles interpolate a smooth spline through them,
mesh profiles use the polyline). Z closes a subpath with a line when its end is not at its start.
"""

from __future__ import annotations

import math
import re
from typing import Any

from cad_for_ai.core.errors import CadError

__all__ = ["parse_path"]

_NUM = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
_MAX_DEPTH = 18


class _Scanner:
    def __init__(self, d: str) -> None:
        self.d = d
        self.i = 0

    def skip(self) -> None:
        d = self.d
        while self.i < len(d) and (d[self.i].isspace() or d[self.i] == ","):
            self.i += 1

    def done(self) -> bool:
        self.skip()
        return self.i >= len(self.d)

    def command(self) -> str | None:
        self.skip()
        if self.i < len(self.d) and self.d[self.i].upper() in _ARGS:
            self.i += 1
            return self.d[self.i - 1]
        return None

    def starts_number(self) -> bool:
        self.skip()
        return self.i < len(self.d) and (self.d[self.i].isdigit() or self.d[self.i] in "+-.")

    def number(self) -> float:
        self.skip()
        m = _NUM.match(self.d, self.i)
        if not m or not math.isfinite(float(m.group(0))):
            self.fail("a finite number")
        self.i = m.end()  # type: ignore[union-attr]
        return float(m.group(0))  # type: ignore[union-attr]

    def flag(self) -> bool:
        self.skip()
        if self.i < len(self.d) and self.d[self.i] in "01":
            self.i += 1
            return self.d[self.i - 1] == "1"
        self.fail("an arc flag 0 or 1")
        return False

    def fail(self, what: str) -> None:
        near = self.d[self.i : self.i + 12] or "the end"
        raise CadError(
            "E_PARAM_TYPE",
            f"path data: expected {what} at column {self.i + 1} (near {near!r})",
            "use SVG path syntax: M x y L x y H x V y C x1 y1 x2 y2 x y Q x1 y1 x y A rx ry rot large sweep x y Z",
            param="d",
        )


def _flat_enough(p: list[tuple[float, float]], tol: float) -> bool:
    (x0, y0), (x3, y3) = p[0], p[-1]
    dx, dy = x3 - x0, y3 - y0
    n = math.hypot(dx, dy)
    for x, y in p[1:-1]:
        dist = abs((x - x0) * dy - (y - y0) * dx) / n if n > 1e-15 else math.hypot(x - x0, y - y0)
        if dist > tol:
            return False
    return True


def _cubic_points(p: list[tuple[float, float]], tol: float, depth: int = 0) -> list[tuple[float, float]]:
    """Points on a cubic Bezier (end points included) whose polyline is within tol of the curve (the control
    polygon bounds the curve, so subdivision stops when the control points are within tol of the chord)."""
    if depth >= _MAX_DEPTH or _flat_enough(p, tol):
        return [p[0], p[3]]
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = p
    m01 = ((x0 + x1) / 2, (y0 + y1) / 2)
    m12 = ((x1 + x2) / 2, (y1 + y2) / 2)
    m23 = ((x2 + x3) / 2, (y2 + y3) / 2)
    a = ((m01[0] + m12[0]) / 2, (m01[1] + m12[1]) / 2)
    b = ((m12[0] + m23[0]) / 2, (m12[1] + m23[1]) / 2)
    mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    left = _cubic_points([p[0], m01, a, mid], tol, depth + 1)
    right = _cubic_points([mid, b, m23, p[3]], tol, depth + 1)
    return left[:-1] + right


def _ellipse_points(
    c: tuple[float, float], rx: float, ry: float, phi: float, t0: float, dt: float, tol: float
) -> list[tuple[float, float]]:
    r = max(rx, ry)
    step = 2.0 * math.acos(max(-1.0, 1.0 - tol / r)) if r > tol else math.radians(45)
    n = max(2, math.ceil(abs(dt) / max(step, 1e-9)))
    cp, sp = math.cos(phi), math.sin(phi)
    out = []
    for k in range(n + 1):
        t = t0 + dt * k / n
        x, y = rx * math.cos(t), ry * math.sin(t)
        out.append((c[0] + cp * x - sp * y, c[1] + sp * x + cp * y))
    return out


def _angle(ux: float, uy: float, vx: float, vy: float) -> float:
    return math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)


def _arc(
    p1: tuple[float, float],
    p2: tuple[float, float],
    rx: float,
    ry: float,
    phi_deg: float,
    large: bool,
    sweep: bool,
    tol: float,
) -> dict[str, Any] | None:
    """The SVG endpoint arc as an entity body (arc or spline), or None for a straight line (zero radius)."""
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0:
        return None
    phi = math.radians(phi_deg % 360.0)
    cp, sp = math.cos(phi), math.sin(phi)
    dx2, dy2 = (p1[0] - p2[0]) / 2, (p1[1] - p2[1]) / 2
    x1p, y1p = cp * dx2 + sp * dy2, -sp * dx2 + cp * dy2
    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1:
        k = math.sqrt(lam)
        rx, ry = rx * k, ry * k
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    coef = math.sqrt(max(0.0, num / den)) if den > 0 else 0.0
    if large == sweep:
        coef = -coef
    cxp, cyp = coef * rx * y1p / ry, -coef * ry * x1p / rx
    cx = cp * cxp - sp * cyp + (p1[0] + p2[0]) / 2
    cy = sp * cxp + cp * cyp + (p1[1] + p2[1]) / 2
    ux, uy = (x1p - cxp) / rx, (y1p - cyp) / ry
    vx, vy = (-x1p - cxp) / rx, (-y1p - cyp) / ry
    t1 = _angle(1.0, 0.0, ux, uy)
    dt = _angle(ux, uy, vx, vy)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    if abs(rx - ry) <= 1e-12 * max(rx, ry):
        r = (rx + ry) / 2
        a_start = math.degrees(math.atan2(p1[1] - cy, p1[0] - cx))
        a_end = math.degrees(math.atan2(p2[1] - cy, p2[0] - cx))
        span = math.degrees(abs(dt))
        a0 = a_start if dt > 0 else a_end
        return {"type": "arc", "c": [cx, cy], "r": r, "a0_deg": a0, "a1_deg": a0 + span}
    pts = _ellipse_points((cx, cy), rx, ry, phi, t1, dt, tol)
    pts[0], pts[-1] = p1, p2
    return {"type": "spline", "pts": [list(p) for p in pts], "closed": False}


def parse_path(d: str, scale: float = 1.0, tol: float = 0.01) -> list[dict[str, Any]]:
    """Entities (ids e0, e1, ...) of SVG path data scaled by `scale`; E_PARAM_TYPE (param d) names the column of a
    syntax error."""
    if not isinstance(d, str) or not d.strip():
        raise CadError(
            "E_PARAM_TYPE", "path data is empty", "pass SVG path data such as 'M0 0 H60 V40 H0 Z'", param="d"
        )
    if not (scale > 0 and math.isfinite(scale)):
        raise CadError("E_PARAM_RANGE", f"scale must be > 0, got {scale}", "pass a positive scale", param="scale")
    sc = _Scanner(d)
    ents: list[dict[str, Any]] = []
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    cmd: str | None = None
    prev_cmd = ""
    ctrl: tuple[float, float] | None = None  # last control point of a C/S (cubic) or Q/T (quadratic)

    def add(body: dict[str, Any]) -> None:
        ents.append({"id": f"e{len(ents)}", **body})

    def line_to(p: tuple[float, float]) -> None:
        if math.dist(cur, p) > 1e-12:
            add({"type": "line", "p0": [cur[0], cur[1]], "p1": [p[0], p[1]]})

    def curve(pts: list[tuple[float, float]]) -> None:
        if len(pts) == 2:  # a curve flat within the tolerance (e.g. control points on the chord) is a line
            line_to(pts[1])
        elif len(pts) > 2 and any(math.dist(pts[0], q) > 1e-12 for q in pts[1:]):
            add({"type": "spline", "pts": [list(q) for q in pts], "closed": False})

    first = True
    while not sc.done():
        start_col = sc.i
        got = sc.command()
        if got is not None:
            cmd = got
        elif cmd is None or cmd in "Zz":
            sc.fail("a command letter")
        assert cmd is not None
        if first and cmd not in "Mm":
            sc.i = start_col
            sc.fail("M (path data starts with a moveto)")
        first = False
        up = cmd.upper()
        rel = cmd.islower()
        if up == "Z":
            line_to(start)
            cur = start
            prev_cmd, ctrl = "Z", None
            continue
        if got is None and not sc.starts_number():
            sc.fail("a number")
        ox, oy = cur if rel else (0.0, 0.0)
        if up == "M":
            x, y = sc.number(), sc.number()
            cur = start = (ox + x * scale, oy + y * scale)
            cmd = "l" if rel else "L"  # extra pairs are lines
            prev_cmd, ctrl = "M", None
            continue
        if up == "L":
            x, y = sc.number(), sc.number()
            p = (ox + x * scale, oy + y * scale)
            line_to(p)
            cur, prev_cmd, ctrl = p, "L", None
        elif up == "H":
            x = sc.number()
            p = ((cur[0] if rel else 0.0) + x * scale, cur[1])
            line_to(p)
            cur, prev_cmd, ctrl = p, "H", None
        elif up == "V":
            y = sc.number()
            p = (cur[0], (cur[1] if rel else 0.0) + y * scale)
            line_to(p)
            cur, prev_cmd, ctrl = p, "V", None
        elif up in ("C", "S"):
            if up == "C":
                c1 = (ox + sc.number() * scale, oy + sc.number() * scale)
            else:
                c1 = (2 * cur[0] - ctrl[0], 2 * cur[1] - ctrl[1]) if prev_cmd in ("C", "S") and ctrl else cur
            c2 = (ox + sc.number() * scale, oy + sc.number() * scale)
            p = (ox + sc.number() * scale, oy + sc.number() * scale)
            curve(_cubic_points([cur, c1, c2, p], tol))
            cur, prev_cmd, ctrl = p, up, c2
        elif up in ("Q", "T"):
            if up == "Q":
                q = (ox + sc.number() * scale, oy + sc.number() * scale)
            else:
                q = (2 * cur[0] - ctrl[0], 2 * cur[1] - ctrl[1]) if prev_cmd in ("Q", "T") and ctrl else cur
            p = (ox + sc.number() * scale, oy + sc.number() * scale)
            c1 = (cur[0] + 2 / 3 * (q[0] - cur[0]), cur[1] + 2 / 3 * (q[1] - cur[1]))
            c2 = (p[0] + 2 / 3 * (q[0] - p[0]), p[1] + 2 / 3 * (q[1] - p[1]))
            curve(_cubic_points([cur, c1, c2, p], tol))
            cur, prev_cmd, ctrl = p, up, q
        elif up == "A":
            rx, ry, rot = sc.number() * scale, sc.number() * scale, sc.number()
            large, sweep = sc.flag(), sc.flag()
            p = (ox + sc.number() * scale, oy + sc.number() * scale)
            if math.dist(cur, p) > 1e-12:
                body = _arc(cur, p, rx, ry, rot, large, sweep, tol)
                if body is None:
                    line_to(p)
                else:
                    add(body)
            cur, prev_cmd, ctrl = p, "A", None
    return ents
