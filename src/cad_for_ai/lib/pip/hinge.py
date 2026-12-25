"""Print-in-place hinge (section 8.6, print.pip_hinge): knuckles on a horizontal axis, joined by 45 deg pins.

Printed standing on the bed (z = 0). Frame: u = the axis (horizontal), w = z x u (across), z up; a point of the
axis is the origin, whose z is the axis height h above the bed. Joint values turn part b about u by the right-hand
rule, so a positive turn swings the knuckles' lower part towards +w.

- Knuckles: each a span [start, start + length] along u owned by part a or b, its section an n-gon of radius R round
  the axis (n = 64) standing on a rectangle down to the bed. Where an a and a b knuckle meet, both are trimmed so
  the face gap is at least fit_face (centred on the given boundary).
- Pins: at every a/b meeting an n-gon pyramid sits on the a knuckle's face and points into the b knuckle: base
  circumradius pin_r, facets at exactly 45 deg to the axis (height pin_r cos(pi/n)), so no facet is flatter than
  45 deg to the bed. The b knuckle has a pocket: the pyramid grown by fit_radial square to its facets (base
  circumradius pin_r + fit_radial sqrt(2) / cos(pi/n)), polygon-exact, then stretched upward by
  max(0, fit_bridge - fit_radial sqrt(2)) so the gap over the pin's top is at least fit_bridge. At poses that are
  multiples of 360/n deg the pin-to-pocket gap is exactly fit_radial; between them it shrinks by at most
  pin_r (1 - cos(pi/n)) / sqrt(2). A pin holds its b knuckle only as far as it reaches into it across the face gap:
  pin_r cos(pi/n) - gap must be at least min_engage (the op: 2.5 nozzle widths, and at least fit_radial); pins from
  both sides of a b knuckle trap it on the axis.
- R = pocket base circumradius + its stretch + the wall (3 nozzle widths, at least 1.2 mm); the axis height must be
  at least R (the knuckles stand on the bed).
- cut_a (to subtract from part a's body over each b knuckle, grown by fit_face along u): without a stop, the full
  turn: an n-gon holding the circle the knuckle's bottom corners turn on (radius hypot(R, h) + fit_face) with a
  45 deg gable over it, open down through the bed. With stop_deg = s: the knuckle's section grown by fit_face swept
  from 0 to s (hulls of stations whose chords stay within 0.002 mm of the arcs) plus a gabled n-gon of radius
  R + fit_face over the round top, less the stop region (beyond the knuckle's leading face at s and more than
  sqrt((R + f)^2 - R^2) below the axis in that pose): the leading face lands flat on part a's body exactly at s.
  Part a's body must lie on the side the knuckles turn into (+w for s > 0) and reach above the lower end of the zone
  in which the face lands (stop_zone), or part b passes over it. The stop face is a ceiling flatter than 45 deg beyond
  |s| = 45 deg (warned by the op). It turns back by s to where the knuckle rests, so for a small s it stands closer to
  it than the fits (stop_gap; the op warns and names least_stop). A stop holds on its own side only: the other way the
  joint folds freely until the bodies meet.
- cut_b (to subtract from part b's body): the full-turn clearance round each a knuckle (grown by fit_face along u)
  and the pockets.
- zone: each pin grown by fit.zone_grow (inside its pocket's gap) plus its root reaching into the a knuckle.
Build each part as (body - cut) + add.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import manifold3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.pip.fit import Fit, labelled, sweep_stations, union, zone_grow
from cad_for_ai.lib.pip.zones import ICO_DIRS

__all__ = [
    "MIN_ENGAGE_MM",
    "SEGMENTS",
    "Hinge",
    "HingeSolids",
    "Knuckle",
    "build",
    "frame",
    "least_stop",
    "parse_knuckles",
    "stop_gap",
    "stop_zone",
    "teardrop",
]

SEGMENTS = 64
MIN_KNUCKLE_MM = 1.0
MIN_WALL_MM = 0.8
MIN_ENGAGE_MM = 1.0  # how far a pin reaches into its b knuckle at least (the op derives it from the printer)
BELOW_BED_MM = 1.0
LABELS = ("knuckle_a", "pin", "knuckle_b", "pocket", "clear_a", "stop_face", "clear_b", "zone")


@dataclass(frozen=True)
class Knuckle:
    """A knuckle span along the axis (mm from the origin) and its part."""

    start: float
    end: float
    part: str  # "a" | "b"


@dataclass(frozen=True)
class Hinge:
    """Inputs of a hinge (module docstring)."""

    origin: tuple[float, float, float]
    axis: tuple[float, float, float]
    knuckles: tuple[Knuckle, ...]
    pin_r: float
    fit: Fit
    stop_deg: float | None = None
    wall_mm: float = 1.2
    n: int = SEGMENTS
    min_engage_mm: float = MIN_ENGAGE_MM


@dataclass
class HingeSolids:
    """What the hinge adds to and cuts from its parts (labelled manifolds in the global frame)."""

    add_a: manifold3d.Manifold
    cut_a: manifold3d.Manifold
    add_b: manifold3d.Manifold
    cut_b: manifold3d.Manifold
    zone: manifold3d.Manifold
    pins: list[manifold3d.Manifold]  # each pin, global frame
    knuckles: tuple[Knuckle, ...]  # after trimming
    knuckle_r: float
    turn_r: float  # radius the knuckles' bottom corners turn on: hypot(R, h)
    face_gap: float
    radial_gap: float
    range_deg: tuple[float, float]
    matrix: np.ndarray  # 4 x 4 local (x across, y up from the axis, s along) -> global
    engage_mm: float = 0.0  # the least reach of a pin into its b knuckle
    cone_dirs: list[int] = field(default_factory=list)  # +1 / -1 per pin (direction along u into b)
    labels: Mapping[str, int] = field(default_factory=dict)
    stop_gap: float | None = None  # between the stop face and the resting knuckle
    stop_z: tuple[float, float] | None = None  # heights between which the leading face lands on part a's body


def parse_knuckles(items: Sequence[Mapping[str, Any]]) -> tuple[Knuckle, ...]:
    """Knuckles from dicts {start_mm, length_mm, part}, sorted by start; a missing start_mm is the previous knuckle's
    end (0 for the first); overlaps and bad parts are E_PARAM_RANGE."""
    out = []
    end = 0.0
    for i, item in enumerate(items):
        if not isinstance(item, Mapping):
            raise CadError(
                "E_PARAM_TYPE",
                f"knuckle {i} is not an object",
                'pass knuckles like [{"start_mm": 0, "length_mm": 8, "part": "a"}, ...]',
                param="knuckles",
            )
        try:
            start = float(item["start_mm"]) if "start_mm" in item else end
            length = float(item["length_mm"])
        except (KeyError, TypeError, ValueError) as exc:
            raise CadError(
                "E_PARAM_TYPE",
                f"knuckle {i} needs a number length_mm (and start_mm, or none to follow the previous knuckle)",
                'pass {"start_mm": 0, "length_mm": 8, "part": "a"}',
                param="knuckles",
            ) from exc
        part = str(item.get("part", "")).lower()
        extra = sorted(set(item) - {"start_mm", "length_mm", "part"})
        if extra:
            raise CadError(
                "E_PARAM_UNKNOWN",
                f"knuckle {i} has unknown keys {extra}",
                "a knuckle has start_mm, length_mm and part",
                param="knuckles",
                allowed=["start_mm", "length_mm", "part"],
            )
        if part not in ("a", "b"):
            raise CadError("E_PARAM_RANGE", f"knuckle {i}: part must be a or b", "set part to a or b", param="knuckles")
        if not (math.isfinite(start) and math.isfinite(length) and length > 0):
            raise CadError(
                "E_PARAM_RANGE", f"knuckle {i}: length_mm must be > 0", "pass a positive length", param="knuckles"
            )
        out.append(Knuckle(start, start + length, part))
        end = start + length
    out.sort(key=lambda k: (k.start, k.end))
    if len(out) < 2 or {k.part for k in out} != {"a", "b"}:
        raise CadError(
            "E_PARAM_RANGE",
            "a hinge needs at least one knuckle of part a and one of part b",
            "alternate the parts, e.g. a b a",
            param="knuckles",
        )
    for k0, k1 in itertools.pairwise(out):
        if k1.start < k0.end - 1e-9:
            raise CadError(
                "E_PARAM_RANGE",
                f"knuckles overlap at {k1.start:g} mm (one ends at {k0.end:g})",
                "start each knuckle where the previous one ends or later",
                param="knuckles",
            )
    return tuple(out)


def frame(origin: Sequence[float], axis: Sequence[float]) -> np.ndarray:
    """4 x 4 local -> global: local x = w = z x u, y = z (0 at the axis height), s = u; the axis at local (0, 0)."""
    u = np.asarray(axis, dtype=np.float64)
    u = u / np.linalg.norm(u)
    z = np.array([0.0, 0.0, 1.0])
    w = np.cross(z, u)
    m = np.eye(4)
    m[:3, 0], m[:3, 1], m[:3, 2] = w, z, u
    m[:3, 3] = [float(origin[0]), float(origin[1]), float(origin[2])]
    m[np.abs(m) < 1e-15] = 0.0
    return m


def _stop_corner(r: float, face: float) -> float:
    """How far below the axis the stop face begins, in the pose at the stop: there the leading face leaves the round top
    of the clearance."""
    return math.sqrt((r + face) ** 2 - r * r)


def stop_gap(r: float, face: float, stop_deg: float) -> float:
    """The gap between the stop face and the knuckle in the printed pose. Its upper corner, on the circle r + face, is
    the nearest point. Turned back by the stop angle it stands beside the knuckle's upright side, or above the axis."""
    s = math.radians(abs(float(stop_deg)))
    below = _stop_corner(r, face)
    x, y = r * math.cos(s) + below * math.sin(s), r * math.sin(s) - below * math.cos(s)
    return x - r if y <= 0 else math.hypot(x, y) - r


