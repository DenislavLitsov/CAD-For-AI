"""Pairwise solid clearance in assembly coordinates."""

from __future__ import annotations

import itertools
import math
from bisect import bisect_right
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
    depth: float = 0.0  # of the overlap in mm, measured when some depth counts as contact


# A large search radius can make the native triangle traversal nearly quadratic.
# These constants only affect the number of queries, never the accepted gap.
_DENSE = 250_000


def _contact_gap(gap: float, left: np.ndarray, right: np.ndarray, touch: Touch | None = None) -> float:
    """Absorb roundoff from rigid placement at a shared edge, well below the reported accuracy, and what the caller
    allows as contact."""
    if touch is not None and gap <= touch.depth:
        return 0.0
    if not 0 < gap <= 1e-9:
        return gap
    scale = max(float(np.max(np.abs(left))), float(np.max(np.abs(right))))
    # A rotating shared edge can drift a few representable coordinate steps
    # away from its fixed counterpart. Treating every such sample as a new
    # entry and exit makes persistent contact depend on native trig rounding.
    return 0.0 if gap <= 8 * math.ulp(scale) else gap


@dataclass
class Touch:
    """What counts as contact although it is a gap or shared volume. Parts read from files with 32-bit numbers and round
    parts made of facets stand a little apart where they touch, or share thin pieces: gaps and pieces up to `depth` mm,
    and larger films that are on average no thicker than what the parts share before they move (`film`, see
    Scene.settle)."""

    depth: float = 0.0
    film: float = 0.0

    def real(self, common: Any) -> tuple[float, float]:
        """(volume, largest depth) of the pieces of a shared solid that are no contact."""
        total = deepest = 0.0
        for piece in common.decompose():
            volume = float(piece.volume())
            if volume > 0 and _mean_depth(piece) > self.film and (depth := _width(piece)) > self.depth:
                total, deepest = total + volume, max(deepest, depth)
        return total, deepest


def _mean_depth(solid: Any) -> float:
    return 2.0 * float(solid.volume()) / max(float(solid.surface_area()), 1e-300)


def _width(solid: Any) -> float:
    """The least distance between two planes that hold a solid, along the normals of its largest faces."""
    mesh = solid.to_mesh64()
    points = np.asarray(mesh.vert_properties, dtype=np.float64)[:, :3]
    a, b, c = points[np.asarray(mesh.tri_verts, dtype=np.int64)].transpose(1, 0, 2)
    normals = np.cross(b - a, c - a)
    size = np.linalg.norm(normals, axis=1)
    largest = np.argsort(-size)[:64]
    along = points @ (normals[largest] / np.maximum(size[largest], 1e-300)[:, None]).T
    return float(np.ptp(along, axis=0).min())


def _measure(
    pair: Pair,
    placed: dict[str, Any],
    boxes: dict[str, np.ndarray],
    search: float,
    limit: float = math.inf,
    touch: Touch | None = None,
) -> Clearance:
    """Exact overlap and gap, capped only when a sweep has proved a larger gap irrelevant."""
    a, b = pair
    left, right = placed[a], placed[b]
    x, y = boxes[a], boxes[b]
    separation = np.maximum(y[0] - x[1], x[0] - y[1])
    # Surface distance alone misses a solid entirely contained in another.
    if np.all(separation < 0):
        common = left ^ right
        if not common.is_empty():
            overlap = float(common.volume())
            if overlap > 0:
                return Clearance(pair, 0.0, *(touch.real(common) if touch else (overlap,)))
    lower = math.hypot(*np.maximum(separation, 0))
    if lower >= limit:
        return Clearance(pair, limit, 0.0)
    # Even for disconnected solids a diagonal of the combined box bounds every
    # point pair. For a distant dense pair grow the excess above the box gap,
    # not the whole distance. The latter can include nearly every triangle.
    span = np.maximum(x[1], y[1]) - np.minimum(x[0], y[0])
    upper = min(limit, math.hypot(*span) + 1.0)
    if left.num_tri() * right.num_tri() < _DENSE:
        radius = min(search, upper)
        gap = left.min_gap(right, radius)
        if gap >= radius and radius < upper:
            gap = left.min_gap(right, upper)
        return Clearance(pair, _contact_gap(float(gap), x, y, touch), 0.0)
    scale = max(float(np.max(x[1] - x[0])), float(np.max(y[1] - y[0])))
    increment = max(scale / 256, math.ulp(lower))
    radius = min(upper, lower + min(search, increment))
    while True:
        gap = float(left.min_gap(right, radius))
        if gap < math.nextafter(radius, 0.0):
            return Clearance(pair, _contact_gap(gap, x, y, touch), 0.0)
        if radius >= upper:
            return Clearance(pair, upper, 0.0)
        increment = max(increment, 2 * (radius - lower))
        radius = min(upper, lower + increment)


