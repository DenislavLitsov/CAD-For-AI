"""Differences between two stored results (report.diff, section 8.15).

Both envelopes are flattened to leaf paths: data.<key> (nested keys joined with ".", list items as [i], tables as
<table>.<first cell>.<column>; a first cell that repeats within the table (sweep rows, report card groups) keys its
rows as <first cell>[k], k counting its rows in table order, so no row hides another), verdict,
checks.<id>.status and checks.<id>.value, and summary is left out.
A changed numeric leaf reports delta = b - a and delta_pct = delta / |a| x 100 (None when a is 0); other leaves
report a and b. Rows are ordered by |delta_pct| (non-numeric and a = 0 changes first), then path.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

__all__ = ["diff", "flatten"]


def _is_number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _walk(value: Any, prefix: str, out: dict[str, Any]) -> None:
    if isinstance(value, Mapping):
        if set(value) == {"cols", "rows"} and isinstance(value.get("rows"), list):
            cols = [str(c) for c in value.get("cols") or []]
            rows = [r for r in value["rows"] if isinstance(r, (list, tuple)) and r]
            firsts = [str(r[0]) for r in rows]
            seen: dict[str, int] = {}
            for i, row in enumerate(rows):
                first = firsts[i]
                if not cols:
                    key = str(i)
                elif firsts.count(first) > 1:  # a repeated first cell: its k-th row
                    key = f"{first}[{seen.get(first, 0)}]"
                    seen[first] = seen.get(first, 0) + 1
                else:
                    key = first
                for col, cell in zip(cols[1:], row[1:]):
                    _walk(cell, f"{prefix}.{key}.{col}", out)
            return
        if not value:
            out[prefix] = {}
            return
        for k, v in value.items():
            _walk(v, f"{prefix}.{k}" if prefix else str(k), out)
        return
    if isinstance(value, (list, tuple)):
        if not value:
            out[prefix] = []
            return
        for i, v in enumerate(value):
            _walk(v, f"{prefix}[{i}]", out)
        return
    out[prefix] = value


def flatten(full: Mapping[str, Any]) -> dict[str, Any]:
    """Leaf path -> value of a full envelope (data, verdict, check statuses and values)."""
    out: dict[str, Any] = {}
    _walk(full.get("data") or {}, "data", out)
    out["verdict"] = full.get("verdict")
    for c in full.get("checks") or ():
        if isinstance(c, Mapping) and c.get("id") is not None:
            out[f"checks.{c['id']}.status"] = c.get("status")
            out[f"checks.{c['id']}.value"] = c.get("value")
    if not full.get("ok", True):
        err = full.get("error") or {}
        out["error.code"] = err.get("code") if isinstance(err, Mapping) else str(err)
    return out


def diff(a: Mapping[str, Any], b: Mapping[str, Any]) -> tuple[list[list[Any]], int]:
    """(rows [path, a, b, delta, delta_pct] of changed leaves, number of unchanged leaves)."""
    fa, fb = flatten(a), flatten(b)
    rows: list[tuple[float, list[Any]]] = []
    unchanged = 0
    for path in sorted(set(fa) | set(fb)):
        va, vb = fa.get(path), fb.get(path)
        if _same(va, vb):
            unchanged += 1
            continue
        if _is_number(va) and _is_number(vb):
            delta = float(vb) - float(va)
            pct = delta / abs(float(va)) * 100.0 if float(va) != 0 else None
            rank = abs(pct) if pct is not None else math.inf
            rows.append((rank, [path, va, vb, delta, pct]))
        else:
            rows.append((math.inf, [path, va, vb, None, None]))
    rows.sort(key=lambda r: (-r[0], r[1][0]))
    return [r for _, r in rows], unchanged


def _same(a: Any, b: Any) -> bool:
    if _is_number(a) and _is_number(b):
        return float(a) == float(b)
    return bool(a == b) and type(a) is type(b) or (a is None and b is None)
