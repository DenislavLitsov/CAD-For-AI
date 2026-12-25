"""Registration of a toolpath on its model (section 8.13): where the printed toolpath lies in the model's frame.

1. Start. Candidates: the recorded plate transform (inverted, plate -> model; a transform that tilts, mirrors or
   scales the model is E_PARAM_RANGE), the identity (the model was given in the plate frame, as slice.run passes
   a plate of several models) and the bounding-box centring of the object's extrusions on the model. Each is
   scored by the share of first-layer bead samples inside the model's first-layer section (grown 0.5 mm); the best
   wins (ties: plate transform, then identity, then bounding box). Below a score of 0.5 a turn search (5 deg steps
   about the centres) runs as well.
2. FFT cross-correlation of the first-layer bead raster against the model section raster gives the shift to the
   nearest raster cell, refined to a fraction of a cell by a parabola through the peak.
3. 2D ICP on the outer walls: outer-wall centre lines of up to 12 layers (from the third layer up when there are
   more than three: first layers are squashed and compensated) must lie w / 2 inside the model's section (mitred
   inset, w = the slicer's ;WIDTH or the stadium width). Point-to-line ICP solves the turn about the model's
   centre and the shift; the 10 % farthest points are left out of each solve (seams, wipes, corners). The turn's
   accuracy is the residual over the walls' lever arm for a turn (RMS of n . perp(p - c)); when it is worse than
   TURN_OBSERVABLE_DEG (round outlines: no lever arm) the turn is not observable, a shift-only ICP at the start's
   turn is used and the turn is reported as unknown.

Z: the model's lowest point lies on the bed or on the raft (beads.stands_at). The residual is the RMS distance of the
nearest 95 % of the wall points from the inset outline; over RESIDUAL_LIMIT_MM (0.05 mm) the twin's ops raise
E_TWIN_REGISTRATION. Without outer walls (no feature comments) only steps 1 and 2 run: the residual is unknown and
the ops warn W_GCODE_NO_WALLS. The deviation from the reference placement (the recorded plate transform, or the
model's own frame when the model was passed as placed) is reported as a turn about the model's centre and a shift
of that centre, in the plate frame.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError, register_error
from cad_for_ai.kernel.toolpath import FEATURES
from cad_for_ai.lib.gcode.beads import (
    Beads,
    beads_of,
    inset,
    plate_to_model,
    raster_capsules,
    raster_section,
    require_beads,
    rigid2d,
    sample_points,
    section_at,
    stands_at,
    to_shapely,
)

if TYPE_CHECKING:
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.toolpath import ToolpathModel

__all__ = [
    "ICP_ACCURACY_MM",
    "RESIDUAL_LIMIT_MM",
    "Registration",
    "accuracy_of",
    "check_residual",
    "load_mesh",
    "load_toolpath",
    "register",
    "summary_of",
    "warn_registration",
]

register_error(
    "E_TWIN_REGISTRATION",
    exit=3,
    fix="check that the toolpath was sliced from this model (same version; pass the model as sliced)",
    doc="the toolpath's outer walls do not fit the model within 0.05 mm after registration",
)
register_error(
    "W_GCODE_NO_WALLS",
    exit=0,
    fix="read G-code with feature comments (;TYPE:), as slicers write by default",
    doc="the toolpath has no outer walls: registration used the first layer only and a wrong model is not caught",
    critical=True,
    marker="walls unchecked",
)

RESIDUAL_LIMIT_MM = 0.05
ICP_ACCURACY_MM = 0.005  # registration accuracy on clean walls (the -2.0 mm acceptance case recovers it to 1e-4)
TURN_ACCURACY_DEG = 0.01  # least turn accuracy claimed
TURN_OBSERVABLE_DEG = 1.0  # a turn known worse than this (round outlines) is not reported: the start's turn stays
_GRID_MAX = 1536  # raster cells per side for the FFT step


@dataclass(frozen=True)
class Registration:
    """Where a toolpath lies on its model."""

    transform: np.ndarray  # 4x4 toolpath (plate) -> model frame
    reference: str  # plate_transform | model_frame: the placement the deviation is measured against
    offset_mm: tuple[float, float]  # shift of the printed model centre against the reference placement (plate)
    rotation_deg: float  # turn about that centre
    residual_mm: float | None  # trimmed RMS of the outer walls from the inset outline (None: no outer walls)
    overlap: float  # share of first-layer samples inside the model's first section after registration
    wall_points: int
    layers_used: int
    method: str  # "fft+icp" | "fft"
    pitch_mm: float  # FFT raster cell
    start: str = "plate_transform"  # the winning start: plate_transform | model_frame | bbox
    turn_accuracy_deg: float = TURN_ACCURACY_DEG  # inf: not measured (no walls, or a round outline)
    objects: tuple[str, ...] = ()  # object labels the registered beads print

    @property
    def turn_observable(self) -> bool:
        """Whether the walls determine the turn (not on round outlines, not without outer walls)."""
        return self.turn_accuracy_deg <= TURN_OBSERVABLE_DEG

    @property
    def placed(self) -> bool:
        """Whether the reference is a real placement: a recorded plate transform, or a model passed as placed
        (the identity start won); False when the print was only centred on a model in its own frame."""
        return self.reference == "plate_transform" or self.start == "model_frame"

    def beads(self, beads: Beads) -> Beads:
        """Beads moved into the model frame."""
        return beads.transformed(self.transform)

    def points(self, pts: np.ndarray) -> np.ndarray:
        """(n, 2) or (n, 3) toolpath points moved into the model frame."""
        p = np.asarray(pts, dtype=np.float64)
        out = p.copy()
        out[:, :2] = p[:, :2] @ self.transform[:2, :2].T + self.transform[:2, 3]
        if p.shape[1] > 2:
            out[:, 2] = p[:, 2] + self.transform[2, 3]
        return out


def check_residual(reg: Registration, limit_mm: float = RESIDUAL_LIMIT_MM, *, param: str = "model") -> None:
    """E_TWIN_REGISTRATION when the wall residual is over the limit (param: the caller's model parameter); names
    the objects when the toolpath prints several."""
    if reg.residual_mm is not None and reg.residual_mm > limit_mm:
        off = f"{reg.residual_mm:.3f} mm (RMS) off the model's outline (limit {limit_mm:g} mm"
        if len(reg.objects) > 1:
            shown = ", ".join(reg.objects[:3]) + (" ..." if len(reg.objects) > 3 else "")
            msg = f"the toolpath prints {len(reg.objects)} objects ({shown}): its outer walls lie {off})"
            fix = "pass the model of the whole plate as placed, or slice the part alone"
        else:
            msg = f"the outer walls lie {off}, first-layer overlap {reg.overlap:.2f})"
            fix = "pass the model the toolpath was sliced from (same version and size)"
        raise CadError("E_TWIN_REGISTRATION", msg, fix, param=param)


def warn_registration(ctx: Any, reg: Registration) -> None:
    """The trust-critical warning of a registration without outer walls (the residual guard could not run)."""
    if reg.residual_mm is None:
        ctx.warn(
            "W_GCODE_NO_WALLS",
            f"no outer walls in the toolpath (feature comments missing?): registered on the first layer only, "
            f"within {reg.pitch_mm / 2.0:.3f} mm; a wrong model is not detected",
        )


def accuracy_of(reg: Registration) -> float:
    """The registration's accuracy (mm): ICP_ACCURACY_MM after the wall ICP, else half an FFT raster cell."""
    return ICP_ACCURACY_MM if reg.residual_mm is not None else reg.pitch_mm / 2.0


def register(
    tp: ToolpathModel,
    mesh: MeshModel,
    *,
    icp: bool = True,
    max_layers: int = 12,
    pitch_mm: float | None = None,
) -> Registration:
    """Register a toolpath on a mesh (see the module docstring)."""
    beads = beads_of(tp)
    require_beads(beads, "register")
    try:
        return _register(tp, mesh, beads, icp=icp, max_layers=max_layers, pitch_mm=pitch_mm)
    except np.linalg.LinAlgError as exc:
        raise CadError(
            "E_TWIN_REGISTRATION",
            f"the registration did not converge ({exc})",
            "check that the toolpath was sliced from this model, placed with turns about z only",
            param="model",
        ) from exc


def _register(
    tp: ToolpathModel, mesh: MeshModel, beads: Beads, *, icp: bool, max_layers: int, pitch_mm: float | None
) -> Registration:
    (mx0, my0, mz0), (mx1, my1, _mz1) = mesh.bbox()
    centre = np.array([(mx0 + mx1) / 2.0, (my0 + my1) / 2.0])
    k0 = int(beads.layer.min())
    first = beads.of_layer(k0)
    h0 = float(np.median(first.h)) if np.any(first.h > 0) else 0.2
    dz = mz0 - stands_at(tp, beads)
    section0 = section_at(mesh, float(np.median(first.z)) - h0 / 2.0 + dz)
    if section0.is_empty():
        raise CadError(
            "E_GEOM_EMPTY",
            "the model has no section in its first layer",
            "pass a closed solid that rests on its lowest point",
            param="model",
        )
    shape0 = to_shapely(section0)
    samples, _, _ = sample_points(first.p0, first.p1, 0.5)
    if len(samples) > 4000:
        samples = samples[:: math.ceil(len(samples) / 4000)]
    starts = _starts(tp, beads, centre)
    scored = [(name, m, _score(samples, m, shape0)) for name, m in starts]
    best = max(s for _, _, s in scored)
    name, m2, score = next((n, m, s) for n, m, s in scored if s >= best - 0.02)
    if score < 0.5:
        name, m2, score = _turn_search(beads, centre, samples, shape0, scored)
    w_med = float(np.median(first.w[first.w > 0])) if np.any(first.w > 0) else 0.45
    pitch = float(pitch_mm) if pitch_mm else min(0.1, max(w_med / 4.0, 0.02))
    m2, pitch = _fft(first, m2, section0, pitch)
    method = "fft"
    residual: float | None = None
    npts = 0
    used = 0
    turn_acc = math.inf
    if icp:
        data = _icp_data(beads, mesh, dz, max_layers)
        if data is not None:
            full, res_full, lever = _icp_solve(data, m2, centre, turn=True)
            # the turn's accuracy: the wall residual over the walls' lever arm (RMS of n . perp(p - c), mm / rad)
            turn_acc = math.degrees(max(res_full, 1e-6) / lever) if lever > 1e-9 else math.inf
            if turn_acc > TURN_OBSERVABLE_DEG:
                m2, residual, _ = _icp_solve(data, m2, centre, turn=False)
            else:
                m2, residual = full, res_full
                turn_acc = max(turn_acc, TURN_ACCURACY_DEG)
            npts, used = len(data[0]), data[5]
            method = "fft+icp"
    transform = m2.copy()
    transform[2, 3] = dz
    reference, offset, turn = _reference(transform, starts, centre)
    final_score = _score(samples, transform, shape0)
    return Registration(
        transform=transform,
        reference=reference,
        offset_mm=offset,
        rotation_deg=turn,
        residual_mm=residual,
        overlap=final_score,
        wall_points=npts,
        layers_used=used,
        method=method,
        pitch_mm=pitch,
        start=name,
        turn_accuracy_deg=turn_acc,
        objects=_object_labels(tp, beads),
    )


def _object_labels(tp: ToolpathModel, beads: Beads) -> tuple[str, ...]:
    """The object labels (header objects, else "object <k>") of the beads' distinct object ids."""
    ids = sorted({int(k) for k in np.unique(beads.obj).tolist() if int(k) >= 0})
    names = list(tp.header.get("objects") or [])
    return tuple(str(names[k]) if k < len(names) else f"object {k}" for k in ids)


def _starts(tp: ToolpathModel, beads: Beads, centre: np.ndarray) -> list[tuple[str, np.ndarray]]:
    """Candidate plate -> model transforms (4x4, xy only): recorded plate transform, identity, bbox centring."""
    out: list[tuple[str, np.ndarray]] = []
    if tp.plate_transform is not None:
        inv = plate_to_model(tp.plate_transform)
        m = np.eye(4)
        m[:2, :2] = inv[:2, :2]
        m[:2, 3] = inv[:2, 3]
        out.append(("plate_transform", m))
    out.append(("model_frame", np.eye(4)))
    pts = np.vstack([beads.p0, beads.p1])
    mid = (pts.min(axis=0) + pts.max(axis=0)) / 2.0
    m = np.eye(4)
    m[:2, 3] = centre - mid
    out.append(("bbox", m))
    return out


def _score(samples: np.ndarray, m: np.ndarray, shape: object) -> float:
    """Share of sample points (moved by m) inside the shape grown by 0.5 mm."""
    import shapely

    if len(samples) == 0:
        return 0.0
    p = samples @ m[:2, :2].T + m[:2, 3]
    grown = shape.buffer(0.5)  # type: ignore[attr-defined]
    shapely.prepare(grown)
    return float(shapely.contains_xy(grown, p[:, 0], p[:, 1]).mean())


def _turn_search(
    beads: Beads,
    centre: np.ndarray,
    samples: np.ndarray,
    shape: object,
    scored: list[tuple[str, np.ndarray, float]],
) -> tuple[str, np.ndarray, float]:
    """Best of turns in 5 deg steps about the centres (bbox centring), kept only when better than the starts."""
    name, m_best, s_best = max(scored, key=lambda t: t[2])
    pts = np.vstack([beads.p0, beads.p1])
    mid = (pts.min(axis=0) + pts.max(axis=0)) / 2.0
    for k in range(72):
        theta = math.radians(5.0 * k)
        m = rigid2d(theta, float(centre[0] - mid[0]), float(centre[1] - mid[1]), about=mid)
        s = _score(samples, m, shape)
        if s > s_best + 0.02:
            name, m_best, s_best = "bbox", m, s
    return name, m_best, s_best


def _fft(first: Beads, m: np.ndarray, section: object, pitch: float) -> tuple[np.ndarray, float]:
    """Refine the shift of m by FFT cross-correlation of the first-layer beads with the model section."""
    import manifold3d as m3d

    cs: m3d.CrossSection = section  # type: ignore[assignment]
    (x0, y0), (x1, y1) = _bounds(cs)
    reach = 3.0
    size = max(x1 - x0, y1 - y0) + 2.0 * reach
    pitch = max(pitch, size / _GRID_MAX)
    nx = math.ceil((x1 - x0 + 2 * reach) / pitch)
    ny = math.ceil((y1 - y0 + 2 * reach) / pitch)
    origin = (x0 - reach, y0 - reach)
    a = raster_section(cs, origin, pitch, (nx, ny)).astype(np.float64)
    moved = first.transformed(m)
    b = raster_capsules(moved.p0, moved.p1, moved.w / 2.0, origin, pitch, (nx, ny)).astype(np.float64)
    if a.sum() == 0 or b.sum() == 0:
        return m, pitch
    corr = np.fft.irfft2(np.fft.rfft2(a) * np.conj(np.fft.rfft2(b)), s=a.shape)
    i, j = np.unravel_index(int(np.argmax(corr)), corr.shape)
    di = _subcell(corr[(i - 1) % nx, j], corr[i, j], corr[(i + 1) % nx, j])
    dj = _subcell(corr[i, (j - 1) % ny], corr[i, j], corr[i, (j + 1) % ny])
    si = i if i <= nx // 2 else i - nx
    sj = j if j <= ny // 2 else j - ny
    out = m.copy()
    out[0, 3] += (si + di) * pitch
    out[1, 3] += (sj + dj) * pitch
    return out, pitch


def _subcell(left: float, mid: float, right: float) -> float:
    den = left - 2.0 * mid + right
    if den >= 0 or not math.isfinite(den):
        return 0.0
    return float(np.clip(0.5 * (left - right) / den, -0.5, 0.5))


def _bounds(cs: object) -> tuple[tuple[float, float], tuple[float, float]]:
    b = cs.bounds()  # type: ignore[attr-defined]
    if isinstance(b, tuple) and len(b) == 4:
        return (float(b[0]), float(b[1])), (float(b[2]), float(b[3]))
    lo, hi = b
    return (float(lo[0]), float(lo[1])), (float(hi[0]), float(hi[1]))


_IcpData = tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, Any, int]


