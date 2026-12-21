"""Resin printing (check.sla): islands, cups, trapped resin, drain holes, walls and the peel area.

- Islands are local minima per layer, bottom-up: a piece of layer k that does not overlap layer k-1 at all starts
  in mid-air (exact layer sections, as check.fdm, with a zero support share).
- Cups are cavities open downward: air with material above it that cannot rise out (moving up or sideways only)
  but is connected to the outside (sealed voids are trapped volume instead). Computed on the voxel grid by
  propagating "free" air from columns open to the top, sideways and downward.
- Trapped volume, drain holes and walls: sls.py (voids not drained by a hole of min_drain_hole_mm).
- Peel area: the largest layer section.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np

from cad_for_ai.lib.printcheck.cluster import Spot
from cad_for_ai.lib.printcheck.fdm import FdmRules, build_layers, island_spots, overhang_layers

if TYPE_CHECKING:
    from cad_for_ai.kernel.layers import LayerPlan
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.voxel import VoxelGrid

__all__ = ["LayerReport", "cups", "layer_report"]

MIN_CUP_VOXELS = 8


@dataclass
class LayerReport:
    """Layer results of check.sla."""

    layers: int = 0
    islands: list[Spot] = field(default_factory=list)
    peel_area_max_mm2: float = 0.0
    peel_z_mm: float | None = None
    peel_layer: int | None = None


def layer_report(model: MeshModel, plan: LayerPlan, *, tick: Callable[[float, str], None] | None = None) -> LayerReport:
    """Islands (pieces with no overlap with the layer below) and the largest layer area."""
    layers = build_layers(model, plan, place=True, tick=tick)
    out = LayerReport(layers=len(layers))
    _, _, news, _ = overhang_layers(layers, FdmRules(overhang_deg=90.0))
    out.islands = island_spots(layers, news, 1e-9, 1e-3)
    areas = [float(cs.area()) if not cs.is_empty() else 0.0 for cs in layers.sections]
    if areas:
        k = int(np.argmax(areas))
        out.peel_area_max_mm2 = areas[k]
        out.peel_z_mm = float(layers.zs[k])
        out.peel_layer = k + 1
    return out


def cups(grid: VoxelGrid, outside: np.ndarray) -> tuple[float, list[Spot]]:
    """(cup volume in mm3, one spot per cup with its volume): air under material that cannot escape upward or
    sideways, connected to the outside air (`outside` from sls.cavities)."""
    from scipy.ndimage import binary_propagation, label

    solid = np.asarray(grid.occ, dtype=bool)
    air = ~solid
    # covered: solid somewhere above in the column (z is the last axis)
    above = np.flip(np.logical_or.accumulate(np.flip(solid, axis=2), axis=2), axis=2)
    covered = np.zeros_like(solid)
    covered[:, :, :-1] = above[:, :, 1:]
    seed = air & ~covered
    # free air spreads sideways and downward: a voxel whose lateral neighbour or the voxel above it is free is free
    structure = np.zeros((3, 3, 3), dtype=bool)
    structure[1, 1, 1] = True
    structure[0, 1, 1] = structure[2, 1, 1] = True
    structure[1, 0, 1] = structure[1, 2, 1] = True
    structure[1, 1, 0] = True  # the -z offset carries freedom from a voxel to the one below it
    free = binary_propagation(seed, structure=structure, mask=air)
    cup = air & covered & ~free & np.asarray(outside, dtype=bool)
    lab, n = label(cup)
    v = float(grid.voxel_mm)
    spots: list[Spot] = []
    total = 0.0
    origin = np.asarray(grid.origin_mm)
    for i in range(1, n + 1):
        comp = lab == i
        count = int(comp.sum())
        if count < MIN_CUP_VOXELS:
            continue
        c = origin + (np.argwhere(comp).mean(axis=0) + 0.5) * v
        vol = count * v**3
        total += vol
        spots.append(Spot(float(c[0]), float(c[1]), float(c[2]), vol))
    return total, spots
