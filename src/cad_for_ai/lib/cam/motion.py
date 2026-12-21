"""Indexed CNC motion blocks with millimetre positions and millimetres per second."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.toolpath import CNC_COLUMNS, COLUMNS, FEATURES, ToolpathModel

MAX_MOVES = 250000


def check_path(tp: ToolpathModel) -> None:
    if tp.kind != "toolpath" or tp.process != "cnc":
        raise CadError(
            "E_KERNEL_MISMATCH", "expected a CNC toolpath", "use cam.read or a cam operation", param="toolpath"
        )
    if len(tp) == 0:
        raise CadError("E_GEOM_EMPTY", "empty CNC path", "provide a path with motion blocks", param="toolpath")
    if len(tp) > MAX_MOVES:
        raise CadError("E_TOO_LARGE", "too many CNC motion blocks", "split into smaller jobs")
    c = tp.cols
    if any(not np.isfinite(a).all() for a in c.values() if a.dtype.kind == "f"):
        raise CadError("E_MODEL_INVALID", "non-finite machine data", "check toolpath coordinates and feeds")
    if not np.isin(c["kind"], [0, 1]).all() or np.any((c["kind"] == 1) & (c["feed_mm_s"] <= 0)):
        raise CadError("E_MODEL_INVALID", "invalid CNC move or feed", "use positive feeds for cutting moves")
    if np.any(c["tool"] < 0) or np.any(c["spindle_rpm"] < 0):
        raise CadError("E_MODEL_INVALID", "negative tool or spindle setting", "use valid tool numbers and speeds")
    for d in "xyz":
        if np.any(abs(c[d + "1_mm"][:-1] - c[d + "0_mm"][1:]) > 1e-7):
            raise CadError("E_MODEL_INVALID", "discontinuous motion blocks", "include transfers between paths")
    if "arc" in c and (not np.isin(c["arc"], [0, 2, 3]).all() or np.any((c["kind"] == 0) & (c["arc"] != 0))):
        raise CadError("E_MODEL_INVALID", "invalid arc type", "use XY G2 or G3 arcs for cutting")


def metrics(tp: ToolpathModel) -> dict[str, Any]:
    check_path(tp)
    c = tp.cols
    lengths = np.sqrt(sum((c[d + "1_mm"] - c[d + "0_mm"]) ** 2 for d in "xyz"))
    if "arc" in c:
        mask = c["arc"] != 0
        if mask.any():
            if not all(k in c for k in ("i_mm", "j_mm", "sweep_rad")):
                raise CadError("E_MODEL_INVALID", "missing arc information", "reread the program")
            flat = np.hypot(c["i_mm"][mask], c["j_mm"][mask]) * np.abs(c["sweep_rad"][mask])
            lengths[mask] = np.hypot(flat, (c["z1_mm"] - c["z0_mm"])[mask])
    cutting = c["kind"] == 1
    return {
        "moves": len(tp),
        "cut_length_mm": float(lengths[cutting].sum()),
        "rapid_length_mm": float(lengths[~cutting].sum()),
        "time_s": float(np.sum(lengths[cutting] / c["feed_mm_s"][cutting])),
    }


class Path:
    def __init__(self) -> None:
        self.at = (0.0, 0.0, 0.0)
        self.tool = 0
        self.rpm = 0.0
        self.spindle = 0
        self.run = 0
        self.level = 0
        self.rows = []

    def go(
        self,
        point,
        feed: float = 0.0,
        *,
        plunge: bool = False,
        arc: int = 0,
        i: float = 0.0,
        j: float = 0.0,
        sweep: float = 0.0,
        force: bool = False,
    ) -> None:
        coords = tuple(map(float, point))
        if not force and not arc and math.dist(self.at, coords) < 1e-10:
            return
        if len(self.rows) >= MAX_MOVES:
            raise CadError("E_TOO_LARGE", "more than 250,000 CNC moves", "simplify the profile or increase stepover")
        if not all(math.isfinite(x) and abs(x) < 1e9 for x in (*coords, feed, self.rpm, i, j, sweep)):
            raise CadError("E_PARAM_RANGE", "invalid motion magnitude", "check the position, feed and units")
        feature = "rapid" if not feed else "plunge" if plunge else "cut"
        self.rows.append(
            (
                self.level,
                self.at[0],
                self.at[1],
                coords[0],
                coords[1],
                self.at[2],
                coords[2],
                FEATURES.index(feature),
                self.run,
                0,
                feed,
                int(feed > 0),
                self.tool,
                self.rpm,
                arc,
                i,
                j,
                sweep,
                self.spindle,
            )
        )
        self.at = coords

    def finish(self, **header: Any) -> ToolpathModel:
        if not self.rows:
            raise CadError("E_GEOM_EMPTY", "no motion blocks", "check the input and tool size")
        cols = (*COLUMNS, *CNC_COLUMNS, "arc", "i_mm", "j_mm", "sweep_rad", "spindle")
        data = {name: np.asarray(values) for name, values in zip(cols, zip(*self.rows), strict=True)}
        result = ToolpathModel(cols=data, header={"process": "cnc", **header})
        times = metrics(result)
        return result.evolve(header={**result.header, **times})
