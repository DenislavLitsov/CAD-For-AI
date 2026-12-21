"""Layer-resolved transient screening on the same bead grid as gcode.voxelize.

The event time of a layer is the midpoint of its printing moves. Mass arriving
in a partially filled cell mixes with its printed fraction. Between events,
a finite volume column solve conducts heat vertically through existing contacts.
Heat loss to a uniform ambient uses an exponential time constant. No in-plane
flow, chamber/bed dynamics, fan schedule or material transitions are inferred.
"""

from __future__ import annotations

import io
import math
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.gcode.beads import Beads, beads_of, capsule_heights
from cad_for_ai.lib.gcode.compare import row_lengths, row_times
from cad_for_ai.lib.gcode.voxelize import Voxels, _layer_groups, voxelize_beads

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.toolpath import ToolpathModel

_LIMIT = 250_000_000


def _budget() -> CadError:
    return CadError(
        "E_TOO_LARGE",
        "the transient voxel solve exceeds its memory or time-step budget",
        "choose a coarser voxel_mm or a shorter section of the print",
        param="voxel_mm",
    )


def _times(tp: ToolpathModel, beads: Beads) -> list[tuple[int, float, float, float]]:
    """Layer id, first move, layer duration and middle of the object deposition interval, in seconds."""
    layer = np.asarray(tp.cols["layer"])
    lengths = row_lengths(tp)
    feed = np.asarray(tp.cols["feed_mm_s"])
    if np.any((lengths > 0) & (layer >= 0) & ((feed <= 0) | ~np.isfinite(feed))):
        raise CadError(
            "E_PARAM_RANGE",
            "moving rows lack a positive feed",
            "use a toolpath with recorded feed rates",
            param="toolpath",
        )
    elapsed = np.r_[0.0, np.cumsum(row_times(tp, lengths))]
    if np.any(np.diff(beads.layer) < 0) or not np.isfinite(elapsed).all():
        raise CadError(
            "E_PARAM_RANGE",
            "deposition layers must be in time order",
            "review one sequential object at a time",
            param="toolpath",
        )
    events = []
    starts = np.r_[0, np.flatnonzero(np.diff(beads.layer) != 0) + 1]
    for first, last in zip(starts, np.r_[starts[1:], len(beads)]):
        index = int(beads.layer[first])
        i, j = int(beads.rows[first]), int(beads.rows[last - 1])
        mid = 0.5 * (elapsed[i] + elapsed[j + 1])
        while i > 0 and layer[i - 1] == index:
            i -= 1
        while j + 1 < len(layer) and layer[j + 1] == index:
            j += 1
        events.append((index, float(elapsed[i]), float(elapsed[j + 1] - elapsed[i]), float(mid)))
    return events


def _layer_mass(beads: Beads, grid: Voxels, idx: np.ndarray, rows: np.ndarray, top: float, height: float) -> np.ndarray:
    """Material fraction deposited into each occupied voxel by a height group."""
    pitch = grid.voxel_mm
    u, _ = capsule_heights(
        beads.p0[rows], beads.p1[rows], beads.w[rows], beads.h[rows], grid.origin_mm[:2], pitch, grid.occ.shape[:2]
    )
    x, y, z = idx.T
    z0 = grid.origin_mm[2] + pitch * z
    mid = top - height / 2
    half = u[x, y]
    overlap = np.minimum(z0 + pitch, mid + half) - np.maximum(z0, mid - half)
    return np.maximum(overlap, 0) / pitch


def _integrate(
    temp: np.ndarray,
    capacity: np.ndarray,
    adjacent: np.ndarray,
    dt: float,
    rate: float,
    cooling_s: float,
    ambient: float,
) -> np.ndarray:
    """One backward Euler conduction step and exact Newton cooling. No flux across empty cells."""
    from scipy.linalg import solve_banded

    decay = math.exp(-dt / cooling_s)
    links = adjacent & (capacity[:-1] > 0) & (capacity[1:] > 0)
    if not links.any():
        return ambient + (temp - ambient) * decay
    cap = np.where(capacity > 0, capacity, 1.0)
    w = links.astype(float) * dt * rate
    mat = np.zeros((3, len(temp)))
    mat[1] = cap
    mat[1, :-1] += w
    mat[1, 1:] += w
    mat[0, 1:] = -w
    mat[2, :-1] = -w
    excess = solve_banded((1, 1), mat, cap * (temp - ambient), overwrite_ab=True, overwrite_b=True, check_finite=False)
    return ambient + excess * decay


