"""Toolpath kernel (section 4.10.5): columnar move arrays (one row per move) plus a header whose process is fdm,
cnc or laser; produced by gcode.read, slice.run and cam.* operations.

Columns: layer i4, x0_mm, y0_mm, x1_mm, y1_mm, z0_mm, z1_mm, feature u1 (index into FEATURES), run i4, object i2,
feed_mm_s, kind u1 (0 travel 1 extrude/cut 2 retract 3 wipe); fdm adds e_mm3 (after every flow multiplier),
width_mm (from volume) and height_mm; cnc adds tool i2 and spindle_rpm f4, and paths that can hold arcs have arc (0,
or 2 clockwise and 3 counter-clockwise), i_mm and j_mm (the centre from the start of the move), sweep_rad (> 0
counter-clockwise) and spindle (1 clockwise, -1 the other way, 0 off). Coordinates, feeds and fdm values are
float64. Stored as <stem>.npz (columns) + <stem>.json (header) + <stem>.meta.json.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.types import Vec3
from cad_for_ai.kernel.model import Model, atomic_write_bytes, read_npz, register_model_kind, to_jsonable, write_npz

__all__ = ["CNC_COLUMNS", "COLUMNS", "COLUMN_DTYPES", "FDM_COLUMNS", "FEATURES", "MOVE_KINDS", "ToolpathModel"]

FEATURES = (
    "travel",
    "outer_wall",
    "inner_wall",
    "solid_infill",
    "sparse_infill",
    "top",
    "bottom",
    "bridge",
    "overhang_wall",
    "support",
    "skirt",
    "ironing",
    "rapid",
    "cut",
    "plunge",
    "other",
)
COLUMNS: tuple[str, ...] = (
    "layer",
    "x0_mm",
    "y0_mm",
    "x1_mm",
    "y1_mm",
    "z0_mm",
    "z1_mm",
    "feature",
    "run",
    "object",
    "feed_mm_s",
    "kind",
)
FDM_COLUMNS: tuple[str, ...] = ("e_mm3", "width_mm", "height_mm")
CNC_COLUMNS: tuple[str, ...] = ("tool", "spindle_rpm")
MOVE_KINDS: tuple[str, ...] = ("travel", "extrude", "retract", "wipe")  # values 0..3 of the kind column
COLUMN_DTYPES: Mapping[str, str] = MappingProxyType(
    {
        "layer": "<i4",
        "x0_mm": "<f8",
        "y0_mm": "<f8",
        "x1_mm": "<f8",
        "y1_mm": "<f8",
        "z0_mm": "<f8",
        "z1_mm": "<f8",
        "feature": "u1",
        "run": "<i4",
        "object": "<i2",
        "feed_mm_s": "<f8",
        "kind": "u1",
        "e_mm3": "<f8",
        "width_mm": "<f8",
        "height_mm": "<f8",
        "tool": "<i2",
        "spindle_rpm": "<f4",
    }
)
PROCESSES = ("fdm", "cnc", "laser")


@dataclass(frozen=True, eq=False, kw_only=True)
class ToolpathModel(Model):
    """Moves as columns, a header and the model -> plate transform."""

    kind = "toolpath"
    cols: Mapping[str, np.ndarray]  # COLUMNS (+ FDM_COLUMNS or CNC_COLUMNS), one row per move
    header: Mapping[str, Any]  # process ("fdm" | "cnc" | "laser"), source, version, settings {key: value},
    # time_s, filament_mm3 (fdm)
    plate_transform: np.ndarray | None = None  # model frame -> plate frame

    def __post_init__(self) -> None:
        super().__post_init__()
        process = self.header.get("process")
        if process not in PROCESSES:
            raise CadError(
                "E_MODEL_INVALID",
                f"toolpath header process {process!r} is not one of {list(PROCESSES)}",
                "set header.process to fdm, cnc or laser",
            )
        need = list(COLUMNS) + (list(FDM_COLUMNS) if process == "fdm" else [])
        need += list(CNC_COLUMNS) if process == "cnc" else []
        missing = [c for c in need if c not in self.cols]
        if missing:
            raise CadError("E_MODEL_INVALID", f"toolpath columns missing: {missing}", "add every column of 4.10.5")
        n = len(np.asarray(self.cols["layer"]).reshape(-1))
        cols: dict[str, np.ndarray] = {}
        for key, value in self.cols.items():
            arr = np.asarray(value, dtype=COLUMN_DTYPES.get(key)).reshape(-1)
            if len(arr) != n:
                raise CadError("E_MODEL_INVALID", f"column {key} has {len(arr)} rows, layer has {n}", "align them")
            if arr.flags.writeable:
                arr = arr.copy()
                arr.setflags(write=False)
            cols[str(key)] = arr
        object.__setattr__(self, "cols", MappingProxyType(cols))
        object.__setattr__(self, "header", MappingProxyType(dict(self.header)))
        if self.plate_transform is not None:
            pt = np.array(self.plate_transform, dtype=np.float64).reshape(4, 4)
            pt.setflags(write=False)
            object.__setattr__(self, "plate_transform", pt)

    @property
    def process(self) -> str:
        """fdm, cnc or laser."""
        return str(self.header["process"])

    def __len__(self) -> int:
        return len(self.cols["layer"])

    def layers(self) -> np.ndarray:
        """The distinct layer indices, sorted."""
        return np.unique(self.cols["layer"])

    def version_hash(self) -> str:
        """sha256 over the canonical columns + header + names + tags + intents + meta."""
        chunks: list[Any] = []
        for key in sorted(self.cols):
            chunks += [key, self.cols[key]]
        chunks.append({"header": to_jsonable(self.header)})
        chunks.append(b"" if self.plate_transform is None else self.plate_transform)
        return self.hash_with(*chunks)

    def bbox(self) -> tuple[Vec3, Vec3]:
        """Bounds in mm including any quadrant extrema along CNC arcs."""
        if len(self) == 0:
            raise CadError("E_GEOM_EMPTY", "the toolpath has no moves", "read a G-code file with moves")
        c = self.cols
        xs = np.concatenate([c["x0_mm"], c["x1_mm"]])
        ys = np.concatenate([c["y0_mm"], c["y1_mm"]])
        if self.process == "cnc" and all(key in c for key in ("arc", "i_mm", "j_mm", "sweep_rad")):
            arc = c["arc"] != 0
            i, j = c["i_mm"][arc], c["j_mm"][arc]
            angle = np.arctan2(-j, -i)
            sweep = c["sweep_rad"][arc]
            r = np.hypot(i, j)
            for theta in (0.0, np.pi / 2, np.pi, 3 * np.pi / 2):
                inside = np.mod((theta - angle) * np.sign(sweep), 2 * np.pi) <= np.abs(sweep) + 1e-12
                xs = np.r_[xs, (c["x0_mm"][arc] + i + r * np.cos(theta))[inside]]
                ys = np.r_[ys, (c["y0_mm"][arc] + j + r * np.sin(theta))[inside]]
        zs = np.concatenate([c["z0_mm"], c["z1_mm"]])
        return (float(xs.min()), float(ys.min()), float(zs.min())), (float(xs.max()), float(ys.max()), float(zs.max()))

    def save(self, stem: Path) -> list[Path]:
        """<stem>.npz + <stem>.json + <stem>.meta.json, atomic."""
        stem = Path(stem)
        arrays = dict(self.cols)
        if self.plate_transform is not None:
            arrays["__plate_transform"] = self.plate_transform
        npz = write_npz(stem.with_name(stem.name + ".npz"), arrays)
        head = json.dumps(to_jsonable(self.header), sort_keys=True, indent=1, ensure_ascii=True).encode("ascii")
        js = atomic_write_bytes(stem.with_name(stem.name + ".json"), head)
        return [npz, js, self.write_meta(stem, {"moves": len(self)})]

    @classmethod
    def load(cls, stem: Path) -> ToolpathModel:
        """Read a toolpath written by save()."""
        stem = Path(stem)
        rec = cls.read_meta(stem)
        arr = read_npz(stem.with_name(stem.name + ".npz"))
        pt = arr.pop("__plate_transform", None)
        try:
            header = json.loads(stem.with_name(stem.name + ".json").read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise CadError("E_MODEL_LOAD", f"missing toolpath header {stem.name}.json", "save it again") from exc
        return cls(cols=arr, header=header, plate_transform=pt, **cls.base_fields(rec))


register_model_kind("toolpath", ToolpathModel, ext="npz")