class Scene:
    """Load each selected solid once and apply the kernel's forward kinematics for each sample."""

    def __init__(self, ctx: Ctx, asm: AsmModel, pairs: list[Pair], search: float = 2.0, touch: float = 0.0):
        self.asm = asm
        self.pairs = pairs
        self.search = search
        self.touch = Touch(touch) if touch > 0 else None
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
        self._cost = {pair: self.solids[pair[0]].num_tri() * self.solids[pair[1]].num_tri() for pair in pairs}
        self._order = sorted(pairs, key=self._cost.__getitem__)
        # One immutable snapshot per part and pair. Concurrent samples may replace
        # these hints, but can reuse a value only on an exact transform match.
        self._parts: dict[str, tuple[bytes, Any, np.ndarray]] = {}
        self._results: dict[Pair, tuple[bytes, bytes, Clearance, bool]] = {}

    def settle(self, pose: Pose) -> None:
        """Learn from the pose before the motion how thick a film is that the parts share where they rest on each other.
        It can hang together with a real overlap later, and only its mean depth, which stays the same while the parts
        slide, tells one from the other."""
        if self.touch is None:
            return
        frames = self.asm.pose(pose)
        for a, b in self.pairs:
            common = self.solids[a].transform(frames[a][:3]) ^ self.solids[b].transform(frames[b][:3])
            depths = [_mean_depth(piece) for piece in common.decompose() if piece.volume() > 0]
            self.touch.film = max([self.touch.film, *(1.01 * d for d in depths if d <= self.touch.depth)])

    def measure(
        self,
        pose: Pose,
        *,
        reach: dict[Pair, float] | None = None,
        lower: dict[Pair, float] | None = None,
        ceiling: float = math.inf,
    ) -> list[Clearance]:
        """Return exact pairs unless the motion sampler supplied conservative neighbor travel bounds."""
        frames = self.asm.pose(pose)
        placed = {}
        boxes = {}
        keys = {k: frames[k][:3].tobytes() for k in self.solids}
        for name, solid in self.solids.items():
            saved = self._parts.get(name)
            if saved is None or saved[0] != keys[name]:
                part = solid.transform(frames[name][:3])
                saved = keys[name], part, np.asarray(part.bounding_box()).reshape(2, 3)
                self._parts[name] = saved
            _, placed[name], boxes[name] = saved

        measured = {}
        best = ceiling
        for pair in self._order:
            a, b = pair
            limit = math.inf
            if reach is not None and self._cost[pair] >= _DENSE:
                # If a gap exceeds B + travel, it cannot beat this pose's known
                # minimum B. With any neighbor gap >= the global best, the interval
                # lower bound (gap + neighbor - travel) / 2 cannot beat it either.
                # The padding excludes ties. All contacts and overlaps stay exact.
                limit = best + reach[pair] + RESOLUTION
            prior = self._results.get(pair)
            if prior and prior[:2] == (keys[a], keys[b]) and (prior[3] or prior[2].gap >= limit):
                result = prior[2]
            elif lower is not None and lower[pair] >= limit:
                result = Clearance(pair, lower[pair], 0.0)
            else:
                # Leave slack for a slightly different closest gap at the next pose.
                cutoff = limit + 10 * RESOLUTION
                result = _measure(pair, placed, boxes, self.search, cutoff, self.touch)
                self._results[pair] = keys[a], keys[b], result, result.gap < cutoff
            measured[pair] = result
            best = min(best, result.gap)
        return [measured[pair] for pair in self.pairs]


