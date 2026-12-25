"""Kernel guards (section 4.10.6, appendix A): validated manifold results, orientation-proof 2D sections, the
normative check-status rule and spatial clustering of findings.

Kernel warnings: kernel code reports warnings through `warn(code, msg, ctx=..., **data)`. With a Ctx they go to
`ctx.warn`; without one they are appended to the innermost `collect_warnings()` block of the current context (the
runtime wraps each op run in one and forwards them to the envelope), and outside any block they are issued as
Python warnings of category `KernelWarning`, so they are never silently lost.
"""

from __future__ import annotations

import contextvars
import math
import warnings
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

import manifold3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.types import Vec3

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx

__all__ = [
    "LENGTH_MM",
    "Cluster",
    "KernelWarning",
    "below",
    "checked",
    "cluster",
    "collect_warnings",
    "section",
    "status",
    "warn",
]

EMPTY_FIX = (
    "check for a clockwise outline (sections are built even-odd), operands that do not overlap (intersect) or are "
    "apart, and a cutter that swallows the part (cut)"
)


class KernelWarning(UserWarning):
    """A W_* kernel warning issued outside any Ctx or collect_warnings() block."""

    def __init__(self, code: str, msg: str, data: dict[str, Any] | None = None) -> None:
        super().__init__(f"{code}: {msg}")
        self.code = code
        self.msg = msg
        self.data = dict(data or {})


_SINK: contextvars.ContextVar[list[dict[str, Any]] | None] = contextvars.ContextVar("cadforai_kernel_warnings")


def warn(code: str, msg: str, *, ctx: Ctx | None = None, **data: Any) -> None:
    """Report a registered W_* warning: to ctx.warn, else to the active collect_warnings() list, else as a Python
    KernelWarning."""
    if ctx is not None:
        ctx.warn(code, msg, **data)
        return
    sink = _SINK.get(None)
    if sink is not None:
        sink.append({"code": code, "msg": msg, **data})
        return
    warnings.warn(KernelWarning(code, msg, data), stacklevel=3)


@contextmanager
def collect_warnings() -> Iterator[list[dict[str, Any]]]:
    """Collect kernel warnings issued without a Ctx in this context (threads started with a copied context share
    the list); yields the list of {"code", "msg", **data} records."""
    records: list[dict[str, Any]] = []
    token = _SINK.set(records)
    try:
        yield records
    finally:
        _SINK.reset(token)


def checked(
    m: manifold3d.Manifold,
    *,
    op: str,
    expect_bodies: int | None = None,
    sliver_mm3: float = 1e-3,
    ctx: Ctx | None = None,
) -> manifold3d.Manifold:
    """Validate a manifold result: status != NoError -> E_GEOM_OP_FAILED; empty -> E_GEOM_EMPTY (hint: clockwise
    outline? operands apart? cutter swallowed the part?); bodies < sliver_mm3 removed + W_SLIVERS_REMOVED; count
    mismatch -> E_GEOM_BODIES (regression R-core-0002)."""
    st = m.status()
    if st != manifold3d.Error.NoError:
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"{op}: the kernel reported {getattr(st, 'name', st)}",
            "check the inputs for non-finite or out-of-range values; repair them with mesh.repair",
        )
    if m.is_empty() or m.num_tri() == 0:
        raise CadError("E_GEOM_EMPTY", f"{op}: the result is empty", EMPTY_FIX)
    if sliver_mm3 <= 0 and expect_bodies is None:
        return m
    bodies = m.decompose()
    n = len(bodies)
    if sliver_mm3 > 0:
        volumes = [abs(b.volume()) for b in bodies]
        small = [i for i, v in enumerate(volumes) if v < sliver_mm3]
        if small:
            keep = [bodies[i] for i in range(n) if i not in set(small)]
            if not keep:
                raise CadError(
                    "E_GEOM_EMPTY",
                    f"{op}: the result holds only slivers (total {sum(volumes):.3g} mm3 < {sliver_mm3:g} mm3 each)",
                    EMPTY_FIX,
                )
            removed = sum(volumes[i] for i in small)
            warn(
                "W_SLIVERS_REMOVED",
                f"{op}: removed {len(small)} sliver bod{'y' if len(small) == 1 else 'ies'} "
                f"({removed:.3g} mm3, each < {sliver_mm3:g} mm3)",
                ctx=ctx,
                count=len(small),
                volume_mm3=removed,
            )
            m = keep[0] if len(keep) == 1 else manifold3d.Manifold.batch_boolean(keep, manifold3d.OpType.Add)
            n = len(keep)
    if expect_bodies is not None and n != expect_bodies:
        raise CadError(
            "E_GEOM_BODIES",
            f"{op}: expected {expect_bodies} bod{'y' if expect_bodies == 1 else 'ies'}, got {n}",
            "check that the operands touch or overlap as intended (or drop expect_bodies)",
            param="expect_bodies",
        )
    return m


