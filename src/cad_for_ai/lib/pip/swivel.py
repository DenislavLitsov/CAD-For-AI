"""Print-in-place swivel (section 8.6, print.pip_swivel): part b turns about a vertical axis on a headed pin that
stands inside a ring of part a; both parts print in place, standing on the bed.

Every size follows from one length, the neck radius r = NECK_R_MM x scale, and from the printer: the fits
(f_radial, f_face, f_bridge), the line width (the nozzle) and the layer height.

- pin (part b, a solid of revolution with n = 64 segments): a neck of radius r from the bed, a 45 deg flare out to
  the head (radius HEAD_K r), the head (HEAD_H_K r high), then a 45 deg cone in to a flat top (radius TOP_K r);
- tongue (part b): a bar TONGUE_W_K r wide and TONGUE_H_K r high on the bed, from the axis along heading_deg out
  through the ring's slot, ending JOIN_K r inside part b's body;
- ring (part a, an n-gon cylinder round the pin): its cavity is the pin's outline grown by f_radial square to every
  face (polygon-exact, see lib/pip/fit), open through the bed round the neck, with a flat ceiling max(f_radial,
  f_bridge) over the pin's top. The narrow bore over the slot is the seat: the head's 45 deg underside sits over
  the seat's 45 deg top, so the pin can neither rise (the cavity's roof) nor drop (the seat);
- slot (cut from the ring): the tongue's section widened by f_face on each side, from below the bed to f_bridge
  over the tongue, swept about the axis over +-(stop + a margin that leaves one more line width at the bore), so
  the tongue never reaches the slot's ends before the bodies meet;
- bridge relief: the ring's first two layers over the slot span it unsupported, so the bore there is one line
  width wider, closing at 45 deg above. The span grows with the stop angle and the scale (ring_span); the op warns when
  its layers can sag as far as the tongue;
- keep wedges: part a keeps the half plane behind the axis (heading + 180 deg) narrowed by stop/2 on each side;
  part b the half plane towards heading narrowed the same way, outside the ring's clearance (an n-gon f_radial
  outside the ring). Turned by +-stop, b's wedge face lands flat on a's, so with a small stop the two faces stand close
  as printed (rest_gap; the op warns and names least_stop). The wedges act within TRIM_K r of the axis and TRIM_K r
  over the bed;
- zone: the pin and the tongue grown by fit.zone_grow (0.15 mm, less than every fit).

Heights: the slot reaches f_bridge over the tongue; the seat rises max(SEAT_K r, 4 layers + a line) over the
slot; the ring's wall round its widest cavity is max(4 lines, WALL_K r) and its cover over the ceiling max(5
layers, COVER_K r). The head must overlap the seat by two line widths beyond f_radial, the tongue be three layers
high, the head two layers high and the flat top a line wide: these set the smallest scale (min_scale).

Models: add_a = the ring less cavity and slot; cut_a = cavity, slot and everything outside a's wedge; add_b = pin
and tongue; cut_b = everything outside b's wedge plus the ring's clearance. Build each part as (body - cut) + add.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping
from dataclasses import dataclass, field

import manifold3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.pip.fit import Fit, labelled, sweep_stations, union, zone_grow

__all__ = [
    "DEFAULT_STOP_DEG",
    "LABELS",
    "SEGMENTS",
    "Swivel",
    "SwivelSizes",
    "SwivelSolids",
    "build",
    "least_stop",
    "min_scale",
    "rest_gap",
    "ring_span",
    "sizes",
    "slot_margin",
    "tongue_gap",
]

SEGMENTS = 64
DEFAULT_STOP_DEG = 30.0
NECK_R_MM = 2.5  # neck radius at scale 1
HEAD_K = 1.6  # head radius / neck radius
HEAD_H_K = 0.4  # head height / neck radius
TOP_K = 0.4  # flat-top radius as a fraction of the neck radius
TONGUE_W_K = 1.5  # tongue width / neck radius
TONGUE_H_K = 0.8  # tongue height / neck radius
JOIN_K = 1.6  # tongue length inside part b's body / neck radius
SEAT_K = 0.8  # seat height over the slot / neck radius
WALL_K = 0.6  # ring wall / neck radius (at least WALL_LINES lines)
COVER_K = 0.5  # ring material over the ceiling / neck radius (at least COVER_LAYERS layers)
TRIM_K = 40.0  # reach of the keep wedges / neck radius
WALL_LINES = 4
COVER_LAYERS = 5
SEAT_LAYERS = 4
HOLD_LINES = 2  # the head overlaps the seat by this many lines beyond f_radial
TONGUE_LAYERS = 3
LABELS = ("ring", "cavity", "slot", "keep_a", "pin", "tongue", "keep_b", "zone")
_BIG = 1.0e4


@dataclass(frozen=True)
class Swivel:
    """Inputs of a swivel (module docstring): the axis' foot, the heading of part b, fits and printer lines."""

    x: float
    y: float
    z: float
    heading_deg: float
    fit: Fit
    scale: float = 1.0
    stop_deg: float = DEFAULT_STOP_DEG
    line_mm: float = 0.4
    layer_mm: float = 0.2
    n: int = SEGMENTS