# Maximum unresolved travel at a possible contact, in mm. Keep a hard cap so a
# difficult trajectory fails explicitly instead of returning a partial result.
RESOLUTION = 0.001
MAX_POSES = 20000
# Poses that a contact step may ask for. Parts of some metres get longer steps then, and no error.
CONTACT_POSES = 4000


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
        axes = link.coordinates()
        # A rebased planar or cylindrical joint rotates about the translated home pivot.
        if link.homes:
            for axis in axes:
                if axis.kind == "prismatic":
                    center = np.asarray(center) - np.asarray(axis.axis) * axis.home
        for axis in reversed(axes):
            name = axis.name
            delta = abs(b[name] - a[name])
            if axis.kind == "revolute":
                radius += math.dist(center, axis.origin_mm)
                center = axis.origin_mm
                speeds[name] = math.radians(delta) * radius
            elif axis.kind == "prismatic":
                speeds[name] = delta
                origin = 0.0 if link.homes else axis.home
                radius += max(abs(a[name] - origin), abs(b[name] - origin))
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

    @property
    def depth(self) -> float:
        return max(v.depth for v in self.values)


def _too_many() -> CadError:
    return CadError("E_TOO_LARGE", f"sweep exceeds {MAX_POSES} poses", "split the range or select fewer pairs")


@dataclass(frozen=True)
class Coverage:
    """Motion remaining between samples, including the weakest undecided interval."""

    lower: float
    travel: float
    widest: list[float]
    unresolved: int
    review: tuple[Sample, Sample, Pair, float] | None


def coverage(samples: list[Sample], bounds: list[dict[Pair, float]], required: float) -> Coverage:
    """Bound the mesh gap and retain one replayable interval instead of a table of every sample.

    For a gap g anywhere in an interval, the two endpoint gaps sum to at most
    2*g + relative travel. Every interval lies inside a single keyframe segment.
    """
    lowest = weakest = math.inf
    widest = [0.0] * len(bounds)
    maximum = 0.0
    unresolved = 0
    review = None
    for a, b in itertools.pairwise(samples):
        i = int(a.t)
        dt = b.t - a.t
        widest[i] = max(widest[i], dt)
        pending = False
        for x, y in zip(a.values, b.values):
            travel = dt * bounds[i][x.pair]
            maximum = max(maximum, travel)
            lower = (x.gap + y.gap - travel) / 2
            lowest = min(lowest, lower)
            # A known violation is already demonstrated by an endpoint. Only
            # count gaps that look acceptable at both ends but could dip below
            # the threshold. Count each time interval once even for many pairs.
            if lower < required <= min(x.gap, y.gap) and not (x.overlap or y.overlap):
                pending = True
                # Prefer the earliest of effectively tied intervals. Uniform
                # subdivision of a contact can differ by one floating point bit.
                if lower < weakest and not math.isclose(lower, weakest, rel_tol=1e-12, abs_tol=1e-14):
                    weakest = lower
                    review = a, b, x.pair, travel
        unresolved += int(pending)
    return Coverage(lowest, maximum, widest, unresolved, review)


def gap_bound(samples: list[Sample], bounds: list[dict[Pair, float]]) -> float:
    """Conservative mesh lower bound. Negative means possible interpenetration."""
    return coverage(samples, bounds, 0.0).lower


def maximum_steps(asm: AsmModel, frames: list[dict[str, float]], widest: list[float]) -> dict[str, float]:
    """Largest final increment of any joint, including a driven or geared output.

    Each joint varies linearly within a keyframe interval, so multiplying its
    full change by the widest sampled fraction is sufficient for that segment.
    """
    steps: dict[str, float] = {}
    values = (asm.joint_values(frame) for frame in frames)
    for (a, b), width in zip(itertools.pairwise(values), widest):
        for joint in asm.coordinate_joints():
            if joint.kind == "fixed":
                continue
            key = "max_step_" + joint.unit
            delta = abs(b[joint.name] - a[joint.name]) * width
            steps[key] = max(steps.get(key, 0.0), delta)
    return steps


