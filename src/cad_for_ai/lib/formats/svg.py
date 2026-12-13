"""SVG files (section 8.2): an in-house writer and reader on xml.etree.

Writer: the viewBox equals the exact bounding box of the entities in file units (mm by default; cm and in also),
with width and height in that unit; y points down in SVG, so model y is written negated (viewBox "xmin -ymax w h");
one <g> per layer (sketches: SKETCH; `layers` renames, an empty name drops a layer); lines, circles, arcs as path
arc commands, polylines and polygons, splines as polylines through their fit points, text; dimensions as a line and
a text. Points have no extent in SVG and are left out.

Reader: the root width/height and viewBox give the unit (SVG 1.1 7.8): with an absolute unit (mm, cm, in, pt, pc)
1 user unit = width / viewBox width (preserveAspectRatio: meet by default, slice, or none per axis); with px, %, no
unit or no viewBox, user units are px at 96 dpi and W_UNITS_ASSUMED says so; units= sets the user unit (and warns
when it replaces a declared one). Elements: line, polyline, polygon, rect (rounded corners as quarter arcs), circle,
ellipse (a circle when rx = ry, else a polyline), path (M L H V Z, A as true arcs when the radii are equal and the
transform keeps circles, flags read as single characters, C S Q T as polylines at 0.01 mm), text, use (of an element
or symbol by id); transforms (matrix, translate, scale, rotate, skewX, skewY) nest; top-level groups are layers (id
or inkscape:label). image and other non-geometry elements are skipped with W_ATTRIBUTES_LOST. One layer gives a
sketch, several a flat. The sidecar restores the written model like DXF's (lib.formats.dxf); its digest is taken on
the entities in user units, so it holds in every unit.
"""

from __future__ import annotations

import itertools
import math
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import reader, writer
from cad_for_ai.kernel.model import atomic_write_bytes
from cad_for_ai.lib.formats import dxf, sidecar

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.model import Model

__all__ = ["info_svg", "parse_svg", "read_svg", "write_svg"]

SVG_NS = "http://www.w3.org/2000/svg"
INKSCAPE_NS = "http://www.inkscape.org/namespaces/inkscape"
_LENGTH_MM = {
    "mm": 1.0,
    "cm": 10.0,
    "in": 25.4,
    "pt": 25.4 / 72.0,
    "pc": 25.4 / 6.0,
    "px": 25.4 / 96.0,
    "": 25.4 / 96.0,
}
_SVG_UNITS = ("mm", "cm", "in")
_LOAD_FIX = "check that the file is a complete SVG document"
_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_COMMANDS = "MmLlHhVvCcSsQqTtAaZz"
_FLATTEN_MM = 0.01


# --- writing -----------------------------------------------------------------------------------------------------------


def _n(x: float) -> str:
    text = f"{float(x) + 0.0:.12g}"
    return "0" if text == "-0" else text


def _arc_path(e: Mapping[str, Any]) -> str:
    cx, cy = (float(v) for v in e["c"])
    r = float(e["r"])
    a0 = float(e["a0_deg"])
    sweep = (float(e["a1_deg"]) - a0) % 360.0 or 360.0
    a1 = a0 + sweep
    x0, y0 = cx + r * math.cos(math.radians(a0)), cy + r * math.sin(math.radians(a0))
    x1, y1 = cx + r * math.cos(math.radians(a1)), cy + r * math.sin(math.radians(a1))
    large = 1 if sweep > 180.0 else 0
    # model y up -> SVG y down: a counter-clockwise model arc runs in SVG's negative-angle sense (sweep-flag 0)
    return f"M {_n(x0)} {_n(-y0)} A {_n(r)} {_n(r)} 0 {large} 0 {_n(x1)} {_n(-y1)}"


