"""Bounded numeric samples for reviewing solved fields in the model's original coordinates.

Keep the full NPZ for engineering work. The separate JSON table lets a viewer display
actual solver nodes without opening an archive supplied by a project.
"""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

MAX_SAMPLES = 8192
COLUMNS = ("node", "x_mm", "y_mm", "z_mm", "von_mises_mpa", "displacement_mm")


def fingerprint(payload: dict) -> str:
    """Detect damaged or incomplete sample files. This is not a signature."""
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


def sample_indices(stress: np.ndarray, displacement: np.ndarray) -> np.ndarray:
    """Keep both ranges, then sample the remaining node order in strata.

    One fixed seed makes repeated runs reproducible. Jitter inside each stratum
    avoids cutting a regular voxel grid at the same offset on every row.
    """
    import numpy as np

    n = len(stress)
    if n <= MAX_SAMPLES:
        return np.arange(n)
    extrema = [np.argmin(a) for a in (stress, displacement)] + [np.argmax(a) for a in (stress, displacement)]
    edges = np.linspace(0, n, MAX_SAMPLES - 4 + 1, dtype=np.int64)
    picked = np.random.Generator(np.random.PCG64(0)).integers(edges[:-1], edges[1:])
    return np.unique(np.concatenate((picked, extrema)))


def continuum_samples(
    channels: list[tuple[str, np.ndarray, np.ndarray]], *, result: str, source_hash: str, kind: str, op: str
) -> dict:
    """Keep actual extrema in each channel. Static stresses and displacements use different grids."""
    import numpy as np

    fields = []
    limit = MAX_SAMPLES // len(channels)
    for metric, points, values in channels:
        count = len(points)
        if count <= limit:
            ids = np.arange(count)
        else:
            picked = np.linspace(0, count - 1, limit - 2, dtype=int)
            ids = np.unique(np.r_[picked, np.argmin(values), np.argmax(values)])
        fields.append(
            {"metric": metric, "count": count, "rows": [[int(i), *points[i].tolist(), float(values[i])] for i in ids]}
        )
    payload = {
        "cadforai_field": 2,
        "result": result,
        "hash": source_hash,
        "kind": kind,
        "operation": op,
        "fields": fields,
    }
    return {**payload, "sha256": fingerprint(payload)}


def samples(
    xyz: np.ndarray,
    stress: np.ndarray,
    displacement: np.ndarray,
    *,
    result: str,
    source_hash: str,
    kind: str,
    part: str | None,
    mode: str,
    voxel_mm: float,
) -> dict:
    """Leave every retained node at its undeformed position. Do not interpolate a CAD surface."""
    ids = sample_indices(stress, displacement)
    payload = {
        "cadforai_field": 1,
        "result": result,
        "hash": source_hash,
        "kind": kind,
        "part": part,
        "mode": mode,
        "voxel_mm": voxel_mm,
        "nodes": len(xyz),
        "cols": list(COLUMNS),
        "rows": [[int(i), *xyz[i].tolist(), float(stress[i]), float(displacement[i])] for i in ids],
    }
    return {**payload, "sha256": fingerprint(payload)}
