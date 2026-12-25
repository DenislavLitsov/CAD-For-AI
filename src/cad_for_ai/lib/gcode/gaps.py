"""Bead gaps between parts (section 8.13): the edge-to-edge distance between the beads of different bodies of
the model, per layer, at the widths the extruded volume gives (a slicer's ;WIDTH can claim a gap that the
plastic closes: the bead-widening lesson).

Each bead of a layer (model frame, after registration) belongs to the body whose section at the layer's
mid-height is nearest to its midpoint (inside: distance 0); beads farther than 1 mm from every body are left out.
For every pair of bodies the gap is min over bead pairs of segment distance - (w_a + w_b) / 2 (exact segment
distances; candidates from points sampled every 0.25 mm within reach of each other). A gap <= 0 means the beads
touch or overlap: the parts print fused.

A layer is also compared with the layers under it, found by print height: where the section of one body lies over the
section of another, the empty layers between the two are counted. With none, and beads of the one over beads of the
other, one part is printed on the other: the gap is 0 and the parts print fused, over the area that both sections
share. A slicer leaves a layer empty only when its middle lies in the gap, so a gap in height smaller than one layer
can vanish. Beads of neighbouring layers that do not overlap seen from above are not measured.

Bodies that touch or overlap in the model itself have no gap to lose: mesh files often draw one part as several shells.
They are named as one part and counted on their own (touching_pairs), not as fused.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.errors import register_finding

if TYPE_CHECKING:
    import numpy as np

    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.lib.gcode.beads import Beads

__all__ = ["PairGap", "body_names", "gap_findings", "pair_gaps"]

register_finding(
    "GCODE_FUSED",
    unit="mm",
    doc="beads of two parts touch or overlap: the parts print fused (size: the shortfall to min_gap_mm)",
)
register_finding("GCODE_GAP_NARROW", unit="mm", doc="beads of two parts closer than min_gap_mm (size: the shortfall)")
register_finding(
    "GCODE_BODIES_TOUCH",
    unit="mm",
    doc="two bodies touch or overlap in the model itself, so they print as one part: right for a part drawn as several "
    "shells, wrong for parts that should move",
)

ASSIGN_MM = 1.0
TOUCH_MM = 0.01  # bodies closer than this in the model touch
SPOT_MM2 = 0.01  # sections of two bodies that share less in plan only touch


@dataclass
class PairGap:
    """The smallest bead gap of a pair of bodies over all layers, 0 where one is printed on the other."""

    a: str
    b: str
    min_gap_mm: float | None = None  # None: no beads of the two within reach on one layer
    layer: int | None = None
    z_mm: float = 0.0  # model frame: the layer's mid-height, or its bottom where it lies on the other body
    at: tuple[float, float, float] = (0.0, 0.0, 0.0)
    per_layer: list[tuple[int, float]] = field(default_factory=list)
    empty_layers: int | None = None  # fewest empty layers between them in height (None: not above each other)
    contact_mm2: float = 0.0  # area over which one is printed directly on the other
    largest_mm2: float = 0.0  # the largest of these areas on one layer
    one_part: bool = False  # they touch or overlap in the model

    def closer(self, gap: float, layer: int, at: tuple[float, float, float], area: float = 0.0) -> None:
        """Keep the spot when it is the narrowest so far (of contacts between layers: the largest)."""
        if self.min_gap_mm is None or gap < self.min_gap_mm or (gap == self.min_gap_mm and area > self.largest_mm2):
            self.min_gap_mm, self.layer, self.z_mm, self.at = gap, layer, at[2], at
            self.largest_mm2 = area


@dataclass
class _Printed:
    """One printed layer: its top and bottom (model frame), its beads, and per body the section and its beads."""

    layer: int
    top: float
    low: float
    beads: Beads
    sections: dict[int, Any]  # only of the bodies that have beads here
    rows: dict[int, np.ndarray]
    boxes: np.ndarray  # (n, 4) bounds of the sections


def body_names(bodies: list[MeshModel]) -> list[str]:
    """A name per body: the feature of its first named face ("box_a"), else body<k>; repeats get #<k>."""
    out: list[str] = []
    for k, body in enumerate(bodies):
        names = [n for n in body.names.names() if n]
        base = names[0].split(".", 1)[0].split("~", 1)[0] if names else f"body{k}"
        out.append(base)
    seen: dict[str, int] = {}
    for n in out:
        seen[n] = seen.get(n, 0) + 1
    return [f"{n}#{k}" if seen[n] > 1 else n for k, n in enumerate(out)]