def _svg_entity(e: Mapping[str, Any]) -> list[str]:
    t = e.get("type")
    if t == "line":
        (x0, y0), (x1, y1) = e["p0"], e["p1"]
        return [f'<line x1="{_n(x0)}" y1="{_n(-y0)}" x2="{_n(x1)}" y2="{_n(-y1)}"/>']
    if t == "circle":
        cx, cy = e["c"]
        return [f'<circle cx="{_n(cx)}" cy="{_n(-cy)}" r="{_n(e["r"])}"/>']
    if t == "arc":
        return [f'<path d="{_arc_path(e)}"/>']
    if t in ("polyline", "spline"):
        pts = np.asarray(e.get("pts", []), dtype=float).reshape(-1, 2)
        closed = bool(e.get("closed"))
        if closed and len(pts) > 2 and np.allclose(pts[0], pts[-1]):
            pts = pts[:-1]
        text = " ".join(f"{_n(x)},{_n(-y)}" for x, y in pts.tolist())
        tag = "polygon" if closed else "polyline"
        return [f'<{tag} points="{text}"/>']
    if t == "text":
        x, y = e["at"]
        s = str(e.get("s", "")).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        s = s.encode("ascii", "xmlcharrefreplace").decode("ascii")
        h = _n(e.get("h_mm", 2.5))
        return [f'<text x="{_n(x)}" y="{_n(-y)}" font-size="{h}" stroke="none" fill="#000000">{s}</text>']
    if t == "dim":
        mid = [(float(e["p0"][0]) + float(e["p1"][0])) / 2, (float(e["p0"][1]) + float(e["p1"][1])) / 2]
        value = f"{float(e.get('value_mm', 0.0)):g}"
        return _svg_entity({"type": "line", "p0": e["p0"], "p1": e["p1"]}) + _svg_entity(
            {"type": "text", "at": mid, "h_mm": float(e.get("h_mm", 2.5)), "s": value}
        )
    return []


def svg_text(layers: Mapping[str, Sequence[Mapping[str, Any]]], unit: str) -> tuple[str, int, tuple[float, ...]]:
    """(SVG document, elements written, viewBox) of layered entities in file units."""
    box = dxf.entity_bbox(e for ents in layers.values() for e in ents) or (0.0, 0.0, 0.0, 0.0)
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    view = (x0, -y1, w, h)
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="{SVG_NS}" version="1.1" width="{_n(w)}{unit}" height="{_n(h)}{unit}" '
            f'viewBox="{" ".join(_n(v) for v in view)}">'
        ),
        "<!-- written by CAD_For_AI: model y is the negated SVG y -->",
    ]
    count = 0
    stroke = _n(0.1 / sidecar.UNIT_MM[unit])
    for layer, ents in layers.items():
        lines.append(f'<g id="{layer}" fill="none" stroke="#000000" stroke-width="{stroke}">')
        for e in ents:
            parts = _svg_entity(e)
            count += len(parts)
            lines.extend(parts)
        lines.append("</g>")
    lines.append("</svg>")
    return "\n".join(lines) + "\n", count, view


@writer("svg", exts=(".svg",), accepts=("sketch", "flat"))
def write_svg(
    model: Model,
    path: Path,
    *,
    units: str = "mm",
    tol_mm: float = 0.01,
    angle_deg: float = 2.0,
    ctx: Ctx | None = None,
    **opts: Any,
) -> dict[str, Any]:
    """SVG of a sketch or flat: viewBox = exact bounding box in file units (mm, cm or in), one group per layer, true
    arcs; a sidecar with the model, tags and intents."""
    if units not in _SVG_UNITS:
        raise CadError(
            "E_PARAM_RANGE",
            f"SVG lengths cannot be given in {units}",
            "write SVG in mm, cm or in",
            param="units",
            allowed=list(_SVG_UNITS),
            retry={"units": "mm"},
        )
    path = Path(path)
    layers = dxf.scaled_entities(dxf.layered_entities(model, opts.get("layers")), 1.0 / sidecar.UNIT_MM[units])
    if ctx is not None and any(e.get("type") == "point" for ents in layers.values() for e in ents):
        ctx.warn("W_ATTRIBUTES_LOST", "SVG files cannot store sketch points; they were left out", lost=["points"])
    text, count, _view = svg_text(layers, units)
    data = text.encode("ascii")
    atomic_write_bytes(path, data)
    side = None
    if bool(opts.get("sidecar", True)):  # the digest of the entities in user units, as read_svg takes it
        digest = _digest(_entities(_document(data), 1.0, 1.0))
        side = sidecar.write_record_file(path, dxf.record_2d(model, digest, units))
    return {"bytes": len(data), "entities": int(count), "sidecar": side}


# --- reading -----------------------------------------------------------------------------------------------------------


def _length(text: str | None) -> tuple[float | None, str]:
    if not text:
        return None, ""
    m = re.fullmatch(r"\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([a-z%]*)\s*", text)
    if not m:
        return None, ""
    return float(m.group(1)), m.group(2)


