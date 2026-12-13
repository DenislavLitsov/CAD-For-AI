"""Layer plans and exact layer sections (section 4.10.6): slicing heights like slicers use (mid-layer), sections only
from exact Manifold.slice, never a dropped layer (regression R-core-0003).

Heights are measured from the bed: layer i spans (top[i-1], top[i]] with top[-1] = 0, and a model is sliced
relative to its lowest point (as placed on the bed by a slicer). A plan covering a height H has
1 + ceil((H - first_mm) / height_mm) layers (ceil(H / h) when first_mm = height_mm). The last layer can pass the
model's top (a 20.1 mm part at 0.2 mm layers ends with the layer 20.0..20.2); it is sliced in the middle of the part
it prints (20.05), never at its nominal middle, which would lie on the flat top (an empty Manifold.slice).
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

import manifold3d
import numpy as np

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.core.profiles import Profile
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.toolpath import ToolpathModel

__all__ = ["LayerPlan", "layer_sections"]

_LAYER_EPS = 1e-6  # a model reaching a layer top within 1e-6 of a layer height needs no extra layer


@dataclass(frozen=True)
class LayerPlan:
    """First layer height, layer height, or explicit layer tops (variable layers)."""

    first_mm: float = 0.2
    height_mm: float = 0.2
    z_tops_mm: tuple[float, ...] | None = None

    def __post_init__(self) -> None:
        if not (self.first_mm > 0 and self.height_mm > 0):
            raise ValueError("layer heights must be > 0")
        if self.z_tops_mm is not None:
            tops = tuple(float(z) for z in self.z_tops_mm)
            if not tops or tops[0] <= 0 or any(b <= a for a, b in itertools.pairwise(tops)):
                raise ValueError("z_tops_mm must be positive and strictly increasing")
            object.__setattr__(self, "z_tops_mm", tops)

    def count(self, z_max_mm: float) -> int:
        """Number of layers needed to cover z_max_mm."""
        return len(self.tops(z_max_mm))

    def tops(self, z_max_mm: float) -> np.ndarray:
        """Layer top heights up to z_max_mm (the last layer reaches or passes it)."""
        z = float(z_max_mm)
        if z <= 0:
            return np.zeros(0)
        if self.z_tops_mm is not None:
            tops = np.asarray(self.z_tops_mm, dtype=np.float64)
            k = int(np.searchsorted(tops, z - _LAYER_EPS * max(1.0, z), side="left"))
            if k < len(tops):
                return tops[: k + 1].copy()
            # extend past the explicit tops with the last layer height
            last_h = tops[-1] - (tops[-2] if len(tops) > 1 else 0.0)
            extra = math.ceil((z - tops[-1]) / last_h - _LAYER_EPS)
            return np.concatenate([tops, tops[-1] + last_h * np.arange(1, extra + 1)])
        if z <= self.first_mm * (1 + _LAYER_EPS):
            return np.array([self.first_mm])
        n = 1 + math.ceil((z - self.first_mm) / self.height_mm - _LAYER_EPS)
        return self.first_mm + self.height_mm * np.arange(n, dtype=np.float64)

    def mids(self, z_max_mm: float) -> np.ndarray:
        """Slicing heights at mid-layer, as slicers do; a last layer that passes z_max_mm is sliced in the middle of
        the part it prints, (bottom + z_max_mm) / 2, so its slice lies strictly inside (0, z_max_mm)."""
        tops = self.tops(z_max_mm)
        bottoms = np.concatenate([[0.0], tops[:-1]])
        return (bottoms + np.minimum(tops, float(z_max_mm))) / 2.0

    @classmethod
    def from_profile(cls, printer: Profile) -> LayerPlan:
        """The plan of a printer profile (first_layer_mm, layer_mm)."""
        data = printer.data if hasattr(printer, "data") else printer
        layer = float(data["layer_mm"])
        first = float(data.get("first_layer_mm", layer) or layer)
        return cls(first_mm=first, height_mm=layer)

    @classmethod
    def from_toolpath(cls, tp: ToolpathModel) -> LayerPlan:
        """The plan a toolpath was printed with: the z of its extrusion moves per layer."""
        cols = tp.cols
        layer = np.asarray(cols["layer"])
        z = np.asarray(cols["z1_mm"], dtype=np.float64)
        kind = np.asarray(cols["kind"])
        sel = kind == 1
        if not sel.any():
            raise ValueError("the toolpath has no extrusion moves")
        tops = []
        for k in np.unique(layer[sel]):
            tops.append(float(np.median(z[sel & (layer == k)])))
        tops_arr = np.unique(np.round(np.asarray(tops), 6))
        tops_arr = tops_arr[tops_arr > 0]
        first = float(tops_arr[0])
        height = float(np.median(np.diff(tops_arr))) if len(tops_arr) > 1 else first
        return cls(first_mm=first, height_mm=height, z_tops_mm=tuple(tops_arr.tolist()))


def layer_sections(model: MeshModel, plan: LayerPlan, ctx: Ctx | None = None) -> list[manifold3d.CrossSection]:
    """One exact CrossSection per layer at plan.mids() of the model's height, measured from its lowest point (the
    last, partial layer in the middle of what it prints); no layer is ever missing (ctx.map when given)."""
    lo, hi = model.bbox()
    zs = lo[2] + plan.mids(hi[2] - lo[2])
    m = model.manifold
    if ctx is not None:
        return list(ctx.map(lambda z: m.slice(float(z)), list(zs)))
    return [m.slice(float(z)) for z in zs]