@dataclass(frozen=True)
class SwivelSizes:
    """The sizes of one swivel in mm (module docstring): z over the bed, radii from the axis."""

    neck_r: float
    head_r: float
    top_r: float
    tongue_w: float
    tongue_h: float
    tongue_len: float  # from the axis
    slot_top: float
    relief_top: float  # top of the bore's bridge relief (it then closes at 45 deg over one line width)
    neck_top: float  # where the flare starts
    head_bottom: float
    head_top: float
    pin_top: float
    ceiling: float
    ring_r: float
    ring_h: float
    clear_r: float  # circumradius of part b's clearance round the ring
    trim: float
    line: float
    layer: float
    fit: Fit
    n: int

    def pin_outline(self) -> list[tuple[float, float]]:
        """The pin's (r, z) outline from the axis' foot round to the centre of its flat top."""
        return [
            (0.0, 0.0),
            (self.neck_r, 0.0),
            (self.neck_r, self.neck_top),
            (self.head_r, self.head_bottom),
            (self.head_r, self.head_top),
            (self.top_r, self.pin_top),
            (0.0, self.pin_top),
        ]


@dataclass
class SwivelSolids:
    """Labelled solids in the global frame and the sizes they were built with."""

    add_a: manifold3d.Manifold
    cut_a: manifold3d.Manifold
    add_b: manifold3d.Manifold
    cut_b: manifold3d.Manifold
    zone: manifold3d.Manifold
    pin: manifold3d.Manifold
    tongue: manifold3d.Manifold
    sizes: SwivelSizes
    stop_deg: float
    labels: Mapping[str, int] = field(default_factory=dict)


def sizes(scale: float, fit: Fit, line: float, layer: float, n: int = SEGMENTS) -> SwivelSizes:
    """The swivel's sizes for a scale, fits and printer lines (module docstring)."""
    r = NECK_R_MM * float(scale)
    cos_n = math.cos(math.pi / n)
    head_r = HEAD_K * r
    top_r = TOP_K * r
    tongue_h = TONGUE_H_K * r
    slot_top = tongue_h + fit.bridge
    neck_top = slot_top + max(SEAT_K * r, SEAT_LAYERS * layer + line)
    head_bottom = neck_top + (head_r - r)
    head_top = head_bottom + HEAD_H_K * r
    pin_top = head_top + (head_r - top_r)
    widest = max(head_r + fit.radial / cos_n, r + (fit.radial + line) / cos_n)  # the head, or the bore's relief
    ring_r = widest + max(WALL_LINES * line, WALL_K * r)
    clear_r = ring_r + fit.radial / cos_n
    ceiling = pin_top + max(fit.radial, fit.bridge)
    return SwivelSizes(
        neck_r=r,
        head_r=head_r,
        top_r=top_r,
        tongue_w=TONGUE_W_K * r,
        tongue_h=tongue_h,
        tongue_len=clear_r + JOIN_K * r,
        slot_top=slot_top,
        relief_top=slot_top + 2.0 * layer,
        neck_top=neck_top,
        head_bottom=head_bottom,
        head_top=head_top,
        pin_top=pin_top,
        ceiling=ceiling,
        ring_r=ring_r,
        ring_h=ceiling + max(COVER_LAYERS * layer, COVER_K * r),
        clear_r=clear_r,
        trim=TRIM_K * r,
        line=float(line),
        layer=float(layer),
        fit=fit,
        n=int(n),
    )


