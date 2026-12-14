"""Ranking print orientations (section 8.6, print.orient) on exact layer sections.

Candidates: the six axis-aligned orientations (each of -z, +z, -x, +x, -y, +y turned down onto the bed) and the
largest planar faces of other directions turned down (triangles grouped by outward normal, the directions with the
largest total area and at least 1 % of the surface, at most FACE_CANDIDATES); `faces` scores only the largest
planar face directions (up to six).
Orientations that put the same direction down are scored once.

Each orientation is turned (rotation R), laid on the bed (lowest point at z = 0) and sliced at the printer's
LayerPlan mid-layer heights with Manifold.slice (exact sections, never a dropped layer). Per layer k with section
S_k at height z_k and the layer below S_(k-1) (the first layer is compared with the bed contact, the section just
above the bed):
- steep area: the new area S_k - S_(k-1) that reaches beyond S_(k-1) offset by dz tan(overhang_deg) (round joins),
  counted in full where it is steep (the excess grown back by the allowance); a 45 deg chamfer moves exactly dz per
  layer and raises nothing; overhang_mm2 is the sum over layers (the projected area of surfaces steeper than the
  printer's overhang_deg);
- support_est_mm3: every steep region looks straight down through the layers below; each part of it that meets
  material at layer j adds its area x (bottom of layer k - top of layer j), the rest adds area x (bottom of layer k)
  down to the bed;
- islands: pieces of S_k (k >= 1) with less than island_share_ratio (3 %) of their area over S_(k-1);
- bed_contact_mm2: the area of the section just above the bed (BED_CONTACT_MM).
Rank: least support_est_mm3, then overhang_mm2, islands, height_mm, then the largest bed contact (ties keep the
candidate order). rotation_deg is model.transform's rotate_deg (extrinsic x, y, z; R = Rz Ry Rx).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import manifold3d
import numpy as np

from cad_for_ai.lib.prep.place import clean_matrix, euler_xyz, rotation_to

__all__ = [
    "BED_CONTACT_MM",
    "ISLAND_SHARE",
    "OrientRow",
    "candidates",
    "rank",
    "score",
]

BED_CONTACT_MM = 1e-3  # height of the bed-contact section above the lowest point
ISLAND_SHARE = 0.03  # a piece with less of its area over the layer below starts in mid-air
ALLOW_TOL_MM = 1e-4  # float slack of the overhang allowance (a 45 deg face moves exactly dz per layer)
SPECK_MM2 = 1e-4  # steep pieces below this area are float noise
FACE_CANDIDATES = 4  # largest planar face directions added in "auto"
FACE_MIN_SHARE = 0.01  # a planar direction holding less of the surface area is not a face
AXES: tuple[tuple[str, tuple[float, float, float]], ...] = (
    ("-z", (0.0, 0.0, -1.0)),
    ("+z", (0.0, 0.0, 1.0)),
    ("-x", (-1.0, 0.0, 0.0)),
    ("+x", (1.0, 0.0, 0.0)),
    ("-y", (0.0, -1.0, 0.0)),
    ("+y", (0.0, 1.0, 0.0)),
)


@dataclass(frozen=True)
class OrientRow:
    """One scored orientation."""

    down: str  # which direction of the model faces the bed: "-z" ... or "face" (a planar face direction)
    rotation: np.ndarray  # 3 x 3
    rotation_deg: tuple[float, float, float]
    overhang_mm2: float
    support_est_mm3: float
    height_mm: float
    bed_contact_mm2: float
    islands: int

    def key(self) -> tuple[float, ...]:
        """The ranking key (module docstring); values are rounded so float noise does not reorder ties."""
        return (
            round(self.support_est_mm3, 6),
            round(self.overhang_mm2, 6),
            float(self.islands),
            round(self.height_mm, 6),
            -round(self.bed_contact_mm2, 6),
        )


def _round_join(delta: float) -> int:
    """Segments per turn of a round offset join whose sagitta stays below 1e-4 mm."""
    r = abs(float(delta))
    if r <= 1e-4:
        return 16
    n = math.ceil(math.pi / math.acos(max(-1.0, 1.0 - 1e-4 / r)))
    return int(min(2048, max(32, n)))


def _offset(cs: manifold3d.CrossSection, delta: float) -> manifold3d.CrossSection:
    if cs.is_empty() or delta == 0:
        return cs
    return cs.offset(float(delta), manifold3d.JoinType.Round, 2.0, _round_join(delta))


def _area(cs: manifold3d.CrossSection) -> float:
    return 0.0 if cs.is_empty() else float(cs.area())


def candidates(
    verts: np.ndarray, tris: np.ndarray, mode: str = "auto", faces: int = FACE_CANDIDATES
) -> list[tuple[str, np.ndarray]]:
    """(down label, 3 x 3 rotation) per candidate orientation (module docstring), duplicates removed."""
    v = np.asarray(verts, dtype=np.float64)
    t = np.asarray(tris, dtype=np.int64)
    out: list[tuple[str, np.ndarray]] = []
    seen: list[np.ndarray] = []

    def add(label: str, direction: Sequence[float]) -> None:
        d = np.asarray(direction, dtype=np.float64)
        d = d / np.linalg.norm(d)
        if any(float(d @ s) > 1.0 - 1e-9 for s in seen):
            return
        seen.append(d)
        out.append((label, clean_matrix(rotation_to(d, (0.0, 0.0, -1.0)))))

    if mode == "auto":
        for label, d in AXES:
            add(label, d)
        extra = [d for d in _face_directions(v, t, len(t)) if not any(float(d @ s) > 1.0 - 1e-9 for s in seen)]
        for d in extra[:faces]:
            add("face", d)
        return out
    for d in _face_directions(v, t, max(faces, 6)):
        add("face", d)
    return out


def _face_directions(v: np.ndarray, t: np.ndarray, count: int, min_share: float = FACE_MIN_SHARE) -> list[np.ndarray]:
    """Outward normal directions of the largest planar areas, largest first: triangles are grouped by their normals
    rounded to 1e-6, and each group's direction is the area-weighted mean of its unrounded normals (so a face turned
    down lies flat to float precision); directions holding less than min_share of the surface are not faces (a
    sphere has none)."""
    if len(t) == 0 or count <= 0:
        return []
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    cross = np.cross(b - a, c - a)
    norm = np.linalg.norm(cross, axis=1)
    keep = norm > 1e-12
    if not keep.any():
        return []
    n = cross[keep] / norm[keep, None]
    area = 0.5 * norm[keep]
    key = np.round(n, 6) + 0.0
    uniq, inverse = np.unique(key, axis=0, return_inverse=True)
    groups = inverse.reshape(-1)
    sums = np.bincount(groups, weights=area, minlength=len(uniq))
    mean = np.stack([np.bincount(groups, weights=area * n[:, k], minlength=len(uniq)) for k in range(3)], axis=1)
    total = float(area.sum())
    order = sorted(range(len(uniq)), key=lambda i: (-round(float(sums[i]), 6), tuple(uniq[i])))
    out = [mean[i] / np.linalg.norm(mean[i]) for i in order if sums[i] >= min_share * total]
    return out[:count]


def score(
    manifold: manifold3d.Manifold,
    rotation: np.ndarray,
    tops: Callable[[float], np.ndarray],
    overhang_deg: float,
    *,
    down: str = "",
    island_share: float = ISLAND_SHARE,
    check: Callable[[], None] | None = None,
) -> OrientRow:
    """Score one orientation; `tops(height)` gives the layer tops (LayerPlan.tops) of a model `height` mm tall."""
    r = np.asarray(rotation, dtype=np.float64)
    m4 = np.zeros((3, 4))
    m4[:, :3] = r
    turned = manifold.transform(m4)
    lo = turned.bounding_box()[2]
    turned = turned.translate((0.0, 0.0, -lo))
    height = float(turned.bounding_box()[5])
    layer_tops = np.asarray(tops(height), dtype=np.float64)
    bottoms = np.concatenate([[0.0], layer_tops[:-1]])
    mids = (bottoms + np.minimum(layer_tops, height)) / 2.0
    sections = [turned.slice(float(z)) for z in mids]
    contact = turned.slice(min(BED_CONTACT_MM, height / 2.0))
    deg = float(overhang_deg)
    tan_limit = math.tan(math.radians(deg)) if deg < 89.999 else math.inf
    overhang = 0.0
    support = 0.0
    islands = 0
    for k, cur in enumerate(sections):
        if check is not None and k % 32 == 0:
            check()
        if cur.is_empty():
            continue
        prev = contact if k == 0 else sections[k - 1]
        dz = float(mids[k] - (min(BED_CONTACT_MM, height / 2.0) if k == 0 else mids[k - 1]))
        steep = _steep(prev, cur, dz, tan_limit)
        area = _area(steep)
        if area > SPECK_MM2:
            overhang += area
            support += _support(steep, k, sections, layer_tops, bottoms)
        if k >= 1:
            islands += _islands(cur, prev, island_share)
    return OrientRow(
        down=down,
        rotation=clean_matrix(r),
        rotation_deg=euler_xyz(r),
        overhang_mm2=overhang,
        support_est_mm3=support,
        height_mm=height,
        bed_contact_mm2=_area(contact),
        islands=islands,
    )


def _steep(
    prev: manifold3d.CrossSection, cur: manifold3d.CrossSection, dz: float, tan_limit: float
) -> manifold3d.CrossSection:
    """The steep part of the new area of `cur` over `prev` (module docstring)."""
    empty = manifold3d.CrossSection()
    new = cur - prev if not prev.is_empty() else cur
    if new.is_empty() or new.area() <= SPECK_MM2:
        return empty
    if not math.isfinite(tan_limit):
        return empty
    allow = dz * tan_limit + ALLOW_TOL_MM
    excess = cur - _offset(prev, allow) if not prev.is_empty() else cur
    pieces = [p for p in excess.decompose() if p.area() > SPECK_MM2 * 0.1]
    if not pieces or sum(p.area() for p in pieces) <= SPECK_MM2:
        return empty
    grown = _offset(manifold3d.CrossSection.batch_boolean(pieces, manifold3d.OpType.Add), allow + ALLOW_TOL_MM)
    return new ^ grown


def _support(
    region: manifold3d.CrossSection,
    k: int,
    sections: Sequence[manifold3d.CrossSection],
    layer_tops: np.ndarray,
    bottoms: np.ndarray,
) -> float:
    """Volume of the support columns under a steep region of layer k (module docstring)."""
    base = float(bottoms[k])
    remaining = region
    volume = 0.0
    rb = remaining.bounds()
    for j in range(k - 1, -1, -1):
        s = sections[j]
        if s.is_empty():
            continue
        sb = s.bounds()
        if sb[0] > rb[2] or sb[2] < rb[0] or sb[1] > rb[3] or sb[3] < rb[1]:
            continue
        hit = remaining ^ s
        a = _area(hit)
        if a <= SPECK_MM2 * 0.1:
            continue
        volume += a * max(0.0, base - float(layer_tops[j]))
        remaining = remaining - s
        if remaining.is_empty() or remaining.area() <= SPECK_MM2 * 0.1:
            return volume
        rb = remaining.bounds()
    return volume + _area(remaining) * base


def _islands(cur: manifold3d.CrossSection, prev: manifold3d.CrossSection, share: float) -> int:
    """Pieces of `cur` with less than `share` of their area over `prev`."""
    count = 0
    for piece in cur.decompose():
        a = _area(piece)
        if a <= SPECK_MM2:
            continue
        over = 0.0 if prev.is_empty() else _area(piece ^ prev)
        if over < share * a:
            count += 1
    return count


def rank(rows: Sequence[OrientRow]) -> list[OrientRow]:
    """Rows best first (module docstring); a stable sort keeps the candidate order on ties."""
    return sorted(rows, key=lambda r: r.key())