def pair_gaps(beads: Beads, mesh: MeshModel, *, reach_mm: float | None = None) -> tuple[list[PairGap], list[str]]:
    """Per body pair, the smallest bead gap over the layers and the empty layers between them in height (pairs that
    come nowhere within reach of each other are left out); also returns the body names."""
    import numpy as np
    import shapely
    from scipy.spatial import cKDTree

    from cad_for_ai.lib.gcode.beads import closest_point, layer_height, sample_points, segment_distance, to_shapely

    bodies = mesh.decompose()
    names = body_names(bodies)
    if len(bodies) < 2 or len(beads) == 0:
        return [], names
    w_max = float(beads.w.max()) if len(beads) else 0.5
    reach = float(reach_mm) if reach_mm is not None else max(2.0, 4.0 * w_max)
    found: dict[tuple[int, int], PairGap] = {}
    order = np.argsort(beads.layer, kind="stable")
    ids, starts = np.unique(beads.layer[order], return_index=True)
    layers = [(int(k), beads.subset(rows)) for k, rows in zip(ids, np.split(order, starts[1:]))]
    below: list[_Printed] = []
    for k, b in sorted(layers, key=lambda layer: float(np.median(layer[1].z))):
        top, h = float(np.median(b.z)), layer_height(b.h, b.feature)
        z_mid = top - h / 2.0
        mids = shapely.points(b.mid)
        dist = np.full((len(bodies), len(b)), np.inf)
        sections = {}
        for i, body in enumerate(bodies):
            cs = body.manifold.slice(z_mid)
            if cs.is_empty():
                continue
            geom = to_shapely(cs)
            shapely.prepare(geom)
            sections[i] = geom
            dist[i] = shapely.distance(geom, mids)
        owner = np.argmin(dist, axis=0)
        near = dist[owner, np.arange(len(b))] <= ASSIGN_MM
        rows = {i: np.nonzero(near & (owner == i))[0] for i in sorted(set(owner[near].tolist()))}
        for ia, ib in itertools.combinations(rows, 2):
            ra, rb = rows[ia], rows[ib]
            pa, oa, _ = sample_points(b.p0[ra], b.p1[ra], 0.25)
            pb, ob, _ = sample_points(b.p0[rb], b.p1[rb], 0.25)
            tree = cKDTree(pb)
            hits = tree.query_ball_point(pa, reach)
            cand = {(int(ra[oa[p]]), int(rb[ob[q]])) for p, qs in enumerate(hits) for q in qs}
            if not cand:
                continue
            pairs = np.array(sorted(cand), dtype=np.int64)
            i0, i1 = pairs[:, 0], pairs[:, 1]
            d = segment_distance(b.p0[i0], b.p1[i0], b.p0[i1], b.p1[i1]) - (b.w[i0] + b.w[i1]) / 2.0
            least = np.nonzero(d <= d.min() + 1e-4)[0]  # of equal ones the beads side by side, not a corner
            j = int(least[np.argmin(np.hypot(*(b.mid[i0[least]] - b.mid[i1[least]]).T))])
            x, y = closest_point(b.p0[i0[j]], b.p1[i0[j]], b.p0[i1[j]], b.p1[i1[j]])
            rec = found.setdefault((ia, ib), PairGap(names[ia], names[ib]))
            rec.closer(float(d[j]), k, (x, y, z_mid))
            rec.per_layer.append((k, float(d[j])))
        sections = {i: sections[i] for i in rows}
        here = _Printed(k, top, top - h, b, sections, rows, shapely.bounds(list(sections.values())).reshape(-1, 4))
        _look_down(here, below, h, names, found)
        below = [p for p in below if p.top > here.low - reach] + [here]
    for (ia, ib), rec in found.items():
        rec.one_part = _touch(bodies[ia], bodies[ib])
    return [found[key] for key in sorted(found)], names


