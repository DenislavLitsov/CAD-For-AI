"""Generate one deterministic vector page in physical paper coordinates."""

from __future__ import annotations

import io
import math
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result
from cad_for_ai.kernel.model import atomic_write_bytes
from cad_for_ai.lib.draw.sheet import PAPER, bounds, fit, place, width
from cad_for_ai.lib.sketch.entities import model_layers

_PT = 72 / 25.4
_INK = "#152836"
_NOTE = "#16635F"
_MUTED = "#526979"


def _string(s: str) -> str:
    try:
        s.encode("cp1252")
        if s.isprintable():
            return s
    except UnicodeEncodeError:
        pass
    raise CadError(
        "E_PARAM_RANGE",
        "drawing text outside the PDF font's character set",
        "use printable Windows-1252 labels",
        param="target",
    )


def _dimension(canvas: Any, entity: dict) -> None:
    x, y = entity["p0"]
    u, v = entity["p1"]
    length = math.hypot(u - x, v - y)
    h = max(1.7, min(float(entity.get("h_mm", 2.5)), 5))
    label = _string(entity.get("label") or f"{entity['value_mm']:.6g}")
    canvas.saveState()
    canvas.translate(x, y)
    canvas.rotate(math.degrees(math.atan2(v - y, u - x)))
    if length > 1e-10:
        canvas.line(0, 0, length, 0)
        head = min(h * 0.7, length / 4)
        for end, d in ((0, 1), (length, -1)):
            for sign in (-1, 1):
                canvas.line(end, 0, end + d * head, sign * head * 0.27)
    # Keep the text above the arrow and readable from the bottom or right.
    canvas.translate(length / 2, 0)
    if (u - x) < -1e-10 or (abs(u - x) <= 1e-10 and v < y):
        canvas.rotate(180)
    canvas.setFont("Helvetica", h)
    canvas.drawCentredString(0, h * 0.36, label)
    canvas.restoreState()


def _paint(canvas: Any, layers: dict) -> None:
    from reportlab.lib.colors import HexColor

    canvas.setLineJoin(1)
    canvas.setLineCap(1)
    # Use named layers so saved projects render identically after JSON sorting.
    for name in sorted(layers, key=lambda k: (not k.startswith("HIDDEN"), k)):
        hidden = name.startswith("HIDDEN")
        note = name in ("DIM", "GDT", "ANNOTATIONS", "TITLE", "CENTER")
        color = HexColor(_MUTED if hidden else _NOTE if note else _INK)
        canvas.setStrokeColor(color)
        canvas.setLineWidth(0.18 if hidden or note else 0.28 if name != "FRAME" else 0.4)
        canvas.setDash([2, 1.3] if hidden else [4, 1, 1, 1] if name == "CENTER" else [])
        for e in layers[name]:
            kind = e["type"]
            if kind == "line":
                canvas.line(*e["p0"], *e["p1"])
            elif kind in ("polyline", "spline"):
                points = e["pts"]
                path = canvas.beginPath()
                path.moveTo(*points[0])
                for p in points[1:]:
                    path.lineTo(*p)
                if e.get("closed"):
                    path.close()
                canvas.drawPath(path, stroke=1, fill=0)
            elif kind in ("circle", "arc"):
                x, y = e["c"]
                r = e["r"]
                if kind == "circle":
                    canvas.circle(x, y, r)
                else:
                    start = e["a0_deg"]
                    sweep = (e["a1_deg"] - start) % 360 or 360
                    canvas.arc(x - r, y - r, x + r, y + r, start, sweep)
            elif kind == "text":
                label = _string(str(e["s"]))
                canvas.setFillColor(
                    HexColor(_MUTED if e.get("role") == "caption" else _INK if name == "TITLE" else _NOTE)
                )
                canvas.setFont("Helvetica-Bold" if e.get("bold") else "Helvetica", e.get("h_mm", 2.5))
                canvas.drawString(*e["at"], label)
            elif kind == "dim":
                canvas.setFillColor(color)
                _dimension(canvas, e)
            elif kind == "point":
                canvas.circle(*e["p"], 0.25)


def export(ctx: Ctx, model: Any, path: str, size: str) -> Result:
    from reportlab.pdfgen.canvas import Canvas

    dest = ctx.workspace.path_in(path)
    if dest.suffix.lower() != ".pdf":
        raise CadError(
            "E_PARAM_RANGE", "PDF output requires a .pdf extension", "use a workspace path ending in .pdf", param="path"
        )
    layers = model_layers(model)
    box = bounds(layers)
    meta = model.meta
    if "paper" in meta:
        if meta["paper"] not in PAPER:
            raise CadError("E_MODEL_INVALID", "unrecognized drawing sheet", "regenerate the sheet")
        w, h = reversed(PAPER[meta["paper"]])
        if box[0] < 0 or box[1] < 0 or box[2] > w or box[3] > h:
            raise CadError("E_PARAM_RANGE", "drawing extends past the page", "regenerate the sheet")
        ratio = 1.0
    else:
        w, h = PAPER[size]
        ratio = min(1.0, fit(box, (w - 24, h - 24)))
        layers = place(layers, ratio, (w - ratio * (box[0] + box[2])) / 2, (h - ratio * (box[1] + box[3])) / 2)
    for group in layers.values():
        for item in group:
            if item["type"] == "dim":
                at = (item["p0"][0] + item["p1"][0]) / 2
                label = item.get("label") or f"{item['value_mm']:.6g}"
                if width(min(5.0, max(1.7, item.get("h_mm", 2.5))), label) > 2 * min(at, w - at):
                    raise CadError(
                        "E_PARAM_RANGE", "dimension label may be clipped", "use a larger sheet", param="target"
                    )
    buff = io.BytesIO()
    canvas = Canvas(buff, pagesize=(w * _PT, h * _PT), invariant=True, pageCompression=1)
    canvas.setCreator("CAD_For_AI")
    canvas.setTitle(_string(str(meta.get("title", "Technical drawing"))))
    canvas.scale(_PT, _PT)
    _paint(canvas, layers)
    canvas.showPage()
    canvas.save()
    payload = buff.getvalue()
    atomic_write_bytes(dest, payload)
    rel = ctx.workspace.rel(dest)
    return Result(
        data={"pages": 1, "page_mm": [w, h], "bytes": len(payload), "scale": float(meta.get("scale", 1.0)) * ratio},
        method="analytic",
        files={"out": rel},
        summary=f"1 page, {w} x {h} mm, vector PDF",
    )
