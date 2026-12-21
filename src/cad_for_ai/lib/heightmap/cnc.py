"""3-axis machining analysis (check.cnc): tool access per setup, inner radii, pockets, thin walls and drilled holes.

Setups are tool directions (spindle to tip, section 2.5 rule 7: "-z" points down from above).
- **Access** (`access`): area-weighted surface samples; a sample is reached by a setup when it faces the tool (or is
  parallel to it, the tool's flank) and the ray from it towards the spindle leaves the part (visibility.reached,
  parallel="test"). Stock faces (on the model's bounding box, facing out) need no machining. The inaccessible area
  is every other sample no setup reaches (8.11: "surface reached from no setup"), so adding a setup can only lower
  it: a T-slot from -z gives its ceiling under the lips, the floor under them and the slot's side walls. Exact for
  whole faces; where reach changes inside a triangle the error is within visibility.boundary_area.
- **Inner radii and narrow gaps** (`corners`): on every depth slice (depth.py), closing(U, r) - U is the material a
  tool of radius r leaves (a sharp 90 deg corner leaves r^2 (1 - pi/4) per section, a corner of radius rc
  (r^2 - rc^2)(1 - pi/4)); round holes filled whole are drilled and left out. min_inner_radius_mm is the largest r
  that leaves no residue in any slice of any setup (bisection), null when the part has no inner corner.
- **Pockets** (`pockets`): enclosed openings of U tracked down the stack; depth = from the band where one opens to
  the band where it ends (exact for prismatic parts), width = 2 x the smallest inscribed radius; round holes are
  drilled and checked as holes instead.
- **Holes** (`hole_report`): measure.features' holes against the jobber-drill series (DIN 338 / ISO 235: 0.1 mm
  steps from 1 to 13 mm, 0.5 mm steps to 20 mm) and the drills of the tool list; deep when depth > 10 x d.
- **Thin walls**: exact rays across the walls from every face (lib/printcheck/sls.walls, as check.sls), so thin
  floors count too.
- **Corner findings** (`corners`, `corner_radius`): residue pieces of a tool of the corner limit radius, each with
  the largest radius that clears that corner alone (bisection on its slice, clipped around the corner).

Fixtures: `pocket_block` (a block with a rectangular pocket, optionally with corner radii) and `t_slot` (a block
with a T-slot along x).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import manifold3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.fixtures import fixture, sagitta_segments
from cad_for_ai.lib.heightmap import depth as dm
from cad_for_ai.lib.heightmap import visibility as vis
from cad_for_ai.lib.printcheck.cluster import Spot

if TYPE_CHECKING:
    from cad_for_ai.kernel.mesh import MeshModel

__all__ = [
    "DEEP_HOLE_RATIO",
    "MILLING_TYPES",
    "Access",
    "CncReport",
    "Pocket",
    "Tool",
    "access",
    "analyse_cnc",
    "corner_radius",
    "corners",
    "drill_reach",
    "hole_report",
    "inner_radius",
    "is_standard_drill",
    "nearest_drill",
    "parse_setups",
    "pockets",
    "travel",
]

MILLING_TYPES = ("endmill", "ballmill", "bullnose")
DEEP_HOLE_RATIO = 10.0  # depth / d above this is a deep hole (jobber drills reach about 10 x d)
DRILL_MATCH_MM = 0.01  # a hole within this of a drill size is drilled with it
SHARP_MM = 0.005  # an inner radius below this is a sharp corner (reported 0)
CELL_MM = 1.0  # inaccessible samples are gathered per cell before clustering
MAX_ACCESS_SAMPLES = 60_000


@dataclass(frozen=True)
class Tool:
    """A cutting tool from a tool profile."""

    ref: str
    type: str
    d_mm: float
    flute_length_mm: float | None = None

    @property
    def r_mm(self) -> float:
        return self.d_mm / 2.0


@dataclass(frozen=True)
class Pocket:
    """An enclosed pocket: depth, narrowest width, their ratio and the floor centre (model frame)."""

    depth_mm: float
    width_mm: float
    at: tuple[float, float, float]
    z_mm: tuple[float, float]

    @property
    def ratio(self) -> float:
        return self.depth_mm / self.width_mm if self.width_mm > 0 else math.inf


@dataclass
class Access:
    """Inaccessible surface: total area, one spot per cell and face (size = area), sample count."""

    area_mm2: float = 0.0
    spots: list[Spot] = field(default_factory=list)
    samples: int = 0
    bound_mm2: float = 0.0  # error bound of area_mm2 (visibility.boundary_area)


@dataclass
class CncReport:
    """Everything check.cnc reports: metrics by name and spots per finding kind."""

    metrics: dict[str, Any] = field(default_factory=dict)
    spots: dict[str, list[Spot]] = field(default_factory=dict)
    accuracy: dict[str, float] = field(default_factory=dict)


# --- setups and tools ------------------------------------------------------------------------------------------------


def parse_setups(setups: Sequence[Any]) -> list[np.ndarray]:
    """Unit tool directions from tokens (+x -x +y -y +z -z), vector strings ("0,0,-1") or vectors; E_PARAM_TYPE
    naming the bad entry."""
    if not setups:
        raise CadError(
            "E_PARAM_RANGE", "setups is empty", 'pass at least one tool direction, e.g. ["-z"]', param="setups"
        )
    out = []
    for item in setups:
        try:
            out.append(vis.direction(item))
        except (ValueError, TypeError) as exc:
            raise CadError(
                "E_PARAM_TYPE",
                f"setups: {item!r} is not a tool direction",
                'use tokens +x -x +y -y +z -z or vector strings such as "0,0,-1"',
                param="setups",
                retry={"setups": ["-z"]},
            ) from exc
    return out


def travel(
    mesh: MeshModel,
    directions: list[np.ndarray],
    capacity: Sequence[float] | None,
    stock_mm: float = 0,
    reserve_mm: Sequence[float] = (0, 0, 0),
) -> tuple[dict, list[tuple]]:
    """Compare every requested setup with machine travel in its spindle frame."""
    from cad_for_ai.kernel.bed import bed_fit_report

    if capacity is not None and (
        not isinstance(capacity, (list, tuple))
        or len(capacity) != 3
        or any(type(v) not in (int, float) or not np.isfinite(v) or v <= 0 for v in capacity)
    ):
        raise CadError(
            "E_PROFILE_INVALID", "Invalid machine travel.", "Set travel_mm to three positive lengths.", param="machine"
        )
    if any(v < 0 for v in reserve_mm):
        raise CadError(
            "E_PARAM_RANGE",
            "Negative travel reserve.",
            "Use nonnegative amounts in X, Y, Z.",
            param="fixture_reserve_mm",
        )
    # Padding is measured in the machine frame. A turn in that frame
    # rotates the part only. Do not rotate the fixture reservation.
    padding = [2 * stock_mm + value for value in reserve_mm]
    if not all(math.isfinite(v) for v in padding):
        raise CadError(
            "E_PARAM_RANGE",
            "Stock and reserve exceed numeric range.",
            "Check the supplied lengths.",
            param="stock_allowance_mm",
        )
    usable = None if capacity is None else [max(0.0, c - p) for c, p in zip(capacity, padding)]
    points = mesh.arrays()[0]
    rows = []
    issues = []
    for i, direction in enumerate(directions, 1):
        rotated = points @ dm.rotation_to_minus_z(direction).T
        size = np.ptp(rotated, axis=0)
        turn = fits = current = None
        if capacity is not None and usable is not None:
            if min(usable) <= 0:
                current = False
            else:
                current, turn, _ = bed_fit_report(rotated, float(size[2]), usable)
            fits = turn is not None
            if not fits:
                # Depth is invariant under a spindle-axis turn. Report that
                # limit first when it alone would rule out the requested setup.
                axis = 2 if size[2] > usable[2] + 1e-9 else int(np.argmax(size - np.asarray(usable)))
                tip = tuple(float(v) for v in points[rotated[:, axis].argmax()])
                issues.append((i, tip, float(size[axis] + padding[axis]), float(capacity[axis])))
        rows.append([i, direction.tolist(), size.tolist(), current, turn, fits])
    return {
        "travel_mm": list(capacity) if capacity is not None else None,
        "usable_travel_mm": usable,
        "stock_allowance_mm": stock_mm,
        "fixture_reserve_mm": list(reserve_mm),
        "fits_travel": not issues if capacity is not None else None,
        "setup_travel": {"cols": ["setup", "direction", "size_mm", "fits_at_zero", "turn_deg", "fits"], "rows": rows},
    }, issues


def tools_from_profiles(profiles: Sequence[tuple[str, Mapping[str, Any]]]) -> list[Tool]:
    """Tool records from (ref, profile data) pairs."""
    out = []
    for ref, data in profiles:
        flute = data.get("flute_length_mm")
        for key in ("d_mm", "flute_length_mm", "length_mm"):
            size = data.get(key)
            if size is None and key != "d_mm":
                continue
            if type(size) not in (int, float) or not math.isfinite(size) or size <= 0:
                raise CadError(
                    "E_PROFILE_INVALID", f"{ref} has invalid {key}.", "Use a positive length in mm.", param="tools"
                )
        if flute is not None and data.get("length_mm") is not None and flute > data["length_mm"]:
            raise CadError(
                "E_PROFILE_INVALID",
                f"{ref} has flutes longer than the tool.",
                "Check flute_length_mm and length_mm.",
                param="tools",
            )
        out.append(
            Tool(
                ref=str(ref),
                type=str(data.get("type", "endmill")),
                d_mm=float(data["d_mm"]),
                flute_length_mm=None if flute is None else float(flute),
            )
        )
    return out


def nearest_drill(d_mm: float, drills: Sequence[Tool] = ()) -> float | None:
    """The size nearest d_mm (ties: the larger) among the jobber series and the listed drills; below 1 mm only
    listed drills count (None without one)."""
    d = float(d_mm)
    listed = [float(t.d_mm) for t in drills if t.type == "drill"]
    sizes = listed if d < 1.0 - 1e-9 else [k / 10.0 for k in range(10, 131)] + [k / 2.0 for k in range(27, 41)] + listed
    if not sizes:
        return None
    return float(min(sizes, key=lambda x: (abs(x - d), -x)))


def is_standard_drill(d_mm: float) -> bool:
    """A jobber-drill size of the DIN 338 / ISO 235 series: 0.1 mm steps from 1.0 to 13.0 mm, 0.5 mm steps to 20."""
    d = float(d_mm)
    if 1.0 - 1e-9 <= d <= 13.0 + 1e-9:
        return abs(d * 10.0 - round(d * 10.0)) <= DRILL_MATCH_MM * 10.0 + 1e-9
    if 13.0 < d <= 20.0 + 1e-9:
        return abs(d * 2.0 - round(d * 2.0)) <= DRILL_MATCH_MM * 2.0 + 1e-9
    return False


# --- access ----------------------------------------------------------------------------------------------------------


def stock_mask(model: MeshModel, samples: vis.Samples) -> np.ndarray:
    """Samples on the bounding box's faces whose normal points out of that face (within 1 deg): stock surface."""
    lo, hi = (np.asarray(c, dtype=np.float64) for c in model.bbox())
    tol = 1e-6 * max(float(np.linalg.norm(hi - lo)), 1.0)
    cos1 = math.cos(math.radians(1.0))
    out = np.zeros(len(samples), dtype=bool)
    for axis in range(3):
        n = samples.normals[:, axis]
        p = samples.pts[:, axis]
        out |= (p >= hi[axis] - tol) & (n >= cos1)
        out |= (p <= lo[axis] + tol) & (n <= -cos1)
    return out


