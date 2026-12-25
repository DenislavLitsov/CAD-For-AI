"""Per-zone coverage of the printed beads (section 8.13): how solid a zone prints and which way its lines run.

Per layer and zone, in the model frame (after registration), on a raster of pitch p (0.02 mm, coarser for large
zones so a layer stays under 1.5 million cells). The layers are the model's (lib/gcode/fill.layer_plan): a layer
the model needs where the toolpath prints nothing has fill 0 in every zone it crosses.
- the zone section is the model's section within the zone: inside a zone volume (a zone mesh, or the selected
  bodies), or within reach_mm of the selected faces (3D distance to samples on them, on 0.1 mm cells);
- the beads are their capsules (centre segment grown by w / 2, w from the extruded volume);
- fill = zone cells covered by a bead / zone cells;
- along = bead length inside the zone running within along_deg of the load direction projected on the layer /
  all bead length inside the zone (None when the load is within 5.7 deg of vertical: layer lines cannot follow it);
- bare spot = diameter of the largest circle in the zone with no bead (Euclidean distance transform of the
  uncovered cells: 2 (d_max - p / 2), with d_max the apex of the distance cone between cell centres).
A zone's figures are the worst over its layers. Accuracy: fill and along within about one cell along the zone's
outline (p x perimeter / area, ZoneResult.fill_tol), bare spots within two cells (2 p, ZoneResult.pitch_mm the
coarsest p used).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import manifold3d as m3d
import numpy as np

from cad_for_ai.core.errors import register_finding
from cad_for_ai.lib.gcode.beads import Beads, raster_capsules, raster_section, sample_points, section_at
from cad_for_ai.lib.gcode.fill import layer_plan

if TYPE_CHECKING:
    from cad_for_ai.kernel.mesh import MeshModel

__all__ = [
    "MAX_CELLS",
    "PITCH_MM",
    "Zone",
    "ZoneResult",
    "cover_zone",
    "load_direction",
    "resolve_zones",
    "zone_checks",
    "zone_tol",
]

register_finding(
    "GCODE_ZONE_FILL", unit="ratio", doc="a zone prints less solid than its min_fill_ratio (size: the shortfall)"
)
register_finding(
    "GCODE_ZONE_ACROSS",
    unit="ratio",
    doc="too little of a zone's bead length runs along the load (size: the shortfall)",
)
register_finding("GCODE_BARE_SPOT", unit="mm", doc="a spot of a zone wider than a line width with no bead")

MAX_CELLS = 1_500_000
PITCH_MM = 0.02
MIN_TOL = 0.002  # least fill and along accuracy claimed (cell counts of a few thousand)
FACE_CELL_MM = 0.1  # cell of the reach test of face zones


@dataclass(frozen=True)
class Zone:
    """A zone: a volume (manifold, model frame) or faces (sample points) grown by reach_mm, with its limits."""

    name: str
    volume: m3d.Manifold | None = None
    face_points: np.ndarray | None = None  # (m, 3)
    reach_mm: float = 4.0
    load_dir: np.ndarray | None = None  # unit vector, model frame
    min_fill: float = 0.9
    min_along: float = 0.7
    ref: str = ""
    near_policy: str = "warn"


@dataclass
class ZoneResult:
    """Worst figures of a zone over its layers."""

    name: str
    fill_min_ratio: float | None = None
    along_min_ratio: float | None = None
    bare_spot_max_mm: float = 0.0
    layers: int = 0
    fill_at: tuple[float, float, float] | None = None
    along_at: tuple[float, float, float] | None = None
    bare_at: tuple[float, float, float] | None = None
    width_mm: float = 0.0  # median bead width in the zone
    pitch_mm: float = PITCH_MM  # coarsest raster cell used
    fill_tol: float = 0.0  # fill and along accuracy: one cell along the outline, p x perimeter / area (worst layer)
    missing: int = 0  # zone layers the toolpath does not print (fill 0)
    per_layer: list[list[float]] = field(default_factory=list)  # z_mm fill along bare_mm


def load_direction(value: Any) -> np.ndarray | None:
    """A unit 3-vector from a Dir3 value (tuple or token) or an intent's direction (list or token); None if
    missing or zero."""
    if value is None:
        return None
    tokens = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0), "+z": (0, 0, 1), "-z": (0, 0, -1)}
    if isinstance(value, str):
        v = tokens.get(value.strip().lower())
        if v is None:
            return None
        arr = np.asarray(v, dtype=np.float64)
    else:
        arr = np.asarray(value, dtype=np.float64).reshape(-1)
        if arr.shape != (3,) or not np.all(np.isfinite(arr)):
            return None
    n = float(np.linalg.norm(arr))
    return arr / n if n > 1e-12 else None


def cover_zone(zone: Zone, beads: Beads, mesh: MeshModel, along_deg: float, pitch_mm: float = PITCH_MM) -> ZoneResult:
    """Fill, along ratio and bare spots of one zone over every layer of the (registered) beads."""
    from scipy.ndimage import distance_transform_edt
    from scipy.spatial import cKDTree

    res = ZoneResult(name=zone.name, pitch_mm=float(pitch_mm))
    if len(beads) == 0:
        return res
    tree = cKDTree(zone.face_points) if zone.face_points is not None and len(zone.face_points) else None
    d_xy = None
    if zone.load_dir is not None:
        xy = zone.load_dir[:2]
        if float(np.hypot(*xy)) > 0.1:
            d_xy = xy / float(np.hypot(*xy))
    cos_lim = math.cos(math.radians(float(along_deg)))
    widths: list[np.ndarray] = []
    for pl in layer_plan(beads, mesh, 0.0):
        b = beads.subset(pl.rows)
        h = pl.height_mm if pl.height_mm > 0 else 0.2
        z_mid = pl.z_mm - h / 2.0
        cs = section_at(mesh, z_mid)
        if cs.is_empty():
            continue
        if zone.volume is not None:
            zs = zone.volume.slice(z_mid)
            cs = cs ^ zs
            if cs.is_empty():
                continue
        elif tree is None:
            continue
        else:
            (fx0, fy0), (fx1, fy1) = _face_bounds(zone.face_points, z_mid, zone.reach_mm)
            if fx1 < fx0:
                continue
            cs = cs ^ m3d.CrossSection.square((fx1 - fx0, fy1 - fy0)).translate((fx0, fy0))
            if cs.is_empty():
                continue
        (x0, y0), (x1, y1) = _bounds(cs)
        pad = 0.5
        pitch = max(pitch_mm, math.sqrt((x1 - x0 + 2 * pad) * (y1 - y0 + 2 * pad) / MAX_CELLS))
        nx = math.ceil((x1 - x0 + 2 * pad) / pitch)
        ny = math.ceil((y1 - y0 + 2 * pad) / pitch)
        origin = (x0 - pad, y0 - pad)
        zmask = raster_section(cs, origin, pitch, (nx, ny))
        if tree is not None:
            zmask &= _within_reach(tree, zone.reach_mm, origin, pitch, (nx, ny), z_mid)
        cells = int(zmask.sum())
        if cells == 0:
            continue
        res.pitch_mm = max(res.pitch_mm, pitch)
        res.fill_tol = max(res.fill_tol, pitch * _perimeter(cs) / max(float(cs.area()), 1e-12))
        res.missing += int(pl.layer < 0)
        near = _near(b, origin, (origin[0] + nx * pitch, origin[1] + ny * pitch))
        bb = b.subset(near)
        cover = raster_capsules(bb.p0, bb.p1, bb.w / 2.0, origin, pitch, (nx, ny))
        covered = zmask & cover
        fill = float(covered.sum()) / cells
        bare = zmask & ~cover
        bare_d = 0.0
        bare_xy = None
        if bare.any():
            edt = distance_transform_edt(bare)
            idx = int(np.argmax(edt))
            i, j = np.unravel_index(idx, edt.shape)
            di, dj = _peak_offset(edt, int(i), int(j))
            peak = float(edt[i, j]) + math.hypot(di, dj)  # the cone's apex between cell centres
            bare_d = max(0.0, 2.0 * (peak - 0.5) * pitch)
            bare_xy = (float(origin[0] + (i + 0.5 + di) * pitch), float(origin[1] + (j + 0.5 + dj) * pitch))
        along = None
        if d_xy is not None and len(bb):
            sp, owner, seg = sample_points(bb.p0, bb.p1, pitch)
            ci = np.floor((sp[:, 0] - origin[0]) / pitch).astype(np.int64)
            cj = np.floor((sp[:, 1] - origin[1]) / pitch).astype(np.int64)
            ok = (ci >= 0) & (ci < nx) & (cj >= 0) & (cj < ny)
            inside = np.zeros(len(sp), dtype=bool)
            inside[ok] = zmask[ci[ok], cj[ok]]
            if inside.any():
                d = bb.p1 - bb.p0
                lens = np.hypot(d[:, 0], d[:, 1])
                unit = d / np.where(lens > 1e-12, lens, 1.0)[:, None]
                cosv = np.abs(unit @ d_xy)
                total = float(seg[inside].sum())
                along = float(seg[inside & (cosv[owner] >= cos_lim - 1e-12)].sum()) / total if total > 0 else None
        if len(bb):
            widths.append(bb.w)
        z_report = z_mid
        res.layers += 1
        res.per_layer.append([z_report, fill, -1.0 if along is None else along, bare_d])
        centre = (float((x0 + x1) / 2.0), float((y0 + y1) / 2.0), float(z_report))
        if res.fill_min_ratio is None or fill < res.fill_min_ratio:
            res.fill_min_ratio, res.fill_at = fill, centre
        if along is not None and (res.along_min_ratio is None or along < res.along_min_ratio):
            res.along_min_ratio, res.along_at = along, centre
        if bare_d > res.bare_spot_max_mm and bare_xy is not None:
            res.bare_spot_max_mm, res.bare_at = bare_d, (bare_xy[0], bare_xy[1], float(z_report))
    if widths:
        res.width_mm = float(np.median(np.concatenate(widths)))
    return res


def _perimeter(cs: m3d.CrossSection) -> float:
    """Total length of a section's contours."""
    total = 0.0
    for ring in cs.to_polygons():
        r = np.asarray(ring, dtype=np.float64)
        if len(r) >= 2:
            total += float(np.hypot(*(np.roll(r, -1, axis=0) - r).T).sum())
    return total


