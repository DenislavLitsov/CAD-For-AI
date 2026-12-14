"""First-layer relief (section 8.6, print.relieve_first_layer): pull the lowest layers in, a stepped chamfer.

On the first layers the nozzle presses each line wider than drawn (elephant foot), so parts that stand only
a little apart on the plate can fuse, and holes come out narrower at the bottom. The relief cuts, for every
layer whose top lies within
depth_mm of the model's lowest point (at least the first layer), a band around the layer's own outline: the
outline of layer i is its exact section at the layer's mid height, offset inward by

    inset_i = inset_mm x (depth_mm - z_bottom_i) / depth_mm     (inset_mm = depth_mm: a stepped 45 deg chamfer)

with mitred corners (limit 2). Each band reaches half a layer down into the step below (the first one 1 mm below
the part), so successive steps overlap instead of touching; that lower half is clipped to the step below's own band,
so a part that narrows faster than 45 deg never loses more of a layer than that layer's own inset. Holes in an
outline grow by the same inset. An inset that would remove a whole layer's outline is refused (E_PARAM_RANGE).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import manifold3d

from cad_for_ai.core.errors import CadError

__all__ = ["Relief", "relief_cutter"]


@dataclass(frozen=True)
class Relief:
    """The cutter (one solid of all steps, empty when nothing is cut) and the layers it relieves."""

    cutter: manifold3d.Manifold
    steps: int
    insets_mm: tuple[float, ...]


def relief_cutter(
    part: manifold3d.Manifold,
    layer_tops: Sequence[float],
    depth_mm: float,
    inset_mm: float,
) -> Relief:
    """The stepped relief cutter of a part (module docstring); layer_tops are measured from the part's lowest point."""
    if part.is_empty():
        raise CadError("E_GEOM_EMPTY", "the model is empty", "pass a closed solid", param="model")
    x0, y0, z_lo, x1, y1, z_hi = part.bounding_box()
    depth = float(depth_mm)
    inset = float(inset_mm)
    tops = [float(t) for t in layer_tops]
    if not tops:
        raise CadError("E_PARAM_RANGE", "no layers to relieve", "pass a printer with layer heights", param="printer")
    count = max(1, sum(1 for t in tops if t <= depth + 1e-9))
    margin = inset + 10.0
    sheet = manifold3d.CrossSection.square((x1 - x0 + 2 * margin, y1 - y0 + 2 * margin)).translate(
        (x0 - margin, y0 - margin)
    )
    cuts = []
    insets = []
    bottom_prev = 0.0
    band_prev: manifold3d.CrossSection | None = None
    for i in range(count):
        z0 = 0.0 if i == 0 else tops[i - 1]
        z1 = tops[i]
        step_inset = inset * max(0.0, depth - z0) / depth
        if step_inset <= 1e-9:
            break
        mid = z_lo + (z0 + min(z1, z_hi - z_lo)) / 2.0
        footprint = part.slice(mid)
        if footprint.is_empty():
            break
        inner = footprint.offset(-step_inset, manifold3d.JoinType.Miter, 2.0)
        if inner.is_empty() or inner.area() <= 1e-9:
            raise CadError(
                "E_PARAM_RANGE",
                f"an inset of {step_inset:.3f} mm removes the whole outline of layer {i + 1}",
                "pass a smaller inset_mm (the part is narrower than twice the inset there)",
                param="inset_mm",
            )
        band = sheet - inner
        top = z_lo + z1
        if band_prev is None:
            bottom = z_lo - 1.0
            cuts.append(manifold3d.Manifold.extrude(band, top - bottom).translate((0.0, 0.0, bottom)))
        else:
            start = z_lo + z0
            bottom = start - (z0 - bottom_prev) / 2.0
            cuts.append(manifold3d.Manifold.extrude(band, top - start).translate((0.0, 0.0, start)))
            lower = band ^ band_prev  # never deeper than the step below
            if not lower.is_empty():
                cuts.append(manifold3d.Manifold.extrude(lower, start - bottom).translate((0.0, 0.0, bottom)))
        insets.append(step_inset)
        bottom_prev = z0
        band_prev = band
    if not cuts:
        return Relief(manifold3d.Manifold(), 0, ())
    cutter = cuts[0] if len(cuts) == 1 else manifold3d.Manifold.batch_boolean(cuts, manifold3d.OpType.Add)
    return Relief(cutter, len(insets), tuple(insets))