def access(
    model: MeshModel, dirs: Sequence[np.ndarray], *, max_samples: int = MAX_ACCESS_SAMPLES
) -> tuple[Access, vis.Samples]:
    """The inaccessible area (see the module doc), its error bound and its spots, per CELL_MM cell and face: size =
    area, at = the sample nearest the cell's area-weighted centre, data label = the face label."""
    samples = vis.surface_points(model, max_samples=max_samples)
    out = Access(samples=len(samples))
    if len(samples) == 0:
        return out, samples
    reached = np.zeros(len(samples), dtype=bool)
    for d in dirs:
        reached |= vis.reached(model, samples, d, parallel="test", mask=~reached)
    counted = ~reached & ~stock_mask(model, samples)
    out.area_mm2 = float(samples.area[counted].sum())
    out.bound_mm2 = vis.boundary_area(samples, counted)
    if counted.any():
        out.spots = vis.cell_spots(samples, np.flatnonzero(counted), CELL_MM)
    return out, samples


# --- depth stacks: corners, inner radius, pockets ----------------------------------------------------------------------


@dataclass
class SetupStack:
    """One setup's depth stack and its rotation (model -> frame where the tool points -z)."""

    d: np.ndarray
    rot: np.ndarray
    stack: dm.DepthStack

    def to_model(self, p: Sequence[float]) -> tuple[float, float, float]:
        q = self.rot.T @ np.asarray(p, dtype=np.float64)
        return (float(q[0]), float(q[1]), float(q[2]))