def _within_reach(
    tree: Any, reach: float, origin: tuple[float, float], pitch: float, shape: tuple[int, int], z: float
) -> np.ndarray:
    """bool (nx, ny): cells within reach (3D) of the face samples, decided on cells of FACE_CELL_MM (the zone's
    edge is a reach, not a surface: 0.1 mm is plenty) and spread to the fine raster."""
    f = max(1, round(FACE_CELL_MM / pitch))
    cx = math.ceil(shape[0] / f)
    cy = math.ceil(shape[1] / f)
    ii, jj = np.meshgrid(np.arange(cx), np.arange(cy), indexing="ij")
    big = pitch * f
    pts = np.column_stack(
        [origin[0] + (ii.ravel() + 0.5) * big, origin[1] + (jj.ravel() + 0.5) * big, np.full(ii.size, z)]
    )
    dist, _ = tree.query(pts, distance_upper_bound=reach)
    coarse = np.isfinite(dist).reshape(cx, cy)
    fine = np.repeat(np.repeat(coarse, f, axis=0), f, axis=1)
    return fine[: shape[0], : shape[1]]


def _peak_offset(edt: np.ndarray, i: int, j: int) -> tuple[float, float]:
    """Offset (cells, each within +-0.5) of the distance field's apex from the best cell centre: near the centre
    of a bare spot the field is a cone R - |x - c|, whose central differences are 2 x the offset."""
    nx, ny = edt.shape
    if not (0 < i < nx - 1 and 0 < j < ny - 1):
        return 0.0, 0.0
    di = float(np.clip((edt[i + 1, j] - edt[i - 1, j]) / 2.0, -0.5, 0.5))
    dj = float(np.clip((edt[i, j + 1] - edt[i, j - 1]) / 2.0, -0.5, 0.5))
    return di, dj