def least_stop(r: float, face: float, gap: float) -> float:
    """The smallest stop angle (deg) whose stop face keeps `gap` (at most `face`) from the resting knuckle."""
    return math.degrees(math.atan2(_stop_corner(r, face), r) - math.acos((r + min(gap, face)) / (r + face)))


def stop_zone(r: float, h: float, face: float, stop_deg: float) -> tuple[float, float]:
    """The heights over the bed between which the leading face of part b lands on part a's body at the stop: from the
    knuckle's bottom corner up to where the clearance round its top begins. A body that ends below the lower one is
    passed over."""
    s = math.radians(abs(float(stop_deg)))
    side = h + r * math.sin(s)
    return side - h * math.cos(s), side - _stop_corner(r, face) * math.cos(s)


def _circle(r: float, n: int) -> manifold3d.CrossSection:
    return manifold3d.CrossSection.circle(float(r), int(n))


def teardrop(r: float, down_to: float, n: int = SEGMENTS) -> manifold3d.CrossSection:
    """An n-gon of circumradius r round the origin with a 45 deg gable (apex at r sqrt(2)) over a rectangle reaching
    down to y = down_to (none when down_to >= 0); n must be a multiple of 8 so the gable meets vertices at 45 and 135
    deg. Callers pass r = (clearance radius) / cos(pi/n), so the polygon contains the whole circle of the clearance."""
    a = 2.0 * math.pi * np.arange(n) / n
    pts = np.column_stack([r * np.cos(a), r * np.sin(a)])
    top = manifold3d.CrossSection.hull_points(np.vstack([pts, [[0.0, r * math.sqrt(2.0)]]]))
    if down_to >= 0:
        return top
    return top + manifold3d.CrossSection.square((2.0 * r, -down_to)).translate((-r, down_to))


