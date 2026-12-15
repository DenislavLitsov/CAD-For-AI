"""Enclosures (section 8.6, gen.enclosure): the plan of a base and a lid around an inner space.

Base frame: x 0..ox, y 0..oy, z 0..height with ox = ix + 2 w, oy = iy + 2 w (w = wall); the cavity is x w..w + ix,
y w..w + iy, z w..w + iz; the rim is at z = w + iz. Every wall of the base is designed at least `thinnest_wall`
thick, and the corners stay as thick as the walls: corner_r (the outer vertical edges' radius) may not exceed w.

- screw: base height w + iz, lid w thick: outer (ix + 2w, iy + 2w, iz + 2w). A square post (side = tap drill + 2 w)
  fills each corner of the cavity from the floor to the rim: it joins both walls over a face at 90 deg (no pocket,
  no thin wedge), and its tapped hole (limited to keep the drill point above the floor) keeps w of material to the
  cavity and 2 w to the outer faces. The lid has clearance holes over the posts and a locating lip of four
  straight pieces (w thick, lip_h high) clearance_mm inside the walls and clearance_mm clear of the posts.
- snap: no posts; the lip is a closed ring whose two long sides carry a half-round bead (radius BEAD_R_MM) that
  snaps into a groove (radius BEAD_R_MM + clearance, concentric with the bead) in each long wall. The groove's top
  lies w below the rim and it reaches BEAD_R_MM into the wall: the thinnest wall is w - BEAD_R_MM.
- slide: the lid plate slides in along -x in grooves w/2 deep in the long walls (lid thickness + 2 clearance high)
  under a rim w/2 thick, from the -x inner wall out through the +x end, whose wall is cut down to the grooves. Only
  the -x vertical edges are rounded (a round at the door end would thin the walls beside the grooves). Base height
  = outer z = iz + 2.5 w + clearance; the thinnest wall is w/2.

The lid is planned in its print orientation: the outer face on the bed (z 0..w), the lip (and the beads) above it;
`lid_place` is the 4 x 4 transform that turns it over onto the rim (the slide lid is a plain plate and only moves).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.part.drill import point_depth

__all__ = ["BEAD_R_MM", "WALL_BAND_MM", "EnclosurePlan", "plan"]

BEAD_R_MM = 0.5
MIN_LINES_MM = 0.8  # the thinnest wall a lid feature may leave (two 0.4 mm lines)
WALL_BAND_MM = 0.025  # kept below the thinnest designed wall in the min_wall intent (measure.thickness's accuracy)
LIP_MARGIN_MM = 0.5  # lip below the bead


@dataclass(frozen=True)
class EnclosurePlan:
    """Sizes and positions of an enclosure (module docstring)."""

    lid: str
    wall: float
    clearance: float
    corner_r: float
    inner: tuple[float, float, float]
    outer: tuple[float, float, float]
    base_h: float
    lid_z: float  # the rim: where the lid's plate meets the base
    lip_h: float
    posts: tuple[tuple[float, float], ...]  # post centres (screw)
    post_size: float  # side of the square corner posts (screw)
    lip_rects: tuple[tuple[float, float, float, float], ...]  # (x0, y0, x1, y1) lip pieces (screw)
    lip_ring: tuple[tuple[float, float, float, float], tuple[float, float, float, float]] | None  # outer, inner
    beads: tuple[tuple[float, float, float], ...]  # (y, depth of the centre below the rim, x0) of each bead (snap)
    bead_len: float
    grooves: tuple[tuple[float, float, float, float], ...]  # slide grooves (x0, y0, x1, y1) in the base
    groove_z: tuple[float, float]
    end_cut: tuple[float, float, float, float] | None
    round_edges: tuple[str, ...]  # outer vertical edges to round: pairs of sides like "-x-y"
    thinnest_wall: float
    lid_place: tuple[tuple[float, ...], ...]  # 4 x 4 lid (print frame) -> base frame
    tap_depth: float | None
    engagement: float | None

    @property
    def min_wall_mm(self) -> float:
        """The min_wall intent's limit: the thinnest designed wall less WALL_BAND_MM, so the fresh base passes."""
        return round(self.thinnest_wall - WALL_BAND_MM, 6)


