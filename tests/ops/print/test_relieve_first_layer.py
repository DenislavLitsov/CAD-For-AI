"""Acceptance tests of print.relieve_first_layer (section 8.6)."""

from __future__ import annotations

import math
import re
from typing import Any

import manifold3d
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.testing import approx, call, envelope, polygon, profile

LINE = 0.45  # the inner line of the generic printer, check.fdm's measure of thin
Section = manifold3d.CrossSection


def _rect(x0: float, y0: float, x1: float, y1: float) -> manifold3d.CrossSection:
    return Section.square((x1 - x0, y1 - y0)).translate((x0, y0))


def _tall(outline: manifold3d.CrossSection, height: float = 6.0) -> MeshModel:
    return MeshModel.from_manifold(manifold3d.Manifold.extrude(outline, height), feature="part", roles_by_normal=True)


def _thin(section: manifold3d.CrossSection, line: float = LINE) -> float:
    """Area (mm2) of a section narrower than a line: what an opening by half a line takes away, without the specks at its
    corners."""
    half = line / 2.0
    opened = section.offset(-half, manifold3d.JoinType.Round, 2.0, 64).offset(
        half + 1e-3, manifold3d.JoinType.Round, 2.0, 64
    )
    return sum(p.area() for p in (section - opened).decompose() if p.area() >= half * half)


def _kept(res: object) -> list[dict]:
    table = res.data["kept"]  # type: ignore[attr-defined]
    return [dict(zip(table["cols"], row)) for row in table["rows"]]


def test_cube_bottom_steps() -> None:
    """A 20 mm cube at 0.2 mm layers, depth 0.4 (inset 0.4: a stepped 45 deg chamfer): layer 1 is pulled in 0.4,
    layer 2 by 0.2, the rest stays: first-layer area 19.2^2 (relieved 400 - 368.64 = 31.36), second 19.6^2, third
    400; the volume loses 0.2 x (400 - 19.2^2) + 0.2 x (400 - 19.6^2) = 6.272 + 3.168 = 9.44 mm3. inset_mm 0.2 with
    depth 0.4 pulls layer 1 in by 0.2 and layer 2 by 0.1 (20^2 - 19.6^2 = 15.84)."""
    res = call("print.relieve_first_layer", model="fixture:cube:size_mm=20")
    assert res.data["relieved_area_mm2"] == approx(31.36, abs=1e-6) and res.data["layers"] == 2
    out = res.models["out"]
    lo, _ = out.bbox()
    for z, side in ((0.1, 19.2), (0.3, 19.6), (0.5, 20.0)):
        assert out.manifold.slice(lo[2] + z).area() == approx(side * side, abs=1e-6)
    assert res.data["volume_mm3"] == approx(8000.0 - 6.272 - 3.168, abs=1e-6)
    half = call("print.relieve_first_layer", model="fixture:cube:size_mm=20", inset_mm=0.2)
    assert half.data["relieved_area_mm2"] == approx(400 - 19.6**2, abs=1e-6)
    assert half.models["out"].manifold.slice(lo[2] + 0.3).area() == approx(19.8**2, abs=1e-6)


def test_hole_grows_and_names() -> None:
    """A 20 x 20 x 5 plate with a 32-gon hole r 3 (through): the first layer's hole grows by 0.4 too (mitred: the
    hole's apothem + 0.4, a 32-gon of circumradius (3 cos(pi/32) + 0.4) / cos(pi/32)): first-layer area
    (19.2^2 - that 32-gon); the cut faces are named <feature>.relief and the old names stay."""
    plate = manifold3d.Manifold.cube((20.0, 20.0, 5.0), center=True).translate((0.0, 0.0, 2.5))
    hole = manifold3d.Manifold.cylinder(7.0, 3.0, 3.0, 32).translate((0.0, 0.0, -1.0))
    model = MeshModel.from_manifold(plate - hole, feature="plate", roles_by_normal=True)
    res = call("print.relieve_first_layer", model=model, feature="foot")
    r = (3.0 * math.cos(math.pi / 32) + 0.4) / math.cos(math.pi / 32)
    first = 19.2**2 - polygon(32).area_mm2(r)
    out = res.models["out"]
    assert out.manifold.slice(0.1).area() == approx(first, abs=1e-6)
    assert "foot.relief" in out.names.names() and "plate.top" in out.names.names()


