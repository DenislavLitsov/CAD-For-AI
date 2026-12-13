"""ASCII views (view.ascii, section 8.16): a depth map or a 2D outline in at most 64 x 32 characters.

Solids, surfaces and assemblies are rasterised from triangles. Each cell of the character grid holds SUBSAMPLES x
SUBSAMPLES sample points; a cell is material when triangles cover at least COVERAGE of them, so an edge is drawn
within half a cell, alike on every side. Features thinner than that (a wall seen from above, a surface seen edge-on,
a pin) would vanish: the vertices of the triangles and points along the edges of edge-on triangles mark the fine
cells they fall in, and a run of marked fine cells at most one cell long that touches no material cell makes the
cell at its middle material, so thin features show one cell wide. A material cell takes the nearest hit toward the
viewer and is shaded with SHADES from the far end of the model's extent along the view axis ('.') to the near end
('@'); ' ' is empty. Sketches and flats draw their entity polylines with '#' (bend and hidden lines ':'). Finding
letters A..E are placed at the cells of the findings' `at` points; a mark carries its own letter (the op ties it to
the finding's place in the list).

Pitches are "nice" numbers (1, 2, 2.5 or 5 x 10^k mm) with cell edges on their multiples; rows are at least twice as
tall as columns are wide (characters are about twice as tall as wide), except that a picture of fewer than
MIN_DETAIL_ROWS rows takes finer rows down to square cells. The column pitch grows until the text (JSON-escaped, with
the marks table) stays within TEXT_BUDGET_BYTES, so the envelope stays within 300 tokens (section 9), in at most
MAX_LINES lines of at most MAX_LINE characters; marks that would leave less than MIN_PICTURE_BYTES for the picture
are left out (the legend says how many). Row labels and the header give world coordinates.

View frames (u right, v up, w toward the viewer; right-handed u x v = w):
top (+x, +y, +z), bottom (+x, -y, -z), front (+x, +z, -y), back (-x, +z, +y), left (-y, +z, -x), right (+y, +z, +x).
"""

from __future__ import annotations

import itertools
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

__all__ = [
    "AXES",
    "LETTERS",
    "MAX_LINE",
    "MAX_LINES",
    "MAX_MARKS",
    "SHADES",
    "TEXT_BUDGET_BYTES",
    "VIEWS",
    "AsciiView",
    "Grid",
    "Mark",
    "View",
    "entity_polylines",
    "finding_marks",
    "json_bytes",
    "nice_step",
    "num",
    "project",
    "rasterize",
    "render_outlines",
    "render_solid",
]

SHADES = ".:-=+*#%@"  # far .. near; ' ' is an empty cell
OUTLINE = "#"
SECONDARY = ":"  # bend and hidden lines of flats
MAX_LINE = 64
MAX_LINES = 32
MAX_MARKS = 5
LETTERS = "ABCDE"
MAX_REF = 32  # characters of a code or ref in the marks table
TEXT_BUDGET_BYTES = 700  # JSON-escaped text plus the marks table: the view.ascii envelope stays <= 300 tokens
HEADER_BYTES = 2 * (MAX_LINE + 2)  # two header lines
MIN_PICTURE_BYTES = 200  # the picture keeps at least this much of the budget (about 4 rows of 20 cells)
MIN_DETAIL_ROWS = 8  # flatter pictures take finer rows (down to square cells)
SUBSAMPLES = 4
COVERAGE = 0.5  # share of a cell's samples that makes it material
ASPECT = 2.0  # row pitch >= ASPECT x column pitch
AXES = "xyz"
_SECONDARY_LAYERS = ("BEND_UP", "BEND_DOWN", "HIDDEN")
_SKIPPED_LAYERS = ("DIM", "HATCH")


@dataclass(frozen=True)
class View:
    """A view frame: (axis index, sign) of u (right), v (up) and w (toward the viewer)."""

    name: str
    u: tuple[int, int]
    v: tuple[int, int]
    w: tuple[int, int]

    def axis_label(self, which: str) -> str:
        """'x', '-y', ... of u, v or w."""
        index, sign = getattr(self, which)
        return ("" if sign > 0 else "-") + AXES[index]


VIEWS: Mapping[str, View] = {
    "top": View("top", (0, 1), (1, 1), (2, 1)),
    "bottom": View("bottom", (0, 1), (1, -1), (2, -1)),
    "front": View("front", (0, 1), (2, 1), (1, -1)),
    "back": View("back", (0, -1), (2, 1), (1, 1)),
    "left": View("left", (1, -1), (2, 1), (0, -1)),
    "right": View("right", (1, 1), (2, 1), (0, 1)),
}