def _near(b: Beads, lo: tuple[float, float], hi: tuple[float, float]) -> np.ndarray:
    r = b.w / 2.0
    bx0 = np.minimum(b.p0[:, 0], b.p1[:, 0]) - r
    bx1 = np.maximum(b.p0[:, 0], b.p1[:, 0]) + r
    by0 = np.minimum(b.p0[:, 1], b.p1[:, 1]) - r
    by1 = np.maximum(b.p0[:, 1], b.p1[:, 1]) + r
    return (bx1 >= lo[0]) & (bx0 <= hi[0]) & (by1 >= lo[1]) & (by0 <= hi[1])


def _bounds(cs: m3d.CrossSection) -> tuple[tuple[float, float], tuple[float, float]]:
    b = cs.bounds()
    if isinstance(b, tuple) and len(b) == 4:
        return (float(b[0]), float(b[1])), (float(b[2]), float(b[3]))
    lo, hi = b
    return (float(lo[0]), float(lo[1])), (float(hi[0]), float(hi[1]))


def _face_bounds(pts: np.ndarray, z: float, reach: float) -> tuple[tuple[float, float], tuple[float, float]]:
    """XY box of the face samples within reach of height z, grown by the reach at that height."""
    dz = np.abs(pts[:, 2] - z)
    near = pts[dz <= reach]
    if len(near) == 0:
        return (1.0, 1.0), (0.0, 0.0)
    return (float(near[:, 0].min() - reach), float(near[:, 1].min() - reach)), (
        float(near[:, 0].max() + reach),
        float(near[:, 1].max() + reach),
    )