def test_steep_sides_lose_only_their_own_inset() -> None:
    """A 20 x 20 square frustum 2 mm high whose sides rise 20 deg over the bed (each side moves in k = 1 / tan 20 deg
    per mm of height): layer 1's section at its mid height (0.1) is w1 = 20 - 0.2 k wide, layer 2's (0.3) 20 - 0.6 k.
    Depth 0.4 and inset 0.4: layer 1 is pulled in 0.4 from its own section, so all of it, up to its top at 0.2, is
    (w1 - 0.8) wide, however much smaller layer 2 is (the step over it reaches down only within layer 1's own band);
    relieved_area_mm2 = w1^2 - (w1 - 0.8)^2; layer 2 is 20 - 0.6 k - 0.4 wide. The summary says 'smaller'."""
    k = 1.0 / math.tan(math.radians(20.0))
    top = 10.0 - 2.0 * k
    square = manifold3d.CrossSection.square((20.0, 20.0), center=True)
    frustum = manifold3d.Manifold.extrude(square, 2.0, scale_top=(top / 10.0, top / 10.0))
    res = call("print.relieve_first_layer", model=MeshModel.from_manifold(frustum, feature="foot"))
    w1 = 20.0 - 0.2 * k
    assert res.data["relieved_area_mm2"] == approx(w1**2 - (w1 - 0.8) ** 2, abs=1e-6)
    out = res.models["out"].manifold
    for z in (0.05, 0.1, 0.15, 0.199):
        assert out.slice(z).area() == approx((w1 - 0.8) ** 2, abs=1e-6)
    assert out.slice(0.3).area() == approx((20.0 - 0.6 * k - 0.4) ** 2, abs=1e-6)
    assert "smaller" in res.summary and "relieved 2 layers" in res.summary


@pytest.mark.parametrize("wide", [0.7, 0.8, 1.0, 1.2])
def test_a_thin_rib_keeps_its_first_layer(wide: float) -> None:
    """A 30 mm rib beside a 20 mm block: an inset of 0.4 mm on both sides leaves less than one 0.45 mm line of a rib up to
    1.25 mm wide, so the rib keeps its full width in every layer, while the block's own edges are pulled in as usual.
    The reply names the rib and the inset that relieves it too: (wide - 0.45) / 2, rounded down."""
    part = _tall(_rect(0, 0, 20, 20) + _rect(19, 9.5, 50, 9.5 + wide))
    res = call("print.relieve_first_layer", model=part)
    out = res.models["out"].manifold
    for z in (0.1, 0.3, 0.5):
        rib = out.slice(z) ^ _rect(20.5, 0, 60, 20)
        assert rib.area() == approx(29.5 * wide, abs=1e-6) and rib.bounds() == approx((20.5, 9.5, 50, 9.5 + wide))
        assert _thin(out.slice(z)) == 0.0
    for z, pulled in ((0.1, 0.4), (0.3, 0.2)):
        block = out.slice(z) ^ _rect(-1, -1, 18, 21)
        assert block.bounds() == approx((pulled, pulled, 18, 20 - pulled))
    (place,) = _kept(res)
    assert place["width_mm"] == approx(wide, abs=0.01) and place["area_mm2"] == approx(30 * wide, rel=0.01)
    assert 20 < place["x_mm"] < 50 and 9.5 < place["y_mm"] < 9.5 + wide and place["layer"] == 1
    assert "1 thin place keeps its width" in res.summary
    env = envelope("print.relieve_first_layer", model=part)
    (warning,) = env["warn"]
    safe = math.floor((wide - LINE - 0.002) / 2 * 100) / 100
    assert warning["code"] == "W_PRINT_RELIEF_REDUCED" and f"inset_mm={safe:g}" in warning["msg"]
    again = envelope("print.relieve_first_layer", model=part, inset_mm=safe)
    assert "warn" not in again and again["data"]["kept"]["rows"] == []


