"""lib/gcode/unprinted.py: what the G-code leaves out of the model, on synthetic prints of known shapes (synth.mesh_print
prints, as slicers with classic walls do, nothing where the model is thinner than a line of 0.45 mm)."""

from __future__ import annotations

import math
import re
from dataclasses import asdict
from typing import Any

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.gcode import synth
from cad_for_ai.lib.gcode.beads import inset, section_at, to_shapely
from cad_for_ai.lib.gcode.unprinted import infill_of, unprinted
from cad_for_ai.testing import call


def _box(x: float, y: float, z: float, at: tuple[float, float, float] = (0, 0, 0)) -> m3d.Manifold:
    return m3d.Manifold.cube((x, y, z)).translate(at)


def _mesh(solid: m3d.Manifold) -> MeshModel:
    return MeshModel.from_manifold(solid, feature="part")


def _short(found: Any) -> list[int]:
    """The layers (from 1, of 0.2 mm) that lack plastic."""
    return [round(s.z_mm / 0.2) for s in found.short]


def _print(solid: m3d.Manifold, place: np.ndarray | None = None, **kw: Any) -> Any:
    """The toolpath of a solid as placed by a 4x4 model -> plate transform, which it records."""
    mesh = _mesh(solid)
    return synth.toolpath_of(synth.mesh_print(mesh if place is None else mesh.transform(place), **kw), place)


GIVEN = {"wall_loops": "2", "sparse_infill_density": "20%"}


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        ({}, {"walls": 1, "solid": True}),
        (
            {**GIVEN, "sparse_infill_pattern": "grid", "minimum_sparse_infill_area": "15"},
            {"density": 0.2, "small_mm2": 15, "apart": 10, "alike": 12},
        ),
        (
            {"perimeters": "3", "fill_density": "20%", "fill_pattern": "stars", "solid_infill_below_area": "70"},
            {"walls": 3, "density": 0.2, "small_mm2": 70, "apart": 15, "alike": 12},
        ),
        ({**GIVEN, "sparse_infill_pattern": "gyroid"}, {"density": 0.19, "apart": 6.5, "alike": 1}),
        ({**GIVEN, "sparse_infill_pattern": "zigzag"}, {"density": 0.2, "apart": 10}),
        ({**GIVEN, "sparse_infill_pattern": "3dhoneycomb"}, {"density": 0.13, "apart": 10, "alike": 1}),
        (
            {**GIVEN, "sparse_infill_pattern": "grid", "fill_multiline": "3", "sparse_infill_rotate_template": "0,30"},
            {"density": 0.2, "apart": 30},
        ),
        ({**GIVEN, "sparse_infill_density": "100%", "infill_combination": "1"}, {"solid": True}),
        ({**GIVEN, "sparse_infill_density": "0%"}, {}),
        ({**GIVEN, "sparse_infill_pattern": "lightning"}, {}),
        (
            {"perimeters": "2", "fill_density": "20%", "fill_pattern": "grid", "infill_every_layers": "2"},
            {"density": 0.2, "apart": 10, "every": 2},
        ),
        (
            {**GIVEN, "sparse_infill_pattern": "cubic", "infill_combination": "1", "layer_height": "0.0799999"},
            {"density": 0.2, "apart": 15, "every": 5},
        ),
        ({**GIVEN, "sparse_infill_density": "0%", "spiral_mode": "1"}, {"spiral": True}),
    ],
)
def test_walls_and_infill_come_from_the_file(settings: dict[str, str], expected: dict[str, Any]) -> None:
    """The settings of OrcaSlicer and PrusaSlicer files. Some patterns lay less on some layers than asked. Lines laid in
    groups of three lie three times as far apart, and a template turns them from layer to layer. Only a file that asks
    for 100 % infill, or for nothing, promises an inside without openings."""
    found = asdict(infill_of(synth.toolpath_of(synth.GcodeWriter(settings=settings).text())))
    usual = {"walls": 2, "density": 0, "spiral": False, "solid": False, "small_mm2": 0, "apart": 0}
    want = {**usual, "alike": 0, "every": 1, **expected}
    assert {k: pytest.approx(v) if isinstance(v, float) else v for k, v in want.items()} == found


def test_a_missing_fin_on_a_turned_part() -> None:
    """A plate with a 0.3 x 9 mm fin, 6 mm high, turned by 25 deg and moved: all 30 layers of the fin, 0.3 x 9 x 6 =
    16.2 mm3, are missing, and the place lies in the fin in the model's own frame. The plate alone misses nothing."""
    turn = math.radians(25)
    place = np.array(
        [[math.cos(turn), -math.sin(turn), 0, 95], [math.sin(turn), math.cos(turn), 0, 130], [0, 0, 1, 0], [0, 0, 0, 1]]
    )
    plate = _box(14, 11, 2)
    fin = plate + _box(0.3, 9, 6.1, (4, 1, 1.9))
    assert unprinted(_print(plate, place), _mesh(plate)).regions == ()
    (region,) = unprinted(_print(fin, place), _mesh(fin)).regions
    assert region.layers == 30 and region.volume_mm3 == pytest.approx(16.2, rel=1e-3)
    assert region.z_mm == pytest.approx((2.0, 8.0)) and region.width_mm == pytest.approx(0.3, abs=0.02)
    x, y, _ = region.at
    assert 4 <= x <= 4.3 and 1 <= y <= 10
    assert not region.solid and not region.tip and not region.minor


def test_tips_and_dots() -> None:
    """What a shape only runs out to: a ridge 0.4 mm high above the last line is no loss; a tapered fin that gets
    thinner than a line over its last 4 of 18 mm is a tip, over half its height a loss. A peg 0.4 mm thick and 0.8 mm
    high is a dot, one of 3 mm height a loss. The last 0.7 mm of a needle hold less than a line width cubed."""

    def ridge(half_mm: float, high_mm: float) -> m3d.Manifold:
        roof = m3d.CrossSection([[(-half_mm, 0), (half_mm, 0), (0, high_mm)]])
        return m3d.Manifold.extrude(roof, 12).rotate((90, 0, 0)).translate((8, 13, 2)) + _box(16, 14, 2.05)

    found = {
        "roof": ridge(5, 5),
        "tip": ridge(1.0, 18),
        "fin": ridge(0.35, 12),
        "dot": _box(16, 14, 2) + _box(0.4, 0.4, 0.8, (5, 6, 2)),
        "peg": _box(16, 14, 2) + _box(0.4, 0.4, 3, (5, 6, 2)),
        "needle": _box(16, 14, 2) + m3d.Manifold.cylinder(8, 2.4, 0, 32).translate((6, 7, 2)),
    }
    kinds = {}
    for name, solid in found.items():
        kinds[name] = [(r.tip, r.minor, r.solid) for r in unprinted(_print(solid), _mesh(solid)).regions]
    assert kinds == {
        "roof": [],
        "tip": [(True, True, False)],
        "fin": [(True, False, False)],
        "dot": [(False, True, False)],
        "peg": [(False, False, False)],
        "needle": [],
    }


def test_a_sharp_edge_that_ends_on_something() -> None:
    """The upper edge of a steep wedge ends on a tube that goes on. The wedge gets thinner by 0.118 mm per layer: from
    0.41 mm on no line fits in, and the last 0.06 mm are no loss worth a word. The place is the end of the wedge and not a
    gap in it, because nothing is printed above. Two layers of 0.3 mm in the middle of a fin of 0.6 mm are a gap."""
    tube = _tube(5, 2, 20).translate((-4.6, 5, 0))
    side = m3d.CrossSection([[(0, 0), (10, 0), (5, 17)]])
    wedge = m3d.Manifold.extrude(side, 12).rotate((90, 0, 90)) + tube
    (edge,) = unprinted(_print(wedge), _mesh(wedge)).regions
    assert edge.layers == 3 and edge.z_mm == pytest.approx((16.2, 16.8)) and 0.3 < edge.width_mm < 0.42
    assert (edge.gap, edge.tip, edge.minor, edge.solid) == (False, True, True, False)
    fin = _box(12, 0.6, 6, (0, 4.7, 0)) - _box(13, 0.3, 0.4, (0.5, 4.7, 3)) + tube
    (notch,) = unprinted(_print(fin), _mesh(fin)).regions
    assert notch.layers == 2 and notch.z_mm == pytest.approx((3.0, 3.4))
    assert (notch.gap, notch.tip, notch.minor, notch.solid) == (True, False, False, False)


