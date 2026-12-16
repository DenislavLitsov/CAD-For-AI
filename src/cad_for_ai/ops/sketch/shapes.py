"""Shorthand sketch shapes (section 8.3): sketch.rect, sketch.circle, sketch.polygon, sketch.slot and sketch.text.

Each makes a sketch whose geometry is fixed by the parameters (solve status well, dof 0). Entities carry a "key", the
edge name extrusions give their side faces: rect n e s w (+ ne nw se sw corner arcs), circle c, slot s0 a0 s1 a1;
polygon sides are e0 .. e(n-1).
"""

from __future__ import annotations

import math
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Finding, Result
from cad_for_ai.core.types import Angle, NonNegLength, PlaneSpec, Point2, PosLength
from cad_for_ai.lib.sketch.diagnostics import FINDINGS

register_finding("SKETCH_SELF_INTERSECTION", **FINDINGS["SKETCH_SELF_INTERSECTION"])

_AREA = {
    "area_mm2": Metric("mm2", "enclosed area, exact for lines and arcs", priority=0),
    "perimeter_mm": Metric("mm", "outline length"),
}


def _line(eid: str, key: str, p0: tuple[float, float], p1: tuple[float, float]) -> dict[str, Any]:
    return {"id": eid, "type": "line", "p0": [p0[0], p0[1]], "p1": [p1[0], p1[1]], "key": key}


@op(
    "sketch.rect",
    version="1.0.0",
    produces="sketch",
    returns=_AREA,
    stability="stable",
    errors=("E_PARAM_RANGE",),
    keywords=("rectangle", "square", "rounded rectangle", "plate outline", "box profile"),
    validated_by=(
        "tests/ops/sketch/test_rect.py::test_rect_area",
        "tests/ops/sketch/test_rect.py::test_rounded_rect",
        "tests/ops/sketch/test_rect.py::test_radius_too_big",
    ),
    examples=[Example({"w_mm": 40, "h_mm": 20}, expect={"area_mm2": (800.0, 1e-6), "perimeter_mm": (120.0, 1e-6)})],
)
def rect(
    ctx: Ctx,
    w_mm: PosLength,
    h_mm: PosLength,
    center_mm: Point2 = (0, 0),
    corner_r_mm: NonNegLength = 0,
    plane: PlaneSpec = "xy",
) -> Result:
    """A rectangle (optionally with rounded corners); edge keys n e s w, corner arcs ne nw se sw.

    Args:
        w_mm: width along x.
        h_mm: height along y.
        center_mm: centre.
        corner_r_mm: corner radius, at most min(w, h) / 2 (up to 1e-6, the join tolerance: sharp corners).
        plane: xy, yz, xz, plane:z=5 or <model>::plane(<face>) (origin: face centroid).

    Notes:
        Edge keys n e s w (lines) and ne nw se sw (corner arcs) name extruded sides: side[n], side[ne] ...
    """
    from cad_for_ai.lib.sketch.entities import fixed_sketch, rect_entities
    from cad_for_ai.lib.sketch.profiles import summarise

    cx, cy = float(center_mm[0]), float(center_mm[1])
    r = float(corner_r_mm)
    limit = min(w_mm, h_mm) / 2.0
    if r > limit + 1e-12:
        raise CadError(
            "E_PARAM_RANGE",
            f"corner_r_mm {r:g} exceeds half the shorter side ({limit:g})",
            f"use corner_r_mm <= {limit:g}",
            param="corner_r_mm",
            retry={"corner_r_mm": limit},
        )
    r = min(r, limit)
    ents = rect_entities(w_mm, h_mm, cx, cy, r)
    sketch = fixed_sketch(ctx, plane, ents, param="w_mm")
    s = summarise(sketch.entities)
    return Result(
        data={"area_mm2": s.area_mm2, "perimeter_mm": s.perimeter_mm},
        models={"out": sketch},
        method="analytic",
        accuracy={"rel": 1e-12},
    )


@op(
    "sketch.circle",
    version="1.0.0",
    produces="sketch",
    returns=_AREA,
    stability="stable",
    keywords=("disc", "round", "hole outline", "circular profile"),
    validated_by=("tests/ops/sketch/test_circle.py::test_circle_area",),
    examples=[Example({"r_mm": 5}, expect={"area_mm2": (78.5398, 1e-4), "perimeter_mm": (31.4159, 1e-4)})],
)
def circle(ctx: Ctx, r_mm: PosLength, center_mm: Point2 = (0, 0), plane: PlaneSpec = "xy") -> Result:
    """A circle; edge key c.

    Args:
        r_mm: radius.
        center_mm: centre.
        plane: xy, yz, xz, plane:z=5 or <model>::plane(<face>) (origin: face centroid).
    """
    from cad_for_ai.lib.sketch.entities import fixed_sketch
    from cad_for_ai.lib.sketch.profiles import summarise

    ent = {"id": "e0", "type": "circle", "c": [float(center_mm[0]), float(center_mm[1])], "r": r_mm, "key": "c"}
    sketch = fixed_sketch(ctx, plane, [ent], param="r_mm")
    s = summarise(sketch.entities)
    return Result(
        data={"area_mm2": s.area_mm2, "perimeter_mm": s.perimeter_mm},
        models={"out": sketch},
        method="analytic",
        accuracy={"rel": 1e-12},
    )