def _prism(cs: manifold3d.CrossSection, s0: float, s1: float) -> manifold3d.Manifold:
    return manifold3d.Manifold.extrude(cs, float(s1) - float(s0)).translate((0.0, 0.0, float(s0)))


def _pyramid(base_r: float, s_face: float, direction: int, n: int) -> manifold3d.Manifold:
    """An n-gon pyramid with 45 deg facets: base circumradius base_r on the plane s = s_face, apex
    base_r cos(pi/n) further along direction (+1 / -1)."""
    height = base_r * math.cos(math.pi / n)
    cone = manifold3d.Manifold.cylinder(height, base_r, 0.0, n)
    if direction < 0:
        cone = cone.mirror((0.0, 0.0, 1.0))
    return cone.translate((0.0, 0.0, s_face))


def _trim(knuckles: Sequence[Knuckle], face: float) -> tuple[list[Knuckle], float]:
    """Knuckles trimmed so every a/b meeting is at least `face` wide (centred); the smallest a/b gap."""
    ks = [Knuckle(k.start, k.end, k.part) for k in knuckles]
    gaps = []
    for i in range(len(ks) - 1):
        k0, k1 = ks[i], ks[i + 1]
        if k0.part == k1.part:
            continue
        gap = k1.start - k0.end
        if gap < face:
            cut = (face - gap) / 2.0
            ks[i] = Knuckle(k0.start, k0.end - cut, k0.part)
            ks[i + 1] = Knuckle(k1.start + cut, k1.end, k1.part)
            gap = face
        gaps.append(gap)
    for k in ks:
        if k.end - k.start < MIN_KNUCKLE_MM - 1e-9:
            raise CadError(
                "E_PARAM_RANGE",
                f"the knuckle at {k.start:g} mm is {k.end - k.start:.2f} mm long after the {face:g} mm face gaps",
                f"make knuckles at least {MIN_KNUCKLE_MM + face:g} mm long",
                param="knuckles",
            )
    return ks, min(gaps)