@pytest.mark.parametrize("beside", [False, True], ids=["alone", "beside a post"])
@pytest.mark.parametrize("deg", [55, 80])
def test_a_ridge_beside_something_higher(deg: float, beside: bool) -> None:
    """The edge of a ridge with one upright side is thinner than a line of 0.45 mm over its last 0.64 mm (55 deg) or 2.55 mm
    (80 deg). Slicers end it there, with or without a post beside it whose lines go on: no loss, or a small one."""
    high = 6 * math.tan(math.radians(deg))
    side = m3d.CrossSection([[(0, 0), (6, 0), (0, high)]])
    solid = _box(30, 20, 2) + m3d.Manifold.extrude(side, 14).rotate((90, 0, 0)).translate((4, 17, 2))
    if beside:
        solid += m3d.Manifold.cylinder(high + 5, 3, 3, 48).translate((24, 10, 2))
    for region in unprinted(_print(solid), _mesh(solid)).regions:
        assert region.tip and region.minor and not region.gap
        assert region.z_mm[0] > 2 + high - 0.45 * math.tan(math.radians(deg)) - 0.2


@pytest.mark.parametrize("beside", [False, True], ids=["alone", "beside a post"])
@pytest.mark.parametrize("more", [0.1, 0.125])
def test_a_blade_with_a_round_profile(more: float, beside: bool) -> None:
    """A petal, 1.4 mm thick at its foot and 9 mm high with an elliptic profile, is thinner than a line over its last two
    layers. The last one still holds 0.7 of the one before, but right after it the blade ends in an edge: no loss."""
    z = np.linspace(0, 9, 60)
    half = 0.7 * np.sqrt(1 - (z / 9) ** 2)
    side = m3d.CrossSection([[*zip(half, z), *zip(-half[-2::-1], z[-2::-1])]])
    solid = _box(30, 20, 2) + m3d.Manifold.extrude(side, 14).rotate((90, 0, 0)).translate((10, 17, 3 + more))
    solid += _box(1.4, 14, 1.2, (9.3, 3, 1.95))
    if beside:
        solid += m3d.Manifold.cylinder(16, 3, 3, 48).translate((23, 10, 2))
    for region in unprinted(_print(solid), _mesh(solid)).regions:
        assert region.tip and region.minor


def test_the_point_of_a_pyramid() -> None:
    """Slicers leave out small spots up to nearly two lines wide. A pyramid of 75 deg ends 1.2 mm early beside a post, where
    it is 0.64 mm wide: a small loss, although a line would fit into a wall of that width."""
    slope = math.tan(math.radians(75))
    pyramid = m3d.Manifold.extrude(m3d.CrossSection.square((8, 8), True), 4 * slope, scale_top=(0, 0)).translate(
        (9, 10, 2)
    )
    post = m3d.Manifold.cylinder(24, 3, 3, 48).translate((22, 10, 2))
    whole, end = _box(30, 20, 2) + pyramid + post, 2 + (4 - 0.33) * slope
    given = _box(30, 20, 2) + (pyramid ^ _box(40, 40, end)) + post
    (point,) = unprinted(_print(given), _mesh(whole)).regions
    assert point.width_mm > 1.25 * 0.45 and point.z_mm[0] == pytest.approx(end, abs=0.2)
    assert (point.tip, point.minor, point.solid) == (True, True, False)


def test_a_pin_that_lost_its_end() -> None:
    """A pin of 0.6 mm with a round end, 8 mm high, ends 1.4 mm early beside a post. Only its last 0.3 mm get narrower: it
    does not run out to a point, it was left out."""
    pin = m3d.Manifold.cylinder(5.7, 0.3, 0.3, 32) + m3d.Manifold.sphere(0.3, 32).translate((0, 0, 5.7))
    pin, post = pin.translate((9, 10, 2)), m3d.Manifold.cylinder(12, 3, 3, 48).translate((22, 10, 2))
    whole, given = (_box(30, 20, 2) + end + post for end in (pin, pin ^ _box(40, 40, 6.6)))
    (lost,) = unprinted(_print(given), _mesh(whole)).regions
    assert lost.z_mm[0] == pytest.approx(6.6) and lost.layers >= 6
    assert (lost.tip, lost.minor, lost.gap) == (False, False, False)


@pytest.mark.parametrize("beside", [False, True], ids=["alone", "beside a post"])
def test_a_chamfered_rim_that_lost_its_last_layers(beside: bool) -> None:
    """The rim of a wall of 0.8 mm has a chamfer of 0.25 mm on both sides, so its last layers get smaller too. But a line
    fits into them: when the last two are missing they were lost, and the wall does not just run out."""
    rim = m3d.CrossSection([[(0, 0), (0.8, 0), (0.8, 7.75), (0.55, 8), (0.25, 8), (0, 7.75)]])
    wall = _box(24, 30, 2) + m3d.Manifold.extrude(rim, 26).rotate((90, 0, 0)).translate((4, 28, 2))
    post = m3d.Manifold.cylinder(12, 3, 3, 48).translate((16, 12, 2)) if beside else m3d.Manifold()
    assert unprinted(_print(wall + post), _mesh(wall + post)).regions == ()
    (lost,) = unprinted(_print((wall ^ _box(40, 40, 9.6)) + post), _mesh(wall + post)).regions
    assert (
        lost.layers == 2 and lost.z_mm == pytest.approx((9.6, 10.0)) and lost.width_mm == pytest.approx(0.8, abs=0.02)
    )
    assert (lost.tip, lost.minor, lost.solid) == (False, False, False)


def test_what_one_layer_lacks() -> None:
    """A stroke 0.3 mm wide that is raised by one layer is thinner than a line: a small loss, over two layers a real one.
    A lost spot of one layer that is wide enough to print is a small loss as well when it is under 8 line widths
    squared (1.62 mm2), here the last layer of a peg of 1.2 x 1.2 or 2 x 0.7 mm, but not of one of 3 x 2 or 4 x 0.7 mm."""
    plate = _box(20, 15, 2)
    for layers, minor in ((1, True), (2, False)):
        raised = plate + _box(0.3, 9, 0.2 * layers, (6, 3, 2))
        (stroke,) = unprinted(_print(raised), _mesh(raised)).regions
        assert (stroke.layers, stroke.minor, stroke.solid) == (layers, minor, False)
        assert stroke.volume_mm3 == pytest.approx(0.54 * layers, rel=0.01)
    for x, y, solid, minor in (
        (1.2, 1.2, False, True),
        (2, 0.7, False, True),
        (3, 2, True, False),
        (4, 0.7, False, False),
    ):
        given, whole = (plate + _box(x, y, z, (6, 3, 2)) for z in (3.8, 4.0))
        (spot,) = unprinted(_print(given), _mesh(whole)).regions
        assert (spot.layers, spot.solid, spot.minor) == (1, solid, minor), (x, y)


def test_a_thin_wall_that_lost_its_last_layer() -> None:
    """The last layer of a box with walls of 0.8 mm is under two lines thick but as thick as the one below it, so it is no
    tip that ends early. The last layer of a roof, 0.2 mm wide above one of 0.6 mm, is."""
    cup = _box(30, 22, 12) - _box(28.4, 20.4, 12, (0.8, 0.8, 1))
    (rim,) = unprinted(_print(cup ^ _box(40, 40, 11.8)), _mesh(cup)).regions
    assert rim.layers == 1 and rim.volume_mm3 == pytest.approx(16.1, abs=0.1)
    assert not rim.tip and not rim.minor and rim.z_mm == pytest.approx((11.8, 12.0))
    roof = m3d.Manifold.extrude(m3d.CrossSection([[(0, 0), (10, 0), (5, 5)]]), 12).rotate((90, 0, 0))
    assert unprinted(_print(roof), _mesh(roof)).regions == ()


def _infill(paths: list[list[tuple[float, float]]], feature: str = "sparse_infill") -> str:
    """The text of some lines of infill, to put behind a layer of 0.2 mm."""
    g = synth.GcodeWriter()
    for path in paths:
        g.path(path, feature, 0.45, 0.2)
    return "\n".join(g.lines[g.lines.index(f";TYPE:{feature}") - 1 :]) + "\n"


def _hatch(
    solid: m3d.Manifold, z: float, deg: float, apart: float, shift: float = 0.0
) -> list[list[tuple[float, float]]]:
    """Lines of infill in one direction, `apart` mm from each other, inside the two walls of a solid at height z."""
    import shapely

    inside = to_shapely(inset(section_at(_mesh(solid), z), 0.9))
    along = np.array([math.cos(math.radians(deg)), math.sin(math.radians(deg))])
    across = np.array([-along[1], along[0]])
    steps = [across * (shift + apart * i) for i in range(-40, 41)]
    clipped = shapely.intersection(shapely.linestrings([(p - 99 * along, p + 99 * along) for p in steps]), inside)
    parts = shapely.get_parts(clipped[~shapely.is_empty(clipped)])
    return [list(line.coords) for line in parts if line.length > 0.5]


def _layers(text: str) -> list[str]:
    return re.split(r"(?=^;LAYER_CHANGE)", text, flags=re.MULTILINE)


