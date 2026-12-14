"""Sparse cores of FDM necks (section 8.11, regression R-check-0002: the hollow-neck lesson).

Each region of a layer is eroded by the wall band w = outer line width + (walls - 1) x inner line width; its
predicted fill is (area - core + density x core) / area with the printer's infill density. Refinements that follow
what slicers print: the core is limited to the z-interior (layers within bottom_layers below or top_layers above an
exposed surface print solid shells), parts of the core narrower than one inner line are gap fill (solid), and a core
smaller than the profile's optional `infill.solid_below_mm2` prints solid (default 0: off).

A region is a neck when
- its section is a local minimum of its column: following the regions linked through overlapping layers, the
  section stays within 1 % of the region's area (a run of any length) and then widens by more than 1 % within
  `reach` (4 mm) both below and above it (a constriction between two wider parts, however gentle, not the free end
  of a column and not a taper);
- or its inscribed radius is below 3 inner line widths.
A neck whose predicted fill is below min_fill_ratio (0.9) gives FDM_SPARSE_CORE; the fix is a `solid_zone` intent.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import manifold3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.fixtures import fixture, sagitta_segments
from cad_for_ai.lib.printcheck.cluster import Spot, anchor

if TYPE_CHECKING:
    from cad_for_ai.lib.printcheck.fdm import FdmRules, Layers

__all__ = ["NECK_MARGIN", "RUN_TOL", "SparseResult", "neck_flags", "predicted_fill", "sparse_cores", "wall_band_mm"]

RUN_TOL = 0.01  # sections within 1 % of a region's area continue its run
NECK_MARGIN = RUN_TOL  # a neck widens past its run on both sides (8.11: a local minimum over +-reach)
MAX_WALK = 5000  # layers followed by one column walk
TINY_MM2 = 1e-6


@dataclass
class SparseResult:
    """Necks and flagged sparse cores of a layer stack."""

    core_max_mm2: float = 0.0
    fill_min_ratio: float | None = None
    flagged: list[Spot] = field(default_factory=list)  # size = core area (mm2), value = predicted fill
    necks: list[Spot] = field(default_factory=list)  # size = region area (mm2), value = predicted fill


def wall_band_mm(rules: FdmRules) -> float:
    """w = outer line width + (walls - 1) x inner line width (0 without walls)."""
    walls = int(rules.walls)
    if walls <= 0:
        return 0.0
    return float(rules.line_outer_mm) + (walls - 1) * float(rules.line_inner_mm)


def predicted_fill(
    region: manifold3d.CrossSection, interior: manifold3d.CrossSection | None, rules: FdmRules
) -> tuple[float, float]:
    """(predicted fill ratio, sparse core area in mm2) of one layer region; `interior` is the z-interior of the
    layer (None: all of it)."""
    from cad_for_ai.lib.printcheck.fdm import offset, opening

    area = float(region.area())
    if area <= TINY_MM2:
        return 1.0, 0.0
    w = wall_band_mm(rules)
    core = offset(region, -w) if w > 0 else region
    if interior is not None and not core.is_empty():
        core = core ^ interior
    if not core.is_empty():
        core = opening(core, float(rules.line_inner_mm) / 2.0, slack=0.0)
    core_area = 0.0 if core.is_empty() else min(area, float(core.area()))
    if core_area < float(rules.solid_below_mm2):
        core_area = 0.0
    fill = (area - core_area + float(rules.density_ratio) * core_area) / area
    return float(fill), core_area


def _links(layers: Layers) -> list[list[list[int]]]:
    """down[k][i]: the pieces of layer k-1 that piece i of layer k overlaps (identity for identical layers)."""
    n = len(layers)
    down: list[list[list[int]]] = [[[] for _ in layers.pieces[0]]] if n else []
    for k in range(1, n):
        cur, prev = layers.pieces[k], layers.pieces[k - 1]
        if layers.same(k):
            down.append([[i] for i in range(len(cur))])
            continue
        row: list[list[int]] = []
        for p in cur:
            bp = p["b"]
            hits = []
            for j, q in enumerate(prev):
                bq = q["b"]
                if bp[0] > bq[2] or bq[0] > bp[2] or bp[1] > bq[3] or bq[1] > bp[3]:
                    continue
                if (p["cs"] ^ q["cs"]).area() > TINY_MM2:
                    hits.append(j)
            row.append(hits)
        down.append(row)
    return down


def _up_links(down: Sequence[Sequence[Sequence[int]]], counts: Sequence[int]) -> list[list[list[int]]]:
    n = len(counts)
    up: list[list[list[int]]] = [[[] for _ in range(counts[k])] for k in range(n)]
    for k in range(1, n):
        for i, hits in enumerate(down[k]):
            for j in hits:
                up[k - 1][j].append(i)
    return up


def neck_flags(layers: Layers, reach_mm: float) -> list[list[bool]]:
    """For every piece of every layer: is its section a local minimum of its column within reach (both sides)?"""
    n = len(layers)
    if n == 0:
        return []
    counts = [len(p) for p in layers.pieces]
    areas = [[p["area"] for p in layer] for layer in layers.pieces]
    down = _links(layers)
    up = _up_links(down, counts)
    zs = layers.zs

    def walk(k: int, i: int, step: int) -> bool:
        a = areas[k][i]
        cur = [i]
        j = k
        run_end = float(zs[k])
        in_run = True
        for _ in range(MAX_WALK):
            links = up if step > 0 else down
            nxt = sorted({p for c in cur for p in links[j][c]})
            j += step
            if not nxt or j < 0 or j >= n:
                return False
            col = sum(areas[j][p] for p in nxt)
            if col < (1.0 - RUN_TOL) * a:
                return False
            if in_run and col <= (1.0 + RUN_TOL) * a:
                run_end = float(zs[j])
                cur = nxt
                continue
            in_run = False
            if col >= (1.0 + NECK_MARGIN) * a:
                return True
            if abs(float(zs[j]) - run_end) > reach_mm:
                return False
            cur = nxt
        return False

    upward: list[list[bool]] = [[] for _ in range(n)]
    for k in range(n - 1, -1, -1):
        if k + 1 < n and layers.same(k + 1) and counts[k + 1] == counts[k]:
            upward[k] = list(upward[k + 1])
        else:
            upward[k] = [walk(k, i, +1) for i in range(counts[k])]
    downward: list[list[bool]] = [[] for _ in range(n)]
    for k in range(n):
        if layers.same(k) and counts[k - 1] == counts[k]:
            downward[k] = list(downward[k - 1])
        else:
            downward[k] = [walk(k, i, -1) for i in range(counts[k])]
    return [[u and d for u, d in zip(upward[k], downward[k])] for k in range(n)]


def _interior(layers: Layers, k: int, below: int, above: int, cache: dict[int, Any]) -> manifold3d.CrossSection:
    """The z-interior of layer k: the intersection of layers k - below .. k + above (empty near the bottom and top
    of the stack, where the shells print solid)."""
    if k in cache:
        return cache[k]
    n = len(layers)
    lo, hi = k - int(below), k + int(above)
    if lo < 0 or hi >= n:
        out = manifold3d.CrossSection()
    else:
        key = layers.keys[k]
        if all(layers.keys[j] == key for j in range(lo, hi + 1)):
            out = layers.sections[k]
        else:
            out = layers.sections[k]
            for j in range(lo, hi + 1):
                if j == k:
                    continue
                out = out ^ layers.sections[j]
                if out.is_empty():
                    break
    cache[k] = out
    return out


def sparse_cores(layers: Layers, rules: FdmRules, *, tick: Callable[[float, str], None] | None = None) -> SparseResult:
    """Necks of the layer stack, their predicted fill, and the necks whose fill is below rules.min_fill_ratio."""
    from cad_for_ai.lib.printcheck.fdm import offset

    out = SparseResult()
    n = len(layers)
    if n == 0:
        return out
    flags = neck_flags(layers, float(rules.reach_mm))
    thin_r = 3.0 * float(rules.line_inner_mm)
    cache: dict[int, Any] = {}
    thin_cache: dict[int, list[bool]] = {}
    fills: list[float] = []
    for k in range(n):
        pieces = layers.pieces[k]
        if not pieces:
            continue
        if layers.same(k) and (k - 1) in thin_cache:
            thin = thin_cache[k - 1]
        else:
            thin = [offset(p["cs"], -thin_r).is_empty() for p in pieces]
        thin_cache[k] = thin
        z = float(layers.zs[k])
        for i, p in enumerate(pieces):
            if not (flags[k][i] or thin[i]):
                continue
            interior = _interior(layers, k, rules.bottom_layers, rules.top_layers, cache)
            fill, core = predicted_fill(p["cs"], interior, rules)
            cx, cy = p["c"]
            out.necks.append(Spot(cx, cy, z, p["area"], value=fill, data={"core_mm2": core}))
            fills.append(fill)
            if fill < float(rules.min_fill_ratio) and core > TINY_MM2:
                core_cs = p["cs"]
                ccx, ccy = anchor(core_cs)
                out.flagged.append(Spot(ccx, ccy, z, core, value=fill, data={"area_mm2": p["area"]}))
        if tick is not None and k % 50 == 0:
            tick(0.55 + 0.2 * k / n, f"sparse cores {k}/{n}")
    if fills:
        out.fill_min_ratio = float(min(fills))
    if out.flagged:
        out.core_max_mm2 = float(max(s.size for s in out.flagged))
    return out


def neck_direction(spots: Sequence[Spot]) -> tuple[float, float, float]:
    """The axis of a neck from the centroids of its flagged layer regions (principal direction, z-major sign);
    +z for a single layer or a vertical neck."""
    if len(spots) < 3:
        return (0.0, 0.0, 1.0)
    p = np.array([[s.x, s.y, s.z] for s in spots], dtype=np.float64)
    p = p - p.mean(axis=0)
    _, _, vt = np.linalg.svd(p, full_matrices=False)
    d = vt[0]
    if d[2] < 0 or (d[2] == 0 and (d[0] < 0 or (d[0] == 0 and d[1] < 0))):
        d = -d
    d = np.where(np.abs(d) < 1e-9, 0.0, d)
    norm = float(np.linalg.norm(d))
    if norm == 0:
        return (0.0, 0.0, 1.0)
    return (float(d[0] / norm), float(d[1] / norm), float(d[2] / norm))


# --- the neck fixture --------------------------------------------------------------------------------------------


def _revolve(profile: Sequence[tuple[float, float]], roles: Sequence[int], n: int) -> tuple[np.ndarray, ...]:
    """A discrete revolution about z of a closed (r, z) profile, counter-clockwise in the (r, z) plane (r = 0 on
    the axis); roles[i] labels the faces swept by profile edge i. Vertex 0 of every ring lies at angle 0."""
    theta = 2.0 * math.pi * np.arange(n) / n
    starts: list[int] = []
    verts: list[np.ndarray] = []
    count = 0
    for r, z in profile:
        starts.append(count)
        if r == 0.0:
            verts.append(np.array([[0.0, 0.0, z]]))
            count += 1
        else:
            verts.append(np.column_stack([r * np.cos(theta), r * np.sin(theta), np.full(n, z)]))
            count += n

    def vid(k: int, j: int) -> int:
        return starts[k] if profile[k][0] == 0.0 else starts[k] + (j % n)

    tris: list[tuple[int, int, int]] = []
    labels: list[int] = []
    m = len(profile)
    for i in range(m):
        a, b = i, (i + 1) % m
        if profile[a][0] == 0.0 and profile[b][0] == 0.0:
            continue
        for j in range(n):
            for t in ((vid(a, j), vid(a, j + 1), vid(b, j)), (vid(b, j), vid(a, j + 1), vid(b, j + 1))):
                if len(set(t)) == 3:
                    tris.append(t)
                    labels.append(roles[i])
    return np.vstack(verts), np.array(tris, dtype=np.int64), np.array(labels, dtype=np.int64)


@fixture("neck", kernels=("mesh",))
def _neck(
    kernel: str,
    d_mm: float = 5.6,
    length_mm: float = 6.0,
    base_mm: float = 16.0,
    base_h_mm: float = 4.0,
    head_d_mm: float = 16.0,
    head_h_mm: float = 4.0,
    segments: int | None = None,
) -> tuple[Any, dict[str, float]]:
    """A round neck between a base and a head (the sparse-core lesson): a base_mm square base base_h_mm high
    (faces base.*), a neck of diameter d_mm and length_mm (neck.wall), a 45 deg flare out to head_d_mm (head.flare,
    printable without support), then a head cylinder head_h_mm high (head.wall, head.top). Round parts are n-gons
    (segments, default by the 0.01 mm sagitta rule on the head radius: 64 for head_d 16). Exact: the neck's layer
    area n/2 r^2 sin(2 pi/n) (neck_area_mm2) and its predicted fill at 2 walls of 0.42 + 0.45 mm and 15 % infill
    (fill_2walls_ratio): the core is the n-gon of apothem r cos(pi/n) - 0.87, area n (a - w)^2 tan(pi/n)."""
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable

    d, length, base, bh, hd, hh = (float(v) for v in (d_mm, length_mm, base_mm, base_h_mm, head_d_mm, head_h_mm))
    if min(d, length, base, bh, hd, hh) <= 0:
        raise CadError("E_PARAM_RANGE", "neck sizes must be > 0", "pass positive sizes", param="d_mm")
    if d >= min(base, hd):
        raise CadError(
            "E_PARAM_RANGE", "d_mm must be smaller than the base and the head", "pass a thinner neck", param="d_mm"
        )
    r, rh = d / 2.0, hd / 2.0
    n = sagitta_segments(rh) if segments is None else int(segments)
    if n < 3:
        raise CadError("E_PARAM_RANGE", "segments must be >= 3", "pass segments >= 3", param="segments")
    z0 = bh
    z1 = z0 + length
    z2 = z1 + (rh - r)  # 45 deg flare
    z3 = z2 + hh
    # the revolved neck and head start 1 mm inside the base (no coplanar faces in the union)
    profile = [(0.0, z0 - 1.0), (r, z0 - 1.0), (r, z1), (rh, z2), (rh, z3), (0.0, z3)]
    roles = [1, 1, 2, 3, 4, 0]  # bottom (inside the base), neck wall, flare, head wall, head top, axis
    names = NameTable({1: "neck.wall", 2: "head.flare", 3: "head.wall", 4: "head.top"})
    v, t, lab = _revolve(profile, roles, n)
    lab = np.where(lab == 0, 4, lab)
    upper = MeshModel.from_arrays(v, t, lab, names, feature="neck")
    block = manifold3d.Manifold.cube((base, base, bh)).translate((-base / 2.0, -base / 2.0, 0.0))
    lower = MeshModel.from_manifold(block, feature="base", roles_by_normal=True)
    model = lower.boolean(upper, "union", feature="neck", expect_bodies=1)
    area = n / 2.0 * r * r * math.sin(2.0 * math.pi / n)
    apothem = r * math.cos(math.pi / n) - 0.87
    core = n * apothem * apothem * math.tan(math.pi / n) if apothem > 0 else 0.0
    head_area = n / 2.0 * rh * rh * math.sin(2.0 * math.pi / n)
    flare = (z2 - z1) / 3.0 * (area + head_area + math.sqrt(area * head_area))
    exact = {
        "volume_mm3": base * base * bh + area * length + flare + head_area * hh,
        "neck_area_mm2": area,
        "fill_2walls_ratio": (area - core + 0.15 * core) / area,
        "segments": float(n),
        "bodies": 1.0,
    }
    return model, exact
