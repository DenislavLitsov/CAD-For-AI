"""gen.bracket: an L, T or corner bracket from part.extrude, part.fillet and part.hole (section 8.6)."""

from __future__ import annotations

from typing import Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import NonNegLength, PosLength
from cad_for_ai.lib.gen import bracket as lib

_NO_HOLES = ("", "none", "null", "no", "0")


@op(
    "gen.bracket",
    version="1.2.0",
    produces="brep",
    requires=("brep",),
    returns={
        "volume_mm3": Metric("mm3", "volume of the bracket", priority=0),
        "holes": Metric("count", "holes drilled", priority=0),
        "hole_d_mm": Metric("mm", "clearance diameter, null when undrilled"),
        "seat_limit_mm": Metric("mm", "largest seating diameter allowing 1 mm to adjacent edges on every leg"),
        "edge_margin_mm": Metric("mm", "smallest material margin around the hole or specified seat"),
        "hole_locations": Metric("table", "face reference and hole centre on the selected face", "table"),
    },
    cost="slow",
    stability="stable",
    errors=("E_PARAM_RANGE",),
    keywords=("angle bracket", "l bracket", "t bracket", "corner bracket", "gusset", "mounting", "shelf bracket"),
    validated_by=(
        "tests/integration/test_generated_mechanisms.py::test_reopened_bracket_bores_intersect_planned_hole_centres",
        "tests/ops/gen/test_bracket.py::test_l_bracket_calls_and_volume",
        "tests/ops/gen/test_bracket.py::test_t_and_corner_plans",
        "tests/ops/gen/test_bracket.py::test_holes_must_fit",
        "tests/ops/gen/test_bracket.py::test_bad_sizes",
        "tests/ops/gen/test_bracket.py::test_t_fillet_is_limited_by_the_flange",
        "tests/ops/gen/test_bracket.py::test_seat_margin_and_gusset_retry",
    ),
    examples=[
        Example(
            {
                "kind": "L",
                "thickness_mm": 3,
                "leg_a_mm": 30,
                "leg_b_mm": 40,
                "width_mm": 20,
                "holes": None,
                "fillet_mm": 0,
            },
            expect={"volume_mm3": (4020.0, 1e-3), "holes": (0, 0)},
            note="3 x 20 x (30 + 40 - 3) = 4020 mm3",
        ),
        Example(
            {"kind": "corner", "width_mm": 28, "holes": "M4", "seat_d_mm": 8},
            expect={"seat_limit_mm": (9, 1e-8), "edge_margin_mm": (1.5, 1e-8), "holes": (4, 0)},
            note="Check the seating footprint beside the central gusset before drilling.",
        ),
    ],
)
def bracket(
    ctx: Ctx,
    kind: Literal["L", "T", "corner"] = "L",
    thickness_mm: PosLength = 3,
    leg_a_mm: PosLength = 30,
    leg_b_mm: PosLength = 40,
    width_mm: PosLength = 20,
    holes: str | None = "M4",
    fillet_mm: NonNegLength = 2,
    hole_fit: Literal["fine", "medium", "coarse"] = "medium",
    seat_d_mm: PosLength | None = None,
) -> Result:
    """L, T or corner bracket with screw holes and an inner fillet (exact B-rep).

    Args:
        kind: L (two legs), T (a flange with a web) or corner (L with a gusset).
        thickness_mm: plate thickness.
        leg_a_mm: leg (or flange) length along x.
        leg_b_mm: leg (or web) height along z.
        width_mm: width along y.
        holes: screw size for clearance holes. Use null or none for an undrilled bracket.
        fillet_mm: radius of the inner corner fillets (0: none).
        hole_fit: clearance series passed to std.hole_spec and part.hole.
        seat_d_mm: optional outside diameter of the required head or washer footprint on each drilled face.

    Notes:
        Profile in x-z extruded along y; sides <feature>.side[<key>] (L: bottom end_a inner_a inner_b end_b back).
        Allow 1 mm between the hole or seating disk and nearby edges, including the fillet and gusset.
        The seat is a clearance check. No recess is cut and tool access is separate. Steps save as <feature>_tmp_*.
    """
    from cad_for_ai.kernel.sketch import SketchModel

    t, a, b, w = (float(v) for v in (thickness_mm, leg_a_mm, leg_b_mm, width_mm))
    size = None if holes is None or str(holes).strip().lower() in _NO_HOLES else str(holes).strip()
    f = float(fillet_mm or 0.0)
    if f and f >= min(a, b) - t:
        raise CadError(
            "E_PARAM_RANGE",
            f"fillet_mm {f:g} does not fit the inner corner (legs {a:g} and {b:g} less {t:g})",
            "use a smaller fillet_mm",
            param="fillet_mm",
        )
    hole_d = None
    if size is not None:
        spec = ctx.call("std.hole_spec", size=size, kind="clearance", fit=hole_fit)
        hole_d = spec.data.get("diameter_mm")
        if not isinstance(hole_d, (int, float)) or hole_d <= 0:
            raise CadError(
                "E_PARAM_RANGE",
                f"std.hole_spec gives no clearance hole for {size}",
                "pass a metric screw size such as M4, or holes=null",
                param="holes",
            )
    p = lib.plan(str(kind), t, a, b, w, f, None if hole_d is None else float(hole_d), seat_d_mm)
    feature = ctx.feature

    def step(op_name: str, name: str, **params: Any) -> Any:
        """A nested part op saved under a temporary name (its faces keep their feature's names)."""
        return ctx.call(op_name, save_as=f"{feature}_tmp_{name}", **params)

    n = len(p.points)
    entities = [
        {"id": f"e{i}", "type": "line", "p0": list(p.points[i]), "p1": list(p.points[(i + 1) % n]), "key": p.keys[i]}
        for i in range(n)
    ]
    profile = SketchModel(plane=((0.0, w, 0.0), (1.0, 0.0, 0.0), (0.0, -1.0, 0.0)), entities=entities)
    ctx.progress(0.1, "extruding the profile")
    res = step("part.extrude", "extrude", profile=profile, distance_mm=w, feature=feature)
    model = _out(res)
    volume = float(res.data.get("volume_mm3", p.volume_mm3))
    if f > 0:
        ctx.progress(0.4, "filleting the inner corner")
        edges = "+".join(f"{feature}.side[{k0}]^{feature}.side[{k1}]" for k0, k1 in p.fillet_edges)
        res = step("part.fillet", "fillet", model=model, edges=edges, radius_mm=f, feature=f"{feature}_fillet")
        model = _out(res)
        volume = float(res.data.get("volume_mm3", volume))
    if p.gusset is not None and p.gusset_y is not None:
        ctx.progress(0.6, "adding the gusset")
        y0, y1 = p.gusset_y
        g = p.gusset
        gents = [
            {"id": f"e{i}", "type": "line", "p0": list(g[i]), "p1": list(g[(i + 1) % 3]), "key": f"g{i}"}
            for i in range(3)
        ]
        gus = SketchModel(plane=((0.0, y1, 0.0), (1.0, 0.0, 0.0), (0.0, -1.0, 0.0)), entities=gents)
        res = step(
            "part.extrude",
            "gusset",
            profile=gus,
            distance_mm=y1 - y0,
            model=model,
            op="union",
            feature=f"{feature}_gusset",
        )
        model = _out(res)
        volume = float(res.data.get("volume_mm3", volume))
    drilled = 0
    if size is not None:
        ctx.progress(0.8, "drilling the holes")
        by_face: dict[str, list[list[float]]] = {}
        for key, point in p.holes:
            by_face.setdefault(key, []).append([float(c) for c in point])
        for key, points in by_face.items():
            res = step(
                "part.hole",
                f"holes_{key}",
                model=model,
                face=f"{feature}.side[{key}]",
                at_mm=points,
                spec=size,
                kind="simple",
                fit=hole_fit,
                feature=f"{feature}_holes",
            )
            model = _out(res)
            volume -= float(res.data.get("volume_removed_mm3", 0.0))
            drilled += int(res.data.get("holes", len(points)))
    if isinstance(model, str):
        model = ctx.load(model, "brep")
    bodies = len(model.solid_faces()) if hasattr(model, "solid_faces") else 1
    if bodies != 1:
        raise CadError(
            "E_PARAM_RANGE",
            f"the bracket came out as {bodies} bodies (holes or gusset cut it apart)",
            "use larger sizes, a smaller screw size, or holes=null",
            param="holes",
            retry={"holes": None},
        )
    return Result(
        data={
            "volume_mm3": volume,
            "holes": drilled,
            "hole_d_mm": hole_d,
            "seat_limit_mm": p.seat_limit_mm - 2 * lib.EDGE_MM if drilled else None,
            "edge_margin_mm": (p.seat_limit_mm - (seat_d_mm or hole_d)) / 2 if drilled else None,
            "hole_locations": {
                "cols": ["ref", "at_mm"],
                "rows": [[f"{feature}.side[{key}]", list(point)] for key, point in p.holes] if size is not None else [],
            },
        },
        models={"out": model},
        summary=f"{kind} bracket t{t:g} legs {a:g}/{b:g} w{w:g}: {volume:.1f} mm3, {drilled} holes",
        method="exact_brep",
        accuracy={"rel": 1e-6},
    )


def _out(res: Any) -> Any:
    found = res.models.get("out")
    if found is None:
        raise CadError("E_INTERNAL", "a part op returned no models.out", "report it")
    return found
