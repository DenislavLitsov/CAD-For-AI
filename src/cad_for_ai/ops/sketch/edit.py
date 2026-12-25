"""sketch.offset, sketch.fillet and sketch.boolean: exact 2D edits of sketch profiles (section 8.3)."""

from __future__ import annotations

import dataclasses
import math
from typing import TYPE_CHECKING, Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_error
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Length, PosLength, SketchIn
from cad_for_ai.lib.sketch.diagnostics import CODES

if TYPE_CHECKING:
    import numpy as np

    from cad_for_ai.kernel.sketch import SketchModel
    from cad_for_ai.lib.sketch.profiles import Region

register_error("W_SKETCH_POLYLINE", **CODES["W_SKETCH_POLYLINE"])


_SECOND = "b."  # in front of the source ids of the pieces of a second sketch


def _out(plane: Any, regions: list[Region], *sources: Any) -> SketchModel:
    """The sketch of the regions. Its entities are numbered anew: kernel.trace is told which one of the sources each came
    from (a corner arc from none), so that tags stay on their lines."""
    from cad_for_ai.kernel.sketch import SketchModel
    from cad_for_ai.kernel.trace import note_entities
    from cad_for_ai.lib.sketch.entities import FIXED, entity_names
    from cad_for_ai.lib.sketch.profiles import regions_to_entities

    out = SketchModel(plane=plane, entities=regions_to_entities(regions), solve=FIXED)
    came = [p.src for r in regions for loop in r.loops() for p in loop]
    notes = []
    for source, mark in zip(sources, ("", _SECOND)):
        names = {mark + eid: name for eid, name in entity_names(source).items()}
        notes.append((source, [(names[src], f"e{k}") for k, src in enumerate(came) if src in names]))
    note_entities(out, *notes)
    return out


def _area(regions: list[Region]) -> float:
    return float(sum(r.area() for r in regions))


def _profile_regions(model: Any, param: str = "sketch") -> tuple[list[Region], Any]:
    from cad_for_ai.lib.sketch.entities import model_entities
    from cad_for_ai.lib.sketch.profiles import regions_of

    ents, plane = model_entities(model)
    regions, graph = regions_of(ents)
    if not regions:
        if graph.open_ends:
            x, y = graph.open_ends[0]
            msg = f"{len(graph.open_ends)} open end(s), the first at ({x:.4g}, {y:.4g})"
            fix = "close the outline (sketch.info lists open ends)"
        else:
            msg = "its entities enclose no area (they only double back on each other)"
            fix = "draw a closed outline (sketch.info shows loops and crossings)"
        raise CadError("E_GEOM_EMPTY", f"{param} has no closed profile: {msg}", fix, param=param)
    return regions, plane


@op(
    "sketch.offset",
    version="1.0.0",
    produces="sketch",
    edits="sketch",
    accepts=("sketch", "flat"),
    returns={
        "area_mm2": Metric("mm2", "area after the offset", priority=0),
        "area_change_mm2": Metric("mm2", "area after minus area before", priority=0),
    },
    stability="stable",
    errors=("E_GEOM_EMPTY", "W_SKETCH_POLYLINE"),
    keywords=("grow", "shrink", "inset", "outset", "clearance", "wall", "buffer"),
    validated_by=(
        "tests/ops/sketch/test_offset.py::test_rect_round",
        "tests/ops/sketch/test_offset.py::test_joins",
        "tests/ops/sketch/test_offset.py::test_inward_and_holes",
    ),
    examples=[
        Example(
            {"sketch": "fixture:sketch_rect", "distance_mm": 2},
            expect={"area_mm2": (1052.566, 1e-3), "area_change_mm2": (252.566, 1e-3)},
            note="40 x 20 grown by 2, round corners: (40 + 4)(20 + 4) - 4 (4 - pi)",
        )
    ],
)
def offset(
    ctx: Ctx, sketch: SketchIn, distance_mm: Length, join: Literal["round", "miter", "square"] = "round"
) -> Result:
    """Grow (distance_mm > 0) or shrink (< 0) the closed profiles of a sketch, keeping true arcs.

    Args:
        sketch: the sketch (or flat: its CUT layer).
        distance_mm: offset distance; > 0 grows the material, < 0 shrinks it (holes move the other way).
        join: corner joins where the outline opens: round (arc), miter (sharp; cut at 5 d if longer), square (cut at d).
    """
    from cad_for_ai.lib.sketch.profiles import offset_regions

    model = ctx.load(sketch)
    regions, plane = _profile_regions(model)
    moved, exact = offset_regions(regions, distance_mm, join)
    if not exact:
        ctx.warn(
            "W_SKETCH_POLYLINE",
            "sketch.offset: the moved outline would cross itself or meet another loop (a part narrower than 2 x "
            "distance_mm pinches off); the result is polylines at tess_tol_mm",
        )
    if not moved:
        raise CadError(
            "E_GEOM_EMPTY",
            f"offsetting by {distance_mm:g} mm leaves nothing (the profile is narrower than {-2 * distance_mm:g} mm)",
            "use a smaller inward distance_mm",
            param="distance_mm",
        )
    before, after = _area(regions), _area(moved)
    return Result(
        data={"area_mm2": after, "area_change_mm2": after - before},
        models={"out": _out(plane, moved, model)},
        method="analytic" if exact else "tess",
        accuracy={"abs_mm": 1e-9 if exact else float(getattr(ctx.settings, "tess_tol_mm", 0.01))},
    )


