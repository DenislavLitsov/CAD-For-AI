"""FDM printability on exact layer sections (section 8.11): overhangs from layer offsets, islands, thin regions,
bridges, z and xy gaps between bodies, the first layer and the bed fit. Sparse cores live in sparse.py.

Every layer is an exact Manifold.slice at the LayerPlan's mid-layer heights, measured from the bed (the model's lowest
point with place=True, z = 0 otherwise). Sections are simplified by SIMPLIFY_MM (far below the accuracy band) so that
dense tessellations stay fast; identical consecutive sections (prismatic layers) reuse their results.

- Overhang of layer k: the new area of layer k (outside layer k-1) that lies beyond layer k-1 offset by
  dz tan(overhang_deg) is steep there; the steep part of the new area is counted in full (the excess grown back by
  the allowance), so overhang_mm2 is the projected xy area of surfaces steeper than overhang_deg. The first layer
  is compared with the bed contact (the section just above the bed). Layers next to a steep layer whose new area is
  only partly steep are re-sliced at a quarter layer (a steep surface ending inside a layer is not lost). A
  tessellated 45 deg chamfer moves exactly dz per layer and raises nothing.
- Islands: pieces of layer k with less than island_share_ratio of their area over layer k-1.
- Thin: the residue of a morphological opening of radius line/2 (narrower than one line) and line (two lines),
  reported as the union of the residues projected on xy. Pieces the opening removes whole (a pin, a fin) always
  count; only the specks it shaves off the convex corners of a region that stays (under SPECK_RATIO r^2: a right
  angle leaves r^2 (1 - pi/4), corners down to about 65 deg less than r^2) are dropped. So is the tip of a round top
  that a layer just cuts: wide enough a quarter of the layer lower, gone a quarter higher. What is narrower than one
  line is narrower than two: the 2-line residue includes the 1-line residue.
- Bridges: unsupported new area anchored on two or more sides (two anchor pieces, or its farthest point inside the
  hull of the anchors); span = 2 x the largest distance to the support below (raster distance transform).
- Z gaps: downward-facing area of a body looks down through empty layers to the next material of another body
  (or another `between` target): the number of empty layers between them.
- XY gaps: per layer, the distance between the boundaries of two separate bodies (shapely); every pair of bodies
  counts unless `between` narrows the pairs (bodies of one STL or one boolean share a name, so names cannot tell
  them apart).
- Unprinted bodies: a body no mid-layer plane cuts (thinner than half a layer at its height) prints nothing.
- Overhang accuracy: exact for straight surfaces (a whole layer ring is steep or not); where the cut-off angle
  falls inside a curved surface the transition ring is counted whole or not at all, so the bound is the length of
  the border between steep and non-steep new area (same and adjacent layers) x half the ring width dz tan(limit).
- First layer: the bed contact area and the smallest distance between first-layer pieces.
- Bed fit: kernel.bed.bed_fit as placed; when it does not fit, the 1 deg rotation with the largest clearance.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import cache
from typing import TYPE_CHECKING, Any

import manifold3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.bed import bed_fit_report
from cad_for_ai.kernel.fixtures import fixture
from cad_for_ai.lib.printcheck.cluster import Spot, anchor, boundary_lines, piece_table, section_key

if TYPE_CHECKING:
    from cad_for_ai.kernel.layers import LayerPlan
    from cad_for_ai.kernel.mesh import MeshModel

__all__ = [
    "SIMPLIFY_MM",
    "FdmReport",
    "FdmRules",
    "Layers",
    "analyse_fdm",
    "bed_fit_report",
    "body_names",
    "build_layers",
    "island_spots",
    "join_quality",
    "overhang_layers",
    "overhang_triangles",
    "stack_sections",
    "steep_new_area",
]

SIMPLIFY_MM = 2e-4  # section simplification (vertex deviation), far below the 1e-3 mm accuracy band
ALLOW_TOL_MM = 5e-4  # added to the overhang allowance: simplification and round-join chords never read as steep
TINY_MM2 = 1e-6  # areas below this are empty
SPECK_MM2 = 1e-3  # steep, island and gap pieces below this are numerical specks
BED_CONTACT_MM = 1e-4  # the bed contact is the section this far above the bed
OFF_BED_MM = 0.01  # a body whose lowest point is higher than this above the bed is off the bed
REFINE_STEPS = 4  # sub-slices per layer where a steep surface may end inside the layer
MAX_GAP_LAYERS = 10  # z gaps are searched this many layers down (at least 2 x z_gap_layers)
XY_SEARCH_MM = 2.0  # bodies farther apart than this in a layer are not measured (their gap is large)
SPECK_RATIO = 1.0  # thin residue under this x r^2 next to a region the opening keeps is a corner speck
BAND_MM = 1e-3  # width of the band that measures the length of a border between two regions
ROUND = manifold3d.JoinType.Round


@dataclass(frozen=True)
class FdmRules:
    """The printer and rule values check.fdm uses (from the printer profile and the op's parameters)."""

    line_outer_mm: float = 0.42
    line_inner_mm: float = 0.45
    walls: int = 2
    top_layers: int = 4
    bottom_layers: int = 4
    density_ratio: float = 0.15
    solid_below_mm2: float = 0.0
    overhang_deg: float = 45.0
    island_share_ratio: float = 0.03
    z_gap_layers: int = 2
    bridge_max_mm: float = 10.0
    pip_radial_mm: float = 0.35
    elephant_foot_mm: float = 0.15
    bed_mm: tuple[float, float, float] = (220.0, 220.0, 250.0)
    reach_mm: float = 4.0
    min_fill_ratio: float = 0.9


@dataclass
class Layers:
    """Exact layer sections of a model on the bed: mid-plane heights, layer tops and bottoms, sections, the bed
    contact, identity keys and the pieces of every layer."""

    bed_z: float
    zs: np.ndarray
    tops: np.ndarray
    bottoms: np.ndarray
    sections: list[manifold3d.CrossSection]
    contact: manifold3d.CrossSection
    keys: list[str]
    pieces: list[list[dict[str, Any]]]
    manifold: manifold3d.Manifold

    def __len__(self) -> int:
        return len(self.zs)

    def same(self, k: int) -> bool:
        """True when layer k equals layer k-1 exactly (results of k-1 can be reused)."""
        return k > 0 and self.keys[k] == self.keys[k - 1]

    def section_at(self, z: float) -> manifold3d.CrossSection:
        """An extra exact section (simplified like the layers)."""
        return simplified(self.manifold.slice(float(z)))


@dataclass
class FdmReport:
    """Metrics of check.fdm and the problem spots behind its findings."""

    metrics: dict[str, Any] = field(default_factory=dict)
    spots: dict[str, list[Spot]] = field(default_factory=dict)
    gaps: list[dict[str, Any]] = field(default_factory=list)  # z gaps: spot data with the fix
    bodies: list[str] = field(default_factory=list)
    resolution_mm: float = 0.05
    overhang_bound_mm2: float = 0.0
    overhang_sections: list[tuple[int, float, manifold3d.CrossSection]] = field(default_factory=list)


def simplified(cs: manifold3d.CrossSection) -> manifold3d.CrossSection:
    """CrossSection.simplify at SIMPLIFY_MM (empty stays empty)."""
    if cs.is_empty():
        return cs
    return cs.simplify(SIMPLIFY_MM)


def join_quality(radius_mm: float, chord_mm: float = 1e-4) -> int:
    """Segments per 360 deg of a round join of this radius whose chord sagitta stays below chord_mm."""
    r = abs(float(radius_mm))
    if r <= chord_mm:
        return 16
    n = math.ceil(math.pi / math.acos(max(-1.0, 1.0 - chord_mm / r)))
    return int(min(2048, max(32, n)))


def offset(cs: manifold3d.CrossSection, delta: float) -> manifold3d.CrossSection:
    """Round-joined offset with enough segments for the accuracy band."""
    if cs.is_empty() or delta == 0:
        return cs
    return cs.offset(float(delta), ROUND, 2.0, join_quality(delta))


def opening(cs: manifold3d.CrossSection, radius: float, slack: float = 1e-3) -> manifold3d.CrossSection:
    """Morphological opening (erode then dilate by radius, plus a small slack against slivers along walls)."""
    if cs.is_empty():
        return cs
    return offset(offset(cs, -radius), radius + slack)


def stack_sections(
    m: manifold3d.Manifold, zs: Sequence[float], *, tick: Callable[[float, str], None] | None = None
) -> tuple[list[manifold3d.CrossSection], list[str]]:
    """Simplified exact sections at heights zs and their identity keys; a section equal to the one below (same key
    of the raw slice) is the same object, so prismatic layers share every derived result."""
    sections: list[manifold3d.CrossSection] = []
    keys: list[str] = []
    n = len(zs)
    for k, z in enumerate(zs):
        raw = m.slice(float(z))
        clean = raw.simplify(1e-9) if not raw.is_empty() else raw  # collinear points (quad diagonals) removed
        key = section_key(clean)
        if k > 0 and key == keys[-1]:
            sections.append(sections[-1])
        else:
            sections.append(simplified(clean))
        keys.append(key)
        if tick is not None and k % 50 == 0:
            tick(0.25 * k / max(1, n), f"{k}/{n} layers sliced")
    return sections, keys


def build_layers(
    model: MeshModel,
    plan: LayerPlan,
    *,
    place: bool = True,
    tick: Callable[[float, str], None] | None = None,
) -> Layers:
    """The exact, simplified layer sections of a model at the plan's mid-layer heights from the bed."""
    lo, hi = model.bbox()
    bed_z = float(lo[2]) if place else 0.0
    height = float(hi[2]) - bed_z
    if height <= 0:
        raise CadError(
            "E_GEOM_EMPTY",
            "the model lies entirely below the bed (z = 0)",
            "pass place=true, or move the model above z = 0",
            param="place",
            retry={"place": True},
        )
    tops = bed_z + plan.tops(height)
    zs = bed_z + plan.mids(height)
    bottoms = np.concatenate([[bed_z], tops])[:-1]
    m = model.manifold
    sections, keys = stack_sections(m, zs, tick=tick)
    pieces: list[list[dict[str, Any]]] = []
    for k, cs in enumerate(sections):
        if k > 0 and keys[k] == keys[k - 1]:
            pieces.append(pieces[k - 1])
        else:
            pieces.append(piece_table(cs, SPECK_MM2))
    contact = (
        simplified(m.slice(bed_z + BED_CONTACT_MM)) if lo[2] <= bed_z + BED_CONTACT_MM else manifold3d.CrossSection()
    )
    return Layers(
        bed_z=bed_z,
        zs=zs,
        tops=tops,
        bottoms=bottoms,
        sections=sections,
        contact=contact,
        keys=keys,
        pieces=pieces,
        manifold=m,
    )


# --- overhangs ---------------------------------------------------------------------------------------------------


def steep_new_area(
    prev: manifold3d.CrossSection, cur: manifold3d.CrossSection, dz: float, tan_limit: float
) -> tuple[manifold3d.CrossSection, float, manifold3d.CrossSection]:
    """(steep region, steep area, new area) of `cur` over `prev` a height dz below: the new area (cur - prev) is
    steep where it reaches beyond prev offset by dz tan_limit; the steep part of the new area is returned in full."""
    empty = manifold3d.CrossSection()
    new = cur - prev if not prev.is_empty() else cur
    if new.is_empty() or new.area() <= TINY_MM2 or not math.isfinite(tan_limit):
        return empty, 0.0, new
    allow = dz * tan_limit + ALLOW_TOL_MM
    excess = cur - offset(prev, allow) if not prev.is_empty() else cur
    pieces = [p for p in excess.decompose() if p.area() > SPECK_MM2 * 0.1]
    if not pieces or sum(p.area() for p in pieces) <= SPECK_MM2:
        return empty, 0.0, new
    grown = offset(manifold3d.CrossSection.batch_boolean(pieces, manifold3d.OpType.Add), allow + ALLOW_TOL_MM)
    steep = new ^ grown
    return steep, float(steep.area()), new


def overhang_layers(
    layers: Layers, rules: FdmRules, *, capture: list[tuple[int, float, manifold3d.CrossSection]] | None = None
) -> tuple[list[float], list[list[Spot]], list[manifold3d.CrossSection], float]:
    """Per layer: the steep area, its spots, and the new area (layer k minus layer k-1, kept for islands and
    bridges); and the error bound of the summed steep area (module doc)."""
    n = len(layers)
    deg = float(rules.overhang_deg)
    tan_limit = math.tan(math.radians(deg)) if deg < 89.999 else math.inf
    steep_area = [0.0] * n
    spots: list[list[Spot]] = [[] for _ in range(n)]
    news: list[manifold3d.CrossSection] = []
    regions: list[manifold3d.CrossSection] = []
    refined_sections: dict[int, list[tuple[float, manifold3d.CrossSection]]] = {}
    partial = [False] * n
    for k in range(n):
        prev = layers.contact if k == 0 else layers.sections[k - 1]
        dz = layers.zs[k] - (layers.bed_z + BED_CONTACT_MM if k == 0 else layers.zs[k - 1])
        if layers.same(k):
            news.append(manifold3d.CrossSection())
            regions.append(manifold3d.CrossSection())
            continue
        steep, area, new = steep_new_area(prev, layers.sections[k], float(dz), tan_limit)
        news.append(new)
        regions.append(steep)
        new_area = float(new.area()) if not new.is_empty() else 0.0
        steep_area[k] = area
        spots[k] = _region_spots(steep, float(layers.zs[k]))
        partial[k] = new_area > SPECK_MM2 and area < new_area - SPECK_MM2
    if math.isfinite(tan_limit):
        for k in range(n):
            neighbour = (k > 0 and steep_area[k - 1] > 0) or (k + 1 < n and steep_area[k + 1] > 0) or k == 0
            if not (partial[k] and neighbour):
                continue
            samples = [] if capture is not None else None
            refined, refined_spots = _refine(layers, k, tan_limit, capture=samples)
            if refined > steep_area[k]:
                steep_area[k] = refined
                spots[k] = refined_spots
                if samples is not None:
                    refined_sections[k] = samples
    if capture is not None:
        # A refined layer replaces its coarse estimate. Never count both sets.
        for k, region in enumerate(regions):
            for z, cs in refined_sections.get(k, [(float(layers.zs[k]), region)]):
                if not cs.is_empty() and cs.area() > 0:
                    capture.append((k + 1, z, cs))
    bound = _overhang_bound(layers, regions, news, tan_limit) if math.isfinite(tan_limit) else 0.0
    return steep_area, spots, news, bound


def overhang_triangles(report: FdmReport) -> np.ndarray:
    """Triangulate the exact overhang sections used for the reported projected area.

    Each row holds a one-based layer, model-space Z and three XY points. Different
    cross sections of one layer can contribute at different Z values after refinement.
    """
    rows = []
    total = 0.0
    for k, z, region in report.overhang_sections:
        polys = [np.ascontiguousarray(p, dtype=float) for p in region.to_polygons() if len(p) >= 3]
        if not polys:
            continue
        indices = np.asarray(manifold3d.triangulate(polys), dtype=int).reshape(-1, 3)
        tri = np.vstack(polys)[indices]
        ab, ac = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
        areas = np.abs(ab[:, 0] * ac[:, 1] - ab[:, 1] * ac[:, 0]) / 2
        total += float(areas.sum())
        valid = tri[areas > 0]
        rows.append(np.column_stack((np.full(len(valid), k), np.full(len(valid), z), valid.reshape(-1, 6))))
    if not math.isclose(total, float(report.metrics["overhang_mm2"]), abs_tol=1e-6, rel_tol=1e-6):
        raise CadError(
            "E_GEOM_OP_FAILED",
            "The map could not reproduce the measured overhang area.",
            "Run check.fdm without overhang_file and inspect the findings.",
        )
    return np.concatenate(rows) if rows else np.empty((0, 8))


def _overhang_bound(
    layers: Layers, steep: Sequence[manifold3d.CrossSection], news: Sequence[manifold3d.CrossSection], tan_limit: float
) -> float:
    """Sum over layers of the border between a layer's steep area and the non-steep new area of the same or an
    adjacent layer (measured as a BAND_MM band) x half the ring width at the cut-off."""
    n = len(layers)
    flat: list[manifold3d.CrossSection | None] = []
    for k in range(n):
        new = news[k]
        if new.is_empty() or new.area() <= SPECK_MM2:
            flat.append(None)
            continue
        rest = new - steep[k] if not steep[k].is_empty() else new
        flat.append(rest if not rest.is_empty() and rest.area() > SPECK_MM2 else None)
    total = 0.0
    for k in range(n):
        s = steep[k]
        if s.is_empty() or s.area() <= SPECK_MM2:
            continue
        others = [flat[j] for j in (k - 1, k, k + 1) if 0 <= j < n and flat[j] is not None]
        if not others:
            continue
        band = offset(s, BAND_MM) - s
        near = manifold3d.CrossSection.batch_boolean(others, manifold3d.OpType.Add)  # type: ignore[arg-type]
        length = float((band ^ near).area()) / BAND_MM
        dz = float(layers.zs[k] - (layers.bed_z if k == 0 else layers.zs[k - 1]))
        total += length * dz * tan_limit / 2.0
    return total


def _refine(
    layers: Layers, k: int, tan_limit: float, *, capture: list[tuple[float, manifold3d.CrossSection]] | None = None
) -> tuple[float, list[Spot]]:
    """Re-slice layer k's interval at REFINE_STEPS sub-steps and sum the steep new area of every sub-step."""
    z0 = layers.bed_z + BED_CONTACT_MM if k == 0 else float(layers.zs[k - 1])
    z1 = float(layers.zs[k])
    prev = layers.contact if k == 0 else layers.sections[k - 1]
    total = 0.0
    out: list[Spot] = []
    dz = (z1 - z0) / REFINE_STEPS
    for j in range(1, REFINE_STEPS + 1):
        cur = layers.sections[k] if j == REFINE_STEPS else layers.section_at(z0 + j * dz)
        steep, area, _ = steep_new_area(prev, cur, dz, tan_limit)
        total += area
        out += _region_spots(steep, z0 + j * dz)
        if capture is not None and area > 0:
            capture.append((z0 + j * dz, steep))
        prev = cur
    return total, out


def _region_spots(region: manifold3d.CrossSection, z: float, min_area: float = SPECK_MM2) -> list[Spot]:
    if region.is_empty():
        return []
    out = []
    for piece in region.decompose():
        area = float(piece.area())
        if area > min_area:
            cx, cy = anchor(piece)
            out.append(Spot(cx, cy, z, area))
    return out


class _Near:
    """The pieces of a section with their boxes, so that a small piece is compared with what lies near it only."""

    def __init__(self, cs: manifold3d.CrossSection) -> None:
        self.pieces = cs.decompose()
        self.boxes = np.array([p.bounds() for p in self.pieces], dtype=np.float64).reshape(-1, 4)

    def around(self, piece: manifold3d.CrossSection) -> manifold3d.CrossSection:
        """The pieces whose boxes meet the box of `piece`."""
        x0, y0, x1, y1 = piece.bounds()
        b = self.boxes
        near = np.flatnonzero((b[:, 0] <= x1) & (b[:, 1] <= y1) & (b[:, 2] >= x0) & (b[:, 3] >= y0))
        return manifold3d.CrossSection.batch_boolean([self.pieces[i] for i in near], manifold3d.OpType.Add)

    def meets(self, piece: manifold3d.CrossSection) -> bool:
        """Whether `piece` shares some area with the section."""
        return not (piece ^ self.around(piece)).is_empty()


# --- islands -----------------------------------------------------------------------------------------------------


def island_spots(layers: Layers, news: Sequence[manifold3d.CrossSection], share: float, min_area: float) -> list[Spot]:
    """Pieces of layer k (k >= 1) with less than `share` of their area over layer k-1."""
    out: list[Spot] = []
    for k in range(1, len(layers)):
        new = news[k]
        if layers.same(k) or new.is_empty() or new.area() <= TINY_MM2:
            continue
        under_air = _Near(new)
        for piece in layers.pieces[k]:
            area = piece["area"]
            if area < min_area:
                continue
            loose = piece["cs"] ^ under_air.around(piece["cs"])
            unsupported = float(loose.area())
            if area - unsupported < share * area:
                # at the largest unsupported part (the underside), not at the support's centroid
                parts = sorted(loose.decompose(), key=lambda c: -c.area())
                cx, cy = anchor(parts[0]) if parts else piece["c"]
                out.append(Spot(cx, cy, float(layers.zs[k]), area, value=area - unsupported))
    return out


# --- thin regions ------------------------------------------------------------------------------------------------


def _tips(layers: Layers, k: int, radius: float) -> Callable[[manifold3d.CrossSection], bool]:
    """Tells of a thin piece of layer k whether it is only the tip of a wider top: a quarter of the layer above the cut
    nothing is left of it, and a quarter below the model is wide enough all over it, corner specks aside. A raised line
    is as thin as its tip, but higher. The two sections are cut when the first piece asks, once for all of a layer."""
    cut = float(layers.zs[k])
    quarter = (cut - float(layers.bottoms[k])) / 2.0
    above = cache(lambda: _Near(layers.section_at(cut + quarter)))
    wide_below = cache(lambda: _Near(opening(layers.section_at(cut - quarter), radius)))

    def is_tip(piece: manifold3d.CrossSection) -> bool:
        if above().meets(piece):
            return False
        left = float((piece - wide_below().around(piece)).area())
        return left <= min(SPECK_RATIO * radius * radius, float(piece.area()) / 2.0)

    return is_tip


def _thin(
    layers: Layers,
    radius: float,
    tick: Callable[[float, str], None] | None,
    also: Sequence[manifold3d.CrossSection] = (),
) -> tuple[float, list[Spot], list[manifold3d.CrossSection]]:
    """(xy-projected area of the residue of an opening by `radius` united with `also`, residue spots per layer, the
    residue pieces): pieces removed whole always count; a piece under SPECK_RATIO r^2 that touches what the
    opening keeps is a corner speck."""
    speck = SPECK_RATIO * radius * radius
    residues: list[manifold3d.CrossSection] = []
    spots: list[Spot] = []
    last: list[tuple[manifold3d.CrossSection, float, float, float]] = []
    for k, cs in enumerate(layers.sections):
        z = float(layers.zs[k])
        if not layers.same(k):
            last = []
            if not cs.is_empty():
                opened = opening(cs, radius)
                kept, is_tip = _Near(opened), _tips(layers, k, radius)
                for piece in (cs - opened).decompose():
                    area = float(piece.area())
                    if area <= TINY_MM2:
                        continue
                    if area < speck and kept.meets(offset(piece, BAND_MM)):
                        continue
                    if is_tip(piece):
                        continue
                    cx, cy = anchor(piece)
                    last.append((piece, cx, cy, area))
                    residues.append(piece)
        spots += [Spot(cx, cy, z, area) for _, cx, cy, area in last]
        if tick is not None and k % 50 == 0:
            tick(0.3 + 0.2 * k / max(1, len(layers)), f"thin regions {k}/{len(layers)}")
    pieces = residues + list(also)
    if not pieces:
        return 0.0, spots, residues
    union = manifold3d.CrossSection.batch_boolean(pieces, manifold3d.OpType.Add)
    return float(union.area()), spots, residues


# --- bridges -----------------------------------------------------------------------------------------------------


def _bridges(layers: Layers, news: Sequence[manifold3d.CrossSection], rules: FdmRules) -> tuple[list[Spot], float]:
    """Bridge spots (size = span in mm) and the raster resolution used."""
    line = float(rules.line_inner_mm)
    res = max(0.02, min(0.05, line / 8.0))
    out: list[Spot] = []
    deg = min(float(rules.overhang_deg), 89.0)
    tan_limit = math.tan(math.radians(deg))
    for k in range(1, len(layers)):
        new = news[k]
        if layers.same(k) or new.is_empty() or new.area() <= line * line:
            continue
        prev = layers.sections[k - 1]
        dz = float(layers.zs[k] - layers.zs[k - 1])
        excess = new - offset(prev, dz * tan_limit + ALLOW_TOL_MM)
        if excess.is_empty() or excess.area() <= line * line:
            continue
        for piece in new.decompose():
            if (piece ^ excess).area() <= line * line:
                continue
            span = _span(piece, prev, res, line)
            if span is not None:
                cx, cy = anchor(piece)
                out.append(Spot(cx, cy, float(layers.zs[k]), span[0], value=span[0], data={"anchors": span[1]}))
    return out, res


def _span(
    region: manifold3d.CrossSection, support: manifold3d.CrossSection, res: float, line: float
) -> tuple[float, int] | None:
    """(2 x the largest distance from the region to the support below, anchor count) when the region is anchored
    on two or more sides; None for cantilevers and floating regions."""
    from scipy.ndimage import distance_transform_edt

    from cad_for_ai.kernel.voxel import rasterize

    near = support ^ offset(region, 2.0 * line)
    if near.is_empty() or near.area() <= TINY_MM2:
        return None
    anchors = [p for p in near.decompose() if p.area() > SPECK_MM2]
    if not anchors:
        return None
    x0, y0, x1, y1 = region.bounds()
    pad = 2.0 * line + 2 * res
    x0, y0, x1, y1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
    while (x1 - x0) * (y1 - y0) / (res * res) > 4e6:
        res *= 1.5
    xs = np.arange(x0 + res / 2, x1, res)
    ys = np.arange(y0 + res / 2, y1, res)
    if len(xs) < 2 or len(ys) < 2:
        return None
    inside = rasterize(region, xs, ys)
    held = rasterize(support, xs, ys)
    if not inside.any() or not held.any():
        return None
    dist = distance_transform_edt(~held) * res
    masked = np.where(inside, dist, -1.0)
    far = np.unravel_index(int(np.argmax(masked)), masked.shape)
    d_max = float(masked[far])
    if d_max <= line:
        return None
    count = len(anchors)
    if count < 2 and not _inside_hull(anchors, (float(xs[far[0]]), float(ys[far[1]]))):
        return None
    return 2.0 * d_max, count


def _inside_hull(pieces: Sequence[manifold3d.CrossSection], point: tuple[float, float]) -> bool:
    import shapely

    pts = [np.asarray(p, dtype=np.float64) for piece in pieces for p in piece.to_polygons() if len(p) >= 3]
    if not pts:
        return False
    hull = shapely.MultiPoint(np.vstack(pts)).convex_hull
    return bool(hull.buffer(1e-9).contains(shapely.Point(point)))


# --- bodies, z gaps and xy gaps ------------------------------------------------------------------------------------


def body_names(model: MeshModel) -> list[str]:
    """The name of each body (MeshModel.body_manifolds order): the feature of its largest named face group, else
    body<i>."""
    out = []
    names = model.names
    for i, body in enumerate(model.body_manifolds()):
        mm = body.to_mesh64()
        verts = np.asarray(mm.vert_properties, dtype=np.float64)[:, :3]
        tris = np.asarray(mm.tri_verts, dtype=np.int64)
        fid = np.asarray(mm.face_id, dtype=np.int64).reshape(-1) if len(mm.face_id) else np.zeros(len(tris), int)
        cr = np.cross(verts[tris[:, 1]] - verts[tris[:, 0]], verts[tris[:, 2]] - verts[tris[:, 0]])
        area = 0.5 * np.linalg.norm(cr, axis=1)
        best, best_area = None, -1.0
        for lab in np.unique(fid):
            text = names.name(int(lab)) if lab else None
            if not text:
                continue
            a = float(area[fid == lab].sum())
            if a > best_area:
                best, best_area = text.split(".", 1)[0], a
        out.append(best or f"body{i}")
    return out


def body_labels(model: MeshModel) -> list[set[int]]:
    """The face labels of each body (MeshModel.body_manifolds order)."""
    out = []
    for body in model.body_manifolds():
        mm = body.to_mesh64()
        fid = np.asarray(mm.face_id, dtype=np.int64).reshape(-1)
        out.append({int(x) for x in np.unique(fid) if x})
    return out


def _gap_pairs(n: int, between: Sequence[set[int]] | None) -> set[tuple[int, int]]:
    """Unordered body pairs whose gaps count: every pair of the n bodies, or bodies of two different `between`
    targets (one target: the target's bodies against every other body)."""
    pairs: set[tuple[int, int]] = set()
    if between is None:
        for a in range(n):
            for b in range(a + 1, n):
                pairs.add((a, b))
        return pairs
    targets = [set(t) for t in between if t]
    if len(targets) == 1:
        for a in targets[0]:
            for b in range(n):
                if b not in targets[0]:
                    pairs.add((min(a, b), max(a, b)))
        return pairs
    for i, ta in enumerate(targets):
        for tb in targets[i + 1 :]:
            for a in ta:
                for b in tb:
                    if a != b:
                        pairs.add((min(a, b), max(a, b)))
    return pairs


def _body_sections(layers: Layers, bodies: Sequence[manifold3d.Manifold], wanted: set[int]) -> dict[int, list[Any]]:
    out: dict[int, list[Any]] = {}
    for b in sorted(wanted):
        m = bodies[b]
        bb = m.bounding_box()
        inside = [k for k, z in enumerate(layers.zs) if bb[2] < z < bb[5]]
        secs: list[Any] = [None] * len(layers)
        if inside:
            got, _ = stack_sections(m, [float(layers.zs[k]) for k in inside])
            for k, cs in zip(inside, got):
                secs[k] = cs
        out[b] = secs
    return out


def _z_gaps(
    layers: Layers,
    secs: dict[int, list[Any]],
    pairs: set[tuple[int, int]],
    rules: FdmRules,
    model: MeshModel,
) -> list[dict[str, Any]]:
    """Every vertical gap between bodies of a counted pair: layer counts, place, gap in mm and the gap that gives
    z_gap_layers empty layers."""
    depth = max(MAX_GAP_LAYERS, 2 * int(rules.z_gap_layers))
    out: list[dict[str, Any]] = []
    uppers = {b for pair in pairs for b in pair}
    for y in sorted(uppers):
        partners = {a if b == y else b for a, b in pairs if y in (a, b)}
        ys = secs[y]
        for k in range(len(layers)):
            cur = ys[k]
            if cur is None or cur.is_empty():
                continue
            below = ys[k - 1] if k > 0 else None
            down = cur - below if below is not None and not below.is_empty() else cur
            if down.area() <= SPECK_MM2:
                continue
            remaining = down
            for j in range(k - 1, max(-1, k - depth - 2), -1):
                full = layers.sections[j]
                hit = remaining ^ full
                if hit.is_empty() or hit.area() <= SPECK_MM2:
                    continue
                for x in partners:
                    xs = secs.get(x)
                    if xs is None or xs[j] is None:
                        continue
                    part = remaining ^ xs[j]
                    area = float(part.area())
                    if area > SPECK_MM2:
                        cx, cy = anchor(part)
                        out.append(_gap_record(layers, model, x, y, j, k, cx, cy, area, rules))
                remaining = remaining - full
                if remaining.is_empty() or remaining.area() <= SPECK_MM2:
                    break
    return out


def _gap_record(
    layers: Layers,
    model: MeshModel,
    lower: int,
    upper: int,
    j: int,
    k: int,
    cx: float,
    cy: float,
    area: float,
    rules: FdmRules,
) -> dict[str, Any]:
    """One z gap: empty layers k - j - 1 between body `lower` (layer j) and `upper` (layer k) at (cx, cy); the
    vertical gap in mm from a ray, and the gap that leaves z_gap_layers empty mid-planes above the lower top."""
    zj, zk = float(layers.zs[j]), float(layers.zs[k])
    hits = model.ray_hits(np.array([[cx, cy, zj]]), np.array([[0.0, 0.0, 1.0]]), max(1e-6, zk - zj))
    z_top = z_bottom = None
    if len(hits.distance_mm):
        ups = np.sort(zj + hits.distance_mm)
        z_top = float(ups[0])
        z_bottom = float(ups[1]) if len(ups) > 1 else None
    gap_mm = (z_bottom - z_top) if (z_top is not None and z_bottom is not None) else None
    need = None
    if z_top is not None:
        above = [float(z) for z in layers.zs if z > z_top + 1e-9]
        g = int(rules.z_gap_layers)
        if g >= 1 and len(above) >= g:
            need = above[g - 1] - z_top
        elif g >= 1:
            need = g * float(layers.tops[-1] - layers.bottoms[-1]) + 1e-3
    return {
        "lower": lower,
        "upper": upper,
        "layers": k - j - 1,
        "at": (cx, cy, (zj + zk) / 2.0),
        "area": area,
        "gap_mm": gap_mm,
        "need_mm": need,
    }


def _xy_gaps(layers: Layers, secs: dict[int, list[Any]], pairs: set[tuple[int, int]]) -> list[Spot]:
    """Per layer, the boundary distance of the two bodies of each counted pair (bodies within XY_SEARCH_MM)."""
    import shapely
    from shapely.ops import nearest_points

    out: list[Spot] = []
    cache: dict[tuple[int, int], Any] = {}

    def lines(b: int, k: int) -> Any:
        key = (b, k)
        if key not in cache:
            cache[key] = boundary_lines(secs[b][k])
        return cache[key]

    for a, b in sorted(pairs):
        sa, sb = secs.get(a), secs.get(b)
        if sa is None or sb is None:
            continue
        last: tuple[int, int] | None = None
        last_spot: Spot | None = None
        for k in range(len(layers)):
            ca, cb = sa[k], sb[k]
            if ca is None or cb is None or ca.is_empty() or cb.is_empty():
                last = None
                continue
            ka, kb = id(ca), id(cb)
            z = float(layers.zs[k])
            if last == (ka, kb) and last_spot is not None:
                out.append(Spot(last_spot.x, last_spot.y, z, last_spot.size, value=last_spot.value))
                continue
            last = (ka, kb)
            last_spot = None
            ba, bb = ca.bounds(), cb.bounds()
            dx = max(0.0, max(ba[0], bb[0]) - min(ba[2], bb[2]))
            dy = max(0.0, max(ba[1], bb[1]) - min(ba[3], bb[3]))
            if math.hypot(dx, dy) > XY_SEARCH_MM:
                continue
            if (ca ^ cb).area() > SPECK_MM2:
                d = 0.0
                px, py = anchor(ca ^ cb)
            else:
                la, lb = lines(a, k), lines(b, k)
                d = float(shapely.distance(la, lb))
                pa, pb = nearest_points(la, lb)
                px, py = (pa.x + pb.x) / 2.0, (pa.y + pb.y) / 2.0
            last_spot = Spot(px, py, z, d, value=d)
            out.append(last_spot)
    return out


# --- first layer and bed -------------------------------------------------------------------------------------------


def _first_layer_gap(layers: Layers) -> tuple[float | None, list[Spot]]:
    """The smallest boundary distance between pieces of the first layer."""
    if not len(layers):
        return None, []
    pieces = layers.pieces[0]
    if len(pieces) < 2:
        return None, []
    import shapely
    from shapely.ops import nearest_points

    best: float | None = None
    spots: list[Spot] = []
    lines = [boundary_lines(p["cs"]) for p in pieces]
    z = float(layers.zs[0])
    for i in range(len(pieces)):
        for j in range(i + 1, len(pieces)):
            bi, bj = pieces[i]["b"], pieces[j]["b"]
            dx = max(0.0, max(bi[0], bj[0]) - min(bi[2], bj[2]))
            dy = max(0.0, max(bi[1], bj[1]) - min(bi[3], bj[3]))
            if math.hypot(dx, dy) > 5.0:
                continue
            d = float(shapely.distance(lines[i], lines[j]))
            pa, pb = nearest_points(lines[i], lines[j])
            spots.append(Spot((pa.x + pb.x) / 2.0, (pa.y + pb.y) / 2.0, z, d, value=d))
            best = d if best is None else min(best, d)
    return best, spots


# --- the analysis ----------------------------------------------------------------------------------------------------


def analyse_fdm(
    model: MeshModel,
    plan: LayerPlan,
    rules: FdmRules,
    *,
    place: bool = True,
    between: Sequence[set[int]] | None = None,
    tick: Callable[[float, str], None] | None = None,
    capture_overhang: bool = False,
) -> FdmReport:
    """Run every layer check of check.fdm except sparse cores (sparse.py) on a closed mesh."""
    from cad_for_ai.lib.printcheck.sparse import sparse_cores

    rep = FdmReport()
    layers = build_layers(model, plan, place=place, tick=tick)
    rep.metrics["layers"] = len(layers)
    lo, hi = model.bbox()
    bodies = model.body_manifolds()
    names = body_names(model)
    rep.bodies = names
    rep.metrics["bodies"] = len(bodies)
    off = [b for b in bodies if b.bounding_box()[2] > layers.bed_z + OFF_BED_MM]
    rep.metrics["bodies_off_bed"] = len(off)
    rep.spots["off_bed"] = [
        Spot(
            (b.bounding_box()[0] + b.bounding_box()[3]) / 2.0,
            (b.bounding_box()[1] + b.bounding_box()[4]) / 2.0,
            b.bounding_box()[2],
            b.bounding_box()[2] - layers.bed_z,
            value=b.bounding_box()[2] - layers.bed_z,
        )
        for b in off
    ]
    rep.spots["no_layer"] = []
    for b in bodies:
        bb = b.bounding_box()
        if not np.any((layers.zs > bb[2]) & (layers.zs < bb[5])):
            rep.spots["no_layer"].append(
                Spot((bb[0] + bb[3]) / 2.0, (bb[1] + bb[4]) / 2.0, bb[2], bb[5] - bb[2], value=bb[5] - bb[2])
            )
    below = layers.bed_z - float(lo[2])
    rep.spots["below_bed"] = (
        [Spot((lo[0] + hi[0]) / 2.0, (lo[1] + hi[1]) / 2.0, float(lo[2]), below, value=below)]
        if below > OFF_BED_MM
        else []
    )

    verts, _, _ = model.arrays()
    fits, rot, over = bed_fit_report(verts, float(hi[2]) - layers.bed_z, rules.bed_mm)
    rep.metrics["fits_bed"] = fits
    rep.metrics["fits_bed_rotated_deg"] = rot
    rep.spots["bed"] = [] if fits else [Spot((lo[0] + hi[0]) / 2.0, (lo[1] + hi[1]) / 2.0, float(lo[2]), over)]

    steep, steep_spots, news, bound = overhang_layers(
        layers, rules, capture=rep.overhang_sections if capture_overhang else None
    )
    rep.metrics["overhang_mm2"] = float(sum(steep))
    rep.overhang_bound_mm2 = bound
    rep.spots["overhang"] = [s for layer in steep_spots for s in layer]
    if tick is not None:
        tick(0.3, "overhangs")

    min_island = 10.0 * SPECK_MM2
    islands = island_spots(layers, news, float(rules.island_share_ratio), min_island)
    rep.spots["island"] = islands

    thin1, thin1_spots, thin1_pieces = _thin(layers, rules.line_inner_mm / 2.0, tick)
    thin2, thin2_spots, _ = _thin(layers, rules.line_inner_mm, None, also=thin1_pieces)
    rep.metrics["thin_under_1line_mm2"] = thin1
    rep.metrics["thin_under_2lines_mm2"] = thin2
    rep.spots["thin_1line"] = thin1_spots
    rep.spots["thin_2lines"] = thin2_spots
    if tick is not None:
        tick(0.55, "thin regions")

    sparse = sparse_cores(layers, rules, tick=tick)
    rep.metrics["sparse_core_area_mm2"] = sparse.core_max_mm2
    rep.metrics["predicted_fill_min_ratio"] = sparse.fill_min_ratio
    rep.spots["sparse_core"] = sparse.flagged
    rep.spots["neck"] = sparse.necks

    bridges, res = _bridges(layers, news, rules)
    rep.resolution_mm = res
    rep.spots["bridge"] = bridges
    rep.metrics["bridge_max_span_mm"] = max((s.size for s in bridges), default=None)
    if tick is not None:
        tick(0.8, "bridges")

    pairs = _gap_pairs(len(bodies), between) if len(bodies) > 1 else set()
    rep.metrics["z_gap_min_layers"] = None
    rep.metrics["xy_gap_min_mm"] = None
    rep.spots["xy_gap"] = []
    if pairs:
        wanted = {b for pair in pairs for b in pair}
        secs = _body_sections(layers, bodies, wanted)
        rep.gaps = _z_gaps(layers, secs, pairs, rules, model)
        if rep.gaps:
            rep.metrics["z_gap_min_layers"] = min(g["layers"] for g in rep.gaps)
        xy = _xy_gaps(layers, secs, pairs)
        rep.spots["xy_gap"] = xy
        if xy:
            rep.metrics["xy_gap_min_mm"] = min(s.size for s in xy)
    if tick is not None:
        tick(0.95, "gaps")

    rep.metrics["first_layer_contact_mm2"] = float(layers.contact.area()) if not layers.contact.is_empty() else 0.0
    gap, gap_spots = _first_layer_gap(layers)
    rep.metrics["first_layer_gap_min_mm"] = gap
    rep.spots["first_layer_gap"] = gap_spots
    return rep


# --- the T-bar fixture -----------------------------------------------------------------------------------------------


@fixture("t_bar", kernels=("mesh",))
def _t_bar(
    kernel: str,
    stem_mm: float = 1.0,
    bar_mm: float = 40.0,
    depth_mm: float = 10.0,
    height_mm: float = 10.0,
    bar_t_mm: float = 2.0,
) -> tuple[Any, dict[str, float]]:
    """An upright T: a stem (stem_mm x depth_mm, height_mm high, faces stem.*) carrying a bar (bar_mm x depth_mm x
    bar_t_mm, faces bar.*) centred on it. V = s d H + L d t; the bar's first layer rests on the stem with the share
    s / L of its area (2.5 % by default: an island under the 3 % rule), island_mm2 = L d."""
    from cad_for_ai.kernel.mesh import MeshModel

    s, length, d, h, t = (float(v) for v in (stem_mm, bar_mm, depth_mm, height_mm, bar_t_mm))
    if min(s, length, d, h, t) <= 0:
        raise CadError("E_PARAM_RANGE", "t_bar sizes must be > 0", "pass positive sizes", param="stem_mm")
    if s >= length:
        raise CadError(
            "E_PARAM_RANGE", "stem_mm must be < bar_mm", "pass a stem narrower than the bar", param="stem_mm"
        )
    stem = MeshModel.from_manifold(
        manifold3d.Manifold.cube((s, d, h)).translate((-s / 2, -d / 2, 0.0)), feature="stem", roles_by_normal=True
    )
    bar = MeshModel.from_manifold(
        manifold3d.Manifold.cube((length, d, t)).translate((-length / 2, -d / 2, h)),
        feature="bar",
        roles_by_normal=True,
    )
    model = stem.boolean(bar, "union", feature="t_bar", expect_bodies=1)
    exact = {
        "volume_mm3": s * d * h + length * d * t,
        "area_mm2": 2 * (s * d + s * h + d * h) + 2 * (length * d + length * t + d * t) - 2 * s * d,
        "island_mm2": length * d,
        "bodies": 1.0,
    }
    return model, exact
