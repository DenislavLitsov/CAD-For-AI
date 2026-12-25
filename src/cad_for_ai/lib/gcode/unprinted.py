"""What the G-code leaves out of the model (section 8.13).

Every layer of the model, printed or skipped (lib/gcode/fill.layer_plan), is cut where slicers cut it, half a layer
height below its top, and compared with the lines of the object on it. A face in the middle of a layer may be printed
there or not, so a cut a quarter of a layer lower or higher is as good.

1. Does a line follow every outline? A point of an outline is bare when no line comes within half its own width plus
   SLACK_MM of it. Around bare stretches, the part of the section that no line reaches is not printed; on a skipped
   layer that is the whole section. Gaps under 0.1 mm have no outline, because slicers close them. Parts that lie over
   each other on neighbouring layers are one region.
2. Does every connected piece of a layer, such as a part of a plate, hold enough plastic? The settings in the file say
   what it needs (`infill_of`, `_asked`, `_asked_width`): its walls, solid lines near the surfaces of the model and in
   small insides, and a share of infill in the openings between, less what rounded lines lose along the outlines (LOSS)
   and at the ends of the piece (END). An opening can lie between two lines of infill and stay empty. It has lost its
   infill when it is wider than two lines of the pattern lie apart (`_LINES`), or when a pattern that repeats on every
   layer passes it on the layers below and above.

A layer with less than LEAST_SHARE of its least plastic has lost lines for certain (`Short.sure`); a smaller loss is a
doubt. Whether a gap narrower than a line is filled depends on the slicer: `narrow` names the layers where that decides,
and quirks.fill_guard asks the other layers of the slice.

Slicers leave out what is thinner than a line, also where a shape only runs out to a point or an edge. `solid` tells
such a region from one where the model is wide enough for two lines, which no geometry explains. Where one line fits in,
as into a thin wall with a chamfered rim, the region is no `tip` either. Harmless and not reported: the end of a sharp
corner seen from above (up to TIP_MM), a tip or ridge that ends early by no more than two layers or one line width, and
a dot, also at the end of a tip (up to two line widths each way), on one layer or under a line width cubed. Reported as
`minor`: a longer tip, up to TIP_MM or a fifth of the model, a larger dot, and on one layer alone a strip thinner than a
line or a spot (SPOT squared line widths) of any thickness.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import TYPE_CHECKING, Any

import manifold3d as m3d
import numpy as np

from cad_for_ai.kernel.toolpath import FEATURES
from cad_for_ai.lib.gcode.beads import (
    SAME_Z_MM,
    Beads,
    beads_of,
    inset,
    point_segment_distance,
    require_beads,
    sample_points,
    section_at,
    setting,
    shell_layers,
    stands_at,
    to_shapely,
)
from cad_for_ai.lib.gcode.fill import PlanLayer, features_known, layer_plan
from cad_for_ai.lib.gcode.parse import SQUASH

if TYPE_CHECKING:
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.toolpath import ToolpathModel

__all__ = ["LEAST_SHARE", "SLACK_MM", "TIP_MM", "Infill", "Region", "Short", "Unprinted", "infill_of", "unprinted"]

SLACK_MM = 0.25  # how much farther than half its width a line may lie from the outline (seams, inset first layers)
STEP_MM = 0.5  # points along an outline
BARE_MM = 0.5  # a layer with a shorter bare stretch in all is complete
CLOSE_MM = 0.06  # half the width of the gaps that slicers close (their slice_closing_radius is 0.049 mm)
TIP_MM = 2.0  # sharp corners (under about 10 deg) and tips end this much early
SPOT = 8.0  # a small spot on one layer, in squared line widths
SPECK_MM2 = 0.01
LEAST_SHARE = 0.9  # right layers hold 0.94 of their least plastic and more
SOLID_SHARE = 0.97  # and this much where no infill or bridge leaves a doubt
LOSS = 0.25  # plastic lost along the outlines, in line widths
END = 3.0  # and at the ends of a piece, in squared line widths
ROUGH_MM = 0.05  # an inside and the layers that cover it need no finer outlines
SHORT_MM = 2.0  # lines in gaps that are shorter do not count
PLACE_MM = 2.0  # losses at heights this near are one place, as findings this near are one (core/execute.py)
SMALL_TOL = 0.02  # an inside this near the size that is filled solid may be either
# How the lines of a pattern lie: how far apart those of one direction are at most on a layer (line widths over the
# density), and on how many layers below and above they lie at nearly the same place.
_LINES = {
    "grid": (2.0, 12),
    "triangles": (3.0, 12),
    "tri-hexagon": (3.0, 12),
    "stars": (3.0, 12),
    "alignedrectilinear": (2.0, 12),
    "cubic": (3.0, 1),
    "quartercubic": (3.0, 1),
    "gyroid": (1.3, 1),  # half a wave
    "crosshatch": (2.0, 1),
    "3dhoneycomb": (2.0, 1),
}
_OTHER_LINES = (2.0, 0)
# how much of the density asked for these lay on their emptiest layers; the others lay all of it, within a tenth
_UNEVEN = {"gyroid": 0.95, "3dhoneycomb": 0.65, "lateral-honeycomb": 0.75}
# patterns that leave layers without infill on purpose, or whose skin and skeleton have shares of their own
_HOLLOW = ("lightning", "adaptivecubic", "supportcubic", "lockedzag")


@dataclass(frozen=True)
class Infill:
    """What the settings in a G-code file promise: the walls of a layer and its infill."""

    walls: int = 1
    density: float = 0.0  # the least share of infill on a layer; 0 where layers without any are meant so
    spiral: bool = False  # one rising line prints the walls
    solid: bool = True  # no layer is meant to have an empty inside
    small_mm2: float = 0.0  # an inside smaller than this is filled solid
    apart: float = 0.0  # line widths between two lines of infill of one direction
    alike: int = 0  # on so many layers below and above the lines lie at nearly the same place
    every: int = 1  # one of so many layers holds the infill of all of them


@dataclass
class Region:
    """A piece of the model that the toolpath does not print, over neighbouring layers (model frame)."""

    layers: int = 0
    z_mm: tuple[float, float] = (0.0, 0.0)
    volume_mm3: float = 0.0
    width_mm: float = 0.0  # its thickness: the widest circle that fits into it on one layer
    at: tuple[float, float, float] = (0.0, 0.0, 0.0)  # inside it, on its middle layer
    solid: bool = False  # the model is wide enough here for two lines
    tip: bool = False  # the shape only runs out to a point or an edge here
    gap: bool = False  # the same place is printed on the layers below and above
    minor: bool = False
    # (index of the layer, polygon, whether it is the end of a sharp corner)
    parts: list[tuple[int, Any, bool]] = field(default_factory=list, repr=False)


@dataclass(frozen=True)
class Short:
    """A layer that holds less plastic than a right one. mm3 as in the toolpath."""

    k: int  # index of the layer in Unprinted.layers
    z_mm: float  # of the nozzle, in the toolpath's frame
    held_mm3: float
    least_mm3: float  # the least that a right layer holds, as far as that is certain
    places: tuple[tuple[Any, float], ...] = ()  # where lines are missing (polygon, model frame) and how much (mm3)

    @property
    def sure(self) -> bool:
        """Whether it has lost lines for certain."""
        return self.held_mm3 < LEAST_SHARE * self.least_mm3


@dataclass(frozen=True)
class Layer:
    """A layer of the model, printed or not. Heights in the model frame."""

    plan: PlanLayer
    low: float
    high: float  # where the layer or the model ends

    @property
    def height(self) -> float:
        return self.plan.height_mm if self.plan.height_mm > 0 else 0.2

    @property
    def middle(self) -> float:
        """Where the slicer cuts the model for this layer, or just under the top when the model ends there."""
        return min(self.low + self.height / 2.0, max(self.high - SAME_Z_MM, (self.low + self.high) / 2.0))

    @property
    def around(self) -> tuple[float, float]:
        """A quarter of a layer below and above, inside the model: a face between them may be printed or not."""
        quarter = (self.middle - self.low) / 2.0
        return self.middle - quarter, min(self.middle + quarter, (self.middle + self.high) / 2.0)


@dataclass(frozen=True)
class Unprinted:
    """The result of `unprinted`."""

    regions: tuple[Region, ...] = ()  # what is missing, lowest first
    short: tuple[Short, ...] = ()  # layers that lack plastic
    # layers with gaps narrower than a line that may be filled or not: z_mm to 4 decimals -> index, section
    narrow: dict[float, tuple[int, Any]] = field(default_factory=dict)
    above: tuple[float, ...] = ()  # layers printed above the model (z_mm)
    other_shape: str = ""  # the setting that prints other outlines than the model's, so nothing follows these
    layers: tuple[Layer, ...] = field(default=(), repr=False)

    def places(self, short: Iterable[Short]) -> list[Region]:
        """The places of some layers that lack plastic, most first. Layers up to PLACE_MM apart are one place, also with
        right ones between them."""
        found, out = [(s.k, where, lost) for s in short for where, lost in s.places], []
        usual = float(np.median([la.height for la in self.layers])) if found else 1.0
        for group in _stacks(found, 1.0, layers=max(2, int(PLACE_MM / usual))):
            k, where, _ = max(group, key=lambda part: part[2])
            spot, steps = where.representative_point(), sorted({part[0] for part in group})
            out.append(
                Region(
                    layers=len(steps),
                    z_mm=(self.layers[steps[0]].low, self.layers[steps[-1]].high),
                    volume_mm3=float(sum(lost for _, _, lost in group)),
                    at=(float(spot.x), float(spot.y), self.layers[k].middle),
                )
            )
        return sorted(out, key=lambda r: -r.volume_mm3)


def infill_of(tp: ToolpathModel) -> Infill:
    """The walls and the infill that the settings in the file ask for (OrcaSlicer, Bambu Studio and PrusaSlicer names).
    When it names none, only one wall is certain, and that a print without any line of infill is meant to be solid."""
    walls = setting(tp, "wall_loops", "perimeters")
    density = setting(tp, "sparse_infill_density", "fill_density")
    if walls is None or density is None:
        return Infill(solid=not (np.asarray(tp.cols["feature"]) == FEATURES.index("sparse_infill")).any())
    settings = tp.header.get("settings") or {}
    pattern = str(settings.get("sparse_infill_pattern") or settings.get("fill_pattern") or "")
    spiral = bool(setting(tp, "spiral_mode", "spiral_vase"))
    every = setting(tp, "infill_every_layers") or 1.0
    if setting(tp, "infill_combination", "automatic_infill_combination"):  # up to the width of the nozzle
        every = max(every, (setting(tp, "nozzle_diameter") or 0.4) / (setting(tp, "layer_height") or 0.2))
    small = setting(tp, "minimum_sparse_infill_area", "solid_infill_below_area") or 0.0
    given = Infill(max(0, int(walls)), spiral=spiral, solid=density >= 1.0, small_mm2=small if density > 0 else 0.0)
    if given.solid or spiral or density <= 0 or pattern in _HOLLOW:
        return given
    apart, alike = _LINES.get(pattern, _OTHER_LINES)
    group = max(1.0, setting(tp, "fill_multiline") or 1.0)  # so many lines side by side, and the gaps as much wider
    turned = str(settings.get("sparse_infill_rotate_template") or "").strip("\"' ")  # from layer to layer
    return replace(
        given,
        density=density * _UNEVEN.get(pattern, 1.0),
        apart=apart * group / density,
        alike=alike if group == 1.0 and not turned and every < 2.0 else 0,
        every=int(every + 1e-3),
    )


def unprinted(
    tp: ToolpathModel,
    mesh: MeshModel,
    to_model: np.ndarray | None = None,
    *,
    flow: float = 1.0,
    walls: int | None = None,
    first_inset_mm: float = 0.0,
) -> Unprinted:
    """Compare every layer of the model with the toolpath (see the module docstring). to_model: the 4x4 toolpath ->
    model transform (only its xy part is used; default: the inverse of the toolpath's plate transform). flow: the
    product of the flow factors in the extruded volumes. walls: fewer walls than the file's setting somewhere (a
    modifier zone). first_inset_mm: how much smaller the slicer prints the first layer on purpose (elephant-foot
    compensation; at most so much on further layers when the file's setting names them)."""
    beads = beads_of(tp)
    require_beads(beads, "compare with the model")
    if to_model is None:
        to_model = np.eye(4) if tp.plate_transform is None else np.linalg.inv(np.asarray(tp.plate_transform))
    z0, top = (float(v[2]) for v in mesh.bbox())
    dz = z0 - stands_at(tp, beads)
    xy = np.array(to_model, dtype=np.float64)
    xy[2, 3] = 0.0
    beads = beads.transformed(xy)
    layers = []
    for pl in layer_plan(beads, mesh, dz):
        low = pl.z_mm + dz - (pl.height_mm if pl.height_mm > 0 else 0.2)
        layers.append(Layer(pl, low, min(pl.z_mm + dz, top)))
    above = tuple(la.plan.z_mm for la in layers if la.plan.layer >= 0 and la.low >= top - SAME_Z_MM)
    layers = [la for la in layers if la.low < top - SAME_Z_MM]
    infill = infill_of(tp)
    if infill.spiral:
        layers = layers[:-1]  # the line ends somewhere on the last layer
    line = _width(beads, "outer_wall") or _width(beads) or 0.45
    count = min(infill.walls, infill.walls if walls is None else walls)
    foot_layers = max(1, int(setting(tp, "elefant_foot_compensation_layers") or 1)) if first_inset_mm > 0 else 0
    close = max(CLOSE_MM, setting(tp, "slice_closing_radius") or 0.0)
    other_shape = _other_shape(tp)
    flow *= _asked(tp)  # 0 for surfaces without any line: then nobody can say how much a layer holds
    sections = _Sections(mesh)
    plastic = _Plastic(tp, beads, layers, sections, infill, flow, line, count, close)
    open_over_holes = (tp.header.get("settings") or {}).get("counterbore_hole_bridging") == "partiallybridge"
    found: list[tuple[int, Any, bool]] = []
    short, narrow = [], {}
    lows, highs = np.array([(la.low, la.high) for la in layers]).reshape(-1, 2).T

    def lines_of(k: int) -> Beads:
        """The lines at the height of layer k. Parts of a plate can have layers at heights of their own: then each may
        print a piece of this one."""
        layer = layers[k]
        shared = np.flatnonzero((lows < layer.high - 0.1 * layer.height) & (highs > layer.low + 0.1 * layer.height))
        return beads.subset(np.concatenate([layers[j].plan.rows for j in shared]) if len(shared) else layer.plan.rows)

    for k, layer in enumerate(layers):
        b = lines_of(k)
        cs = sections.at(layer.middle)
        if cs.is_empty():
            continue
        less = first_inset_mm if k < foot_layers else 0.0
        if len(b) and (count == 0 or other_shape):  # nothing follows the outlines
            parts = []
        else:
            parts = _parts(layer, cs, b, sections, SLACK_MM + less, close)
        found += [
            (k, part, corner)
            for part, corner in parts
            if not (open_over_holes and _over_a_hole(part, k, layers, sections))
        ]
        if not len(b) or other_shape or not flow or (infill.spiral and k >= plastic.shells[0]):
            continue
        if len(b) > len(layer.plan.rows):  # nobody can say how much of each layer lies here
            continue
        sure, places, unsure = plastic.lacks(k, less, [p for p, _ in parts])
        if places:
            held = float(b.e.sum())
            short.append(Short(k, layer.plan.z_mm, held, held + float(sure), tuple(places)))
        elif unsure and not parts and plastic.gap <= line:
            narrow[round(layer.plan.z_mm, 4)] = k, cs
    size = [float(b) - float(a) for a, b in zip(*mesh.bbox())]
    regions = []
    for group in _stacks(found, line):
        region = Region(parts=group)
        if _describe(region, layers, sections, line, size, lines_of):
            regions.append(region)
    regions.sort(key=lambda r: r.z_mm)
    return Unprinted(tuple(regions), tuple(short), narrow, above, other_shape, tuple(layers))


class _Sections:
    """The sections of a mesh. Where only upright walls lie between two heights the section is the same: it is cut once."""

    def __init__(self, mesh: MeshModel) -> None:
        verts, tris, _ = mesh.arrays()
        corners = verts[tris.astype(np.int64)]
        sides = corners - np.roll(corners, 1, axis=1)
        across = np.abs(sides[:, 0, 0] * sides[:, 1, 1] - sides[:, 0, 1] * sides[:, 1, 0])
        longest = np.hypot(sides[..., 0], sides[..., 1]).max(axis=1)
        leaning = corners[across > 1e-3 * longest][..., 2]  # faces wider than 1 um seen from above
        order = np.argsort(leaning.min(axis=1))
        self.low, self.high = leaning.min(axis=1)[order], np.maximum.accumulate(leaning.max(axis=1)[order])
        self.faces = np.unique(leaning[np.ptp(leaning, axis=1) < 1e-6, 0])  # heights of level faces
        self.mesh = mesh
        self.known: dict[Any, Any] = {}

    def level(self, z_mm: float) -> float:
        """A height with the same section, the same one for all of them."""
        i = int(np.searchsorted(self.low, z_mm, side="right"))
        if not i or z_mm <= self.high[i - 1] or i == len(self.low):
            return round(z_mm, 6)
        return float(self.high[i - 1] + self.low[i]) / 2.0

    def cuts(self, layer: Layer) -> tuple[float, ...]:
        """The heights to cut a layer at: on either side of a face in its middle, else one."""
        low, high = np.searchsorted(self.faces, layer.around)
        return tuple(self.level(z) for z in (layer.around if low < high else [layer.middle]))

    def at(self, z_mm: float) -> Any:
        z = self.level(z_mm)
        return _once(self.known, z, lambda: section_at(self.mesh, z))


def _once(known: dict[Any, Any], key: Any, make: Callable[[], Any], most: int = 500) -> Any:
    """A value that is made once and kept; the oldest one goes when there are too many."""
    if key not in known:
        value = make()
        if len(known) >= most:
            del known[next(iter(known))]
        known[key] = value
    return known[key]


class _Piece:
    """A connected piece of a layer's section, and what a right slice holds there: mm2 of lines as high as the layer."""

    def __init__(self, section: Any, of: _Plastic, covered: Any) -> None:
        """covered: where the model lies above and below on all the layers that would make this one solid."""
        self.section, self.of, self.covered = section, of, covered

    @cached_property
    def polygon(self) -> Any:
        return to_shapely(self.section)

    @cached_property
    def inside(self) -> Any:
        """What lies inside the walls."""
        return inset(self.section, self.of.rim)

    @cached_property
    def walls(self) -> float:
        """The least that the walls hold (below 0 for a dot)."""
        line, apart = self.of.line, self.of.apart
        held = float(self.section.area()) - float(self.inside.area())
        if self.of.gap > line:  # where not all of them fit side by side, the rest stays open
            fit = (_opened(inset(self.section, line / 2.0 + i * apart), 0.4 * apart) for i in range(self.of.loops))
            held = min(held, sum(_outline(loop) for loop in fit) * apart)
        return held - LOSS * line * _outline(self.section) - END * line**2

    @cached_property
    def wide(self) -> Any:
        """The inside without the gaps that may be filled or not."""
        return _opened(self.inside.simplify(ROUGH_MM), self.of.gap / 2.0)

    @cached_property
    def openings(self) -> list[Any]:
        """What is left to the infill, unless the settings fill an inside solid because it is small."""
        if self.covered.is_empty() or self.of.infill.solid:
            return []
        parts, left = self.inside.simplify(ROUGH_MM).decompose(), self.wide
        sizes = [float(p.area()) + self.of.overlap * _outline(p) for p in parts]  # as slicers measure them
        small = [p for p, size in zip(parts, sizes) if size <= (1.0 - SMALL_TOL) * self.of.infill.small_mm2]
        if small:
            left = left - m3d.CrossSection.batch_boolean(small, m3d.OpType.Add)
        return [o for o in (left ^ self.covered).decompose() if o.area() > END * self.of.line**2]

    @cached_property
    def shapes(self) -> list[Any]:
        return [to_shapely(o) for o in self.openings]

    @cached_property
    def solid(self) -> Any:
        """What has to be solid."""
        return self.wide - m3d.CrossSection.batch_boolean(self.openings, m3d.OpType.Add)


class _Plastic:
    """The plastic of the layers against the least that a right slice holds (see the module docstring)."""

    def __init__(
        self,
        tp: ToolpathModel,
        beads: Beads,
        layers: list[Layer],
        sections: _Sections,
        infill: Infill,
        flow: float,
        line: float,
        walls: int,
        close: float,
    ) -> None:
        height = float(np.median([la.height for la in layers])) if layers else 0.2
        first = layers[0].height if layers else height
        # solid layers above a bottom and below a top
        self.shells = shell_layers(tp, "bottom", height, first) or 0, shell_layers(tp, "top", height) or 0
        if not features_known(tp):  # nobody can say what is infill, so an empty inside may be right
            infill, self.shells = Infill(infill.walls, solid=False), (0, 0)
        self.layers, self.sections, self.infill, self.flow, self.line = layers, sections, infill, flow, line
        self.beads = beads
        self.close = close  # half the width of the gaps that slicers close
        # the lines that fill up a thin wall are wider than those the file asks for, and may be most of all
        outer = _asked_width(tp, height, "outer_wall_line_width", "external_perimeter_extrusion_width") or line
        inner = _asked_width(tp, height, "inner_wall_line_width", "perimeter_extrusion_width")
        inner = inner or _width(beads, "inner_wall") or line
        self.apart = inner - SQUASH * height  # lines overlap by their round sides
        self.loops = walls
        self.rim = outer + (walls - 1) * self.apart if walls > 0 else 0.0  # width of all walls
        # how far the infill reaches into them
        self.overlap = setting(tp, "infill_wall_overlap", "infill_overlap", percent_of=self.apart) or 0.0
        if walls < 2 or not _precise_outer_wall(tp):  # it begins before the last line has lost its round side
            self.overlap += SQUASH * height / 2.0
        # so narrow a gap may stay open: no line fits in, or the file leaves out the short lines in gaps
        self.gap = line * (2.0 if (setting(tp, "filter_out_gap_fill") or 0.0) > SHORT_MM else 1.0)
        asked = _asked_width(tp, height, "sparse_infill_line_width", "infill_extrusion_width")
        self.thick = _width(beads, "sparse_infill") or max(line, asked)
        # so wide a place is crossed wherever the lines lie; slicers leave out those close to its edges
        self.reach = (infill.apart + 2.0) * self.thick if infill.apart else math.inf
        self.step = 0.5 * line if _whole_shells(tp) else 3.0 * line  # narrower steps of a slope are not filled solid
        self.cuts = [sections.cuts(layer) for layer in layers]
        self.drawn: dict[Any, Any] = {}
        self.covers: dict[Any, Any] = {}
        self.pieces: dict[Any, Any] = {}

    def lacks(self, k: int, less: float, gone: list[Any]) -> tuple[float, list[tuple[Any, float]], bool]:
        """What layer k lacks: the plastic (mm3) that is missing for certain, the places (polygons) where some is or may
        be missing with its amount, and whether narrow gaps decide. less: how much smaller the layer is printed on
        purpose; gone: the parts of it that no line reaches."""
        layer, best = self.layers[k], None
        # as it is, then without the gaps that slicers close, then on either side of a face in the middle of the layer
        cuts = [(layer.middle, 0.0), (layer.middle, self.close), *((z, self.close) for z in layer.around)]
        for z, close in dict.fromkeys((self.sections.level(z), close) for z, close in cuts):
            _, places, unsure = found = self._compare(k, self._pieces(k, z, close, less, gone))
            if best is None or (sum(e for _, e in places), unsure) < (sum(e for _, e in best[1]), best[2]):
                best = found
            if not places and not unsure:
                break
        return best

    def _compare(self, k: int, pieces: list[_Piece]) -> tuple[float, list[tuple[Any, float]], bool]:
        """`lacks` for one cut of the layer."""
        import shapely

        b = self.beads.subset(self.layers[k].plan.rows)
        full, n = self.flow * self.layers[k].height, len(pieces)  # mm3 per mm2
        owner = np.zeros(len(b), dtype=np.int64)
        if n > 1:  # lines drawn without a stop lie in one piece
            _, first, run = np.unique(b.run, return_index=True, return_inverse=True)
            owner = shapely.STRtree([p.polygon for p in pieces]).nearest(shapely.points(b.mid[first]))[run]
        is_infill, is_bridge = b.features(["sparse_infill"]), b.features(["bridge"])
        held, infill, bridge = (np.bincount(owner, b.e * these, n) / full for these in (1.0, is_infill, is_bridge))
        # 1. openings: those without a line of infill must have lost it, or may be empty
        of = np.array([i for i, p in enumerate(pieces) for _ in p.openings], dtype=np.int64)
        areas = np.array([float(o.area()) for p in pieces for o in p.openings])
        shapes = np.array([shape for p in pieces for shape in p.shapes], dtype=object)
        busy = infill[of] > 0  # holds lines of infill
        if len(np.unique(of[busy])) < busy.sum():  # several in one piece
            busy = self._laid_in(k, shapes, ["sparse_infill"]) > 0
        walls = np.array([p.walls for p in pieces])
        solid_lines = np.bincount(owner, b.e * b.features(["solid_infill", "top", "bottom"]), n) / full
        # solid lines in them could hide lost walls
        ask = ~busy | (held < LEAST_SHARE * (walls + infill + solid_lines))[of]
        laid = np.zeros(len(of))
        laid[ask] = np.minimum(self._laid_in(k, shapes[ask]) / full, areas[ask])  # by lines of any kind
        places = self._lost_infill(k, list(shapes[~busy & (laid < LEAST_SHARE * areas)]))
        sure, unsure = sum(lost for _, lost in places), False
        # 2. pieces: what lies in the openings does not make up for the rest
        inside = np.maximum(infill, np.bincount(of[busy], laid[busy], n)) + np.bincount(of[~busy], laid[~busy], n)
        if self.infill.every == 1:  # else some of it may lie on the layers beside
            # openings with infill hold their share as far as they are wide enough for the lines
            for i in np.flatnonzero(infill < self.infill.density * np.bincount(of[busy], areas[busy], n)):
                wide = [_opened(o, self.reach / 2.0) for o, it in zip(pieces[i].openings, busy[of == i]) if it]
                inside[i] = max(inside[i], self.infill.density * sum(float(o.area()) for o in wide))
        for i, p in enumerate(pieces):
            need, rest = walls[i] + inside[i], float(p.inside.area()) - areas[of == i].sum()
            if held[i] >= need + rest:
                continue
            solid, plain = float(p.solid.area()), infill[i] == bridge[i] == 0
            if plain:
                need += solid
                unsure = True
            if held[i] < (SOLID_SHARE if plain else LEAST_SHARE) * need:
                places.append((p.polygon, full * (need - held[i])))
                sure += full * (need - held[i]) if held[i] < LEAST_SHARE * need else 0.0
            elif infill[i] > 0 and bridge[i] == 0 and held[i] < LEAST_SHARE * (need + solid):
                # Slicers lay infill in a few places that should be solid, but not even that is in a wide bare one. Bridges
                # may lie apart or be thicker than the layer, so nobody can tell there.
                shape = to_shapely(p.solid)
                bare = [(q, full * q.area) for q in self._uncovered(k, _polygons(shape)) if _sides(q)[1] > self.reach]
                sure += sum(lost for _, lost in bare)
                places += bare or [(shape, full * (need + solid - held[i]))]
        return sure, places, unsure and not len(of)

    def _pieces(self, k: int, z: float, close: float, less: float, gone: list[Any]) -> list[_Piece]:
        """The pieces of layer k when it is cut at height z."""
        first, last = k - self.shells[0], k + self.shells[1]
        inner = first >= 0 and last < len(self.layers)  # else a surface of the model is near
        near = tuple(self.cuts[first : last + 1]) if inner else None

        def make() -> list[_Piece]:
            section = inset(_closed(self.sections.at(z), close), less)
            pieces = (section - _cross_section(gone) if gone else section).decompose()
            covered = self._covered(near).decompose() if inner else []
            low_x, low_y, high_x, high_y = np.array([c.bounds() for c in covered]).reshape(-1, 4).T

            def beside(piece: Any) -> Any:  # the parts of `covered` that may touch it
                x0, y0, x1, y1 = piece.bounds()
                touch = (low_x < x1) & (high_x > x0) & (low_y < y1) & (high_y > y0)
                return m3d.CrossSection.batch_boolean([covered[i] for i in np.flatnonzero(touch)], m3d.OpType.Add)

            return [_Piece(p, self, beside(p)) for p in pieces]

        return _once(self.pieces, (z, near, close, less, k if gone else -1), make, 50)

    def _covered(self, near: tuple[tuple[float, ...], ...]) -> Any:
        """Where the model lies on each of some neighbouring layers (`cuts`), as large as they may be printed and grown by a
        step."""

        def make() -> Any:
            if len(near) == 1:
                either = [self.sections.at(z).simplify(ROUGH_MM) for z in near[0]]
                return inset(m3d.CrossSection.batch_boolean(either, m3d.OpType.Add), -self.step)
            half = (len(near) + 1) // 2  # the halves come up again for the next layers
            a, b = self._covered(near[:half]), self._covered(near[-half:])
            return a if a is b else a ^ b

        return _once(self.covers, near, make)

    def _drawn(self, k: int) -> tuple[Beads, np.ndarray, Any]:
        """The lines of layer k, as geometry and in a search tree (kept, because the layers near it ask for them too)."""
        import shapely

        def make() -> tuple[Beads, np.ndarray, Any]:
            b = self.beads.subset(self.layers[k].plan.rows)
            lines = shapely.linestrings(np.stack([b.p0, b.p1], axis=1))
            return b, lines, shapely.STRtree(lines)

        return _once(self.drawn, k, make, 50)

    def _lost_infill(self, k: int, openings: list[Any]) -> list[tuple[Any, float]]:
        """The places of some openings without infill that must hold some, with the least of it (mm3)."""
        for j in range(max(0, k - self.infill.every + 1), min(k + self.infill.every, len(self.layers))):
            if j != k:  # it may hold the infill of this one
                openings = [o for o, e in zip(openings, self._laid_in(j, openings, ["sparse_infill"])) if not e]
        if not openings or not self.infill.apart:
            return []
        bare = np.array(self._uncovered(k, openings), dtype=object)
        share = self.flow * self.layers[k].height * self.infill.density
        lost = np.array([share * part.area if _sides(part)[1] > self.reach else 0.0 for part in bare])
        if self.infill.alike and (lost == 0.0).any():
            lost[lost == 0.0] = self._passing(k, bare[lost == 0.0])
        return [(part, float(amount)) for part, amount in zip(bare, lost) if amount > 0]

    def _passing(self, k: int, bare: np.ndarray) -> np.ndarray:
        """The infill (mm3) at the place of some bare parts of layer k, the smaller amount of the next layer below and the
        next one above that have lines there; 0 where one side has none."""
        import shapely

        least = self.flow * self.layers[k].height * END * self.line**2
        # near the edge slicers leave a line out, or lay the end of one along it, depending on the shape of the opening
        inner = shapely.buffer(bare, [-min(self.thick, _sides(part)[1] / 4.0) for part in bare])
        passing = np.full(len(bare), np.inf)
        for side in (-1, 1):
            found = np.zeros(len(bare))
            for j in range(k + side, k + side * (self.infill.alike + 1), side):
                left = np.flatnonzero((found == 0.0) & (passing > 0.0))
                if not len(left) or not 0 <= j < len(self.layers):
                    break
                laid = self._laid_in(j, inner[left], ["sparse_infill"])
                found[left] = np.where(laid > least, laid, 0.0)
            passing = np.minimum(passing, found)
        return passing

    def _laid_in(self, k: int, parts: Sequence[Any], features: Sequence[str] = ()) -> np.ndarray:
        """The plastic of layer k (mm3), or that of some features, in each of some polygons."""
        import shapely

        found = np.zeros(len(parts))
        if len(parts) and len(self.layers[k].plan.rows):
            b, lines, tree = self._drawn(k)
            parts = np.asarray(parts, dtype=object)
            i, j = tree.query(parts, predicate="intersects")
            if features:
                these = b.features(features)[j]
                i, j = i[these], j[these]
            inside = shapely.length(shapely.intersection(lines[j], parts[i]))
            np.add.at(found, i, b.e[j] * inside / np.maximum(shapely.length(lines[j]), 1e-9))
        return found

    def _uncovered(self, k: int, places: Sequence[Any]) -> list[Any]:
        """The parts of some polygons that no line of layer k covers and into which more than one line fits."""
        import shapely

        b, lines, tree = self._drawn(k)
        i, j = tree.query(np.asarray(places, dtype=object), predicate="intersects")
        bare = []
        for n, place in enumerate(places):
            covering, narrow = j[i == n], 0.75 * self.line
            if len(covering):
                covered = shapely.union_all(shapely.buffer(lines[covering], b.w[covering] / 2.0 + 0.1, quad_segs=2))
                place, narrow = place.difference(covered), self.line
            bare += [p for p in _polygons(place.buffer(-narrow).buffer(narrow)) if p.area > END * self.line**2]
        return bare


def _asked_width(tp: ToolpathModel, height: float, orca: str, prusa: str) -> float:
    """The width that the file asks for in some lines (mm; 0: it names none). OrcaSlicer takes a percentage of the nozzle,
    PrusaSlicer of the layer height. 0 stands for the width of all lines, and there for the slicer's own choice."""
    nozzle = setting(tp, "nozzle_diameter") or 0.4
    for name, usual, whole in ((orca, "line_width", nozzle), (prusa, "extrusion_width", height)):
        width = setting(tp, name, percent_of=whole)
        if width is not None:
            return width or setting(tp, usual, percent_of=whole) or 1.125 * nozzle
    return 0.0


def _precise_outer_wall(tp: ToolpathModel) -> bool:
    """Whether the walls lie half of what a line loses by its round sides farther inside (OrcaSlicer; it does so only when
    it prints the outer wall last)."""
    settings = tp.header.get("settings") or {}
    last = str(settings.get("wall_sequence") or "inner wall/outer wall") == "inner wall/outer wall"
    return last and bool(setting(tp, "precise_outer_wall"))


def _asked(tp: ToolpathModel) -> float:
    """The least share of its usual plastic that a line holds because the settings in the file (OrcaSlicer names) ask for
    less: flow ratios, the densities of surfaces and that of the layers above the first one, and less flow in lines under
    10 mm (0.86 at 1.5 mm)."""
    groups = [
        ("top_solid_infill_flow_ratio", "top_surface_density"),
        ("bottom_solid_infill_flow_ratio", "bottom_surface_density"),
        ("elefant_foot_layers_density",),
    ]
    if setting(tp, "set_other_flow_ratios"):
        names = ("first_layer", "outer_wall", "inner_wall", "overhang", "sparse_infill", "internal_solid_infill")
        groups += [(f"{name}_flow_ratio",) for name in names]
    given = [[setting(tp, key) for key in group] for group in groups]
    given += [[0.85]] if setting(tp, "small_area_infill_flow_compensation") else []
    return min(1.0, *(math.prod(v for v in values if v is not None) for values in given))


def _other_shape(tp: ToolpathModel) -> str:
    """The setting in the file (OrcaSlicer, PrusaSlicer) that closes holes or changes overhangs on purpose; "" without
    one."""
    settings = tp.header.get("settings") or {}
    if str(settings.get("slicing_mode") or "regular") != "regular":
        return f"slicing_mode={settings['slicing_mode']}"
    return "make_overhang_printable" if setting(tp, "make_overhang_printable") else ""


def _whole_shells(tp: ToolpathModel) -> bool:
    """Whether the file asks for solid layers under every slope, however narrow the step (OrcaSlicer and PrusaSlicer
    names; the default)."""
    choice = (tp.header.get("settings") or {}).get("ensure_vertical_shell_thickness", "ensure_all")
    return str(choice) in ("ensure_all", "enabled", "1")


def _closed(cs: Any, radius_mm: float) -> Any:
    """A section with the gaps closed that are narrower than twice the radius."""
    return inset(inset(cs, -radius_mm), radius_mm)


def _opened(cs: Any, radius_mm: float) -> Any:
    """The parts of a section that are wider than twice the radius."""
    return inset(inset(cs, radius_mm), -radius_mm)


def _cross_section(polygons: Sequence[Any]) -> m3d.CrossSection:
    """The CrossSection of shapely polygons."""
    from shapely.geometry.polygon import orient

    turned = [orient(p) for p in polygons]
    rings = [np.asarray(r.coords, dtype=np.float64)[:-1] for p in turned for r in (p.exterior, *p.interiors)]
    return m3d.CrossSection(rings) if rings else m3d.CrossSection()


def _width(b: Beads, feature: str | None = None) -> float:
    """The usual line width (mm) of a feature, or of all lines: half of their length is no wider. 0 when there are none."""
    b = b.subset((b.w > 0) & (b.features([feature]) if feature else True))
    order = np.argsort(b.w)
    along = np.cumsum(b.length[order])
    return float(b.w[order][np.searchsorted(along, along[-1] / 2.0)]) if len(b) else 0.0


def _outline(cs: Any) -> float:
    """The length of a section's outlines, holes included."""
    rings = [np.asarray(ring, dtype=np.float64) for ring in cs.to_polygons()]
    return float(sum(np.hypot(*(np.roll(r, -1, axis=0) - r).T).sum() for r in rings if len(r) >= 2))


def _stacks(found: Sequence[tuple[int, Any, Any]], reach: float, layers: int = 1) -> list[list[tuple[int, Any, Any]]]:
    """The parts (index of the layer, polygon, anything) put together over neighbouring layers, at most so many layers
    apart, when they lie within reach of each other seen from above."""
    import shapely
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    if not found:
        return []
    layer_of = np.array([k for k, _, _ in found])
    shapes = np.array([p for _, p, _ in found], dtype=object)
    pairs = [np.zeros((2, 0), dtype=np.int64)]
    for k in np.unique(layer_of):
        here, over = np.flatnonzero(layer_of == k), np.flatnonzero((layer_of > k) & (layer_of <= k + layers))
        if len(over):
            i, j = shapely.STRtree(shapes[here]).query(shapes[over], predicate="dwithin", distance=reach)
            pairs.append(np.stack([over[i], here[j]]))
    i, j = np.hstack(pairs)
    n = len(found)
    _, group = connected_components(coo_matrix((np.ones(len(i)), (i, j)), shape=(n, n)), directed=False)
    return [[found[m] for m in np.flatnonzero(group == g)] for g in range(int(group.max()) + 1)]


def _parts(layer: Layer, cs: Any, b: Beads, sections: _Sections, slack: float, close: float) -> list[tuple[Any, bool]]:
    """The polygons of a layer's section that no line reaches, and whether each is the end of a sharp corner."""
    bare = _bare(cs, b, slack)
    if len(bare) and len(b):
        cs = _closed(cs, close)
        bare = _bare(cs, b, slack)
        # with a face in the middle of the layer the slicer may have followed the outline above or below it
        if any(not len(_bare(_closed(sections.at(z), close), b, slack)) for z in layer.around):
            return []
    if not len(bare):
        return []
    section = to_shapely(cs)
    if len(b):
        pieces = _unreached(section, b, bare, slack)
    else:
        pieces = [section]
    if not pieces:
        return []
    there = [to_shapely(sections.at(z)) for z in layer.around]
    parts = [p for piece in pieces for p in _polygons(piece.intersection(there[0]).intersection(there[1]))]
    if not len(b):
        return [(p, False) for p in parts]
    out = []
    for part in parts:
        if part.area < SPECK_MM2:
            continue
        whole = next((p for p in _polygons(section) if p.intersects(part)), part)
        joined = part.area < 0.9 * whole.area  # to something that is printed
        long, short = _sides(part)
        runs_out = joined and part.area < 0.7 * long * short  # not as thick all along as a rib is
        if joined and ((runs_out and long <= TIP_MM) or part.buffer(-0.05).is_empty):
            continue
        out.append((part, runs_out and part.area > 0.8 * part.convex_hull.area))
    return out


def _over_a_hole(part: Any, k: int, layers: list[Layer], sections: _Sections) -> bool:
    """Whether a piece of layer k hangs over an opening of one of the two layers under it. With
    counterbore_hole_bridging=partiallybridge slicers cover such an opening on two layers with strips and leave the rest
    open."""
    under = (to_shapely(sections.at(layers[j].middle)) for j in range(max(0, k - 2), k))
    return any(section.intersection(part).area < 0.1 * part.area for section in under)


def _unreached(section: Any, b: Beads, bare: np.ndarray, slack: float) -> list[Any]:
    """The polygons of a section beside bare stretches of its outline that no line reaches."""
    import shapely

    points = shapely.multipoints(bare)
    out = []
    around = shapely.box(*(bare - 1.5).T, *(bare + 1.5).T)
    for blob in _polygons(shapely.union_all(around)):
        window = blob.convex_hull
        x0, y0, x1, y1 = window.bounds
        reach = b.w / 2.0 + slack
        near = (np.minimum(b.p0[:, 0], b.p1[:, 0]) - reach < x1) & (np.maximum(b.p0[:, 0], b.p1[:, 0]) + reach > x0)
        near &= (np.minimum(b.p0[:, 1], b.p1[:, 1]) - reach < y1) & (np.maximum(b.p0[:, 1], b.p1[:, 1]) + reach > y0)
        lines = shapely.linestrings(np.stack([b.p0[near], b.p1[near]], axis=1))
        printed = shapely.union_all(shapely.buffer(lines, reach[near], quad_segs=4))
        found = _polygons(section.intersection(window).difference(printed))
        out += [p for p in found if p.area >= SPECK_MM2 and p.distance(points) <= 0.05]
    return out


def _bare(cs: Any, b: Beads, slack: float) -> np.ndarray:
    """Points of the outline (n, 2) without a line within half its width plus slack; none when they add up to less
    than BARE_MM on a printed layer."""
    rings = [np.asarray(ring, dtype=np.float64) for ring in cs.to_polygons() if len(ring) >= 3]
    if not rings:
        return np.zeros((0, 2))
    pts, _, seg = sample_points(np.vstack(rings), np.vstack([np.roll(r, -1, axis=0) for r in rings]), STEP_MM)
    if not len(b):
        return pts
    bare = np.ones(len(pts), dtype=bool)
    for lines in (b.subset(b.features(["outer_wall"])), b):  # nearly always the outer walls are enough
        if len(lines) and bare.any():
            bare[bare] = ~_near(pts[bare], lines, slack)
    return pts[bare] if float(seg[bare].sum()) >= BARE_MM else np.zeros((0, 2))


def _near(pts: np.ndarray, lines: Beads, slack: float) -> np.ndarray:
    """Whether each point lies within half the width of a line plus slack."""
    from scipy.spatial import cKDTree

    samples, bead_of, _ = sample_points(lines.p0, lines.p1, 0.5)
    _, nearest = cKDTree(samples).query(pts, k=min(6, len(samples)))
    near = np.zeros(len(pts), dtype=bool)
    for col in np.asarray(nearest).reshape(len(pts), -1).T:
        bead = bead_of[col]
        near |= point_segment_distance(pts, lines.p0[bead], lines.p1[bead]) <= lines.w[bead] / 2.0 + slack
    return near


def _describe(
    region: Region,
    layers: list[Layer],
    sections: _Sections,
    line: float,
    size: list[float],
    lines_of: Callable[[int], Beads],
) -> bool:
    """Fill in the figures of a region from its parts; False when it is harmless (see the module docstring)."""
    import shapely

    by_layer: dict[int, list[Any]] = {}
    for k, part, _ in region.parts:
        by_layer.setdefault(k, []).append(part)
    steps = sorted(by_layer)
    first, last, middle = steps[0], steps[-1], steps[len(steps) // 2]
    region.layers = len(steps)
    region.z_mm = (layers[first].low, layers[last].high)
    region.volume_mm3 = float(sum(p.area * (layers[k].high - layers[k].low) for k, p, _ in region.parts))
    if region.layers == 1 and region.volume_mm3 < line**3:
        return False
    widest = max((p for _, p, _ in region.parts), key=lambda p: p.area)
    fine = max(0.01, 0.002 * _sides(widest)[0])
    region.width_mm = 2.0 * float(shapely.maximum_inscribed_circle(widest, tolerance=fine).length)
    spot = max(by_layer[middle], key=lambda p: p.area).representative_point()
    region.at = (float(spot.x), float(spot.y), layers[middle].middle)
    # on one layer: a strip that no line fits into, or a small spot
    little = region.width_mm < line or sum(p.area for _, p, _ in region.parts) <= SPOT * line * line
    little &= region.layers == 1
    if any(_share(_wide(sections, layers[k], line), by_layer[k]) > 0.2 for k in {first, middle, last}):
        region.minor, region.solid = little, not little
        return True
    height, spot_like = region.z_mm[1] - region.z_mm[0], widest.area <= 4.0 * line * line
    dot = spot_like and height <= 2.0 * line + 1e-6
    if dot and (region.layers == 1 or region.volume_mm3 < line**3):
        return False
    if sum(corner for _, _, corner in region.parts) > len(region.parts) / 2.0:
        region.tip = True
        early, room = max(_sides(p)[0] for _, p, _ in region.parts), max(size[:2])
    else:
        early, room = height, size[2]
        ends = [_goes_on(by_layer[k], k + d, layers, sections, line, lines_of) for k, d in ((first, -1), (last, 1))]
        region.gap = None not in ends
        if ends.count(None) == 1:  # printed on one side only: a tip when the shape is thin there and runs out
            up = ends[0] is not None
            far, (thin, beside) = last if up else first, ends[0] or ends[1] or (False, 0.0)
            areas = [sum(p.area for p in by_layer[k]) for k in (steps if up else steps[::-1])]
            # slicers leave out strips thinner than a line, on the first layer a wider one, and spots up to two lines wide
            if thin and (spot_like or region.width_mm < (1.5 if first == 0 else 1.25) * line):
                areas += _rest(by_layer[far], layers[far], 1 if up else -1, sections)
                # up to its very end an edge or a point holds less than 0.7 of its first layer on average
                narrows = len(areas) > 1 and sum(areas) < 0.8 * areas[0] * len(areas)
                region.tip = narrows or (region.layers == 1 and areas[0] < 0.9 * beside)
        if region.tip and height <= max(2.0 * height / region.layers, line) + 1e-6:
            return False
    region.minor = little or (early <= max(TIP_MM, 0.2 * room) if region.tip else dot)
    return True


def _rest(parts: list[Any], layer: Layer, step: int, sections: _Sections) -> list[float]:
    """The sections (mm2) of a shape beyond some parts of a layer, upwards (step 1) or downwards (-1): on the next layers,
    as far as it reaches, and right before it ends. A region can stop earlier: beside other lines, strips under 0.1 mm
    have no outline."""
    import shapely

    there, areas = shapely.union_all(parts).buffer(CLOSE_MM), []
    for n in range(6):
        quarters = [layer.middle + step * layer.height * (n + q / 4.0) for q in (1, 2, 3, 4)]
        found = [float(to_shapely(sections.at(z)).intersection(there).area) for z in quarters]
        if found[-1] < SPECK_MM2 / 10.0:
            return areas + [min(left)] if (left := [a for a in found if a >= SPECK_MM2 / 10.0]) else areas
        areas.append(found[-1])
    return areas


def _wide(sections: _Sections, layer: Layer, line: float) -> Any:
    """The parts of a layer's section that are at least two line widths wide, below its middle and above."""
    found = []
    for z in layer.around:
        inside = to_shapely(sections.at(z)).buffer(-line, join_style="mitre")
        # the limit covers square corners, but not the narrow end of a wedge
        found.append(inside.buffer(line + 1e-3, join_style="mitre", mitre_limit=1.5))
    return found[0].intersection(found[1])


def _share(wide: Any, parts: list[Any]) -> float:
    """How much of some parts lies in the wide ones."""
    return float(sum(p.intersection(wide).area for p in parts) / sum(p.area for p in parts))


def _goes_on(
    parts: list[Any],
    other: int,
    layers: list[Layer],
    sections: _Sections,
    line: float,
    lines_of: Callable[[int], Beads],
) -> tuple[bool, float] | None:
    """Whether the shape is thin (under four line widths) where it goes on, printed, on the next layer, and the area of
    the pieces it goes on in; None when it does not go on there, or no line lies there."""
    import shapely

    if not 0 <= other < len(layers) or layers[other].plan.layer < 0:
        return None
    b = lines_of(other)
    lines = shapely.linestrings(np.stack([b.p0, b.p1], axis=1))
    if not shapely.dwithin(lines, shapely.union_all(parts), line / 2.0).any():
        return None
    pieces = _polygons(to_shapely(sections.at(layers[other].middle)))
    shared = [sum(q.intersection(p).area for p in parts) for q in pieces]
    if sum(shared) < SPECK_MM2 / 10.0:
        return None
    thin = _share(_wide(sections, layers[other], 2.0 * line), parts) < 0.5
    return thin, sum(q.area for q, area in zip(pieces, shared) if area > 0)


def _polygons(geom: Any) -> list[Any]:
    """The polygons of a geometry."""
    if geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    return [p for g in getattr(geom, "geoms", ()) for p in _polygons(g)]


def _sides(part: Any) -> tuple[float, float]:
    """The sides (long, short) of the smallest rectangle around a polygon."""
    pts = np.asarray(part.convex_hull.exterior.coords, dtype=np.float64)
    along = np.diff(pts, axis=0)  # the rectangle lies along one of the sides of the hull
    along = along[np.hypot(*along.T) > 1e-9]
    along /= np.hypot(*along.T)[:, None]
    a = np.ptp(pts @ along.T, axis=0)
    b = np.ptp(pts @ np.stack([-along[:, 1], along[:, 0]]), axis=0)
    k = int(np.argmin(a * b))
    return float(max(a[k], b[k])), float(min(a[k], b[k]))
