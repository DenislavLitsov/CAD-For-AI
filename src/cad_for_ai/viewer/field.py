"""Read bounded, revision-specific FE samples without interpreting a project's array archives."""

from __future__ import annotations

import math
import os
import re
import stat
from pathlib import Path
from typing import Any

from cad_for_ai.core.workspace import Workspace, parse_record
from cad_for_ai.lib.fe.field_samples import COLUMNS, MAX_SAMPLES, fingerprint
from cad_for_ai.viewer.jobs import ViewerError

_MAX_BYTES = 2 * 1024**2
_PART = re.compile(r"[a-z][a-z0-9_-]{0,63}")
_OP = re.compile(r"fe\.(voxel_static|tet_static|modal|thermal|buckling)@1\.\d+\.\d+")
_CODE = re.compile(r"W_[A-Z0-9_]{1,64}")


def _record(path: Path) -> dict:
    stat_before = path.lstat()
    if (
        not stat.S_ISREG(stat_before.st_mode)
        or stat_before.st_nlink != 1
        or getattr(stat_before, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or stat_before.st_size > _MAX_BYTES
        or path.resolve(strict=True) != path
    ):
        raise ValueError
    with path.open("rb") as stream:
        if not os.path.samestat(stat_before, os.fstat(stream.fileno())):
            raise ValueError
        raw = stream.read(_MAX_BYTES + 1)
    if len(raw) != stat_before.st_size:
        raise ValueError
    record = parse_record(raw)
    if not isinstance(record, dict):
        raise TypeError
    return record


def _number(value: Any) -> bool:
    return type(value) in (float, int) and abs(value) <= 1e308 and math.isfinite(value)


def _comparison(data: dict) -> dict | None:
    """Expose just the checked grid comparison, never free-form solver inputs or labels."""
    if "comparison_voxel_mm" not in data:
        return None
    coarse, change = data["comparison_voxel_mm"], data["max_grid_change_ratio"]
    metric, limit = data["grid_sensitive_metric"], data.get("grid_tolerance_ratio")
    if (
        not _number(coarse)
        or coarse <= data["voxel_mm"]
        or not _number(change)
        or not 0 <= change <= 1
        or metric not in ("max_disp_mm", "max_von_mises_mpa", "strain_energy_nmm", "utilisation_ratio")
        or (limit is not None and (not _number(limit) or not 0 <= limit <= 1))
        or data.get("grid_within_tolerance") is not (None if limit is None else change <= limit)
    ):
        raise ValueError
    return {"coarse_mm": coarse, "max_change_ratio": change, "metric": metric, "limit_ratio": limit}


def _validate(samples: dict, data: dict) -> None:
    nodes = samples["nodes"]
    rows = samples["rows"]
    step = samples["voxel_mm"]
    if (
        samples["cols"] != list(COLUMNS)
        or type(nodes) is not int
        or not 1 <= nodes < 2**53
        or type(data["dofs"]) is not int
        or nodes * 3 != data["dofs"]
        or not _number(step)
        or step <= 0
        or not _number(data["voxel_mm"])
        or step != data["voxel_mm"]
        or not isinstance(rows, list)
        or not 1 <= len(rows) <= min(nodes, MAX_SAMPLES)
        or (nodes <= MAX_SAMPLES and len(rows) != nodes)
        or (nodes > MAX_SAMPLES and len(rows) < MAX_SAMPLES - 4)
    ):
        raise ValueError
    previous = -1
    for row in rows:
        if (
            not isinstance(row, list)
            or len(row) != len(COLUMNS)
            or type(row[0]) is not int
            or not previous < row[0] < nodes
            or not all(_number(v) for v in row[1:])
            or min(row[4:]) < 0
            or max(map(abs, row[1:])) > 1e30
        ):
            raise ValueError
        previous = row[0]
    for column, metric in [(4, "max_von_mises_mpa"), (5, "max_disp_mm")]:
        if not _number(data[metric]) or max(row[column] for row in rows) != data[metric]:
            raise ValueError


def _continuum(samples: dict, full: dict, kind: str, ref: str) -> dict:
    """Verify the bounded table against stored scalar results without opening the NPZ archive."""
    data = full["data"]
    op = full["op"].split("@")[0]
    fields = samples["fields"]
    size = data["size_mm"]
    nodes, elements = data["nodes"], data["elements"]
    if (
        type(samples["cadforai_field"]) is not int
        or samples["cadforai_field"] != 2
        or samples["operation"] != op
        or samples["kind"] != kind
        or kind not in ("mesh", "brep")
        or type(nodes) is not int
        or not 1 <= nodes < 2**32
        or type(elements) is not int
        or not 1 <= elements < 2**32
        or not _number(size)
        or size <= 0
        or not isinstance(fields, list)
        or not 1 <= len(fields) <= 24
    ):
        raise ValueError
    expected: list[tuple[str, int, float, float | None]]
    if op == "fe.tet_static":
        expected = [
            ("von_mises_mpa", 4 * elements, data["max_von_mises_mpa"], None),
            ("displacement_mm", nodes, data["max_disp_mm"], None),
        ]
    elif op == "fe.thermal":
        expected = [("temperature_degc", nodes, data["max_temp_degc"], None)]
    else:
        values = data["freqs_hz" if op == "fe.modal" else "load_factors"]
        if not isinstance(values, list) or len(values) != len(fields) or not all(_number(v) and v > 0 for v in values):
            raise ValueError
        expected = [("mode", nodes, 1.0, v) for v in values]
    if len(fields) != len(expected):
        raise ValueError
    groups = []
    for field, (metric, count, peak, mode) in zip(fields, expected):
        rows = field["rows"]
        limit = min(MAX_SAMPLES // len(fields), count)
        if (
            field.get("metric") != metric
            or type(field["count"]) is not int
            or field["count"] != count
            or not isinstance(rows, list)
            or not max(1, limit - 2) <= len(rows) <= limit
        ):
            raise ValueError
        last = -1
        for row in rows:
            if (
                not isinstance(row, list)
                or len(row) != 5
                or type(row[0]) is not int
                or not last < row[0] < count
                or not all(_number(v) and abs(v) <= 1e30 for v in row[1:])
                or (metric != "temperature_degc" and row[4] < 0)
            ):
                raise ValueError
            last = row[0]
        if not _number(peak) or not math.isclose(max(r[4] for r in rows), peak, rel_tol=1e-12):
            raise ValueError
        if metric == "temperature_degc" and (
            not _number(data["min_temp_degc"]) or min(r[4] for r in rows) != data["min_temp_degc"]
        ):
            raise ValueError
        groups.append({"metric": metric, "count": count, "rows": rows, "mode_value": mode})
    return {
        "result": full["id"],
        "model": ref,
        "hash": samples["hash"],
        "operation": op,
        "size_mm": size,
        "nodes": nodes,
        "elements": elements,
        "fields": groups,
    }


def read_field(ws: Workspace, result: str, ref: str, expected: str, kind: str) -> dict:
    """Return only the public table and its numerical limits. A checksum detects accidental changes."""
    try:
        # Derive both paths from the result ID. Never open a path from files,
        # inputs or an HTTP parameter, even when it happens to be local.
        record_path = ws.result_path(result)
        field_path = ws.state / "out" / (record_path.stem + "-fe_nodes.json")
        full = _record(record_path)
        if full.get("id") != result or full.get("ok") is not True or not _OP.fullmatch(full["op"]):
            raise ValueError
        if full["inputs"]["model"] != ref:
            raise ViewerError(409, "E_VIEW_STALE_REV", "This result belongs to another model revision.")
        if not full.get("files", {}).get("field_samples"):
            raise ViewerError(404, "E_REF_NOT_FOUND", "No saved field samples. Recalculate this revision.")
        if full["files"]["field_samples"] != field_path.relative_to(ws.root).as_posix():
            raise ValueError
        samples = _record(field_path)
        if samples.pop("sha256") != fingerprint(samples):
            raise ValueError
        if samples["hash"] != expected or samples["result"] != result:
            raise ViewerError(409, "E_VIEW_STALE_REV", "The field samples do not match this result and revision.")
        if not full["op"].startswith("fe.voxel_static@"):
            return _continuum(samples, full, kind, ref)
        part = samples["part"]
        if (
            type(samples["cadforai_field"]) is not int
            or samples["cadforai_field"] != 1
            or samples["kind"] != kind
            or kind not in ("brep", "mesh", "asm")
            or samples["mode"] not in ("model", "printed")
            or samples["mode"] != full["inputs"]["mode"]
            or (kind == "asm" and not _PART.fullmatch(part))
            or (kind != "asm" and part is not None)
            or full["data"]["converged"] is not True
            or full["verdict"] not in ("pass", "warn", "fail", "incomplete")
        ):
            raise ValueError
        _validate(samples, full["data"])
        accuracy = {}
        for metric in ("rel", "stress_rel", "stress_sensitivity"):
            value = full["accuracy"].get(metric)
            if value is not None:
                if not _number(value) or value < 0:
                    raise ValueError
                accuracy[metric] = value
        if "rel" not in accuracy or "stress_rel" not in accuracy:
            raise ValueError
        warnings = list(dict.fromkeys(w["code"] for w in full.get("warn", []) if _CODE.fullmatch(w["code"])))
        return {
            "result": result,
            "model": ref,
            "hash": expected,
            "mode": samples["mode"],
            "part": part,
            "nodes": samples["nodes"],
            "voxel_mm": samples["voxel_mm"],
            "cols": list(COLUMNS),
            "rows": samples["rows"],
            "accuracy": accuracy,
            "grid": _comparison(full["data"]),
            "verdict": full["verdict"],
            "warnings": warnings,
        }
    except FileNotFoundError as exc:
        raise ViewerError(404, "E_REF_NOT_FOUND", "Field data unavailable. Recalculate this revision.") from exc
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, OverflowError) as exc:
        raise ViewerError(
            422, "E_MODEL_INVALID", "Could not verify the saved field. Recalculate this revision."
        ) from exc
