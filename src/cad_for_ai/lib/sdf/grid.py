"""The sample grid of sdf.sculpt and its blocked evaluation.

Samples sit at origin + (i + 1/2) voxel with the origin on a multiple of the voxel, so the plane z = 0 (the bed)
falls half-way between two sample layers and a part resting on it is cut cleanly. Each part is evaluated only on
the block of samples within its bounding box grown by `pad` (its blend plus three voxels); a tube (a chain of
capsules) evaluates each capsule on its own block, so long curves stay cheap. A grid symmetric in y (mirror_y)
reaches equally far on both sides of y = 0.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.sdf.primitives import BIG, Group, Shape, smin

__all__ = ["MAX_CELLS", "Grid", "evaluate"]

MAX_CELLS = 150_000_000


class Grid:
    """Regular samples covering lo..hi plus `margin` voxels."""

    def __init__(
        self, lo: Sequence[float], hi: Sequence[float], voxel: float, margin: int = 3, symmetric_y: bool = False
    ) -> None:
        v = float(voxel)
        first = (np.floor(np.asarray(lo, dtype=np.float64) / v) - margin + 0.5) * v
        last = (np.ceil(np.asarray(hi, dtype=np.float64) / v) + margin + 0.5) * v
        if symmetric_y:
            reach = max(-first[1], last[1])
            first[1], last[1] = -reach, reach
        self.voxel = v
        self.first = first
        self.shape = tuple(int(n) for n in np.round((last - first) / v) + 1)
        cells = math.prod(self.shape)
        if cells > MAX_CELLS:
            larger = float(f"{v * (cells / MAX_CELLS) ** (1 / 3) * 1.05:.3g}")
            raise CadError(
                "E_TOO_LARGE",
                f"{cells} samples at voxel {v:g} mm exceed {MAX_CELLS}",
                f"use a larger voxel_mm (about {larger:g}) or tighter bounds_mm",
                param="voxel_mm",
                retry={"voxel_mm": larger},
            )
        self.axes = [first[i] + v * np.arange(self.shape[i]) for i in range(3)]

    @property
    def origin(self) -> np.ndarray:
        """The corner of sample (0, 0, 0)'s cell (sample positions are origin + (i + 1/2) voxel)."""
        return self.first - 0.5 * self.voxel

    def full(self) -> tuple[slice, slice, slice]:
        return tuple(slice(0, n) for n in self.shape)  # type: ignore[return-value]

    def block(self, lo: Any, hi: Any, within: tuple[slice, ...] | None = None) -> tuple[slice, slice, slice] | None:
        """Index slices of the samples inside lo..hi (clipped to `within`), or None when empty."""
        lo = np.where(np.isfinite(lo), lo, -1e12)
        hi = np.where(np.isfinite(hi), hi, 1e12)
        i0 = np.maximum(np.floor((np.asarray(lo) - self.first) / self.voxel).astype(np.int64), 0)
        i1 = np.minimum(np.ceil((np.asarray(hi) - self.first) / self.voxel).astype(np.int64) + 1, self.shape)
        if within is not None:
            i0 = np.maximum(i0, [s.start for s in within])
            i1 = np.minimum(i1, [s.stop for s in within])
        if np.any(i1 <= i0):
            return None
        return tuple(slice(int(a), int(b)) for a, b in zip(i0, i1))  # type: ignore[return-value]

    def coords(self, block: tuple[slice, ...]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Broadcastable sample coordinates of a block."""
        return (
            self.axes[0][block[0]][:, None, None],
            self.axes[1][block[1]][None, :, None],
            self.axes[2][block[2]][None, None, :],
        )


def _shape_of(block: tuple[slice, ...]) -> tuple[int, int, int]:
    return tuple(s.stop - s.start for s in block)  # type: ignore[return-value]


def evaluate(shape: Shape, grid: Grid, block: tuple[slice, ...], pad: float) -> np.ndarray:
    """The part's distances on a block (float32): exact within `pad` of the part, BIG far outside it."""
    if isinstance(shape, Group):
        out = np.full(_shape_of(block), BIG, dtype=np.float32)
        inner = pad + shape.blend
        for part in shape.parts:
            lo, hi = part.bounds()
            sub = grid.block(lo - inner, hi + inner, within=block)
            if sub is None:
                continue
            rel = tuple(slice(s.start - b.start, s.stop - b.start) for s, b in zip(sub, block))
            out[rel] = smin(out[rel], evaluate(part, grid, sub, inner), shape.blend)
        return out
    x, y, z = grid.coords(block)
    return np.broadcast_to(np.asarray(shape.sdf(x, y, z), dtype=np.float32), _shape_of(block)).copy()