def test_lost_walls_behind_infill() -> None:
    """Layers 20 to 24 of an 8 mm wide bar lack their inner walls. The infill between the walls does not make up for
    them."""
    bar = _box(30, 8, 9)
    texts = [synth.mesh_print(_mesh(bar), loops=n, settings=SPARSE) for n in (None, 2)]
    solid, walls = (_layers(t) for t in texts)
    sparse = _infill([[(x, 1.1), (x + 1.5, 6.9)] for x in range(2, 28, 3)])
    layers = [part if not 4 < k <= 41 else walls[k] + sparse for k, part in enumerate(solid)]
    assert unprinted(synth.toolpath_of("".join(layers)), _mesh(bar)).short == ()
    for k in range(21, 26):
        layers[k] = re.sub(
            r"(;TYPE:inner_wall\n)((?:[^;].*\n)*)", lambda m: m[1] + re.sub(r" E\S+", "", m[2]), layers[k]
        )
    found = unprinted(synth.toolpath_of("".join(layers)), _mesh(bar))
    assert _short(found) == [21, 22, 23, 24, 25] and all(s.sure for s in found.short)


def test_lost_walls_behind_solid_lines() -> None:
    """Half of the inside of a bar holds infill and the other half solid lines, as under a roof that begins there. When
    layers 20 to 22 lose their inner walls, a fifth of their plastic, these solid lines do not make up for them."""
    bar, half = _box(40, 8, 9), _box(18, 6, 9, (21, 1, 0))
    solid, walls = (_layers(synth.mesh_print(_mesh(bar), loops=n, settings=SPARSE)) for n in (None, 2))
    lines = _infill(_hatch(_box(20, 8, 9), 3, 45, 5.4))
    lines += _infill([[(x, 1.1), (x, 6.9)] for x in np.arange(half.bounding_box()[0], 39, 0.41)], "solid_infill")
    layers = [text if not 4 < k <= 41 else walls[k] + lines for k, text in enumerate(solid)]
    assert unprinted(synth.toolpath_of("".join(layers)), _mesh(bar)).short == ()
    for k in range(20, 23):
        layers[k] = re.sub(
            r"(;TYPE:inner_wall\n)((?:[^;].*\n)*)", lambda m: m[1] + re.sub(r" E\S+", "", m[2]), layers[k]
        )
    found = unprinted(synth.toolpath_of("".join(layers)), _mesh(bar))
    assert _short(found) == [20, 21, 22] and all(s.sure for s in found.short)


def _wall_print(
    whole: m3d.Manifold, hollow: m3d.Manifold, layers: range, settings: dict[str, Any] | None = None
) -> Any:
    """A solid print whose given layers hold two walls only, those of `hollow` (what the solid has on these layers)."""
    texts = [synth.mesh_print(_mesh(s), loops=n, settings=settings) for s, n in ((whole, None), (hollow, 2))]
    solid, walls = (_layers(t) for t in texts)
    return synth.toolpath_of("".join(walls[k] if k - 1 in layers else part for k, part in enumerate(solid)))


SPARSE = {
    "wall_loops": 2,
    "sparse_infill_density": "15%",
    "sparse_infill_pattern": "grid",
    "top_shell_layers": 4,
    "bottom_shell_layers": 4,
}


def test_a_small_inside_without_infill() -> None:
    """A post of 6 mm on a plate: its inside is 4.3 mm wide, and lines of 15 % infill lie 6 mm apart, so none may cross
    it. Its layers hold two walls (0.48 of the section) and are right up to the four solid ones at the top. When these
    are hollow too, or when the file asks for 100 % infill, plastic is missing. An inside of 16 x 11 mm must hold
    infill."""
    post = _box(24, 16, 3) + m3d.Manifold.cylinder(7, 3, 3, 48).translate((8, 7, 3))
    given = _wall_print(post, post, range(15, 46), SPARSE)
    found = unprinted(given, _mesh(post))
    assert found.short == () and found.regions == () and not found.narrow
    top = unprinted(_wall_print(post, post, range(15, 50), SPARSE), _mesh(post))
    assert _short(top) == [47, 48, 49, 50] and not top.narrow
    full = unprinted(_wall_print(post, post, range(15, 46), {**SPARSE, "sparse_infill_density": "100%"}), _mesh(post))
    assert _short(full) == list(range(16, 47))
    wide = _box(24, 16, 3) + _box(18, 13, 7, (2, 1, 3))
    assert len(unprinted(_wall_print(wide, wide, range(15, 46), SPARSE), _mesh(wide)).short) == 31


def _tube(r: float, wall: float, h: float) -> m3d.Manifold:
    return m3d.Manifold.cylinder(h, r, r, 64) - m3d.Manifold.cylinder(h + 2, r - wall, r - wall, 64).translate(
        (0, 0, -1)
    )


NARROW = {
    "a tube with a wall of 7 mm": _tube(16, 7, 6),
    "a frame": _box(34, 25, 6) - _box(22, 13, 9, (6, 6, -1)),
    "a long bar": _box(44, 5, 6),
    "an angle": _box(26, 6, 6) + _box(6, 24, 6),
}


@pytest.mark.parametrize("pattern", ["grid", "cubic", "rectilinear", "gyroid"])
@pytest.mark.parametrize("name", list(NARROW))
def test_a_narrow_inside_that_lines_must_cross(name: str, pattern: str) -> None:
    """The inside of these parts is only 3.3 to 5.3 mm wide, less than the 6 mm between two lines of a grid with 15 %.
    But it goes round a corner, so lines must cross it somewhere. Without any it has lost its infill, on two layers, on
    ten or on all that the solid layers leave open. Only a straight bar can lie between two lines."""
    part, settings = NARROW[name], {**SPARSE, "sparse_infill_pattern": pattern}
    for first, last in ((12, 14), (10, 20), (4, 26)):
        found = unprinted(_wall_print(part, part, range(first, last), settings), _mesh(part))
        assert _short(found) == (list(range(first + 1, last + 1)) if name != "a long bar" else [])
        assert found.regions == () and all(s.sure for s in found.short)


def test_a_narrow_inside_with_its_lines() -> None:
    """The same parts with the lines of a grid, each of them one line where it can be, are right."""
    for part in NARROW.values():
        solid, walls = (_layers(synth.mesh_print(_mesh(part), loops=n, settings=SPARSE)) for n in (None, 2))
        for k in range(5, 27):
            solid[k] = walls[k] + _infill([*_hatch(part, 3, 45, 5.4), *_hatch(part, 3, 135, 5.4)])
        assert unprinted(synth.toolpath_of("".join(solid)), _mesh(part)).short == ()


@pytest.mark.parametrize(
    ("asked", "lost"),
    [
        ({"sparse_infill_line_width": "0.45"}, True),
        ({"sparse_infill_line_width": "125%"}, True),  # of the nozzle: 0.5 mm
        ({"infill_extrusion_width": "250%"}, True),  # of the layer height: 0.5 mm
        ({"sparse_infill_line_width": "0.8"}, False),
        ({"sparse_infill_line_width": "200%"}, False),
    ],
)
def test_wide_lines_of_infill_lie_farther_apart(asked: dict[str, str], lost: bool) -> None:
    """A block of 10 mm whose file has no line of infill at all. Lines of 0.45 or 0.5 mm would lie 6 or 6.7 mm apart and
    must cross its inside. Lines of 0.8 mm, which the file asks for, lie 10.7 mm apart and may miss it."""
    block = _box(10, 10, 6)
    found = unprinted(
        _wall_print(block, block, range(4, 26), {**SPARSE, "nozzle_diameter": 0.4, **asked}), _mesh(block)
    )
    assert len(found.short) == (22 if lost else 0)


WIDTHS = {
    "OrcaSlicer": {"outer_wall_line_width": "0.45", "inner_wall_line_width": "0.45"},
    "OrcaSlicer, of the nozzle": {"outer_wall_line_width": "112.5%", "inner_wall_line_width": "112.5%"},
    "OrcaSlicer, one width for all": {"inner_wall_line_width": "0", "line_width": "0.45"},
    "OrcaSlicer, left to the slicer": {"inner_wall_line_width": "0", "line_width": "0"},
    "PrusaSlicer, of the layer height": {"perimeter_extrusion_width": "225%"},
    "not named": {},
}


@pytest.mark.parametrize("asked", list(WIDTHS.values()), ids=list(WIDTHS))
def test_wide_lines_in_thin_walls(asked: dict[str, str]) -> None:
    """Arachne fills walls of 2 mm with inner lines of 0.64 mm instead of 0.45. A round eye with such a wall holds more
    lines than the 60 mm long wall beside it, whose inner lines are 0.45 mm wide and whose inside may lie between two
    lines of infill. Nothing is missing there. Without its inner walls three layers lack a third of their plastic."""
    bar, eye = _box(60, 3, 6), _tube(6, 2, 6).translate((20, 14, 0))
    settings = {**SPARSE, "nozzle_diameter": 0.4, **asked}
    solid, walls = (_layers(synth.mesh_print(_mesh(bar), loops=n, settings=settings)) for n in (None, 2))
    beside = [_inner(text, 0.6 / 0.407).split("\n", 3)[-1] for text in _layers(synth.mesh_print(_mesh(eye), loops=2))]
    layers = [text if not k else (walls[k] if 4 < k < 27 else text) + beside[k] for k, text in enumerate(solid)]
    assert unprinted(synth.toolpath_of("".join(layers)), _mesh(bar + eye)).short == ()
    for k in range(14, 17):
        layers[k] = _inner(walls[k], 0.0) + beside[k]
    found = unprinted(synth.toolpath_of("".join(layers)), _mesh(bar + eye))
    assert _short(found) == [14, 15, 16] and all(s.sure for s in found.short)