def _needs(fit: Fit, line: float, layer: float, n: int = SEGMENTS) -> list[tuple[float, str]]:
    """(smallest scale, what needs it) for each printability rule of the module docstring."""
    cos_n = math.cos(math.pi / n)
    return [
        (
            (fit.radial + HOLD_LINES * line) / ((HEAD_K - 1.0) * NECK_R_MM * cos_n),
            f"the head must overlap its seat by {HOLD_LINES} line widths beyond fit_radial_mm",
        ),
        (TONGUE_LAYERS * layer / (TONGUE_H_K * NECK_R_MM), f"the tongue must be {TONGUE_LAYERS} layers high"),
        (2.0 * layer / (HEAD_H_K * NECK_R_MM), "the head must be 2 layers high"),
        (line / (TOP_K * NECK_R_MM), "the pin's flat top must be one line wide"),
    ]


def min_scale(fit: Fit, line: float, layer: float, n: int = SEGMENTS) -> float:
    """The smallest scale the swivel prints at with these fits and lines (module docstring)."""
    return max(s for s, _ in _needs(fit, line, layer, n))


def slot_margin(sz: SwivelSizes) -> float:
    """How much farther than the stop the tongue's slot is swept (rad): one more line width at the bore."""
    return sz.line / (sz.neck_r + sz.fit.radial)


def _nearest_r(sz: SwivelSizes) -> float:
    """Where part b's body begins: the apothem of its clearance round the ring."""
    return sz.clear_r * math.cos(math.pi / sz.n)


def rest_gap(sz: SwivelSizes, stop_deg: float) -> float:
    """The gap between the stop faces of the two bodies in the printed pose, nearest at the ring."""
    return _nearest_r(sz) * math.sin(math.radians(float(stop_deg)))


def least_stop(sz: SwivelSizes, gap: float) -> float:
    """The smallest stop angle (deg) whose stop faces stand `gap` apart in the printed pose."""
    return math.degrees(math.asin(min(1.0, gap / _nearest_r(sz))))


def tongue_gap(sz: SwivelSizes, stop_deg: float) -> float:
    """The gap round the tongue as printed. Over it there is the bridge fit. Beside it the nearest point is the slot's
    corner at the bore, farther off than the face fit, because the slot is swept beyond the stop."""
    turn = math.radians(float(stop_deg)) + slot_margin(sz)
    half = sz.tongue_w / 2.0
    side = half + sz.fit.face
    bore = sz.neck_r * math.cos(math.pi / sz.n) + sz.fit.radial
    along = math.sqrt(max(bore * bore - side * side, 0.0))
    x, y = along * math.cos(turn) - side * math.sin(turn), along * math.sin(turn) + side * math.cos(turn)
    start = math.sqrt(sz.neck_r**2 - half**2)  # where the tongue comes out of the neck
    return min(sz.fit.bridge, math.hypot(max(start - x, 0.0), max(y - half, 0.0)))


def ring_span(sz: SwivelSizes, stop_deg: float) -> float:
    """The free span of the ring's first layers over the slot: twice the distance of their farthest point, the middle of
    the front edge, from the material beside the slot (as check.fdm measures bridges)."""
    turn = math.radians(float(stop_deg)) + slot_margin(sz)
    side = sz.tongue_w / 2.0 + sz.fit.face  # of the slot, from the middle of the tongue at its last position
    bore = sz.neck_r + (sz.fit.radial + sz.line) / math.cos(math.pi / sz.n)
    inner, outer = (math.sqrt(max(r * r - side * side, 0.0)) for r in (bore, sz.ring_r))
    along = min(max(sz.ring_r * math.cos(turn), inner), outer)  # the nearest point of the slot's end wall
    x, y = along * math.cos(turn) - side * math.sin(turn), along * math.sin(turn) + side * math.cos(turn)
    return 2.0 * math.hypot(sz.ring_r - x, y)


