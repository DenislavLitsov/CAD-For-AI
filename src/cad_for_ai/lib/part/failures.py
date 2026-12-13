"""Failure handling of the part.* and sheet.* ops (section 8.4): every result is checked with BRepCheck_Analyzer
(invalid -> E_GEOM_OP_FAILED), kernel exceptions become coded errors with a fix, and failed fillets compute the
largest radius that works on the same edges so the error carries `retry.radius_mm` (0.95 x that radius).

OCP and build123d are imported inside the functions.
"""

from __future__ import annotations

import contextlib
import math
from collections.abc import Callable, Iterator, Sequence
from typing import Any

from cad_for_ai.core.errors import CadError

__all__ = [
    "RETRY_FACTOR",
    "check_result",
    "count_solids",
    "kernel_errors",
    "max_radius",
    "retry_value",
]

RETRY_FACTOR = 0.95  # the retry radius is this fraction of the largest radius that works


def retry_value(limit: float, factor: float = RETRY_FACTOR) -> float:
    """A retry value safely below `limit`: factor x limit rounded down to 0.001 mm (never above the limit)."""
    v = math.floor(factor * float(limit) * 1000.0) / 1000.0
    return max(v, 0.0)


@contextlib.contextmanager
def kernel_errors(
    what: str, fix: str, *, param: str | None = None, retry: dict[str, Any] | None = None
) -> Iterator[None]:
    """Turn OCP / build123d failures inside the block into E_GEOM_OP_FAILED "<what> failed: <reason>" with `fix`
    (CadErrors pass through unchanged)."""
    try:
        yield
    except CadError:
        raise
    except (KeyboardInterrupt, SystemExit, MemoryError):
        raise
    except Exception as exc:
        reason = str(exc).strip().splitlines()[0][:160] if str(exc).strip() else type(exc).__name__
        raise CadError("E_GEOM_OP_FAILED", f"{what} failed: {reason}", fix, param=param, retry=retry) from exc


def count_solids(shape: Any) -> int:
    """The number of solids in a shape (0 for shells and faces)."""
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    n = 0
    ex = TopExp_Explorer(shape, TopAbs_SOLID)
    while ex.More():
        n += 1
        ex.Next()
    return n


def check_result(shape: Any, what: str, fix: str, *, solid: bool = True) -> Any:
    """BRepCheck_Analyzer on an op's result: a null or invalid shape raises E_GEOM_OP_FAILED; with solid=True a
    result without solids raises E_GEOM_EMPTY. Returns the TopoDS_Shape."""
    from OCP.BRepCheck import BRepCheck_Analyzer

    from cad_for_ai.kernel.brep import unwrap_shape

    try:
        topo = unwrap_shape(shape)
    except CadError as exc:
        raise CadError("E_GEOM_OP_FAILED", f"{what} gave no shape ({exc.msg})", fix) from exc
    if solid and count_solids(topo) == 0:
        raise CadError("E_GEOM_EMPTY", f"{what} left no solid", fix)
    if not BRepCheck_Analyzer(topo).IsValid():
        raise CadError("E_GEOM_OP_FAILED", f"{what} gave an invalid B-rep (BRepCheck_Analyzer)", fix)
    return topo


def max_radius(
    works: Callable[[float], bool],
    *,
    lo: float = 0.0,
    hi: float,
    tol_mm: float = 0.01,
    max_steps: int = 40,
    check: Callable[[], None] | None = None,
) -> float:
    """The largest r in [lo, hi] with works(r) by bisection (works(lo) is assumed true, works(hi) false); stops when
    the window is narrower than tol_mm. `check` runs before every trial (a cancellation point). Returns lo when no
    larger radius works."""
    a, b = float(lo), float(hi)
    for _ in range(max_steps):
        if b - a <= tol_mm:
            break
        if check is not None:
            check()
        mid = 0.5 * (a + b)
        if works(mid):
            a = mid
        else:
            b = mid
    return a


def fillet_works(solid: Any, edges: Sequence[Any], radius: float) -> bool:
    """True when BRepFilletAPI_MakeFillet builds a valid shape with `radius` on `edges` of `solid`."""
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet

    if radius <= 0:
        return True
    try:
        mk = BRepFilletAPI_MakeFillet(solid)
        for e in edges:
            mk.Add(float(radius), e)
        mk.Build()
        if not mk.IsDone():
            return False
        return bool(BRepCheck_Analyzer(mk.Shape()).IsValid())
    except Exception:  # noqa: BLE001  OCP failures have no common base class
        return False


def chamfer_works(solid: Any, edges: Sequence[Any], faces: Sequence[Any], d1: float, d2: float) -> bool:
    """True when BRepFilletAPI_MakeChamfer builds a valid shape with distances (d1 on `faces[i]`, d2) per edge."""
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer

    if d1 <= 0:
        return True
    try:
        mk = BRepFilletAPI_MakeChamfer(solid)
        for e, f in zip(edges, faces):
            mk.Add(float(d1), float(d2), e, f)
        mk.Build()
        if not mk.IsDone():
            return False
        return bool(BRepCheck_Analyzer(mk.Shape()).IsValid())
    except Exception:  # noqa: BLE001
        return False
