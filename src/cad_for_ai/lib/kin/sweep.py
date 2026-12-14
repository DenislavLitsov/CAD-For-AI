"""Pairwise solid clearance in assembly coordinates."""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.types import Pose
from cad_for_ai.kernel.asm import AsmModel

Pair = tuple[str, str]


def select_pairs(asm: AsmModel, pairs: str | list[list[str]]) -> list[Pair]:
    """Deduplicate unordered pairs, retaining the caller's order for display."""
    if isinstance(pairs, str):
        result = list(itertools.combinations(sorted(asm.parts), 2))
    else:
        result = []
        seen = set()
        for row in pairs:
            if len(row) != 2 or row[0] == row[1] or not all(p in asm.parts for p in row):
                raise CadError(
                    "E_PARAM_RANGE",
                    f"invalid part pair {row!r}",
                    "pair two different part names",
                    param="pairs",
                    allowed=sorted(asm.parts),
                )
            key = tuple(sorted(row))
            if key not in seen:
                result.append((row[0], row[1]))
                seen.add(key)
    if not result:
        raise CadError("E_PARAM_RANGE", "no part pairs", "supply two parts and at least one pair", param="pairs")
    return result


@dataclass(frozen=True)
class Clearance:
    pair: Pair
    gap: float
    overlap: float


def _measure(pair: Pair, placed: dict[str, Any], boxes: dict[str, np.ndarray], search: float) -> Clearance:
    a, b = pair
    left, right = placed[a], placed[b]
    x, y = boxes[a], boxes[b]
    overlap = 0.0
    # Surface distance alone misses a solid entirely contained in another.
    if np.all(x[0] < y[1]) and np.all(y[0] < x[1]):
        common = left ^ right
        if not common.is_empty():
            overlap = max(0.0, float(common.volume()))
    if overlap > 0:
        return Clearance(pair, 0.0, overlap)
    gap = left.min_gap(right, search)
    if gap >= search:
        # Manifold clips distances to its search radius. A diagonal of the joint
        # bounding box is an upper bound even for concave and disconnected parts.
        span = np.maximum(x[1], y[1]) - np.minimum(x[0], y[0])
        gap = left.min_gap(right, math.hypot(*span) + 1.0)
    return Clearance(pair, float(gap), 0.0)


class Scene:
    """Load each selected solid once and apply the kernel's forward kinematics for each sample."""

    def __init__(self, ctx: Ctx, asm: AsmModel, pairs: list[Pair], search: float = 2.0):
        self.asm = asm
        self.pairs = pairs
        self.search = search
        self.solids = {}
        self.tol = 0.0
        for name in sorted({p for pair in pairs for p in pair}):
            part = asm.part_model(name)
            mesh = ctx.load(part, "mesh")
            if part.kind == "brep":
                self.tol = max(self.tol, ctx.settings.tess_tol_mm)
            if mesh.provenance and mesh.provenance.tess:
                self.tol = max(self.tol, mesh.provenance.tess.get("tol_mm", 0.0))
            if mesh.manifold.is_empty():
                raise CadError("E_MODEL_INVALID", f"empty part {name}", "use solid parts", param="asm")
            self.solids[name] = mesh.manifold

    def measure(self, pose: Pose) -> list[Clearance]:
        frames = self.asm.pose(pose)
        placed = {k: solid.transform(frames[k][:3]) for k, solid in self.solids.items()}
        boxes = {k: np.asarray(m.bounding_box()).reshape(2, 3) for k, m in placed.items()}
        return [_measure(pair, placed, boxes, self.search) for pair in self.pairs]