def section(
    contours: Sequence[np.ndarray], *, fill: Literal["even_odd", "non_zero"] = "even_odd"
) -> manifold3d.CrossSection:
    """A CrossSection of any orientation: never the positive fill rule (clockwise outlines vanish there); empty ->
    E_GEOM_EMPTY (regression R-core-0001). A contour with a non-finite point raises E_PARAM_TYPE naming it (dropping
    it would silently fill a hole); contours with fewer than 3 points enclose nothing and are left out."""
    if fill not in ("even_odd", "non_zero"):
        raise CadError(
            "E_PARAM_RANGE",
            f"fill {fill!r} is not allowed (the positive rule drops clockwise outlines)",
            "use fill='even_odd' or 'non_zero'",
            param="fill",
            allowed=["even_odd", "non_zero"],
        )
    loops = []
    for k, c in enumerate(contours):
        a = np.ascontiguousarray(np.asarray(c, dtype=np.float64).reshape(-1, 2))
        if not np.isfinite(a).all():
            bad = int(np.flatnonzero(~np.isfinite(a).all(axis=1))[0])
            raise CadError(
                "E_PARAM_TYPE",
                f"contour {k} has a non-finite point (point {bad} of {len(a)})",
                "pass finite coordinates; check the outline's source (a failed offset or projection gives NaN)",
            )
        if len(a) > 1 and np.array_equal(a[0], a[-1]):
            a = a[:-1]
        if len(a) >= 3:
            loops.append(a)
    if not loops:
        raise CadError("E_GEOM_EMPTY", "the outline has no closed contour with 3 or more points", EMPTY_FIX)
    cs = manifold3d.CrossSection.even_odd(loops) if fill == "even_odd" else manifold3d.CrossSection.non_zero(loops)
    if cs.is_empty() or cs.area() <= 0.0:
        raise CadError(
            "E_GEOM_EMPTY", "the outline encloses no area (degenerate or self-cancelling contours)", EMPTY_FIX
        )
    return cs


LENGTH_MM = 1e-3  # how exactly walls, gaps and layer sections are measured


def below(value: float, limit: float, tol: float = LENGTH_MM) -> bool:
    """Whether a measured value lies below its limit by more than its accuracy. At the limit is not below it, and the
    last digit of a computed length says nothing (0.34999999999999865 against 0.35). For an upper limit turn it round:
    below(limit, value)."""
    return float(limit) - float(value) > tol * (1.0 + 1e-9)


def _number(x: Any) -> bool:
    return isinstance(x, (int, float, np.integer, np.floating)) and not isinstance(x, (bool, np.bool_))