def resolve_zones(
    ctx: Any, mesh: MeshModel, zones: Any, load_dir: Any = None, reach_mm: float | None = None
) -> list[Zone]:
    """The zones of a coverage call: "intents" (the model's solid_zone intents: target, direction, reach_mm,
    min_fill_ratio, min_along_ratio, near_policy) or a list of zone specs (a zone model ref such as print.zones'
    output or a fixture, or a selector on the model). A face selector uses 4 mm by default.
    Explicit load_dir and reach_mm override the values from the intents."""
    from cad_for_ai.core.errors import CadError

    forced = load_direction(load_dir) if load_dir is not None else None
    out: list[Zone] = []
    if isinstance(zones, str):
        if zones != "intents":
            zones = [zones]
        else:
            intents = [i for i in getattr(mesh, "intents", ()) if i.kind == "solid_zone"]
            if not intents:
                raise CadError(
                    "E_PARAM_RANGE",
                    "zones=intents: the model has no solid_zone intents",
                    "pass zones=['<selector or zone model>'], or add a solid_zone intent with model.intent",
                    param="zones",
                )
            for it in intents:
                p = dict(it.params)
                direction = forced if forced is not None else load_direction(p.get("direction"))
                target = ctx.targets(it, mesh)[0]
                zone = _zone_from(ctx, mesh, target, float(reach_mm or p.get("reach_mm") or 4.0))
                out.append(
                    Zone(
                        name=it.id,
                        volume=zone.volume,
                        face_points=zone.face_points,
                        reach_mm=zone.reach_mm,
                        load_dir=direction,
                        min_fill=float(p.get("min_fill_ratio", 0.9) if p.get("min_fill_ratio") is not None else 0.9),
                        min_along=float(p.get("min_along_ratio", 0.7) if p.get("min_along_ratio") is not None else 0.7),
                        ref=target,
                        near_policy=str(it.near_policy or "warn"),
                    )
                )
            return out
    if not zones:
        raise CadError(
            "E_PARAM_RANGE",
            "zones is empty: nothing to measure",
            "pass zones=intents or at least one zone (a zone model or a selector such as bodies())",
            param="zones",
        )
    for text in zones:
        zone = _zone_from(ctx, mesh, str(text), float(reach_mm or 4.0))
        out.append(
            Zone(
                name=str(text),
                volume=zone.volume,
                face_points=zone.face_points,
                reach_mm=zone.reach_mm,
                load_dir=forced,
                ref=str(text),
            )
        )
    return out