def test_a_cup_whose_walls_have_wide_lines() -> None:
    """A cup with walls of 2 mm, 18 mm high, on a foot 4 mm thick, without infill: nearly all inner lines are 0.64 mm wide,
    by number and by length, but those in the foot have the 0.45 mm that the file asks for."""
    foot, cup = m3d.Manifold.cylinder(4, 22, 22, 64), _tube(16, 2, 18).translate((0, 0, 4))
    settings = {**SPARSE, "sparse_infill_density": "0%", "inner_wall_line_width": "0.45"}
    solid, walls = (_layers(synth.mesh_print(_mesh(foot + cup), loops=n, settings=settings)) for n in (None, 2))
    layers = [
        text if k < 5 or 17 <= k <= 20 else _inner(walls[k], 0.6 / 0.407) if k > 20 else walls[k]
        for k, text in enumerate(solid)
    ]
    assert unprinted(synth.toolpath_of("".join(layers)), _mesh(foot + cup)).short == ()


def _inner(layer: str, share: float) -> str:
    """A layer whose inner walls hold so much of their plastic."""
    return re.sub(
        r"(;TYPE:inner_wall\n)((?:;WIDTH.*\n|[^;].*\n)*)",
        lambda m: m[1] + re.sub(r" E(\S+)", lambda e: f" E{share * float(e[1]):.7f}" if share else "", m[2]),
        layer,
    )


def _comb(rib: float, length: float) -> m3d.Manifold:
    ribs = [_box(rib, length, 6, (2 + 6 * i, 2, 2)) for i in range(3)]
    return m3d.Manifold.batch_boolean([_box(20, length + 4, 2.01), *ribs], m3d.OpType.Add)


def test_a_small_inside_that_is_filled_solid() -> None:
    """Ribs 3 mm thick with an inside of 1.29 mm between their walls. Slicers fill an inside of up to 15 mm2 solid and
    measure it with the overlap of the infill and the walls, here 0.061 mm: 1.408 x 9.608 mm = 13.53 mm2 for a rib of
    11.2 mm, 15.64 mm2 for one of 12.7 mm. Two layers of walls only have lost their plastic in the first case. In the
    second the inside is left to the infill and may lie between two lines. Without precise_outer_wall, or when the outer
    wall comes first, slicers see 0.021 mm more on every side, 14.0 mm2 for the shorter rib."""
    settings = {**SPARSE, "minimum_sparse_infill_area": 15, "infill_wall_overlap": "15%"}

    def found(length: float, settings: dict[str, Any]) -> Any:
        comb = _comb(3, length)
        return unprinted(_wall_print(comb, comb, range(22, 24), settings), _mesh(comb))

    lost = found(11.2, settings)
    assert _short(lost) == [23, 24]
    for short in lost.short:
        assert 0.7 < (short.least_mm3 - short.held_mm3) / (3 * (3 - 1.714) * (11.2 - 1.714) * 0.2) <= 1.01
        # what is missing lies in the ribs, one place in each
        assert len(short.places) == 3
        assert sum(lost for _, lost in short.places) == pytest.approx(short.least_mm3 - short.held_mm3, rel=1e-6)
    assert found(12.7, settings).short == ()
    # an inside so near the limit may be left to the infill
    assert found(11.2, {**settings, "minimum_sparse_infill_area": 13.5}).short == ()
    for more, solid in (
        ({}, False),
        ({"precise_outer_wall": "1"}, True),
        ({"precise_outer_wall": "1", "wall_sequence": "outer wall/inner wall"}, False),
    ):
        assert _short(found(11.2, {**settings, "minimum_sparse_infill_area": 13.9, **more})) == [23, 24] * solid


BESIDE = {
    "a tube": (_tube(9, 5.5, 6), True),
    "a comb": (_comb(3, 10), True),
    "a post that may lie between two lines": (m3d.Manifold.cylinder(6, 3.2, 3.2, 32), False),
}


@pytest.mark.parametrize("case", list(BESIDE.values()), ids=list(BESIDE))
def test_one_part_of_a_plate_lost_its_infill(case: tuple[m3d.Manifold, bool]) -> None:
    """A block with a grid of infill and another part beside it. On two layers this part has walls only: a tube without
    its infill and a comb without the solid lines in its ribs have lost plastic, whatever the block holds."""
    part, lost = case
    block, part = _box(20, 15, 6), part.translate((40, 12, 0))
    plate = block + part
    settings = {**SPARSE, "minimum_sparse_infill_area": 15, "infill_wall_overlap": "15%"}
    layers, walls, beside = (
        _layers(synth.mesh_print(_mesh(s), loops=n, settings=settings))
        for s, n in ((plate, None), (plate, 2), (part, None))
    )
    grid = _infill([*_hatch(block, 3, 45, 5.4), *_hatch(block, 3, 135, 5.4)])
    for k in range(5, 27):
        layers[k] = _layers(synth.mesh_print(_mesh(block), loops=2))[k] + beside[k].split("\n", 3)[3] + grid
    assert unprinted(synth.toolpath_of("".join(layers)), _mesh(plate)).short == ()
    for k in (15, 16):
        layers[k] = walls[k] + grid
    found = unprinted(synth.toolpath_of("".join(layers)), _mesh(plate))
    assert _short(found) == ([15, 16] if lost else [])
    # the finding names one place for both layers, and it lies in this part
    places = found.places(found.short)
    assert len(places) == (3 if part.num_tri() < 100 else 1) if lost else not places
    for place in places:
        assert place.layers == 2 and place.z_mm == pytest.approx((2.8, 3.2)) and place.at[0] > 25


def test_a_gap_narrower_than_a_line() -> None:
    """Ribs 2.1 mm thick: between their walls remains a gap of 0.39 mm, for one line of gap filling. Whether a slicer
    fills it depends on settings, so two layers without these lines are neither lost nor complete: slice.run judges
    them by the other layers."""
    comb = _comb(2.1, 12)
    layers, walls = (_layers(synth.mesh_print(_mesh(comb), loops=n, settings=SPARSE)) for n in (None, 2))
    lines = _infill([[(3.05 + 6 * i, 3.1), (3.05 + 6 * i, 12.9)] for i in range(3)], "solid_infill")
    for k in range(11, 41):
        layers[k] = walls[k] + lines
    whole = unprinted(synth.toolpath_of("".join(layers)), _mesh(comb))
    assert whole.short == () and not whole.narrow
    layers[25], layers[26] = walls[25], walls[26]
    found = unprinted(synth.toolpath_of("".join(layers)), _mesh(comb))
    assert found.short == () and sorted(found.narrow) == [5.0, 5.2]


OTHER = {"set_other_flow_ratios": "1"}
LESS = {  # settings, layers (from 1), feature, share of the plastic
    "top flow": ({"top_solid_infill_flow_ratio": "0.8"}, [20], "top", 0.8),
    "top density": ({"top_surface_density": "60%"}, [20], "top", 0.6),
    "bottom flow and density": (
        {"bottom_solid_infill_flow_ratio": "0.9", "bottom_surface_density": "70%"},
        [1],
        "bottom",
        0.63,
    ),
    "solid infill": ({**OTHER, "internal_solid_infill_flow_ratio": "0.8"}, [2, 3, 18, 19], "solid_infill", 0.8),
    "small areas": ({"small_area_infill_flow_compensation": "1"}, [2, 19], "solid_infill", 0.86),
    "first layer": ({**OTHER, "first_layer_flow_ratio": "0.85"}, [1], "", 0.85),
    "layers above the first": (
        {"elefant_foot_compensation_layers": "2", "elefant_foot_layers_density": "40%"},
        [2],
        "solid_infill",
        0.4,
    ),
}