def _transform(text: str | None) -> np.ndarray:
    """The 3x3 affine matrix of an SVG transform attribute."""
    m = np.eye(3)
    if not text:
        return m
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", text):
        v = [float(x) for x in _NUM.findall(args)]
        t = np.eye(3)
        if name == "matrix" and len(v) == 6:
            t[:2, :] = [[v[0], v[2], v[4]], [v[1], v[3], v[5]]]
        elif name == "translate" and v:
            t[0, 2], t[1, 2] = v[0], v[1] if len(v) > 1 else 0.0
        elif name == "scale" and v:
            t[0, 0], t[1, 1] = v[0], v[1] if len(v) > 1 else v[0]
        elif name == "rotate" and v:
            a = math.radians(v[0])
            r = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
            if len(v) == 3:
                t = (
                    np.array([[1, 0, v[1]], [0, 1, v[2]], [0, 0, 1]])
                    @ r
                    @ np.array([[1, 0, -v[1]], [0, 1, -v[2]], [0, 0, 1]])
                )
            else:
                t = r
        elif name == "skewX" and v:
            t[0, 1] = math.tan(math.radians(v[0]))
        elif name == "skewY" and v:
            t[1, 0] = math.tan(math.radians(v[0]))
        m = m @ t
    return m


class _Builder:
    """Collects entities in model coordinates (mm, y up) through the current SVG transform."""

    def __init__(self, base: np.ndarray, scale: float) -> None:
        self.base = base  # SVG user units -> model mm (incl. the y flip)
        self.scale = scale
        self.layers: dict[str, list[dict[str, Any]]] = {}
        self.ids: dict[str, Any] = {}  # id -> element, for <use>
        self.skipped: list[str] = []  # elements with no geometry this reader reads (image, ...)

    def pts(self, m: np.ndarray, p: np.ndarray) -> np.ndarray:
        full = self.base @ m
        q = np.asarray(p, dtype=float).reshape(-1, 2)
        return q @ full[:2, :2].T + full[:2, 2]

    def similarity(self, m: np.ndarray) -> float | None:
        """The uniform scale of base @ m when it keeps circles (a similarity), else None."""
        a = (self.base @ m)[:2, :2]
        g = a.T @ a
        s2 = (g[0, 0] + g[1, 1]) / 2.0
        if s2 <= 0 or abs(g[0, 0] - g[1, 1]) > 1e-9 * s2 or abs(g[0, 1]) > 1e-9 * s2:
            return None
        return math.sqrt(s2)

    def add(self, layer: str, e: dict[str, Any]) -> None:
        self.layers.setdefault(layer, []).append(e)

    def polyline(self, layer: str, m: np.ndarray, p: np.ndarray, closed: bool) -> None:
        q = self.pts(m, p)
        if closed and len(q) > 2 and np.allclose(q[0], q[-1]):
            q = q[:-1]
        if len(q) >= 2:
            self.add(layer, {"type": "polyline", "pts": q.tolist(), "closed": bool(closed)})

    def circle(self, layer: str, m: np.ndarray, c: tuple[float, float], r: float) -> None:
        s = self.similarity(m)
        if s is None:
            ang = np.linspace(0.0, 2 * math.pi, 73)[:-1]
            self.polyline(layer, m, np.column_stack([c[0] + r * np.cos(ang), c[1] + r * np.sin(ang)]), True)
            return
        cc = self.pts(m, np.array([c]))[0]
        self.add(layer, {"type": "circle", "c": cc.tolist(), "r": r * s})

    def arc(self, layer: str, m: np.ndarray, c: np.ndarray, r: float, t0: float, dt: float) -> None:
        """An arc in SVG user space: centre c, radius r, from angle t0 (rad) over dt (rad, signed)."""
        s = self.similarity(m)
        ts = np.array([t0, t0 + dt / 2.0, t0 + dt])
        p = np.column_stack([c[0] + r * np.cos(ts), c[1] + r * np.sin(ts)])
        if s is None or abs(dt) >= 2 * math.pi - 1e-12:
            n = max(8, math.ceil(abs(dt) / math.radians(5)))
            tt = t0 + dt * np.linspace(0.0, 1.0, n + 1)
            self.polyline(layer, m, np.column_stack([c[0] + r * np.cos(tt), c[1] + r * np.sin(tt)]), False)
            return
        q = self.pts(m, p)
        cc = self.pts(m, np.array([c]))[0]
        a = [math.degrees(math.atan2(y - cc[1], x - cc[0])) for x, y in q]
        a0, amid, a1 = (dxf._norm_deg(v) for v in a)
        # counter-clockwise from a0 to a1 when the midpoint lies on that way round, else from a1 to a0
        if (amid - a0) % 360.0 <= (a1 - a0) % 360.0:
            self.add(layer, {"type": "arc", "c": cc.tolist(), "r": r * s, "a0_deg": a0, "a1_deg": a1})
        else:
            self.add(layer, {"type": "arc", "c": cc.tolist(), "r": r * s, "a0_deg": a1, "a1_deg": a0})