def _closed_gaps(knuckles: Sequence[Knuckle], face: float) -> list[dict[str, Any]]:
    """The knuckles with every a/b gap wider than `face` closed to `face` by lengthening the b knuckle (a retry)."""
    ks = [[k.start, k.end, k.part] for k in knuckles]
    for i in range(len(ks) - 1):
        k0, k1 = ks[i], ks[i + 1]
        if k0[2] == k1[2] or k1[0] - k0[1] <= face + 1e-9:
            continue
        if k1[2] == "b":
            k1[0] = k0[1] + face
        else:
            k0[1] = k1[0] - face
    return [{"start_mm": round(s, 6) + 0.0, "length_mm": round(e - s, 6) + 0.0, "part": p} for s, e, p in ks]


def _check_engagement(spec: Hinge, gaps: Sequence[tuple[float, float]]) -> float:
    """The least reach of a pin into its b knuckle (pin_r cos(pi/n) - gap); E_PARAM_RANGE below min_engage."""
    cos_n = math.cos(math.pi / int(spec.n))
    need = float(spec.min_engage_mm)
    worst = min((float(spec.pin_r) * cos_n - g, s, g) for s, g in gaps)
    reach, at, gap = worst
    if reach >= need - 1e-9:
        return reach
    face = spec.fit.face
    if gap > face + 1e-9 and float(spec.pin_r) * cos_n - face >= need - 1e-9:
        raise CadError(
            "E_PARAM_RANGE",
            f"the pin at {at:g} mm reaches {reach:.2f} mm into its b knuckle across a {gap:g} mm gap; it needs "
            f"{need:g} mm to hold it",
            f"close the a/b gaps to the {face:g} mm face fit (retry), or use a larger pin_r_mm",
            param="knuckles",
            retry={"knuckles": _closed_gaps(spec.knuckles, face)},
        )
    pin_r = math.ceil((max(gap, face) + need) / cos_n * 100.0 - 1e-9) / 100.0
    raise CadError(
        "E_PARAM_RANGE",
        f"a {float(spec.pin_r):g} mm pin reaches {reach:.2f} mm into its b knuckle across the {gap:g} mm face gap; "
        f"it needs {need:g} mm to hold it",
        f"use pin_r_mm >= {pin_r:g} (raise origin_mm z with it), or a smaller fit_face_mm",
        param="pin_r_mm",
        retry={"pin_r_mm": pin_r},
    )


