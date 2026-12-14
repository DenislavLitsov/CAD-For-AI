"""Pairwise solid clearance in assembly coordinates."""

from __future__ import annotations

import itertools
import math
from collections import deque
from dataclasses import dataclass
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.types import Pose
from cad_for_ai.kernel.asm import AsmModel
from cad_for_ai.lib.kin.tree import free_joints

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


# Maximum unresolved travel at a possible contact, in mm. Keep a hard cap so a
# difficult trajectory fails explicitly instead of returning a partial result.
RESOLUTION = 0.001
MAX_POSES = 20000


def keyframes(
    asm: AsmModel, joint: str | None, degrees: tuple | None, travel: tuple | None, path: list[Pose]
) -> list[dict[str, float]]:
    """Expand each keyframe independently from home. Interpolate only the independent coordinates."""
    free = free_joints(asm)
    if path:
        if joint is not None or degrees is not None or travel is not None:
            raise CadError("E_PARAM_CONFLICT", "path and joint range supplied", "pass path alone", param="path")
        if len(path) < 2:
            raise CadError("E_PARAM_RANGE", "a path needs two or more poses", "add an end pose", param="path")
    else:
        if joint is None:
            raise CadError("E_PARAM_MISSING", "no sweep specified", "pass joint or path", param="joint")
        if joint not in free:
            # Use the kernel's precise diagnostics for fixed, unknown and driven joints.
            asm.joint_values({joint: 0})
        link = free[joint]
        if (travel is not None and link.unit == "deg") or (degrees is not None and link.unit == "mm"):
            raise CadError("E_UNIT_DIMENSION", f"{joint} takes {link.unit}", f"pass range_{link.unit}")
        limits = degrees or travel or link.range
        if limits is None:
            raise CadError("E_PARAM_MISSING", f"{joint} has no range", f"pass range_{link.unit}")
        path = [{joint: value} for value in limits]
    frames = []
    for frame in path:
        values = asm.joint_values(frame)
        frames.append({k: values[k] for k in free})
    if all(frame == frames[0] for frame in frames):
        raise CadError("E_PARAM_RANGE", "no motion in sweep", "give at least two different poses")
    return frames


def _speeds(asm: AsmModel, part: str, a: dict[str, float], b: dict[str, float]) -> dict[str, float]:
    """Bound a point's travel per unit interval by summing joint speeds up the chain.

    Use a sphere around the part box, then enclose each downstream sphere about
    the next pivot. A slide can extend that radius by its furthest displacement.
    """
    parent = {j.child: j for j in asm.joints}
    lo, hi = map(np.asarray, asm.part_model(part).bbox())
    home = asm.placements[part]
    center = home[:3, :3] @ ((lo + hi) / 2) + home[:3, 3]
    radius = math.dist(lo, hi) / 2
    speeds = {}
    while part in parent:
        link = parent[part]
        name = link.name
        delta = abs(b[name] - a[name])
        if link.kind == "revolute":
            radius += math.dist(center, link.origin_mm)
            center = link.origin_mm
            speeds[name] = math.radians(delta) * radius
        elif link.kind == "prismatic":
            speeds[name] = delta
            radius += max(abs(a[name] - link.home), abs(b[name] - link.home))
        part = link.parent
    return speeds


def motion_bounds(asm: AsmModel, pairs: list[Pair], frames: list[dict[str, float]]) -> list[dict[Pair, float]]:
    """Relative speed bounds per segment. Rigid motion of a common ancestor cancels."""
    if 2 * len(frames) - 1 > MAX_POSES:
        raise _too_many()
    if len(pairs) * (len(frames) - 1) > 1_000_000:
        raise CadError("E_TOO_LARGE", "too many pair and segment combinations", "split the path or specify pairs")
    full = [asm.joint_values(frame) for frame in frames]
    bounds = []
    for a, b in itertools.pairwise(full):
        speeds = {p: _speeds(asm, p, a, b) for p in {name for pair in pairs for name in pair}}
        row = {}
        for x, y in pairs:
            left, right = speeds[x], speeds[y]
            row[x, y] = sum(left.get(k, 0) + right.get(k, 0) for k in left.keys() ^ right.keys())
        bounds.append(row)
    return bounds


@dataclass(frozen=True)
class Sample:
    t: float  # keyframe index plus fraction along its following segment
    pose: dict[str, float]
    values: list[Clearance]

    @property
    def closest(self) -> Clearance:
        return min(self.values, key=lambda v: (v.gap, -v.overlap))

    @property
    def gap(self) -> float:
        return self.closest.gap

    @property
    def overlap(self) -> float:
        return max(v.overlap for v in self.values)