def _touch(a: MeshModel, b: MeshModel) -> bool:
    """Whether two bodies touch or overlap."""
    (a0, a1), (b0, b1) = a.bbox(), b.bbox()
    apart = any(p > q + TOUCH_MM for p, q in (*zip(a0, b1), *zip(b0, a1)))
    return not apart and a.min_gap(b, TOUCH_MM) < TOUCH_MM


def _look_down(
    here: _Printed, below: list[_Printed], h: float, names: list[str], found: dict[tuple[int, int], PairGap]
) -> None:
    """Compare a layer with the printed layers under it: count the empty layers between bodies that lie over each
    other, and where there are none, find out whether their beads touch."""
    import numpy as np
    import shapely

    for under in reversed(below):
        space = here.low - under.top
        if h <= 0 or space < -0.5 * h:  # the same height, or a layer of another object beside it
            continue
        empty = max(0, round(space / h))
        up, low = here.boxes[:, None], under.boxes[None]
        over = np.all((up[..., :2] <= low[..., 2:]) & (low[..., :2] <= up[..., 2:]), axis=-1)
        uppers, lowers = list(here.rows), list(under.rows)
        for u, v in zip(*np.nonzero(over)):
            ia, ib = uppers[u], lowers[v]
            key = (min(ia, ib), max(ia, ib))
            known = found[key].empty_layers if key in found else None
            if ia == ib or (known is not None and (known < empty or known == empty > 0)):
                continue
            if not shapely.intersects(here.sections[ia], under.sections[ib]):
                continue
            shared = shapely.intersection(here.sections[ia], under.sections[ib])
            if shared.area < SPOT_MM2:
                continue
            spot = _contact(here, ia, under, ib, shared) if empty == 0 else None
            if empty == 0 and spot is None:
                continue
            rec = found.setdefault(key, PairGap(names[key[0]], names[key[1]]))
            rec.empty_layers = empty if known is None else min(known, empty)
            if spot is not None:
                rec.contact_mm2 += float(shared.area)
                rec.closer(0.0, here.layer, (spot[0], spot[1], here.low), float(shared.area))


def _contact(here: _Printed, ia: int, under: _Printed, ib: int, shared: Any) -> tuple[float, float] | None:
    """Where a bead of body ia lies over a bead of body ib (seen from above) around the shared part of their sections,
    nearest to its middle; None when no bead does."""
    import numpy as np
    import shapely
    from scipy.spatial import cKDTree

    from cad_for_ai.lib.gcode.beads import point_segment_distance, sample_points

    up, low = here.beads.subset(here.rows[ia]), under.beads.subset(under.rows[ib])
    pts, owner, _ = sample_points(up.p0, up.p1, 0.25)
    near = shapely.distance(shared, shapely.points(pts)) <= up.w[owner] / 2.0
    pts, owner = pts[near], owner[near]
    if not len(pts):
        return None
    first = np.argsort(np.hypot(*(pts - np.array(shared.centroid.coords[0])).T), kind="stable")
    pts, half = pts[first], up.w[owner[first]] / 2.0
    lower, bead_of, _ = sample_points(low.p0, low.p1, 0.25)
    _, nearest = cKDTree(lower).query(pts, k=min(4, len(lower)))
    on = np.zeros(len(pts), dtype=bool)
    for col in np.asarray(nearest).reshape(len(pts), -1).T:
        bead = bead_of[col]
        on |= point_segment_distance(pts, low.p0[bead], low.p1[bead]) < half + low.w[bead] / 2.0 - 1e-3
    if not on.any():
        return None
    x, y = pts[int(np.argmax(on))]
    return float(x), float(y)