def test_a_rib_that_keeps_one_line_is_relieved() -> None:
    """A 1.3 mm rib has 0.5 mm left: it is pulled in like everything else, and nothing is reported."""
    env = envelope("print.relieve_first_layer", model=_tall(_rect(0, 0, 20, 20) + _rect(19, 9, 50, 10.3)))
    assert "warn" not in env and env["data"]["kept"]["rows"] == []
    first = call("print.relieve_first_layer", model=_tall(_rect(0, 0, 20, 20) + _rect(19, 9, 50, 10.3))).models["out"]
    assert (first.manifold.slice(0.1) ^ _rect(25, 0, 40, 20)).area() == approx(15 * 0.5, abs=1e-6)


def _ring(outer: float, wall: float) -> manifold3d.CrossSection:
    return Section.circle(outer, 96) - Section.circle(outer - wall, 96)


_ROWS = [_rect(5 + 5.6 * i, 5, 9.6 + 5.6 * i, 35) for i in range(9)]


def _holes(count: int, pitch: float) -> manifold3d.CrossSection:
    """A row of holes d 4 at y 5.5, the first at x 5."""
    row = [Section.circle(2.0, 48).translate((5 + pitch * i, 5.5)) for i in range(count)]
    return Section.batch_boolean(row, manifold3d.OpType.Add)


THIN_PLACES = {
    "ring wall beside a block": (_rect(18, -6, 40, 6) + _ring(20, 1.0), 1),
    "grill with 1 mm bars": (_rect(0, 0, 60, 40) - Section.batch_boolean(_ROWS, manifold3d.OpType.Add), 8),
    "tongue in a slot, 0.3 mm gaps": (_rect(0, 0, 20, 12) - _rect(5, 5, 25, 7) + _rect(4, 5.5, 20, 6.5), 1),
    "two pins beside a block": (
        _rect(0, 0, 10, 10) + Section.circle(0.6, 32).translate((13, 5)) + _rect(15, 4, 16, 5),
        2,
    ),
    "nubs 1 mm long": (_rect(0, 0, 20, 5) + _rect(4, 4, 5, 6) + _rect(9, 4, 10, 6), 2),
    "bumps 0.3 mm high": (_rect(0, 0, 20, 5) + _rect(4, 4, 5, 5.3) + _rect(9, 4, 10, 5.3), 0),
    "rib at a corner": (
        _rect(0, 0, 20, 20) + Section.square((30, 1), True).translate((15, 0)).rotate(45).translate((19, 19)),
        1,
    ),
    "holes 1 mm apart": (_rect(0, 0, 25, 11) - _holes(4, 5.0), 3),
    "holes 1.2 mm apart": (_rect(0, 0, 26, 11) - _holes(4, 5.2), 3),
    # the block would fall in two at its 1 mm neck and the pin vanish: as many pieces before and after
    "neck in a block, pin": (
        _rect(0, 0, 20, 5)
        - Section.circle(2, 48).translate((10, 0))
        - Section.circle(2, 48).translate((10, 5))
        + Section.circle(0.4, 24).translate((25, 3)),
        2,
    ),
    "rib at 20 deg to an edge": (
        _rect(-10, -10, 10, 0) + Section.square((24, 1), True).translate((12, 0)).rotate(20).translate((-4, -1.5)),
        1,
    ),
    "wedge running into a blade": (Section([[(0, 0), (20, 6.5), (45, 6.5), (45, 7.5), (20, 7.5), (0, 14)]]), 1),
}


