"""KiCad Edge.Cuts and IDF board sections into exact planar sketch entities."""

from __future__ import annotations

import math
import re
import shlex
from pathlib import Path

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result
from cad_for_ai.kernel.sketch import SketchModel, entity_loops
from cad_for_ai.lib.sketch.entities import FIXED, normalise_entities, slot_entities

_FIX = "provide one closed board perimeter with disjoint internal cutouts"
_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|;[^\n]*|[()]|[^\s();"]+|\s+|.', re.DOTALL)


def _bad(message: str) -> CadError:
    return CadError("E_MODEL_LOAD", message, _FIX, param="path")


def _number(value):
    v = float(value)
    if not math.isfinite(v) or abs(v) > 1.0e7:
        raise _bad("invalid board coordinate")
    return v


def _tree(text):
    top = []
    stack = [top]
    for count, m in enumerate(_TOKEN.finditer(text)):
        if count > 2_000_000 or len(stack) > 128:
            raise CadError(
                "E_TOO_LARGE", "board syntax budget exceeded", "export a reduced board with only mechanical geometry"
            )
        token = m[0]
        if token.startswith(";") or token.isspace():
            continue
        if token == "(":
            node = []
            stack[-1].append(node)
            stack.append(node)
        elif token == ")":
            if len(stack) == 1:
                raise _bad("unmatched closing parenthesis")
            stack.pop()
        else:
            if token == '"':
                raise _bad("unterminated quoted string")
            stack[-1].append(token[1:-1] if token.startswith('"') else token)
    if len(stack) != 1 or len(top) != 1 or not top[0] or top[0][0] != "kicad_pcb":
        raise _bad("invalid KiCad board file")
    return top[0]


def _children(node):
    return [child for child in node[1:] if isinstance(child, list) and child]


def _tag(node, key, default=()):
    for child in _children(node):
        if child[0] == key:
            return child[1:]
    return default


def _rotate(xy, angle):
    x, y = xy
    a = math.radians(angle)
    return np.array([x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)])


def _circle(center, r):
    if not 0 < r < 1e6:
        raise _bad("invalid drill or circle")
    return {"type": "circle", "c": list(center), "r": r}


def _line(a, b):
    if math.dist(a, b) < 1e-8:
        raise _bad("zero-length board edge")
    return {"type": "line", "p0": list(a), "p1": list(b)}


def _arc(center, start, end, positive):
    a, b = (start, end) if positive else (end, start)

    def angle(p):
        return math.degrees(math.atan2(p[1] - center[1], p[0] - center[0])) % 360

    return {"type": "arc", "c": list(center), "r": math.dist(start, center), "a0_deg": angle(a), "a1_deg": angle(b)}


def _arc3(a, b, c):
    u, v = b - a, c - a
    cross = float(u[0] * v[1] - u[1] * v[0])
    if abs(cross) < 1e-10:
        raise _bad("arc points are collinear")
    center = a + np.linalg.solve(2 * np.array([u, v]), np.array([u @ u, v @ v]))
    return _arc(center, a, c, cross > 0)


def _bezier(points):
    if len(points) != 4:
        raise _bad("a cubic edge needs four control points")
    emitted = [points[0].tolist()]
    stack = [points]
    while stack:
        a, b, c, d = stack.pop()
        if len(emitted) > 10000:
            raise CadError("E_TOO_LARGE", "excessively complex curve", "simplify Edge.Cuts")
        # A Bezier curve stays in the convex hull of its control points.
        if max(np.linalg.norm(b - (2 * a + d) / 3), np.linalg.norm(c - (a + 2 * d) / 3)) <= 0.01:
            emitted.append(d.tolist())
        else:
            p, q, r = (a + b) / 2, (b + c) / 2, (c + d) / 2
            left, right = (p + q) / 2, (q + r) / 2
            mid = (left + right) / 2
            stack.extend([(mid, right, r, d), (a, p, left, mid)])
    return {"type": "polyline", "pts": emitted, "closed": False}