def _vertex_points(model: Any, vertices: list[str]) -> list[tuple[float, float]]:
    from cad_for_ai.lib.sketch.entities import model_entities, named_points

    ents, _plane = model_entities(model)
    by_id = {str(e["id"]): e for e in ents}
    out = []
    for ref in vertices:
        eid, _, name = str(ref).partition(".")
        ent = by_id.get(eid)
        pts = named_points(ent) if ent is not None else {}
        if not name or name not in pts:
            raise CadError(
                "E_REF_NOT_FOUND",
                f"vertex {ref!r} is not a named point of the sketch",
                "name a corner as <entity id>.p0 or .p1 (sketch.info lists entities)",
                param="vertices",
            )
        out.append(pts[name])
    return out


@op(
    "sketch.fillet",
    version="1.0.0",
    produces="sketch",
    edits="sketch",
    accepts=("sketch", "flat"),
    returns={
        "area_mm2": Metric("mm2", "area after filleting", priority=0),
        "filleted": Metric("count", "corners rounded", priority=0),
    },
    stability="stable",
    errors=("E_GEOM_OP_FAILED", "E_GEOM_EMPTY", "E_REF_NOT_FOUND"),
    keywords=("round corners", "radius", "blend", "corner"),
    validated_by=(
        "tests/ops/sketch/test_fillet.py::test_all_corners",
        "tests/ops/sketch/test_fillet.py::test_one_vertex",
        "tests/ops/sketch/test_fillet.py::test_too_big",
    ),
    examples=[
        Example(
            {"sketch": "fixture:sketch_rect", "radius_mm": 2},
            expect={"area_mm2": (796.566, 1e-3), "filleted": (4, 0)},
        )
    ],
)
def fillet(ctx: Ctx, sketch: SketchIn, radius_mm: PosLength, vertices: list[str] | str = "all") -> Result:
    """Round the corners of closed profiles with tangent arcs of one radius.

    Args:
        sketch: the sketch (or flat: its CUT layer).
        radius_mm: fillet radius.
        vertices: all, or corners as named points: e0.p1 (the end of entity e0), a list or "e0.p1,e2.p0".
    """
    from cad_for_ai.lib.sketch.profiles import FilletFailure, fillet_loops, nest

    model = ctx.load(sketch)
    regions, plane = _profile_regions(model)
    picked = None
    if not (isinstance(vertices, str) and vertices.strip() == "all"):
        names = [v.strip() for v in vertices.split(",")] if isinstance(vertices, str) else [str(v) for v in vertices]
        picked = _vertex_points(model, [v for v in names if v])
    loops = [lp for r in regions for lp in r.loops()]
    try:
        new_loops, count, missing = fillet_loops(loops, radius_mm, picked)
    except FilletFailure as fail:
        retry = {"radius_mm": math.floor(fail.max_radius_mm * 1000) / 1000} if fail.max_radius_mm > 0 else None
        hint = f"use radius_mm <= {fail.max_radius_mm:.4g}" if fail.max_radius_mm > 0 else "use a smaller radius_mm"
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"radius_mm={radius_mm:g} does not fit at ({fail.at[0]:.4g}, {fail.at[1]:.4g})",
            hint,
            param="radius_mm",
            retry=retry,
        ) from None
    if missing:
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"{len(missing)} vertex(es) are not corners of a closed profile, e.g. ({missing[0][0]:.4g}, "
            f"{missing[0][1]:.4g})",
            "pick corners where two profile entities meet at an angle",
            param="vertices",
        )
    out = nest(new_loops)
    return Result(
        data={"area_mm2": _area(out), "filleted": count},
        models={"out": _out(plane, out, model)},
        method="analytic",
        accuracy={"abs_mm": 1e-9},
    )