def setup_stacks(model: MeshModel, dirs: Sequence[np.ndarray], max_slices: int = dm.MAX_SLICES) -> list[SetupStack]:
    """The depth stack of every setup."""
    out = []
    for d in dirs:
        framed, rot = dm.oriented(model, d)
        out.append(SetupStack(d=np.asarray(d, dtype=np.float64), rot=rot, stack=dm.depth_stack(framed, max_slices)))
    return out


def _nearest_vertex(u: manifold3d.CrossSection, c: tuple[float, float]) -> tuple[float, float]:
    best, dist = c, math.inf
    for poly in u.to_polygons():
        p = np.asarray(poly, dtype=np.float64)
        if len(p) == 0:
            continue
        d = np.linalg.norm(p - np.asarray(c), axis=1)
        i = int(np.argmin(d))
        if float(d[i]) < dist:
            best, dist = (float(p[i, 0]), float(p[i, 1])), float(d[i])
    return best


def corners(stacks: Sequence[SetupStack], tool_r_mm: float) -> list[Spot]:
    """One spot per residue piece per slice of a tool of radius tool_r_mm (model frame, at the nearest section
    vertex): size = the piece's area (mm2 per section); data: the setup, the slice and the vertex (corner_radius)."""
    spots: list[Spot] = []
    for si, st in enumerate(stacks):
        s = st.stack
        cache: dict[str, list[dm.Piece]] = {}
        for k in range(len(s)):
            key = s.keys[k]
            if key not in cache:
                cache[key] = [p for p in dm.residue(s.union[k], tool_r_mm) if not p.round_hole]
            for piece in cache[key]:
                x, y = _nearest_vertex(s.union[k], piece.centroid)
                at = st.to_model((x, y, float(s.z[k])))
                spots.append(Spot(*at, piece.area, value=piece.area, data={"setup": si, "k": k, "xy": (x, y)}))
    return spots


