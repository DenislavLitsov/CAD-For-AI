"""Seams per named face (section 8.13): where outer-wall loops start, mapped to the model's faces.

A seam is the start of a continuous extrusion path (run) that prints outer wall, at the bead's mid-height. An
outer wall follows the model's section outline at its layer, so in the model frame (after registration) a seam
belongs to the faces whose section outline at the seam's height passes within near_mm of it, measured in the layer
plane (wall_faces_near: exact distances to the triangles' intersection segments; a seam at a corner counts on both
wall faces it touches). Faces that never cross a layer plane (top and bottom faces) carry no seams. Faces without a
name are reported as face:<id>. Only the targets of no_seam intents are faces to keep clean.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import register_finding

if TYPE_CHECKING:
    from cad_for_ai.kernel.mesh import MeshModel

__all__ = [
    "SeamReport",
    "face_name",
    "faces_near",
    "point_triangle_distance",
    "seam_report",
    "section_segments",
    "wall_faces_near",
]

register_finding("GCODE_SEAM_ON_FACE", unit="count", doc="layer seams on a face of a no_seam intent")
register_finding("GCODE_SEAM_MOVED", unit="count", doc="seams that moved more than 1 mm from the last slice")


def point_triangle_distance(p: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Exact distance from points p to triangles abc (row by row, (n, 3) each), by the closest-point regions of
    the triangle (vertex, edge or face)."""
    ab, ac, ap = b - a, c - a, p - a
    d1 = (ab * ap).sum(1)
    d2 = (ac * ap).sum(1)
    bp = p - b
    d3 = (ab * bp).sum(1)
    d4 = (ac * bp).sum(1)
    cp = p - c
    d5 = (ab * cp).sum(1)
    d6 = (ac * cp).sum(1)
    va = d3 * d6 - d5 * d4
    vb = d5 * d2 - d1 * d6
    vc = d1 * d4 - d3 * d2
    q = np.empty_like(p)
    done = np.zeros(len(p), dtype=bool)

    def put(mask: np.ndarray, val: np.ndarray) -> None:
        m = mask & ~done
        q[m] = val[m]
        done[m] = True

    put((d1 <= 0) & (d2 <= 0), a)
    put((d3 >= 0) & (d4 <= d3), b)
    with np.errstate(divide="ignore", invalid="ignore"):
        v_ab = d1 / (d1 - d3)
        put((vc <= 0) & (d1 >= 0) & (d3 <= 0), a + v_ab[:, None] * ab)
        put((d6 >= 0) & (d5 <= d6), c)
        w_ac = d2 / (d2 - d6)
        put((vb <= 0) & (d2 >= 0) & (d6 <= 0), a + w_ac[:, None] * ac)
        w_bc = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        put((va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0), b + w_bc[:, None] * (c - b))
        den = va + vb + vc
        den = np.where(np.abs(den) > 1e-30, den, 1.0)
        v = vb / den
        w = vc / den
        put(np.ones(len(p), dtype=bool), a + v[:, None] * ab + w[:, None] * ac)
    return np.linalg.norm(p - q, axis=1)


def faces_near(points: np.ndarray, mesh: MeshModel, near_mm: float) -> list[list[int]]:
    """For every point (model frame), the face labels within near_mm of it in 3D (exact triangle distances),
    nearest first (any face: bridges name the underside they hang over)."""
    from scipy.spatial import cKDTree

    verts, tris, labels = mesh.arrays()
    verts = np.asarray(verts, dtype=np.float64)
    tris = np.asarray(tris, dtype=np.int64)
    labels = np.asarray(labels).astype(np.int64)
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    if len(pts) == 0 or len(tris) == 0:
        return [[] for _ in range(len(pts))]
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    centre = (a + b + c) / 3.0
    radius = np.max(np.stack([np.linalg.norm(v - centre, axis=1) for v in (a, b, c)]), axis=0)
    tree = cKDTree(centre)
    out: list[list[int]] = []
    r_max = float(radius.max())
    cand_lists = tree.query_ball_point(pts, near_mm + r_max)
    for i, cand in enumerate(cand_lists):
        if not cand:
            out.append([])
            continue
        idx = np.asarray(cand, dtype=np.int64)
        idx = idx[np.linalg.norm(centre[idx] - pts[i], axis=1) <= near_mm + radius[idx] + 1e-9]
        if len(idx) == 0:
            out.append([])
            continue
        d = point_triangle_distance(np.repeat(pts[i : i + 1], len(idx), axis=0), a[idx], b[idx], c[idx])
        best: dict[int, float] = {}
        for lab, dist in zip(labels[idx].tolist(), d.tolist()):
            if dist <= near_mm and dist < best.get(lab, np.inf):
                best[lab] = dist
        out.append([lab for lab, _ in sorted(best.items(), key=lambda kv: kv[1])])
    return out