def _section(points: list[tuple[float, float]]) -> manifold3d.CrossSection:
    signed = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]))
    return manifold3d.CrossSection([points if signed > 0 else points[::-1]])


def _box(x0: float, y0: float, x1: float, y1: float) -> manifold3d.CrossSection:
    return manifold3d.CrossSection.square((x1 - x0, y1 - y0)).translate((x0, y0))


def _grown_outline(sz: SwivelSizes, grow: float) -> manifold3d.CrossSection:
    """The pin's outline (mirrored to -r) in the apothem metric (r scaled by cos(pi/n)), grown by `grow` square to
    every edge with mitred corners: revolved after scaling back, its facets lie exactly `grow` from the pin's."""
    cos_n = math.cos(math.pi / sz.n)
    outline = sz.pin_outline()[1:-1]
    both = outline + [(-x, z) for x, z in reversed(outline)]
    return _section([(x * cos_n, z) for x, z in both]).offset(float(grow), manifold3d.JoinType.Miter, 4.0)


def _revolve(profile: manifold3d.CrossSection, n: int) -> manifold3d.Manifold:
    """Revolve the r >= 0 half of a profile about z with n segments."""
    return manifold3d.Manifold.revolve(profile ^ _box(0.0, -_BIG, _BIG, _BIG), n)


def _cavity_profile(sz: SwivelSizes) -> manifold3d.CrossSection:
    """The cavity's (r, z) profile, r >= 0 (module docstring)."""
    f = sz.fit
    cos_n = math.cos(math.pi / sz.n)
    grown = _grown_outline(sz, f.radial)
    bore = sz.neck_r * cos_n + f.radial  # apothem of the bore round the neck
    wide = bore + sz.line
    parts = [
        grown,
        _box(-bore, -1.0, bore, 0.5 * f.radial),  # open down through the bed
        _section(
            [
                (-wide, sz.tongue_h),
                (wide, sz.tongue_h),
                (wide, sz.relief_top),
                (bore, sz.relief_top + sz.line),
                (-bore, sz.relief_top + sz.line),
                (-wide, sz.relief_top),
            ]
        ),
    ]
    lift = max(0.0, f.bridge - f.radial)
    if lift > 0:
        top = grown ^ _box(-_BIG, sz.head_top, _BIG, _BIG)
        parts.append(manifold3d.CrossSection.batch_hull([top, top.translate((0.0, lift))]))
    profile = manifold3d.CrossSection.batch_boolean(parts, manifold3d.OpType.Add)
    return profile.scale((1.0 / cos_n, 1.0)) ^ _box(0.0, -_BIG, _BIG, _BIG)


def _rect_solid(r: float, z0: float, z1: float, n: int) -> manifold3d.Manifold:
    """An n-gon prism of circumradius r from z0 to z1 (revolved: the same phase as every revolved part)."""
    return _revolve(_box(0.0, z0, r, z1), n)


def _bar(width: float, length: float, z0: float, z1: float, back: float, turn_deg: float) -> manifold3d.Manifold:
    """A bar from `back` behind the axis to `length` along +x, width across, z0..z1, turned turn_deg about z."""
    bar = manifold3d.Manifold.cube((length + back, width, z1 - z0)).translate((-back, -width / 2.0, z0))
    return bar.rotate((0.0, 0.0, turn_deg))


def _wedge(center_deg: float, half_deg: float, radius: float, z0: float, z1: float) -> manifold3d.Manifold:
    """Everything within half_deg (< 90) of the direction center_deg about z, out to `radius` (a convex fan)."""
    angles = np.radians(center_deg + np.array([-half_deg, 0.0, half_deg]))
    far = 3.0 * radius
    pts = [(0.0, 0.0)] + [(far * math.cos(a), far * math.sin(a)) for a in angles]
    return manifold3d.Manifold.extrude(_section(pts), z1 - z0).translate((0.0, 0.0, z0))