def _range(message: str, fix: str, param: str, retry: dict | None = None) -> CadError:
    return CadError("E_PARAM_RANGE", message, fix, param=param, retry=retry)


def plan(
    inner: tuple[float, float, float],
    wall: float,
    lid: str,
    clearance: float,
    tap_drill: float | None = None,
    corner_r: float = 0.0,
    clearance_drill: float | None = None,
) -> EnclosurePlan:
    """The plan; E_PARAM_RANGE when a size leaves no room for the lid's features or thins a wall."""
    ix, iy, iz = (float(v) for v in inner)
    w, c, rc = float(wall), float(clearance), float(corner_r)
    if min(ix, iy, iz) <= 0 or w <= 0:
        raise _range("inner sizes and wall must be > 0", "pass positive sizes", "inner_mm")
    if lid not in ("screw", "snap", "slide"):
        raise _range(f"unknown lid {lid!r}", "use screw, snap or slide", "lid")
    if c < 0:
        raise _range("lid clearance is negative", "use a nonnegative clearance", "clearance_mm")
    if lid != "screw":
        engagement_limit = BEAD_R_MM if lid == "snap" else w / 2
        # A snap must extend past the inner wall. A sliding plate must
        # enter each side groove and leave the floor below the entry cut.
        maximum = engagement_limit if lid == "snap" else min(engagement_limit, ix, iz)
        if c >= maximum - 1e-9:
            raise _range(
                f"clearance_mm {c:g} leaves no usable {lid} engagement or opens the base floor",
                f"use clearance_mm below {maximum:g} mm and review the fit",
                "clearance_mm",
                {"clearance_mm": min(0.2, maximum / 2)},
            )
    if rc > w + 1e-9:
        raise _range(
            f"corner_r_mm {rc:g} is larger than the wall {w:g}: the rounded corners would be thinner than the walls",
            f"use corner_r_mm <= {w:g}",
            "corner_r_mm",
            {"corner_r_mm": w},
        )
    ox, oy = ix + 2 * w, iy + 2 * w
    lip_h = min(iz / 2.0, max(2.0, 2.0 * w))
    x0, y0, x1, y1 = w + c, w + c, w + ix - c, w + iy - c
    posts: tuple[tuple[float, float], ...] = ()
    post_size = 0.0
    rects: tuple[tuple[float, float, float, float], ...] = ()
    ring = None
    beads: tuple[tuple[float, float, float], ...] = ()
    bead_len = 0.0
    grooves: tuple[tuple[float, float, float, float], ...] = ()
    groove_z = (0.0, 0.0)
    end_cut = None
    edges = ("+x+y", "+x-y", "-x+y", "-x-y") if rc > 0 else ()
    thinnest = w
    base_h = w + iz
    lid_z = w + iz
    tap_depth = None
    engagement = None
    if lid == "screw":
        if tap_drill is None or tap_drill <= 0:
            raise _range("the fastener has no tap drill", "pass a metric size such as M3", "fastener")
        post_size = float(tap_drill) + 2.0 * w
        half = post_size / 2.0
        tip = point_depth(tap_drill)
        if iz < 1 + tip:
            required = math.ceil((1 + tip) * 1000) / 1000
            raise _range(
                f"the {iz:g} mm posts cannot hold a 1 mm tap plus its {tip:.4g} mm point above the floor",
                f"increase inner height to at least {required:g} mm or select a smaller fastener",
                "inner_mm",
                {"inner_mm": [ix, iy, required]},
            )
        tap_depth = min(max(1.0, iz - 2.0), iz - tip)
        if clearance_drill is not None and w + half <= clearance_drill / 2 + 1e-9:
            required = (clearance_drill - tap_drill) / 4
            raise _range(
                "a lid clearance hole reaches the outside edge",
                f"use wall_mm greater than {required:g} or a smaller fastener",
                "wall_mm",
                {"wall_mm": (math.floor(required * 100) + 1) / 100},
            )
        reach = post_size + c  # from an inner wall to the lip pieces' ends
        if 2.0 * reach + 2.0 > min(ix, iy):
            raise _range(
                f"the inner space ({ix:g} x {iy:g}) is too small for four {post_size:g} mm corner posts and a lip",
                f"use an inner space of at least {2.0 * reach + 2.0:.1f} mm each way, a smaller fastener or lid=snap",
                "inner_mm",
            )
        posts = (
            (w + half, w + half),
            (w + ix - half, w + half),
            (w + ix - half, w + iy - half),
            (w + half, w + iy - half),
        )
        t = w
        rects = (
            (w + reach, y0, w + ix - reach, y0 + t),
            (w + reach, y1 - t, w + ix - reach, y1),
            (x0, w + reach, x0 + t, w + iy - reach),
            (x1 - t, w + reach, x1, w + iy - reach),
        )
    elif lid == "snap":
        engagement = BEAD_R_MM - c
        if w - BEAD_R_MM < MIN_LINES_MM - 1e-9:
            raise _range(
                f"a snap lid's grooves leave {w - BEAD_R_MM:g} mm of a {w:g} mm wall",
                f"use wall_mm >= {BEAD_R_MM + MIN_LINES_MM:g}",
                "wall_mm",
                {"wall_mm": BEAD_R_MM + MIN_LINES_MM},
            )
        depth = w + BEAD_R_MM + c  # bead centre below the rim: the groove's top is w below it
        lip_h = max(lip_h, depth + BEAD_R_MM + LIP_MARGIN_MM)
        if lip_h > iz / 2.0 + 1e-9 or min(ix, iy) <= 2 * (w + c) + 2.0:
            raise _range(
                f"the inner space ({ix:g} x {iy:g} x {iz:g}) is too small for a snap lip {lip_h:g} mm high",
                f"use inner_mm of at least {2 * lip_h:g} mm in z and {2 * (w + c) + 2.0:g} mm in x and y",
                "inner_mm",
            )
        ring = ((x0, y0, x1, y1), (x0 + w, y0 + w, x1 - w, y1 - w))
        bead_len = (x1 - x0) - 2 * w
        beads = ((y0, depth, x0 + w), (y1, depth, x0 + w))
        thinnest = w - BEAD_R_MM
    else:
        gd = w / 2.0
        engagement = gd - c
        if w - gd < MIN_LINES_MM - 1e-9:
            raise _range(
                f"a slide lid's grooves leave {w - gd:g} mm of a {w:g} mm wall",
                f"use wall_mm >= {2 * MIN_LINES_MM:g}",
                "wall_mm",
                {"wall_mm": 2 * MIN_LINES_MM},
            )
        groove_z = (w + iz - c, w + iz + w + c)
        base_h = groove_z[1] + (w - gd)
        grooves = ((w, w - gd, ox + 1.0, w), (w, w + iy, ox + 1.0, w + iy + gd))
        end_cut = (w + ix - 1e-3, w - gd, ox + 1.0, w + iy + gd)
        edges = ("-x+y", "-x-y") if rc > 0 else ()
        thinnest = w - gd
        lip_h = 0.0
    outer = (ox, oy, base_h if lid == "slide" else base_h + w)
    if lid == "slide":
        gd = w / 2.0
        place = ((1.0, 0.0, 0.0, w + c), (0.0, 1.0, 0.0, w - gd + c), (0.0, 0.0, 1.0, lid_z), (0.0, 0.0, 0.0, 1.0))
    else:  # turned over about x onto the rim: (x, y, z) -> (x, oy - y, lid_z + w - z)
        place = ((1.0, 0.0, 0.0, 0.0), (0.0, -1.0, 0.0, oy), (0.0, 0.0, -1.0, lid_z + w), (0.0, 0.0, 0.0, 1.0))
    return EnclosurePlan(
        lid=lid,
        wall=w,
        clearance=c,
        corner_r=rc,
        inner=(ix, iy, iz),
        outer=outer,
        base_h=base_h,
        lid_z=lid_z,
        lip_h=lip_h,
        posts=posts,
        post_size=post_size,
        lip_rects=rects,
        lip_ring=ring,
        beads=beads,
        bead_len=bead_len,
        grooves=grooves,
        groove_z=groove_z,
        end_cut=end_cut,
        round_edges=edges,
        thinnest_wall=thinnest,
        lid_place=place,
        tap_depth=tap_depth,
        engagement=engagement,
    )
