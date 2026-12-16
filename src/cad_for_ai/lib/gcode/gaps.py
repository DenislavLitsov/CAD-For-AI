"""Bead gaps between parts (section 8.13): the edge-to-edge distance between the beads of different bodies of
the model, per layer, at the widths the extruded volume gives (a slicer's ;WIDTH can claim a gap that the
plastic closes: the bead-widening lesson).

Each bead of a layer (model frame, after registration) belongs to the body whose section at the layer's
mid-height is nearest to its midpoint (inside: distance 0); beads farther than 1 mm from every body are left out.
For every pair of bodies the gap is min over bead pairs of segment distance - (w_a + w_b) / 2 (exact segment
distances; candidates from points sampled every 0.25 mm within reach of each other). A gap <= 0 means the beads
touch or overlap: the parts print fused.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.errors import register_finding

if TYPE_CHECKING:
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.lib.gcode.beads import Beads

__all__ = ["PairGap", "body_names", "gap_findings", "pair_gaps"]

register_finding("GCODE_FUSED", unit="mm", doc="beads of two parts touch or overlap: the parts print fused")
register_finding("GCODE_GAP_NARROW", unit="mm", doc="beads of two parts closer than min_gap_mm")

ASSIGN_MM = 1.0


@dataclass
class PairGap:
    """The smallest bead gap of a pair of bodies over all layers."""

    a: str
    b: str
    min_gap_mm: float
    layer: int
    z_mm: float  # model frame, the layer's mid-height
    at: tuple[float, float, float]
    per_layer: list[tuple[int, float]] = field(default_factory=list)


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
    """Per body pair, the smallest bead gap over the layers (pairs with no beads within reach are left out);
    also returns the body names."""
    import numpy as np
    import shapely
    from scipy.spatial import cKDTree

    from cad_for_ai.lib.gcode.beads import sample_points, segment_distance, to_shapely

    bodies = mesh.decompose()
    names = body_names(bodies)
    if len(bodies) < 2 or len(beads) == 0:
        return [], names
    w_max = float(beads.w.max()) if len(beads) else 0.5
    reach = float(reach_mm) if reach_mm is not None else max(2.0, 4.0 * w_max)
    found: dict[tuple[int, int], PairGap] = {}
    order = np.argsort(beads.layer, kind="stable")
    sorted_layers = beads.layer[order]
    for k in np.unique(beads.layer):
        lo, hi = np.searchsorted(sorted_layers, [k, k + 1])
        b = beads.subset(order[lo:hi])
        z_mid = float(np.median(b.z)) - (float(np.median(b.h)) if np.any(b.h > 0) else 0.0) / 2.0
        mids = shapely.points(b.mid)
        dist = np.full((len(bodies), len(b)), np.inf)
        for i, body in enumerate(bodies):
            cs = body.manifold.slice(z_mid)
            if cs.is_empty():
                continue
            geom = to_shapely(cs)
            shapely.prepare(geom)
            dist[i] = shapely.distance(geom, mids)
        owner = np.argmin(dist, axis=0)
        near = dist[owner, np.arange(len(b))] <= ASSIGN_MM
        present = sorted(set(owner[near].tolist()))
        for ia_i, ia in enumerate(present):
            ra = np.nonzero(near & (owner == ia))[0]
            pa, oa, _ = sample_points(b.p0[ra], b.p1[ra], 0.25)
            for ib in present[ia_i + 1 :]:
                rb = np.nonzero(near & (owner == ib))[0]
                pb, ob, _ = sample_points(b.p0[rb], b.p1[rb], 0.25)
                tree = cKDTree(pb)
                hits = tree.query_ball_point(pa, reach)
                cand = {(int(ra[oa[p]]), int(rb[ob[q]])) for p, qs in enumerate(hits) for q in qs}
                if not cand:
                    continue
                pairs = np.array(sorted(cand), dtype=np.int64)
                i0, i1 = pairs[:, 0], pairs[:, 1]
                d = segment_distance(b.p0[i0], b.p1[i0], b.p0[i1], b.p1[i1]) - (b.w[i0] + b.w[i1]) / 2.0
                j = int(np.argmin(d))
                gap = float(d[j])
                at_xy = (b.mid[i0[j]] + b.mid[i1[j]]) / 2.0
                key = (ia, ib)
                rec = found.get(key)
                if rec is None:
                    rec = PairGap(names[ia], names[ib], gap, int(k), z_mid, (float(at_xy[0]), float(at_xy[1]), z_mid))
                    found[key] = rec
                elif gap < rec.min_gap_mm:
                    rec.min_gap_mm, rec.layer, rec.z_mm = gap, int(k), z_mid
                    rec.at = (float(at_xy[0]), float(at_xy[1]), z_mid)
                rec.per_layer.append((int(k), gap))
    return [found[key] for key in sorted(found)], names


def gap_findings(
    found: list[PairGap], min_gap: float, tol: float = 0.001
) -> tuple[dict[str, Any], list[Any], list[Any]]:
    """Data, the min-gap check and findings of pair gaps (also gcode.twin). A narrow gap inside the check's
    tolerance band is a warn finding (4.6 near), beyond it fail; fused beads (gap <= 0) always fail."""
    from cad_for_ai.core.result import Check, Finding
    from cad_for_ai.kernel import guards

    rows = [[g.a, g.b, g.min_gap_mm, g.layer] for g in found]
    worst = min(found, key=lambda g: g.min_gap_mm) if found else None
    data: dict[str, Any] = {
        "min_bead_gap_mm": worst.min_gap_mm if worst else None,
        "at_layer": worst.layer if worst else None,
        "pairs": {"cols": ["a", "b", "min_gap_mm", "layer"], "rows": rows},
        "fused_pairs": sum(1 for g in found if g.min_gap_mm <= 0.0),
    }
    checks = []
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
    findings = []
    for g in found:
        sev = "fail"
        if g.min_gap_mm <= 0.0:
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
                size=g.min_gap_mm,
                value=g.min_gap_mm,
                limit=min_gap,
                unit="mm",
                z_mm=(g.z_mm, g.z_mm),
                hint=hint[:100],
            )
        )
    return data, checks, findings