@pytest.mark.parametrize("case", list(LESS.values()), ids=list(LESS))
def test_settings_that_lay_less_plastic(case: tuple[dict[str, str], list[int], str, float]) -> None:
    """Flow ratios of single features, the density of surfaces and that of the layers above the first one take plastic
    away on purpose. Such layers are complete. Without the setting they are short, and so are they when they hold half of
    what it asks for. The figures are those of the file."""
    settings, layers, feature, share = case
    plate = _box(26, 18, 4)

    def given(settings: dict[str, str], share: float) -> Any:
        text = _layers(synth.mesh_print(_mesh(plate), settings={**SPARSE, "sparse_infill_density": "100%", **settings}))
        text[20] = text[20].replace(";TYPE:solid_infill", ";TYPE:top")
        text[1] = text[1].replace(";TYPE:solid_infill", ";TYPE:bottom")
        for k in layers:
            text[k] = re.sub(
                rf"(;TYPE:{feature or '.*'}\n(?:;.*\n)*)((?:[^;].*\n)*)",
                lambda m: m[1] + re.sub(r" E(\S+)", lambda e: f" E{share * float(e[1]):.7f}", m[2]),
                text[k],
            )
        return unprinted(synth.toolpath_of("".join(text)), _mesh(plate))

    assert given(settings, share).short == () and not given(settings, share).narrow
    off = {k: v for k, v in settings.items() if k in ("set_other_flow_ratios", "elefant_foot_compensation_layers")}
    missing, lost = given(off, share), given(settings, 0.5 * share)
    assert _short(missing) == _short(lost) == layers
    for less, usual in zip(lost.short, missing.short):
        assert less.held_mm3 < 0.92 * usual.held_mm3 and less.least_mm3 < 0.9 * 26 * 18 * 0.2


@pytest.mark.parametrize("walls_on_top", [1, 2])
def test_a_top_that_stays_open(walls_on_top: int) -> None:
    """With top_surface_density=0 the surfaces on top have walls only, one or all of them, and that is no loss. The file
    does not tell then how much plastic a layer needs, but a lost layer is noticed."""
    part = _box(24, 18, 3) + _box(12, 9, 3, (3, 4, 3))
    settings = {
        **SPARSE,
        "sparse_infill_density": "100%",
        "top_surface_density": "0%",
        "only_one_wall_top": 2 - walls_on_top,
    }
    layers = _layers(synth.mesh_print(_mesh(part), settings=settings))
    rims, under = (
        _layers(synth.mesh_print(_mesh(s), loops=n))
        for s, n in ((part, walls_on_top), (_box(12, 9, 3, (3, 4, 0)), None))
    )
    layers[15], layers[30] = rims[15] + under[15].split("\n", 3)[3], rims[30]
    found = unprinted(synth.toolpath_of("".join(layers)), _mesh(part))
    assert found.short == () and found.regions == () and not found.narrow
    layers[14] = ""
    (region,) = unprinted(synth.toolpath_of("".join(layers)), _mesh(part)).regions
    assert region.layers == 1 and region.solid


def test_a_lost_wall_around_a_solid_inside() -> None:
    """The inside of a bar 5 mm wide may lie between two lines of infill and be empty, but here it is solid on every
    layer. That does not make up for the inner wall that layers 20 to 24 lack, 0.18 of their plastic."""
    bar, reach = _box(30, 5, 8), 2 * (0.45 - 0.2 * (1 - math.pi / 4))
    inside = _box(30 - 2 * reach, 5 - 2 * reach, 8, (reach, reach, 0))
    solid, outer, core = (
        _layers(synth.mesh_print(_mesh(s), loops=n, settings=SPARSE))
        for s, n in ((bar, None), (bar, 1), (inside, None))
    )
    assert unprinted(synth.toolpath_of("".join(solid)), _mesh(bar)).short == ()
    for k in range(20, 25):
        solid[k] = outer[k] + core[k].split("\n", 3)[3]
    found = unprinted(synth.toolpath_of("".join(solid)), _mesh(bar))
    assert _short(found) == [20, 21, 22, 23, 24] and all(s.sure for s in found.short)


def test_infill_does_not_stop_for_one_layer() -> None:
    """The post again, but with a line of infill through its inside on every layer. One layer without it has lost it."""
    post = _box(24, 16, 3) + m3d.Manifold.cylinder(7, 3, 3, 48).translate((8, 7, 3))
    texts = [synth.mesh_print(_mesh(post), loops=n, settings=SPARSE) for n in (None, 2)]
    solid, walls = (_layers(t) for t in texts)
    line = _infill([[(6.4, 5.4), (9.6, 8.6)]])
    layers = [part if not 15 < k <= 46 else walls[k] + line for k, part in enumerate(solid)]
    assert unprinted(synth.toolpath_of("".join(layers)), _mesh(post)).short == ()
    layers[30] = walls[30]
    (short,) = unprinted(synth.toolpath_of("".join(layers)), _mesh(post)).short
    # counted is what of the line lies a line width inside the opening: 0.02 of the layer's plastic
    lost = (6 - 1.71 - 0.9) * 0.2 * 0.407
    assert short.z_mm == pytest.approx(6.0) and not short.sure
    assert short.least_mm3 - short.held_mm3 == pytest.approx(lost, rel=0.03)
    # when the next layers have none either, the line may pass there on no layer
    solid[16:47] = [*walls[16:30], layers[31], *walls[31:47]]
    assert unprinted(synth.toolpath_of("".join(solid)), _mesh(post)).short == ()


def test_a_narrow_core_that_lost_its_lines() -> None:
    """Short lines of a grid cross the core of 0.7 mm in a bar at the same places on every layer. Three layers without
    them have lost them, 2 % of their plastic, which is a doubt."""
    bar = _box(40, 2.43, 6)
    solid, walls = (_layers(synth.mesh_print(_mesh(bar), loops=n, settings=SPARSE)) for n in (None, 2))
    lines = _infill([*_hatch(bar, 3, 45, 5.4), *_hatch(bar, 3, 135, 5.4)])
    layers = [part if not 4 < k < 27 else walls[k] + lines for k, part in enumerate(solid)]
    assert unprinted(synth.toolpath_of("".join(layers)), _mesh(bar)).short == ()
    layers[14:17] = walls[14:17]
    found = unprinted(synth.toolpath_of("".join(layers)), _mesh(bar))
    assert _short(found) == [14, 15, 16] and not any(s.sure for s in found.short)


def test_infill_that_ends_here_and_begins_there() -> None:
    """With two solid layers at every surface, the infill of a block 5.2 mm high ends at 4.8 mm, and that of an overhang
    which begins at 4.6 mm begins at 5.0 mm. The layer between them is right without infill, although the inside of a
    post beside them, too small for a line on any layer, is empty."""
    low, high = _box(14, 14, 5.2, (2, 2, 0)), _box(3, 3, 5, (28, 8, 0)) + _box(14, 14, 5.4, (22, 2, 4.6))
    post = m3d.Manifold.cylinder(10, 4, 4, 48).translate((19, 26, 0))
    settings = {**SPARSE, "top_shell_layers": 2, "bottom_shell_layers": 2}
    parts = [(low + high + post, None), (low + high, None), (post, 2)]
    whole, blocks, walls = (_layers(synth.mesh_print(_mesh(s), loops=n, settings=settings)) for s, n in parts)
    ends, begins = (_infill([[(x, 3.5), (x + 9, 14.5)]]) for x in (4, 24))
    for k in range(20, 31):
        whole[k] = blocks[k] + walls[k].split("\n", 3)[3] + (ends if k < 25 else begins if k > 25 else "")
    found = unprinted(synth.toolpath_of("".join(whole)), _mesh(low + high + post))
    assert found.regions == () and found.short == ()


@pytest.mark.parametrize(("x", "y", "lost"), [(16, 14, True), (5, 4.5, False)])
def test_infill_lost_under_a_smaller_part(x: float, y: float, lost: bool) -> None:
    """The last layer of a plate is solid around the block that stands on it, and holds infill under the block. Without
    these lines it lacks 3 % of its plastic only, and has more than the next layer. Yet some line must cross 16 x 14 mm
    when they lie 6 mm apart. A place of 5 x 4.5 mm may lie between two lines."""
    part = _box(30, 22, 3) + _box(x, y, 5, (7, 4, 3))
    around = part - _box(x, y, 9, (7, 4, 0))
    layers, ring = (_layers(synth.mesh_print(_mesh(s), settings=SPARSE)) for s in (part, around))
    layers[15] = ring[15]
    found = unprinted(synth.toolpath_of("".join(layers)), _mesh(part))
    assert _short(found) == ([15] if lost else []) and not any(s.sure for s in found.short)
    # a bridge somewhere else on the layer does not hide it, one over all of the inside is right
    here, all_over = [[(2, 1), (2, 7)]], [[(u, 4.5), (u, 3.5 + y)] for u in np.arange(7.5, 6.6 + x, 0.55)]
    for paths, short in ((here, lost), (all_over, False)):
        layers[15] = ring[15] + _infill(paths, "bridge")
        assert bool(unprinted(synth.toolpath_of("".join(layers)), _mesh(part)).short) == short