def _icp_data(beads: Beads, mesh: MeshModel, dz: float, max_layers: int) -> _IcpData | None:
    """Outer-wall samples (with their layer slot) and the target outlines (model sections inset by w / 2, with
    their normals) of the ICP; None without outer walls."""
    from scipy.spatial import cKDTree

    walls = beads.subset(beads.feature == FEATURES.index("outer_wall"))
    if len(walls) == 0:
        return None
    layers = walls.layer_ids()
    if len(layers) > 3:
        layers = layers[2:]
    if len(layers) > max_layers:
        layers = layers[np.unique(np.round(np.linspace(0, len(layers) - 1, max_layers)).astype(int))]
    pts_l: list[np.ndarray] = []
    tgt_l: list[np.ndarray] = []
    nrm_l: list[np.ndarray] = []
    lid_p: list[np.ndarray] = []
    lid_t: list[np.ndarray] = []
    widths = _slicer_widths(beads)
    for li, k in enumerate(layers):
        wk = walls.of_layer(int(k))
        z_mid = float(np.median(wk.z)) + dz - float(np.median(wk.h)) / 2.0
        cs = section_at(mesh, z_mid)
        if cs.is_empty():
            continue
        w_layer = widths.get(int(k))
        w = w_layer if w_layer is not None else float(np.median(wk.w))
        target = inset(cs, w / 2.0)
        if target.is_empty():
            continue
        tp_, tn_ = _outline_points(target, 0.02)
        if len(tp_) == 0:
            continue
        p, _, _ = sample_points(wk.p0, wk.p1, 0.25)
        pts_l.append(p)
        tgt_l.append(tp_)
        nrm_l.append(tn_)
        lid_p.append(np.full(len(p), li, dtype=np.float64))
        lid_t.append(np.full(len(tp_), li, dtype=np.float64))
    if not pts_l:
        return None
    pts = np.vstack(pts_l)
    lp = np.concatenate(lid_p)
    if len(pts) > 8000:
        step = math.ceil(len(pts) / 8000)
        pts, lp = pts[::step], lp[::step]
    tgt = np.vstack(tgt_l)
    nrm = np.vstack(nrm_l)
    tree = cKDTree(np.column_stack([tgt, np.concatenate(lid_t) * _SEP]))
    return pts, lp, tgt, nrm, tree, len(pts_l)