def corner_radius(stacks: Sequence[SetupStack], spot: Spot, tool_r_mm: float, rel_tol: float = 1e-3) -> float | None:
    """The largest tool radius (bisection, up to tool_r_mm) that leaves no residue at one corner found by
    `corners`: its slice clipped to a window of 3 tool radii around the corner vertex, residue counted within 1.5
    tool radii of it (the window's own corners lie farther). 0 for a corner sharper than SHARP_MM."""
    data = spot.data or {}
    if "setup" not in data or "k" not in data:
        return None
    u = stacks[int(data["setup"])].stack.union[int(data["k"])]
    x, y = (float(c) for c in data["xy"])
    half = 3.0 * tool_r_mm + 1e-3
    window = manifold3d.CrossSection.square((2.0 * half, 2.0 * half), center=True).translate((x, y))
    local = u ^ window
    drilled = dm.round_holes(u)
    reach = 1.5 * tool_r_mm

    def left(r: float) -> bool:
        chord = max(1e-4, 1e-4 * r)
        return any(
            not p.round_hole and math.dist(p.centroid, (x, y)) <= reach
            for p in dm.residue(local, r, drilled=drilled, chord_mm=chord)
        )

    if not left(tool_r_mm):
        return float(tool_r_mm)
    if left(SHARP_MM):
        return 0.0
    lo, hi = SHARP_MM, float(tool_r_mm)
    while hi - lo > max(rel_tol * lo, 1e-4):
        mid = (lo + hi) / 2.0
        if left(mid):
            hi = mid
        else:
            lo = mid
    return lo


def _any_residue(slices: Sequence[tuple[manifold3d.CrossSection, list[dm.HoleInfo]]], r: float) -> bool:
    chord = max(1e-4, 1e-4 * r)
    for u, drilled in slices:
        if any(not p.round_hole for p in dm.residue(u, r, drilled=drilled, chord_mm=chord)):
            return True
    return False