def test_a_dome_without_infill_lines() -> None:
    """In a dome the solid layers follow the slope: seen from above, each layer is solid outside the outline of the
    fourth layer above it, here a ring 1.6 to 2.4 mm wide. A layer that holds this ring is complete without a line of
    infill inside it, one that holds two walls (0.9 mm) is not."""
    dome = m3d.Manifold.sphere(8, 96) ^ _box(40, 40, 20, (-20, -20, 0))
    rings = dome - (m3d.Manifold.sphere(8, 96).translate((0, 0, -0.8)) ^ _box(40, 40, 20, (-20, -20, 0)))
    settings = {**SPARSE, "sparse_infill_density": "5%"}
    solid, ring = (_layers(synth.mesh_print(_mesh(s), settings=settings)) for s in (dome, rings))
    given = synth.toolpath_of("".join([*solid[:34], *ring[34:37], *solid[37:]]))
    assert unprinted(given, _mesh(dome)).short == ()
    walls = unprinted(_wall_print(dome, dome, range(33, 36), settings), _mesh(dome))
    assert _short(walls) == [34, 35, 36] and all(s.sure for s in walls.short)


def test_the_last_layer_is_cut_where_slicers_cut() -> None:
    """A wedge whose top rises by 2 deg to 5.11 mm. The last layer, from 5.0 to 5.2 mm, is cut at 5.1 mm, where the wedge
    is 0.29 mm wide, and printed as one line. In the middle of what the wedge has of this layer it is 1.6 mm wide, which
    a slicer never sees."""
    rise = 30 * math.tan(math.radians(2))
    side = m3d.CrossSection([[(0, 0), (30, 0), (30, 5.11), (0, 5.11 - rise)]])
    wedge = m3d.Manifold.extrude(side, 14).rotate((90, 0, 0)).translate((0, 14, 0))
    width = 0.01 / math.tan(math.radians(2))
    g = synth.GcodeWriter()
    g.layer(5.2, 0.2)
    g.path([(30 - width / 2, 0.15), (30 - width / 2, 13.85)], "outer_wall", width, 0.2)
    last = g.text().split(";LAYER_CHANGE")[1]
    parts = synth.mesh_print(_mesh(wedge)).split(";LAYER_CHANGE")
    found = unprinted(synth.toolpath_of(";LAYER_CHANGE".join([*parts[:26], last])), _mesh(wedge))
    assert found.regions == () and found.short == () and not found.narrow


