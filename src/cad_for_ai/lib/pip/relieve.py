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
outline grow by the same inset.

A wall that the inset would leave narrower than one printed line keeps its full width (lib/pip/thin says which), in that
layer and in those above it, since a wall must not get narrower over its first layer, and in those below it where
nothing else of it would be left to stand on. It keeps its elephant foot too, so it is reported. An inset that leaves no
line at all of the lowest layer is refused (E_PARAM_RANGE).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import manifold3d

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.pip import thin

__all__ = ["Kept", "Relief", "relief_cutter"]


@dataclass(frozen=True)
class Kept:
    """A place too thin for the inset: a point on it, its width (of a web between two parts the narrowest, else that of
    the largest circle in it), its area and the lowest layer that keeps it (from 1)."""

    x_mm: float
    y_mm: float
    width_mm: float
    area_mm2: float
    layer: int


@dataclass
class _Layer:
    """One layer to relieve: its bottom and top above the bed, its inset, its section, what is left of it and the places
    that keep their width."""

    z0: float
    z1: float
    inset: float
    footprint: manifold3d.CrossSection
    left: manifold3d.CrossSection
    places: list[thin.Place]

    def walls(self) -> manifold3d.CrossSection:
        return thin.union([p.region for p in self.places])


def _covered(places: Sequence[thin.Place], section: manifold3d.CrossSection) -> list[bool]:
    """Whether at least half of each place lies in the section."""
    cores = [p.core for p in places]
    return [area >= core.area() / 2.0 for core, area in zip(cores, thin.shares(cores, section))]


@dataclass(frozen=True)
class Relief:
    """The cutter (one solid of all steps, empty when nothing is cut), the layers it relieves, the places that keep
    their width (largest first) and the largest inset_mm that leaves a line everywhere (0: there is none)."""

    cutter: manifold3d.Manifold
    steps: int
    insets_mm: tuple[float, ...]
    kept: tuple[Kept, ...] = ()
    safe_inset_mm: float = 0.0


def relief_cutter(
    part: manifold3d.Manifold,
    layer_tops: Sequence[float],
    depth_mm: float,
    inset_mm: float,
    line_mm: float = 0.45,
) -> Relief:
    """The stepped relief cutter of a part (module docstring); layer_tops are measured from the part's lowest point,
    line_mm is the width of a printed line."""
    if part.is_empty():
        raise CadError("E_GEOM_EMPTY", "the model is empty", "pass a closed solid", param="model")
    x0, y0, z_lo, x1, y1, z_hi = part.bounding_box()
    depth = float(depth_mm)
    inset = float(inset_mm)
    line = float(line_mm)
    tops = [float(t) for t in layer_tops]
    if not tops:
        raise CadError("E_PARAM_RANGE", "no layers to relieve", "pass a printer with layer heights", param="printer")
    count = max(1, sum(1 for t in tops if t <= depth + 1e-9))
    margin = inset + 10.0
    sheet = manifold3d.CrossSection.square((x1 - x0 + 2 * margin, y1 - y0 + 2 * margin)).translate(
        (x0 - margin, y0 - margin)
    )
    layers: list[_Layer] = []
    safe = inset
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
        left, places = thin.pull_in(footprint, step_inset, line)
        if i == 0 and left.area() <= 1e-9:
            raise _nothing_left(footprint, step_inset, line, depth)
        if not all(_covered(places, layers[-1].walls() if layers else manifold3d.CrossSection())):
            safe = min(safe, thin.largest_inset(footprint, step_inset, line) * inset / step_inset)
        layers.append(_Layer(z0, z1, step_inset, footprint, left, places))
    for below, above in zip(layers[-2::-1], layers[:0:-1]):  # from the top down: a kept wall has to stand on something
        drawn = _covered(above.places, below.footprint)
        there = _covered(above.places, below.left + below.walls())
        below.places += [p for p, d, t in zip(above.places, drawn, there) if d and not t]

    cuts = []
    kept: list[Kept] = []
    walls = manifold3d.CrossSection()  # the places so far, and what the cutter leaves alone round them
    protected = manifold3d.CrossSection()
    bottom_prev = 0.0
    band_prev: manifold3d.CrossSection | None = None
    for i, layer in enumerate(layers):
        z0, footprint, left = layer.z0, layer.footprint, layer.left
        if layer.places:
            new = [p for p, known in zip(layer.places, _covered(layer.places, walls)) if not known]
            kept += [Kept(*p.point(), p.width_mm(), float(p.region.area()), i + 1) for p in new]
            walls = walls + layer.walls()
            protected = protected + thin.with_roots([p.region for p in layer.places], footprint, left, layer.inset)
        band = sheet - left
        if not walls.is_empty():
            protected = thin.untouched(protected, walls, footprint, left, line)
            band = band - protected
        top = z_lo + layer.z1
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
        bottom_prev = z0
        band_prev = band
    if not cuts:
        return Relief(manifold3d.Manifold(), 0, ())
    cutter = cuts[0] if len(cuts) == 1 else manifold3d.Manifold.batch_boolean(cuts, manifold3d.OpType.Add)
    kept.sort(key=lambda k: (-round(k.area_mm2, 6), k.layer, k.x_mm, k.y_mm))
    insets = tuple(layer.inset for layer in layers)
    return Relief(cutter, len(layers), insets, tuple(kept), math.floor(safe * 100.0 + 1e-6) / 100.0)


def _nothing_left(footprint: manifold3d.CrossSection, inset: float, line: float, depth: float) -> CadError:
    """E_PARAM_RANGE for an inset that leaves no line of the lowest layer, with an inset that does when there is one."""
    msg = f"an inset of {inset:.3f} mm leaves no {line:g} mm line of layer 1"
    if footprint.offset(-inset, manifold3d.JoinType.Miter, 2.0).area() <= 1e-9:
        msg = f"an inset of {inset:.3f} mm removes the whole outline of layer 1"
    safe = min(thin.largest_inset(footprint, inset, line), depth)
    if safe < 0.05:
        fix = "the walls are too thin for a relief: print the part as it is (a brim helps it stick)"
        return CadError("E_PARAM_RANGE", msg, fix, param="inset_mm")
    fix = f"pass inset_mm={safe:g} or less (the part is narrower than twice the inset and a line)"
    return CadError("E_PARAM_RANGE", msg, fix, param="inset_mm", retry={"inset_mm": safe})
