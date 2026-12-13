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
    "WARNINGS",
    "check_result",
    "count_solids",
    "kernel_errors",
    "max_radius",
    "retry_value",
]

RETRY_FACTOR = 0.95  # the retry radius is this fraction of the largest radius that works

# Warning codes of the part.* ops: each op module that emits one registers it with
# register_error(code, **WARNINGS[code]) and lists it in its `errors`.
WARNINGS: dict[str, dict[str, Any]] = {
    "W_PART_NO_EFFECT": {
        "exit": 0,
        "fix": "move the tool so that it overlaps the model (check its position and the op)",
        "doc": "a union or cut left the volume unchanged: the tool misses the model or lies inside it",
    },
    "W_PART_HOLE_BREAKOUT": {
        "exit": 0,
        "fix": "move the hole away from the face boundary, or drill a smaller diameter",
        "doc": "a hole crosses the boundary of its face, so it cuts a notch",
    },
    "W_PART_EDGES_SKIPPED": {
        "exit": 0,
        "fix": "select edges between two faces (no seams, no free edges)",
        "doc": "selected seam or free edges were skipped: they join no two faces",
    },
    "W_PART_PROFILE_OFF_PATH": {
        "exit": 0,
        "fix": "draw the profile at the path's start, across the path",
        "doc": "the sweep profile lies far from the path's start, so the solid does not follow the path",
    },
    "W_PART_COINCIDENT": {
        "exit": 0,
        "fix": "check the pattern centre and step, or remove repeated positions",
        "doc": "pattern copies or hole positions fall on each other and count once in the geometry",
    },
}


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


def check_result(shape: Any, what: str, fix: str, *, solid: bool = True, empty_fix: str | None = None) -> Any:
    """BRepCheck_Analyzer on an op's result: a null or invalid shape raises E_GEOM_OP_FAILED; with solid=True a
    result without solids, or whose solids enclose no volume (a flat or inside-out solid, which BRepCheck accepts),
    raises E_GEOM_EMPTY with `empty_fix` (default `fix`). Returns the TopoDS_Shape."""
    from OCP.BRepCheck import BRepCheck_Analyzer

    from cad_for_ai.kernel.brep import unwrap_shape

    try:
        topo = unwrap_shape(shape)
    except CadError as exc:
        raise CadError("E_GEOM_OP_FAILED", f"{what} gave no shape ({exc.msg})", fix) from exc
    if solid and count_solids(topo) == 0:
        raise CadError("E_GEOM_EMPTY", f"{what} left no solid", empty_fix or fix)
    if not BRepCheck_Analyzer(topo).IsValid():
        raise CadError("E_GEOM_OP_FAILED", f"{what} gave an invalid B-rep (BRepCheck_Analyzer)", fix)
    if solid:
        volume, size = _volume_and_size(topo)
        if not volume > 1e-9 * size**3:
            raise CadError(
                "E_GEOM_EMPTY",
                f"{what} gave a solid without volume ({volume:.3g} mm3: flat or inside out)",
                empty_fix or fix,
            )
    return topo


def _volume_and_size(shape: Any) -> tuple[float, float]:
    """(BRepGProp volume, bounding-box diagonal (at least 1e-3)) of a shape."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box)
    lo, hi = box.CornerMin(), box.CornerMax()
    x0, y0, z0, x1, y1, z1 = lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z()
    return float(props.Mass()), max(math.dist((x0, y0, z0), (x1, y1, z1)), 1e-3)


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