def build(spec: Hinge) -> HingeSolids:
    """The hinge solids (module docstring)."""
    n = int(spec.n)
    f = spec.fit
    c = float(spec.pin_r)
    u = np.asarray(spec.axis, dtype=np.float64)
    u = u / np.linalg.norm(u)
    if abs(float(u[2])) > 1e-9:
        raise CadError(
            "E_PARAM_RANGE",
            "the hinge axis must be horizontal (the knuckles print standing on the bed)",
            "use +x, -x, +y, -y or [x, y, 0]; print.pip_swivel turns about a vertical axis",
            param="axis",
        )
    cos_n = math.cos(math.pi / n)
    c_pocket = c + f.radial * math.sqrt(2.0) / cos_n
    lift = max(0.0, f.bridge - f.radial * math.sqrt(2.0))
    r_k = c_pocket + lift + float(spec.wall_mm)
    h = float(spec.origin[2])
    if h < r_k - 1e-9:
        raise CadError(
            "E_PARAM_RANGE",
            f"the axis is {h:g} mm above the bed; the knuckles (radius {r_k:.3f} mm) need at least that",
            f"raise origin_mm z to {r_k:.3f} or use a smaller pin_r_mm",
            param="origin_mm",
            retry={"origin_mm": [float(spec.origin[0]), float(spec.origin[1]), round(r_k + 0.0005, 3)]},
        )
    knuckles, face_gap = _trim(spec.knuckles, f.face)
    m4 = frame(spec.origin, u)
    labels = {name: i + 1 for i, name in enumerate(LABELS)}
    turn_r = math.hypot(r_k, h)
    post = _circle(r_k, n) + manifold3d.CrossSection.square((2.0 * r_k, h)).translate((-r_k, -h))
    grow = zone_grow(f)

    pins, pockets, roots, dirs = [], [], [], []
    depth_in_b: dict[int, list[float]] = {}
    gaps: list[tuple[float, float]] = []
    for i in range(len(knuckles) - 1):
        k0, k1 = knuckles[i], knuckles[i + 1]
        if k0.part == k1.part:
            continue
        if k0.part == "a":
            s_face, direction, b_index, a_k = k0.end, +1, i + 1, k0
        else:
            s_face, direction, b_index, a_k = k1.start, -1, i, k1
        pin = _pyramid(c, s_face, direction, n)
        base = (
            _prism(_circle(c, n), s_face - direction * 0.01, s_face)
            if direction > 0
            else _prism(_circle(c, n), s_face, s_face + 0.01)
        )
        pins.append(pin + base)
        pocket = _pyramid(c_pocket, s_face, direction, n)
        if lift > 0:
            pocket = manifold3d.Manifold.batch_hull([pocket, pocket.translate((0.0, lift, 0.0))])
        pockets.append(pocket)
        reach = min(2.0, a_k.end - a_k.start)
        root = (
            _prism(_circle(c + grow, n), s_face - reach, s_face + 0.01)
            if direction > 0
            else _prism(_circle(c + grow, n), s_face - 0.01, s_face + reach)
        )
        roots.append(root)
        dirs.append(direction)
        kb = knuckles[b_index]
        gap = kb.start - s_face if direction > 0 else s_face - kb.end
        gaps.append((s_face, gap))
        depth_in_b.setdefault(b_index, []).append(c_pocket * cos_n - gap)
    engage = _check_engagement(spec, gaps)
    for b_index, depths in depth_in_b.items():
        kb = knuckles[b_index]
        need = sum(depths) + MIN_WALL_MM
        if kb.end - kb.start < need - 1e-9:
            raise CadError(
                "E_PARAM_RANGE",
                f"the b knuckle at {kb.start:g} mm is {kb.end - kb.start:.2f} mm long; its pin pockets need {need:.2f}",
                "lengthen the b knuckles or use a smaller pin_r_mm",
                param="knuckles",
            )

    a_parts = [_prism(post, k.start, k.end) for k in knuckles if k.part == "a"]
    b_parts = [_prism(post, k.start, k.end) for k in knuckles if k.part == "b"]
    add_a = union([labelled(union(a_parts), labels["knuckle_a"]), labelled(union(pins), labels["pin"])])
    add_b = labelled(union(b_parts), labels["knuckle_b"]) - labelled(union(pockets), labels["pocket"])

    stop = spec.stop_deg
    turning = teardrop((turn_r + f.face) / cos_n, -h - BELOW_BED_MM, n)
    rest_gap = zone_z = None
    if stop is None:
        clear_a, stop_region = turning, None
        rng = (-180.0, 180.0)
    else:
        clear_a, stop_region = _swept_clearance(r_k, h, f.face, float(stop), n)
        rng = (-180.0, float(stop)) if stop > 0 else (float(stop), 180.0)
        rest_gap, zone_z = stop_gap(r_k, f.face, stop), stop_zone(r_k, h, f.face, stop)
    cut_a_parts = []
    for k in knuckles:
        if k.part != "b":
            continue
        s0, s1 = k.start - f.face, k.end + f.face
        piece = labelled(_prism(clear_a, s0, s1), labels["clear_a"])
        if stop_region is not None:
            piece = piece - labelled(_prism(stop_region, s0 - 1.0, s1 + 1.0), labels["stop_face"])
        cut_a_parts.append(piece)
    cut_a = union(cut_a_parts)
    cut_b = union(
        [
            labelled(_prism(turning, k.start - f.face, k.end + f.face), labels["clear_b"])
            for k in knuckles
            if k.part == "a"
        ]
        + [labelled(p, labels["pocket"]) for p in pockets]
    )
    zone = labelled(union([_grown(p, grow) for p in pins] + roots), labels["zone"])

    def to_global(m: manifold3d.Manifold) -> manifold3d.Manifold:
        return m.transform(np.ascontiguousarray(m4[:3, :]))

    return HingeSolids(
        add_a=to_global(add_a),
        cut_a=to_global(cut_a),
        add_b=to_global(add_b),
        cut_b=to_global(cut_b),
        zone=to_global(zone),
        pins=[to_global(p) for p in pins],
        knuckles=tuple(knuckles),
        knuckle_r=r_k,
        turn_r=turn_r,
        face_gap=face_gap,
        radial_gap=f.radial,
        range_deg=rng,
        matrix=m4,
        engage_mm=engage,
        cone_dirs=dirs,
        labels=labels,
        stop_gap=rest_gap,
        stop_z=zone_z,
    )