def build(spec: Swivel) -> SwivelSolids:
    """The swivel solids (module docstring); E_PARAM_RANGE for a scale below min_scale or a stop outside (0, 90]."""
    scale = float(spec.scale)
    if not (math.isfinite(scale) and scale > 0):
        raise CadError("E_PARAM_RANGE", "scale must be > 0", "pass scale=1", param="scale", retry={"scale": 1.0})
    if not 0.0 < spec.stop_deg <= 90.0:
        raise CadError(
            "E_PARAM_RANGE",
            f"stop_deg must lie in (0, 90], not {spec.stop_deg:g}",
            f"pass the swing to each side before the bodies meet, e.g. {DEFAULT_STOP_DEG:g}",
            param="stop_deg",
            allowed=[0, 90],
        )
    f = spec.fit
    smallest, why = max(_needs(f, spec.line_mm, spec.layer_mm, spec.n))
    if scale < smallest - 1e-12:
        least = math.ceil(smallest * 100.0 - 1e-9) / 100.0
        raise CadError(
            "E_PARAM_RANGE",
            f"scale {scale:g} is too small for these fits and lines: {why} (scale >= {smallest:.3f})",
            f"pass scale={least:g} or more, or smaller fits",
            param="scale",
            retry={"scale": least},
        )
    sz = sizes(scale, f, spec.line_mm, spec.layer_mm, spec.n)
    n, stop, heading = sz.n, float(spec.stop_deg), float(spec.heading_deg)
    labels = {name: i + 1 for i, name in enumerate(LABELS)}
    pin = labelled(_revolve(_section(sz.pin_outline()), n), labels["pin"])
    tongue = labelled(_bar(sz.tongue_w, sz.tongue_len, 0.0, sz.tongue_h, 0.0, heading), labels["tongue"])
    ring = labelled(_rect_solid(sz.ring_r, 0.0, sz.ring_h, n), labels["ring"])
    cavity = labelled(_revolve(_cavity_profile(sz), n), labels["cavity"])
    # slot: the tongue's section widened by f_face, swept over +-(stop + margin)
    margin = math.degrees(slot_margin(sz))
    width = sz.tongue_w + 2.0 * f.face
    length = sz.clear_r + 1.0
    stations = sweep_stations(stop + margin, math.hypot(length, width / 2.0))
    bars = [_bar(width, length, -1.0, sz.slot_top, 0.0, heading + float(t)) for t in stations]
    slot = labelled(union(manifold3d.Manifold.batch_hull([a, b]) for a, b in itertools.pairwise(bars)), labels["slot"])
    # keep wedges
    half = 90.0 - stop / 2.0
    z_hi = sz.trim
    region = _rect_solid(sz.trim, -1.0, z_hi, n)
    keep_a = _wedge(heading + 180.0, half, sz.trim, -2.0, z_hi + 2.0)
    keep_b = _wedge(heading, half, sz.trim, -2.0, z_hi + 2.0) - _rect_solid(sz.clear_r, -2.0, z_hi + 2.0, n)
    add_a = ring - cavity - slot
    cut_a = union([labelled(region - keep_a, labels["keep_a"]), cavity, slot])
    add_b = union([pin, tongue])
    cut_b = labelled(region - keep_b, labels["keep_b"])
    zone = labelled(_zone(sz, heading), labels["zone"])
    move = np.array([[1.0, 0.0, 0.0, spec.x], [0.0, 1.0, 0.0, spec.y], [0.0, 0.0, 1.0, spec.z]])

    def g(m: manifold3d.Manifold) -> manifold3d.Manifold:
        return m.transform(move)

    return SwivelSolids(
        add_a=g(add_a),
        cut_a=g(cut_a),
        add_b=g(add_b),
        cut_b=g(cut_b),
        zone=g(zone),
        pin=g(pin),
        tongue=g(tongue),
        sizes=sz,
        stop_deg=stop,
        labels=labels,
    )


def _zone(sz: SwivelSizes, heading: float) -> manifold3d.Manifold:
    """The pin grown by the zone growth (polygon-exact, so it stays inside the cavity's f_radial) and the tongue's
    bar grown the same on every side (inside the slot's f_face and f_bridge)."""
    g = zone_grow(sz.fit)
    cos_n = math.cos(math.pi / sz.n)
    pin = _revolve(_grown_outline(sz, g).scale((1.0 / cos_n, 1.0)), sz.n)
    bar = _bar(sz.tongue_w + 2.0 * g, sz.tongue_len + g, -g, sz.tongue_h + g, g, heading)
    return pin + bar