def inner_radius(stacks: Sequence[SetupStack], rel_tol: float = 1e-3) -> tuple[float | None, float]:
    """(min inner radius, its bisection bracket): the largest tool radius that leaves no residue in any slice;
    None when even half the largest section extent leaves none (no inner corner); 0 below SHARP_MM. Bisection
    until the bracket is below rel_tol x the radius (at least 1e-4 mm)."""
    extent = 0.0
    for st in stacks:
        for u in st.stack.union:
            if not u.is_empty():
                b = u.bounds()
                extent = max(extent, b[2] - b[0], b[3] - b[1])
    if extent <= 0:
        return None, 0.0
    slices = [
        (st.stack.union[k], dm.round_holes(st.stack.union[k])) for st in stacks for k in dm.unique_unions(st.stack)
    ]
    hi = extent / 2.0
    if not _any_residue(slices, hi):
        return None, 0.0
    if _any_residue(slices, SHARP_MM):
        return 0.0, SHARP_MM
    lo = SHARP_MM
    while hi - lo > max(rel_tol * lo, 1e-4):
        mid = (lo + hi) / 2.0
        if _any_residue(slices, mid):
            hi = mid
        else:
            lo = mid
    return lo, hi - lo


def pockets(stacks: Sequence[SetupStack]) -> list[Pocket]:
    """Enclosed pockets of every setup (round holes excluded), deepest ratio first."""
    out: list[Pocket] = []
    for st in stacks:
        s = st.stack
        chains: list[dict[str, Any]] = []
        active: list[dict[str, Any]] = []
        for k in range(len(s)):
            found = dm.holes(s.union[k])
            nxt = []
            for h in found:
                owner = next((c for c in active if dm.point_in(c["last"].contour, h.centroid)), None)
                if owner is None:
                    owner = {"first": k, "min_r": h.inscribed_r, "round": h.round, "last": h, "last_k": k}
                    chains.append(owner)
                owner["min_r"] = min(owner["min_r"], h.inscribed_r)
                owner["round"] = owner["round"] and h.round
                owner["last"], owner["last_k"] = h, k
                nxt.append(owner)
            active = nxt
        for c in chains:
            if c["round"]:
                continue
            top, floor = float(s.hi[c["first"]]), float(s.lo[c["last_k"]])
            cx, cy = c["last"].centroid
            out.append(Pocket(top - floor, 2.0 * c["min_r"], st.to_model((cx, cy, floor)), (floor, top)))
    out.sort(key=lambda p: (-p.ratio, p.at))
    return out


# --- holes -------------------------------------------------------------------------------------------------------------


def drill_reach(table: Mapping[str, Any], drills: Sequence[Tool], extra_mm: float = 0) -> dict[str, Any]:
    """Compare recognised depths to the longest matching listed flute.

    A known sufficient tool settles reach even when a second match omits its
    length. A short known tool cannot rule out an unspecified alternative.
    """
    rows = []
    for row in table["rows"]:
        record = dict(zip(table["cols"], row))
        d, depth = record.get("d_mm"), record.get("depth_mm")
        matches = [t for t in drills if d is not None and abs(t.d_mm - d) <= DRILL_MATCH_MM + 1e-9]
        best = max(matches, key=lambda t: t.flute_length_mm or 0, default=None)
        length = best.flute_length_mm if best else None
        margin = length - depth - extra_mm if length is not None and depth is not None else None
        if margin is not None and abs(margin) < 1e-9:
            margin = 0.0
        if d is None:
            status = "unknown_diameter"
        elif not matches:
            status = "unlisted"
        elif depth is None:
            status = "unknown_depth"
        elif margin is not None and margin >= -1e-9:
            status = "fits"
        elif any(t.flute_length_mm is None for t in matches):
            status = "unknown_length"
        else:
            status = "short"
        rows.append([record.get("ref"), d, depth, best.ref if best else None, length, margin, status])
    return {
        "cols": ["ref", "d_mm", "depth_mm", "tool", "flute_length_mm", "margin_mm", "status"],
        "rows": rows,
    }