def _grown(m: manifold3d.Manifold, grow: float) -> manifold3d.Manifold:
    """The convex hull of a convex solid grown by about `grow` (its vertices moved along 42 directions)."""
    mm = m.to_mesh()
    v = np.asarray(mm.vert_properties, dtype=np.float64)[:, :3]
    pts = (v[:, None, :] + grow * ICO_DIRS[None, :, :]).reshape(-1, 3)
    return manifold3d.Manifold.hull_points(pts)


def _swept_clearance(
    r: float, h: float, face: float, stop: float, n: int
) -> tuple[manifold3d.CrossSection, manifold3d.CrossSection]:
    """(clearance, stop region) in the knuckle's cross-section plane (module docstring), turning about the origin;
    the caller subtracts the stop region from the clearance (so the stop faces carry their own label)."""
    grown = manifold3d.CrossSection.square((2.0 * (r + face), h + BELOW_BED_MM)).translate(
        (-(r + face), -h - BELOW_BED_MM)
    )
    reach = math.hypot(r + face, h + BELOW_BED_MM)
    stations = [grown.rotate(stop / 2.0 + t) for t in sweep_stations(abs(stop) / 2.0, reach)]  # 0 .. stop
    swept = manifold3d.CrossSection.batch_boolean(
        [manifold3d.CrossSection.batch_hull([a, b]) for a, b in itertools.pairwise(stations)],
        manifold3d.OpType.Add,
    )
    clearance = swept + teardrop((r + face) / math.cos(math.pi / n), 0.0, n)
    side = 1.0 if stop > 0 else -1.0
    a = math.radians(stop)
    nrm = np.array([side * math.cos(a), side * math.sin(a)])  # the leading face's normal in the stop pose
    tng = np.array([-math.sin(a), math.cos(a)])  # the knuckle's up direction in the stop pose
    y0 = _stop_corner(r, face)
    big = 10.0 * (r + h + face + 10.0)
    corners = [r * nrm - y0 * tng, (r + big) * nrm - y0 * tng, (r + big) * nrm - big * tng, r * nrm - big * tng]
    pts = [(float(p[0]), float(p[1])) for p in corners]
    signed = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))
    region = manifold3d.CrossSection([pts if signed > 0 else pts[::-1]])
    return clearance, region