@pytest.mark.parametrize("name", THIN_PLACES)
def test_nothing_narrower_than_a_line_is_left(name: str) -> None:
    """Whatever the outline: no layer keeps a strip narrower than one line, no place loses its first layer, and the reply
    lists the places that keep their width. The tongue lies nearer to the walls of its slot than to its own root."""
    outline, places = THIN_PLACES[name]
    part = _tall(outline)
    res = call("print.relieve_first_layer", model=part)
    out = res.models["out"].manifold
    assert len(_kept(res)) == places and res.models["out"].bodies() == part.bodies()
    for z in (0.1, 0.3):
        layer = out.slice(z)
        assert _thin(layer) == 0.0
        # every point of the outline has first-layer material within a line and the inset (0.4, mitred at the corners)
        far = part.manifold.slice(z) - layer.offset(0.4 * math.sqrt(2.0) + LINE, manifold3d.JoinType.Round, 2.0, 64)
        assert far.area() == approx(0.0, abs=1e-6)
    for place in _kept(res):
        at = Section.circle(0.05, 16).translate((place["x_mm"], place["y_mm"]))
        assert (at - part.manifold.slice(0.1)).is_empty() and (at - out.slice(0.1)).is_empty()
    env = envelope("print.relieve_first_layer", model=part)
    assert [w["code"] for w in env.get("warn", [])] == (["W_PRINT_RELIEF_REDUCED"] if places else [])


@pytest.mark.parametrize(("pitch", "width"), [(5.2, 1.2), (5.0, 1.0), (4.7, 0.7)])
def test_the_width_of_a_web_is_its_narrowest(pitch: float, width: float) -> None:
    """Between two holes d 4 the material is hourglass-shaped: the reply gives the width between the holes (pitch - 4), at
    a point between them, and an inset that relieves the web too: (width - 0.45) / 2, give or take 0.01 mm."""
    part = _tall(_rect(0, 0, 10 + pitch, 11) - _holes(2, pitch))
    env = envelope("print.relieve_first_layer", model=part)
    ((x, y, wide, _, layer),) = env["data"]["kept"]["rows"]
    assert (wide, layer) == (approx(width, abs=0.002), 1) and abs(x - 5 - pitch / 2) < 0.5 and abs(y - 5.5) < 0.8
    msg = env["warn"][0]["msg"]
    safe = float(msg.split("inset_mm=")[1].split()[0])
    assert f"{width:.2f} mm wide" in msg and safe == approx((width - LINE) / 2, abs=0.0101)
    again = call("print.relieve_first_layer", model=part, inset_mm=safe)
    assert _kept(again) == [] and _thin(again.models["out"].manifold.slice(0.1)) == 0.0


@pytest.mark.parametrize("save_as", [None, "foot"])
def test_the_advice_starts_from_the_part_before_the_relief(ws: Any, save_as: str | None) -> None:
    """The relieved part becomes the next version of the name it was read from. The smaller inset must not be cut into it
    a second time, so the warning names the version to start from: with that one the block's edge ends 0.22 mm further
    in, with the name alone it would be 0.4 + 0.22 mm."""
    ws.save(_tall(_rect(-10, -10, 10, 10) + _rect(9, -0.45, 40, 0.45)), "bracket", op="test", result=None)
    ws.save(_tall(_rect(-10, -10, 10, 10) + _rect(9, -0.45, 41, 0.45)), "bracket", op="test", result=None)
    extra = {} if save_as is None else {"save_as": save_as}
    env = envelope("print.relieve_first_layer", model="bracket", **extra)
    assert env["models"]["out"] == ("bracket@v3" if save_as is None else "foot@v1")
    (warning,) = env["warn"]
    advice = re.search(r"inset_mm=([\d.]+) .* model=(\S+), the part before this relief$", warning["msg"])
    assert advice is not None and advice.groups() == ("0.22", "bracket@v2")
    again = call("print.relieve_first_layer", model=advice[2], inset_mm=float(advice[1]))
    left, _, right, _ = again.models["out"].manifold.slice(0.1).bounds()
    assert (left, right) == approx((-10 + 0.22, 41 - 0.22)) and _kept(again) == []


def test_the_advice_for_a_part_without_a_name() -> None:
    """A model handed over in memory, which no name refers to, stays as it is: the warning says to use it again."""
    part = _tall(_rect(0, 0, 20, 20) + _rect(19, 9.5, 50, 10.4))
    (warning,) = envelope("print.relieve_first_layer", model=part)["warn"]
    assert warning["msg"].endswith("inset_mm=0.22 relieves every place: repeat with the part before this relief")


