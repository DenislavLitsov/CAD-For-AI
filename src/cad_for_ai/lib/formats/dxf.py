"""DXF files (section 8.2) and the 2D helpers DXF and SVG share.

Writer: in-house DXF R2000 (AC1015) with handles and owners, the tables a CAD program expects (VPORT, LTYPE, LAYER,
STYLE, VIEW, UCS, APPID, DIMSTYLE, BLOCK_RECORD), LINE, ARC, CIRCLE, LWPOLYLINE, SPLINE (fit points), POINT and
TEXT on layers, $INSUNITS from units= (4 = mm), $EXTMIN/$EXTMAX from the exact extents. Sketch entities go to layer
SKETCH, flat entities to their own layers; `layers` renames layers (an empty name drops a layer). Dimensions of a
flat are written as a LINE and a TEXT.

Reader: ezdxf when it is importable (it comes with build123d): LINE, ARC, CIRCLE, LWPOLYLINE and POLYLINE (bulges
become arcs), SPLINE, ELLIPSE (as polylines), POINT, TEXT, MTEXT and INSERT (exploded); else the in-house subset
LINE, ARC, CIRCLE, LWPOLYLINE, POLYLINE, POINT, TEXT. Entities in a mirrored object coordinate system (extrusion
0,0,-1: ARC, CIRCLE, LWPOLYLINE and 2D POLYLINE) are converted to the world frame; zero-length polyline segments are
skipped. $INSUNITS of the file's own HEADER gives the unit (every AutoCAD code, 1-24); 0 or no HEADER means unitless:
mm with W_UNITS_ASSUMED. One layer gives a sketch, several a flat (as_kind= overrides).

Records: the sidecar of a DXF or SVG holds the written model itself (entity ids, constraints, dimensions, layers),
its tags and intents, and the digest of the entities as the file holds them (canonical: per entity its layer, type
and coordinates rounded to 1e-6, sorted). A matching digest restores the model exactly; a mismatch keeps the file's
entities with fresh ids and warns W_REF_UNSTABLE.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import reader, writer
from cad_for_ai.kernel.model import atomic_write_bytes
from cad_for_ai.lib.formats import sidecar

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.model import Model

__all__ = [
    "INSUNITS",
    "SKETCH_LAYER",
    "SKETCH_TYPES",
    "entities_digest",
    "entity_bbox",
    "info_dxf",
    "insunits_of",
    "layered_entities",
    "model_2d",
    "parse_dxf",
    "read_dxf",
    "restore_2d",
    "sketch_flat",
    "write_dxf",
]

SKETCH_LAYER = "SKETCH"
SKETCH_TYPES = ("line", "arc", "circle", "polyline", "spline", "point")
# $INSUNITS codes (AutoCAD; 0 = unitless) -> our units (sidecar.UNIT_MM), and back
INSUNITS: dict[int, str] = {
    1: "in",
    2: "ft",
    3: "mi",
    4: "mm",
    5: "cm",
    6: "m",
    7: "km",
    8: "uin",
    9: "mil",
    10: "yd",
    11: "angstrom",
    12: "nm",
    13: "um",
    14: "dm",
    15: "dam",
    16: "hm",
    17: "gigametre",
    18: "au",
    19: "light_year",
    20: "parsec",
    21: "us_ft",
    22: "us_in",
    23: "us_yd",
    24: "us_mi",
}
_INSUNITS_CODE = {v: k for k, v in INSUNITS.items()}
_INSUNITS_RE = re.compile(rb"\$INSUNITS[ \t]*\r?\n[ \t]*70[ \t]*\r?\n[ \t]*(-?\d+)")
_LAYER_RE = re.compile(r"[A-Z][A-Za-z0-9_]*")
_LOAD_FIX = "check that the file is a complete ASCII DXF"


# --- 2D helpers shared with SVG -----------------------------------------------------------------------------------------


def _norm_deg(a: float) -> float:
    a = math.fmod(float(a), 360.0)
    return a + 360.0 if a < 0 else (0.0 if a == 360.0 else a)


def _round(values: Iterable[float]) -> list[float]:
    return [round(float(v), 6) + 0.0 for v in values]


def entity_key(layer: str, e: Mapping[str, Any]) -> str:
    """The canonical key of one entity (digest of 2D records): layer, type and coordinates rounded to 1e-6."""
    t = e.get("type")
    if t == "line":
        nums = _round([*e["p0"], *e["p1"]])
    elif t == "arc":
        nums = _round([*e["c"], e["r"], _norm_deg(e["a0_deg"]), _norm_deg(e["a1_deg"])])
    elif t == "circle":
        nums = _round([*e["c"], e["r"]])
    elif t in ("polyline", "spline"):
        nums = _round(np.asarray(e.get("pts", []), dtype=float).reshape(-1))
        nums.append(1.0 if e.get("closed") else 0.0)
    elif t == "text":
        nums = _round([*e["at"], e.get("h_mm", 0.0)])
        return json.dumps([layer, t, nums, str(e.get("s", ""))], separators=(",", ":"))
    elif t == "point":
        nums = _round(e["p"])
    elif t == "dim":
        nums = _round([*e["p0"], *e["p1"], e.get("value_mm", 0.0)])
    else:
        nums = []
    return json.dumps([layer, t, nums], separators=(",", ":"))


def entities_digest(layers: Mapping[str, Sequence[Mapping[str, Any]]]) -> str:
    """sha256 of the sorted canonical entity keys of layered entities."""
    keys = sorted(entity_key(layer, e) for layer, ents in layers.items() for e in ents)
    return hashlib.sha256("\n".join(keys).encode("utf-8")).hexdigest()


def _arc_extremes(c: Sequence[float], r: float, a0: float, a1: float) -> list[tuple[float, float]]:
    a0, a1 = _norm_deg(a0), _norm_deg(a1)
    sweep = (a1 - a0) % 360.0 or 360.0
    pts = [
        (c[0] + r * math.cos(math.radians(a0)), c[1] + r * math.sin(math.radians(a0))),
        (c[0] + r * math.cos(math.radians(a0 + sweep)), c[1] + r * math.sin(math.radians(a0 + sweep))),
    ]
    for q in (0.0, 90.0, 180.0, 270.0):
        if (q - a0) % 360.0 <= sweep:
            pts.append((c[0] + r * math.cos(math.radians(q)), c[1] + r * math.sin(math.radians(q))))
    return pts


def entity_points(e: Mapping[str, Any]) -> list[tuple[float, float]]:
    """The points that bound an entity exactly (arc and circle extremes included)."""
    t = e.get("type")
    if t == "line":
        return [tuple(e["p0"]), tuple(e["p1"])]  # type: ignore[list-item]
    if t == "arc":
        return _arc_extremes(e["c"], float(e["r"]), float(e["a0_deg"]), float(e["a1_deg"]))
    if t == "circle":
        cx, cy = e["c"]
        r = float(e["r"])
        return [(cx - r, cy - r), (cx + r, cy + r)]
    if t in ("polyline", "spline"):
        return [tuple(p) for p in np.asarray(e.get("pts", []), dtype=float).reshape(-1, 2)]  # type: ignore[misc]
    if t == "text":
        return [tuple(e["at"])]  # type: ignore[list-item]
    if t == "point":
        return [tuple(e["p"])]  # type: ignore[list-item]
    if t == "dim":
        return [tuple(e["p0"]), tuple(e["p1"])]  # type: ignore[list-item]
    return []


def entity_bbox(entities: Iterable[Mapping[str, Any]]) -> tuple[float, float, float, float] | None:
    """(xmin, ymin, xmax, ymax) of entities, exact for arcs and circles; None without geometry."""
    pts = [p for e in entities for p in entity_points(e)]
    if not pts:
        return None
    a = np.asarray(pts, dtype=float)
    lo, hi = a.min(axis=0), a.max(axis=0)
    return float(lo[0]) + 0.0, float(lo[1]) + 0.0, float(hi[0]) + 0.0, float(hi[1]) + 0.0


def layered_entities(model: Model, rename: Mapping[str, str] | None = None) -> dict[str, list[dict[str, Any]]]:
    """Layer -> entities of a sketch (layer SKETCH) or flat, renamed by `rename` (old -> new layer name; an empty
    name drops a layer). A key that names no layer of the model is E_PARAM_RANGE (param layers) with the layers in
    allowed: a misspelt rename must not write the original names silently."""
    if model.kind == "sketch":
        src = {SKETCH_LAYER: [dict(e) for e in model.entities if not e.get("construction")]}  # type: ignore[attr-defined]
    elif model.kind == "flat":
        src = {k: [dict(e) for e in v] for k, v in model.layers.items()}  # type: ignore[attr-defined]
    else:
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"DXF and SVG files hold 2D sketches and flats, not a {model.kind}",
            "make a 2D view first: draw.views, draw.section or measure.section",
        )
    unknown = sorted(k for k in (rename or {}) if k not in src)
    if unknown:
        import difflib

        close = [m for k in unknown for m in difflib.get_close_matches(k, list(src), n=2, cutoff=0.5)]
        raise CadError(
            "E_PARAM_RANGE",
            f"layers= renames {', '.join(repr(k) for k in unknown[:3])}, which the {model.kind} does not have",
            "key layers= by the model's layer names (old -> new; an empty new name drops the layer)",
            param="layers",
            allowed=sorted(src),
            did_you_mean=close[:3],
        )
    out: dict[str, list[dict[str, Any]]] = {}
    for layer, ents in src.items():
        target = (rename or {}).get(layer, layer)
        if not target:
            continue
        out.setdefault(str(target), []).extend(ents)
    return out


def sanitize_layer(name: str, taken: set[str]) -> str:
    """A flat layer name [A-Z][A-Za-z0-9_]* from any layer name (originals are kept in meta.layer_names)."""
    text = re.sub(r"[^A-Za-z0-9_]", "_", str(name)) or "L"
    if not text[0].isalpha():
        text = "L" + text
    text = text[0].upper() + text[1:]
    base = text[:64]
    out, k = base, 2
    while out in taken:
        out = f"{base}_{k}"
        k += 1
    taken.add(out)
    return out


def model_2d(
    layers: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    as_kind: str,
    meta: Mapping[str, Any],
    provenance: Any = None,
) -> Model:
    """A sketch (one layer, or as_kind=sketch: geometric entities of every layer) or a flat (several layers, or
    as_kind=flat) from parsed layered entities; ids e0, e1, ... in file order."""
    from cad_for_ai.kernel.flat import FlatModel
    from cad_for_ai.kernel.sketch import SketchModel

    used = {k: list(v) for k, v in layers.items() if v}
    kind = as_kind if as_kind in ("sketch", "flat") else ("sketch" if len(used) <= 1 else "flat")
    if kind == "sketch":
        ents = []
        for ents_of in used.values():
            for e in ents_of:
                if e.get("type") in SKETCH_TYPES:
                    ents.append({**dict(e), "id": f"e{len(ents)}"})
        return SketchModel(entities=ents, meta=dict(meta), provenance=provenance)
    taken: set[str] = set()
    out: dict[str, list[dict[str, Any]]] = {}
    originals: dict[str, str] = {}
    for layer, ents_of in used.items():
        name = sanitize_layer(layer, taken)
        if name != layer:
            originals[name] = layer
        out[name] = [{**dict(e), "id": f"e{k}"} for k, e in enumerate(ents_of)]
    full_meta = dict(meta)
    if originals:
        full_meta["layer_names"] = originals
    return FlatModel(layers=out, meta=full_meta, provenance=provenance)


def sketch_flat(model: Model, as_kind: str) -> Model:
    """sketch -> flat (entities on layer SKETCH) or flat -> sketch (the geometric entities of every layer)."""
    from cad_for_ai.kernel.flat import FlatModel
    from cad_for_ai.kernel.sketch import SketchModel

    if model.kind == as_kind:
        return model
    if as_kind == "flat":
        ents = [dict(e) for e in model.entities]  # type: ignore[attr-defined]
        return FlatModel(
            layers={SKETCH_LAYER: ents},
            tags=model.tags,
            intents=model.intents,
            meta=model.meta,
            provenance=model.provenance,
        )
    ents = []
    for layer in model.layers.values():  # type: ignore[attr-defined]
        for e in layer:
            if e.get("type") in SKETCH_TYPES:
                ents.append({**dict(e), "id": f"e{len(ents)}"})
    return SketchModel(
        entities=ents, tags=model.tags, intents=model.intents, meta=model.meta, provenance=model.provenance
    )


def scaled_entities(layers: Mapping[str, Sequence[Mapping[str, Any]]], f: float) -> dict[str, list[dict[str, Any]]]:
    """Entities with coordinates, radii and text heights multiplied by f (angles kept)."""
    out: dict[str, list[dict[str, Any]]] = {}
    for layer, ents in layers.items():
        rows = []
        for e in ents:
            d = dict(e)
            for key in ("p0", "p1", "c", "at", "p"):
                if key in d:
                    d[key] = [float(v) * f for v in d[key]]
            if "pts" in d:
                d["pts"] = (np.asarray(d["pts"], dtype=float) * f).tolist()
            for key in ("r", "h_mm", "value_mm"):
                if key in d:
                    d[key] = float(d[key]) * f
            rows.append(d)
        out[layer] = rows
    return out


def record_2d(model: Model, digest: str, units: str) -> dict[str, Any]:
    """The sidecar record of a sketch or flat written to DXF or SVG: the model itself, tags, intents and the digest of
    the entities as the file holds them."""
    return {
        "cadforai": sidecar.RECORD_VERSION,
        "kind": model.kind,
        "units": units,
        "digest": digest,
        "model": model._record(),  # type: ignore[attr-defined]
        "names": model.names.to_json(),
        "tags": dict(sorted((str(k), str(v)) for k, v in model.tags.items())),
        "intents": [i.to_dict() for i in model.intents],
    }


def restore_2d(
    parsed: Mapping[str, Sequence[Mapping[str, Any]]],
    record: Mapping[str, Any] | None,
    *,
    as_kind: str,
    meta: dict[str, Any],
    provenance: Any,
    ctx: Ctx | None,
    name: str,
    scale: float | None = None,
) -> Model:
    """The 2D model of parsed entities (file units already scaled to mm): the record's model when its digest matches
    meta["_digest"] (the entities in file units) and the file is read at the scale of the record's unit, else a fresh
    sketch or flat (W_REF_UNSTABLE when the file changed after the record was written; none when only units= gave
    another scale: the record's model is in mm of its own unit)."""
    from cad_for_ai.kernel.flat import FlatModel
    from cad_for_ai.kernel.names import NameTable
    from cad_for_ai.kernel.sketch import SketchModel

    model: Model | None = None
    matches = record is not None and record.get("digest") == meta.get("_digest")
    rec_unit = sidecar.record_unit(record)
    rescaled = (
        matches
        and scale is not None
        and rec_unit is not None
        and not math.isclose(sidecar.UNIT_MM[rec_unit], float(scale), rel_tol=1e-12)
    )
    if record is not None and matches and not rescaled and isinstance(record.get("model"), dict):
        rec = record["model"]
        try:
            if record.get("kind") == "sketch":
                plane = tuple(tuple(float(c) for c in v) for v in rec["plane"])
                model = SketchModel(
                    plane=plane,  # type: ignore[arg-type]
                    entities=rec.get("entities", []),
                    constraints=rec.get("constraints", []),
                    dims=rec.get("dims", {}),
                    solve=rec.get("solve", {}),
                    names=NameTable.from_json(record.get("names") or {}),
                )
            elif record.get("kind") == "flat":
                model = FlatModel(layers=rec.get("layers", {}), names=NameTable.from_json(record.get("names") or {}))
        except (CadError, KeyError, TypeError, ValueError):
            model = None
    clean = {k: v for k, v in meta.items() if not k.startswith("_")}
    if model is not None:
        model = model.evolve(meta={**clean, "restored": "sidecar"}, provenance=provenance)
        if as_kind in ("sketch", "flat"):
            model = sketch_flat(model, as_kind)
    else:
        model = model_2d(parsed, as_kind=as_kind, meta={**clean, "restored": "none"}, provenance=provenance)
        if record is not None and not rescaled:
            from cad_for_ai.kernel import guards

            guards.warn(
                "W_REF_UNSTABLE",
                f"{name}: the file changed after it was written; entity ids renumbered in file order",
                ctx=ctx,
            )
    if record is not None and not rescaled:
        tags, intents = sidecar.record_tags_intents(record)
        if tags or intents:
            model = sidecar.check_tags_intents(model.evolve(tags=tags, intents=intents), ctx)
    return model


# --- DXF writing --------------------------------------------------------------------------------------------------------


class _Out:
    """Group-code writer with handle allocation."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.next = 0x20

    def handle(self) -> str:
        h = f"{self.next:X}"
        self.next += 1
        return h

    def tag(self, code: int, value: Any) -> None:
        if isinstance(value, float):
            text = repr(value + 0.0) if math.isfinite(value) else "0.0"
        else:
            text = str(value)
        self.lines.append(f"{code:>3}")
        self.lines.append(text)

    def tags(self, *pairs: tuple[int, Any]) -> None:
        for code, value in pairs:
            self.tag(code, value)


def _dxf_text(s: str) -> str:
    """ASCII DXF text: non-ASCII characters as \\U+XXXX, no line breaks."""
    out = []
    for ch in str(s).replace("\r", " ").replace("\n", " "):
        out.append(ch if 32 <= ord(ch) < 127 else f"\\U+{ord(ch):04X}")
    return "".join(out)


def _entity(o: _Out, owner: str, layer: str, e: Mapping[str, Any]) -> int:
    """Write one entity (dims as LINE + TEXT); returns the number of DXF entities written."""
    t = e.get("type")

    def head(kind: str, sub: str) -> None:
        o.tags((0, kind), (5, o.handle()), (330, owner), (100, "AcDbEntity"), (8, layer), (100, sub))

    if t == "line":
        head("LINE", "AcDbLine")
        o.tags((10, float(e["p0"][0])), (20, float(e["p0"][1])), (30, 0.0))
        o.tags((11, float(e["p1"][0])), (21, float(e["p1"][1])), (31, 0.0))
        return 1
    if t == "circle":
        head("CIRCLE", "AcDbCircle")
        o.tags((10, float(e["c"][0])), (20, float(e["c"][1])), (30, 0.0), (40, float(e["r"])))
        return 1
    if t == "arc":
        head("ARC", "AcDbCircle")
        o.tags((10, float(e["c"][0])), (20, float(e["c"][1])), (30, 0.0), (40, float(e["r"])))
        o.tags((100, "AcDbArc"), (50, _norm_deg(e["a0_deg"])), (51, _norm_deg(e["a1_deg"])))
        return 1
    if t == "polyline":
        pts = np.asarray(e.get("pts", []), dtype=float).reshape(-1, 2)
        closed = bool(e.get("closed"))
        if closed and len(pts) > 2 and np.allclose(pts[0], pts[-1]):
            pts = pts[:-1]
        head("LWPOLYLINE", "AcDbPolyline")
        o.tags((90, len(pts)), (70, 1 if closed else 0), (43, 0.0))
        for x, y in pts.tolist():
            o.tags((10, float(x)), (20, float(y)))
        return 1
    if t == "spline":
        pts = np.asarray(e.get("pts", []), dtype=float).reshape(-1, 2)
        closed = bool(e.get("closed"))
        head("SPLINE", "AcDbSpline")
        o.tags((210, 0.0), (220, 0.0), (230, 1.0), (70, 8 + (1 if closed else 0)), (71, 3), (72, 0), (73, 0))
        o.tags((74, len(pts)), (42, 1e-10), (43, 1e-10), (44, 1e-10))
        for x, y in pts.tolist():
            o.tags((11, float(x)), (21, float(y)), (31, 0.0))
        return 1
    if t == "point":
        head("POINT", "AcDbPoint")
        o.tags((10, float(e["p"][0])), (20, float(e["p"][1])), (30, 0.0))
        return 1
    if t == "text":
        head("TEXT", "AcDbText")
        o.tags((10, float(e["at"][0])), (20, float(e["at"][1])), (30, 0.0), (40, float(e.get("h_mm", 2.5))))
        o.tags((1, _dxf_text(e.get("s", ""))), (7, "Standard"), (100, "AcDbText"))
        return 1
    if t == "dim":
        n = _entity(o, owner, layer, {"type": "line", "p0": e["p0"], "p1": e["p1"]})
        mid = [(float(e["p0"][0]) + float(e["p1"][0])) / 2, (float(e["p0"][1]) + float(e["p1"][1])) / 2]
        text = {"type": "text", "at": mid, "h_mm": float(e.get("h_mm", 2.5)), "s": f"{float(e.get('value_mm', 0)):g}"}
        return n + _entity(o, owner, layer, text)
    return 0


def _table(o: _Out, name: str, count: int) -> str:
    h = o.handle()
    o.tags((0, "TABLE"), (2, name), (5, h), (330, "0"), (100, "AcDbSymbolTable"), (70, count))
    return h


def _record_head(o: _Out, kind: str, owner: str, sub: str, *, dimstyle: bool = False) -> None:
    o.tags((0, kind), (105 if dimstyle else 5, o.handle()), (330, owner), (100, "AcDbSymbolTableRecord"), (100, sub))


def dxf_text(layers: Mapping[str, Sequence[Mapping[str, Any]]], *, insunits: int) -> tuple[str, int]:
    """The DXF R2000 text of layered entities (file units) and the number of DXF entities written."""
    box = entity_bbox(e for ents in layers.values() for e in ents) or (0.0, 0.0, 0.0, 0.0)
    body = _Out()
    body.next = 0x1000  # entity handles after the fixed table handles
    # tables and blocks first need the model space block record handle
    o = _Out()
    tables = _Out()
    tables.next = o.next
    # fixed handles
    model_rec = "1F"
    paper_rec = "1E"
    count = 0
    for layer, ents in layers.items():
        for e in ents:
            count += _entity(body, model_rec, layer, e)
    # HEADER
    o.tags((0, "SECTION"), (2, "HEADER"))
    o.tags((9, "$ACADVER"), (1, "AC1015"), (9, "$DWGCODEPAGE"), (3, "ANSI_1252"))
    o.tags((9, "$INSBASE"), (10, 0.0), (20, 0.0), (30, 0.0))
    o.tags((9, "$EXTMIN"), (10, box[0]), (20, box[1]), (30, 0.0))
    o.tags((9, "$EXTMAX"), (10, box[2]), (20, box[3]), (30, 0.0))
    o.tags((9, "$INSUNITS"), (70, insunits), (9, "$MEASUREMENT"), (70, 0 if insunits in (1, 2) else 1))
    o.tags((9, "$HANDSEED"), (5, f"{body.next:X}"))
    o.tags((0, "ENDSEC"), (0, "SECTION"), (2, "CLASSES"), (0, "ENDSEC"))
    # TABLES
    t = tables
    t.tags((0, "SECTION"), (2, "TABLES"))
    vport = _table(t, "VPORT", 1)
    _record_head(t, "VPORT", vport, "AcDbViewportTableRecord")
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    height = max(box[3] - box[1], box[2] - box[0], 1.0) * 1.1
    t.tags((2, "*Active"), (70, 0), (10, 0.0), (20, 0.0), (11, 1.0), (21, 1.0), (12, cx), (22, cy))
    t.tags((13, 0.0), (23, 0.0), (14, 10.0), (24, 10.0), (15, 10.0), (25, 10.0), (16, 0.0), (26, 0.0), (36, 1.0))
    t.tags((17, 0.0), (27, 0.0), (37, 0.0), (40, height), (41, 1.5), (42, 50.0), (43, 0.0), (44, 0.0), (50, 0.0))
    t.tags((51, 0.0), (71, 0), (72, 100), (73, 1), (74, 3), (75, 0), (76, 0), (77, 0), (78, 0))
    t.tag(0, "ENDTAB")
    ltype = _table(t, "LTYPE", 3)
    for lname, desc in (("ByBlock", ""), ("ByLayer", ""), ("Continuous", "Solid line")):
        _record_head(t, "LTYPE", ltype, "AcDbLinetypeTableRecord")
        t.tags((2, lname), (70, 0), (3, desc), (72, 65), (73, 0), (40, 0.0))
    t.tag(0, "ENDTAB")
    names = ["0", *[k for k in layers if k != "0"]]
    layer_tab = _table(t, "LAYER", len(names))
    for k, lname in enumerate(names):
        _record_head(t, "LAYER", layer_tab, "AcDbLayerTableRecord")
        t.tags((2, lname), (70, 0), (62, 7 if k == 0 else 1 + (k - 1) % 6), (6, "Continuous"), (370, -3))
    t.tag(0, "ENDTAB")
    style = _table(t, "STYLE", 1)
    _record_head(t, "STYLE", style, "AcDbTextStyleTableRecord")
    t.tags((2, "Standard"), (70, 0), (40, 0.0), (41, 1.0), (50, 0.0), (71, 0), (42, 2.5), (3, "txt"), (4, ""))
    t.tag(0, "ENDTAB")
    _table(t, "VIEW", 0)
    t.tag(0, "ENDTAB")
    _table(t, "UCS", 0)
    t.tag(0, "ENDTAB")
    appid = _table(t, "APPID", 1)
    _record_head(t, "APPID", appid, "AcDbRegAppTableRecord")
    t.tags((2, "ACAD"), (70, 0))
    t.tag(0, "ENDTAB")
    dim = t.handle()
    t.tags((0, "TABLE"), (2, "DIMSTYLE"), (5, dim), (330, "0"), (100, "AcDbSymbolTable"), (70, 1))
    t.tags((100, "AcDbDimStyleTable"), (71, 0))
    _record_head(t, "DIMSTYLE", dim, "AcDbDimStyleTableRecord", dimstyle=True)
    t.tags((2, "Standard"), (70, 0))
    t.tag(0, "ENDTAB")
    blocks = _table(t, "BLOCK_RECORD", 2)
    for rec_handle, bname in ((model_rec, "*Model_Space"), (paper_rec, "*Paper_Space")):
        t.tags((0, "BLOCK_RECORD"), (5, rec_handle), (330, blocks), (100, "AcDbSymbolTableRecord"))
        t.tags((100, "AcDbBlockTableRecord"), (2, bname))
    t.tag(0, "ENDTAB")
    t.tag(0, "ENDSEC")
    # BLOCKS
    b = _Out()
    b.next = t.next
    b.tags((0, "SECTION"), (2, "BLOCKS"))
    for rec_handle, bname, paper in ((model_rec, "*Model_Space", False), (paper_rec, "*Paper_Space", True)):
        b.tags((0, "BLOCK"), (5, b.handle()), (330, rec_handle), (100, "AcDbEntity"))
        if paper:
            b.tag(67, 1)
        b.tags((8, "0"), (100, "AcDbBlockBegin"), (2, bname), (70, 0), (10, 0.0), (20, 0.0), (30, 0.0))
        b.tags((3, bname), (1, ""))
        b.tags((0, "ENDBLK"), (5, b.handle()), (330, rec_handle), (100, "AcDbEntity"))
        if paper:
            b.tag(67, 1)
        b.tags((8, "0"), (100, "AcDbBlockEnd"))
    b.tag(0, "ENDSEC")
    # OBJECTS
    ob = _Out()
    ob.next = b.next
    root = ob.handle()
    group = ob.handle()
    ob.tags((0, "SECTION"), (2, "OBJECTS"))
    ob.tags((0, "DICTIONARY"), (5, root), (330, "0"), (100, "AcDbDictionary"), (281, 1), (3, "ACAD_GROUP"))
    ob.tags((350, group))
    ob.tags((0, "DICTIONARY"), (5, group), (330, root), (100, "AcDbDictionary"), (281, 1))
    ob.tag(0, "ENDSEC")
    if ob.next >= 0x1000:  # pragma: no cover - the fixed sections never use that many handles
        raise CadError("E_INTERNAL", "DXF handle space overflow", "report it")
    text = "\n".join(
        [
            *o.lines,
            *t.lines,
            *b.lines,
            "  0",
            "SECTION",
            "  2",
            "ENTITIES",
            *body.lines,
            "  0",
            "ENDSEC",
            *ob.lines,
            "  0",
            "EOF",
            "",
        ]
    )
    return text, count


@writer("dxf", exts=(".dxf",), accepts=("sketch", "flat"))
def write_dxf(
    model: Model,
    path: Path,
    *,
    units: str = "mm",
    tol_mm: float = 0.01,
    angle_deg: float = 2.0,
    ctx: Ctx | None = None,
    **opts: Any,
) -> dict[str, Any]:
    """In-house DXF R2000 of a sketch (layer SKETCH) or flat (its layers; `layers` renames them), $INSUNITS from
    units=, true arcs and circles; a sidecar with the model, tags and intents."""
    path = Path(path)
    layers = scaled_entities(layered_entities(model, opts.get("layers")), 1.0 / sidecar.UNIT_MM[units])
    text, count = dxf_text(layers, insunits=_INSUNITS_CODE[units])
    data = text.encode("ascii")
    atomic_write_bytes(path, data)
    side = None
    if bool(opts.get("sidecar", True)):
        parsed, _unit = parse_dxf(path)
        side = sidecar.write_record_file(path, record_2d(model, entities_digest(parsed), units))
    return {"bytes": len(data), "entities": int(count), "sidecar": side}


# --- DXF reading --------------------------------------------------------------------------------------------------------


def _bulge_arc(p0: Sequence[float], p1: Sequence[float], bulge: float) -> dict[str, Any]:
    """The arc entity (counter-clockwise) of a polyline segment p0 -> p1 with bulge tan(theta/4)."""
    if bulge < 0:
        arc = _bulge_arc(p1, p0, -bulge)
        return arc
    theta = 4.0 * math.atan(bulge)
    x0, y0 = float(p0[0]), float(p0[1])
    x1, y1 = float(p1[0]), float(p1[1])
    dx, dy = x1 - x0, y1 - y0
    chord = math.hypot(dx, dy)
    r = chord / (2.0 * math.sin(theta / 2.0))
    h = (chord / 2.0) / math.tan(theta / 2.0)
    mx, my = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    cx, cy = mx - dy / chord * h, my + dx / chord * h
    a0 = math.degrees(math.atan2(y0 - cy, x0 - cx))
    a1 = math.degrees(math.atan2(y1 - cy, x1 - cx))
    return {"type": "arc", "c": [cx, cy], "r": abs(r), "a0_deg": _norm_deg(a0), "a1_deg": _norm_deg(a1)}


def _poly_entities(pts: Sequence[Sequence[float]], bulges: Sequence[float], closed: bool) -> list[dict[str, Any]]:
    """A polyline entity when no segment bulges, else one line or arc entity per segment; zero-length segments (a
    repeated vertex, with or without a bulge) are skipped."""
    pts = [list(map(float, p[:2])) for p in pts]
    if len(pts) < 2:
        return []
    bul = list(bulges) + [0.0] * (len(pts) - len(bulges))
    if not any(abs(b) > 1e-12 for b in bul[: len(pts) if closed else len(pts) - 1]):
        return [{"type": "polyline", "pts": pts, "closed": bool(closed)}]
    out = []
    n = len(pts)
    for i in range(n if closed else n - 1):
        a, b = pts[i], pts[(i + 1) % n]
        if math.hypot(b[0] - a[0], b[1] - a[1]) <= 1e-12 * max(1.0, abs(a[0]), abs(a[1])):
            continue
        if abs(bul[i]) > 1e-12:
            out.append(_bulge_arc(a, b, bul[i]))
        else:
            out.append({"type": "line", "p0": a, "p1": b})
    return out


def _ocs_arc(c: Sequence[float], r: float, a0: float, a1: float, ez: float) -> dict[str, Any]:
    """An arc of a mirrored object coordinate system (extrusion 0,0,-1) in the world frame (x negated, sense
    reversed)."""
    if ez >= 0:
        return {"type": "arc", "c": [float(c[0]), float(c[1])], "r": float(r), "a0_deg": a0, "a1_deg": a1}
    return {
        "type": "arc",
        "c": [-float(c[0]), float(c[1])],
        "r": float(r),
        "a0_deg": _norm_deg(180.0 - a1),
        "a1_deg": _norm_deg(180.0 - a0),
    }


def _pairs(data: bytes) -> list[tuple[int, str]]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    lines = text.splitlines()
    if len(lines) % 2:
        lines.append("")
    out = []
    for i in range(0, len(lines) - 1, 2):
        try:
            out.append((int(lines[i].strip()), lines[i + 1].strip()))
        except ValueError as exc:
            if lines[i].strip() == "":
                continue
            raise CadError(
                "E_MODEL_LOAD", f"line {i + 1}: {lines[i][:20]!r} is not a DXF group code", _LOAD_FIX
            ) from exc
    return out


def _f(groups: Mapping[int, list[str]], code: int, default: float = 0.0) -> float:
    vals = groups.get(code)
    try:
        return float(vals[0]) if vals else default
    except ValueError:
        return default


def _inhouse(data: bytes) -> tuple[dict[str, list[dict[str, Any]]], int]:
    """The in-house subset: LINE ARC CIRCLE LWPOLYLINE POLYLINE POINT TEXT of ENTITIES, and $INSUNITS."""
    pairs = _pairs(data)
    insunits = 0
    layers: dict[str, list[dict[str, Any]]] = {}
    i = 0
    section = None
    while i < len(pairs):
        code, value = pairs[i]
        if code == 0 and value == "SECTION" and i + 1 < len(pairs):
            section = pairs[i + 1][1]
            i += 2
            continue
        if code == 0 and value == "ENDSEC":
            section = None
            i += 1
            continue
        if section == "HEADER" and code == 9 and value == "$INSUNITS" and i + 1 < len(pairs):
            try:
                insunits = int(pairs[i + 1][1])
            except ValueError:
                insunits = 0
            i += 2
            continue
        if section == "ENTITIES" and code == 0:
            kind = value
            j = i + 1
            ordered: list[tuple[int, str]] = []
            while j < len(pairs) and pairs[j][0] != 0:
                ordered.append(pairs[j])
                j += 1
            if kind == "POLYLINE":
                verts: list[list[float]] = []
                bulges: list[float] = []
                flags = int(next((v for c, v in ordered if c == 70), "0") or 0)
                layer = next((v for c, v in ordered if c == 8), "0")
                try:
                    ez = float(next((v for c, v in ordered if c == 230), "1") or 1.0)
                except ValueError:
                    ez = 1.0
                while j < len(pairs) and pairs[j] == (0, "VERTEX"):
                    k = j + 1
                    vg: dict[int, list[str]] = {}
                    while k < len(pairs) and pairs[k][0] != 0:
                        vg.setdefault(pairs[k][0], []).append(pairs[k][1])
                        k += 1
                    verts.append([_f(vg, 10), _f(vg, 20)])
                    bulges.append(_f(vg, 42))
                    j = k
                if j < len(pairs) and pairs[j] == (0, "SEQEND"):
                    j += 1
                    while j < len(pairs) and pairs[j][0] != 0:
                        j += 1
                if not flags & (8 | 16 | 64):
                    if ez < 0:  # a mirrored object coordinate system (2D POLYLINE vertices are OCS)
                        verts = [[-p[0], p[1]] for p in verts]
                        bulges = [-b for b in bulges]
                    layers.setdefault(layer, []).extend(_poly_entities(verts, bulges, bool(flags & 1)))
                i = j
                continue
            _inhouse_entity(kind, ordered, layers)
            i = j
            continue
        i += 1
    return layers, insunits


def _inhouse_entity(kind: str, ordered: list[tuple[int, str]], layers: dict[str, list[dict[str, Any]]]) -> None:
    groups: dict[int, list[str]] = {}
    for c, v in ordered:
        groups.setdefault(c, []).append(v)
    layer = (groups.get(8) or ["0"])[0]
    ez = _f(groups, 230, 1.0)
    add = layers.setdefault(layer, []).append
    if kind == "LINE":
        add({"type": "line", "p0": [_f(groups, 10), _f(groups, 20)], "p1": [_f(groups, 11), _f(groups, 21)]})
    elif kind == "CIRCLE":
        cx = _f(groups, 10) * (1.0 if ez >= 0 else -1.0)
        add({"type": "circle", "c": [cx, _f(groups, 20)], "r": _f(groups, 40)})
    elif kind == "ARC":
        add(
            _ocs_arc(
                [_f(groups, 10), _f(groups, 20)],
                _f(groups, 40),
                _norm_deg(_f(groups, 50)),
                _norm_deg(_f(groups, 51)),
                ez,
            )
        )
    elif kind == "LWPOLYLINE":
        pts: list[list[float]] = []
        bulges: list[float] = []
        for c, v in ordered:
            if c == 10:
                pts.append([float(v), 0.0])
                bulges.append(0.0)
            elif c == 20 and pts:
                pts[-1][1] = float(v)
            elif c == 42 and pts:
                bulges[-1] = float(v)
        if ez < 0:
            pts = [[-p[0], p[1]] for p in pts]
            bulges = [-b for b in bulges]
        flags = int(_f(groups, 70, 0.0))
        for ent in _poly_entities(pts, bulges, bool(flags & 1)):
            add(ent)
    elif kind == "POINT":
        add({"type": "point", "p": [_f(groups, 10), _f(groups, 20)]})
    elif kind == "TEXT":
        add(
            {
                "type": "text",
                "at": [_f(groups, 10), _f(groups, 20)],
                "h_mm": _f(groups, 40, 2.5),
                "s": (groups.get(1) or [""])[0],
            }
        )
    elif kind == "SPLINE":
        fit = list(zip(groups.get(11, []), groups.get(21, [])))
        ctrl = list(zip(groups.get(10, []), groups.get(20, [])))
        pts2 = [[float(a), float(b)] for a, b in (fit or ctrl)]
        if len(pts2) >= 2:
            add({"type": "spline", "pts": pts2, "closed": bool(int(_f(groups, 70, 0.0)) & 1)})


def _ezdxf(path: Path) -> tuple[dict[str, list[dict[str, Any]]], int]:
    """Entities through ezdxf (more entity types; INSERT exploded); same output form as the in-house subset."""
    import ezdxf
    from ezdxf import recover

    try:
        doc = ezdxf.readfile(str(path))
    except ezdxf.DXFStructureError:
        doc, _auditor = recover.readfile(str(path))
    except OSError as exc:
        raise CadError("E_MODEL_LOAD", f"cannot read {path.name}: {exc}", _LOAD_FIX) from exc
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise CadError("E_MODEL_LOAD", f"cannot read {path.name}: {exc.strerror}", _LOAD_FIX) from exc
    if raw.startswith(b"AutoCAD Binary DXF"):
        insunits = int(doc.header.get("$INSUNITS", 0) or 0)
    else:  # the file's own header: ezdxf fills a missing $INSUNITS (no HEADER section) with its default, 6 = m
        insunits = insunits_of(raw)
    layers: dict[str, list[dict[str, Any]]] = {}

    def visit(entity: Any, depth: int = 0) -> None:
        kind = entity.dxftype()
        layer = str(entity.dxf.get("layer", "0"))
        add = layers.setdefault(layer, []).append
        ez = float(entity.dxf.get("extrusion", (0, 0, 1))[2]) if entity.dxf.hasattr("extrusion") else 1.0
        if kind == "LINE":
            s, e = entity.dxf.start, entity.dxf.end
            add({"type": "line", "p0": [float(s[0]), float(s[1])], "p1": [float(e[0]), float(e[1])]})
        elif kind == "CIRCLE":
            c = entity.dxf.center
            add(
                {"type": "circle", "c": [float(c[0]) * (1.0 if ez >= 0 else -1.0), float(c[1])], "r": entity.dxf.radius}
            )
        elif kind == "ARC":
            c = entity.dxf.center
            add(
                _ocs_arc(
                    [float(c[0]), float(c[1])],
                    float(entity.dxf.radius),
                    _norm_deg(entity.dxf.start_angle),
                    _norm_deg(entity.dxf.end_angle),
                    ez,
                )
            )
        elif kind == "LWPOLYLINE":
            rows = list(entity.get_points("xyb"))
            pts = [[float(x), float(y)] for x, y, _b in rows]
            bul = [float(b) for _x, _y, b in rows]
            if ez < 0:
                pts = [[-p[0], p[1]] for p in pts]
                bul = [-b for b in bul]
            for ent in _poly_entities(pts, bul, bool(entity.closed)):
                add(ent)
        elif kind == "POLYLINE":
            if entity.is_2d_polyline:
                verts = list(entity.vertices)
                pts = [[float(v.dxf.location[0]), float(v.dxf.location[1])] for v in verts]
                bul = [float(v.dxf.get("bulge", 0.0)) for v in verts]
                if ez < 0:  # a mirrored object coordinate system (2D POLYLINE vertices are OCS)
                    pts = [[-p[0], p[1]] for p in pts]
                    bul = [-b for b in bul]
                for ent in _poly_entities(pts, bul, bool(entity.is_closed)):
                    add(ent)
            elif entity.is_3d_polyline:
                pts = [[float(v.dxf.location[0]), float(v.dxf.location[1])] for v in entity.vertices]
                if len(pts) >= 2:
                    add({"type": "polyline", "pts": pts, "closed": bool(entity.is_closed)})
        elif kind == "SPLINE":
            fit = [[float(p[0]), float(p[1])] for p in entity.fit_points]
            if len(fit) >= 2:
                add({"type": "spline", "pts": fit, "closed": bool(entity.closed)})
            else:
                pts = [[float(p[0]), float(p[1])] for p in entity.flattening(0.01)]
                if len(pts) >= 2:
                    add({"type": "polyline", "pts": pts, "closed": bool(entity.closed)})
        elif kind == "ELLIPSE":
            pts = [[float(p[0]), float(p[1])] for p in entity.flattening(0.01)]
            if len(pts) >= 2:
                closed = math.isclose(
                    (entity.dxf.end_param - entity.dxf.start_param) % (2 * math.pi), 0.0, abs_tol=1e-9
                )
                add({"type": "polyline", "pts": pts[:-1] if closed else pts, "closed": closed})
        elif kind == "POINT":
            p = entity.dxf.location
            add({"type": "point", "p": [float(p[0]), float(p[1])]})
        elif kind == "TEXT":
            p = entity.dxf.insert
            add(
                {
                    "type": "text",
                    "at": [float(p[0]), float(p[1])],
                    "h_mm": float(entity.dxf.height),
                    "s": entity.dxf.text,
                }
            )
        elif kind == "MTEXT":
            p = entity.dxf.insert
            add(
                {
                    "type": "text",
                    "at": [float(p[0]), float(p[1])],
                    "h_mm": float(entity.dxf.get("char_height", 2.5)),
                    "s": entity.plain_text(),
                }
            )
        elif kind in ("INSERT", "DIMENSION") and depth < 16:
            try:
                for sub in entity.virtual_entities():
                    visit(sub, depth + 1)
            except Exception:  # noqa: BLE001 - an unexplodable block is skipped (its entities are not geometry here)
                return
        if not layers.get(layer):
            layers.pop(layer, None)

    for entity in doc.modelspace():
        visit(entity)
    return layers, insunits


def insunits_of(data: bytes) -> int:
    """The $INSUNITS code an ASCII DXF's own HEADER declares; 0 (unitless) when it has none (or no HEADER)."""
    found = _INSUNITS_RE.search(data)
    if found is None:
        return 0
    try:
        return int(found.group(1))
    except ValueError:
        return 0


def _have_ezdxf() -> bool:
    import importlib.util

    return importlib.util.find_spec("ezdxf") is not None


def parse_dxf(path: Path, *, use_ezdxf: bool | None = None) -> tuple[dict[str, list[dict[str, Any]]], int]:
    """(layer -> entities in file units, $INSUNITS) of a DXF file; ezdxf when importable (or use_ezdxf=True)."""
    path = Path(path)
    if use_ezdxf is None:
        use_ezdxf = _have_ezdxf()
    if use_ezdxf:
        return _ezdxf(path)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise CadError("E_MODEL_LOAD", f"cannot read {path.name}: {exc.strerror}", "check the path") from exc
    return _inhouse(data)


@reader("dxf", exts=(".dxf",), produces=("sketch", "flat"), units="file")
def read_dxf(path: Path, *, units: str | None = None, ctx: Ctx | None = None, **opts: Any) -> Model:
    """DXF -> sketch (one layer) or flat (several layers): $INSUNITS (0 = mm with W_UNITS_ASSUMED), bulges as true
    arcs; the sidecar restores the written model (ids, constraints, tags, intents) when the entities match."""
    from cad_for_ai.lib.formats.meshfmt import _record_dep, provenance

    path = Path(path)
    name = sidecar.display_name(path)
    parsed, insunits = parse_dxf(path, use_ezdxf=opts.get("use_ezdxf"))
    if not any(parsed.values()):
        raise CadError("E_MODEL_LOAD", f"{name} holds no entities this reader understands", _LOAD_FIX)
    record = sidecar.read_record_file(path)
    _record_dep(ctx, path)
    declared = INSUNITS.get(insunits)
    digest = entities_digest(parsed)
    ok = record is not None and record.get("digest") == digest
    u = sidecar.resolve_units(
        units, declared=declared, declared_source="dxf_insunits", record=record, record_ok=ok, ctx=ctx
    )
    what = "" if insunits in (0, *INSUNITS) else f"$INSUNITS {insunits} is not a unit code; "
    sidecar.warn_assumed(ctx, name, u, what=what + "pass units=, or set settings.unitless_files")
    meta = {
        "format": "dxf",
        "source": name,
        "units_source": u.source,
        "scale_applied": float(u.scale),
        "_digest": digest,
    }
    return restore_2d(
        scaled_entities(parsed, u.scale),
        record,
        as_kind=str(opts.get("as_kind", "auto")),
        meta=meta,
        provenance=provenance("dxf", u),
        ctx=ctx,
        name=name,
        scale=u.scale,
    )


def info_dxf(path: Path) -> dict[str, Any]:
    """io.info of a DXF: $ACADVER, $INSUNITS unit, entities (the in-house subset counts), layers."""
    data = Path(path).read_bytes()
    ver = re.search(rb"\$ACADVER\s*\r?\n\s*1\s*\r?\n\s*(\S+)", data)
    parsed, insunits = _inhouse(data)
    return {
        "version": ver.group(1).decode("ascii", "replace") if ver else None,
        "units_declared": INSUNITS.get(insunits),
        "entities": sum(len(v) for v in parsed.values()),
        "objects": len(parsed),
    }
