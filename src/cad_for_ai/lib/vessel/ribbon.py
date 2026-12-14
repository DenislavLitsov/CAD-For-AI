"""Open-top vessels with a wall of constant width on every layer (section 8.6, gen.vessel).

The wall's centre line is a radius function r(theta, z) (theta in degrees about z, z in mm): an expression of the
core expression language (section 4.14, evaluated on numpy arrays) or a [[z_mm, r_mm], ...] table interpolated in
z. Every ring of the mesh is the centre line at one height, offset by +-wall/2 in its own (horizontal) plane along
the ring's vertex normals, so a horizontal slice through the wall is wall_mm wide wherever it is taken; the rings
are then stitched into one closed surface:

    bottom disc (z = 0) - outer wall up to the lip - lip (half round of radius wall/2, or flat) - inner wall down to
    the floor - floor disc (z = floor_mm)

Rings sit at z = 0, at every multiple of layer_mm, at the floor and at the lip's start (height - wall/2 for a round
lip, the full height for a flat one), so a slicer's mid-layer section always lies between two rings. Resolution
follows a chord tolerance: the columns (a multiple of 8) are the fewest whose chords stay within CHORD_TOL_MM of
the outer wall's curve on every ring (sampled at the column midpoints), the half-round lip gets the fewest segments
whose chords stay within it as well. With twist_deg the pattern turns linearly with height (r is evaluated at the
column's untwisted angle and the column is turned by twist(z) = twist_deg z / height), and the columns follow it,
so spiral ribs stay crisp. A ring whose offset crosses itself (consecutive edges reversing direction: the centre
line bends more sharply than the half wall allows) is E_GEOM_OP_FAILED.

Capacity is the inner volume from the floor to the rim, exact for the stitched mesh: each quad between two inner
rings is split on the diagonal from the upper ring's column i to the lower ring's column i + 1, so a horizontal
section of a band is the 2n-gon through its vertical edges and diagonals; its vertices move linearly with z, its
area is quadratic in z, and Simpson's rule (A_low + 4 A_mid + A_up) dz / 6 integrates it exactly. The mouth's
contour is held up to the full height for a round lip. Wall widths are measured on exact Manifold.slice sections at
the layer plan's mid heights between the floor and the lip: the distance from each vertex of one contour to the
other contour.
"""

from __future__ import annotations

import ast
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError

__all__ = [
    "CHORD_TOL_MM",
    "Vessel",
    "VesselSpec",
    "build",
    "capacity_mm3",
    "columns_for",
    "lip_segments_for",
    "offset_ring",
    "radius_function",
    "ring_area",
    "ring_sagitta",
    "round_up",
    "wall_widths",
]

CHORD_TOL_MM = 0.002  # largest chord sagitta of the outer wall's rings and of the lip
MIN_COLUMNS = 64
MAX_COLUMNS = 4096
ROLES = ("bottom", "outer", "lip", "inner", "floor")

RadiusFn = Callable[[np.ndarray, np.ndarray], np.ndarray]


@dataclass(frozen=True)
class VesselSpec:
    """Sizes of a vessel (mm, deg)."""

    height_mm: float
    wall_mm: float
    floor_mm: float
    twist_deg: float = 0.0
    lip: str = "round"
    layer_mm: float = 0.2
    columns: int | None = None  # None: from the chord tolerance (columns_for)

    @property
    def lip_z(self) -> float:
        """Height where the walls end and the lip starts."""
        return self.height_mm - self.wall_mm / 2.0 if self.lip == "round" else self.height_mm


@dataclass(frozen=True)
class Vessel:
    """The stitched mesh and what was measured while building it."""

    verts: np.ndarray
    tris: np.ndarray
    labels: np.ndarray  # 1-based index into ROLES
    inner_rings: list[np.ndarray]  # (columns, 2) contours, floor first
    inner_z: np.ndarray
    capacity_mm3: float
    columns: int = 0
    chord_mm: float = 0.0  # the outer rings' largest chord sagitta (ring_sagitta)


# --- the radius function -------------------------------------------------------------------------------------------


_NP_FUNCS: dict[str, Callable[..., Any]] = {
    "abs": np.abs,
    "sqrt": np.sqrt,
    "sin": np.sin,
    "cos": np.cos,
    "tan": np.tan,
    "radians": np.radians,
    "degrees": np.degrees,
    "exp": np.exp,
    "log": np.log,
}