@op(
    "sketch.polygon",
    version="1.0.0",
    produces="sketch",
    returns={
        **_AREA,
        "self_intersections": Metric("count", "points where sides cross or touch (0 for a simple outline)"),
    },
    stability="stable",
    errors=("E_PARAM_RANGE",),
    findings=("SKETCH_SELF_INTERSECTION",),
    keywords=("polyline", "outline", "points", "closed shape", "profile from points"),
    validated_by=(
        "tests/ops/sketch/test_polygon.py::test_cw_and_ccw",
        "tests/ops/sketch/test_polygon.py::test_bowtie",
        "tests/ops/sketch/test_polygon.py::test_open_polyline",
    ),
    examples=[
        Example({"points_mm": [[0, 0], [60, 0], [60, 40], [0, 40]]}, expect={"area_mm2": (2400.0, 1e-6)}),
    ],
)
def polygon(ctx: Ctx, points_mm: list[Point2], closed: bool = True, plane: PlaneSpec = "xy") -> Result:
    """A polygon (or an open polyline) through points; sides e0 .. e(n-1); either orientation.

    Args:
        points_mm: corner points in order (clockwise or counter-clockwise).
        closed: join the last point to the first.
        plane: xy, yz, xz, plane:z=5 or <model>::plane(<face>) (origin: face centroid).

    Notes:
        Distinct crossings use the even-odd fill of mesh.extrude, even closer than the 1e-6 mm endpoint tolerance.
        Retraced edges count once and can make the fill ambiguous. Check SKETCH_SELF_INTERSECTION and split
        crossing outlines into simple loops before part.extrude.
    """
    from cad_for_ai.lib.sketch.entities import fixed_sketch
    from cad_for_ai.lib.sketch.profiles import summarise

    pts = [(float(p[0]), float(p[1])) for p in points_mm]
    need = 3 if closed else 2
    if len(pts) < need:
        raise CadError(
            "E_PARAM_RANGE",
            f"a {'closed ' if closed else ''}polygon needs {need} points",
            "add points",
            param="points_mm",
        )
    if closed and math.dist(pts[0], pts[-1]) <= 1e-12:
        pts = pts[:-1]
    seq = [*pts, pts[0]] if closed else pts
    for k in range(len(seq) - 1):
        if math.dist(seq[k], seq[k + 1]) <= 1e-12:
            raise CadError(
                "E_PARAM_RANGE",
                f"points {k} and {(k + 1) % len(pts)} coincide",
                "remove the repeated point",
                param="points_mm",
            )
    ents = [_line(f"e{k}", f"e{k}", seq[k], seq[k + 1]) for k in range(len(seq) - 1)]
    for e in ents:
        e.pop("key")
    sketch = fixed_sketch(ctx, plane, ents, param="points_mm")
    s = summarise(sketch.entities)
    crossings = s.graph.crossings
    findings = [
        Finding(
            "SKETCH_SELF_INTERSECTION",
            "warn",
            at=tuple(float(v) for v in sketch.to_model(x)),  # type: ignore[arg-type]
            hint=s.graph.crossing_hint,
        )
        for x in crossings
    ]
    return Result(
        data={
            "area_mm2": s.area_mm2,
            "perimeter_mm": sum(math.dist(seq[k], seq[k + 1]) for k in range(len(seq) - 1)),
            "self_intersections": len(crossings),
        },
        findings=findings,
        models={"out": sketch},
        method="analytic",
        accuracy={"rel": 1e-12},
    )