def hole_report(table: Mapping[str, Any] | None, drills: Sequence[Tool]) -> dict[str, Any]:
    """Deep holes and holes of no standard or listed drill size from a measure.features holes table."""
    out: dict[str, Any] = {"holes": 0, "deep": [], "nonstandard": []}
    if not table:
        return out
    cols = list(table.get("cols") or [])
    rows = list(table.get("rows") or [])

    def col(row: Sequence[Any], name: str) -> Any:
        return row[cols.index(name)] if name in cols and cols.index(name) < len(row) else None

    sizes = [t.d_mm for t in drills]
    for row in rows:
        d = col(row, "d_mm")
        if d is None:
            continue
        d = float(d)
        out["holes"] += 1
        ref = col(row, "ref")
        depth = col(row, "depth_mm")
        item = {"ref": ref, "d_mm": d, "depth_mm": None if depth is None else float(depth)}
        if depth is not None and float(depth) > DEEP_HOLE_RATIO * d:
            out["deep"].append(item)
        listed = any(abs(d - s) <= DRILL_MATCH_MM + 1e-9 for s in sizes)
        if not listed and not is_standard_drill(d) and d <= 20.0 + 1e-9:
            out["nonstandard"].append(item)
    return out


# --- the whole analysis ------------------------------------------------------------------------------------------------


def analyse_cnc(
    model: MeshModel,
    dirs: Sequence[np.ndarray],
    tool_r_mm: float,
    *,
    max_ratio: float,
    tick: Callable[[float, str], None] | None = None,
) -> CncReport:
    """Access, corners (residue of a tool of radius tool_r_mm: the corner limit), inner radius and pockets of a model
    (walls and holes are added by the op); metrics also keep the depth stacks ("stacks") for corner_radius."""
    rep = CncReport()
    acc, _ = access(model, dirs)
    rep.metrics["inaccessible_area_mm2"] = acc.area_mm2
    rep.spots["inaccessible"] = acc.spots
    rep.accuracy["inaccessible_area_mm2"] = acc.bound_mm2
    if tick is not None:
        tick(0.4, "access")
    stacks = setup_stacks(model, dirs)
    rep.spots["inner_radius"] = corners(stacks, tool_r_mm)
    r_min, bracket = inner_radius(stacks)
    rep.metrics["min_inner_radius_mm"] = r_min
    rep.accuracy["min_inner_radius_mm"] = max(bracket, 0.005 * (r_min or 0.0), 1e-3)
    if tick is not None:
        tick(0.6, "corners")
    found = pockets(stacks)
    rep.metrics["max_depth_width_ratio"] = max((p.ratio for p in found), default=None)
    rep.spots["deep_pocket"] = [
        Spot(*p.at, p.ratio, value=p.ratio, data={"depth_mm": p.depth_mm, "width_mm": p.width_mm, "z_mm": p.z_mm})
        for p in found
        if p.ratio > max_ratio
    ]
    rep.metrics["pockets"] = found
    rep.metrics["stacks"] = stacks
    return rep


# --- fixtures ------------------------------------------------------------------------------------------------------------