@pytest.mark.parametrize(("inset", "gap"), [(0.4, 0.38), (0.9, 0.2)])
def test_kept_places_leave_the_rest_of_the_outline_relieved(inset: float, gap: float) -> None:
    """The slot walls beside the tongue are nearer to it than the inset and are pulled in by the full inset all the
    same: only the root of the tongue, where the slot ends, stays as drawn."""
    tongue = _rect(4, 5 + gap, 20, 7 - gap)
    part = _tall(_rect(0, 0, 20, 12) - _rect(5, 5, 25, 7) + tongue)
    res = call("print.relieve_first_layer", model=part, inset_mm=inset, depth_mm=inset)
    first = res.models["out"].manifold.slice(0.1)
    want = _rect(inset, inset, 20 - inset, 12 - inset) - _rect(6, 5 - inset, 25, 7 + inset) + tongue
    window = _rect(6.5, -1, 30, 13)
    assert ((first ^ window) - want).area() + ((want ^ window) - first).area() == approx(0.0, abs=1e-6)


def test_a_wall_kept_above_is_kept_below() -> None:
    """The two horns of a crescent end thin for layer 2 but look like ordinary corners for layer 1: were they cut in
    layer 1 only, layer 2 would hang over nothing for more than the mitre of the sharpest corner (4 insets)."""
    crescent = Section.circle(8, 10) - Section.circle(6, 48).translate((0, -4))
    out = call("print.relieve_first_layer", model=_tall(max(crescent.decompose(), key=lambda p: p.area())))
    first, second = (out.models["out"].manifold.slice(z) for z in (0.1, 0.3))
    hanging = second - first.offset(4.0 * 0.4 + 0.05, manifold3d.JoinType.Round, 2.0, 32)
    assert hanging.area() == approx(0.0, abs=1e-6)
    assert {row["layer"] for row in _kept(out)} == {1}


@pytest.mark.parametrize(("deg", "top", "wide"), [(15, 0.85, 1.0), (15, 0.9, 1.0), (0, 1.08, 0.8), (90, 0.97, 1.2)])
def test_leaning_walls_leave_no_slivers(deg: float, top: float, wide: float) -> None:
    """A rib that leaves its block at an angle, all walls leaning (the outline scaled to `top` over 4 mm): the cut leaves no
    hair of the block's wall behind beside the kept rib (such bodies are dropped with a warning), adds nothing and
    keeps the rib whole in every layer."""
    rib = Section.square((24, wide), True).rotate(deg).translate((0, 2 if deg < 80 else 6))
    solid = manifold3d.Manifold.extrude(_rect(-10, -10, 10, 0) + rib, 4.0, scale_top=(top, top))
    part = MeshModel.from_manifold(solid, feature="part")
    env = envelope("print.relieve_first_layer", model=part)
    assert [w["code"] for w in env.get("warn", [])] == ["W_PRINT_RELIEF_REDUCED"]
    out = call("print.relieve_first_layer", model=part).models["out"].manifold
    assert (out - solid).volume() == approx(0.0, abs=1e-9) and len(out.decompose()) == len(solid.decompose())
    for z in (0.1, 0.3):
        lost = (solid.slice(z) - out.slice(z)) ^ _rect(-30, 1.0, 30, 30)  # above the block there is only the rib
        assert lost.area() == approx(0.0, abs=1e-6)


def test_a_part_of_thin_walls_only_is_refused() -> None:
    """A ring with a 1 mm wall would stand on a first layer 0.2 mm wide: E_PARAM_RANGE like an inset that takes the whole
    outline, and the retry works. A 0.5 mm wall has no room for any relief, so the fix does not offer one."""
    ring = _tall(_ring(30, 1.0))
    with pytest.raises(CadError) as info:
        call("print.relieve_first_layer", model=ring)
    assert (
        info.value.code == "E_PARAM_RANGE" and info.value.param == "inset_mm" and info.value.retry == {"inset_mm": 0.27}
    )
    out = call("print.relieve_first_layer", model=ring, **info.value.retry).models["out"].manifold
    assert _thin(out.slice(0.1)) == 0.0 and out.slice(0.1).area() < ring.manifold.slice(0.1).area() - 50
    with pytest.raises(CadError) as info:
        call("print.relieve_first_layer", model=_tall(_ring(30, 0.5)))
    assert info.value.retry is None and "as it is" in info.value.fix