_SEP = 1.0e5  # layers far apart in the third coordinate: nearest points stay in their layer


def _icp_solve(data: _IcpData, m: np.ndarray, centre: np.ndarray, *, turn: bool) -> tuple[np.ndarray, float, float]:
    """Point-to-line ICP from m: the turn about the centre and the shift (turn=False: the shift only). Returns
    the transform, the residual (RMS of the nearest 95 %) and the walls' lever arm for a turn: the RMS of
    n . perp(p - c) over those points (mm per rad; 0 on a circle about the centre)."""
    pts, lp, tgt, nrm, tree, _ = data
    cur = m.copy()
    c = centre.astype(np.float64)
    gate = np.inf
    for it in range(60):
        p = pts @ cur[:2, :2].T + cur[:2, 3]
        _, idx = tree.query(np.column_stack([p, lp * _SEP]))
        q = tgt[idx]
        n = nrm[idx]
        r = ((p - q) * n).sum(axis=1)
        keep = np.abs(r) <= min(np.quantile(np.abs(r), 0.9), gate)
        if keep.sum() < 3:
            keep = np.ones(len(r), dtype=bool)
        rel = p - c
        rhs = -r[keep]
        if turn:
            jac = np.column_stack([n[:, 0] * -rel[:, 1] + n[:, 1] * rel[:, 0], n[:, 0], n[:, 1]])[keep]
            ata = jac.T @ jac + np.diag([1e-9 * max(len(rhs), 1), 0.0, 0.0])
        else:
            jac = n[keep]
            ata = jac.T @ jac + np.eye(2) * 1e-12
        try:
            sol = np.linalg.solve(ata, jac.T @ rhs)
        except np.linalg.LinAlgError:
            break
        theta, tx, ty = (float(sol[0]), float(sol[1]), float(sol[2])) if turn else (0.0, float(sol[0]), float(sol[1]))
        step = rigid2d(theta, tx, ty, about=c)
        cur = step @ cur
        if it >= 2:
            gate = 1.0
        if abs(theta) < 1e-9 and math.hypot(tx, ty) < 1e-7:
            break
    p = pts @ cur[:2, :2].T + cur[:2, 3]
    dist, idx = tree.query(np.column_stack([p, lp * _SEP]))
    n = nrm[idx]
    d = np.minimum(np.abs(((p - tgt[idx]) * n).sum(axis=1)), dist)
    near = np.argsort(d)[: max(1, math.ceil(0.95 * len(d)))]
    rel = p[near] - centre
    arm = n[near, 0] * -rel[:, 1] + n[near, 1] * rel[:, 0]
    return cur, float(np.sqrt(np.mean(d[near] ** 2))), float(np.sqrt(np.mean(arm * arm)))