def _kicad(text, drills, vias):
    board = _tree(text)
    general = next((x for x in _children(board) if x[0] == "general"), [])
    thickness = _tag(general, "thickness")
    t = _number(thickness[0]) if thickness else None
    shapes = []
    approx = False
    cuts = False

    def add(node, origin, rotate):
        nonlocal approx, cuts
        tag = node[0]

        def point(pair):
            return origin + _rotate([_number(pair[0]), _number(pair[1])], rotate)

        if (tag == "pad" and drills) or (tag == "via" and vias):
            drilled = _tag(node, "drill")
            if not drilled:
                return
            at = _tag(node, "at")
            anchor = point(at)
            a = -_number(at[2]) if len(at) > 2 else rotate
            offset = _tag(["drill", *drilled], "offset")
            if offset:
                anchor += _rotate([_number(v) for v in offset[:2]], a)
            if drilled[0] == "oval":
                x, y = (_number(v) for v in drilled[1:3])
                if min(x, y) <= 0:
                    raise _bad("invalid slot dimensions")
                if abs(x - y) < 1e-8:
                    shapes.append(_circle(anchor, x / 2))
                else:
                    for part in slot_entities(max(x, y), min(x, y), *anchor, a + (90 if y > x else 0)):
                        shapes.append({k: v for k, v in part.items() if k not in ("id", "key")})
            else:
                shapes.append(_circle(anchor, _number(drilled[0]) / 2))
            return
        if _tag(node, "layer") != ["Edge.Cuts"]:
            return
        kind = tag.split("_", 1)[-1]
        if kind in ("text", "text_box"):
            return
        cuts = True
        if kind in ("poly", "curve"):
            pts = [point(v[1:]) for v in _tag(node, "pts") if v[0] == "xy"]
            if kind == "curve":
                approx = True
                shapes.append(_bezier(pts))
            else:
                shapes.append({"type": "polyline", "pts": [p.tolist() for p in pts], "closed": True})
        elif kind == "circle":
            center = point(_tag(node, "center"))
            shapes.append(_circle(center, math.dist(center, point(_tag(node, "end")))))
        elif kind in ("line", "rect", "arc"):
            start, end = _tag(node, "start"), _tag(node, "end")
            p, q = point(start), point(end)
            if kind == "rect":
                corners = [p, point([end[0], start[1]]), q, point([start[0], end[1]])]
                shapes.append({"type": "polyline", "pts": [u.tolist() for u in corners], "closed": True})
            elif kind == "line":
                shapes.append(_line(p, q))
            elif _tag(node, "mid"):
                shapes.append(_arc3(p, point(_tag(node, "mid")), q))
            else:
                angle = _number(_tag(node, "angle")[0])
                shapes.append(_arc(p, q, p + _rotate(q - p, angle), angle > 0))
        else:
            raise _bad(f"unsupported Edge.Cuts object {tag!r}")

    for obj in _children(board):
        if obj[0] in ("footprint", "module"):
            at = _tag(obj, "at", (0, 0))
            base = np.asarray([_number(at[0]), _number(at[1])])
            angle = -_number(at[2]) if len(at) > 2 else 0.0
            for child in _children(obj):
                if child[0] == "pad" or child[0].startswith("fp_"):
                    add(child, base, angle)
        elif obj[0].startswith("gr_") or obj[0] == "via":
            add(obj, np.zeros(2), 0.0)
    if not cuts:
        raise _bad("missing KiCad Edge.Cuts perimeter")
    return t, shapes, approx


def _idf(text, drills):
    sections = {}
    current = None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("."):
            key = stripped.split()[0].upper()
            if key.startswith(".END_"):
                current = None
            else:
                current = key
                sections[key] = []
        elif current in (".HEADER", ".BOARD_OUTLINE", ".DRILLED_HOLES"):
            sections[current].append(shlex.split(stripped))
    header = sections[".HEADER"]
    if len(header) < 2 or header[0][0].upper() != "BOARD_FILE":
        raise _bad("expected an IDF board header")
    unit = header[1][-1].upper()
    if unit not in ("MM", "THOU"):
        raise _bad("expected MM or THOU units")
    scale = 1 if unit == "MM" else 0.0254
    lines = sections[".BOARD_OUTLINE"]
    thickness = _number(lines[0][0]) * scale
    groups = {}
    for row in lines[1:]:
        number = int(row[0])
        groups.setdefault(number, []).append((np.array([_number(row[1]), _number(row[2])]) * scale, _number(row[3])))
    if 0 not in groups:
        raise _bad("no outer IDF loop")
    output = []
    for group in groups.values():
        first = group[0][0]
        if len(group) == 2 and abs(group[1][1]) == 360:
            output.append(_circle(first, math.dist(first, group[1][0])))
            continue
        if len(group) < 3 or math.dist(first, group[-1][0]) > 1e-6:
            raise _bad("unclosed IDF boundary")
        previous = first
        for pt, sweep in group[1:]:
            if abs(sweep) < 1e-9:
                output.append(_line(previous, pt))
            elif abs(sweep) < 360 and math.dist(previous, pt) > 1e-8:
                x, y = pt - previous
                centre = (pt + previous) / 2 + np.array([-y, x]) / (2 * math.tan(math.radians(sweep) / 2))
                output.append(_arc(centre, previous, pt, sweep > 0))
            else:
                raise _bad("invalid IDF arc")
            previous = pt
    if drills:
        for record in sections.get(".DRILLED_HOLES", []):
            d, x, y = (_number(v) * scale for v in record[:3])
            output.append(_circle((x, y), d / 2))
    return thickness, output, False


