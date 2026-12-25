"""draw.kerf: kerf compensation of a 2D cut layer for laser, plasma or water-jet cutting (section 8.3)."""

from __future__ import annotations

import re

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_error, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Finding, Result
from cad_for_ai.core.types import FlatIn, PosLength
from cad_for_ai.lib.sketch.diagnostics import CODES, FINDINGS

_LAYER = re.compile(r"[A-Z][A-Za-z0-9_]*")
register_error("W_SKETCH_POLYLINE", **CODES["W_SKETCH_POLYLINE"])
for _code in ("SKETCH_KERF_HOLE_LOST", "SKETCH_KERF_GAP"):
    register_finding(_code, **FINDINGS[_code])


@op(
    "draw.kerf",
    version="1.0.0",
    produces="flat",
    derives="target",
    accepts=("flat", "sketch"),
    returns={
        "area_change_mm2": Metric("mm2", "area inside the tool paths minus the part's area", priority=0),
        "contours_outer": Metric("count", "tool paths around parts (moved out by kerf/2)"),
        "contours_inner": Metric("count", "tool paths inside holes (moved in by kerf/2)"),
        "area_mm2": Metric("mm2", "area inside the compensated tool paths", priority=0),
    },
    stability="stable",
    errors=("E_GEOM_EMPTY", "E_REF_NOT_FOUND", "E_PARAM_TYPE", "W_SKETCH_POLYLINE"),
    findings=("SKETCH_KERF_HOLE_LOST", "SKETCH_KERF_GAP"),
    keywords=("laser", "cnc cutting", "tool path", "compensation", "offset", "waterjet", "plasma"),
    validated_by=(
        "tests/ops/draw/test_kerf.py::test_square",
        "tests/ops/draw/test_kerf.py::test_hole_shrinks",
        "tests/ops/draw/test_kerf.py::test_open_contour",
        "tests/ops/draw/test_kerf.py::test_close_contours_keep_their_paths",
    ),
    examples=[
        Example(
            {"target": "fixture:flat_square", "kerf_mm": 0.2},
            expect={"area_mm2": (2520.031, 1e-3), "area_change_mm2": (20.031, 1e-3)},
            note="a^2 + 2 a k + pi k^2 / 4 for a 50 mm square",
        )
    ],
)
def kerf(ctx: Ctx, target: FlatIn, kerf_mm: PosLength, layer: str = "CUT") -> Result:
    """Kerf-compensate a cut layer: outlines out, holes in by kerf_mm / 2, round corners.

    Args:
        target: a flat (or a sketch: its profiles).
        kerf_mm: width of material the cut removes.
        layer: the layer to compensate (replaced by the tool path).

    Notes:
        Each contour gets its own path: contours closer than the kerf overlap (SKETCH_KERF_GAP); a hole narrower
        than the kerf is left out (SKETCH_KERF_HOLE_LOST).
    """
    from cad_for_ai.kernel.flat import FlatModel
    from cad_for_ai.lib.draw.kerf import kerf_paths, open_contour_error, replace_layer
    from cad_for_ai.lib.sketch.entities import model_layers, note_drawing, prims_to_entities
    from cad_for_ai.lib.sketch.profiles import regions_of

    if not _LAYER.fullmatch(layer):
        raise CadError("E_PARAM_TYPE", f"layer {layer!r} is not a layer name", "use CUT", param="layer")
    model = ctx.load(target)
    layers = model_layers(model)
    if layer not in layers:
        raise CadError(
            "E_REF_NOT_FOUND",
            f"no layer {layer} in the drawing",
            "pick one of the layers in allowed",
            param="layer",
            allowed=sorted(layers),
        )
    ents = [e for e in layers[layer] if e.get("type") in ("line", "arc", "circle", "polyline", "spline")]
    regions, graph = regions_of(ents)
    if graph.open_ends:
        raise open_contour_error(graph.open_ends, layer)
    if not regions:
        raise CadError(
            "E_GEOM_EMPTY",
            f"layer {layer} has no closed contour that encloses area",
            "draw closed contours (sketch.info lists loops and crossings)",
            param="target",
        )
    paths = kerf_paths(regions, kerf_mm / 2.0)
    before = float(sum(r.area() for r in regions))
    after = paths.area()
    meta = dict(model.meta) if model.kind == "flat" else {}
    cut = prims_to_entities([*paths.outer, *paths.inner])
    flat = FlatModel(layers=replace_layer(layers, layer, cut), meta={**meta, "kerf_mm": kerf_mm})
    came = [p.src for loop in (*paths.outer, *paths.inner) for p in loop]
    front = f"{layer}/" if model.kind == "flat" else ""
    kept = [f"{name}/{e['id']}" for name, others in layers.items() if name != layer for e in others]
    note_drawing(flat, model, [*((front + src, f"{layer}/e{k}") for k, src in enumerate(came)), *zip(kept, kept)])
    outer, inner = len(paths.outer), len(paths.inner)
    if not paths.exact:
        ctx.warn(
            "W_SKETCH_POLYLINE",
            "draw.kerf: a contour has a slot or neck narrower than the kerf; its tool path is polylines at 0.01 mm",
        )
    findings = [
        Finding(
            "SKETCH_KERF_HOLE_LOST",
            "warn",
            at=(at[0], at[1], 0.0),
            size=width,
            hint="a hole narrower than the kerf cannot be cut: widen it or use a finer cut",
        )
        for at, width in paths.lost
    ]
    findings += [
        Finding(
            "SKETCH_KERF_GAP",
            "warn",
            at=(at[0], at[1], 0.0),
            size=gap,
            hint="contours closer than the kerf: the strip between them is cut away",
        )
        for at, gap in paths.overlaps
    ]
    return Result(
        data={"area_change_mm2": after - before, "contours_outer": outer, "contours_inner": inner, "area_mm2": after},
        findings=findings,
        models={"out": flat},
        method="analytic" if paths.exact else "tess",
        accuracy={"abs_mm": 1e-9 if paths.exact else 0.01},
        summary=f"kerf {kerf_mm:g} mm: {outer} outer, {inner} inner contour(s); area {after:.6g} mm2 "
        f"({after - before:+.6g})"[:160],
    )