def radius_function(mid_radius: str | Sequence[Sequence[float]]) -> RadiusFn:
    """r(theta_deg, z_mm) on numpy arrays, from an expression in theta and z or a [[z_mm, r_mm], ...] table."""
    if isinstance(mid_radius, str):
        from cad_for_ai.core.expr import compile_expr

        try:
            expr = compile_expr(mid_radius)
        except CadError as err:
            raise CadError(
                err.code,
                f"mid_radius_mm: {err.msg}",
                'write the wall centre radius as an expression in z and theta, e.g. "30 + 2*sin(radians(6*theta))"',
                param="mid_radius_mm",
            ) from None
        names = {n.id for n in ast.walk(expr.tree) if isinstance(n, ast.Name)}
        unknown = sorted(names - {"z", "theta", "pi"} - set(_NP_FUNCS) - {"min", "max"})
        if unknown:
            raise CadError(
                "E_EXPR_INVALID",
                f"the radius expression names {', '.join(unknown)}; it may use z (mm), theta (deg) and pi",
                'write r in z and theta, e.g. "30 + 2*sin(radians(6*theta))"',
                param="mid_radius_mm",
            )
        tree = expr.tree.body

        def fn(theta: np.ndarray, z: np.ndarray) -> np.ndarray:
            with np.errstate(all="ignore"):
                value = _eval(tree, {"theta": theta, "z": z, "pi": math.pi}, mid_radius)
            return np.broadcast_to(np.asarray(value, dtype=np.float64), np.shape(theta)).copy()

        return fn
    rows = np.asarray(mid_radius, dtype=np.float64)
    if rows.ndim != 2 or rows.shape[1] != 2 or len(rows) < 2 or not np.isfinite(rows).all():
        raise CadError(
            "E_PARAM_TYPE",
            "a mid_radius_mm table is [[z_mm, r_mm], ...] with at least two rows",
            "pass [[0, 30], [50, 35]] or an expression in z and theta",
            param="mid_radius_mm",
        )
    if np.any(np.diff(rows[:, 0]) <= 0):
        raise CadError(
            "E_PARAM_RANGE",
            "the z values of a mid_radius_mm table must increase",
            "sort the rows by z and drop repeated heights",
            param="mid_radius_mm",
        )
    zs, rs = rows[:, 0].copy(), rows[:, 1].copy()

    def table(theta: np.ndarray, z: np.ndarray) -> np.ndarray:
        return np.interp(np.asarray(z, dtype=np.float64), zs, rs) + 0.0 * np.asarray(theta)

    return table


def _eval(node: ast.AST, env: dict[str, Any], src: str) -> Any:
    """Vectorised evaluation of a checked numeric expression tree (core.expr already rejected everything else)."""
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise _not_numeric(src)
        return float(node.value)
    if isinstance(node, ast.Name):
        return env[node.id]
    if isinstance(node, ast.UnaryOp):
        v = _eval(node.operand, env, src)
        if isinstance(node.op, ast.USub):
            return -v
        if isinstance(node.op, ast.UAdd):
            return +v
        raise _not_numeric(src)
    if isinstance(node, ast.BinOp):
        a, b = _eval(node.left, env, src), _eval(node.right, env, src)
        op = node.op
        if isinstance(op, ast.Add):
            return a + b
        if isinstance(op, ast.Sub):
            return a - b
        if isinstance(op, ast.Mult):
            return a * b
        if isinstance(op, ast.Div):
            return a / b
        if isinstance(op, ast.FloorDiv):
            return np.floor_divide(a, b)
        if isinstance(op, ast.Mod):
            return np.mod(a, b)
        if isinstance(op, ast.Pow):
            return np.power(a, b)
        raise _not_numeric(src)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        args = [_eval(a, env, src) for a in node.args]
        name = node.func.id
        if name in _NP_FUNCS and len(args) == 1:
            return _NP_FUNCS[name](args[0])
        if name in ("min", "max") and len(args) >= 2:
            out = args[0]
            for a in args[1:]:
                out = np.minimum(out, a) if name == "min" else np.maximum(out, a)
            return out
    raise _not_numeric(src)


def _not_numeric(src: str) -> CadError:
    return CadError(
        "E_EXPR_INVALID",
        f"the radius expression {src[:60]!r} is not a number in z and theta",
        "use + - * / ** and abs sqrt sin cos tan radians degrees exp log min max of z, theta and pi",
        param="mid_radius_mm",
    )


# --- rings -----------------------------------------------------------------------------------------------------------