def history(
    ctx: Ctx,
    tp: ToolpathModel,
    voxel: float,
    nozzle: float,
    glass: float,
    ambient: float,
    cooling_s: float,
    diffusion_s: float,
) -> tuple[dict[str, Any], bytes]:
    if not -273.15 < ambient < glass < nozzle or not all(math.isfinite(x) for x in (ambient, glass, nozzle)):
        raise CadError(
            "E_PARAM_RANGE",
            "expected ambient below glass transition below deposition temperature",
            "check ambient_degc, glass_degc and nozzle_degc",
            param="glass_degc",
        )
    if min(cooling_s, diffusion_s) < 1e-4 or max(cooling_s, diffusion_s) > 1e6:
        raise CadError(
            "E_PARAM_RANGE",
            "invalid time constant",
            "use cooling_s and diffusion_s between 0.0001 and 1000000 seconds",
            param="cooling_s",
        )
    beads = beads_of(tp)
    if not len(beads):
        raise CadError(
            "E_GEOM_EMPTY", "no deposited object beads", "pass FDM G-code with object extrusion", param="toolpath"
        )
    events = _times(tp, beads)
    spans = np.ptp(np.concatenate((beads.p0, beads.p1)), axis=0) + beads.w.max()
    shape = np.ceil(np.r_[spans, beads.z.max() - (beads.z - beads.h).min()] / voxel)
    if np.prod(shape) > 12_000_000 or shape[0] * shape[1] * len(events) > _LIMIT:
        raise _budget()
    grid = voxelize_beads(beads, voxel, progress=lambda f, n: ctx.progress(0.25 * f, n))
    idx = np.argwhere(grid.occ)
    n = len(idx)
    if not n:
        raise CadError(
            "E_GEOM_EMPTY",
            "no voxels resolve the printed beads",
            "use voxel_mm below the layer height",
            param="voxel_mm",
        )
    if n > 2_000_000 or n * len(events) > _LIMIT:
        raise _budget()
    contacts = np.all((idx[1:] - idx[:-1]) == [0, 0, 1], axis=1)
    temp = np.full(n, ambient, dtype=float)
    capacity = np.zeros(n)
    cooled = np.zeros(n, bool)
    reheated = np.zeros(n, bool)
    when = np.full(n, np.nan)
    first_cool = np.full(n, np.nan)
    rate = 1.0 / (diffusion_s * voxel * voxel)
    step = min(0.25 / rate, cooling_s / 8)
    if not math.isfinite(step) or step <= 0:
        raise _budget()
    work = 0
    now = 0.0

    def track(t: float) -> None:
        cold = (capacity > 0) & (temp < glass)
        first_cool[cold & ~cooled] = t
        cooled[:] |= cold
        hot = cooled & (temp >= glass)
        when[hot & ~reheated] = t
        reheated[:] |= hot

    def advance(stop: float) -> None:
        nonlocal temp, work, now
        dt = stop - now
        if dt <= 0:
            return
        if capacity.any():
            # Once the hottest cell has decayed below the threshold no further
            # crossing is possible without another deposition.
            duration = min(dt, cooling_s * max(0.0, math.log((nozzle - ambient) / (glass - ambient))))
            count = max(1, math.ceil(duration / step))
            work += n * count
            if work > _LIMIT:
                raise _budget()
            interval = duration / count
            for k in range(count):
                if k % 16 == 0:
                    ctx.check_cancel()
                temp = _integrate(temp, capacity, contacts, interval, rate, cooling_s, ambient)
                track(now + (k + 1) * interval)
            if dt > duration:
                temp = _integrate(temp, capacity, contacts, dt - duration, rate, cooling_s, ambient)
                track(stop)
        now = stop

    groups: dict[int, list[tuple[float, float, np.ndarray]]] = {}
    for top, h, rows, layer in _layer_groups(beads):
        groups.setdefault(layer, []).append((top, h, rows))
    table = []
    for j, (layer, start, duration, mid) in enumerate(events):
        ctx.progress(0.25 + 0.7 * j / len(events), f"thermal layer {j + 1}/{len(events)}")
        previous = int(reheated.sum())
        advance(mid)
        mass = np.zeros(n)
        for top, h, rows in groups.get(layer, []):
            mass += _layer_mass(beads, grid, idx, rows, top, h)
        active = mass > 1e-10
        new = capacity + mass
        temp[active] = (capacity[active] * temp[active] + mass[active] * nozzle) / new[active]
        capacity[:] = new
        track(mid)
        advance(start + duration)
        table.append([layer, start, duration, int(active.sum()), int(reheated.sum()) - previous])
    if not np.all(capacity > 0):
        raise CadError(
            "E_GEOM_OP_FAILED",
            "some voxels have no assigned deposition layer",
            "use planar single-object layers and check their heights",
        )
    buffer = io.BytesIO()
    np.savez_compressed(
        buffer,
        indices=idx.astype(np.int32),
        origin_mm=grid.origin_mm,
        voxel_mm=voxel,
        first_cooling_s=first_cool,
        first_reheat_s=when,
        final_degc=temp,
        printed_fraction=capacity,
    )
    data = {
        "layer_time_min_s": min(row[2] for row in events),
        "layer_time_max_s": max(row[2] for row in events),
        "reheat_count": int(reheated.sum()),
        "voxels": n,
        "cooled_count": int(cooled.sum()),
        "layers": {"cols": ["layer", "start_s", "time_s", "deposited_voxels", "new_reheats"], "rows": table},
        "assumptions": {
            "nozzle_degc": nozzle,
            "glass_degc": glass,
            "ambient_degc": ambient,
            "cooling_s": cooling_s,
            "diffusion_s": diffusion_s,
            "voxel_mm": voxel,
            "frame": "plate",
            "heat_flow": "vertical",
        },
    }
    return data, buffer.getvalue()
