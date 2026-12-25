"""Drawing coordinates use millimetres with a lower-left origin, including printed sheets."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result
from cad_for_ai.kernel.flat import FlatModel
from cad_for_ai.lib.draw.hlr import entity_bbox, move_entity
from cad_for_ai.lib.sketch.entities import model_layers, note_drawing

PAPER = {"A4": (210, 297), "A3": (297, 420), "A2": (420, 594), "A1": (594, 841), "A0": (841, 1189)}
SCALES = (50, 20, 10, 5, 2, 1, 0.5, 0.2, 0.1, 0.05, 0.02, 0.01, 0.005, 0.002, 0.001, 0.0005, 0.0002, 0.0001)


def line(a: Any, b: Any, **kw: Any) -> dict:
    return {"type": "line", "p0": list(a), "p1": list(b), **kw}


def rect(x: float, y: float, w: float, h: float) -> dict:
    return {"type": "polyline", "pts": [[x, y], [x + w, y], [x + w, y + h], [x, y + h]], "closed": True}


def text(x: float, y: float, h: float, s: str, **kw: Any) -> dict:
    return {"type": "text", "at": [x, y], "h_mm": h, "s": s, **kw}


def add(layers: dict, layer: str, entities: list) -> None:
    items = layers.setdefault(layer, [])
    n = max((int(e["id"][1:]) for e in items), default=-1) + 1
    items.extend({"id": f"e{i}", **entity} for i, entity in enumerate(entities, n))


def unframed(model: Any) -> tuple[dict, dict]:
    layers = model_layers(model)
    meta = dict(model.meta) if model.kind == "flat" else {}
    if "paper" in meta:
        raise CadError(
            "E_PARAM_CONFLICT",
            "drawing already placed on paper",
            "annotate the unframed drawing, then call draw.sheet",
            param="target",
        )
    return layers, meta


def drawn(model: Any, layers: dict, meta: dict, placed: np.ndarray | None = None) -> FlatModel:
    """The drawing with these layers, those of unframed(model) among them (placed: moved by this 4x4 matrix)."""
    out = FlatModel(layers=layers, meta=meta)
    note_drawing(out, model, placed=placed)
    return out


def width(h: float, s: str, bold: bool = False) -> float:
    from reportlab.pdfbase.pdfmetrics import stringWidth

    return float(stringWidth(s, "Helvetica-Bold" if bold else "Helvetica", h))


def bounds(layers: dict) -> tuple[float, float, float, float]:
    boxes = []
    for group in layers.values():
        for e in group:
            kind = e["type"]
            if kind == "text":
                x, y = e["at"]
                h = e.get("h_mm", 2.5)
                boxes.append((x, y - 0.3 * h, x + width(h, e["s"], e.get("bold", False)), y + h))
            elif kind == "point":
                x, y = e["p"]
                boxes.append((x - 0.3, y - 0.3, x + 0.3, y + 0.3))
            else:
                box = entity_bbox(e)
                if box is None:
                    raise CadError(
                        "E_PARAM_TYPE", f"unsupported drawing entity {kind!r}", "convert curves to lines or arcs"
                    )
                if kind == "dim":
                    expanded = e.get("h_mm", 2.5) * 1.7
                    x, y, u, v = box
                    box = (x - expanded, y - expanded, u + expanded, v + expanded)
                boxes.append(box)
    if not boxes:
        raise CadError("E_GEOM_EMPTY", "drawing is empty", "provide a drawing with at least one view", param="target")
    xs, ys, us, vs = zip(*boxes)
    return min(xs), min(ys), max(us), max(vs)


def place(layers: dict, factor: float, dx: float, dy: float) -> dict:
    def transform(entity: dict) -> dict:
        item = move_entity(entity, factor, dx, dy)
        if entity["type"] == "point":
            x, y = entity["p"]
            item["p"] = [factor * x + dx, factor * y + dy]
        if entity["type"] in ("text", "dim"):
            item["h_mm"] = factor * entity.get("h_mm", 2.5)
        return item

    return {key: [transform(e) for e in ents] for key, ents in layers.items()}


def fit(box: tuple, available: tuple) -> float:
    x, y, u, v = box
    limit = min(available[0] / max(u - x, 1e-12), available[1] / max(v - y, 1e-12))
    if not math.isfinite(limit) or max(u - x, v - y) < 1e-10:
        raise CadError("E_GEOM_EMPTY", "drawing has no extent", "check the view extents")
    return limit


def sheet(model: Any, size: str, title: str, scale: float | None) -> Result:
    layers, meta = unframed(model)
    w, h = reversed(PAPER[size])
    box = bounds(layers)
    old = float(meta.get("scale", 1.0))
    if not math.isfinite(old) or old <= 0:
        raise CadError("E_MODEL_INVALID", "invalid view scale", "regenerate the views")
    limit = fit(box, (w - 32, h - 56)) * old
    if scale is None:
        scale = next((x for x in SCALES if x <= limit + 1e-12), 0.0)
    if not 0 < scale <= limit + 1e-10:
        raise CadError(
            "E_PARAM_RANGE",
            f"drawing scale must be positive and at most {limit:.6g}",
            "omit scale or select a larger sheet",
            param="scale",
        )
    factor = scale / old
    dx = (w - factor * (box[0] + box[2])) / 2
    dy = (h + 24 - factor * (box[1] + box[3])) / 2
    layers = place(layers, factor, dx, dy)
    placed = np.diag([factor, factor, factor, 1.0])
    placed[:2, 3] = dx, dy
    for key in ("FRAME", "TITLE"):
        if key in layers:
            raise CadError(
                "E_PARAM_CONFLICT", f"the drawing already has a {key} layer", "remove the old sheet before framing"
            )
    label = title.strip() or "Untitled part"
    title_width = w - 136
    if not label.isprintable() or len(label) > 250:
        raise CadError("E_PARAM_RANGE", "invalid sheet title", "give a short, single-line title", param="title")
    font_size = min(5.2, title_width / max(width(1, label, True), 1))
    if font_size < 2.8:
        raise CadError(
            "E_PARAM_RANGE",
            "title does not fit the block",
            "shorten the title or increase the sheet size",
            param="title",
        )
    # Keep one quiet strip beneath the drawing for the document information.
    add(
        layers,
        "FRAME",
        [
            rect(10, 10, w - 20, h - 20),
            line((10, 32), (w - 10, 32)),
            *[line((x, 10), (x, 32)) for x in (w - 123, w - 80, w - 45)],
        ],
    )
    ratio = f"{scale:g}:1" if scale >= 1 else f"1:{1 / scale:g}"
    add(
        layers,
        "TITLE",
        [
            text(14, 25, 2.4, "CAD_FOR_AI    /    TECHNICAL DRAWING", role="caption", bold=True),
            text(14, 15, font_size, label, bold=True),
            text(w - 119, 25, 2.4, "SCALE", role="caption"),
            text(w - 119, 15, 4, ratio, bold=True),
            text(w - 76, 25, 2.4, "UNITS", role="caption"),
            text(w - 76, 15, 4, "mm", bold=True),
            text(w - 41, 25, 2.4, "SHEET", role="caption"),
            text(w - 41, 15, 4, f"{size}   1 / 1", bold=True),
        ],
    )
    if "views" in meta:
        views = {}
        for name, view in meta["views"].items():
            x, y = view["offset_mm"]
            views[name] = {**view, "offset_mm": [factor * x + dx, factor * y + dy]}
        meta["views"] = views
    meta.update(scale=scale, paper=size, paper_mm=[w, h], title=label)
    return Result(
        models={"out": drawn(model, layers, meta, placed)},
        data={"sheet_mm": [w, h], "scale": scale},
        method="analytic",
        summary=f"{size} landscape, {w} x {h} mm, scale {ratio}",
    )