def gap_findings(
    found: list[PairGap], min_gap: float, tol: float = 0.001
) -> tuple[dict[str, Any], list[Any], list[Any]]:
    """Data, the min-gap check and findings of pair gaps (also gcode.twin). A narrow gap inside the check's
    tolerance band is a warn finding (4.6 near), beyond it fail; fused beads (gap <= 0) always fail. Bodies that
    touch in the model have no gap: a warn finding."""
    from cad_for_ai.core.render import shortened
    from cad_for_ai.core.result import Check, Finding
    from cad_for_ai.kernel import guards

    rows = [[g.a, g.b, *([None] * 3 if g.one_part else [g.min_gap_mm, g.layer, g.empty_layers])] for g in found]
    parts = [g for g in found if not g.one_part]
    measured = [g for g in parts if g.min_gap_mm is not None]
    worst = min(measured, key=lambda g: g.min_gap_mm, default=None)
    data: dict[str, Any] = {
        "min_bead_gap_mm": worst.min_gap_mm if worst else None,
        "at_layer": worst.layer if worst else None,
        "pairs": {"cols": ["a", "b", "min_gap_mm", "layer", "empty_layers"], "rows": rows},
        "fused_pairs": sum(1 for g in measured if g.min_gap_mm <= 0.0),
        "touching_pairs": len(found) - len(parts),
    }
    checks = []
    if parts and worst is None:  # parts above each other only, with empty layers between them
        checks.append(Check("gcode.fused_pairs", 0, 0, "<=", tol=0.0, why="parts printed on each other"))
    if worst is not None:
        checks.append(
            Check(
                "gcode.min_bead_gap_mm",
                worst.min_gap_mm,
                min_gap,
                ">=",
                unit="mm",
                at=worst.at,
                ref=f"{worst.a}^{worst.b}",
                tol=tol,
                why="beads of two parts",
            )
        )
    findings = [
        Finding(
            "GCODE_BODIES_TOUCH",
            "warn",
            at=g.at,
            z_mm=(g.z_mm, g.z_mm),
            hint=shortened(
                f"{g.a} and {g.b} touch in the model and print as one part: unite them, or leave a gap", 100
            ),
            fix={"op": "mesh.bodies", "with": {"action": "split"}},  # then mesh.boolean unites the pieces
        )
        for g in found
        if g.one_part
    ]
    for g in measured:
        sev = "fail"
        if g.min_gap_mm == 0.0 and g.contact_mm2 > 0:
            code = "GCODE_FUSED"
            hint = f"{g.a} and {g.b} lie on each other over {g.contact_mm2:.3g} mm2: leave an empty layer between them"
        elif g.min_gap_mm <= 0.0:
            code, hint = "GCODE_FUSED", f"{g.a} and {g.b} print fused: widen the gap or lower the flow"
        elif g.min_gap_mm < min_gap:
            code, hint = "GCODE_GAP_NARROW", f"{g.a} and {g.b} beads {g.min_gap_mm:.2f} mm apart: widen the gap"
            status, _ = guards.status(g.min_gap_mm, min_gap, ">=", tol)
            sev = "fail" if status == "fail" else "warn"
        else:
            continue
        findings.append(
            Finding(
                code,
                sev,
                at=g.at,
                size=min_gap - g.min_gap_mm,
                value=g.min_gap_mm,
                limit=min_gap,
                unit="mm",
                z_mm=(g.z_mm, g.z_mm),
                hint=shortened(hint, 100),
            )
        )
    return data, checks, findings