def _normals(xy: np.ndarray) -> np.ndarray:
    """Outward unit normals at the vertices of a counter-clockwise ring (tangents weighted by the neighbouring edge
    lengths, so uneven spacing does not tilt them)."""
    ahead = np.roll(xy, -1, axis=0) - xy
    behind = xy - np.roll(xy, 1, axis=0)
    la = np.linalg.norm(ahead, axis=1, keepdims=True)
    lb = np.linalg.norm(behind, axis=1, keepdims=True)
    tangent = behind * la / lb + ahead * lb / la
    tangent /= np.linalg.norm(tangent, axis=1, keepdims=True)
    return np.column_stack((tangent[:, 1], -tangent[:, 0]))


def offset_ring(xy: np.ndarray, distance: float, z: float) -> np.ndarray:
    """The ring moved `distance` along its vertex normals (outward positive); a fold is E_GEOM_OP_FAILED."""
    moved = xy + distance * _normals(xy)
    before = np.roll(xy, -1, axis=0) - xy
    after = np.roll(moved, -1, axis=0) - moved
    if np.any(np.einsum("ij,ij->i", before, after) <= 0):
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"at z = {z:.2f} mm the wall's {abs(distance):.2f} mm offset ring crosses itself: the centre line bends "
            "more sharply there than half the wall allows",
            "use a gentler radius pattern (less depth or fewer ribs) or a thinner wall",
            param="mid_radius_mm",
        )
    return moved