def section_segments(
    verts: np.ndarray, tris: np.ndarray, labels: np.ndarray, z: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The mesh's section outline at height z as segments (a (k, 2), b (k, 2), face label (k,)): one segment per
    triangle crossing the plane (a vertex on the plane counts as above it, so a face lying in the plane crosses
    nothing and an edge on the plane is found once)."""
    tz = verts[:, 2][tris]
    cross = (tz.min(axis=1) < z) & (tz.max(axis=1) >= z)
    t = tris[cross]
    if len(t) == 0:
        return np.zeros((0, 2)), np.zeros((0, 2)), np.zeros(0, dtype=np.int64)
    d = verts[:, 2][t] - z
    up = d >= 0
    ends: list[np.ndarray] = []
    found: list[np.ndarray] = []
    for i, j in ((0, 1), (1, 2), (2, 0)):
        hit = up[:, i] != up[:, j]
        di, dj = d[:, i], d[:, j]
        den = np.where(hit, di - dj, 1.0)
        s = np.where(hit, di / den, 0.0)
        vi, vj = verts[t[:, i], :2], verts[t[:, j], :2]
        ends.append(vi + s[:, None] * (vj - vi))
        found.append(hit)
    hits = np.stack(found, axis=1)  # (k, 3): exactly two edges of a crossing triangle change side
    pts = np.stack(ends, axis=1)  # (k, 3, 2)
    order = np.argsort(~hits, axis=1, kind="stable")  # crossing edges first
    rows = np.arange(len(t))
    first = pts[rows, order[:, 0]]
    second = pts[rows, order[:, 1]]
    return first, second, np.asarray(labels)[cross].astype(np.int64)


def wall_faces_near(points: np.ndarray, mesh: MeshModel, near_mm: float) -> list[list[int]]:
    """For every point (model frame), the labels of the faces whose section outline at the point's height lies
    within near_mm of it in the layer plane (exact point-segment distances), nearest first."""
    from cad_for_ai.lib.gcode.beads import point_segment_distance

    verts, tris, labels = mesh.arrays()
    verts = np.asarray(verts, dtype=np.float64)
    tris = np.asarray(tris, dtype=np.int64)
    labels = np.asarray(labels).astype(np.int64)
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    out: list[list[int]] = [[] for _ in range(len(pts))]
    if len(pts) == 0 or len(tris) == 0:
        return out
    keys = np.round(pts[:, 2], 6)
    for z in np.unique(keys):
        idx = np.nonzero(keys == z)[0]
        a, b, lab = section_segments(verts, tris, labels, float(z))
        if len(a) == 0:
            continue
        for i in idx:
            p = np.repeat(pts[i : i + 1, :2], len(a), axis=0)
            d = point_segment_distance(p, a, b)
            near = d <= near_mm
            best: dict[int, float] = {}
            for la, dist in zip(lab[near].tolist(), d[near].tolist()):
                if dist < best.get(la, np.inf):
                    best[la] = dist
            out[i] = [la for la, _ in sorted(best.items(), key=lambda kv: kv[1])]
    return out


def face_name(mesh: MeshModel, label: int) -> str:
    """The name of a face label, or face:<id> when it has none."""
    try:
        name = mesh.names.name(int(label))
    except Exception:  # noqa: BLE001 - an unknown id has no name
        name = None
    return str(name) if name else f"face:{int(label)}"


@dataclass
class SeamReport:
    """Seams of a toolpath on a model: counts per face, seams on no_seam faces, findings and the no_seam check."""

    total: int
    rows: list[list[Any]]  # [ref, count], most first
    on_tagged: int
    tagged_names: list[str]
    no_seam: bool  # the model has no_seam intents
    findings: list[Any]
    unmapped: int
    lost: list[str]  # no_seam intents (id: target) whose targets select no face
    walls: bool  # the toolpath has outer walls (seams can be found)


def seam_report(ctx: Any, tp: Any, mesh: MeshModel, reg: Any, near_mm: float) -> SeamReport:
    """Map the toolpath's seams (registered into the model frame) to wall faces and count those on the faces of
    the model's no_seam intents (an unresolved target warns W_INTENT_LOST)."""
    from cad_for_ai.core.result import Finding
    from cad_for_ai.kernel.toolpath import FEATURES
    from cad_for_ai.lib.gcode.compare import seam_points

    pts, _layers, _rows = seam_points(tp)
    model_pts = reg.points(pts) if len(pts) else pts
    near = wall_faces_near(model_pts, mesh, float(near_mm))
    counts: dict[int, int] = {}
    first_at: dict[int, tuple[float, float, float]] = {}
    for i, labs in enumerate(near):
        for lab in labs:
            counts[lab] = counts.get(lab, 0) + 1
            first_at.setdefault(lab, (float(model_pts[i, 0]), float(model_pts[i, 1]), float(model_pts[i, 2])))
    unmapped = sum(1 for labs in near if not labs)
    rows = [[face_name(mesh, lab), n] for lab, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    tagged, no_seam, lost = _no_seam_labels(ctx, mesh)
    on_tagged = sum(1 for labs in near if any(lab in tagged for lab in labs))
    findings = []
    for lab in sorted(tagged):
        n = counts.get(lab, 0)
        if n:
            findings.append(
                Finding(
                    "GCODE_SEAM_ON_FACE",
                    "warn",
                    at=first_at.get(lab),
                    count=n,
                    size=float(n),
                    unit="count",
                    ref=face_name(mesh, lab),
                    hint="move the seam (seam position, or paint a seam blocker) off this face",
                )
            )
    walls = bool((np.asarray(tp.cols["feature"]) == FEATURES.index("outer_wall")).any())
    return SeamReport(
        total=len(pts),
        rows=rows,
        on_tagged=on_tagged,
        tagged_names=[face_name(mesh, lab) for lab in sorted(tagged)],
        no_seam=no_seam,
        findings=findings,
        unmapped=unmapped,
        lost=lost,
        walls=walls,
    )


def seam_check(rep: SeamReport) -> Any:
    """The check gcode.seams_on_tagged_faces <= 0 (sev warn) of a model with no_seam intents; unverifiable (value
    None, status warn) without outer walls or with a lost target; None without no_seam intents."""
    from cad_for_ai.core.result import Check

    if not rep.no_seam:
        return None
    if not rep.walls:
        return Check(
            "gcode.seams_on_tagged_faces", None, 0, "<=", sev="warn", tol=0.0, why="no outer walls: seams unknown"
        )
    if rep.lost:
        why = "no_seam target not found: " + ", ".join(rep.lost[:2])
        return Check("gcode.seams_on_tagged_faces", None, 0, "<=", sev="warn", tol=0.0, why=why[:100])
    return Check("gcode.seams_on_tagged_faces", rep.on_tagged, 0, "<=", sev="warn", tol=0.0, why="no_seam")


def _no_seam_labels(ctx: Any, mesh: MeshModel) -> tuple[set[int], bool, list[str]]:
    """Face labels of the no_seam intents' targets; whether any no_seam intent exists; the targets that select no
    face ("<intent id>: <target>", warned W_INTENT_LOST)."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.refs import brief_selector

    labels: set[int] = set()
    lost: list[str] = []
    no_seam = [it for it in getattr(mesh, "intents", ()) if it.kind == "no_seam"]
    for it in no_seam:
        for target in ctx.targets(it, mesh):
            try:
                sel = ctx.entities(target, mesh)
            except (CadError, NotImplementedError):
                sel = None
            ids = [int(i) for i in getattr(sel, "ids", ())] if getattr(sel, "kind", None) == "face" else []
            if ids:
                labels.update(ids)
            else:
                lost.append(f"{it.id}: {brief_selector(target)}")
    if lost:
        ctx.warn("W_INTENT_LOST", "no_seam targets select no face: " + ", ".join(lost[:3]) + "; seams not checked")
    return labels, bool(no_seam), lost