def _arc_center(
    x1: float, y1: float, rx: float, ry: float, phi: float, fa: int, fs: int, x2: float, y2: float
) -> tuple[np.ndarray, float, float, float, float] | None:
    """SVG endpoint -> centre parameterisation (SVG 1.1 appendix F.6.5): (centre, rx, ry, theta1, dtheta) in
    radians; None for a degenerate arc (a straight line)."""
    if rx == 0 or ry == 0 or (x1 == x2 and y1 == y2):
        return None
    rx, ry = abs(rx), abs(ry)
    cp, sp = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2.0, (y1 - y2) / 2.0
    x1p, y1p = cp * dx + sp * dy, -sp * dx + cp * dy
    lam = (x1p / rx) ** 2 + (y1p / ry) ** 2
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    coef = math.sqrt(max(0.0, num / den)) if den > 0 else 0.0
    if fa == fs:
        coef = -coef
    cxp, cyp = coef * rx * y1p / ry, -coef * ry * x1p / rx
    cx = cp * cxp - sp * cyp + (x1 + x2) / 2.0
    cy = sp * cxp + cp * cyp + (y1 + y2) / 2.0

    def ang(ux: float, uy: float, vx: float, vy: float) -> float:
        return math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)

    t1 = ang(1.0, 0.0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dt = ang((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not fs and dt > 0:
        dt -= 2 * math.pi
    elif fs and dt < 0:
        dt += 2 * math.pi
    return np.array([cx, cy]), rx, ry, t1, dt


def _bezier(points: list[np.ndarray], n: int) -> np.ndarray:
    t = np.linspace(0.0, 1.0, n + 1)[:, None]
    if len(points) == 3:
        p0, p1, p2 = points
        return (1 - t) ** 2 * p0 + 2 * (1 - t) * t * p1 + t * t * p2
    p0, p1, p2, p3 = points
    return (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t * t * p2 + t**3 * p3


def _segments(points: list[np.ndarray], scale: float) -> int:
    length = sum(float(np.linalg.norm(b - a)) for a, b in itertools.pairwise(points)) * scale
    return max(4, min(256, math.ceil(math.sqrt(max(length, 1e-9) / _FLATTEN_MM))))


class _Scan:
    """SVG path data: commands, numbers and the one-character arc flags (minified data writes "0110 2" for the flags
    0, 1 and the number 10)."""

    def __init__(self, d: str) -> None:
        self.d = d
        self.i = 0

    def skip(self) -> None:
        while self.i < len(self.d) and (self.d[self.i].isspace() or self.d[self.i] == ","):
            self.i += 1

    def done(self) -> bool:
        self.skip()
        return self.i >= len(self.d)

    def command(self) -> str | None:
        self.skip()
        if self.i < len(self.d) and self.d[self.i] in _COMMANDS:
            self.i += 1
            return self.d[self.i - 1]
        return None

    def number(self) -> float:
        self.skip()
        found = _NUM.match(self.d, self.i)
        if found is None:
            raise ValueError(f"a number expected at character {self.i + 1}")
        self.i = found.end()
        return float(found.group(0))

    def flag(self) -> int:
        self.skip()
        if self.i < len(self.d) and self.d[self.i] in "01":
            self.i += 1
            return int(self.d[self.i - 1])
        raise ValueError(f"an arc flag (0 or 1) expected at character {self.i + 1}")


def _path(b: _Builder, layer: str, m: np.ndarray, d: str) -> None:
    scan = _Scan(d)
    cmd = ""
    cur = np.zeros(2)
    start = np.zeros(2)
    run: list[np.ndarray] = []  # straight points of the current polyline
    last_ctrl: np.ndarray | None = None
    last_cmd = ""

    def flush(closed: bool = False) -> None:
        nonlocal run
        if len(run) >= 2:
            b.polyline(layer, m, np.asarray(run), closed)
        run = []

    num = scan.number
    while not scan.done():
        given = scan.command()
        if given is not None:
            cmd = given
            if cmd in "Zz":
                if run and not np.allclose(run[-1], start):
                    run.append(start.copy())
                closed = len(run) > 2 and np.allclose(run[0], run[-1])
                flush(closed)
                cur = start.copy()
                last_cmd = "Z"
                continue
        if not cmd:
            raise CadError("E_MODEL_LOAD", "SVG path data must start with a command", _LOAD_FIX)
        if cmd in "Zz":
            raise CadError("E_MODEL_LOAD", "SVG path data has numbers after Z without a command", _LOAD_FIX)
        rel = cmd.islower()
        c = cmd.upper()
        try:
            if c == "M":
                flush()
                x, y = num(), num()
                cur = cur + [x, y] if rel else np.array([x, y])
                start = cur.copy()
                run = [cur.copy()]
                cmd = "l" if rel else "L"  # following pairs are line-tos
            elif c in "LHV":
                if c == "L":
                    x, y = num(), num()
                    nxt = cur + [x, y] if rel else np.array([x, y])
                elif c == "H":
                    x = num()
                    nxt = np.array([cur[0] + x if rel else x, cur[1]])
                else:
                    y = num()
                    nxt = np.array([cur[0], cur[1] + y if rel else y])
                if not run:
                    run = [cur.copy()]
                run.append(nxt)
                cur = nxt
            elif c in "CSQT":
                if c == "C":
                    pts = [np.array([num(), num()]) for _ in range(3)]
                elif c in "SQ":
                    pts = [np.array([num(), num()]) for _ in range(2)]
                else:
                    pts = [np.array([num(), num()])]
                if rel:
                    pts = [cur + p for p in pts]
                if c == "S":
                    first = 2 * cur - last_ctrl if last_ctrl is not None and last_cmd in "CS" else cur.copy()
                    pts = [first, *pts]
                elif c == "T":
                    first = 2 * cur - last_ctrl if last_ctrl is not None and last_cmd in "QT" else cur.copy()
                    pts = [first, *pts]
                ctrl = [cur.copy(), *pts]
                curve = _bezier(ctrl, _segments(ctrl, b.scale))
                if not run:
                    run = [cur.copy()]
                run.extend(curve[1:])
                last_ctrl = ctrl[-2]
                cur = ctrl[-1]
                last_cmd = c
                continue
            elif c == "A":
                rx, ry, phi = num(), num(), num()
                fa, fs = scan.flag(), scan.flag()
                x, y = num(), num()
                end = cur + [x, y] if rel else np.array([x, y])
                got = _arc_center(cur[0], cur[1], rx, ry, math.radians(phi), fa, fs, end[0], end[1])
                if got is None:
                    if not run:
                        run = [cur.copy()]
                    run.append(end)
                else:
                    centre, rxx, ryy, t1, dt = got
                    if abs(rxx - ryy) <= 1e-9 * max(rxx, ryy):
                        flush()
                        # t1 is measured in the frame rotated by phi; for a circle the world angle is t1 + phi
                        b.arc(layer, m, centre, rxx, t1 + math.radians(phi), dt)
                        run = [end.copy()]
                    else:
                        n = max(8, math.ceil(abs(dt) / math.radians(5)))
                        tt = t1 + dt * np.linspace(0.0, 1.0, n + 1)
                        cp, sp = math.cos(math.radians(phi)), math.sin(math.radians(phi))
                        ex = np.column_stack([rxx * np.cos(tt), ryy * np.sin(tt)])
                        pts2 = ex @ np.array([[cp, sp], [-sp, cp]]) + centre
                        if not run:
                            run = [cur.copy()]
                        run.extend(pts2[1:])
                cur = end
            else:
                raise CadError("E_MODEL_LOAD", f"unknown SVG path command {cmd!r}", _LOAD_FIX)
        except (IndexError, ValueError) as exc:
            raise CadError("E_MODEL_LOAD", f"bad SVG path data near command {cmd!r}: {exc}", _LOAD_FIX) from exc
        last_cmd = c
        last_ctrl = None
    flush()


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


_XLINK_NS = "http://www.w3.org/1999/xlink"
_NOT_GEOMETRY = ("defs", "metadata", "title", "desc", "style", "symbol", "clipPath", "mask", "marker", "pattern")
_SKIPPED = ("image", "foreignObject", "video", "audio", "iframe", "canvas")
_MAX_USE_DEPTH = 16


def _rect_path(x: float, y: float, w: float, h: float, rx: float, ry: float) -> str:
    """Path data of a rounded rectangle (SVG 1.1 rect: lines and four quarter arcs clockwise on screen, rx and ry
    clamped to half the size; edges of zero length are left out)."""
    rx, ry = min(rx, w / 2.0), min(ry, h / 2.0)
    arc = f"A {rx!r} {ry!r} 0 0 1"
    parts = [f"M {x + rx!r} {y!r}"]
    if w - 2 * rx > 1e-12 * w:
        parts.append(f"H {x + w - rx!r}")
    parts.append(f"{arc} {x + w!r} {y + ry!r}")
    if h - 2 * ry > 1e-12 * h:
        parts.append(f"V {y + h - ry!r}")
    parts.append(f"{arc} {x + w - rx!r} {y + h!r}")
    if w - 2 * rx > 1e-12 * w:
        parts.append(f"H {x + rx!r}")
    parts.append(f"{arc} {x!r} {y + h - ry!r}")
    if h - 2 * ry > 1e-12 * h:
        parts.append(f"V {y + ry!r}")
    parts.append(f"{arc} {x + rx!r} {y!r} Z")
    return " ".join(parts)


def _walk(b: _Builder, el: Any, m: np.ndarray, layer: str, depth: int, uses: tuple[str, ...] = ()) -> None:
    for child in el:
        tag = _local(child.tag)
        cm = m @ _transform(child.get("transform"))
        if tag == "g":
            name = layer
            if depth == 0:
                name = child.get(f"{{{INKSCAPE_NS}}}label") or child.get("id") or layer
            _walk(b, child, cm, name, depth + 1, uses)
            continue
        if tag in _NOT_GEOMETRY:
            continue
        if tag in _SKIPPED:
            b.skipped.append(tag)
            continue

        def f(key: str, default: float = 0.0, el: Any = child) -> float:
            v, _u = _length(el.get(key))
            return default if v is None else v

        if tag == "use":
            _use(b, child, cm, layer, depth, uses, f("x"), f("y"))
        elif tag == "line":
            b.polyline(layer, cm, np.array([[f("x1"), f("y1")], [f("x2"), f("y2")]]), False)
            ents = b.layers.get(layer, [])
            if ents and ents[-1]["type"] == "polyline" and len(ents[-1]["pts"]) == 2:
                last = ents.pop()
                ents.append({"type": "line", "p0": last["pts"][0], "p1": last["pts"][1]})
        elif tag in ("polyline", "polygon"):
            nums = [float(x) for x in _NUM.findall(child.get("points", ""))]
            pts = np.asarray(nums[: len(nums) // 2 * 2], dtype=float).reshape(-1, 2)
            b.polyline(layer, cm, pts, tag == "polygon")
        elif tag == "rect":
            x, y, w, h = f("x"), f("y"), f("width"), f("height")
            rx_v, _ = _length(child.get("rx"))
            ry_v, _ = _length(child.get("ry"))
            rx = rx_v if rx_v is not None and rx_v > 0 else (ry_v if ry_v is not None and ry_v > 0 else 0.0)
            ry = ry_v if ry_v is not None and ry_v > 0 else rx
            if w > 0 and h > 0:
                if rx > 0 and ry > 0:  # rounded corners: lines and quarter arcs (exact when rx = ry)
                    _path(b, layer, cm, _rect_path(x, y, w, h, rx, ry))
                else:
                    b.polyline(layer, cm, np.array([[x, y], [x + w, y], [x + w, y + h], [x, y + h]]), True)
        elif tag == "circle":
            r = f("r")
            if r > 0:
                b.circle(layer, cm, (f("cx"), f("cy")), r)
        elif tag == "ellipse":
            rx, ry = f("rx"), f("ry")
            if rx > 0 and ry > 0:
                if abs(rx - ry) <= 1e-12 * max(rx, ry):
                    b.circle(layer, cm, (f("cx"), f("cy")), rx)
                else:
                    ang = np.linspace(0.0, 2 * math.pi, 73)[:-1]
                    pts = np.column_stack([f("cx") + rx * np.cos(ang), f("cy") + ry * np.sin(ang)])
                    b.polyline(layer, cm, pts, True)
        elif tag == "path":
            _path(b, layer, cm, child.get("d", ""))
        elif tag == "text":
            text = "".join(child.itertext()).strip()
            if text:
                at = b.pts(cm, np.array([[f("x"), f("y")]]))[0]
                size, _u = _length(child.get("font-size"))
                s = b.similarity(cm) or 1.0
                b.add(layer, {"type": "text", "at": at.tolist(), "h_mm": (size or 16.0) * s, "s": text})
        else:
            _walk(b, child, cm, layer, depth + 1, uses)


def _use(
    b: _Builder, el: Any, cm: np.ndarray, layer: str, depth: int, uses: tuple[str, ...], x: float, y: float
) -> None:
    """A <use> of an element or symbol by id (href or xlink:href "#id"), moved by x, y after the use's transform;
    a missing target, an outside file or a loop is skipped (W_ATTRIBUTES_LOST names it)."""
    href = str(el.get("href") or el.get(f"{{{_XLINK_NS}}}href") or "")
    key = href[1:] if href.startswith("#") else ""
    target = b.ids.get(key) if key else None
    if target is None or key in uses or len(uses) >= _MAX_USE_DEPTH:
        b.skipped.append("use" if target is None else "use loop")
        return
    shifted = cm @ np.array([[1.0, 0.0, x], [0.0, 1.0, y], [0.0, 0.0, 1.0]])
    if _local(target.tag) == "symbol":
        _walk(b, target, shifted, layer, depth + 1, (*uses, key))
    else:
        _walk(b, [target], shifted, layer, depth + 1, (*uses, key))


_ABSOLUTE = {"mm": "mm", "cm": "cm", "in": "in", "pt": "pt", "pc": "pica"}  # SVG unit -> sidecar.UNIT_MM name


def _viewport(root: Any) -> tuple[float, float, str | None]:
    """(mm per user unit in x, in y, the absolute unit the document's size declares or None) from width, height,
    viewBox and preserveAspectRatio (SVG 1.1 7.8: meet by default, so the smaller scale; slice the larger; none
    scales each axis). Without a viewBox, or with a size in px, %, or no unit, user units are px at 96 dpi and the
    unit is None (assumed: W_UNITS_ASSUMED)."""
    px = _LENGTH_MM["px"]
    view = [float(v) for v in _NUM.findall(root.get("viewBox", ""))]
    width, wunit = _length(root.get("width"))
    height, hunit = _length(root.get("height"))
    unit = next((_ABSOLUTE[u] for u in (wunit, hunit) if u in _ABSOLUTE), None)
    if len(view) != 4 or view[2] <= 0 or view[3] <= 0:
        return px, px, None  # no viewBox: user units are px whatever the size says (often meant as mm: assumed)
    sx = width * _LENGTH_MM[wunit] / view[2] if width is not None and wunit in _LENGTH_MM and width > 0 else None
    sy = height * _LENGTH_MM[hunit] / view[3] if height is not None and hunit in _LENGTH_MM and height > 0 else None
    if sx is None and sy is None:
        return px, px, unit
    if sx is None or sy is None:
        s = sx if sx is not None else sy
        return float(s), float(s), unit  # type: ignore[arg-type]
    aspect = str(root.get("preserveAspectRatio", "")).split()
    if aspect and aspect[0] == "none":
        return sx, sy, unit
    s = max(sx, sy) if aspect[-1:] == ["slice"] else min(sx, sy)
    return s, s, unit


def _document(data: bytes) -> Any:
    from xml.etree import ElementTree as ET

    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise CadError("E_MODEL_LOAD", f"not a well-formed SVG ({exc})", _LOAD_FIX) from exc
    if _local(root.tag) != "svg":
        raise CadError("E_MODEL_LOAD", f"the root element is <{_local(root.tag)}>, not <svg>", _LOAD_FIX)
    return root


def _entities(
    root: Any, sx: float, sy: float, *, flatten: float | None = None, skipped: list[str] | None = None
) -> dict[str, list[dict[str, Any]]]:
    """layer -> entities (model frame, y up) with sx, sy mm (or file units) per user unit; flatten: mm per user unit
    for the curve sampling (default max(sx, sy))."""
    base = np.array([[sx, 0.0, 0.0], [0.0, -sy, 0.0], [0.0, 0.0, 1.0]])
    b = _Builder(base, flatten if flatten is not None else max(sx, sy))
    b.ids = {str(e.get("id")): e for e in root.iter() if e.get("id")}
    _walk(b, root, _transform(root.get("transform")), "SVG", 0)
    if skipped is not None:
        skipped.extend(b.skipped)
    return {k: v for k, v in b.layers.items() if v}


def parse_svg(data: bytes, *, units: str | None = None) -> tuple[dict[str, list[dict[str, Any]]], float]:
    """(layer -> entities in mm (model frame, y up), mm per user unit in x) of an SVG document; units= sets the user
    unit."""
    root = _document(data)
    if units:
        sx = sy = sidecar.UNIT_MM[units]
    else:
        sx, sy, _unit = _viewport(root)
    return _entities(root, sx, sy), sx


def _digest(layers: Mapping[str, Sequence[Mapping[str, Any]]]) -> str:
    """The record digest of an SVG: the entities in user units (the file's own numbers), so it does not depend on the
    unit the file is read in."""
    return dxf.entities_digest(layers)


@reader("svg", exts=(".svg",), produces=("sketch", "flat"), units="file")
def read_svg(path: Path, *, units: str | None = None, ctx: Ctx | None = None, **opts: Any) -> Model:
    """SVG -> sketch (one layer) or flat (one per top-level group): the unit from width/height and the viewBox (an
    absolute unit: mm, cm, in, pt, pc); px at 96 dpi with W_UNITS_ASSUMED when the size has none; true arcs and
    circles, curves as polylines at 0.01 mm; the sidecar restores the written model."""
    from cad_for_ai.lib.formats.meshfmt import _record_dep, provenance

    path = Path(path)
    name = sidecar.display_name(path)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise CadError("E_MODEL_LOAD", f"cannot read {name}: {exc.strerror}", "check the path") from exc
    record = sidecar.read_record_file(path)
    _record_dep(ctx, path)
    root = _document(data)
    sx, sy, declared = _viewport(root)
    skipped: list[str] = []
    user = _entities(root, 1.0, 1.0, flatten=max(sx, sy), skipped=skipped)
    if not user:
        raise CadError("E_MODEL_LOAD", f"{name} holds no shapes this reader understands", _LOAD_FIX)
    digest = _digest(user)
    ok = record is not None and record.get("digest") == digest
    rec_unit = sidecar.record_unit(record) if ok else None
    if units:
        over = declared if declared is not None and not math.isclose(sx, sidecar.UNIT_MM[units]) else None
        if over is None and declared is None and rec_unit is not None and rec_unit != units:
            over = rec_unit
        u = sidecar.Units(units, sidecar.UNIT_MM[units], "param", overrides=over, over_scale=sx if over else None)
        sx = sy = u.scale
    elif declared is not None:
        u = sidecar.Units(declared, sx, "svg_viewbox")
    elif rec_unit is not None:
        u = sidecar.Units(rec_unit, sidecar.UNIT_MM[rec_unit], "sidecar")
        sx = sy = u.scale
    else:
        stale = sidecar.record_unit(record) if record is not None and not ok else None
        u = sidecar.Units("px", sx, "assumed", True, stale=stale)
    sidecar.warn_assumed(ctx, name, u, what=f"px at 96 dpi, {sx:.6g} mm per user unit; pass units=, e.g. units=mm")
    if skipped and ctx is not None:
        lost = sorted(set(skipped))
        ctx.warn("W_ATTRIBUTES_LOST", f"{name}: skipped {', '.join(lost)} (no geometry this reader reads)", lost=lost)
    parsed_mm = dxf.scaled_entities(user, sx) if math.isclose(sx, sy) else _entities(root, sx, sy)
    meta = {
        "format": "svg",
        "source": name,
        "units_source": u.source,
        "scale_applied": float(sx),
        "_digest": digest,
    }
    return dxf.restore_2d(
        parsed_mm,
        record,
        as_kind=str(opts.get("as_kind", "auto")),
        meta=meta,
        provenance=provenance("svg", u),
        ctx=ctx,
        name=name,
        scale=float(sx),
    )


def info_svg(path: Path) -> dict[str, Any]:
    """io.info of an SVG: version, the absolute unit its size declares (None: px/unitless, read as px at 96 dpi),
    layers and shapes."""
    data = Path(path).read_bytes()
    root = _document(data)
    sx, sy, declared = _viewport(root)
    parsed = _entities(root, sx, sy)
    return {
        "version": root.get("version"),
        "units_declared": declared,
        "entities": sum(len(v) for v in parsed.values()),
        "objects": len(parsed),
    }