def test_the_line_comes_from_the_printer() -> None:
    """With a 0.9 mm line (a 0.8 mm nozzle) a 1.5 mm rib keeps its width, which has 0.7 mm left; with 0.45 mm it does not
    need to."""
    part = _tall(_rect(0, 0, 20, 20) + _rect(19, 9, 50, 10.5))
    assert _kept(call("print.relieve_first_layer", model=part)) == []
    lines = {"outer": 0.9, "inner": 0.9, "solid": 0.9}
    with profile(
        "printer", "big", {"inherits": "fdm_generic_0.4", "nozzle_mm": 0.8, "line_width_mm": lines}
    ) as printer:
        (place,) = _kept(call("print.relieve_first_layer", model=part, printer=printer))
    assert place["width_mm"] == approx(1.5, abs=0.01)


def test_corners_and_teeth_stay_ordinary() -> None:
    """A 45 deg gusset, a gear with 1 mm module and a hexagon have ends narrower than a line at every corner. That is
    their shape, not a thin wall: the first layer is the outline pulled in by 0.4 mm, less what no line could print."""
    gusset = Section([[(0, 0), (30, 0), (0, 30)]])
    for outline in (gusset, _gear(1.0, 20), Section.circle(10, 6)):
        res = call("print.relieve_first_layer", model=_tall(outline))
        assert _kept(res) == [] and "thin" not in res.summary
        plain = outline.offset(-0.4, manifold3d.JoinType.Miter, 2.0)
        first = res.models["out"].manifold.slice(0.1)
        assert (first - plain).area() == approx(0.0, abs=1e-6) and _thin(first) == 0.0
        assert (plain - first).area() < 0.1 * len(outline.to_polygons()[0])


def _gear(module: float, teeth: int) -> manifold3d.CrossSection:
    """Straight-sided teeth of the usual proportions: 1.57 module wide at the pitch circle, 0.82 at the tip."""
    pitch, half, points = module * teeth / 2, math.pi / (2 * teeth), []
    for k in range(teeth):
        middle = 2 * math.pi * k / teeth
        for r, turn in ((-1.25, -1.25), (0, -1), (1, -0.52), (1, 0.52), (0, 1), (-1.25, 1.25)):
            radius, angle = pitch + r * module, middle + turn * half
            points.append((radius * math.cos(angle), radius * math.sin(angle)))
    return Section([points])


def test_too_large_inset() -> None:
    """Negative controls: an inset of 6 on a 10 mm cube removes the whole first outline (E_PARAM_RANGE on inset_mm);
    the repaired inset 0.4 passes."""
    with pytest.raises(CadError) as info:
        call("print.relieve_first_layer", model="fixture:cube", inset_mm=6)
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "inset_mm"
    assert call("print.relieve_first_layer", model="fixture:cube", inset_mm=0.4).data["layers"] == 2


def test_a_sheet_that_does_not_print_is_refused() -> None:
    """Slicers cut the first layer of 0.2 mm in its middle. A sheet of 0.05 mm ends below that, so there is nothing to
    relieve. One of 0.12 mm has a first layer: 20 x 12 mm lose 0.4 mm on each side, 240 - 19.2 x 11.2 = 24.96 mm2."""
    with pytest.raises(CadError) as info:
        call("print.relieve_first_layer", model=_tall(_rect(0, 0, 20, 12), 0.05))
    assert (
        info.value.code == "E_PARAM_RANGE" and "0.05 mm high" in info.value.msg and "nothing prints" in info.value.msg
    )
    assert call("print.relieve_first_layer", model=_tall(_rect(0, 0, 20, 12), 0.12)).data[
        "relieved_area_mm2"
    ] == approx(24.96, abs=1e-6)
