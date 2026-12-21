"""Compact orthographic maps of measured samples. No arbitrary pipeline steps."""

from __future__ import annotations

import math
import zipfile
from pathlib import Path
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result
from cad_for_ai.lib.view import ascii as drawing

_KINDS = ("measure.thickness", "measure.deviation")
_SHADES = " .:-=+*#%@"
_REFRESH = "run measure.thickness with sample_file=true or measure.deviation on this revision"


def _file(ctx: Ctx, files: dict, key: str) -> Path:
    name = files.get(key)
    if not isinstance(name, str):
        raise CadError("E_PARAM_MISSING", "result has no point samples", _REFRESH, param="metric")
    path = ctx.workspace.path_in(name)
    if path.parent != (Path(ctx.workspace.state) / "out").resolve() or not path.is_file():
        raise CadError("E_REF_NOT_FOUND", "sample artifact missing", _REFRESH, param="metric")
    if path.stat().st_size > 224 * 1024**2:
        raise CadError("E_TOO_LARGE", "large sample file", "reduce samples in the measurement")
    ctx.file_dep(path)
    return path


def _samples(ctx: Ctx, op: str, files: dict):
    try:
        if op == "measure.thickness":
            file = _file(ctx, files, "samples")
            data = np.loadtxt(file, delimiter=",", skiprows=1, usecols=(0, 1, 2, 3), ndmin=2, max_rows=2_000_001)
            return data[:, :3], data[:, 3]
        file = _file(ctx, files, "signed_map")
        with zipfile.ZipFile(file) as z:
            if len(z.infolist()) != 2 or sum(member.file_size for member in z.infolist()) > 100 * 1024**2:
                raise CadError("E_TOO_LARGE", "invalid or large signed map", _REFRESH)
        with np.load(file, allow_pickle=False) as data:
            return np.asarray(data["points_mm"], float), np.asarray(data["deviation_mm"], float)
    except (OSError, ValueError, TypeError, KeyError, IndexError, zipfile.BadZipFile, EOFError) as err:
        raise CadError("E_MODEL_INVALID", "unreadable measured samples", _REFRESH, param="metric") from err


def _measurement(ctx: Ctx, model: Any, metric: Any):
    replayed = False
    if isinstance(metric, dict):
        op = metric.get("op")
        if set(metric) - {"op", "with"} or op not in _KINDS or not isinstance(metric.get("with", {}), dict):
            raise CadError(
                "E_PARAM_RANGE",
                "invalid heatmap step",
                "use a supported measurement with an optional with object",
                param="metric",
                allowed=list(_KINDS),
            )
        args = dict(metric.get("with", {}))
        key = "model" if op == "measure.thickness" else "a"
        if key in args:
            raise CadError("E_PARAM_CONFLICT", "duplicate target", "let the heatmap supply the model", param="metric")
        if op == "measure.thickness":
            args["sample_file"] = True
            measured = ctx.call("measure.thickness", model=model, **args)
        else:
            measured = ctx.call("measure.deviation", a=model, **args)
        files = measured.files
        accuracy = measured.accuracy
    else:
        saved = ctx.workspace.result(metric)
        op = saved.get("op", "").split("@", 1)[0]
        if op not in _KINDS or not saved.get("ok"):
            raise CadError("E_PARAM_RANGE", "no supported scalar field in this result", _REFRESH, param="metric")
        args = saved.get("inputs", {})
        key = "model" if op == "measure.thickness" else "a"
        source = args.get(key)
        if not isinstance(source, str) or not (source.startswith("fixture:") or "@" in source):
            raise CadError("E_PARAM_CONFLICT", "result has no pinned reference", _REFRESH, param="metric")
        if ctx.load(source).version_hash() != model.version_hash():
            raise CadError("E_PARAM_CONFLICT", "result belongs to another model revision", _REFRESH, param="metric")
        files = saved.get("files", {})
        accuracy = saved.get("accuracy", {})
        if op == "measure.thickness" and "samples" not in files:
            # Older and default thickness results keep summary statistics only.
            # Recompute the allowed measurement on the verified revision.
            keys = ("of", "method", "limit_mm", "region", "voxel_mm", "samples", "top_k")
            options = {k: args[k] for k in keys if k in args}
            repeat = ctx.call("measure.thickness", model=model, sample_file=True, **options)
            files, accuracy = repeat.files, repeat.accuracy
            replayed = True
    pts, values = _samples(ctx, op, files)
    if len(pts) > 2_000_000:
        raise CadError("E_TOO_LARGE", "more than two million samples", "lower the measurement sample count")
    if (
        pts.shape != (len(pts), 3)
        or values.shape != (len(pts),)
        or not (np.isfinite(pts).all() and np.isfinite(values).all())
    ):
        raise CadError("E_MODEL_INVALID", "invalid sample dimensions or values", _REFRESH, param="metric")
    if not len(pts):
        raise CadError("E_GEOM_EMPTY", "empty scalar field", _REFRESH)
    return op, pts, values, accuracy, replayed


