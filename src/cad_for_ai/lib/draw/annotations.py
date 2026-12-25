"""Dimension axis-aligned plates and place named tolerance controls beside a drawing."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Check, Result
from cad_for_ai.kernel.gdt import control
from cad_for_ai.lib.draw.dims import dimension, view_groups
from cad_for_ai.lib.draw.hlr import bbox_of
from cad_for_ai.lib.draw.sheet import add, bounds, drawn, line, rect, text, unframed, width


def _schedule(layers: dict, meta: dict) -> tuple[float, float, float]:
    x0, y0, x1, y1 = bounds(layers)
    if "schedule" in meta:
        return tuple(meta["schedule"])
    h = max(x1 - x0, y1 - y0) / 46
    if h <= 1e-10:
        raise CadError("E_GEOM_EMPTY", "drawing has no extent", "check the view extents")
    return x1 + 6 * h, y1 - h, h


def _features(solid: Any) -> tuple[np.ndarray, np.ndarray, list, list, bool]:
    lo, hi = np.asarray(solid.bbox())
    center = (lo + hi) / 2
    sizes = hi - lo
    depth = sizes[2]
    known = True
    holes = []
    radii = []
    volume = float(np.prod(sizes))
    for i in range(len(solid.faces())):
        prop = solid.face_props(i)
        if prop.type == "plane":
            axis = np.argmax(np.abs(prop.normal))
            c = prop.centroid_mm[axis]
            if abs(prop.normal[axis]) < 1 - 1e-9 or min(abs(c - lo[axis]), abs(c - hi[axis])) > 1e-6:
                known = False
            continue
        if prop.type != "cyl" or abs(prop.axis[2]) < 1 - 1e-9:
            known = False
            continue
        r = prop.radius_mm
        x, y = np.asarray(prop.axis_point_mm)[:2] - center[:2]
        ref = prop.name or f"face {i}"
        if prop.convex is False and math.isclose(prop.area_mm2, 2 * math.pi * r * depth, rel_tol=1e-7):
            holes.append((float(x), float(y), float(2 * r), ref))
            volume -= math.pi * r * r * depth
        elif (
            prop.convex
            and math.isclose(prop.area_mm2, math.pi * r * depth / 2, rel_tol=1e-7)
            and abs(abs(x) + r - sizes[0] / 2) < 1e-6
            and abs(abs(y) + r - sizes[1] / 2) < 1e-6
        ):
            radii.append((float(x), float(y), float(r), ref))
            volume -= (1 - math.pi / 4) * r**2 * depth
        else:
            known = False
    known &= math.isclose(volume, float(solid.b3d().volume), rel_tol=1e-7)
    return sizes, center, sorted(holes), sorted(radii), known


def _source(target: Any, solid: Any) -> tuple[dict, dict]:
    layers, meta = unframed(target)
    version = solid.version_hash()
    if meta.get("source_hash", version) != version:
        raise CadError(
            "E_PARAM_CONFLICT",
            "drawing refers to a different source revision",
            "regenerate the views from this model",
            param="model",
        )
    meta["source_hash"] = version
    return layers, meta


def auto_dims(target: Any, solid: Any) -> Result:
    layers, meta = _source(target, solid)
    # Called again, because its plain name means the dimensioned drawing after the first call: it stays as it is.
    done = bool(meta.get("auto_dimensions"))
    sizes, center, holes, radii, known = _features(solid)
    if len(holes) + len(radii) > 500:
        raise CadError("E_TOO_LARGE", "too many dimensions", "dimension groups of up to 500 features")
    scale = float(meta.get("scale", 1.0))
    groups = view_groups(layers)
    key = "top" if "top" in groups else "CUT" if "CUT" in groups else "VISIBLE" if "VISIBLE" in groups else None
    box = bbox_of(groups[key]["visible"]) if key else None
    if box is None or not np.allclose([box[2] - box[0], box[3] - box[1]], sizes[:2] * scale, rtol=1e-6, atol=1e-6):
        raise CadError(
            "E_PARAM_CONFLICT",
            "drawing has no matching XY projection",
            "use draw.views with top for this model",
            param="target",
        )
    x0, y0, x1, y1 = box
    midx, midy = (x0 + x1) / 2, (y0 + y1) / 2
    view = {k: v for k, v in layers.items() if k == key or k == "VISIBLE_" + key}
    hole_rows, _ = dimension(view, "holes", scale)
    circles = [r for r in hole_rows if r["kind"] == "diameter"]
    for x, y, d, _ in holes:
        if not any(
            abs(item["value_mm"] - d) < 1e-5 and math.dist(item["at_mm"], (midx + x * scale, midy + y * scale)) < 1e-5
            for item in circles
        ):
            known = False
    known &= len(circles) == len(holes)
    sx, y, h = _schedule(layers, meta)
    values = [
        {"kind": "width", "value_mm": float(sizes[0]), "ref": "x"},
        {"kind": "height", "value_mm": float(sizes[1]), "ref": "y"},
    ]
    baseline = y0 - 4 * h
    left = x0 - 4 * h
    add(
        layers,
        "DIM",
        [
            line((x0, y0 - h * 0.25), (x0, baseline - h * 0.5)),
            line((x1, y0 - h * 0.25), (x1, baseline - h * 0.5)),
            line((x0 - h * 0.25, y0), (left - h * 0.5, y0)),
            line((x0 - h * 0.25, y1), (left - h * 0.5, y1)),
            {"type": "dim", "p0": [x0, baseline], "p1": [x1, baseline], "h_mm": h, "value_mm": float(sizes[0])},
            {"type": "dim", "p0": [left, y0], "p1": [left, y1], "h_mm": h, "value_mm": float(sizes[1])},
        ],
    )
    table = [text(sx, y, h, "PART DIMENSIONS   /   mm", bold=True), line((sx, y - h * 0.7), (sx + 27 * h, y - h * 0.7))]
    y -= 2.55 * h
    table.append(text(sx, y, h, f"Overall     {sizes[0]:.6g} x {sizes[1]:.6g} x {sizes[2]:.6g}"))
    y -= 2 * h
    if holes:
        table.append(text(sx, y, h * 0.85, "THROUGH HOLES   /   FROM CENTRE", bold=True))
        y -= 1.8 * h
        for offset, caption in zip((0, 5, 13, 20), ("ID", "DIA", "X", "Y")):
            table.append(text(sx + offset * h, y, h * 0.85, caption, bold=True))
        y -= 1.8 * h
    identifiers = {}
    for i, (x, dy, d, ref) in enumerate(holes, 1):
        identifiers[ref] = f"H{i}"
        for kind, value in (("diameter", d), ("x", x), ("y", dy)):
            values.append({"kind": kind, "value_mm": value, "ref": ref})
        for offset, s in zip((0, 5, 13, 20), (f"H{i}", f"{d:.6g}", f"{x:.6g}", f"{dy:.6g}")):
            table.append(text(sx + offset * h, y, h, s))
        y -= 1.8 * h
        a, b = midx + x * scale, midy + dy * scale
        r = d * scale / 2
        add(layers, "CENTER", [line((a - r - h, b), (a + r + h, b)), line((a, b - r - h), (a, b + r + h))])
        label = f"H{i}"
        font = h * 0.82
        label_width = width(font, label, True)
        if r > math.hypot(label_width + 0.65 * h, font + 0.6 * h):
            table.append(text(a + 0.38 * h, b + 0.35 * h, font, label, bold=True))
        else:
            # Put the ID outside a small hole when there is room on the plate.
            for sxn, syn in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
                px = a + sxn * (r + 0.35 * h) - (label_width if sxn < 0 else 0)
                py = b + syn * (r + 0.35 * h) - (font if syn < 0 else 0)
                if (
                    px > x0 + h * 0.5
                    and px + label_width < x1 - h * 0.5
                    and py > y0 + h * 0.5
                    and py + font < y1 - h * 0.5
                ):
                    if any(
                        math.dist((px + label_width / 2, py + font / 2), (midx + cx * scale, midy + cy * scale))
                        < diam * scale / 2 + max(label_width, font)
                        for cx, cy, diam, _ in holes
                    ):
                        continue
                    table.append(text(px, py, font, label, bold=True))
                    break
    values.append({"kind": "thickness", "value_mm": float(sizes[2]), "ref": "z"})
    if radii:
        table.append(text(sx, y - h * 0.2, h * 0.85, "CORNER RADII", bold=True))
        y -= 2 * h
        for x, dy, r, ref in radii:
            values.append({"kind": "radius", "value_mm": r, "ref": ref})
        if len(radii) == 4 and math.isclose(radii[0][2], radii[-1][2]) and len({round(r[2], 8) for r in radii}) == 1:
            table.append(text(sx, y, h, f"4 x R{radii[0][2]:.6g}"))
            y -= 1.8 * h
        else:
            for x, dy, r, ref in radii:
                corner = ("Upper" if dy > 0 else "Lower") + (" right" if x > 0 else " left")
                table.append(text(sx, y, h, f"{corner}   R{r:.6g}"))
                y -= 1.8 * h
    if not known:
        table.append(text(sx, y, h, "Partial dimensions", bold=True))
        y -= 1.8 * h
    add(layers, "ANNOTATIONS", table)
    meta.update(
        auto_dimensions=True, hole_ids=identifiers, schedule=[sx, y - 1.6 * h, h], dimension_origin_mm=center.tolist()
    )
    return Result(
        models={"out": target if done else drawn(target, layers, meta)},
        note="the drawing had them already" if done else None,
        data={"dims": values, "fully_dimensioned": bool(known)},
        checks=[
            Check(
                "draw.fully_dimensioned",
                bool(known),
                True,
                "==",
                sev="warn",
                why="the dimensions rebuild the volume of the part, and the view shows every hole",
            )
        ],
        verdict=None if known else "incomplete",
        method="exact_brep",
        accuracy={"abs_mm": 1e-6},
        summary=f"{len(values)} dimensions, {len(holes)} through holes, "
        + ("complete plate" if known else "partial coverage"),
    )


def _symbol(kind: str, x: float, y: float, h: float) -> list:
    def point(dx, dy):
        return [x + dx * h, y + dy * h]

    if kind == "flatness":
        return [
            {
                "type": "polyline",
                "closed": True,
                "pts": [point(-0.95, -0.5), point(0.5, -0.5), point(0.95, 0.5), point(-0.5, 0.5)],
            }
        ]
    if kind == "parallelism":
        return [line(point(d - 0.34, -0.7), point(d + 0.34, 0.7)) for d in (-0.37, 0.37)]
    return [
        {"type": "circle", "r": 0.6 * h, "c": [x, y]},
        line(point(-0.98, 0), point(0.98, 0)),
        line(point(0, -0.98), point(0, 0.98)),
    ]


def frames(ctx: Ctx, target: Any, solid: Any, requests: list[dict]) -> Result:
    if not 1 <= len(requests) <= 100:
        raise CadError("E_PARAM_RANGE", "invalid frame count", "supply one to 100 frames", param="frames")
    layers, meta = _source(target, solid)
    x, y, h = _schedule(layers, meta)
    table = [
        text(x, y, h, "GEOMETRIC TOLERANCES   /   mm", bold=True),
        line((x, y - h * 0.7), (x + 27 * h, y - h * 0.7)),
    ]
    rows = []
    y -= 2.5 * h
    datums = dict(meta.get("datum_letters", {}))
    for raw in requests:
        item = control(ctx, solid, raw, annotation=True)
        datum = item.datum
        if datum and datum not in datums:
            if len(datums) >= 26:
                raise CadError("E_TOO_LARGE", "too many datums", "use at most 26 datum letters")
            datums[datum] = chr(ord("A") + len(datums))
        label = f"{item.tolerance:.7g}"
        if item.kind == "position":
            label = "Ø " + label
        gap = max(6 * h, width(h, label) + 1.4 * h)
        n = 3 * h + gap
        end = n + (3 * h if datum else 0)
        table.extend(
            [
                rect(x, y - 1.3 * h, end, 2.6 * h),
                line((x + 3 * h, y - 1.3 * h), (x + 3 * h, y + 1.3 * h)),
                text(x + 3.65 * h, y - 0.34 * h, h, label),
                *_symbol(item.kind, x + 1.5 * h, y, h),
            ]
        )
        if datum:
            table.extend(
                [
                    line((x + n, y - 1.3 * h), (x + n, y + 1.3 * h)),
                    text(x + n + h, y - 0.34 * h, h, datums[datum], bold=True),
                ]
            )
        hole = meta.get("hole_ids", {}).get(item.ref)
        table.append(text(x + end + h, y - 0.34 * h, h, (hole + "  /  " if hole else "") + item.ref))
        rows.append({"kind": item.kind, "value_mm": item.tolerance, "ref": item.ref, "datum": datum})
        y -= 3.4 * h
    for name in sorted({r["datum"] for r in rows if r["datum"]}):
        table.extend(
            [
                rect(x, y - h, 2 * h, 2 * h),
                text(x + 0.54 * h, y - 0.34 * h, h, datums[name], bold=True),
                text(x + 3 * h, y - 0.34 * h, h, name),
            ]
        )
        y -= 2.5 * h
    add(layers, "GDT", table)
    meta.update(datum_letters=datums, schedule=[x, y - 1.6 * h, h], controls=[*meta.get("controls", []), *rows])
    return Result(
        models={"out": drawn(target, layers, meta)},
        data={"frames": rows},
        method="analytic",
        summary=f"{len(rows)} named geometric tolerance frames",
    )