@fixture("pocket_block", kernels=("mesh",))
def _pocket_block(
    kernel: str,
    x_mm: float = 30.0,
    y_mm: float = 30.0,
    z_mm: float = 60.0,
    pocket_x_mm: float = 10.0,
    pocket_y_mm: float = 10.0,
    depth_mm: float = 50.0,
    corner_r_mm: float = 0.0,
) -> tuple[Any, dict[str, float]]:
    """A block x by y by z (block.top ...) resting on z = 0 with a centred rectangular pocket px by py, depth_mm
    deep from the top, vertical corner radius rc (pocket.wall, floor pocket.bottom). V = x y z - P depth with
    P = px py - (4 - pi') rc^2 (pi' the polygon value of the corner arcs); depth / width = depth / min(px, py)."""
    from cad_for_ai.kernel.mesh import MeshModel

    x, y, z, px, py, d, rc = (float(v) for v in (x_mm, y_mm, z_mm, pocket_x_mm, pocket_y_mm, depth_mm, corner_r_mm))
    if min(x, y, z, px, py, d) <= 0 or rc < 0:
        raise CadError("E_PARAM_RANGE", "pocket_block sizes must be > 0", "pass positive sizes", param="x_mm")
    if px >= x or py >= y or d >= z:
        raise CadError(
            "E_PARAM_RANGE", "the pocket must lie inside the block", "pass a smaller pocket", param="pocket_x_mm"
        )
    if 2 * rc >= min(px, py):
        raise CadError("E_PARAM_RANGE", "corner_r_mm must be < half the pocket width", "pass a smaller radius")
    block = MeshModel.from_manifold(
        manifold3d.Manifold.cube((x, y, z)).translate((-x / 2, -y / 2, 0.0)), feature="block", roles_by_normal=True
    )
    if rc > 0:
        n = sagitta_segments(rc)
        core = manifold3d.CrossSection.square((px - 2 * rc, py - 2 * rc), center=True)
        outline = core.offset(rc, manifold3d.JoinType.Round, 2.0, n)
    else:
        outline = manifold3d.CrossSection.square((px, py), center=True)
    cutter = manifold3d.Manifold.extrude(outline, d + 1.0).translate((0.0, 0.0, z - d))
    pocket = MeshModel.from_manifold(cutter, feature="pocket", role="wall", roles_by_normal=True)
    model = block.boolean(pocket, "cut", feature="pocket_block", expect_bodies=1)
    p_area = float(outline.area())
    exact = {
        "volume_mm3": x * y * z - p_area * d,
        "pocket_area_mm2": p_area,
        "depth_width_ratio": d / min(px, py),
    }
    return model, exact


@fixture("t_slot", kernels=("mesh",))
def _t_slot(
    kernel: str,
    x_mm: float = 40.0,
    y_mm: float = 30.0,
    z_mm: float = 20.0,
    neck_mm: float = 6.0,
    neck_depth_mm: float = 5.0,
    width_mm: float = 14.0,
    height_mm: float = 6.0,
) -> tuple[Any, dict[str, float]]:
    """A block x by y by z (block.*) resting on z = 0 with a T-slot along x through its length: a neck neck_mm
    wide from the top down neck_depth_mm (neck.side[+y|-y]), then a slot width_mm wide and height_mm high (ceiling
    wide.top, floor wide.bottom, walls wide.side[+y|-y]). From -z the ceiling under the lips, (width - neck) x, is
    the undercut (ceiling_mm2); a -z tool reaches neither it nor the floor under the lips ((width - neck) x) nor the
    slot's side walls (2 height x): hidden_mm2 = 2 (width - neck) x + 2 height x, all of it reached from no setup."""
    from cad_for_ai.kernel.mesh import MeshModel

    x, y, z, a, d1, b, d2 = (float(v) for v in (x_mm, y_mm, z_mm, neck_mm, neck_depth_mm, width_mm, height_mm))
    if min(x, y, z, a, d1, b, d2) <= 0:
        raise CadError("E_PARAM_RANGE", "t_slot sizes must be > 0", "pass positive sizes", param="x_mm")
    if not a < b < y or d1 + d2 >= z:
        raise CadError(
            "E_PARAM_RANGE",
            "the slot must satisfy neck < width < y and neck_depth + height < z",
            "pass a smaller slot",
            param="width_mm",
        )
    block = MeshModel.from_manifold(
        manifold3d.Manifold.cube((x, y, z)).translate((-x / 2, -y / 2, 0.0)), feature="block", roles_by_normal=True
    )
    neck = MeshModel.from_manifold(
        manifold3d.Manifold.cube((x + 2.0, a, d1 + 1.0)).translate((-x / 2 - 1.0, -a / 2, z - d1)),
        feature="neck",
        roles_by_normal=True,
    )
    wide = MeshModel.from_manifold(
        manifold3d.Manifold.cube((x + 2.0, b, d2)).translate((-x / 2 - 1.0, -b / 2, z - d1 - d2)),
        feature="wide",
        roles_by_normal=True,
    )
    cutter = neck.boolean(wide, "union", feature="slot", expect_bodies=1)
    model = block.boolean(cutter, "cut", feature="t_slot", expect_bodies=1)
    exact = {
        "volume_mm3": x * y * z - x * (a * d1 + b * d2),
        "ceiling_mm2": (b - a) * x,
        "floor_mm2": b * x,
        "hidden_mm2": 2.0 * (b - a) * x + 2.0 * d2 * x,
    }
    return model, exact
