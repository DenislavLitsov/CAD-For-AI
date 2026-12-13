"""Run records and baselines (section 5.2, step 4): runs/r-<hex>/run.json, `baseline: last | none | <name> |
r:<run id>`, and the comparison that reports the largest relative metric changes.

`last` is the previous recorded run of the same pipeline name (the workspace's "runs" index, read before this run
is stored). A comparison covers every step node present in both runs that produced data: numeric scalar metrics
(and the components of short numeric vectors) whose values differ, ranked by |relative change|; delta_pct is None
when the baseline value is 0.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from cad_for_ai.core.errors import CadError

__all__ = ["TOP_CHANGES", "compare", "numeric_leaves", "resolve"]

TOP_CHANGES = 10


def resolve(ws: Any, name: str, setting: str | None) -> tuple[str | None, Mapping[str, Any] | None]:
    """(run id, run record) of the baseline `setting` for pipeline `name`; (None, None) for none or a first run."""
    text = (setting or "none").strip()
    if text in ("", "none"):
        return None, None
    if text == "last":
        rid = ws.last_run(name)
    elif text.startswith("r:"):
        rid = text
    else:
        rid = ws.baseline(text)  # E_REF_NOT_FOUND for unknown names
    if rid is None:
        return None, None
    try:
        return rid, ws.load_run(rid)
    except CadError as err:
        raise CadError(
            "E_REF_NOT_FOUND",
            f"baseline {text}: {err.msg}",
            "pass baseline=last, none, a baseline name or r:<run id> of a recorded run",
            param="baseline",
        ) from err


def numeric_leaves(data: Mapping[str, Any]) -> dict[str, float]:
    """Numeric scalar metrics of a step's data (and components of numeric vectors of up to 4 items)."""
    out: dict[str, float] = {}
    for key, value in data.items():
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            if math.isfinite(float(value)):
                out[str(key)] = float(value)
        elif (
            isinstance(value, (list, tuple))
            and 0 < len(value) <= 4
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value)
        ):
            for i, v in enumerate(value):
                if math.isfinite(float(v)):
                    out[f"{key}[{i}]"] = float(v)
    return out


def compare(
    baseline: Mapping[str, Any], steps: Mapping[str, Mapping[str, Any]], top: int = TOP_CHANGES
) -> list[list[Any]]:
    """Rows [path, a, b, delta_pct] of the `top` largest relative changes between the baseline run's steps and
    `steps` (node id -> record with "data"); path is "<node>.data.<metric>"."""
    old_steps = baseline.get("steps") or {}
    rows: list[tuple[float, list[Any]]] = []
    for nid, record in steps.items():
        old = old_steps.get(nid)
        if not isinstance(old, Mapping) or not isinstance(record, Mapping):
            continue
        a_data = numeric_leaves(old.get("data") or {})
        b_data = numeric_leaves(record.get("data") or {})
        for key in sorted(set(a_data) & set(b_data)):
            a, b = a_data[key], b_data[key]
            if a == b:
                continue
            delta_pct = (b - a) / abs(a) * 100.0 if a != 0 else None
            rank = abs(delta_pct) if delta_pct is not None else math.inf
            rows.append((rank, [f"{nid}.data.{key}", a, b, delta_pct]))
    rows.sort(key=lambda r: (-r[0], r[1][0]))
    return [row for _, row in rows[:top]]