def _is_model_ref(text: str) -> bool:
    from cad_for_ai.core.refs import is_file_ref

    if text.startswith(("fixture:", "r:", "file:", "$")) or "@" in text:
        return True
    return "(" not in text and is_file_ref(text)


def _zone_from(ctx: Any, mesh: MeshModel, text: str, reach: float) -> Zone:
    """A zone volume from a model ref ("zone", "zone::all"), or bodies or faces selected on the model."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.refs import split_model

    named, rest, _ = split_model(text)
    if named is None and _is_model_ref(text):
        return Zone(name=text, volume=_zone_volume(ctx.load(text, "mesh")), reach_mm=reach)
    try:
        sel = ctx.entities(text, mesh)
    except CadError as exc:
        whole = named is not None and rest == "all"
        if exc.code not in ("E_REF_NOT_FOUND", "E_REF_SYNTAX") and not (whole and exc.code == "E_PARAM_CONFLICT"):
            raise
        try:
            found = ctx.load(named if whole else text, "mesh")
        except (CadError, NotImplementedError):
            raise exc from None
        return Zone(name=text, volume=_zone_volume(found), reach_mm=reach)
    if sel.kind == "body":
        bodies = mesh.body_manifolds()
        picked = [bodies[i] for i in sel.ids if 0 <= i < len(bodies)]
        vol = picked[0]
        for extra in picked[1:]:
            vol = vol + extra
        return Zone(name=text, volume=vol, reach_mm=reach)
    if sel.kind == "face":
        verts, tris, labels = mesh.arrays()
        mask = np.isin(np.asarray(labels).astype(np.int64), np.asarray(sel.ids, dtype=np.int64))
        pts = _sample_triangles(np.asarray(verts), np.asarray(tris)[mask], min(0.2, max(reach / 4.0, 0.02)))
        return Zone(name=text, face_points=pts, reach_mm=reach)
    raise CadError(
        "E_PARAM_TYPE",
        f"zone {text!r} selects {sel.kind}s; a zone is a zone model, bodies or faces",
        "select faces (grown by reach_mm) or bodies, or pass print.zones' zone model",
        param="zones",
    )


def _zone_volume(model: Any) -> m3d.Manifold:
    from cad_for_ai.core.errors import CadError

    manifold = getattr(model, "manifold", None)
    if manifold is None:
        raise CadError("E_KERNEL_MISMATCH", "a zone model must be a closed solid", "pass a mesh or brep zone")
    return manifold  # type: ignore[no-any-return]


def _sample_triangles(verts: np.ndarray, tris: np.ndarray, step: float) -> np.ndarray:
    """Points on triangles about `step` apart (a barycentric grid per triangle, its corners included)."""
    out: list[np.ndarray] = []
    for t in tris:
        a, b, c = verts[t[0]], verts[t[1]], verts[t[2]]
        n = max(1, math.ceil(max(np.linalg.norm(b - a), np.linalg.norm(c - a), np.linalg.norm(c - b)) / step))
        i, j = np.meshgrid(np.arange(n + 1), np.arange(n + 1), indexing="ij")
        keep = i + j <= n
        u, v = i[keep] / n, j[keep] / n
        out.append(a + u[:, None] * (b - a) + v[:, None] * (c - a))
    return np.vstack(out) if out else np.zeros((0, 3))


def zone_tol(r: ZoneResult) -> float:
    """The fill and along accuracy of a zone: one raster cell along its outline (at least MIN_TOL)."""
    return max(r.fill_tol, MIN_TOL)


def zone_checks(results: list[tuple[Any, ZoneResult]]) -> tuple[dict[str, Any], list[Any], list[Any]]:
    """Data, checks and findings of coverage results (also gcode.twin). The checks gcode.fill_min_ratio and
    gcode.along_min_ratio judge the zone with the smallest margin against its own limits, and data holds that
    zone's values (the zones table has every zone). Findings take the status of their zone's check (4.6: warn in
    the tolerance band with near_policy warn, fail beyond it)."""
    from cad_for_ai.core.result import Check, Finding
    from cad_for_ai.kernel import guards

    rows = []
    for zone, r in results:
        rows.append([zone.name, r.fill_min_ratio, r.along_min_ratio, r.bare_spot_max_mm, r.layers])
    fill_pick = min(
        ((z, r) for z, r in results if r.fill_min_ratio is not None),
        key=lambda zr: zr[1].fill_min_ratio - zr[0].min_fill,
        default=None,
    )
    along_pick = min(
        ((z, r) for z, r in results if r.along_min_ratio is not None),
        key=lambda zr: zr[1].along_min_ratio - zr[0].min_along,
        default=None,
    )
    data: dict[str, Any] = {
        "fill_min_ratio": fill_pick[1].fill_min_ratio if fill_pick else None,
        "along_min_ratio": along_pick[1].along_min_ratio if along_pick else None,
        "zones": {"cols": ["zone", "fill_min_ratio", "along_min_ratio", "bare_spot_max_mm", "layers"], "rows": rows},
    }
    checks: list[Any] = []
    findings: list[Any] = []
    for key, pick in (("fill_min_ratio", fill_pick), ("along_min_ratio", along_pick)):
        if pick is None:
            continue
        z, r = pick
        checks.append(
            Check(
                f"gcode.{key}",
                getattr(r, key),
                z.min_fill if key == "fill_min_ratio" else z.min_along,
                ">=",
                unit="ratio",
                sev="fail",
                tol=zone_tol(r),
                near_policy="fail" if z.near_policy == "fail" else "warn",
                at=r.fill_at if key == "fill_min_ratio" else r.along_at,
                ref=z.ref or z.name,
                why=f"zone {z.name}",
            )
        )
    for z, r in results:
        policy = "fail" if z.near_policy == "fail" else "warn"
        fill_low = r.fill_min_ratio is not None and r.fill_min_ratio < z.min_fill
        if fill_low:
            status, _ = guards.status(r.fill_min_ratio, z.min_fill, ">=", zone_tol(r), policy)
            hint = f"zone {z.name} prints {r.fill_min_ratio:.0%} solid: give it solid infill (print.zones)"
            if r.missing:
                hint = f"zone {z.name}: {r.missing} layers not printed (fill 0): truncated or dropped layers"
            findings.append(
                Finding(
                    "GCODE_ZONE_FILL",
                    "fail" if status == "fail" else "warn",
                    at=r.fill_at,
                    size=z.min_fill - r.fill_min_ratio,
                    value=r.fill_min_ratio,
                    limit=z.min_fill,
                    unit="ratio",
                    ref=z.ref or None,
                    hint=hint[:100],
                )
            )
        if r.along_min_ratio is not None and r.along_min_ratio < z.min_along:
            status, _ = guards.status(r.along_min_ratio, z.min_along, ">=", zone_tol(r), policy)
            findings.append(
                Finding(
                    "GCODE_ZONE_ACROSS",
                    "fail" if status == "fail" else "warn",
                    at=r.along_at,
                    size=z.min_along - r.along_min_ratio,
                    value=r.along_min_ratio,
                    limit=z.min_along,
                    unit="ratio",
                    ref=z.ref or None,
                    hint=f"lines in zone {z.name} run across the load: set the zone's infill direction"[:100],
                )
            )
        if r.width_mm > 0 and r.bare_spot_max_mm > r.width_mm and r.bare_at is not None:
            if fill_low:
                hint = f"zone {z.name} is hollow or sparse: the spot is its unfilled core, not a lost line"
            else:
                hint = f"an empty spot wider than a line in zone {z.name}: a line left out?"
            findings.append(
                Finding(
                    "GCODE_BARE_SPOT",
                    "warn",
                    at=r.bare_at,
                    size=r.bare_spot_max_mm,
                    value=r.bare_spot_max_mm,
                    limit=r.width_mm,
                    unit="mm",
                    ref=z.ref or None,
                    hint=hint[:100],
                )
            )
    return data, checks, findings
