"""Layer inspection and explicit handoff of local slice results to a writable project."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import secrets
import shutil
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cad_for_ai.viewer.jobs import ViewerError

_RECORD = 24  # x0, y0, x1, y1, width, feature as six little-endian float32s
_MAX_MOVES = 6_000_000
_MAX_LAYERS = 20_000
_MAX_BYTES = 1024**3
_MAX_REVIEWS = 4
_FILES = ("source.stl", "preview.gcode", "layers.csv", "report.json")


def _fill(root: Path, model: str, toolpath: str, dest: Path) -> tuple[dict, dict]:
    from cad_for_ai import call
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.execute import in_process

    unavailable = {"verdict": "incomplete", "compared": 0, "missing": None, "min_ratio": None}
    try:
        with in_process():
            result = call("gcode.fill", workspace=root, model=model, toolpath=toolpath, min_ratio=0.95, cache=False)
        if not result.ok:
            return {**unavailable, "error": result.error.code}, {}
        path = (root / result.files["per_layer"]).resolve()
        if not path.is_relative_to(root.resolve()) or path.stat().st_size > 8 * 1024**2:
            return unavailable, {}
        with path.open(encoding="ascii", newline="") as stream:
            entries = list(csv.DictReader(stream))
        checks = {}
        missing = 0
        for item in entries:
            layer = int(item["layer"])
            if layer < 0:
                missing += 1
                continue
            checks[layer] = {
                "judged": item["judged"] == "1",
                "ratio": float(item["ratio"]) if item["ratio"] else None,
                "reason": item["reason"],
            }
        summary = {
            # A single printed layer can be judged but have only a first-layer
            # exception, leaving the check with no numerical verdict.
            "verdict": (result.verdict or "incomplete") if result.data["layers_compared"] else "incomplete",
            "compared": result.data["layers_compared"],
            "total": result.data["layers_total"],
            "in_minimum": result.data["layers_in_minimum"],
            "excluded": result.data["layers_excluded"],
            "reasons": result.data["layer_reasons"]["rows"],
            "min_ratio": result.data["min_ratio"],
            "missing": missing,
            "warnings": [w["code"] for w in result.warn],
        }
        staged = dest / "layers.partial"
        shutil.copyfile(path, staged)
        staged.rename(dest / "layers.csv")
        return summary, checks
    except (CadError, OSError, ValueError, KeyError):
        return unavailable, {}


def build_review(workspace: Path, model: str, toolpath: str, dest: Path) -> bool:
    """Prepare a bounded view of the same toolpath the slicer operation already parsed."""
    import numpy as np

    from cad_for_ai.core.workspace import Workspace
    from cad_for_ai.kernel.toolpath import FEATURES, ToolpathModel
    from cad_for_ai.lib.gcode.compare import retraction_count

    tp = Workspace(workspace).load(toolpath)
    if not isinstance(tp, ToolpathModel) or tp.process != "fdm" or not 0 < len(tp) <= _MAX_MOVES:
        return False
    data = tp.cols
    indices = np.flatnonzero(data["layer"] >= 0)
    if not len(indices):
        return False
    if np.any(np.diff(data["layer"][indices]) < 0):
        indices = indices[np.argsort(data["layer"][indices], kind="stable")]
    ids, starts = np.unique(data["layer"][indices], return_index=True)
    if len(ids) > _MAX_LAYERS:
        return False
    dest.mkdir()
    fill, checks = _fill(workspace, model, toolpath, dest)
    rows = []
    low = np.full(2, np.inf)
    high = np.full(2, -np.inf)
    with (dest / "paths.bin").open("xb") as stream:
        for layer, first, end in zip(ids, starts, [*starts[1:], len(indices)]):
            batch = indices[first:end]
            kinds = data["kind"][batch]
            printing = kinds == 1
            if not np.any(printing):
                continue
            xy = np.column_stack([data[k][batch] for k in ("x0_mm", "y0_mm", "x1_mm", "y1_mm")])
            material = xy[printing].reshape(-1, 2)
            low = np.minimum(low, material.min(axis=0))
            high = np.maximum(high, material.max(axis=0))
            width = data["width_mm"][batch]
            feature = np.where(
                printing, data["feature"][batch].astype(int), np.where(kinds == 0, -1, -kinds.astype(int))
            )
            moves = np.column_stack((xy, width, feature)).astype("<f4")
            if not np.isfinite(moves).all():
                return False
            rows.append(
                {
                    "number": int(layer),
                    "start": stream.tell(),
                    "moves": len(batch),
                    "z_mm": float(np.median(data["z1_mm"][batch][printing])),
                    "volume_mm3": float(data["e_mm3"][batch][printing].sum()),
                    "travel_mm": float(np.linalg.norm(xy[kinds == 0, 2:] - xy[kinds == 0, :2], axis=1).sum()),
                    "retract_restore_moves": int(np.count_nonzero(kinds == 2)),
                    **checks.get(int(layer), {}),
                }
            )
            stream.write(moves.tobytes())
    if not rows:
        return False
    summary = {
        "bounds": [*low.tolist(), *high.tolist()],
        "layers": rows,
        "features": FEATURES,
        "fill": fill,
        "retractions": retraction_count(tp),
        "plate_transform": tp.plate_transform.tolist() if tp.plate_transform is not None else None,
    }
    # The parent uses the index as a completion marker. Publish it only after
    # the complete mesh and binary paths are safely closed.
    shutil.copyfile(workspace / "part.stl", dest / "source.stl")
    staged = dest / "index.partial"
    staged.write_text(json.dumps(summary, allow_nan=False, separators=(",", ":")), encoding="ascii")
    staged.rename(dest / "index.json")
    return True


@dataclass
class _Record:
    folder: Path
    summary: dict
    size: int
    source: dict
    saved: str | None = None


class Reviews:
    """Review identifiers are per viewer instance. Browser input never specifies paths."""

    def __init__(self, base: Path):
        self.base = base
        self.lock = threading.Lock()
        self.entries: dict[str, _Record] = {}

    def retain(self, output: Path, args: dict, report: dict) -> str | None:
        review = output.parent / "review"
        if not (review / "index.json").is_file() or not (review / "source.stl").is_file():
            return None
        size = output.stat().st_size + sum(p.stat().st_size for p in review.iterdir())
        if size > _MAX_BYTES:
            return None
        summary = json.loads((review / "index.json").read_bytes())
        token = secrets.token_hex(16)
        directory = self.base / ("print-" + token)
        source = {key: args[key] for key in ("model", "v", "expected", "part", "pose") if key in args}
        try:
            os.link(output, review / "preview.gcode")
        except OSError:
            shutil.copyfile(output, review / "preview.gcode")
        review.rename(directory)
        with self.lock:
            while len(self.entries) >= _MAX_REVIEWS or sum(r.size for r in self.entries.values()) + size > _MAX_BYTES:
                oldest = self.entries.pop(next(iter(self.entries)))
                shutil.rmtree(oldest.folder, ignore_errors=True)
            self.entries[token] = _Record(
                directory, {**summary, "source": source, "output": dict(report)}, size, source
            )
        return token

    def _record(self, token: str) -> _Record:
        if not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{32}", token) or token not in self.entries:
            raise ViewerError(404, "E_REF_NOT_FOUND", "This slice preview has expired. Slice the model again.")
        return self.entries[token]

    def summary(self, token: str) -> dict:
        with self.lock:
            entry = self._record(token)
            # Compare only the same exact geometry, revision, assembly part and pose.
            # Do not expose a handle that could be used to save a different preview.
            alternatives = [
                {"output": previous.summary["output"], "fill": previous.summary["fill"]}
                for previous in reversed(self.entries.values())
                if previous is not entry and previous.source == entry.source
            ]
            return {**entry.summary, "saved": entry.saved, "alternatives": alternatives}

    def layer(self, token: str, index: int) -> bytes:
        with self.lock:
            record = self._record(token)
            rows = record.summary["layers"]
            if not 0 <= index < len(rows):
                raise ValueError("Choose a displayed layer.")
            row = rows[index]
            with (record.folder / "paths.bin").open("rb") as stream:
                stream.seek(row["start"])
                expected = row["moves"] * _RECORD
                result = stream.read(expected)
                if len(result) != expected:
                    raise ViewerError(410, "E_VIEW_INCOMPLETE", "Incomplete layer data. Slice again.")
                return result

    def save(self, project: Any, token: str) -> dict:
        """Publish a complete immutable set under a fresh name on explicit user request."""
        with self.lock:
            record = self._record(token)
            if project.read_only or not project.available() or "model" not in record.source:
                raise ViewerError(403, "E_VIEW_LOOK_ONLY", "Save the model to a writable project before slicing.")
            if record.saved:
                return {"folder": record.saved}
            target = record.source
            name, version = target["model"], target["v"]
            path = project.root / f"slice-{name}-v{version}-{token[:10]}"
            with tempfile.TemporaryDirectory(dir=project.root, prefix=".slice-") as stage:
                stage = Path(stage)
                digests = {}
                for file in _FILES[:-1]:
                    source = record.folder / file
                    if file == "layers.csv" and not source.exists():
                        continue
                    shutil.copyfile(source, stage / file)
                    with (stage / file).open("rb") as stream:
                        digest = hashlib.sha256()
                        for block in iter(lambda: stream.read(1024**2), b""):
                            digest.update(block)
                        digests[file] = digest.hexdigest()
                metadata = {k: record.summary[k] for k in ("source", "output", "fill")}
                metadata.update(
                    cadforai_slice=1,
                    sha256=digests,
                    units="mm",
                    plate_transform=record.summary.get("plate_transform"),
                )
                (stage / "report.json").write_text(json.dumps(metadata, indent=2, allow_nan=False), encoding="utf-8")
                with project.ws.lock():
                    versions = project.ws.names().get(name, [])
                    if not project.available() or not any(
                        r["v"] == version and r["hash"] == target["expected"] for r in versions
                    ):
                        raise ViewerError(409, "E_VIEW_STALE_REV", "The reviewed model is no longer available.")
                    if os.path.lexists(path):
                        raise ViewerError(409, "E_VIEW_STALE_REV", "A slice already occupies this location.")
                    stage.rename(path)
            record.saved = path.name
            return {"folder": path.name}