# --- the fit gauge's hinge samples -----------------------------------------------------------------------------------

GAUGE_PIN_R_MM = 1.5
GAUGE_KNUCKLE_MM = 6.0
GAUGE_LEAF_MM = 12.0
GAUGE_LEAF_T_MM = 2.0
GAUGE_GAP_MM = 5.0  # between neighbouring samples
GAUGE_FACE_EXTRA_MM = 0.1  # the face fit is the sample's fit + this
GAUGE_MARK_MM = 1.0  # width of a sample's notches and of the teeth between them
GAUGE_MARK_DEEP_MM = 1.5
GAUGE_MARK_FIVE_MM = 2.5  # width of a notch that counts five, used when single ones would not fit the edge


@dataclass(frozen=True)
class _GaugeHinge:
    """The sizes of one hinge sample (gauge_samples)."""

    fit: Fit
    pin_r: float
    knuckle: float
    leaf: float
    r_k: float


def _gauge_hinge(f: float) -> _GaugeHinge:
    """A hinge sample for radial fit f: face fit f + 0.1, bridge max(0.6, f sqrt(2) + 0.1); the pin grows past
    GAUGE_PIN_R_MM when it must, so it reaches max(MIN_ENGAGE_MM, f) into the b knuckle across the face gap; the
    knuckles grow past GAUGE_KNUCKLE_MM to hold both pockets and MIN_WALL_MM between them; the leaves reach 4 mm past
    the turning clearance."""
    cos_n = math.cos(math.pi / SEGMENTS)
    fit = Fit(radial=f, face=f + GAUGE_FACE_EXTRA_MM, bridge=max(0.6, f * math.sqrt(2.0) + 0.1))
    pin_r = max(GAUGE_PIN_R_MM, math.ceil((fit.face + max(MIN_ENGAGE_MM, f)) / cos_n * 100.0) / 100.0)
    c_pocket = pin_r + f * math.sqrt(2.0) / cos_n
    lift = max(0.0, fit.bridge - f * math.sqrt(2.0))
    r_k = c_pocket + lift + 1.2
    depth = c_pocket * cos_n - fit.face  # each pocket's depth in the b knuckle
    knuckle = max(GAUGE_KNUCKLE_MM, math.ceil((2.0 * depth + MIN_WALL_MM + fit.face + 0.2) * 2.0) / 2.0)
    turning = (math.hypot(r_k, r_k) + fit.face) / cos_n
    leaf = max(GAUGE_LEAF_MM, math.ceil(turning + 4.0))
    return _GaugeHinge(fit=fit, pin_r=pin_r, knuckle=knuckle, leaf=leaf, r_k=r_k)