def test_the_end_of_a_gusset_is_a_dot() -> None:
    """The last layer of a triangular rib is a spot of 1.0 x 0.67 mm. A slicer lays 0.29 of its plastic there, which is
    right: a line cannot fill the corners of so small a piece. Ten ribs side by side lack ten times that and are still
    right. In the last layer of a rib of 4 x 1 mm that much is a loss."""
    rib = m3d.Manifold.extrude(m3d.CrossSection([[(0, 0), (6, 0), (0, 9)]]), 1.0).rotate((90, 0, 0))
    ribs = m3d.Manifold.batch_boolean(
        [rib.translate((4 + 12 * (k % 2), 4 + 4.5 * (k // 2), 1.9)) for k in range(10)], m3d.OpType.Add
    )
    for solid, right in ((ribs ^ _box(40, 40, 10), True), (_box(4, 1, 8, (4, 4, 2)), False)):
        part = _mesh(_box(30, 26, 2) + solid)
        layers = _layers(synth.mesh_print(part))
        assert len(layers) == 51
        layers[50] = re.sub(r" E(\S+)", lambda m: f" E{0.31 * float(m[1]):.6f}", layers[50])
        found = unprinted(synth.toolpath_of("".join(layers)), part)
        assert found.regions == () and _short(found) == ([] if right else [50]) and not found.narrow


def test_settings_that_change_the_shape() -> None:
    """With slicing_mode=close_holes the walls of the holes are missing on purpose. Nothing can be said about the
    outlines then, and the setting is named. Lost layers still show."""
    whole, drilled = _box(24, 16, 2), _box(24, 16, 2) - m3d.Manifold.cylinder(9, 2, 2, 48).translate((8, 7, -1))
    settings = {**SPARSE, "sparse_infill_density": "20%", "slicing_mode": "close_holes"}
    found = unprinted(_wall_print(whole, whole, range(4, 6), settings), _mesh(drilled))
    assert found.regions == () and found.other_shape == "slicing_mode=close_holes"
    regular = {**settings, "slicing_mode": "regular"}
    assert unprinted(_wall_print(whole, whole, range(4, 6), regular), _mesh(drilled)).regions
    lost = unprinted(_print(whole, settings=settings), _mesh(_box(24, 16, 3)))
    assert [r.layers for r in lost.regions] == [5]


def test_a_counterbore_bridged_in_part() -> None:
    """A plate with a counterbore of 9 mm under a hole of 4.4 mm. With counterbore_hole_bridging=partiallybridge the slicer
    lays strips beside the hole on the first two layers over it, one way and then the other, and leaves the rest open.
    That is no loss, nor is its plastic missed. A piece that is missing on a later layer is one, and so are the same
    pieces without this setting."""
    bore = m3d.Manifold.cylinder(3, 4.5, 4.5, 64).translate((9, 8, 0))
    plate = _box(26, 17, 6) - bore - m3d.Manifold.cylinder(9, 2.2, 2.2, 64).translate((9, 8, -1))
    over = bore.translate((0, 0, 3))
    beside = _box(20, 4.4, 9, (0, 5.8, 0)), _box(4.4, 20, 9, (6.8, 0, 0))
    first, second = (over - strip for strip in beside)
    asked = {**SPARSE, "sparse_infill_density": "100%", "counterbore_hole_bridging": "partiallybridge"}

    def lost(at: float, settings: dict[str, Any]) -> tuple[Any, list[float]]:
        layers = first ^ _box(40, 40, 0.2, (0, 0, at)), second ^ _box(40, 40, 0.2, (0, 0, at + 0.2))
        found = unprinted(_print(plate - layers[0] - layers[1], settings=settings), _mesh(plate))
        assert found.short == ()
        return found, sorted({round(r.z_mm[0], 1) for r in found.regions if r.solid})

    found, solid = lost(3.0, asked)
    assert found.regions == () and solid == [] and not found.narrow
    assert lost(3.0, {**asked, "counterbore_hole_bridging": "none"})[1] == [3.0]
    assert lost(4.0, asked)[1] == [4.0]


def test_lost_walls_and_corners() -> None:
    """Lines that vanish where the model is wide: all walls of three layers and a whole corner of a part are regions
    that no geometry explains."""
    part = _box(20, 15, 4) + _box(5, 5, 4, (20, 2, 0))
    text = synth.mesh_print(_mesh(part))
    layers = _layers(text)
    for k in (8, 9, 10):
        layers[k] = re.sub(r"(;TYPE:(?:outer|inner)_wall(?:\n[^;].*|\n;WIDTH.*)*)", _no_plastic, layers[k])
    (region,) = unprinted(synth.toolpath_of("".join(layers)), _mesh(part)).regions
    assert region.solid and region.layers == 3 and region.z_mm == pytest.approx((1.4, 2.0))
    (corner,) = unprinted(_print(_box(20, 15, 4)), _mesh(part)).regions
    assert corner.solid and corner.volume_mm3 == pytest.approx(100, rel=0.06) and corner.at[0] > 20


def _no_plastic(match: re.Match[str]) -> str:
    return re.sub(r" E\S+", "", match[0])


def test_a_face_in_the_middle_of_a_layer_may_go_either_way() -> None:
    """The base of a step ends at 2.1 mm, in the middle of the layer from 2.0 to 2.2 mm: a slicer may print it there or
    not, so neither print misses anything."""
    step = _mesh(_box(20, 16, 2.1) + _box(8, 8, 6, (3, 4, 0)))
    for base in (2.0, 2.2):
        given = _print(_box(20, 16, base) + _box(8, 8, 6, (3, 4, 0)))
        found = unprinted(given, step)
        assert found.regions == () and found.short == () and found.above == ()


@pytest.mark.parametrize("deg", [14, 20, 30, 45])
def test_the_ends_of_corners_and_short_ribs(deg: float) -> None:
    """The last bit of a sharp corner is no loss. A rib that sticks out of the same part by only 1.2 mm is one: it is 0.3
    mm thick from end to end."""
    half = 18 * math.tan(math.radians(deg / 2))
    wedge = m3d.Manifold.extrude(m3d.CrossSection([[(0, 0), (18, -half), (18, half)]]), 2)
    assert unprinted(_print(wedge), _mesh(wedge)).regions == ()
    ribbed = wedge + _box(1.3, 0.3, 2, (17.9, 0.4, 0))
    (rib,) = unprinted(_print(ribbed), _mesh(ribbed)).regions
    assert rib.layers == 10 and not rib.minor and rib.volume_mm3 == pytest.approx(1.2 * 0.3 * 2, rel=0.3)


@pytest.mark.parametrize("gap_mm", [0.03, 0.09])
def test_gaps_that_slicers_close_have_no_outline(gap_mm: float) -> None:
    """Two blocks a hair apart are printed as one, without walls along the gap. With 15 % infill hardly any line
    follows it, and nothing is missing. A gap of 0.3 mm without walls beside it is a loss."""
    settings = {"wall_loops": 2, "sparse_infill_density": "15%", "sparse_infill_pattern": "grid"}
    whole = _print(_box(24, 16, 2), loops=2, settings=settings)
    blocks = _box(12, 16, 2) + _box(12 - gap_mm, 16, 2, (12 + gap_mm, 0, 0))
    assert unprinted(whole, _mesh(blocks)).regions == ()
    apart = _box(12, 16, 2) + _box(11.7, 16, 2, (12.3, 0, 0))
    assert [r.solid for r in unprinted(whole, _mesh(apart)).regions]


def test_the_first_layer_and_a_raft() -> None:
    """A first layer that is printed 0.3 mm smaller on purpose is complete when this is known. Without its first layer a
    part starts too high, which is a loss at the bottom, unless a raft carries it."""
    part = _box(20, 16, 3)
    small = _box(19.4, 15.4, 0.2, (0.3, 0.3, 0)) + _box(20, 16, 2.8, (0, 0, 0.2))
    printed = _print(small)
    assert unprinted(printed, _mesh(part), first_inset_mm=0.3).regions == ()
    raised = re.sub(r"(;Z:|G1 Z)([\d.]+)", lambda m: f"{m[1]}{float(m[2]) + 0.8:g}", synth.mesh_print(_mesh(part)))
    (region,) = unprinted(synth.toolpath_of(raised), _mesh(part)).regions
    assert region.solid and region.z_mm == pytest.approx((0.0, 0.8))
    assert unprinted(synth.toolpath_of("; raft_layers = 3\n" + raised), _mesh(part)).regions == ()


def test_fewer_walls_in_a_zone() -> None:
    """A file that promises four walls is short with two of them and its infill, unless a zone asks for one wall. When
    the lines have no names, nobody can say that a layer has no infill."""
    plate = _mesh(_box(24, 24, 1))
    text = synth.mesh_print(plate, loops=2, settings={"wall_loops": 4, "sparse_infill_density": "10%"})
    sparse = _infill([[(x, 1.5), (x, 22.5)] for x in (3, 7.5, 12, 16.5, 21)])
    head, *layers = _layers(text)
    given = synth.toolpath_of(head + "".join(layer + sparse for layer in layers))
    assert len(unprinted(given, plate).short) == 5
    assert unprinted(given, plate, walls=1).short == ()
    nameless = synth.toolpath_of(re.sub(r"(?m)^;TYPE:.*\n", "", head + "".join(layer + sparse for layer in layers)))
    assert unprinted(nameless, plate, walls=1).short == ()


def test_lost_infill_beside_a_missing_fin() -> None:
    """A block whose thin fin is not printed is still held to its own walls and infill: with 15 % infill promised, a
    print of the walls alone is short on every layer, one with solid layers is not."""
    part = _box(24, 20, 2) + _box(0.3, 14, 2, (28, 3, 0))
    settings = {"wall_loops": 2, "sparse_infill_density": "15%", "sparse_infill_pattern": "grid"}
    for loops, short in ((2, 10), (None, 0)):
        found = unprinted(_print(part, loops=loops, settings=settings), _mesh(part))
        assert len(found.short) == short and len(found.regions) == 1 and not found.regions[0].solid


def test_a_print_without_walls() -> None:
    """With wall count 0 no line follows the outlines; only skipped layers count then."""
    box = _box(20, 16, 2)
    given = _print(_box(19, 15, 2, (0.5, 0.5, 0)), settings={"wall_loops": 0, "sparse_infill_density": "15%"})
    assert unprinted(given, _mesh(box)).regions == ()
    assert len(unprinted(given, _mesh(_box(20, 16, 3))).regions) == 1


def test_the_other_operations_see_a_lost_first_layer(ws: object) -> None:
    """gcode.fill counts layers from the bed, so a stepped part without its first layer fails there, and every other
    layer keeps its own section. On a raft the same print is complete."""
    part = _box(20, 16, 1) + _box(9, 16, 4)
    text = synth.mesh_print(_mesh(part))
    head, _, rest = re.split(r"(?=^;LAYER_CHANGE)", text, maxsplit=2, flags=re.MULTILINE)
    lost = call("gcode.fill", toolpath=synth.toolpath_of(head + rest), model=_mesh(part))
    assert lost.verdict == "fail" and lost.data["missing_layers"] == 1 and lost.data["layers_total"] == 20
    assert [row[0] for row in lost.data["low_layers"]["rows"]] == [pytest.approx(0.2)]
    raft = re.sub(r"(;Z:|G1 Z)([\d.]+)", lambda m: f"{m[1]}{float(m[2]) + 0.9:g}", text)
    whole = call("gcode.fill", toolpath=synth.toolpath_of("; raft_layers = 3\n" + raft), model=_mesh(part))
    assert whole.verdict == "pass" and whole.data["missing_layers"] == 0


@pytest.mark.parametrize("offset", [0.15, 0.3, -0.15, -0.3])
def test_the_other_operations_know_the_z_offset(ws: object, offset: float) -> None:
    """A complete print whose printer moves every height by up to more than a layer: nothing is missing, and every layer
    is compared with its own section."""
    part = _mesh(_box(24, 16, 2) + _box(9, 16, 5))
    text = synth.mesh_print(part, settings={"raft_layers": 0, "z_offset": offset})
    moved = re.sub(r"(;Z:|G1 Z)([\d.]+)", lambda m: f"{m[1]}{float(m[2]) + offset:g}", text)
    tp = synth.toolpath_of(moved)
    assert unprinted(tp, part).regions == () and unprinted(tp, part).above == ()
    for op in ("gcode.register", "gcode.fill", "gcode.twin", "gcode.coverage"):
        zones = {"zones": ["bodies()"]} if op == "gcode.coverage" else {}
        res = call(op, toolpath=tp, model=part, **zones)
        assert res.verdict == "pass", (op, res.summary)
        if op == "gcode.fill":
            assert res.data["layers_total"] == 25 and res.data["missing_layers"] == 0
            assert res.data["min_ratio"] == pytest.approx(0.992, abs=2e-3)


def test_one_part_of_a_plate_lost_walls_or_lines() -> None:
    """Every part of a plate is judged on its own. Of three boxes one lacks its inner walls on two layers and holds a
    quarter less plastic on two others: 0.06 and 0.08 of these layers, so a doubt that names the box. Over 2 mm apart,
    the two are places of their own."""
    boxes = [_box(20, 15, 6, (30 * i, 0, 0)) for i in range(3)]
    plate = m3d.Manifold.batch_boolean(boxes, m3d.OpType.Add)
    prints = [_layers(synth.mesh_print(_mesh(b), settings=SPARSE)) for b in boxes]
    grid = [_infill([*_hatch(b, 3, 45, 5.4), *_hatch(b, 3, 135, 5.4)]) for b in boxes]
    walls = [_layers(synth.mesh_print(_mesh(b), loops=2)) for b in boxes]

    def layer(k: int, i: int) -> str:
        text = prints[i][k] if not 4 < k < 27 else walls[i][k] + grid[i]
        if i == 1 and k in (10, 11):
            text = re.sub(r"(;TYPE:inner_wall\n)((?:[^;].*\n)*)", lambda m: m[1] + re.sub(r" E\S+", "", m[2]), text)
        if i == 1 and k in (24, 25):
            text = re.sub(r" E(\S+)", lambda m: f" E{0.75 * float(m[1]):.7f}", text)
        return text if i == 0 else text.split("\n", 3)[3]

    given = synth.toolpath_of(prints[0][0] + "".join(layer(k, i) for k in range(1, 31) for i in range(3)))
    found = unprinted(given, _mesh(plate))
    assert _short(found) == [10, 11, 24, 25] and not any(s.sure for s in found.short)
    places = found.places(found.short)
    assert [p.layers for p in places] == [2, 2] and all(30 < p.at[0] < 50 for p in places)


def _step(infill: str, lost: bool) -> Any:
    """A block of 40 x 30 mm whose low side is 6 mm high and whose high side, 22 mm wide, 16 mm, with a grid of infill. On
    layers 27 to 30, the top of the low side, its solid lines are lost or replaced by infill."""
    low, high = _box(40, 30, 6), _box(22, 30, 16)
    layers = _layers(synth.mesh_print(_mesh(low + high), settings=SPARSE))
    walls = _layers(synth.mesh_print(_mesh(low + high), loops=2, settings=SPARSE))
    grid = _infill([*_hatch(low + high, 3, 45, 5.4), *_hatch(low + high, 3, 135, 5.4)])
    beside = _infill([*_hatch(high, 3, 45, 5.4), *_hatch(high, 3, 135, 5.4)])
    solid = _infill([[(x, 0.9), (x, 29.1)] for x in np.arange(22.7, 39.1, 0.407)], "solid_infill")
    for k in range(5, 77):
        layers[k] = walls[k] + (grid if k < 27 else beside)
        if 27 <= k <= 30:
            layers[k] = walls[k] + beside + (solid if not lost else infill)
    return unprinted(synth.toolpath_of("".join(layers)), _mesh(low + high))


def test_the_top_of_a_step() -> None:
    """The low side of a stepped block has lost all solid lines under its top, a third of the plastic of these layers,
    although the high side beside it holds its infill. With the lines the slice is right. Slicers lay infill in a few
    places that should be solid, so that alone is a doubt."""
    assert _step("", lost=False).short == ()
    found = _step("", lost=True)
    assert _short(found) == [27, 28, 29, 30] and all(s.sure for s in found.short)
    (place,) = found.places(found.short)
    assert place.layers == 4 and place.at[0] > 22 and place.volume_mm3 == pytest.approx(4 * 0.2 * 16.3 * 28.3, rel=0.05)
    low = _box(18, 30, 6, (22, 0, 0))
    found = _step(_infill([*_hatch(low, 3, 45, 5.4), *_hatch(low, 3, 135, 5.4)]), lost=True)
    assert _short(found) == [27, 28, 29, 30] and not any(s.sure for s in found.short)


def test_a_core_without_infill() -> None:
    """A channel with walls of 3 mm and three loops leaves a core of 0.52 mm in them. Slicers lay no infill there where the
    pieces across it would be too short, which is no loss, however long the core is."""
    channel = _box(48, 26, 9) - _box(60, 20, 9, (-6, 3, 3))
    settings = {**SPARSE, "wall_loops": 3, "sparse_infill_pattern": "crosshatch"}
    solid, walls = (_layers(synth.mesh_print(_mesh(channel), loops=n, settings=settings)) for n in (None, 3))
    found = unprinted(synth.toolpath_of("".join([*solid[:21], *walls[21:42], *solid[42:]])), _mesh(channel))
    assert found.short == () and found.regions == ()


def test_a_section_is_cut_once_between_upright_walls(monkeypatch: pytest.MonkeyPatch) -> None:
    """The 100 layers of a stepped block of 20 mm have three sections, at any height between its faces. A cone has another
    one on every layer."""
    from cad_for_ai.lib.gcode import unprinted as module

    cuts: list[float] = []
    monkeypatch.setattr(module, "section_at", lambda mesh, z: cuts.append(z) or section_at(mesh, z))
    block = _box(20, 14, 20) + _box(30, 14, 5) - _box(9, 14, 3, (4, -7, 12))
    assert unprinted(_print(block.rotate((0, 0, 12))), _mesh(block.rotate((0, 0, 12)))).short == ()
    assert len(cuts) < 12
    cuts.clear()
    cone = m3d.Manifold.cylinder(10, 8, 3, 48)
    assert unprinted(_print(cone), _mesh(cone)).short == () and len(cuts) >= 50


def test_combined_infill() -> None:
    """With infill_combination every second layer holds the infill of two, in lines twice as high, and the others none or,
    near a surface, some of it. That is right, but a stretch of layers without any has lost it: 11 to 19 here. The
    infill of layer 20 may lie on layer 21."""
    block = _box(20, 16, 6)
    settings = {**SPARSE, "infill_combination": 1, "layer_height": 0.2, "nozzle_diameter": 0.4}
    solid, walls = (_layers(synth.mesh_print(_mesh(block), loops=n, settings=settings)) for n in (None, 2))
    grid = _infill([*_hatch(block, 3, 45, 5.4), *_hatch(block, 3, 135, 5.4)])
    layers = [text if not 4 < k < 27 else walls[k] + (grid if k % 2 else "") for k, text in enumerate(solid)]
    layers[8] += _infill(_hatch(_box(6, 6, 6, (3, 3, 0)), 3, 45, 5.4))
    assert unprinted(synth.toolpath_of("".join(layers)), _mesh(block)).short == ()
    layers[11:21] = walls[11:21]
    found = unprinted(synth.toolpath_of("".join(layers)), _mesh(block))
    assert _short(found) == list(range(11, 20)) and all(s.sure for s in found.short)


def test_gaps_that_stay_open_on_purpose() -> None:
    """Two of three loops fit into ribs 2.1 mm thick, and filter_out_gap_fill leaves out the lines in the gap of 0.45 mm
    between them. Without that setting they may be lost, which is a doubt. One loop less is a loss either way."""
    comb = m3d.Manifold.batch_boolean(
        [_box(24, 18, 1), *(_box(2.1, 14, 5, (4 + 7 * i, 2, 0)) for i in range(3))], m3d.OpType.Add
    )

    def found(loops: int, **settings: str) -> Any:
        text = synth.mesh_print(
            _mesh(comb), loops=loops, settings={"wall_loops": 3, "sparse_infill_density": "15%", **settings}
        )
        return unprinted(synth.toolpath_of(text), _mesh(comb))

    ribs = list(range(6, 26))
    assert set(ribs) <= set(_short(found(2))) and not any(s.sure for s in found(2).short[5:])
    filtered = found(2, filter_out_gap_fill="10")
    assert not set(ribs) & set(_short(filtered)) and not filtered.narrow
    lost = found(1, filter_out_gap_fill="10")
    assert set(ribs) <= set(_short(lost)) and all(s.sure for s in lost.short)


def test_a_file_without_settings() -> None:
    """Some slicers write no settings into the file. When it holds lines of infill anywhere, the inside is not meant to be
    solid, and only one wall is certain. Without any such line the inside has to be solid."""
    block = _box(20, 16, 6)
    solid, walls = (_layers(synth.mesh_print(_mesh(block), loops=n)) for n in (None, 2))
    grid = _infill([*_hatch(block, 3, 45, 5.4), *_hatch(block, 3, 135, 5.4)])
    layers = [text if not 4 < k < 27 else walls[k] + grid for k, text in enumerate(solid)]
    assert unprinted(synth.toolpath_of("".join(layers)), _mesh(block)).short == ()
    assert _short(unprinted(synth.toolpath_of("".join(walls)), _mesh(block))) == list(range(1, 31))


@pytest.mark.parametrize("middle", [3.1, 3.3, 3.7])
def test_the_lower_one_of_two_bars(ws: object, middle: float) -> None:
    """The model ends just where slicers cut the last layer. They see the higher bar there, but not the one that ends
    0.01 mm lower. Nothing is missing, and that layer holds all its plastic."""
    plate = _box(24, 16, 2)
    model, printed = (
        _mesh(plate + _box(3, 12, low - 1.9, (4, 2, 1.9)) + _box(3, 12, high - 1.9, (14, 2, 1.9)))
        for low, high in ((middle - 0.01, middle), (middle - 0.1, middle + 0.1))
    )
    tp = synth.toolpath_of(synth.mesh_print(printed))
    found = unprinted(tp, model)
    assert found.regions == () and found.short == () and found.above == ()
    fill = call("gcode.fill", toolpath=tp, model=model)
    assert fill.verdict == "pass" and fill.data["min_ratio"] > 0.98 and fill.data["low_layers"]["rows"] == []


@pytest.mark.parametrize("lines", [1.0, 1.02, 1.04])
def test_a_core_as_wide_as_a_line(lines: float) -> None:
    """A tube whose walls leave a core of about one line between them, 60 mm long and 27 mm2. Here and there it is a little
    narrower, but it is one inside and larger than the 15 mm2 that slicers fill solid, so it may stay empty."""
    line, apart = 0.45, 0.45 - 0.2 * (1 - math.pi / 4)
    tube = _tube(10, 2 * line + 2 * apart + lines * line, 8)
    settings = {**SPARSE, "minimum_sparse_infill_area": 15}
    solid, walls = (_layers(synth.mesh_print(_mesh(tube), loops=n, settings=settings)) for n in (None, 2))
    found = unprinted(synth.toolpath_of("".join([*solid[:5], *walls[5:37], *solid[37:]])), _mesh(tube))
    assert found.short == () and found.regions == ()


def test_parts_with_layers_at_heights_of_their_own() -> None:
    """Two boxes printed one after the other in layers of 0.2 and 0.22 mm, as slicers do that fit the layers to the height
    of each part. No layer holds both, and nothing is missing. Four layers that one of them lost are."""
    left, right = _box(14, 12, 6), _box(12, 16, 6.6, (30, 0, 0))
    first, second = (synth.mesh_print(_mesh(s), h_mm=h, settings=SPARSE) for s, h in ((left, 0.2), (right, 0.22)))
    found = unprinted(synth.toolpath_of(first + second), _mesh(left + right))
    assert found.regions == () and found.short == () and not found.narrow
    head, *layers = _layers(second)
    lost = unprinted(synth.toolpath_of(first + "".join([head, *layers[:10], *layers[14:]])), _mesh(left + right))
    (region,) = lost.regions
    assert region.solid and region.at[0] > 30 and region.volume_mm3 == pytest.approx(12 * 16 * 0.88, rel=0.3)