@op(
    "sketch.slot",
    version="1.0.0",
    produces="sketch",
    returns=_AREA,
    stability="stable",
    errors=("E_PARAM_RANGE",),
    keywords=("obround", "stadium", "slotted hole", "elongated hole"),
    validated_by=("tests/ops/sketch/test_slot.py::test_slot_area", "tests/ops/sketch/test_slot.py::test_rotated"),
    examples=[Example({"length_mm": 30, "width_mm": 10}, expect={"area_mm2": (278.540, 1e-3)})],
)
def slot(
    ctx: Ctx,
    length_mm: PosLength,
    width_mm: PosLength,
    center_mm: Point2 = (0, 0),
    angle_deg: Angle = 0,
    plane: PlaneSpec = "xy",
) -> Result:
    """A slot (two half circles joined by straight sides); edge keys s0 a0 s1 a1.

    Args:
        length_mm: overall length, at least width_mm.
        width_mm: width (twice the end radius).
        center_mm: centre.
        angle_deg: direction of the length from +x, counter-clockwise.
        plane: xy, yz, xz, plane:z=5 or <model>::plane(<face>) (origin: face centroid).

    Notes:
        Edge keys s0 a0 s1 a1 (sides and end arcs) name extruded sides: side[s0], side[a0] ...
    """
    from cad_for_ai.lib.sketch.entities import fixed_sketch, slot_entities
    from cad_for_ai.lib.sketch.profiles import summarise

    if length_mm < width_mm - 1e-12:
        raise CadError(
            "E_PARAM_RANGE",
            f"length_mm {length_mm:g} is shorter than width_mm {width_mm:g} (length is overall)",
            "pass length_mm >= width_mm",
            param="length_mm",
            retry={"length_mm": width_mm},
        )
    ents = slot_entities(length_mm, width_mm, float(center_mm[0]), float(center_mm[1]), float(angle_deg))
    sketch = fixed_sketch(ctx, plane, ents, param="length_mm")
    s = summarise(sketch.entities)
    return Result(
        data={"area_mm2": s.area_mm2, "perimeter_mm": s.perimeter_mm},
        models={"out": sketch},
        method="analytic",
        accuracy={"rel": 1e-12},
    )


def _font(font: str) -> tuple[str, str | None, float]:
    """(build123d font name, font file or None, single-line stroke as a fraction of the size)."""
    if font in ("default", "singleline"):
        return "singleline", None, 0.1
    if font.lower().endswith((".ttf", ".otf", ".ttc")):
        return "", font, 0.0
    raise CadError(
        "E_PARAM_RANGE",
        f"font {font!r} is not available",
        "use font=default (the single-line font shipped with build123d) or the path of a .ttf/.otf file",
        param="font",
        allowed=["default", "<path>.ttf", "<path>.otf"],
    )


@op(
    "sketch.text",
    version="1.0.0",
    produces="sketch",
    returns={
        "width_mm": Metric("mm", "extent of the outlines along x", priority=0),
        "height_mm": Metric("mm", "extent of the outlines along y", priority=0),
        "area_mm2": Metric("mm2", "area of the glyph outlines (exact B-rep faces)", priority=0),
        "loops": Metric("count", "outline loops (outer and holes)"),
    },
    requires=("brep",),
    stability="stable",
    errors=("E_PARAM_RANGE", "E_GEOM_EMPTY", "E_DEP_MISSING", "E_MODEL_LOAD"),
    keywords=("lettering", "label", "engrave", "emboss", "font", "characters"),
    validated_by=("tests/ops/sketch/test_text.py::test_letter_i", "tests/ops/sketch/test_text.py::test_loops"),
    examples=[Example({"text": "I", "size_mm": 10}, expect={"area_mm2": (7.5854, 1e-3)})],
)
def text(ctx: Ctx, text: str, size_mm: PosLength, font: str = "default", plane: PlaneSpec = "xy") -> Result:
    """Text as closed outlines (centred on the origin) [brep].

    Args:
        text: the characters.
        size_mm: font size (em height) in mm.
        font: default (build123d's single-line font, Latin-1, stroked size_mm/10 wide) or a .ttf/.otf path.
        plane: xy, yz, xz, plane:z=5 or <model>::plane(<face>) (origin: face centroid).

    Notes:
        Outline edges are lines, arcs and splines (fit points at tess_tol_mm); area_mm2 is the exact face area.
    """
    from cad_for_ai.lib.sketch.entities import fixed_sketch, resolve_file, text_outlines

    ctx.require("brep")
    if not text.strip():
        raise CadError("E_PARAM_RANGE", "text is empty", "pass at least one visible character", param="text")
    name, path, stroke = _font(font)
    if path is not None:
        found = resolve_file(ctx, path)
        if not found.is_file():
            raise CadError("E_MODEL_LOAD", f"no font file {found.name}", "check the font path", param="font")
        path = str(found)
    tol = float(getattr(ctx.settings, "tess_tol_mm", 0.01))
    ents, area, loops, box = text_outlines(text, size_mm, name, path, stroke * size_mm, tol)
    sketch = fixed_sketch(ctx, plane, ents, param="text", text=text, font=font)
    return Result(
        data={"width_mm": box[2] - box[0], "height_mm": box[3] - box[1], "area_mm2": area, "loops": loops},
        models={"out": sketch},
        method="exact_brep",
        accuracy={"abs_mm": tol},
    )