def _slicer_widths(beads: Beads) -> dict[int, float]:
    """Median ;WIDTH of each layer's outer walls, where the toolpath kept them (slicer_width_mm)."""
    walls = beads.feature == FEATURES.index("outer_wall")
    ok = walls & np.isfinite(beads.sw) & (beads.sw > 0)
    out: dict[int, float] = {}
    for k in np.unique(beads.layer[ok]):
        out[int(k)] = float(np.median(beads.sw[ok & (beads.layer == k)]))
    return out


def _outline_points(cs: object, step: float) -> tuple[np.ndarray, np.ndarray]:
    """Points every `step` mm along every contour of a CrossSection with the unit normal of their segment."""
    pts_l: list[np.ndarray] = []
    nrm_l: list[np.ndarray] = []
    for ring in cs.to_polygons():  # type: ignore[attr-defined]
        r = np.asarray(ring, dtype=np.float64)
        if len(r) < 2:
            continue
        a = r
        b = np.roll(r, -1, axis=0)
        d = b - a
        length = np.hypot(d[:, 0], d[:, 1])
        ok = length > 1e-12
        a, d, length = a[ok], d[ok], length[ok]
        n = np.maximum(1, np.ceil(length / step)).astype(np.int64)
        owner = np.repeat(np.arange(len(a)), n)
        first = np.repeat(np.cumsum(n) - n, n)
        k = np.arange(len(owner)) - first
        t = ((k + 0.5) / n[owner])[:, None]
        pts_l.append(a[owner] + t * d[owner])
        unit = d / length[:, None]
        nrm_l.append(np.column_stack([unit[:, 1], -unit[:, 0]])[owner])
    if not pts_l:
        return np.zeros((0, 2)), np.zeros((0, 2))
    return np.vstack(pts_l), np.vstack(nrm_l)