def _second(regions: list[Region]) -> list[Region]:
    """The regions of a second sketch, so that its e1 can be told from the e1 of the first."""
    from cad_for_ai.lib.sketch.profiles import Region

    loops = [[[dataclasses.replace(p, src=_SECOND + p.src) for p in loop] for loop in r.loops()] for r in regions]
    return [Region(outer, holes) for outer, *holes in loops]


def _same_plane(pa: Any, pb: Any) -> np.ndarray | None:
    """A 3 x 3 map from b's plane coordinates (u, v, 1) to a's when both sketches lie on one plane, else None."""
    import numpy as np

    oa, xa, na = (np.asarray(v, dtype=float) for v in pa)
    ob, xb, nb = (np.asarray(v, dtype=float) for v in pb)
    if abs(abs(float(na @ nb)) - 1.0) > 1e-9 or abs(float((ob - oa) @ na)) > 1e-9:
        return None
    ya, yb = np.cross(na, xa), np.cross(nb, xb)
    m = np.eye(3)
    m[0, :2] = [xb @ xa, yb @ xa]
    m[1, :2] = [xb @ ya, yb @ ya]
    m[:2, 2] = [(ob - oa) @ xa, (ob - oa) @ ya]
    return m


def _moved(regions: list[Region], m: np.ndarray) -> list[Region]:
    import numpy as np

    from cad_for_ai.lib.sketch.entities import Prim
    from cad_for_ai.lib.sketch.profiles import nest

    def tp(p: tuple[float, float]) -> tuple[float, float]:
        q = m @ np.array([p[0], p[1], 1.0])
        return (float(q[0]), float(q[1]))

    flip = np.linalg.det(m[:2, :2]) < 0

    def mv(prim: Any) -> Any:
        if prim.kind == "line":
            return Prim("line", tp(prim.a), tp(prim.b), src=prim.src, key=prim.key)
        sweep = -prim.sweep if flip else prim.sweep
        return Prim("arc", tp(prim.a), tp(prim.b), tp(prim.c), prim.r, sweep, prim.src, prim.key)

    return nest([[mv(p) for p in lp] for r in regions for lp in r.loops()])


@op(
    "sketch.boolean",
    version="1.0.0",
    produces="sketch",
    edits="a",
    derives_when=("op", "intersect"),
    accepts=("sketch", "flat"),
    returns={
        "area_mm2": Metric("mm2", "area of the result", priority=0),
        "regions": Metric("count", "separate regions of the result", priority=0),
    },
    stability="stable",
    errors=("E_GEOM_EMPTY", "E_GEOM_OP_FAILED"),
    keywords=("union", "difference", "subtract", "intersection", "combine", "2d boolean"),
    validated_by=(
        "tests/ops/sketch/test_boolean.py::test_rect_and_circle",
        "tests/ops/sketch/test_boolean.py::test_lens",
        "tests/ops/sketch/test_boolean.py::test_other_plane",
    ),
    examples=[
        Example(
            {"a": "fixture:sketch_rect", "b": "fixture:sketch_circle:x_mm=20", "op": "union"},
            expect={"area_mm2": (839.270, 1e-3), "regions": (1, 0)},
            note="a r5 circle centred on the right edge adds half its area: 800 + 25 pi / 2",
        )
    ],
)
def boolean(ctx: Ctx, a: SketchIn, b: SketchIn, op: Literal["union", "cut", "intersect"]) -> Result:
    """Union, difference (a minus b) or intersection of two sketches' profiles on one plane.

    Args:
        a: first sketch (its plane is the result's).
        b: second sketch, on the same plane (any in-plane frame).
        op: union, cut or intersect.
    """
    import numpy as np

    from cad_for_ai.lib.sketch.profiles import boolean_regions

    ma, mb = ctx.load(a), ctx.load(b)
    ra, plane_a = _profile_regions(ma, "a")
    rb, plane_b = _profile_regions(mb, "b")
    m = _same_plane(plane_a, plane_b)
    if m is None:
        raise CadError(
            "E_GEOM_OP_FAILED",
            "the two sketches lie on different planes",
            "make b on a's plane (same plane= value)",
            param="b",
        )
    if not np.allclose(m, np.eye(3), atol=1e-12):
        rb = _moved(rb, m)
    out, _exact = boolean_regions(ra, _second(rb), op)
    if not out:
        why = "b covers all of a" if op == "cut" else "the profiles do not overlap"
        raise CadError(
            "E_GEOM_EMPTY",
            f"the {op} of the two profiles is empty: {why}",
            "move or resize one sketch (draw.dims style=overall gives each sketch's extents)",
            param="op",
        )
    return Result(
        data={"area_mm2": _area(out), "regions": len(out)},
        models={"out": _out(plane_a, out, ma, mb)},
        method="analytic",
        accuracy={"abs_mm": 1e-9},
    )