def _flip(entity):
    def point(p):
        return [p[0], -p[1]]

    item = entity.copy()
    for key in ("p0", "p1", "c"):
        if key in item:
            item[key] = point(item[key])
    if item["type"] == "arc":
        item["a0_deg"], item["a1_deg"] = -item["a1_deg"], -item["a0_deg"]
    if "pts" in item:
        item["pts"] = [point(p) for p in item["pts"]]
    return item


def board(ctx: Ctx, path: str, drills: bool, vias: bool, flip: bool) -> Result:
    from shapely import Polygon

    file = Path(ctx.workspace.file_path(path))
    if not file.is_file():
        raise CadError("E_REF_NOT_FOUND", "board file missing", "check path", param="path")
    ext = file.suffix.lower()
    if ext not in (".kicad_pcb", ".emn", ".idf"):
        raise CadError("E_PARAM_RANGE", "unsupported board format", "use .kicad_pcb, .emn or .idf", param="path")
    if file.stat().st_size > 64 * 1024**2:
        raise CadError("E_TOO_LARGE", "board file exceeds 64 MiB", "export a reduced mechanical outline")
    ctx.file_dep(file)
    try:
        text = file.read_text(encoding="utf-8-sig")
        kind = "kicad" if ext == ".kicad_pcb" else "idf"
        t, raw, approx = _kicad(text, drills, vias) if kind == "kicad" else _idf(text, drills)
    except CadError:
        raise
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError, np.linalg.LinAlgError) as err:
        raise _bad("malformed board file") from err
    if t is not None and t <= 0:
        raise _bad("invalid board thickness")
    # Identical pad and drawing circles refer to the same hole.
    entities = []
    circles = set()
    for e in raw:
        if e["type"] == "circle":
            key = tuple(round(float(x), 7) for x in (*e["c"], e["r"]))
            if key in circles:
                continue
            circles.add(key)
        entities.append(_flip(e) if flip else e)
    if not entities:
        raise CadError("E_GEOM_EMPTY", "no board outline", _FIX)
    if len(entities) > 10000:
        raise CadError("E_TOO_LARGE", "too many board entities", "exclude drills or vias or simplify the outline")
    if sum(math.sqrt(e.get("r", 0.0) / 0.01) for e in entities) > 1_000_000:
        raise CadError("E_TOO_LARGE", "complex board curves", "simplify the curves")
    sketch = SketchModel(
        entities=normalise_entities(entities, param="path"), solve=FIXED, meta={"format": kind, "thickness_mm": t}
    )
    loops, opened = entity_loops(sketch.entities)
    if opened or not loops:
        raise _bad("unclosed board perimeter")
    if any(not Polygon(pts).is_valid for pts, _ in loops):
        raise _bad("self-intersecting outline")
    profiles = sketch.profiles()
    if len(profiles) != 1:
        raise _bad("more than one board or a cutout outside its perimeter")
    region = profiles[0]
    if not Polygon(region.outer, region.holes).is_valid or region.area_mm2 <= 0:
        raise _bad("cutout crosses a board boundary")
    if approx:
        ctx.warn("W_ESTIMATE", "cubic Bezier edges use chords within 0.01 mm of the curve")
    return Result(
        models={"out": sketch},
        data={
            "area_mm2": float(region.area_mm2),
            "holes": len(region.holes),
            "outline_mm": region.outer.tolist(),
            "thickness_mm": t,
            "format": kind,
            "entities": len(entities),
        },
        method="tess" if approx else "analytic",
        accuracy={"abs_mm": 0.01 if approx else 1e-6},
        summary=f"{kind} board, {region.area_mm2:.7g} mm2 net area, {len(region.holes)} internal openings",
    )