def sample_motion(
    ctx: Ctx,
    scene: Scene,
    frames: list[dict[str, float]],
    bounds: list[dict[Pair, float]],
    step: float,
    refine: bool,
    required: float,
    step_mm: float = 1.0,
    max_relative_step_mm: float | None = None,
    contact_step_mm: float | None = None,
) -> list[Sample]:
    """Sample the path, subdivide possible crossings, refine local minima and contact boundaries.

    Where the parts keep touching, or stand closer than they move between two samples, no gap rules out an overlap in
    between. By default contact is halved three times and a small gap down to RESOLUTION. contact_step_mm is for those
    who look for an overlap and not for the smallest gap: both are halved until the relative travel is no longer than
    that, so what is thicker, both parts together, cannot pass between two samples. Spare probes go on from there, and
    what a gap has ruled out is left alone."""
    cache: dict[float, Sample] = {}
    last = len(frames) - 1
    free = free_joints(scene.asm)
    # A neighbor of any sample lies at most one original grid step away.
    # Midpoint insertion gives a sharper bound from the two neighbors it splits.
    reach = {pair: 0.0 for pair in scene.pairs}

    def evaluate(t: float, neighbors: tuple[Sample, Sample] | None = None) -> Sample:
        i = min(int(t), last - 1)
        alpha = t - i
        a, b = frames[i], frames[i + 1]
        pose = {k: (1 - alpha) * a[k] + alpha * b[k] for k in free}
        if neighbors is None:
            return Sample(t, pose, scene.measure(pose, reach=reach))
        left, right = neighbors
        travel = max(t - left.t, right.t - t)
        local = {pair: travel * bounds[i][pair] for pair in scene.pairs}
        # A separated pair cannot close faster than the relative speed bound.
        # Even when an endpoint has only a lower bound this remains conservative.
        lower = {
            x.pair: max(x.gap - (t - left.t) * bounds[i][x.pair], y.gap - (right.t - t) * bounds[i][x.pair])
            for x, y in zip(left.values, right.values)
        }
        # The nearest pair at each endpoint was measured exactly. Its travel
        # also bounds the gap from above, even if a different pair wins here.
        x, y = left.closest, right.closest
        ceiling = min(x.gap + (t - left.t) * bounds[i][x.pair], y.gap + (right.t - t) * bounds[i][y.pair])
        return Sample(t, pose, scene.measure(pose, reach=local, lower=lower, ceiling=ceiling))

    def at(t: float, neighbors: tuple[Sample, Sample] | None = None) -> Sample:
        if t not in cache:
            ctx.check_cancel()
            if len(cache) >= MAX_POSES:
                raise _too_many()
            if neighbors is None:
                # Refinement is bracketed by the adaptive mesh, which always
                # contains every keyframe and never straddles a joint-rate change.
                pos = bisect_right(refinement_grid, t)
                neighbors = cache[refinement_grid[pos - 1]], cache[refinement_grid[pos]]
                refinement_grid.insert(pos, t)
            cache[t] = evaluate(t, neighbors)
        return cache[t]

    def least(a: Sample, b: Sample) -> float:
        """The smallest gap that is possible between two neighboring samples."""
        travel = {pair: (b.t - a.t) * speed for pair, speed in bounds[int(a.t)].items()}
        return min((x.gap + y.gap - travel[x.pair]) / 2 for x, y in zip(a.values, b.values))

    grid = [0.0]
    for i, (a, b) in enumerate(itertools.pairwise(frames)):
        q0, q1 = scene.asm.joint_values(a), scene.asm.joint_values(b)
        steps = max(
            abs(q1[j.name] - q0[j.name]) / (step if j.unit == "deg" else step_mm) for j in scene.asm.coordinate_joints()
        )
        if max_relative_step_mm is not None:
            # A degree at a long lever arm, or two moving parts approaching each
            # other, can move much farther than any one slide. Include the full
            # relative speed even on a surface that is already touching.
            speed = max(bounds[i][pair] for pair in scene.pairs)
            steps = max(steps, speed / max_relative_step_mm)
        if not math.isfinite(steps) or len(grid) + max(2, math.ceil(steps)) > MAX_POSES:
            raise _too_many()
        count = max(2, math.ceil(steps))
        grid.extend(i + n / count for n in range(1, count + 1))
        for pair in scene.pairs:
            reach[pair] = max(reach[pair], bounds[i][pair] / count)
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
            # Who looks for an overlap wants the first one, which can come before the one at the end.
            if travel <= RESOLUTION or x.overlap or (y.overlap and contact_step_mm is None):
                continue
            lower = (x.gap + y.gap - travel) / 2
            if contact_step_mm is not None:
                if lower <= 0:
                    necessary |= travel > contact_step_mm and len(cache) < CONTACT_POSES
                    probe |= depth < 3 or max(x.gap, y.gap) > 0
            elif x.gap == 0 or y.gap == 0:
                # Landing exactly on one edge of a short collision window is
                # different from sliding along a surface. If the other end is
                # clearly separated and travel permits penetration, keep
                # subdividing. Restart the bounded contact probes here in case
                # the midpoint lands exactly on the opposite edge.
                if max(x.gap, y.gap) > RESOLUTION and lower < 0:
                    necessary = True
                    depth = 0
                    break
                probe |= depth < 3
            elif lower <= 0 or (lower < required and best > required + RESOLUTION):
                necessary = True
            elif (refine and lower < best - RESOLUTION) or lower < required <= best:
                probe = True
        if necessary or (probe and extra):
            if not necessary:
                extra -= 1
            mid = (lo + hi) / 2
            best = min(best, at(mid, (cache[lo], cache[hi])).gap)
            pending.extend(((lo, mid, depth + 1), (mid, hi, depth + 1)))

    if refine:
        ordered = sorted(cache.values(), key=lambda s: s.t)
        refinement_grid = [sample.t for sample in ordered]
        golden = (math.sqrt(5) - 1) / 2
        minima = zip(ordered, ordered[1:], ordered[2:]) if contact_step_mm is None else ()
        for a, mid, b in minima:
            if mid.gap == 0 or mid.gap > min(a.gap, b.gap) or mid.gap >= max(a.gap, b.gap) - 1e-10:
                continue
            if min(least(a, mid), least(mid, b)) > max(best, required):
                continue  # the smallest gap lies elsewhere, often where the parts touch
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
            # A part can slide on its guide before hitting a stop. The gap then
            # stays zero through the transition to a positive shared volume.
            for predicate in (_in_contact, _penetrating):
                initial = predicate(a)
                if initial == predicate(b):
                    continue
                lo, hi = a, b
                for _ in range(32):
                    mid = at((lo.t + hi.t) / 2)
                    if initial == predicate(mid):
                        lo = mid
                    else:
                        hi = mid
                    if hi.t - lo.t <= 1e-7:
                        break
    return sorted(cache.values(), key=lambda s: s.t)


def onset(samples: list[Sample], touch: float = 0.0) -> float | None:
    """The t at which the first overlap begins, None without one. Where a depth of `touch` counts as contact, the first
    sample that counts lies a little past it. The depth grows evenly with the motion, for a face, an edge and a corner
    alike, so two samples lead back to its start."""
    overlap = [s for s in samples if s.overlap > 0]
    if not overlap:
        return None
    first = overlap[0]
    later = next((s for s in overlap if s.depth > 2 * first.depth), None)
    if first is samples[0] or later is None or not 0 < first.depth < 2 * touch:
        return first.t
    return max(0.0, first.t - first.depth * (later.t - first.t) / (later.depth - first.depth))


def _in_contact(sample: Sample) -> bool:
    return sample.gap == 0


def _penetrating(sample: Sample) -> bool:
    return sample.overlap > 0