def _reference(
    transform: np.ndarray, starts: list[tuple[str, np.ndarray]], centre: np.ndarray
) -> tuple[str, tuple[float, float], float]:
    """The placement the deviation is reported against: the recorded plate transform or the model's own frame
    (identity), whichever is nearer to the registered placement (a model passed already placed on the plate is in
    the plate frame). Returns (name, shift, turn)."""
    best: tuple[float, str, tuple[float, float], float] | None = None
    for name, m in starts:
        if name == "bbox":
            continue
        shift, turn = _deviation(transform, m, centre)
        size = math.hypot(*shift) + abs(turn) * 0.1
        if best is None or size < best[0] - 1e-9:
            best = (size, name, shift, turn)
    assert best is not None
    return best[1], best[2], best[3]


def _deviation(transform: np.ndarray, ref: np.ndarray, centre: np.ndarray) -> tuple[tuple[float, float], float]:
    """Turn and shift of the printed placement against the reference one, about the reference model centre (plate
    frame). transform and ref map plate -> model; their inverses place the model."""
    q = np.linalg.inv(_xy(transform))  # model -> plate as printed
    p = np.linalg.inv(_xy(ref))  # model -> plate as planned
    d = q @ np.linalg.inv(p)  # planned plate -> printed plate
    turn = math.degrees(math.atan2(d[1, 0], d[0, 0]))
    c = p[:2, :2] @ centre + p[:2, 2]
    moved = d[:2, :2] @ c + d[:2, 2]
    shift = moved - c
    return (float(shift[0]) + 0.0, float(shift[1]) + 0.0), float(turn) + 0.0