def _reduce(ctx, points, values, grid, kind):
    from scipy.spatial import cKDTree

    col, row = grid.cells(points[:, 0], points[:, 1])
    inside = (col >= 0) & (col < grid.cols) & (row >= 0) & (row < grid.rows)
    if not inside.any():
        raise CadError("E_GEOM_EMPTY", "no projected samples", "check the measurement transform")
    cells = row[inside] * grid.cols + col[inside]
    vals = values[inside]
    out = np.full(grid.cols * grid.rows, np.nan)
    if kind == "max_abs":
        scale = np.abs(vals)
    elif kind == "max":
        scale = vals
    else:
        scale = -vals
    best = np.full_like(out, -np.inf)
    np.maximum.at(best, cells, scale)
    winners = scale == best[cells]
    out[cells[winners]] = vals[winners]
    if kind == "local_min":
        # A thickness sample contributes over half its measured width in
        # projection. Keep only pixels that have actual samples of their own.
        # In particular, long axial end-cap rays must not mask thin walls.
        chosen = np.flatnonzero(np.isfinite(out))
        centers = np.column_stack(
            [grid.u0 + (chosen % grid.cols + 0.5) * grid.col_mm, grid.v0 - (chosen // grid.cols + 0.5) * grid.row_mm]
        )
        radius = math.hypot(grid.col_mm, grid.row_mm) / 2
        # Process thin samples first. Once every cell has a smaller value,
        # later measurements cannot reduce it further.
        xy = points[inside, :2]
        order = np.argsort(vals, kind="stable")
        for start in range(0, len(order), 4096):
            ctx.check_cancel()
            part = order[start : start + 4096]
            todo = out[chosen] > vals[part[0]]
            if not todo.any():
                break
            # Query only centres within the field of this block. Clamp
            # temporary memory even when a value spans the whole picture.
            for lo in range(0, len(part), 512):
                idx = part[lo : lo + 512]
                todo = out[chosen] > vals[idx[0]]
                if not todo.any():
                    break
                loc = centers[todo]
                ids = chosen[todo]
                q = cKDTree(xy[idx])
                near = q.query_ball_point(loc, r=radius + vals[idx[-1]] / 2, return_sorted=True)
                for cell, pt, candidates in zip(ids, loc, near):
                    if candidates:
                        items = idx[candidates]
                        delta = xy[items] - pt
                        valid = items[np.sum(delta * delta, axis=1) <= (radius + vals[items] / 2) ** 2]
                        if len(valid):
                            out[cell] = min(out[cell], vals[valid[0]])
    return out.reshape(grid.rows, grid.cols)


def heatmap(ctx: Ctx, ref: Any, metric: Any, view: str, width: int, reduction: str) -> Result:
    if view not in drawing.VIEWS:
        raise CadError(
            "E_PARAM_RANGE",
            "invalid projection",
            "choose an orthographic direction",
            param="view",
            allowed=list(drawing.VIEWS),
        )
    model = ctx.load(ref)
    if model.kind not in ("mesh", "brep"):
        raise CadError("E_KERNEL_MISMATCH", "expected a solid", "choose a mesh or B-rep")
    op, pts, values, accuracy, replayed = _measurement(ctx, model, metric)
    how = reduction if reduction != "auto" else "local_min" if op == "measure.thickness" else "max_abs"
    if how == "local_min" and op != "measure.thickness":
        raise CadError("E_PARAM_CONFLICT", "local_min is for thickness only", "choose max_abs, min or max")
    frame = drawing.VIEWS[view]
    projected = drawing.project(pts, frame)
    corners = drawing.project(np.asarray(model.bbox()), frame)
    box = np.vstack([corners, projected])
    u0, v0, _ = box.min(axis=0)
    u1, v1, _ = box.max(axis=0)
    grid = drawing._plan(
        u0, u1, v0, v1, width, lambda cols, label: min(26, 1400 // (cols + label + 4)), v_sign=frame.v[1]
    )
    matrix = _reduce(ctx, projected, values, grid, how)
    low = float(np.nanmin(matrix))
    high = float(np.nanmax(matrix))
    precision = float(accuracy.get("abs_mm", 0))
    constant = high - low <= max(1e-10, precision)
    ramp = _SHADES.strip()
    lines = [
        f"{view} {op} ({how})",
        f"{frame.axis_label('u')} right, {frame.axis_label('v')} up, {grid.col_mm:.5g} x {grid.row_mm:.5g} mm/cell",
        f"scale {low:.6g}..{high:.6g} mm  " + ("uniform within precision" if constant else ramp),
    ]
    labels = [drawing._row_label(grid, j) for j in range(grid.rows)]
    pad = max(map(len, labels))
    for label, row in zip(labels, matrix):
        chars = []
        for value in row:
            if not math.isfinite(value):
                chars.append(" ")
            elif constant:
                chars.append("#")
            else:
                chars.append(ramp[round((value - low) / (high - low) * (len(ramp) - 1))])
        lines.append(label.rjust(pad) + " |" + "".join(chars) + "|")
    data = {
        "text": "\n".join(lines),
        "value_min": low,
        "value_max": high,
        "sample_min": float(values.min()),
        "sample_max": float(values.max()),
        "remeasured": replayed,
        "samples": len(values),
        "units": "mm",
        "col_mm": float(grid.col_mm),
        "row_mm": float(grid.row_mm),
        "reduction": how,
    }
    record = {
        "op": op,
        "view": view,
        "source_hash": model.version_hash(),
        "reduction": how,
        "u0_mm": float(grid.u0),
        "v0_mm": float(grid.v0),
        "col_mm": float(grid.col_mm),
        "row_mm": float(grid.row_mm),
        "values_mm": [[float(v) if math.isfinite(v) else None for v in row] for row in matrix],
    }
    return Result(
        data=data,
        files={"grid": ctx.artifact("heatmap", record)},
        accuracy={"abs_mm": precision},
        method="raster",
        summary=f"{view} {how}: {low:.5g} to {high:.5g} mm from {len(values)} samples",
    )