def status(
    value: Any, limit: Any, cmp: str, tol: float, near_policy: str = "warn", sev: str = "fail"
) -> tuple[str, float | None]:
    """The normative rule of 4.6 -> (status, margin): margin = limit - value for <= <, value - limit for >= >,
    -|value - limit| for == on numbers, None otherwise; near when tol > 0 and |margin| <= tol (fail instead when
    near_policy is fail and margin < 0, pass when it is pass); sev when violated; else pass.

    A value equal to its limit is not violated for <=, >= and ==. limit None (nothing to compare) passes; value None
    (not measured) gives `sev`. Non-finite margins are returned as None."""
    if cmp not in ("<=", "<", ">=", ">", "==", "!="):
        raise ValueError(f"cmp must be one of <= < >= > == !=, not {cmp!r}")
    if sev not in ("fail", "warn"):
        raise ValueError(f"sev must be 'fail' or 'warn', not {sev!r}")
    if near_policy not in ("warn", "fail", "pass"):
        raise ValueError(f"near_policy must be 'warn', 'fail' or 'pass', not {near_policy!r}")
    if limit is None:
        return "pass", None
    if value is None:
        return sev, None
    margin: float | None = None
    if _number(value) and _number(limit):
        v, lim = float(value), float(limit)
        if cmp in ("<=", "<"):
            margin = lim - v
        elif cmp in (">=", ">"):
            margin = v - lim
        elif cmp == "==":
            margin = -abs(v - lim)
        if margin is not None:
            margin = margin + 0.0 if math.isfinite(margin) else None
    ops = {
        "<=": lambda a, b: a <= b,
        "<": lambda a, b: a < b,
        ">=": lambda a, b: a >= b,
        ">": lambda a, b: a > b,
        "==": lambda a, b: a == b,
        "!=": lambda a, b: a != b,
    }
    try:
        violated = not bool(ops[cmp](value, limit))
    except TypeError:
        violated = True
    tol_f = float(tol) if tol is not None else 0.0
    if tol_f > 0 and margin is not None and abs(margin) <= tol_f:
        if near_policy == "fail" and margin < 0:
            return "fail", margin
        return ("pass" if near_policy == "pass" else "near"), margin
    if violated:
        return sev, margin
    return "pass", margin


@dataclass(frozen=True)
class Cluster:
    """A cluster of nearby problem points: worst spot, bbox extent, number of points merged, summed size."""

    at_mm: Vec3
    extent_mm: tuple[float, ...]
    count: int
    size: float


def cluster(points: np.ndarray, sizes: np.ndarray, radius_mm: float = 2.0) -> list[Cluster]:
    """Merge points closer than radius_mm (cKDTree + union-find), largest size first.

    Each cluster reports the point of largest size as `at_mm`, the bounding box (xmin, ymin, zmin, xmax, ymax, zmax)
    as `extent_mm`, the number of points and the summed size; ties are ordered by position (x, then y, then z)."""
    p = np.asarray(points, dtype=np.float64)
    if p.size == 0:
        return []
    p = p.reshape(len(p), -1)
    if p.shape[1] == 2:
        p = np.hstack([p, np.zeros((len(p), 1))])
    if p.shape[1] != 3:
        raise ValueError("points must have shape (n, 3) or (n, 2)")
    s = np.asarray(sizes, dtype=np.float64).reshape(-1)
    if len(s) != len(p):
        raise ValueError(f"{len(s)} sizes for {len(p)} points")
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    pairs = cKDTree(p).query_pairs(r=float(radius_mm), output_type="ndarray") if radius_mm > 0 else None
    n = len(p)
    if pairs is None or len(pairs) == 0:
        labels = np.arange(n)
    else:
        graph = coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(n, n))
        _, labels = connected_components(graph, directed=False)
    out = []
    for lab in np.unique(labels):
        idx = np.flatnonzero(labels == lab)
        sub = p[idx]
        worst = idx[np.lexsort((p[idx, 2], p[idx, 1], p[idx, 0], -s[idx]))[0]]
        lo, hi = sub.min(axis=0), sub.max(axis=0)
        out.append(
            Cluster(
                at_mm=(float(p[worst, 0]), float(p[worst, 1]), float(p[worst, 2])),
                extent_mm=(float(lo[0]), float(lo[1]), float(lo[2]), float(hi[0]), float(hi[1]), float(hi[2])),
                count=len(idx),
                size=float(s[idx].sum()),
            )
        )
    out.sort(key=lambda c: (-c.size, c.at_mm))
    return out