@dataclass(frozen=True)
class Mark:
    """A finding to letter: its 3D position (mm), code, optional entity ref and letter (default: by its place among
    the marks given)."""

    at: tuple[float, float, float]
    code: str
    ref: str | None = None
    letter: str | None = None


def _index(f: np.ndarray, n: int) -> np.ndarray:
    """floor(f) as cell indices, with points on the far edge (f == n within 1e-6) in the last cell."""
    idx = np.floor(f).astype(np.int64)
    return np.where((idx == n) & (f - n <= 1e-6), n - 1, idx)


@dataclass(frozen=True)
class Grid:
    """The character grid: left edge u0, top edge v0, pitches and size (mm in the view frame); v_sign is the sign of
    the world axis along v (-1 for the bottom view, where v = -y), which row labels are written in."""

    u0: float
    v0: float
    col_mm: float
    row_mm: float
    cols: int
    rows: int
    v_sign: int = 1

    def cells(self, u: np.ndarray, v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(column, row) indices of points (may lie outside the grid); points on the right or bottom edge of the
        grid belong to its last column or row."""
        col = _index((np.asarray(u, dtype=float) - self.u0) / self.col_mm, self.cols)
        row = _index((self.v0 - np.asarray(v, dtype=float)) / self.row_mm, self.rows)
        return col, row

    def row_center(self, j: int) -> float:
        """v of the middle of row j."""
        return self.v0 - (j + 0.5) * self.row_mm


@dataclass
class _Canvas:
    chars: list[list[str]]


def finding_marks(workspace: Any, rid: str, param: str) -> list[Mark]:
    """Marks of the first MAX_MARKS findings of stored result `rid` (r:ID, or a path below it), in their stored
    (severity, size) order and lettered A..E by that order; a finding without a position keeps its letter but is
    not drawn. An unknown result is E_REF_NOT_FOUND on `param` (the op's parameter, e.g. mark or highlight)."""
    from cad_for_ai.core.errors import CadError

    try:
        full = workspace.result(str(rid).split(".", 1)[0])
    except CadError as err:
        raise CadError(
            err.code, err.msg, err.fix, param=param, did_you_mean=err.did_you_mean, candidates=err.candidates
        ) from err
    out: list[Mark] = []
    for letter, f in zip(LETTERS, full.get("findings") or ()):
        at = f.get("at") if isinstance(f, Mapping) else None
        if not isinstance(at, (list, tuple)) or len(at) != 3:
            continue
        try:
            point = (float(at[0]), float(at[1]), float(at[2]))
        except (TypeError, ValueError):
            continue
        ref = f.get("ref")
        out.append(Mark(point, str(f.get("code", "")), str(ref) if ref else None, letter))
    return out


# ---------------------------------------------------------------------------------------------------------------
# numbers and the grid


def nice_step(x: float) -> float:
    """The smallest of 1, 2, 2.5, 5 x 10^k that is >= x (x > 0); 1 for non-positive or non-finite x."""
    if not (math.isfinite(x) and x > 0):
        return 1.0
    k = math.floor(math.log10(x))
    for mantissa in (1.0, 2.0, 2.5, 5.0, 10.0):
        step = mantissa * 10.0**k
        if step >= x * (1 - 1e-12):
            return float(f"{step:.12g}")
    return float(f"{10.0 ** (k + 1):.12g}")


def _decimals(step: float) -> int:
    """The fewest decimals (0..6) that write `step` exactly (2.5 -> 1, 0.25 -> 2, 1.25 -> 2, 25 -> 0)."""
    if not (math.isfinite(step) and step > 0):
        return 0
    for d in range(7):
        if abs(round(step, d) - step) <= 1e-9 * max(1.0, step):
            return d
    return 6


def num(x: float, step: float) -> str:
    """x with the decimals of `step`, trailing zeros and a negative zero dropped ("-5.00" -> "-5")."""
    text = f"{x:.{_decimals(step)}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "", "-") else text


def _clean(x: float) -> float:
    return float(f"{x:.12g}")


def _row_label(grid: Grid, j: int) -> str:
    """The world coordinate of the middle of row j (v_sign turns the view's v back into the world axis)."""
    return num(grid.v_sign * grid.row_center(j), grid.row_mm / 2.0)


def _grid_at(u_lo: float, u_hi: float, v_lo: float, v_hi: float, col_mm: float, row_mm: float, v_sign: int = 1) -> Grid:
    """The grid with cell edges on multiples of the pitches that covers the extent."""
    u0 = _clean(math.floor(u_lo / col_mm + 1e-9) * col_mm)
    cols = max(1, math.ceil((u_hi - u0) / col_mm - 1e-9))
    v0 = _clean(math.ceil(v_hi / row_mm - 1e-9) * row_mm)
    rows = max(1, math.ceil((v0 - v_lo) / row_mm - 1e-9))
    return Grid(u0, v0, col_mm, row_mm, cols, rows, v_sign)


def _plan(
    u_lo: float,
    u_hi: float,
    v_lo: float,
    v_hi: float,
    width: int,
    rows_for: Any,
    aspect: float = ASPECT,
    v_sign: int = 1,
) -> Grid:
    """A grid over [u_lo, u_hi] x [v_lo, v_hi] with cell edges on multiples of nice pitches and the row pitch the
    nice step at or above `aspect` x the column pitch (the picture keeps its proportions), within `width` columns,
    rows_for(cols, label_width) rows and lines (row label, " |", cells, "|") of MAX_LINE characters: the column
    pitch grows through the nice steps until everything fits, but never beyond ten times the pitch that holds the
    whole model in one cell (then that coarse grid is returned). A picture of fewer than MIN_DETAIL_ROWS rows (a flat
    part seen from the side) then takes the finest rows down to square cells that still fit."""
    cap = max(1, int(width))
    u_ext = max(u_hi - u_lo, 0.0)
    v_ext = max(v_hi - v_lo, 0.0)

    def fits(g: Grid) -> bool:
        label_width = max(len(_row_label(g, j)) for j in range(g.rows))
        return g.cols <= cap and label_width + 3 + g.cols <= MAX_LINE and g.rows <= rows_for(g.cols, label_width)

    col_mm = nice_step(max(u_ext / cap, v_ext / (aspect * MAX_LINES), 1e-3))
    coarsest = 10.0 * nice_step(max(u_ext, v_ext / aspect, 1e-3))
    while True:
        row_mm = nice_step(aspect * col_mm)
        grid = _grid_at(u_lo, u_hi, v_lo, v_hi, col_mm, row_mm, v_sign)
        if fits(grid):
            if grid.rows < MIN_DETAIL_ROWS:
                finer = nice_step(col_mm)
                while finer < row_mm * (1 - 1e-9):
                    candidate = _grid_at(u_lo, u_hi, v_lo, v_hi, col_mm, finer, v_sign)
                    if fits(candidate):
                        return candidate
                    finer = nice_step(finer * 1.000001)
            return grid
        if col_mm >= coarsest:
            return grid
        col_mm = nice_step(col_mm * 1.000001)


def _pack(items: Sequence[str], limit: int = MAX_LINE) -> list[str]:
    """Join items with spaces into lines of at most `limit` characters (an over-long item is cut)."""
    lines: list[str] = []
    current = ""
    for item in items:
        item = item[:limit]
        candidate = f"{current} {item}" if current else item
        if len(candidate) > limit:
            lines.append(current)
            current = item
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def json_bytes(text: str) -> int:
    """Bytes of `text` inside a JSON string (each newline is written as two characters)."""
    return len(text.encode("utf-8")) + text.count("\n") + text.count('"') + text.count("\\")


# ---------------------------------------------------------------------------------------------------------------
# projection and rasterisation


def project(points: np.ndarray, view: View) -> np.ndarray:
    """(n, 3) model points -> (n, 3) view coordinates (u, v, w)."""
    p = np.asarray(points, dtype=float).reshape(-1, 3)
    out = np.empty_like(p)
    for k, (index, sign) in enumerate((view.u, view.v, view.w)):
        out[:, k] = sign * p[:, index]
    return out


def _scatter(depth: np.ndarray, col: np.ndarray, row: np.ndarray, w: np.ndarray, clip_w: float | None) -> None:
    keep = (col >= 0) & (col < depth.shape[1]) & (row >= 0) & (row < depth.shape[0]) & np.isfinite(w)
    if clip_w is not None:
        keep &= w <= clip_w + 1e-9
    if keep.any():
        np.maximum.at(depth, (row[keep], col[keep]), w[keep])


def rasterize(tris: np.ndarray, grid: Grid, *, subsamples: int = SUBSAMPLES, clip_w: float | None = None) -> np.ndarray:
    """The nearest w per cell of (m, 3, 3) triangles in view coordinates: (rows, cols), -inf for empty cells.

    Each cell holds subsamples x subsamples sample points at the centres of its fine cells. A cell is material when
    triangles cover (barycentric) at least COVERAGE of its samples, and then takes the nearest covered sample: an
    edge is drawn within half a cell on every side, and a hole shows once about a cell fits inside it. Thin
    features: the vertices of the triangles and points along the edges of triangles seen edge-on (projected area ~
    0: vertical walls in a top view, open surfaces seen from the side) mark the fine cells they fall in; a run of
    covered or marked fine cells along a fine row or column, at most one cell long and touching no material cell,
    makes the cell at its middle material (its nearest hit), so features thinner than half a cell show one cell
    wide. clip_w drops samples nearer than a cut (open surfaces; solids are trimmed before)."""
    t = np.asarray(tris, dtype=float).reshape(-1, 3, 3)
    depth = np.full((grid.rows, grid.cols), -np.inf)
    if len(t) == 0:
        return depth
    s = max(1, int(subsamples))
    su = grid.col_mm / s
    sv = grid.row_mm / s
    fine = np.full((grid.rows * s, grid.cols * s), -np.inf)  # area samples
    lines = np.full_like(fine, -np.inf)  # vertices and edges of edge-on triangles
    u = t[:, :, 0]
    v = t[:, :, 1]
    w = t[:, :, 2]
    # sample (i, j) sits at u0 + (i + 0.5) su, v0 - (j + 0.5) sv
    i_lo = np.ceil((u.min(axis=1) - grid.u0) / su - 0.5 - 1e-9).astype(np.int64)
    i_hi = np.floor((u.max(axis=1) - grid.u0) / su - 0.5 + 1e-9).astype(np.int64)
    j_lo = np.ceil((grid.v0 - v.max(axis=1)) / sv - 0.5 - 1e-9).astype(np.int64)
    j_hi = np.floor((grid.v0 - v.min(axis=1)) / sv - 0.5 + 1e-9).astype(np.int64)
    i_lo = np.maximum(i_lo, 0)
    j_lo = np.maximum(j_lo, 0)
    i_hi = np.minimum(i_hi, fine.shape[1] - 1)
    j_hi = np.minimum(j_hi, fine.shape[0] - 1)
    area2 = (u[:, 1] - u[:, 0]) * (v[:, 2] - v[:, 0]) - (u[:, 2] - u[:, 0]) * (v[:, 1] - v[:, 0])
    scale = max(grid.col_mm, grid.row_mm)
    flat = np.abs(area2) > 1e-12 * scale * scale
    ni = np.where(flat, i_hi - i_lo + 1, 0)
    nj = np.where(flat, j_hi - j_lo + 1, 0)
    ni = np.maximum(ni, 0)
    nj = np.maximum(nj, 0)
    counts = ni * nj
    total = int(counts.sum())
    if total:
        tri = np.repeat(np.arange(len(t)), counts)
        start = np.repeat(np.cumsum(counts) - counts, counts)
        local = np.arange(total) - start
        per_row = ni[tri]
        si = i_lo[tri] + local % np.maximum(per_row, 1)
        sj = j_lo[tri] + local // np.maximum(per_row, 1)
        pu = grid.u0 + (si + 0.5) * su
        pv = grid.v0 - (sj + 0.5) * sv
        u0, v0 = u[tri, 0], v[tri, 0]
        d1u, d1v = u[tri, 1] - u0, v[tri, 1] - v0
        d2u, d2v = u[tri, 2] - u0, v[tri, 2] - v0
        a = area2[tri]
        pu0, pv0 = pu - u0, pv - v0
        l1 = (pu0 * d2v - pv0 * d2u) / a
        l2 = (d1u * pv0 - d1v * pu0) / a
        l0 = 1.0 - l1 - l2
        eps = 1e-9
        inside = (l0 >= -eps) & (l1 >= -eps) & (l2 >= -eps)
        if inside.any():
            wt = w[tri[inside]]
            ws = l0[inside] * wt[:, 0] + l1[inside] * wt[:, 1] + l2[inside] * wt[:, 2]
            _scatter(fine, si[inside], sj[inside], ws, clip_w)
    # vertices
    col = _index((u.ravel() - grid.u0) / su, fine.shape[1])
    row = _index((grid.v0 - v.ravel()) / sv, fine.shape[0])
    _scatter(lines, col, row, w.ravel(), clip_w)
    # edges of triangles seen edge-on (vertical walls in axis views)
    edge_on = ~flat
    if edge_on.any():
        e = t[edge_on]
        a_pts = np.concatenate([e[:, 0], e[:, 1], e[:, 2]])
        b_pts = np.concatenate([e[:, 1], e[:, 2], e[:, 0]])
        length = np.hypot((b_pts[:, 0] - a_pts[:, 0]) / su, (b_pts[:, 1] - a_pts[:, 1]) / sv)
        n = np.maximum(1, np.ceil(length * 2.0).astype(np.int64))
        cap = 4_000_000
        if int(n.sum()) > cap:  # extremely fine meshes: the vertices and covered samples suffice
            n = np.maximum(1, (n * cap) // int(n.sum()))
        seg = np.repeat(np.arange(len(a_pts)), n + 1)
        start = np.repeat(np.cumsum(n + 1) - (n + 1), n + 1)
        k = np.arange(len(seg)) - start
        frac = k / n[seg]
        p = a_pts[seg] + (b_pts[seg] - a_pts[seg]) * frac[:, None]
        col = _index((p[:, 0] - grid.u0) / su, fine.shape[1])
        row = _index((grid.v0 - p[:, 1]) / sv, fine.shape[0])
        _scatter(lines, col, row, p[:, 2], clip_w)
    need = max(1, math.ceil(s * s * COVERAGE))
    area = fine.reshape(grid.rows, s, grid.cols, s)
    both = np.maximum(fine, lines)
    # coverage alone decides material cells (vertex and edge marks would bias the cells on one side of an edge);
    # marks count only for thin features, and lend their depth only to the cells those make material
    solid = np.isfinite(area).sum(axis=(1, 3)) >= need
    thin = _thin_cells(np.isfinite(both), solid, s)
    depth = np.where(solid, area.max(axis=(1, 3)), both.reshape(grid.rows, s, grid.cols, s).max(axis=(1, 3)))
    depth[~(solid | thin)] = -np.inf
    return depth


def _thin_cells(occupied: np.ndarray, solid: np.ndarray, s: int) -> np.ndarray:
    """(rows, cols) cells holding the middle of a thin feature: a run of occupied fine cells along a fine row or a
    fine column, at most s fine cells (one cell) long, none of whose cells is material by coverage."""
    thin = np.zeros_like(solid)
    for occ, sol, along_rows in ((occupied, solid, True), (occupied.T, solid.T, False)):
        padded = np.zeros((occ.shape[0], occ.shape[1] + 2), dtype=np.int8)
        padded[:, 1:-1] = occ
        step = np.diff(padded, axis=1)
        starts = np.argwhere(step == 1)  # (fine line, first fine cell); one per run, in order
        ends = np.argwhere(step == -1)[:, 1]  # one past the last fine cell of the same runs
        if not len(starts):
            continue
        line = starts[:, 0] // s
        first, last = starts[:, 1] // s, (ends - 1) // s
        keep = (ends - starts[:, 1] <= s) & ~sol[line, first] & ~sol[line, last]
        middle = (starts[:, 1] + ends - 1) // 2 // s
        if along_rows:
            thin[line[keep], middle[keep]] = True
        else:
            thin[middle[keep], line[keep]] = True
    return thin


def _shade_rows(depth: np.ndarray, far: float, near: float) -> list[list[str]]:
    span = near - far
    rows: list[list[str]] = []
    top = len(SHADES) - 1
    for r in range(depth.shape[0]):
        line = []
        for c in range(depth.shape[1]):
            d = depth[r, c]
            if not np.isfinite(d):
                line.append(" ")
                continue
            level = top if span <= 1e-12 else int(np.clip(math.floor((d - far) / span * len(SHADES)), 0, top))
            line.append(SHADES[level])
        rows.append(line)
    return rows


# ---------------------------------------------------------------------------------------------------------------
# 2D outlines


def _arc(c: Sequence[float], r: float, a0: float, a1: float, step_mm: float) -> np.ndarray:
    sweep = (a1 - a0) % 360.0
    if sweep == 0.0:
        sweep = 360.0
    n = max(8, math.ceil(math.radians(sweep) * r / max(step_mm, 1e-9)))
    n = min(n, 4096)
    ang = np.radians(a0 + np.linspace(0.0, sweep, n + 1))
    return np.column_stack([c[0] + r * np.cos(ang), c[1] + r * np.sin(ang)])


def entity_polylines(entities: Sequence[Mapping[str, Any]], step_mm: float) -> list[np.ndarray]:
    """Polylines (k, 2) of sketch or flat entities: lines, arcs, circles, polylines and splines (through their
    points); construction entities, points, text and dimensions are left out."""
    out: list[np.ndarray] = []
    for ent in entities:
        if ent.get("construction"):
            continue
        kind = ent.get("type")
        try:
            if kind == "line":
                out.append(np.array([ent["p0"], ent["p1"]], dtype=float))
            elif kind == "arc":
                out.append(_arc(ent["c"], float(ent["r"]), float(ent["a0_deg"]), float(ent["a1_deg"]), step_mm))
            elif kind == "circle":
                out.append(_arc(ent["c"], float(ent["r"]), 0.0, 360.0, step_mm))
            elif kind in ("polyline", "spline"):
                pts = np.asarray(ent.get("pts", []), dtype=float).reshape(-1, 2)
                if len(pts) >= 2:
                    if ent.get("closed") and not np.allclose(pts[0], pts[-1]):
                        pts = np.vstack([pts, pts[:1]])
                    out.append(pts)
        except (KeyError, TypeError, ValueError):
            continue
    return [p for p in out if np.all(np.isfinite(p))]


def _draw(chars: list[list[str]], grid: Grid, poly: np.ndarray, ch: str) -> None:
    step = min(grid.col_mm, grid.row_mm) / 4.0
    for a, b in itertools.pairwise(poly):
        n = max(1, math.ceil(float(np.hypot(*(b - a))) / step))
        t = np.linspace(0.0, 1.0, n + 1)
        pts = a + (b - a) * t[:, None]
        col, row = grid.cells(pts[:, 0], pts[:, 1])
        ok = (col >= 0) & (col < grid.cols) & (row >= 0) & (row < grid.rows)
        for c, r in zip(col[ok], row[ok]):
            if chars[r][c] != OUTLINE:  # cut lines win over bend lines
                chars[r][c] = ch


# ---------------------------------------------------------------------------------------------------------------
# text layout


def _marks_on(canvas: _Canvas, grid: Grid, marks: Sequence[Mark], view: View | None) -> list[list[Any]]:
    """Place the marks' letters (default A..E in order) and return the marks table rows [letter, at_mm, code, ref]."""
    rows: list[list[Any]] = []
    for i, mark in enumerate(marks[:MAX_MARKS]):
        letter = mark.letter or LETTERS[i]
        at = np.asarray(mark.at, dtype=float).reshape(1, 3)
        uvw = project(at, view) if view is not None else at
        col, row = grid.cells(uvw[:, 0], uvw[:, 1])
        c = int(col[0])
        r = int(row[0])
        if -1 <= c <= grid.cols and -1 <= r <= grid.rows:  # a cell outside by one is clamped to the border
            c = min(max(c, 0), grid.cols - 1)
            r = min(max(r, 0), grid.rows - 1)
            if canvas.chars[r][c] not in LETTERS:
                canvas.chars[r][c] = letter
        ref = mark.ref[:MAX_REF] if mark.ref else None
        rows.append([letter, [float(x) for x in mark.at], mark.code[:MAX_REF], ref])
    return rows


def _legend(labels: Sequence[tuple[str, str, str | None]], left_out: int = 0, codes: bool = True) -> list[str]:
    """'A CODE  B CODE ...' lines (codes as in the marks table; without codes 'A B C: codes in marks'), and how many
    marks the budget left out."""
    lines: list[str] = []
    current = ""
    if codes:
        items = [f"{letter} {code[:MAX_REF]}"[:MAX_LINE] for letter, code, _ref in labels]
    else:
        items = [" ".join(letter for letter, _code, _ref in labels) + ": codes in marks"] if labels else []
    if left_out:
        items.append(f"(+{left_out} more not lettered)")
    for item in items:
        candidate = f"{current}  {item}" if current else item
        if len(candidate) > MAX_LINE:
            lines.append(current)
            current = item
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def _rows_for(header_bytes: int, legend_bytes: int, legend_lines: int) -> Any:
    def rows_for(cols: int, label_width: int) -> int:
        line = label_width + 2 + cols + 1 + 2  # label, " |", cells, "|", escaped newline
        budget = TEXT_BUDGET_BYTES - header_bytes - legend_bytes - 2 * line
        by_bytes = budget // line
        by_lines = MAX_LINES - 2 - 2 - legend_lines  # header lines, borders, legend
        return max(1, min(by_bytes, by_lines))

    return rows_for


def _layout(header: Sequence[str], grid: Grid, canvas: _Canvas, legend: Sequence[str]) -> str:
    labels = [_row_label(grid, j) for j in range(grid.rows)]
    lw = max(len(s) for s in labels)
    border = " " * lw + " +" + "-" * grid.cols + "+"
    lines = [*header, border]
    for label, row in zip(labels, canvas.chars):
        lines.append(f"{label.rjust(lw)} |{''.join(row)}|")
    lines.append(border)
    lines += legend
    return "\n".join(line.rstrip() for line in lines)


def _width_limit(width: int) -> int:
    return max(4, min(int(width), MAX_LINE - 4))


def _span(view: View, which: str, lo: float, hi: float, step: float) -> str:
    """'x -20..20 mm' for u (left to right) or 'y 12..-12 mm' for v (top to bottom)."""
    index, sign = getattr(view, which)
    a, b = (sign * lo, sign * hi) if which == "u" else (sign * hi, sign * lo)
    return f"{AXES[index]} {num(a, step)}..{num(b, step)} mm"


# ---------------------------------------------------------------------------------------------------------------
# entry points


@dataclass(frozen=True)
class AsciiView:
    """A rendered view: the text and its metrics; `filled` counts the drawn cells (letters aside)."""

    text: str
    col_mm: float
    row_mm: float
    depth_range_mm: tuple[float, float]
    marks: list[list[Any]]
    cols: int
    rows: int
    filled: int = 0


def _marks_fitting(marks: Sequence[Mark]) -> tuple[list[Mark], list[str], int]:
    """The marks (letters set: A..E by place unless given) whose legend and table leave the picture at least
    MIN_PICTURE_BYTES of the text budget: the legend names the codes while they fit, else the letters only, and
    the last marks are left out when even that does not fit; (marks, legend lines, bytes of both)."""
    kept = [m if m.letter else replace(m, letter=LETTERS[i]) for i, m in enumerate(marks[:MAX_MARKS])]
    left_out = 0
    while True:
        table = sum(
            len(json.dumps([m.letter, [round(float(x), 3) for x in m.at], m.code[:MAX_REF], m.ref and m.ref[:MAX_REF]]))
            + 1
            for m in kept
        )
        for codes in (True, False):
            legend = _legend([(str(m.letter), m.code, m.ref) for m in kept], left_out, codes)
            used = sum(len(line) + 2 for line in legend) + table
            if not kept or used <= TEXT_BUDGET_BYTES - HEADER_BYTES - MIN_PICTURE_BYTES:
                return kept, legend, used
        kept.pop()
        left_out += 1


def _compose(
    extent_uv: tuple[float, float, float, float],
    width: int,
    marks: Sequence[Mark],
    header_items: Any,
    draw: Any,
    mark_view: View,
    v_sign: int = 1,
) -> tuple[str, Grid, list[list[Any]], int]:
    """Plan the grid against the text budget (the header measured, not guessed), draw, place marks, lay out;
    returns (text, grid, marks table rows, drawn cells)."""
    u_lo, u_hi, v_lo, v_hi = extent_uv
    kept, legend, legend_bytes = _marks_fitting(marks)
    header_bytes = HEADER_BYTES
    header_lines = 2
    grid = Grid(0.0, 0.0, 1.0, 1.0, 1, 1, v_sign)
    header: list[str] = []
    for _ in range(3):
        rows_for = _rows_for(header_bytes, legend_bytes, len(legend) + header_lines - 2)
        grid = _plan(u_lo, u_hi, v_lo, v_hi, _width_limit(width), rows_for, v_sign=v_sign)
        header = _pack(header_items(grid))
        measured = sum(len(line) + 2 for line in header)
        if measured <= header_bytes and len(header) <= header_lines:
            break
        header_bytes, header_lines = measured, len(header)
    canvas = _Canvas(draw(grid))
    filled = sum(1 for row in canvas.chars for c in row if c != " ")
    table = _marks_on(canvas, grid, kept, mark_view)
    return _layout(header, grid, canvas, legend), grid, table, filled


def render_solid(
    tris_world: np.ndarray,
    view_name: str,
    *,
    width: int = 48,
    marks: Sequence[Mark] = (),
    extent: tuple[Sequence[float], Sequence[float]] | None = None,
    clip_w: float | None = None,
    section_note: str = "",
) -> AsciiView:
    """Depth view of (m, 3, 3) triangles in model coordinates (already posed, and trimmed at a section).

    `extent` is the (min, max) corner box that sets the grid and the shade ramp (default: the triangles' box);
    `clip_w` (view coordinate w) drops samples nearer than a cut, for open surfaces."""
    view = VIEWS[view_name]
    t = np.asarray(tris_world, dtype=float).reshape(-1, 3, 3)
    if extent is None:
        pts = t.reshape(-1, 3)
        lo3, hi3 = pts.min(axis=0), pts.max(axis=0)
    else:
        lo3, hi3 = np.asarray(extent[0], dtype=float), np.asarray(extent[1], dtype=float)
    box = project(np.array([lo3, hi3]), view)
    u_lo, v_lo, w_lo = box.min(axis=0)
    u_hi, v_hi, w_hi = box.max(axis=0)
    far, near = float(w_lo), float(w_hi)
    index, sign = view.w
    far_world, near_world = sign * far, sign * near
    uvw = project(t.reshape(-1, 3), view).reshape(-1, 3, 3)

    def header_items(grid: Grid) -> list[str]:
        step = 0.001
        items = [
            f"{view.name}:",
            f"{_span(view, 'u', grid.u0, grid.u0 + grid.cols * grid.col_mm, grid.col_mm)},",
            f"1 col = {num(grid.col_mm, grid.col_mm)} mm;",
            f"{_span(view, 'v', grid.v0 - grid.rows * grid.row_mm, grid.v0, grid.row_mm)},",
            f"1 row = {num(grid.row_mm, grid.row_mm)} mm;",
            f"shade {SHADES} = {AXES[index]} {num(far_world, step)}..{num(near_world, step)} mm (far..near)",
        ]
        if section_note:
            items.append(section_note)
        return items

    def draw(grid: Grid) -> list[list[str]]:
        return _shade_rows(rasterize(uvw, grid, clip_w=clip_w), far, near)

    text, grid, table, filled = _compose(
        (float(u_lo), float(u_hi), float(v_lo), float(v_hi)), width, marks, header_items, draw, view, view.v[1]
    )
    return AsciiView(
        text=text,
        col_mm=grid.col_mm,
        row_mm=grid.row_mm,
        depth_range_mm=(far_world, near_world),
        marks=table,
        cols=grid.cols,
        rows=grid.rows,
        filled=filled,
    )


def render_outlines(
    layers: Sequence[tuple[str, Sequence[np.ndarray]]],
    *,
    width: int = 48,
    marks: Sequence[Mark] = (),
    label: str = "sketch",
) -> AsciiView:
    """Outline view of 2D polylines grouped by layer name ('#' for cut and profile lines, ':' for bend and hidden
    lines; DIM and HATCH layers are left out), in the plane's own (u, v) coordinates; marks use their x and y."""
    drawn = [(name, [np.asarray(p, dtype=float).reshape(-1, 2) for p in ps]) for name, ps in layers]
    drawn = [(name, [p for p in ps if len(p)]) for name, ps in drawn if name not in _SKIPPED_LAYERS]
    polys = [p for _, ps in drawn for p in ps]
    if polys:
        pts = np.vstack(polys)
        u_lo, v_lo = (float(x) for x in pts.min(axis=0))
        u_hi, v_hi = (float(x) for x in pts.max(axis=0))
    else:
        u_lo = v_lo = u_hi = v_hi = 0.0
    secondary = any(name in _SECONDARY_LAYERS for name, ps in drawn if ps)

    def header_items(grid: Grid) -> list[str]:
        u_end = grid.u0 + grid.cols * grid.col_mm
        v_end = grid.v0 - grid.rows * grid.row_mm
        return [
            f"{label}:",
            f"u {num(grid.u0, grid.col_mm)}..{num(u_end, grid.col_mm)} mm,",
            f"1 col = {num(grid.col_mm, grid.col_mm)} mm;",
            f"v {num(grid.v0, grid.row_mm)}..{num(v_end, grid.row_mm)} mm,",
            f"1 row = {num(grid.row_mm, grid.row_mm)} mm;",
            f"outline '{OUTLINE}'" + (f", bend or hidden '{SECONDARY}'" if secondary else ""),
        ]

    def draw(grid: Grid) -> list[list[str]]:
        chars = [[" "] * grid.cols for _ in range(grid.rows)]
        for name, ps in sorted(drawn, key=lambda item: item[0] in _SECONDARY_LAYERS, reverse=True):
            ch = SECONDARY if name in _SECONDARY_LAYERS else OUTLINE
            for p in ps:
                _draw(chars, grid, p if len(p) > 1 else np.vstack([p, p]), ch)
        return chars

    plane = View("plane", (0, 1), (1, 1), (2, 1))
    text, grid, table, filled = _compose((u_lo, u_hi, v_lo, v_hi), width, marks, header_items, draw, plane)
    return AsciiView(
        text=text,
        col_mm=grid.col_mm,
        row_mm=grid.row_mm,
        depth_range_mm=(0.0, 0.0),
        marks=table,
        cols=grid.cols,
        rows=grid.rows,
        filled=filled,
    )
