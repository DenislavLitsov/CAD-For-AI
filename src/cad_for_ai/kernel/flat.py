"""Flat kernel (section 4.10.5): 2D entities on named layers (drawings, flat patterns, sections, laser cuts).

Entity: {"id": "e0", "type": "line", "p0", "p1"} | {"type": "arc", "c", "r", "a0_deg", "a1_deg"} |
{"type": "circle", "c", "r"} | {"type": "polyline", "pts", "closed"} | {"type": "text", "at", "h_mm", "s"} |
{"type": "dim", "p0", "p1", "value_mm"}; ids are unique per layer and selected as LAYER/e<k>. kernel.sketch has the list
of all fields (ENTITY_FIELDS) and moves the entities (moved_entity).

regions(layer) chains lines, arcs and open polylines end to end into closed loops (as sketches do, arcs at 0.01 mm
sagitta) and combines the loops with the even-odd rule, so a loop inside another is a hole whatever its orientation.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.types import Vec3
from cad_for_ai.kernel.model import Model, atomic_write_bytes, canonical_json, register_model_kind, to_jsonable

__all__ = ["LAYERS", "FlatModel"]

LAYERS: tuple[str, ...] = ("CUT", "BEND_UP", "BEND_DOWN", "VISIBLE", "HIDDEN", "DIM", "HATCH", "SECTION")
_LAYER_RE = re.compile(r"[A-Z][A-Za-z0-9_]*")
_ID_RE = re.compile(r"e[0-9]+")


@dataclass(frozen=True, eq=False, kw_only=True)
class FlatModel(Model):
    """Layered 2D geometry; layer names match [A-Z][A-Za-z0-9_]* (imported names sanitised, originals in meta)."""

    kind = "flat"
    layers: Mapping[str, list[Mapping[str, Any]]]

    def __post_init__(self) -> None:
        super().__post_init__()
        layers: dict[str, list[Mapping[str, Any]]] = {}
        problems = []
        for name, ents in dict(self.layers).items():
            if not _LAYER_RE.fullmatch(str(name)):
                problems.append(f"layer {name!r} does not match [A-Z][A-Za-z0-9_]*")
            items = [MappingProxyType(dict(e)) for e in ents]
            ids = [str(e.get("id", "")) for e in items]
            bad = [i for i in ids if not _ID_RE.fullmatch(i)]
            dup = sorted({i for i in ids if ids.count(i) > 1})
            if bad or dup:
                problems.append(f"layer {name}: ids must be unique e<k> (bad {bad[:3]}, duplicated {dup[:3]})")
            layers[str(name)] = items
        if problems:
            raise CadError("E_MODEL_INVALID", "; ".join(problems), "sanitise layer names and number entities e0, e1")
        object.__setattr__(self, "layers", MappingProxyType(layers))
        object.__setattr__(self, "_c", {})

    def regions(self, layer: str = "CUT") -> Any:
        """shapely geometry of the closed loops of a layer (even-odd; shapely imported inside); an empty geometry
        when the layer has no closed loop. E_REF_NOT_FOUND for an unknown layer."""
        from shapely.geometry import Polygon
        from shapely.ops import unary_union

        from cad_for_ai.kernel.sketch import entity_loops

        if layer not in self.layers:
            raise CadError(
                "E_REF_NOT_FOUND",
                f"no layer {layer!r}",
                "use one of the layers listed in allowed",
                allowed=sorted(self.layers),
            )
        loops, _open = entity_loops(self.layers[layer])
        geom = Polygon()
        for pts, _ids in loops:
            poly = Polygon(pts)
            if not poly.is_valid:
                poly = poly.buffer(0)
            geom = geom.symmetric_difference(poly)
        return unary_union([geom]) if not geom.is_empty else geom

    def _record(self) -> dict[str, Any]:
        return {"layers": {k: to_jsonable(v) for k, v in sorted(self.layers.items())}}

    def version_hash(self) -> str:
        """sha256 over the canonical JSON + names + tags + intents + meta."""
        h = self._c.get("hash")
        if h is None:
            h = self.hash_with(canonical_json(self._record()))
            self._c["hash"] = h
        return h

    def bbox(self) -> tuple[Vec3, Vec3]:
        """(min corner, max corner) in mm (z = 0)."""
        from cad_for_ai.kernel.sketch import _segment_points

        pts = []
        for ents in self.layers.values():
            for e in ents:
                got = _segment_points(e, 0.01)
                if got is not None:
                    pts.append(got[0])
                elif e.get("type") == "text" and "at" in e:
                    pts.append(np.asarray([e["at"]], dtype=float))
                elif e.get("type") == "dim":
                    pts.append(np.asarray([e["p0"], e["p1"]], dtype=float))
                elif e.get("type") == "point" and "p" in e:
                    pts.append(np.asarray([e["p"]], dtype=float))
        if not pts:
            return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
        p = np.vstack(pts)
        lo, hi = p.min(axis=0), p.max(axis=0)
        return (float(lo[0]) + 0.0, float(lo[1]) + 0.0, 0.0), (float(hi[0]) + 0.0, float(hi[1]) + 0.0, 0.0)

    def save(self, stem: Path) -> list[Path]:
        """<stem>.json + <stem>.meta.json, atomic."""
        stem = Path(stem)
        data = json.dumps(self._record(), sort_keys=True, indent=1, ensure_ascii=True).encode("ascii")
        path = atomic_write_bytes(stem.with_name(stem.name + ".json"), data)
        return [path, self.write_meta(stem)]

    @classmethod
    def load(cls, stem: Path) -> FlatModel:
        """Read a flat model written by save()."""
        from cad_for_ai.kernel.sketch import _read_json

        stem = Path(stem)
        record = cls.read_meta(stem)
        data = _read_json(stem.with_name(stem.name + ".json"))
        return cls(layers=data.get("layers", {}), **cls.base_fields(record))


register_model_kind("flat", FlatModel, ext="json")