def _too_many() -> CadError:
    return CadError("E_TOO_LARGE", f"sweep exceeds {MAX_POSES} poses", "split the range or select fewer pairs")


def gap_bound(samples: list[Sample], bounds: list[dict[Pair, float]]) -> float:
    """Conservative lower bound on the gap, possibly negative at unresolved contact.

    For a gap g anywhere in an interval, the two endpoint gaps sum to at most
    2*g + relative travel. Every interval lies inside a single keyframe segment.
    """
    return min(
        (x.gap + y.gap - (b.t - a.t) * bounds[int(a.t)][x.pair]) / 2
        for a, b in itertools.pairwise(samples)
        for x, y in zip(a.values, b.values)
    )


def sample_motion(
    ctx: Ctx,
    scene: Scene,
    frames: list[dict[str, float]],
    bounds: list[dict[Pair, float]],
    step: float,
    refine: bool,
    required: float,
) -> list[Sample]:
    """Sample the path, subdivide possible crossings, refine local minima and contact boundaries."""
    cache: dict[float, Sample] = {}
    last = len(frames) - 1
    free = free_joints(scene.asm)

    def evaluate(t: float) -> Sample:
        i = min(int(t), last - 1)
        alpha = t - i
        a, b = frames[i], frames[i + 1]
        pose = {k: (1 - alpha) * a[k] + alpha * b[k] for k in free}
        return Sample(t, pose, scene.measure(pose))

    def at(t: float) -> Sample:
        if t not in cache:
            ctx.check_cancel()
            if len(cache) >= MAX_POSES:
                raise _too_many()
            cache[t] = evaluate(t)
        return cache[t]

    grid = [0.0]
    for i, (a, b) in enumerate(itertools.pairwise(frames)):
        q0, q1 = scene.asm.joint_values(a), scene.asm.joint_values(b)
        steps = max(abs(q1[j.name] - q0[j.name]) / (step if j.unit == "deg" else 1.0) for j in scene.asm.joints)
        if not math.isfinite(steps) or len(grid) + max(2, math.ceil(steps)) > MAX_POSES:
            raise _too_many()
        count = max(2, math.ceil(steps))
        grid.extend(i + n / count for n in range(1, count + 1))
    cache.update(zip(grid, ctx.map(evaluate, grid)))

    # Check each pair separately, including pairs already touching. Persistent
    # contact has no positive lower bound. Probe it at a bounded finer spacing
    # and report an incomplete check if separation still cannot be established.
    best = min(s.gap for s in cache.values())
    pending = deque((a, b, 0) for a, b in itertools.pairwise(grid))
    extra = 512  # additional probes to improve positive minima or resolve grazing contact
    while pending:
        lo, hi, depth = pending.popleft()
        limits = bounds[int(lo)]
        probe = False
        necessary = False
        for x, y in zip(cache[lo].values, cache[hi].values):
            travel = (hi - lo) * limits[x.pair]
            if travel <= RESOLUTION or x.overlap or y.overlap:
                continue
            lower = (x.gap + y.gap - travel) / 2
            if x.gap == 0 or y.gap == 0:
                probe |= depth < 3
            elif lower <= 0 or (lower < required and best > required + RESOLUTION):
                necessary = True
                break
            elif (refine and lower < best - RESOLUTION) or lower < required <= best:
                probe = True
        if necessary or (probe and extra):
            if not necessary:
                extra -= 1
            mid = (lo + hi) / 2
            best = min(best, at(mid).gap)
            pending.extend(((lo, mid, depth + 1), (mid, hi, depth + 1)))

    if refine:
        ordered = sorted(cache.values(), key=lambda s: s.t)
        golden = (math.sqrt(5) - 1) / 2
        for a, mid, b in zip(ordered, ordered[1:], ordered[2:]):
            if mid.gap == 0 or mid.gap > min(a.gap, b.gap) or mid.gap >= max(a.gap, b.gap) - 1e-10:
                continue
            lo, hi = a.t, b.t
            for _ in range(35):
                left = hi - (hi - lo) * golden
                right = lo + (hi - lo) * golden
                if at(left).gap <= at(right).gap:
                    hi = right
                else:
                    lo = left
        # Bisect both entry and exit, including reverse sweeps.
        ordered = sorted(cache.values(), key=lambda s: s.t)
        for a, b in itertools.pairwise(ordered):
            if (a.gap == 0) == (b.gap == 0):
                continue
            lo, hi = a, b
            for _ in range(32):
                mid = at((lo.t + hi.t) / 2)
                if (lo.gap == 0) == (mid.gap == 0):
                    lo = mid
                else:
                    hi = mid
                if hi.t - lo.t <= 1e-7:
                    break
    return sorted(cache.values(), key=lambda s: s.t)