def _xy(m: np.ndarray) -> np.ndarray:
    out = np.eye(3)
    out[:2, :2] = m[:2, :2]
    out[:2, 2] = m[:2, 3]
    return out


def load_toolpath(ctx: Any, ref: Any, param: str = "toolpath") -> ToolpathModel:
    """ctx.load of a toolpath parameter, with E_KERNEL_MISMATCH for another kind and E_GEOM_EMPTY when empty."""
    tp = ctx.load(ref, "toolpath")
    if getattr(tp, "kind", None) != "toolpath":
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"{param} must be a toolpath, not a {getattr(tp, 'kind', type(tp).__name__)} model",
            "pass gcode.read's models.out, slice.run's models.toolpath or a .gcode file",
            param=param,
        )
    if len(tp) == 0:
        raise CadError("E_GEOM_EMPTY", f"{param} has no moves", "read a G-code file with moves", param=param)
    return tp  # type: ignore[no-any-return]


def load_mesh(ctx: Any, ref: Any, param: str = "model") -> MeshModel:
    """ctx.load of a solid as a mesh (B-reps are tessellated with W_AUTO_TESSELLATED)."""
    mesh = ctx.load(ref, "mesh")
    if getattr(mesh, "kind", None) != "mesh":
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"{param} must be a solid (mesh or brep), not a {getattr(mesh, 'kind', '?')} model",
            "pass the model the toolpath was sliced from",
            param=param,
        )
    return mesh  # type: ignore[no-any-return]


def _deg(value: float) -> str:
    text = f"{value:+.2f}"
    return "0.00" if text in ("+0.00", "-0.00") else text


def _mm(value: float) -> str:
    text = f"{value:+.3f}"
    return "0.000" if text in ("+0.000", "-0.000") else text


def summary_of(reg: Registration) -> str:
    """One phrase for summaries: offset, turn and wall residual against the reference placement."""
    if reg.turn_observable:
        turn = f"turn {_deg(reg.rotation_deg)} deg"
    else:
        round_outline = reg.residual_mm is not None and reg.residual_mm <= RESIDUAL_LIMIT_MM
        turn = "turn n/a" + (" (round outline)" if round_outline else "")
    x, y = reg.offset_mm
    if reg.placed:
        against = "recorded placement" if reg.reference == "plate_transform" else "model as placed"
        head = f"offset ({_mm(x)}, {_mm(y)}) mm, {turn} from the {against}"
    else:
        head = f"no recorded placement: printed ({x:.1f}, {y:.1f}) mm from the model frame, {turn}"
    walls = "walls unchecked (no outer walls)" if reg.residual_mm is None else f"walls {reg.residual_mm:.3f} mm"
    return f"{head}; {walls}"