def _gauge_mark(number: int, x: float, length: float) -> manifold3d.Manifold:
    """The notches that tell sample `number` (1 = the smallest fit) from the others once it is off the bed: `number` of
    them in the middle of the leaf's edge at x (y 0 .. length), or, when so many do not fit there, a wide one for every
    five. More than any bed holds get narrower."""
    room = length - 2.0
    fives, ones = 0, number
    if (2 * number - 1) * GAUGE_MARK_MM > room:
        fives, ones = divmod(number, 5)
    widths = [GAUGE_MARK_FIVE_MM] * fives + [GAUGE_MARK_MM] * ones
    total = sum(widths) + GAUGE_MARK_MM * (len(widths) - 1)
    scale = min(1.0, room / total)
    y = (length - scale * total) / 2.0
    cuts = []
    for width in widths:
        cut = manifold3d.Manifold.cube((2.0 * GAUGE_MARK_DEEP_MM, scale * width, GAUGE_LEAF_T_MM + 2.0))
        cuts.append(cut.translate((x - GAUGE_MARK_DEEP_MM, y, -1.0)))
        y += scale * (width + GAUGE_MARK_MM)
    return union(cuts)


def gauge_samples(fits: Sequence[float], name: Any) -> tuple[manifold3d.Manifold, list[Any]]:
    """Fit-gauge hinge samples (lib/pip/fit.gauge kind "hinge"): per fit a hinge a b a on an axis along +y with
    fit_radial = the fit (sizes from _gauge_hinge: 6 mm knuckles and r 1.5 pins for the usual fits), part a with a
    leaf GAUGE_LEAF_T_MM thick on one side, part b on the other; samples GAUGE_GAP_MM apart along x, the k-th with k
    notches in the edge of leaf a. Labels: hinge_a[<fit>], hinge_b[<fit>] and mark[<fit>]; min_gap between the two
    parts is the fit."""
    from cad_for_ai.lib.pip.fit import GaugeSample, fit_key

    parts, samples = [], []
    x = 0.0
    previous = None
    for number, f in enumerate(fits, 1):
        g = _gauge_hinge(float(f))
        if previous is not None:
            x += previous.leaf + GAUGE_GAP_MM + g.leaf
        previous = g
        knuckles = parse_knuckles(
            [
                {"start_mm": 0.0, "length_mm": g.knuckle, "part": "a"},
                {"start_mm": g.knuckle, "length_mm": g.knuckle, "part": "b"},
                {"start_mm": 2 * g.knuckle, "length_mm": g.knuckle, "part": "a"},
            ]
        )
        length = 3 * g.knuckle
        spec = Hinge(origin=(x, 0.0, g.r_k), axis=(0.0, 1.0, 0.0), knuckles=knuckles, pin_r=g.pin_r, fit=g.fit)
        solids = build(spec)
        # w = z x u = z x y = -x: leaf a on -w (+x), leaf b on +w (-x)
        leaf_a = manifold3d.Manifold.cube((g.leaf, length, GAUGE_LEAF_T_MM)).translate((x, 0.0, 0.0))
        leaf_b = manifold3d.Manifold.cube((g.leaf, length, GAUGE_LEAF_T_MM)).translate((x - g.leaf, 0.0, 0.0))
        key = fit_key(f)
        part_a = labelled((leaf_a - solids.cut_a) + solids.add_a, name("hinge_a", key))
        part_b = labelled((leaf_b - solids.cut_b) + solids.add_b, name("hinge_b", key))
        part_a = part_a - labelled(_gauge_mark(number, x + g.leaf, length), name("mark", key))
        parts += [part_a, part_b]
        samples.append(GaugeSample(fit_mm=float(f), x_mm=x, mover=part_b, holder=part_a))
    return union(parts), samples