def ring_area(xy: np.ndarray) -> float:
    """Shoelace area of a closed ring (counter-clockwise positive)."""
    x, y = xy[:, 0], xy[:, 1]
    return float(0.5 * np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def _band_mid(lower: np.ndarray, upper: np.ndarray) -> np.ndarray:
    """The mid-height section of the stitched band between two rings: the 2n-gon of the midpoints of its vertical
    edges (lower_i, upper_i) and of its diagonals (upper_i, lower_i+1), in turn."""
    out = np.empty((2 * len(lower), lower.shape[1]))
    out[0::2] = (lower + upper) / 2.0
    out[1::2] = (upper + np.roll(lower, -1, axis=0)) / 2.0
    return out


def capacity_mm3(rings: Sequence[np.ndarray], z: Sequence[float], top_mm: float) -> float:
    """Volume inside the inner rings (ascending z) from z[0] to top_mm, exact for the stitched mesh (module
    docstring): Simpson's rule on every band, the last ring's area from z[-1] up to top_mm."""
    total = 0.0
    for k in range(len(rings) - 1):
        lower, upper = np.asarray(rings[k])[:, :2], np.asarray(rings[k + 1])[:, :2]
        dz = float(z[k + 1]) - float(z[k])
        total += (ring_area(lower) + 4.0 * ring_area(_band_mid(lower, upper)) + ring_area(upper)) * dz / 6.0
    total += ring_area(np.asarray(rings[-1])[:, :2]) * max(0.0, float(top_mm) - float(z[-1]))
    return total


def _sagitta(xy: np.ndarray, mid: np.ndarray) -> float:
    """The largest distance from the curve points `mid` (between columns k and k + 1) to the chords of the rings."""
    a, b = xy, np.roll(xy, -1, axis=-2)
    ab = b - a
    t = np.clip(
        np.einsum("...ij,...ij->...i", mid - a, ab) / np.maximum(np.einsum("...ij,...ij->...i", ab, ab), 1e-300), 0, 1
    )
    foot = a + t[..., None] * ab
    return float(np.max(np.linalg.norm(mid - foot, axis=-1)))


def ring_sagitta(radius: RadiusFn, zs: np.ndarray, n: int, half_wall: float) -> float:
    """The largest chord sagitta of the outer wall's rings with n columns: the centre line's sagitta at the column
    midpoints over the heights zs, scaled by (r + half_wall) / r (inf for a radius that is not finite and positive)."""
    z = np.asarray(zs, dtype=np.float64)[:, None]
    theta = 360.0 * np.arange(2 * n) / (2 * n)
    r = radius(np.broadcast_to(theta, (len(z), 2 * n)), np.broadcast_to(z, (len(z), 2 * n)))
    if not np.isfinite(r).all() or float(r.min()) <= 0:
        return math.inf
    a = np.radians(theta)
    pts = np.stack([r * np.cos(a), r * np.sin(a)], axis=-1)
    return _sagitta(pts[:, 0::2], pts[:, 1::2]) * (1.0 + float(half_wall) / float(r.min()))


def columns_for(radius: RadiusFn, zs: np.ndarray, half_wall: float, tol: float = CHORD_TOL_MM) -> int:
    """The fewest columns (a multiple of 8, MIN_COLUMNS .. MAX_COLUMNS) whose outer rings' chords stay within `tol`
    of the curve (ring_sagitta)."""
    n = MIN_COLUMNS
    while True:
        sag = ring_sagitta(radius, zs, n, half_wall)
        if not math.isfinite(sag):
            return n  # build() reports the bad radius
        if sag <= tol or n >= MAX_COLUMNS:
            return n
        grow = math.sqrt(sag / tol) * 1.02  # the sagitta falls as 1 / n^2
        n = min(MAX_COLUMNS, 8 * math.ceil(n * grow / 8.0))


def round_up(x: float, digits: int = 2) -> float:
    """x rounded up to `digits` significant digits (a declared accuracy never shrinks; 1.623e-05 -> 1.7e-05)."""
    v = float(x)
    if not math.isfinite(v) or v <= 0.0:
        return v
    q = 10.0 ** (math.floor(math.log10(v)) - digits + 1)
    return float(f"{math.ceil(v / q - 1e-9) * q:.{digits}g}")


def lip_segments_for(half_wall: float, tol: float = CHORD_TOL_MM) -> int:
    """The fewest segments (at least 4) of a half circle of radius half_wall whose chords stay within `tol`."""
    r = max(float(half_wall), float(tol))
    return max(4, math.ceil(math.pi / (2.0 * math.acos(max(-1.0, 1.0 - float(tol) / r))) - 1e-9))


def _heights(spec: VesselSpec) -> np.ndarray:
    """Ring heights from 0 to the lip start: every layer boundary, the floor and the lip start (layer boundaries
    within 1e-6 mm of the floor or the lip start give way to them)."""
    top = spec.lip_z
    n = math.floor(top / spec.layer_mm + 1e-9)
    grid = [k * spec.layer_mm for k in range(n + 1)]
    fixed = [0.0, float(spec.floor_mm), float(top)]
    keep = [z for z in grid if all(abs(z - f) > 1e-6 for f in fixed) and z < top]
    return np.unique(np.round(np.asarray(keep + fixed, dtype=np.float64), 12))


def build(radius: RadiusFn, spec: VesselSpec) -> Vessel:
    """The closed vessel mesh (module docstring), its inner rings and its capacity."""
    _check(spec)
    half = spec.wall_mm / 2.0
    zs = _heights(spec)
    n = int(spec.columns) if spec.columns is not None else columns_for(radius, zs, half)
    base = 2.0 * np.pi * np.arange(n) / n
    base_deg = np.degrees(base)

    def mid_ring(z: float) -> np.ndarray:
        r = radius(base_deg, np.full(n, z))
        if not np.isfinite(r).all():
            raise CadError(
                "E_EXPR_INVALID",
                f"the radius is not finite at z = {z:.2f} mm",
                "check the expression's divisions, logs and square roots",
                param="mid_radius_mm",
            )
        if float(r.min()) - half <= 0:
            raise CadError(
                "E_PARAM_RANGE",
                f"the inner wall reaches the axis at z = {z:.2f} mm (mid radius {float(r.min()):.3f} <= wall/2)",
                "use a larger radius or a thinner wall",
                param="mid_radius_mm",
            )
        turn = base + math.radians(spec.twist_deg) * z / spec.height_mm
        return np.column_stack((r * np.cos(turn), r * np.sin(turn)))

    rings: list[np.ndarray] = []
    roles: list[int] = []  # role of the band between ring k and ring k + 1

    def add(xy: np.ndarray, z: float) -> None:
        rings.append(np.column_stack((xy, np.full(len(xy), z))))

    outer_mid = [mid_ring(float(z)) for z in zs]
    for z, mid in zip(zs, outer_mid):
        add(offset_ring(mid, half, float(z)), float(z))
        roles.append(2)
    roles[-1] = 3  # from the last outer ring on, the bands belong to the lip until the first inner ring
    top = outer_mid[-1]
    if spec.lip == "round":
        normals = _normals(top)
        for a in np.linspace(0.0, np.pi, lip_segments_for(half) + 1)[1:-1]:
            add(top + half * math.cos(a) * normals, spec.lip_z + half * math.sin(a))
            roles.append(3)
    inner_rings: list[np.ndarray] = []
    inner_z: list[float] = []
    for z, mid in zip(zs[::-1], outer_mid[::-1]):
        if z < spec.floor_mm - 1e-9:
            break
        ring = offset_ring(mid, -half, float(z))
        add(ring, float(z))
        roles.append(4)
        inner_rings.append(ring)
        inner_z.append(float(z))
    inner_rings.reverse()
    inner_z.reverse()
    count = len(rings)
    verts = np.vstack([*rings, [[0.0, 0.0, 0.0]], [[0.0, 0.0, spec.floor_mm]]])
    bottom_pole, floor_pole = len(verts) - 2, len(verts) - 1
    i = np.arange(n)
    j = (i + 1) % n
    tris: list[np.ndarray] = []
    labels: list[np.ndarray] = []
    for k in range(count - 1):
        a, b = k * n + i, k * n + j
        c, d = (k + 1) * n + j, (k + 1) * n + i
        tris.append(np.column_stack((a, b, c)))
        tris.append(np.column_stack((a, c, d)))
        labels.append(np.full(2 * n, roles[k], dtype=np.uint32))
    tris.append(np.column_stack((np.full(n, bottom_pole), j, i)))
    labels.append(np.full(n, 1, dtype=np.uint32))
    last = (count - 1) * n
    tris.append(np.column_stack((np.full(n, floor_pole), last + i, last + j)))
    labels.append(np.full(n, 5, dtype=np.uint32))
    cap = capacity_mm3(inner_rings, inner_z, spec.height_mm)
    return Vessel(
        verts=verts,
        tris=np.vstack(tris),
        labels=np.concatenate(labels),
        inner_rings=inner_rings,
        inner_z=np.asarray(inner_z),
        capacity_mm3=cap,
        columns=n,
        chord_mm=ring_sagitta(radius, zs, n, half),
    )


def _check(spec: VesselSpec) -> None:
    problems = []
    if not spec.wall_mm > 0:
        problems.append(("wall_mm", "wall_mm must be > 0"))
    if spec.lip not in ("round", "flat"):
        problems.append(("lip", "lip is round or flat"))
    if spec.floor_mm >= spec.lip_z - spec.layer_mm:
        problems.append(("floor_mm", f"floor_mm {spec.floor_mm:g} leaves no wall below the lip at {spec.lip_z:g} mm"))
    if spec.columns is not None and spec.columns < 8:
        problems.append(("columns", "at least 8 columns"))
    if problems:
        raise CadError(
            "E_PARAM_RANGE", "; ".join(m for _, m in problems), "pass sizes that leave a wall", param=problems[0][0]
        )


# --- measurement -----------------------------------------------------------------------------------------------------


def _point_polyline(points: np.ndarray, ring: np.ndarray) -> np.ndarray:
    """Distance from each point to a closed polyline (nearest vertices by KD-tree, then their two edges)."""
    from scipy.spatial import cKDTree

    tree = cKDTree(ring)
    k = min(4, len(ring))
    _, idx = tree.query(points, k=k)
    idx = np.asarray(idx).reshape(len(points), k)
    best = np.full(len(points), np.inf)
    n = len(ring)
    for col in range(k):
        for step in (-1, 0):
            a = ring[(idx[:, col] + step) % n]
            b = ring[(idx[:, col] + step + 1) % n]
            ab = b - a
            t = np.clip(np.einsum("ij,ij->i", points - a, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-300), 0, 1)
            foot = a + t[:, None] * ab
            best = np.minimum(best, np.linalg.norm(points - foot, axis=1))
    return best


def wall_widths(manifold: Any, zs: Sequence[float]) -> tuple[float, float, int]:
    """(min, max, layers) of the wall width over sections at heights zs: each section must be one outer contour with
    one hole; the width is the distance from each vertex of one contour to the other contour."""
    lo, hi = math.inf, 0.0
    layers = 0
    for z in zs:
        polys = [np.asarray(p, dtype=np.float64) for p in manifold.slice(float(z)).to_polygons()]
        polys = [p for p in polys if len(p) >= 3]
        if len(polys) != 2:
            continue
        areas = [ring_area(p) for p in polys]
        outer = polys[int(np.argmax(np.abs(areas)))]
        inner = polys[int(np.argmin(np.abs(areas)))]
        d = np.concatenate([_point_polyline(outer, inner), _point_polyline(inner, outer)])
        lo = min(lo, float(d.min()))
        hi = max(hi, float(d.max()))
        layers += 1
    return (lo if layers else 0.0), hi, layers
