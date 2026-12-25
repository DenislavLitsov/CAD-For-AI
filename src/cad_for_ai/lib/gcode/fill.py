"""Per-layer fill (section 8.13): does each layer extrude as much plastic as the model's section holds?

The layers are the model's, not only the toolpath's: the printed object layers plus every layer the model needs
where the toolpath prints nothing (layer_plan: a gap wider than half a layer height below or between printed layers,
and the layers above the last printed one up to the model's top). For every layer: the extruded volume of its object
features against the model section at the layer's mid-height, where slicers cut the model, times the layer height
(Manifold.slice, exact). Z: the model's lowest point lies on the bed or on the raft (beads.stands_at). A printed layer
is judged when nothing on it prints sparse infill or bridges (those fill by design less, or differently, than the
section; walls over air that are laid as thick count as bridges) and the toolpath names its features; a layer printed
nowhere is always judged (ratio 0). Judged layers below the threshold are low layers, with a geometry reason when one
explains them:

- first_layer: the first object layer (squashed, elephant-foot compensation);
- shell: the layer prints top or bottom surface (shells sit at section changes and rounded edges);
- narrow: the section has regions narrower than two line widths (opening it by one line width loses over 2 % of
  its area), which slicers fill with gap fill or leave out;
- face: the model has a face in the middle of the layer, which a slicer may print there or not, and the layer fits the
  section on the other side of it better. Its ratio is the one to that section.

min_ratio is the lowest ratio of the judged layers without a reason: the layers the model predicts fully. A solid
layer reads a little under 1 because a stadium bead's rounded outer side misses h^2 (1 - pi / 4) / 2 per mm of
outline.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import register_finding
from cad_for_ai.kernel.toolpath import FEATURES
from cad_for_ai.lib.gcode.beads import (
    SAME_Z_MM,
    Beads,
    beads_of,
    inset,
    layer_height,
    require_beads,
    section_at,
    stands_at,
)

if TYPE_CHECKING:
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.toolpath import ToolpathModel

__all__ = [
    "HIGH_RATIO",
    "NARROW_LOSS",
    "FillLayer",
    "PlanLayer",
    "features_known",
    "fill_findings",
    "fill_layers",
    "layer_plan",
]

register_finding(
    "GCODE_LOW_FILL",
    unit="ratio",
    doc="a layer extrudes less than min_ratio of its model section with no geometry reason: dropped lines? "
    "(size: the shortfall). In slice.run: lines may be missing at a place (size: the least volume in mm3)",
)
register_finding(
    "GCODE_HIGH_FILL",
    unit="ratio",
    doc="a judged layer extrudes over 1.15 x its model section: over-extrusion, or another object on the layer "
    "(size: the excess)",
)

NARROW_LOSS = 0.02  # share of the section lost by an opening of one line width that marks narrow regions
HIGH_RATIO = 1.15  # a judged layer above this extrudes more than its section can hold
FACE_MM = 0.01  # a level face this near to the cut may lie on either side of it
_FACE_SHARE = 0.05  # and changes the section by more than this, while a slope changes it less
_FITS = (0.7, HIGH_RATIO)  # ratios of a layer that follows a section
_OVER_AIR = 0.1  # with more than this share of a layer's plastic in thick walls over air its volume says nothing
_UNJUDGED = ("sparse_infill", "bridge")
_SHELL = ("top", "bottom")
_MAX_MISSING = 100_000  # layer slots added above the print (a model far taller than the print)


@dataclass(frozen=True)
class PlanLayer:
    """A layer of the model: printed (layer id, its beads) or missing (layer -1, no beads)."""

    layer: int  # toolpath layer id; -1: the toolpath prints nothing there
    z_mm: float  # nozzle height (top of the layer) in the beads' frame
    height_mm: float
    rows: np.ndarray  # indices into the beads


def layer_plan(beads: Beads, mesh: MeshModel, dz: float) -> list[PlanLayer]:
    """The layers of the model's z range, lowest first: the printed layers and the missing ones (see the module
    docstring); dz = model z - beads z. What a toolpath prints at one height is one layer, also when it prints one
    object after the other and numbers the layers on; it has the lowest of these numbers."""
    out: list[PlanLayer] = []
    if len(beads) == 0:
        return out
    order = np.argsort(beads.layer, kind="stable")
    ids, starts = np.unique(beads.layer[order], return_index=True)
    printed: list[tuple[float, float, int, np.ndarray]] = []
    tops = [float(np.median(beads.z[rows])) for rows in np.split(order, starts[1:])]
    for z, k, rows in sorted(zip(tops, ids.tolist(), np.split(order, starts[1:])), key=lambda t: t[:2]):
        if printed and z - printed[-1][0] <= SAME_Z_MM:
            z, _, k, more = printed.pop()
            rows = np.concatenate([more, rows])
        printed.append((z, layer_height(beads.h[rows], beads.feature[rows]), k, rows))
    hs = [h for _, h, _, _ in printed if h > 0]
    h_ref = float(np.median(hs)) if hs else 0.2
    empty = np.zeros(0, dtype=np.int64)
    (_, _, model_bottom), (_, _, model_top) = mesh.bbox()
    top = float(model_bottom) - dz
    for z, h, k, rows in printed:
        hk = h if h > 0 else h_ref
        span = (z - hk) - top
        if span > 0.5 * h_ref:
            n = max(1, round(span / h_ref))
            for i in range(1, n + 1):
                out.append(PlanLayer(-1, top + i * span / n, span / n, empty))
        out.append(PlanLayer(int(k), z, h, rows))
        top = max(top, z)
    for _ in range(_MAX_MISSING):
        z_next = top + h_ref
        if z_next - h_ref / 2.0 + dz >= model_top - 0.25 * h_ref:
            break
        out.append(PlanLayer(-1, z_next, h_ref, empty))
        top = z_next
    return out


@dataclass(frozen=True)
class FillLayer:
    """One layer of the model: print height, volumes, ratio, whether it is judged and its geometry reason."""

    layer: int  # toolpath layer id; -1: missing (the toolpath prints nothing there)
    z_mm: float  # nozzle height (plate frame)
    z_model_mm: float  # mid-height in the model frame (the section's height)
    height_mm: float
    extruded_mm3: float
    expected_mm3: float
    ratio: float | None
    judged: bool
    reason: str  # geometry exception on a judged layer, or the feature(s) that excluded a printed layer
    at: tuple[float, float]  # centre of the layer's beads (plate frame; the section's centre when missing)


def features_known(tp: ToolpathModel) -> bool:
    """Whether the toolpath names the features of its extrusions (anything but travel and other)."""
    cols = tp.cols
    ext = np.asarray(cols["kind"]) == 1
    named = [FEATURES.index(f) for f in FEATURES if f not in ("travel", "other")]
    return bool((ext & np.isin(np.asarray(cols["feature"]), named)).any())


def fill_layers(tp: ToolpathModel, mesh: MeshModel, *, xy: np.ndarray | None = None) -> list[FillLayer]:
    """Per-layer extruded volume against the model section (see the module docstring). xy: the 4x4 plate ->
    model transform of a registration (only its xy part is used, to place missing layers' spots); None: none."""
    beads = beads_of(tp)
    require_beads(beads, "compare with the model")
    dz = float(mesh.bbox()[0][2]) - stands_at(tp, beads)
    k0 = int(beads.layer.min())
    _, z_top = (v[2] for v in mesh.bbox())
    shell_ids = [FEATURES.index(f) for f in _SHELL]
    known = features_known(tp)
    levels = np.unique(mesh.arrays()[0][:, 2])
    out: list[FillLayer] = []
    for pl in layer_plan(beads, mesh, dz):
        b = beads.subset(pl.rows)
        z, h = pl.z_mm, pl.height_mm
        bottom = z - h + dz
        top = min(z + dz, z_top)
        mid = (bottom + top) / 2.0
        if pl.layer >= 0:  # where slicers cut the model, or just under its top when it ends there
            mid = min(z - h / 2.0 + dz, max(top - SAME_Z_MM, mid))
        extruded = float(b.e.sum())
        cs = section_at(mesh, mid) if top > bottom else None
        area = float(cs.area()) if cs is not None and not cs.is_empty() else 0.0
        expected = area * h
        missing = pl.layer < 0
        if missing and expected <= 0:
            continue  # the model has nothing there either
        ratio = extruded / expected if expected > 0 else None
        reason = ""
        if expected <= 0:
            reason = "no_model_section"
        elif not missing:
            there = [name for name in _UNJUDGED if b.features([name]).any()]
            over_air = b.features(["overhang_wall"]) & (b.h > 1.5 * h)  # walls laid as thick as bridges
            if "bridge" not in there and float(b.e[over_air].sum()) > _OVER_AIR * extruded:
                there.append("bridge")
            reason = "+".join(there) if known else "no_feature_labels"
        judged = not reason
        if judged and not missing:
            other = _across_a_face(mesh, levels, mid, area)
            fit = extruded / (other * h) if other else 0.0
            if _FITS[0] <= fit <= _FITS[1] and abs(math.log(fit)) < abs(math.log(ratio)):
                reason, expected, ratio = "face", other * h, fit
            elif pl.layer == k0:
                reason = "first_layer"
            elif np.isin(b.feature, shell_ids).any():
                reason = "shell"
            elif cs is not None and _narrow(cs, float(np.median(b.w[b.w > 0])) if np.any(b.w > 0) else 0.0):
                reason = "narrow"
        if len(b):
            pts = np.vstack([b.p0, b.p1])
            at = (float(pts[:, 0].mean()), float(pts[:, 1].mean()))
        else:
            at = _section_centre(cs, xy)
        out.append(
            FillLayer(
                layer=pl.layer,
                z_mm=z,
                z_model_mm=mid,
                height_mm=h,
                extruded_mm3=extruded,
                expected_mm3=expected,
                ratio=ratio,
                judged=judged,
                reason=reason,
                at=at,
            )
        )
    return out


def _across_a_face(mesh: MeshModel, levels: np.ndarray, z_mm: float, area_mm2: float) -> float:
    """The area of the section on the other side of a level face at height z (within FACE_MM); 0 without such a face.
    levels: the heights of the mesh's vertices, sorted."""
    low, high = z_mm - FACE_MM, z_mm + FACE_MM
    if np.searchsorted(levels, low) == np.searchsorted(levels, high):
        return 0.0
    other = max((float(section_at(mesh, z).area()) for z in (low, high)), key=lambda a: abs(a - area_mm2))
    return other if abs(other - area_mm2) > _FACE_SHARE * area_mm2 else 0.0


def _section_centre(cs: object, xy: np.ndarray | None) -> tuple[float, float]:
    """Centre of a section's box, moved into the plate frame by the inverse of xy (when given)."""
    if cs is None:
        return (0.0, 0.0)
    b = cs.bounds()  # type: ignore[attr-defined]
    if isinstance(b, tuple) and len(b) == 4:
        c = np.array([(b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0])
    else:
        c = (np.asarray(b[0], dtype=np.float64)[:2] + np.asarray(b[1], dtype=np.float64)[:2]) / 2.0
    if xy is not None:
        m = np.asarray(xy, dtype=np.float64)
        c = m[:2, :2].T @ (c - m[:2, 3])
    return (float(c[0]), float(c[1]))


def _narrow(cs: object, w_mm: float) -> bool:
    """Whether opening the section by one line width (inset by w, then grow by w, mitred) loses over NARROW_LOSS
    of its area: regions narrower than two line widths."""
    if w_mm <= 0:
        return False
    area = float(cs.area())  # type: ignore[attr-defined]
    if area <= 0:
        return False
    shrunk = inset(cs, w_mm)  # type: ignore[arg-type]
    opened = 0.0 if shrunk.is_empty() else float(inset(shrunk, -w_mm).area())
    return (area - opened) > NARROW_LOSS * area


def _model_at(fl: FillLayer, xy: np.ndarray) -> tuple[float, float, float]:
    """A layer's spot in the model frame (its plate-frame centre moved by the registration)."""
    m = np.asarray(xy, dtype=np.float64)
    p = m[:2, :2] @ np.asarray(fl.at, dtype=np.float64) + m[:2, 3]
    return (float(p[0]), float(p[1]), float(fl.z_model_mm))


def fill_findings(low: list[FillLayer], plain: list[FillLayer], limit: float, tol: float, xy: np.ndarray) -> list[Any]:
    """GCODE_LOW_FILL for low layers without a reason (sev warn inside the check's tolerance band, 4.6 near; fail
    beyond it) and GCODE_HIGH_FILL (warn) for judged layers without a reason over HIGH_RATIO; spots in the model
    frame (xy: the registration's plate -> model transform). The size is the distance to the limit, so that the
    worst of several near layers names the place."""
    from cad_for_ai.core.result import Finding
    from cad_for_ai.kernel import guards

    out = []
    for fl in low:
        if fl.reason or fl.ratio is None:
            continue
        status, _ = guards.status(fl.ratio, limit, ">=", tol)
        if fl.layer < 0:
            hint = f"nothing printed at z {fl.z_mm:.2f} mm: a truncated print or a dropped layer"
        else:
            hint = f"layer {fl.layer} extrudes {fl.extruded_mm3:.3f} of {fl.expected_mm3:.3f} mm3: lines dropped?"
        out.append(
            Finding(
                "GCODE_LOW_FILL",
                "warn" if status in ("near", "warn") else "fail",
                at=_model_at(fl, xy),
                value=fl.ratio,
                limit=limit,
                unit="ratio",
                size=limit - fl.ratio,
                z_mm=(fl.z_model_mm - fl.height_mm / 2.0, fl.z_model_mm + fl.height_mm / 2.0),
                hint=hint[:100],
            )
        )
    out += [
        Finding(
            "GCODE_HIGH_FILL",
            "warn",
            at=_model_at(fl, xy),
            value=fl.ratio,
            limit=HIGH_RATIO,
            unit="ratio",
            size=fl.ratio - HIGH_RATIO,
            z_mm=(fl.z_model_mm - fl.height_mm / 2.0, fl.z_model_mm + fl.height_mm / 2.0),
            hint=f"layer {fl.layer} extrudes {fl.ratio:.2f} x its section: over-extrusion or a second object?"[:100],
        )
        for fl in plain
        if fl.ratio is not None and fl.ratio > HIGH_RATIO
    ]
    return out
