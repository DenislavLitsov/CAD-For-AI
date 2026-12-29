"""Sections in the plane of a face (kernel.sections). The section is that of the closed solid: a face lying in the plane
belongs to it, whichever side its material is on. So at a step the outlines of both sides are united, bodies that meet in
the plane count once, and an inner step leaves no line in the outline. Every value is worked out by hand from the drawing
of the part, and both kernels have to give it."""

from __future__ import annotations

import functools
import itertools
import math
from collections.abc import Callable
from typing import Any

import numpy as np
import pytest

from cad_for_ai.kernel.sections import planar_section
from cad_for_ai.lib.measure.sections import section_props

pytestmark = pytest.mark.brep
PI = math.pi


def _boss() -> Any:
    from build123d import Box, Cylinder, Pos

    return Box(60, 40, 8) + Pos(7, -4, 10) * Cylinder(10, 12)


def _blind_hole() -> Any:
    from build123d import Box, Cylinder, Pos

    return Box(60, 40, 8) - Pos(-11, 6, 1.5) * Cylinder(5, 5)


def _pocket() -> Any:
    from build123d import Box, Pos

    return Box(60, 40, 6) - Pos(5, -3, 1.5) * Box(20, 14, 3)


def _shaft() -> Any:
    """r 10 up to z = 0, a groove r 7 up to z = 6, r 10 up to z = 20, r 6 above, made by one turn."""
    from build123d import Axis, BuildLine, BuildPart, BuildSketch, Plane, Polyline, make_face, revolve

    outline = [(0, -20), (10, -20), (10, 0), (7, 0), (7, 6), (10, 6), (10, 20), (6, 20), (6, 35), (0, 35)]
    with BuildPart() as part:
        with BuildSketch(Plane.XZ):
            with BuildLine():
                Polyline(*outline, close=True)
            make_face()
        revolve(axis=Axis.Z)
    return part.part


def _counterbore() -> Any:
    from build123d import Box, Cylinder, Pos

    return Box(40, 40, 10) - Pos(3, 5, 0) * Cylinder(4, 10) - Pos(3, 5, 3) * Cylinder(8, 4)


def _ribs() -> Any:
    """A plate 60 x 40 x 10 with a rib over its full length and a block in one corner."""
    from build123d import Box, Pos

    return Box(60, 40, 10) + Pos(0, 10, 10) * Box(60, 4, 10) + Pos(-20, -15, 9) * Box(20, 10, 8)


def _offset_blocks() -> Any:
    """One body of two blocks, the upper one set off to the side: x -15..15, y -10..10 below z = 5, x -3..27, y 2..16
    above. Neither outline holds the other."""
    from build123d import Box, Pos

    return Box(30, 20, 10) + Pos(12, 9, 9) * Box(30, 14, 8)


def _bored() -> Any:
    """A block 40 x 20 x 10 with a through hole r 5 along z whose wall touches the plane y = 5."""
    from build123d import Box, Cylinder

    return Box(40, 20, 10) - Cylinder(5, 10)


def _half_bored() -> Any:
    """The same block; the hole is blind (z 1..5), so the line in which its wall touches y = 5 ends inside."""
    from build123d import Box, Cylinder, Pos

    return Box(40, 20, 10) - Pos(-6, 0, 3) * Cylinder(5, 4)


def _filleted_boss() -> Any:
    """The fillet r 2 at the foot of the boss runs out in the top of the plate (z = 4)."""
    from build123d import GeomType, fillet

    part = _boss()
    foot = [e for e in part.edges() if e.geom_type == GeomType.CIRCLE and abs(e.center().Z - 4) < 1e-6]
    return fillet(foot, 2)


def _bodies(*parts: Any) -> Any:
    from build123d import Compound

    return Compound([p.solids()[0] for p in parts])


def _stacked() -> Any:
    from build123d import Box, Pos

    return _bodies(Pos(0, 0, 5) * Box(20, 30, 10), Pos(0, 0, 15) * Box(20, 30, 10))


def _small_on_large() -> Any:
    from build123d import Box, Pos

    return _bodies(Pos(0, 0, 5) * Box(20, 30, 10), Pos(2, -3, 15) * Box(10, 12, 10))


def _overlapping() -> Any:
    from build123d import Box, Pos

    return _bodies(Pos(0, 0, 5) * Box(20, 20, 10), Pos(10, 4, 5) * Box(20, 20, 10))


def _bolt_in_plate() -> Any:
    from build123d import Box, Cylinder, Pos

    return _bodies(Pos(0, 0, 5) * Box(40, 30, 10) - Pos(6, 2, 5) * Cylinder(5, 10), Pos(6, 2, 8) * Cylinder(5, 20))


def _loose_bolt() -> Any:
    from build123d import Box, Cylinder, Pos

    return _bodies(Pos(0, 0, 5) * Box(40, 30, 10) - Pos(6, 2, 5) * Cylinder(5, 10), Pos(6, 2, 8) * Cylinder(4, 20))


def _side_by_side() -> Any:
    from build123d import Box, Pos

    return _bodies(Pos(0, 0, 5) * Box(20, 20, 10), Pos(20, 5, 5) * Box(20, 20, 10))


def _apart() -> Any:
    from build123d import Box, Pos

    return _bodies(Pos(0, 0, 5) * Box(20, 20, 10), Pos(45, 5, 5) * Box(20, 30, 10))


def _twice() -> Any:
    """The same block two times in one place, as a careless export has it."""
    from build123d import Box, Pos

    return _bodies(Pos(0, 0, 5) * Box(20, 30, 10), Pos(0, 0, 5) * Box(20, 30, 10))


# (part, plane) -> area, perimeter, regions, holes. plane: axis letter and offset
CASES: list[tuple[Callable[[], Any], str, float, tuple[float, float, int, int]]] = [
    (_boss, "z", 4.0, (2400, 200, 1, 0)),
    (_filleted_boss, "z", 4.0, (2400, 200, 1, 0)),
    (_blind_hole, "z", -1.0, (2400, 200, 1, 0)),
    (_pocket, "z", 0.0, (2400, 200, 1, 0)),
    (_shaft, "z", 0.0, (100 * PI, 20 * PI, 1, 0)),
    (_shaft, "z", 6.0, (100 * PI, 20 * PI, 1, 0)),
    (_shaft, "z", 20.0, (100 * PI, 20 * PI, 1, 0)),
    (_counterbore, "z", 1.0, (1600 - 16 * PI, 160 + 8 * PI, 1, 1)),
    (_ribs, "z", 5.0, (2400, 200, 1, 0)),
    (_offset_blocks, "z", 5.0, (600 + 420 - 18 * 8, 2 * (42 + 26), 1, 0)),
    (_bored, "y", 5.0, (400, 100, 1, 0)),
    (_half_bored, "y", 5.0, (400, 100, 1, 0)),
    (_stacked, "z", 10.0, (600, 100, 1, 0)),
    (_small_on_large, "z", 10.0, (600, 100, 1, 0)),
    (_overlapping, "z", 5.0, (2 * 400 - 10 * 16, 2 * (30 + 24), 1, 0)),
    (_bolt_in_plate, "z", 5.0, (1200, 140, 1, 0)),
    (_loose_bolt, "z", 5.0, (1200 - 25 * PI + 16 * PI, 140 + 18 * PI, 2, 1)),
    (_side_by_side, "z", 5.0, (800, 80 + 80 - 2 * 15, 1, 0)),
    (_apart, "z", 5.0, (400 + 600, 80 + 100, 2, 0)),
    (_twice, "z", 5.0, (600, 100, 1, 0)),
]
IDS = [f"{build.__name__[1:]}-{axis}{at:g}" for build, axis, at, _ in CASES]
# x_dir and normal of plane:<axis>=c
FRAMES = {"x": ((0, 1, 0), (1, 0, 0)), "y": ((1, 0, 0), (0, -1, 0)), "z": ((1, 0, 0), (0, 0, 1))}


def _plane(model: Any, axis: str, at: float, turn: np.ndarray | None = None, shift: Any = (0, 0, 0)) -> Any:
    """plane:<axis>=<at>, carried along with a part that was turned and shifted."""
    from cad_for_ai.kernel.model import Selection

    if turn is None:
        return f"plane:{axis}={at}"
    x_dir, normal = (turn @ np.asarray(v, dtype=float) for v in FRAMES[axis])
    origin = turn @ (at * np.eye(3)["xyz".index(axis)]) + np.asarray(shift)
    return Selection(model, "plane", (), (), geometry={"origin_mm": origin, "x_dir": x_dir, "normal": normal})


def _numbers(sec: Any) -> tuple[float, float, int, int]:
    """Area, perimeter, regions and holes of the outline (exact for straight lines and arcs)."""
    p = section_props(sec)
    return p.area_mm2, p.perimeter_mm, p.regions, p.holes


def _turned(shape: Any) -> tuple[Any, np.ndarray, np.ndarray]:
    """The part in a skew position, with the matrix and the shift that brought it there."""
    from build123d import Pos, Rot

    place = Pos(31.7, -12.3, 8.1) * Rot(20, 35, 10)
    m = place.wrapped.Transformation()
    turn = np.array([[m.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)])
    return place * shape, turn, np.array([m.Value(i, 4) for i in (1, 2, 3)])


@pytest.mark.parametrize("skew", [False, True], ids=["straight", "turned"])
@pytest.mark.parametrize(("build", "axis", "at", "want"), CASES, ids=IDS)
def test_a_face_in_the_plane_belongs_to_the_section(
    build: Callable[[], Any], axis: str, at: float, want: tuple[float, float, int, int], skew: bool
) -> None:
    """Exact part and mesh of it, straight and in a skew position: area, perimeter, regions and holes of the drawing. The
    outline that is handed on (loops, arcs) holds the same area, and an exact section has one face per region."""
    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.lib.sketch.profiles import section_entities, summarise

    shape, turn, shift = _turned(build()) if skew else (build(), None, (0, 0, 0))
    model = BrepModel.from_shape(shape, feature="part")
    sec = planar_section(model, _plane(model, axis, at, turn, shift))
    assert _numbers(sec)[:2] == pytest.approx(want[:2], rel=1e-9)
    assert _numbers(sec)[2:] == want[2:] and len(sec.faces) == want[2]
    assert sec.area_mm2 == pytest.approx(want[0], rel=1e-9)
    drawn = summarise(section_entities(sec.loops, sec.arcs))
    assert (drawn.area_mm2, drawn.perimeter_mm) == pytest.approx(want[:2], rel=1e-9)
    assert (drawn.profiles, drawn.holes) == want[2:]

    mesh = model.tessellate(0.01, 3.0)
    got = _numbers(planar_section(mesh, _plane(mesh, axis, at, turn, shift)))
    assert got[:2] == pytest.approx(want[:2], rel=1e-3) and got[2:] == want[2:]


@pytest.mark.parametrize(("build", "axis", "at"), [(_pocket, "z", 0.0), (_ribs, "z", 5.0), (_half_bored, "y", 5.0)])
def test_an_inner_step_leaves_no_trace_in_the_outline(build: Callable[[], Any], axis: str, at: float) -> None:
    """The outline of a plate at a step is the plate's: four corners, no point where the step met the edge."""
    from cad_for_ai.kernel.brep import BrepModel

    model = BrepModel.from_shape(build(), feature="part")
    (loop,) = planar_section(model, _plane(model, axis, at)).loops
    half = (30, 20) if axis == "z" else (20, 5)
    assert sorted((round(x, 9), round(y, 9)) for x, y in loop) == [
        (sx * half[0], sy * half[1]) for sx in (-1, 1) for sy in (-1, 1)
    ]


def _coarse(shape: Any) -> Any:
    """The part with the tolerance of one from a STEP file with few decimals."""
    from OCP.ShapeFix import ShapeFix_ShapeTolerance

    from cad_for_ai.kernel.brep import BrepModel

    ShapeFix_ShapeTolerance().SetTolerance(shape.wrapped, 1e-5)
    return BrepModel.from_shape(shape, feature="part")


def _rounded_top() -> Any:
    """A plate 60 x 40 whose upper rim has a round r 2: at its top there are 56 x 36 mm left."""
    from build123d import Axis, Box, fillet

    plate = Box(60, 40, 8)
    return fillet(plate.edges().group_by(Axis.Z)[-1], 2)


@pytest.mark.parametrize(
    ("build", "axis", "at", "want"),
    [*(c for c in CASES if c[0] in (_boss, _filleted_boss, _blind_hole, _pocket, _shaft, _counterbore, _ribs))]
    + [(_offset_blocks, "z", 5.0, (876, 136, 1, 0)), (_rounded_top, "z", 4.0, (56 * 36, 184, 1, 0))],
)
def test_the_walls_tell_where_the_material_is(
    build: Callable[[], Any], axis: str, at: float, want: tuple[float, float, int, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """In a part from a STEP file every edge at a face is checked for a piece that the kernel may have lost beside it. The walls
    that meet there tell where the material is. The inside test of the kernel, which takes 10 ms for a point at the teeth of
    a gear, is not asked."""
    from cad_for_ai.kernel import sections

    def asked(*_: Any) -> None:
        raise AssertionError("the inside test of the kernel was asked")

    monkeypatch.setattr(sections._Material, "filled", asked)
    sec = planar_section(_coarse(build()), f"plane:{axis}={at}")
    assert _numbers(sec)[:2] == pytest.approx(want[:2], rel=1e-6) and _numbers(sec)[2:] == want[2:]


def _surroundings(model: Any, plane: Any, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, list[Any], Any]:
    """What the section of a plane knows of the material beside it, the edges of its pieces, and the plane of the kernel."""
    from cad_for_ai.kernel import sections

    seen: list[Any] = []
    pieces = sections._pieces
    monkeypatch.setattr(sections, "_pieces", lambda *args: seen.append(args) or pieces(*args))
    planar_section(model, plane)
    monkeypatch.setattr(sections, "_pieces", pieces)
    op, faces, own, bodies, pln, _, coarse, _ = seen[0]
    return sections._Material(op, own, bodies, pln, max(1e-5, 3 * coarse)), sections._edges(faces), pln


def _within_rectangle(x: float, y: float, a: float, b: float) -> bool:
    return abs(x) < a / 2 and abs(y) < b / 2


def _seamed_bar() -> Any:
    from build123d import Cylinder

    return Cylinder(5, 12)


def _seamed_spline_bar() -> Any:
    """A bar whose wall is one closed spline, which begins and ends at (5, 0)."""
    from build123d import Edge, Pos, Vector, extrude, make_face

    around = [(5 * math.cos(t), 4 * math.sin(t)) for t in np.linspace(0, 2 * PI, 13)]
    return Pos(0, 0, -6) * extrude(make_face(Edge.make_spline([Vector(*p) for p in around])), 12)


# (part, plane) -> the share of material beside a point of the plane: 1 in its midst, 0.5 on a face in the plane, 0 outside
SHARES: list[tuple[Callable[[], Any], str, float, Callable[[float, float, float], float]]] = [
    (_boss, "z", 4, lambda x, y, z: 1 if math.hypot(x - 7, y + 4) < 10 else 0.5 * _within_rectangle(x, y, 60, 40)),
    (
        _filleted_boss,
        "z",
        4,
        lambda x, y, z: 1 if math.hypot(x - 7, y + 4) < 12 else 0.5 * _within_rectangle(x, y, 60, 40),
    ),
    (_rounded_top, "z", 4, lambda x, y, z: 0.5 * _within_rectangle(x, y, 56, 36)),
    (
        _blind_hole,
        "z",
        -1,
        lambda x, y, z: 0.5 if math.hypot(x + 11, y - 6) < 5 else 1.0 * _within_rectangle(x, y, 60, 40),
    ),
    (_shaft, "z", 0, lambda x, y, z: 1 if math.hypot(x, y) < 7 else 0.5 * (math.hypot(x, y) < 10)),
    (_seamed_bar, "y", 0, lambda x, y, z: 1.0 * _within_rectangle(x, z, 10, 12)),
    (_seamed_spline_bar, "y", 0, lambda x, y, z: 1.0 * _within_rectangle(x, z, 10, 12)),
]


@pytest.mark.parametrize(("build", "axis", "at", "share"), SHARES, ids=[case[0].__name__[1:] for case in SHARES])
def test_what_the_walls_tell_on_both_sides_of_an_edge(
    build: Callable[[], Any],
    axis: str,
    at: float,
    share: Callable[[float, float, float], float],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Right and left of every edge in the plane of a face, at rims and feet, sharp and rounded, and along the seam of a bar."""
    from cad_for_ai.kernel import sections

    model = _coarse(build())
    material, edges, pln = _surroundings(model, f"plane:{axis}={at}", monkeypatch)
    assert edges
    for edge in edges:
        _, *sides = sections._beside(edge, pln, 0.01)
        assert material.beside(edge, 3e-5) == tuple(share(p.X(), p.Y(), p.Z()) for p in sides)


@pytest.mark.parametrize("digits", [15, 5, 4])
def test_what_the_walls_tell_at_the_flanks_of_a_gear(
    digits: int, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """The foot of a flank is flat, from the root circle, r 9.75, to the base circle, r 12.686. In its plane the involute bends into
    the tooth outside the base circle, so there is nothing; inside the root circle there is the body of the gear. The involute
    begins without speed, and with few decimals it points anywhere at its beginning."""
    from build123d import Solid

    from cad_for_ai.kernel import sections
    from cad_for_ai.kernel.brep import BrepModel, _vec
    from cad_for_ai.kernel.model import Selection
    from cad_for_ai.testing import call

    gear = call("std.gear", module_mm=3, teeth=9, width_mm=5, kernel="brep").models["out"]
    model, axes, shift = _from_step(Solid(gear.solid()), (141, 57, 23), digits, tmp_path)
    drawn = BrepModel.from_shape(gear.solid(), feature="gear")
    feet = [f for f in map(drawn.face_props, range(len(drawn.faces()))) if f.type == "plane" and abs(f.normal[2]) < 0.1]
    assert len(feet) == 18
    for foot in feet:
        centre, normal = np.array(foot.centroid_mm), np.array(foot.normal)
        frame = {"origin_mm": axes @ centre + shift, "x_dir": axes[:, 2], "normal": axes @ normal}
        plane = Selection(model, "plane", (), (), geometry=frame)
        material, edges, pln = _surroundings(model, plane, monkeypatch)
        seen = set()
        for edge in edges:
            middle, *sides = (axes.T @ (_vec(p) - shift) for p in sections._beside(edge, pln, 0.05))
            r = float(np.hypot(*middle[:2]))
            if min(abs(r - 9.75), abs(r - 12.686)) < 2e-3 and middle[:2] @ centre[:2] > 0:
                far = [float(np.hypot(*p[:2])) for p in sides]
                want = tuple(0.0 if q > 12.7 else 1.0 if q < 9.74 else 0.5 for q in far)
                assert material.beside(edge, 3e-3) == want, (foot.name, r)
                seen.add(want)
        assert len({frozenset(want) for want in seen}) == 2, foot.name


def test_a_blade_has_nothing_to_tell_in_front_of_its_edge(monkeypatch: pytest.MonkeyPatch) -> None:
    """A wedge of half a degree, cut in the plane that halves it: behind its edge is the midst of the material, but the walls lie so
    close to the plane that they do not tell what is in front of it."""
    from build123d import BuildLine, BuildPart, BuildSketch, Plane, Polyline, extrude, make_face

    from cad_for_ai.kernel import sections

    rise = 20 * math.tan(math.radians(0.25))
    with BuildPart() as blade:
        with BuildSketch(Plane.XZ):
            with BuildLine():
                Polyline((0, 0), (20, -rise), (20, rise), close=True)
            make_face()
        extrude(amount=5, both=True)
    material, edges, pln = _surroundings(_coarse(blade.part), "plane:z=0", monkeypatch)
    (tip,) = [edge for edge in edges if abs(sections._beside(edge, pln, 0.0)[0].X()) < 1e-6]
    _, *sides = sections._beside(tip, pln, 0.01)
    assert material.beside(tip, 3e-5) == tuple(1.0 if p.X() > 0 else None for p in sides)


def test_a_wall_that_ends_close_beyond_the_edge(monkeypatch: pytest.MonkeyPatch) -> None:
    """The top of a block is a spline that begins level and without speed, and rises to the right. 0.00001 mm above its beginning
    the plane leaves it 0.003 mm from its end. To the right is the midst of the material; to the left the wall is too close to
    the plane to tell. Beyond its end the spline would come back."""
    from build123d import Bezier, BuildLine, BuildPart, BuildSketch, Polyline, extrude, make_face

    from cad_for_ai.kernel import sections
    from cad_for_ai.kernel.brep import BrepModel

    with BuildPart() as block:
        with BuildSketch():
            with BuildLine():
                Bezier((0, 0), (0, 0), (6, 0), (10, 5))
                Polyline((10, 5), (10, -6), (0, -6), (0, 0))
            make_face()
        extrude(amount=5)
    model = BrepModel.from_shape(block.part, feature="block")
    material, edges, pln = _surroundings(model, "plane:y=0.00001", monkeypatch)
    (edge,) = [edge for edge in edges if abs(sections._beside(edge, pln, 0.0)[0].X()) < 0.01]
    _, *sides = sections._beside(edge, pln, 0.01)
    assert material.beside(edge, 3e-5) == tuple(1.0 if p.X() > 0.003 else None for p in sides)


def test_an_edge_in_the_place_of_another_may_run_the_other_way() -> None:
    """The kernel may put an edge of its own in the place of one of the part, which begins where the other one ends."""
    from build123d import Axis, Box
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.collections import List_TopoDS_Shape

    from cad_for_ai.kernel.sections import _Material

    block = Box(20, 16, 8)
    edge = block.edges().group_by(Axis.Z)[-1][0]
    curve = BRepAdaptor_Curve(edge.wrapped)
    ends = [curve.Value(k) for k in (curve.FirstParameter(), curve.LastParameter())]
    for new, same in ((BRepBuilderAPI_MakeEdge(*ends).Edge(), 1), (BRepBuilderAPI_MakeEdge(*ends[::-1]).Edge(), -1)):

        class Cut:
            """What the boolean tells of its history: this one edge was changed."""

            Generated = staticmethod(lambda _: List_TopoDS_Shape())

            @staticmethod
            def Modified(shape: Any, new: Any = new) -> Any:
                changed = List_TopoDS_Shape()
                if shape.IsSame(edge.wrapped):
                    changed.Append(new)
                return changed

        class Idle:
            """A boolean that changed nothing."""

            Generated = Modified = staticmethod(lambda _: List_TopoDS_Shape())

        before = _Material(Idle(), [block.wrapped], [], None, 1e-5)._at(edge.wrapped)
        after = _Material(Cut(), [block.wrapped], [], None, 1e-5)._at(new)
        assert sorted(sense for _, sense in before) == [-1, 1]
        assert [sense for _, sense in after] == [same * sense for _, sense in before]


def test_an_edge_far_coarser_than_the_part_stands_for_another(monkeypatch: pytest.MonkeyPatch) -> None:
    """Where the kernel gives an edge a tolerance of 0.2 mm in a part that is exact to 0.00001 mm, it has put a line in the place
    of an arc. Such an outline is not taken."""
    from OCP.BRep import BRep_Builder

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel import sections

    model, common = _coarse(_boss()), sections._common

    def careless(*args: Any) -> Any:
        op, faces, *rest = common(*args)
        BRep_Builder().UpdateEdge(sections._edges(faces)[0], 0.2)
        return op, faces, *rest

    assert planar_section(model, "plane:z=10").area_mm2 == pytest.approx(100 * PI, rel=1e-6)
    monkeypatch.setattr(sections, "_common", careless)
    with pytest.raises(CadError, match="lost a piece"):
        planar_section(model, "plane:z=10")


def test_the_search_for_a_place_on_a_wall() -> None:
    """The distance from an edge grows with the step, with its square and later slower, with its fifth power, after a slow start,
    or it ends."""
    from cad_for_ai.kernel.sections import _grown_to

    for grows in (
        lambda s: 3 * s,
        lambda s: 0.02 * s**2,
        lambda s: 0.02 * s**2 / (1 + 0.02 * s),
        lambda s: 1e-3 * s**5,
        lambda s: max(1e-9, s - 2),
    ):
        for first in (1e-6, 1.0, 1e6):
            for most in (7.5, 100.0, math.inf):
                calls: list[float] = []
                step = _grown_to(lambda s, f=grows, c=calls: c.append(s) or f(s), 0.01, first, most)
                assert 0.005 < grows(step) < 0.02 and len(calls) < 25 and max(calls) <= most
    assert _grown_to(lambda s: 1e-4 * s, 0.01, 1e9, 7.5) == 7.5


def test_the_inside_of_a_bore_is_no_piece(monkeypatch: pytest.MonkeyPatch) -> None:
    """In a part from a STEP file the kernel may return the inside of a bore as a face beside the plate. It is left out, and
    when it comes alone, the plate is looked for in vain and there is an error."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.TopAbs import TopAbs_WIRE
    from OCP.TopoDS import TopoDS

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel import sections

    model, common, alone = _coarse(_counterbore()), sections._common, False

    def with_the_bore(bodies: list[Any], big: Any, pln: Any, *how: float) -> Any:
        op, faces, *rest = common(bodies, big, pln, *how)
        (plate,) = faces
        rims = sorted(sections._explore(plate, TopAbs_WIRE), key=lambda rim: sections._rim([rim]))
        inside = BRepBuilderAPI_MakeFace(pln, TopoDS.Wire(rims[0].Reversed())).Face()
        assert sections._area([inside], curved=False) == pytest.approx(16 * PI, rel=1e-6)
        return op, [inside] if alone else [plate, inside], *rest

    monkeypatch.setattr(sections, "_common", with_the_bore)
    assert _numbers(planar_section(model, "plane:z=-3")) == pytest.approx(
        (1600 - 16 * PI, 160 + 8 * PI, 1, 1), rel=1e-6
    )
    alone = True
    with pytest.raises(CadError, match="lost a piece"):
        planar_section(model, "plane:z=-3")


def test_nothing_lies_beside_an_edge_that_stands_on_the_plane(monkeypatch: pytest.MonkeyPatch) -> None:
    """A step of a hair leaves edges that stand upright and yet begin and end in the plane. They have no right and left there."""
    from cad_for_ai.kernel import sections

    material, _, pln = _surroundings(_coarse(_boss()), "plane:z=4", monkeypatch)
    edges = [edge for wall, _ in material.walls for edge in sections._edges([wall])]
    upright = [edge for edge in edges if abs(sections._rim([edge]) - 8) < 1e-6]
    assert len(upright) == 8  # the four at the corners of the plate, on two walls each
    for edge in upright:
        assert len(sections._beside(edge, pln, 0.01)) == 1 and material.beside(edge, 1e-5) == (None, None)


def test_the_top_of_a_rib_as_thin_as_a_hair() -> None:
    """A rib 2 mm long and 0.04 mm wide on a plate, with round ends written as splines, in a part from a STEP file, cut in the plane
    of its top. The outline draws so small an end with two chords, which leave out more of the face than the distance from its
    rim at which the face is looked for."""
    from build123d import Bezier, Box, BuildLine, BuildPart, BuildSketch, Line, Plane, extrude, make_face

    with BuildPart() as part:
        Box(20, 10, 3)
        with BuildSketch(Plane((0, 0, 1.5))):
            with BuildLine():
                Bezier((-1, -0.02), (-1.026, -0.02), (-1.026, 0.02), (-1, 0.02))
                Line((-1, 0.02), (1, 0.02))
                Bezier((1, 0.02), (1.026, 0.02), (1.026, -0.02), (1, -0.02))
                Line((1, -0.02), (-1, -0.02))
            make_face()
        extrude(amount=1)
    sec = planar_section(_coarse(part.part), "plane:z=2.5")
    # beside the straight part each end holds 0.6 of the rectangle round the poles of its curve
    assert sec.area_mm2 == pytest.approx(2 * 0.04 + 2 * 0.6 * 0.04 * 0.026, rel=1e-6) and len(sec.loops) == 1


def test_a_wall_with_a_dent_smaller_than_the_part_is_coarse(monkeypatch: pytest.MonkeyPatch) -> None:
    """The top of a block is level up to x = 0 and rises from there, but begins with a dent of 0.004 mm. With a tolerance of 0.015 mm
    the dent tells nothing: 0.3 mm farther on the wall has risen, and to the right of the edge is the midst of the material."""
    from build123d import BuildLine, BuildPart, BuildSketch, Polyline, Spline, extrude, make_face
    from OCP.ShapeFix import ShapeFix_ShapeTolerance

    from cad_for_ai.kernel import sections
    from cad_for_ai.kernel.brep import BrepModel

    with BuildPart() as block:
        with BuildSketch():
            with BuildLine():
                Spline((0, 0), (0.01, -0.004), (0.1, 0.005), (0.3, 0.05), (5, 2))
                Polyline((5, 2), (5, -4), (-10, -4), (-10, 0), (0, 0))
            make_face()
        extrude(amount=6)
    ShapeFix_ShapeTolerance().SetTolerance(block.part.wrapped, 0.015)
    material, edges, pln = _surroundings(BrepModel.from_shape(block.part, feature="block"), "plane:y=0", monkeypatch)
    here = [edge for edge in edges if abs(sections._beside(edge, pln, 0.0)[0].X()) < 1e-6]
    assert here
    for edge in here:
        _, *sides = sections._beside(edge, pln, 0.01)
        assert material.beside(edge, 0.045) == tuple(1.0 if p.X() > 0 else 0.5 for p in sides)


@pytest.mark.parametrize("below", [0.0, 0.001])
def test_a_very_coarse_bar_on_its_lowest_line(below: float) -> None:
    """A bar r 7 with a pocket 4 x 0.3 mm in its lowest line and a tolerance of 0.02 mm. The short sides of the pocket rise by
    0.0016 mm, but the wall between them is round: it only touches the plane, and there is no section."""
    from build123d import Box, Cylinder, Pos, Rot
    from OCP.ShapeFix import ShapeFix_ShapeTolerance

    from cad_for_ai.kernel.brep import BrepModel

    shape = (Rot(0, 90, 0) * Cylinder(7, 20) - Pos(3, 0, -7) * Box(4, 0.3, 2)).solids()[0].wrapped
    ShapeFix_ShapeTolerance().SetTolerance(shape, 0.02)
    model = BrepModel.from_shape(shape, feature="bar")
    assert planar_section(model, f"plane:z={-7 - below}").loops == []
    assert planar_section(model, "plane:z=0").area_mm2 == pytest.approx(280, rel=1e-6)


def test_a_plane_beside_the_edge_of_a_very_coarse_part() -> None:
    """A block 20 x 10 with a bevel of 1 mm round its top and a tolerance of 0.01 mm, cut 0.02 mm above the lower edge of the bevel.
    That edge does not lie in the plane, although three times the tolerance reach that far, and need not be in the outline."""
    from build123d import Axis, Box, chamfer
    from OCP.ShapeFix import ShapeFix_ShapeTolerance

    from cad_for_ai.kernel.brep import BrepModel

    shape = chamfer(Box(20, 10, 6).edges().group_by(Axis.Z)[-1], 1).wrapped
    ShapeFix_ShapeTolerance().SetTolerance(shape, 0.01)
    sec = planar_section(BrepModel.from_shape(shape, feature="block"), "plane:z=2.02")
    assert _numbers(sec) == pytest.approx((19.96 * 9.96, 2 * (19.96 + 9.96), 1, 0), rel=1e-6)


@pytest.mark.parametrize("round_", [True, False], ids=["tube", "rib"])
def test_a_wall_thinner_than_the_way_to_the_farther_place(round_: bool) -> None:
    """A tube and a rib with a wall of 0.2 mm, made of two on top of each other, so that edges run round them half way up. In a
    part from a STEP file the midst of the material is looked for beside these edges, 0.01 mm from them. 0.3 mm from them,
    where a coarser part is looked at, there is nothing."""
    from build123d import Box, Compound, Cylinder, Pos
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse

    thin = Cylinder(5, 4) - Cylinder(4.8, 9) if round_ else Box(10, 0.2, 4)
    low, high = (part.solids()[0].wrapped for part in (thin, Pos(0, 0, 4) * thin))
    model = _coarse(Compound(BRepAlgoAPI_Fuse(low, high).Shape()).solids()[0])
    want = (PI * (25 - 4.8**2), 19.6 * PI, 1, 1) if round_ else (2, 20.4, 1, 0)
    assert _numbers(planar_section(model, "plane:z=2")) == pytest.approx(want, rel=1e-6)


def test_a_plane_above_a_very_coarse_part() -> None:
    """One edge that is off by 0.08 mm makes the whole part coarse. A plane 0.1 mm above it still misses it."""
    from OCP.ShapeFix import ShapeFix_ShapeTolerance

    from cad_for_ai.kernel.brep import BrepModel

    shape = _boss().wrapped
    ShapeFix_ShapeTolerance().SetTolerance(shape, 0.08)
    model = BrepModel.from_shape(shape, feature="part")
    assert planar_section(model, "plane:z=16.1").loops == []
    assert planar_section(model, "plane:z=3.9").area_mm2 == pytest.approx(2400, rel=1e-6)


@pytest.mark.parametrize("below", [True, False])
def test_beside_a_step_only_one_side_counts(below: bool) -> None:
    """0.001 mm below the top of the plate it is the plate, 0.001 mm above it the boss alone, on both kernels."""
    from cad_for_ai.kernel.brep import BrepModel

    model = BrepModel.from_shape(_boss(), feature="part")
    want = (2400, 200, 1, 0) if below else (100 * PI, 20 * PI, 1, 0)
    for m in (model, model.tessellate(0.001, 1.0)):
        got = _numbers(planar_section(m, f"plane:z={3.999 if below else 4.001}"))
        assert got[:2] == pytest.approx(want[:2], rel=1e-3) and got[2:] == want[2:]


def _lying_pipes() -> Any:
    from build123d import Cylinder, Pos, Rot

    pipe = Cylinder(10, 60) - Cylinder(8, 60)
    return _bodies(*(Pos(x, 0, 10) * Rot(90, 0, 0) * pipe for x in (0, 20)))


def _balls() -> Any:
    from build123d import Pos, Sphere

    return _bodies(Pos(0, 0, 10) * Sphere(10), Pos(15, 0, 10) * Sphere(10))


@pytest.mark.parametrize("skew", [False, True], ids=["straight", "turned"])
@pytest.mark.parametrize("build", [_lying_pipes, _balls])
def test_a_plane_that_only_touches_several_bodies(build: Callable[[], Any], skew: bool) -> None:
    """Two pipes side by side on the plane z = 0, or two balls that run into each other: at z = 0 and z = 20 there is no
    section. A block beside them that the plane cuts is the section alone."""
    from build123d import Box, Compound, Pos

    from cad_for_ai.kernel.brep import BrepModel

    block = Pos(60, 0, 10) * Box(8, 6, 40)
    for parts, want in ((build(), (0, 0, 0, 0)), (Compound([build(), block]), (48, 28, 1, 0))):
        shape, turn, shift = _turned(parts) if skew else (parts, None, (0, 0, 0))
        model = BrepModel.from_shape(shape, feature="set")
        for z in (0.0, 20.0):
            sec = planar_section(model, _plane(model, "z", z, turn, shift))
            assert _numbers(sec) == (pytest.approx(want[0]), pytest.approx(want[1]), *want[2:]), z
            assert len(sec.faces) == len(sec.loops) == want[2]


def test_a_helical_gear_under_its_hub() -> None:
    """The end face of a gear with 12 helical teeth under a hub d 14.4: the section is the whole gear, as large as 0.01 mm deeper. The
    kernel gives up when it has to join the edges of this outline, and the section was refused."""
    from build123d import Align, Cylinder, Pos, Solid

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.testing import call

    params = {"module_mm": 2, "teeth": 12, "width_mm": 6, "helix_deg": 20, "kernel": "brep"}
    gear = call("std.gear_helical", **params).models["out"]
    hub = Pos(0, 0, 6) * Cylinder(7.2, 5, align=(Align.CENTER, Align.CENTER, Align.MIN))
    model = BrepModel.from_shape(Solid(gear.solid()) + hub, feature="gear")
    here, deeper = (planar_section(model, f"plane:z={z}") for z in (6, 5.99))
    assert here.area_mm2 == pytest.approx(deeper.area_mm2, rel=1e-6) and here.area_mm2 > 3 * PI * 7.2**2
    assert _numbers(here)[1] == pytest.approx(_numbers(deeper)[1], rel=1e-3) and _numbers(here)[2:] == (1, 0)


def test_a_gear_from_a_step_file_in_the_planes_of_its_flanks(tmp_path: Any) -> None:
    """A spur gear with 9 teeth from a file with four decimals, askew, cut lengthwise in the plane of the flat foot of every flank.
    The involutes begin at the base circle without speed, so with few decimals they point anywhere at their edge, even back
    along the plane. Every section has the area of that of the drawn gear, taken from its mesh."""
    from build123d import Solid

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.model import Selection
    from cad_for_ai.kernel.sections import face_frame
    from cad_for_ai.testing import call

    gear = call("std.gear", module_mm=3, teeth=9, width_mm=5, kernel="brep").models["out"]
    model, axes, shift = _from_step(Solid(gear.solid()), (141, 57, 23), 4, tmp_path)
    drawn = BrepModel.from_shape(gear.solid(), feature="gear")
    mesh = drawn.tessellate(0.005, 3.0)
    feet = [f for f in map(drawn.face_props, range(len(drawn.faces()))) if f.type == "plane" and abs(f.normal[2]) < 0.1]
    assert len(feet) == 18
    for foot in feet:
        origin, x_dir, normal = (np.array(v) for v in face_frame(foot.centroid_mm, foot.normal))
        plain = {"origin_mm": origin, "x_dir": x_dir, "normal": normal}
        askew = {"origin_mm": axes @ origin + shift, "x_dir": axes @ x_dir, "normal": axes @ normal}
        want = planar_section(mesh, Selection(mesh, "plane", (), (), geometry=plain))
        sec = planar_section(model, Selection(model, "plane", (), (), geometry=askew))
        assert sec.area_mm2 == pytest.approx(want.area_mm2, rel=2e-3), foot.name


def test_an_exception_of_the_kernel_is_no_end(monkeypatch: pytest.MonkeyPatch) -> None:
    """The kernel gives up with exceptions of its own. The next way to the section is tried then, and when none is left there is an
    error that names the section and a way on. A mistake in the program is not hidden like that."""
    from OCP.gp import gp_Vec

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel import sections
    from cad_for_ai.kernel.brep import BrepModel

    model, common, calls = BrepModel.from_shape(_boss(), feature="part"), sections._common, []

    def gives_up(*args: Any) -> Any:
        calls.append(args)
        if len(calls) <= times:
            gp_Vec().Normalized()  # a vector without length has no direction
        return common(*args)

    monkeypatch.setattr(sections, "_common", gives_up)
    times = 1
    assert _numbers(planar_section(model, "plane:z=4")) == pytest.approx((2400, 200, 1, 0), rel=1e-6)
    times = 1000
    with pytest.raises(CadError, match="the planar section failed") as err:
        planar_section(model, "plane:z=4")
    assert err.value.code == "E_GEOM_OP_FAILED" and "model.convert" in str(err.value.fix)
    monkeypatch.setattr(sections, "_common", lambda *_: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        planar_section(model, "plane:z=4")


def test_a_plane_that_touches_a_ball() -> None:
    """At its highest and lowest point a ball has no section, in whatever position it lies: neither a speck of 1e-13 mm2 that
    counts as a region, nor an error."""
    from build123d import Pos, Rot, Sphere

    from cad_for_ai.kernel.brep import BrepModel

    rng = np.random.default_rng(2)
    for _ in range(25):
        r = float(rng.choice([2, 3.5, 5, 7.5, 12]))
        place = Pos(*rng.uniform(-40, 40, 3)) * Rot(*rng.uniform(0, 360, 3))
        m = place.wrapped.Transformation()
        turn = np.array([[m.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)])
        shift = np.array([m.Value(i, 4) for i in (1, 2, 3)])
        ball = BrepModel.from_shape(place * Sphere(r), feature="ball")
        for axis, z in (("y", r), ("y", -r), ("z", r), ("z", -r)):
            sec = planar_section(ball, _plane(ball, axis, z, turn, shift))
            assert (sec.loops, sec.faces, sec.area_mm2) == ([], (), 0.0)


def _notched() -> Any:
    """A wedge with a round notch r 6 in its side. The kernel by itself finds no section in the plane of the notch's axis."""
    from build123d import Cylinder, Pos, Wedge

    return Wedge(10.5, 10, 5.5, 2.625, 1.375, 5.25, 5.5) - Pos(4.5, -2, -2) * Cylinder(6, 10)


def _notched_with_legs() -> Any:
    """The same body with two legs 4 x 3 that the plane cuts beside it, one of them 7 x 3 from the plane on."""
    from build123d import Box, Pos

    legs = Pos(14, 6, 0.5) * Box(32, 4, 3) + Pos(18, 0, 0.5) * Box(4, 16, 3) + Pos(28, -2, 0.5) * Box(4, 20, 3)
    return _notched() + legs + Pos(29.5, 2, 0.5) * Box(7, 8, 3)


@pytest.mark.parametrize("skew", [False, True], ids=["straight", "turned"])
def test_a_piece_that_the_kernel_loses(skew: bool) -> None:
    """In the plane of the axis the wedge is 2.9625 x 5.0875 mm. It is missing neither when it is the whole section, nor when
    a leg of the same body or another body is cut in the same plane, nor when a face of the body lies in it."""
    from build123d import Box, Compound, Pos

    from cad_for_ai.kernel.brep import BrepModel

    area, length = 2.9625 * 5.0875, 2 * (2.9625 + 5.0875)
    two = Compound([_notched().solids()[0], (Pos(20, 0, 0) * Box(6, 9, 5)).solids()[0]])
    for part, want in (
        (_notched(), (area, length, 1, 0)),
        (_notched_with_legs(), (area + 12 + 21, length + 14 + 20, 3, 0)),
        (two, (area + 30, length + 22, 2, 0)),
    ):
        shape, turn, shift = _turned(part) if skew else (part, None, (0, 0, 0))
        model = BrepModel.from_shape(shape, feature="part")
        sec = planar_section(model, _plane(model, "y", -2.0, turn, shift))
        assert _numbers(sec)[:2] == pytest.approx(want[:2], rel=1e-6) and _numbers(sec)[2:] == want[2:]
        assert sec.area_mm2 == pytest.approx(want[0], rel=1e-6) and len(sec.loops) == len(sec.faces) == want[2]


def _placed(part: Any, turn: tuple[int, int, int]) -> tuple[Any, np.ndarray, np.ndarray]:
    """The part in a skew position, with the turn in every number; the turn and the shift."""
    from build123d import Pos, Rot
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform

    from cad_for_ai.kernel.brep import BrepModel

    m = (Pos(12.345678, -4.56789, 6.7891) * Rot(*turn)).wrapped.Transformation()
    placed = BRepBuilderAPI_Transform(part.solids()[0].wrapped, m, True).Shape()
    axes = np.array([[m.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)])
    return BrepModel.from_shape(placed, feature="part"), axes, np.array([m.Value(i, 4) for i in (1, 2, 3)])


def _from_step(part: Any, turn: tuple[int, int, int], digits: int, folder: Any) -> tuple[Any, np.ndarray, np.ndarray]:
    """The part in a skew position, read from a STEP file whose numbers end after so many decimals; the turn and the shift."""
    import re

    from build123d import export_step

    from cad_for_ai.testing import call

    placed, axes, shift = _placed(part, turn)
    export_step(placed.b3d(), str(folder / "part.step"))
    head, data = (folder / "part.step").read_text().split("DATA;", 1)
    data = re.sub(r"(?<![#\w'])-?\d+\.\d*(?:E[-+]?\d+)?", lambda n: f"{float(n.group()):.{digits}f}", data)
    (folder / "few.step").write_text(head + "DATA;" + data)
    return call("io.read", path=(folder / "few.step").as_posix(), as_kind="brep").models["out"], axes, shift


@pytest.mark.parametrize(
    ("digits", "turn"),
    [
        (7, (141, 357, 57)),
        (7, (185, 240, 246)),
        (7, (197, 215, 20)),
        (7, (358, 145, 298)),
        (6, (141, 64, 63)),
        (6, (129, 118, 308)),
        (6, (304, 161, 129)),
        (4, (110, 13, 167)),
        (3, (285, 275, 283)),
    ],
)
def test_a_part_from_a_step_file_with_few_decimals(digits: int, turn: tuple[int, int, int], tmp_path: Any) -> None:
    """A bar r 6, 30 long, with a block 12 x 16 x 8 on it whose inner side cuts through the bar, askew. Where a STEP file rounds
    it, its edges end a little beside its walls, and the kernel lost pieces or the whole section, even straight across the
    bar. Every cut has its area from the drawing: across the bar, through the block, at its foot and its top, along the axis,
    and in the plane of the inner side."""
    from build123d import Align, Box, Cylinder, Pos

    base = (Align.CENTER, Align.CENTER, Align.MIN)
    part = Cylinder(6, 30, align=base) + Pos(9, 0, 10) * Box(12, 16, 8, align=base)
    bar, axes, shift = _from_step(part, turn, digits, tmp_path)
    chord = 2 * math.sqrt(27)  # where the inner side of the block, x = 3, cuts the bar
    block = 36 * PI - (36 * PI / 3 - 1.5 * chord) + 12 * 16
    for axis, at, area in (
        ("z", 5.0, 36 * PI),
        ("z", 12.0, block),
        ("z", 10.0, block),
        ("z", 18.0, block),
        ("y", 0.0, 12 * 30 + 9 * 8),
        ("x", 3.0, 30 * chord + 8 * (16 - chord)),
    ):
        sec = planar_section(bar, _plane(bar, axis, at, axes, shift))
        assert sec.area_mm2 == pytest.approx(area, rel=max(2e-4, 10.0**-digits)), (axis, at)
        assert len(sec.faces) == len(sec.loops) == 1, (axis, at)


@pytest.mark.parametrize(
    ("digits", "turn", "beside"),
    [
        (6, (186, 154, 212), 0),
        (5, (119, 187, 203), 0),
        (5, (89, 243, 242), 0),
        (4, (212, 340, 70), 0),
        (7, (273, 354, 137), 1),
        (6, (322, 288, 158), 1),
    ],
)
def test_a_stepped_tube_from_a_step_file(digits: int, turn: tuple[int, int, int], beside: float, tmp_path: Any) -> None:
    """A tube r 8 with a bore r 3, from z = 6 on r 5. In the drawn plane of its end the face of the file is askew by the
    rounding, so the plane crosses it, and the kernel took half of the ring, or the disc without the bore. Straight across the
    tube, 1 mm beside a face of the file, it found nothing, because the axis is all but the normal of the plane."""
    from build123d import Align, Cylinder, Pos

    from cad_for_ai.kernel.model import Selection
    from cad_for_ai.kernel.sections import face_frame

    low = (Align.CENTER, Align.CENTER, Align.MIN)
    tube = Cylinder(8, 6, align=low) + Pos(0, 0, 6) * Cylinder(5, 5, align=low) - Cylinder(3, 11, align=low)
    model, axes, shift = _from_step(tube, turn, digits, tmp_path)
    planes = {8: _plane(model, "z", 0, axes, shift)}
    if beside:
        planes = {}
        for face in (f for f in map(model.face_props, range(len(model.faces()))) if f.type == "plane"):
            origin, x_dir, normal = face_frame(np.array(face.centroid_mm) - beside * np.array(face.normal), face.normal)
            frame = {"origin_mm": origin, "x_dir": x_dir, "normal": normal}
            planes[5 if face.area_mm2 < 60 else 8] = Selection(model, "plane", (), (), geometry=frame)
    for r, plane in planes.items():
        sec = planar_section(model, plane)
        assert sec.area_mm2 == pytest.approx(PI * (r**2 - 9), rel=1e-4), r
        assert _numbers(sec)[1:] == (pytest.approx(2 * PI * (r + 3), rel=2e-3), 1, 1), r


@pytest.mark.parametrize(
    ("part", "digits", "turn"),
    [
        ("small", 6, (211, 10, 305)),
        ("small", 5, (62, 358, 96)),
        ("small", 5, (160, 32, 235)),
        ("small", 4, (197, 241, 262)),
        ("small", 4, (19, 223, 109)),
        ("large", 5, (230, 301, 264)),
        ("large", 5, (67, 62, 143)),
        ("large", 4, (209, 213, 237)),
        ("large", 4, (263, 200, 216)),
        ("cone", 4, (256, 115, 351)),
    ],
)
def test_the_ends_and_joints_of_round_parts_from_a_step_file(
    part: str, digits: int, turn: tuple[int, int, int], tmp_path: Any
) -> None:
    """In the drawn planes of the ends of a tube 1 mm long (r 1.4 and 1) and of one 30 mm long (r 60 and 20), and where a cone goes
    over into a bar. In the file these faces are askew by the rounding, 0.0002 mm at the rim of the large tube. The kernel left
    out the bore of the small one or cut an arc of its rim short, half of the large ring or all of it, and the whole section
    at the joint."""
    from build123d import Align, Cone, Cylinder, Pos

    low = (Align.CENTER, Align.CENTER, Align.MIN)
    if part == "small":
        solid, cuts = Cylinder(1.4, 1, align=low) - Cylinder(1, 4, align=low), {0: 0.96 * PI, 1: 0.96 * PI}
    elif part == "large":
        solid, cuts = Cylinder(60, 30, align=low) - Cylinder(20, 90, align=low), {0: 3200 * PI, 30: 3200 * PI}
    else:
        solid = Cone(20, 14, 9, align=low) + Pos(0, 0, 9) * Cylinder(14, 15, align=low)
        cuts = {0: 400 * PI, 9: 196 * PI, 24: 196 * PI}
    model, axes, shift = _from_step(solid, turn, digits, tmp_path)
    for z, area in cuts.items():
        sec = planar_section(model, _plane(model, "z", z, axes, shift))
        assert sec.area_mm2 == pytest.approx(area, rel=2e-4), z
        assert _numbers(sec)[2:] == (1, 0 if part == "cone" else 1), z


def test_a_crumb_of_an_edge_need_not_be_drawn() -> None:
    """The corner of a plate 20 x 10 is cut off by 0.0001 mm, in a part with a tolerance of 0.0003 mm: the kernel makes one corner
    of the two, and the edge between them is in no outline. Half way up, that holds for the cut of the narrow wall there."""
    from build123d import BuildLine, BuildPart, BuildSketch, Polyline, extrude, make_face
    from OCP.ShapeFix import ShapeFix_ShapeTolerance

    from cad_for_ai.kernel.brep import BrepModel

    with BuildPart() as plate:
        with BuildSketch():
            with BuildLine():
                Polyline((0, 0), (20, 0), (20, 9.9999), (19.9999, 10), (0, 10), close=True)
            make_face()
        extrude(amount=3)
    assert min(edge.length for edge in plate.part.edges()) < 2e-4
    ShapeFix_ShapeTolerance().SetTolerance(plate.part.wrapped, 3e-4)
    model = BrepModel.from_shape(plate.part, feature="plate")
    for z in (0, 1, 3):
        sec = planar_section(model, f"plane:z={z}")
        assert sec.area_mm2 == pytest.approx(200, rel=1e-4) and len(sec.loops) == 1, z


def test_a_crumb_of_an_edge_tells_of_no_loss(monkeypatch: pytest.MonkeyPatch) -> None:
    """The corner of a plate 20 x 10 is cut off by 0.0003 mm. Every side of its section has material on one side alone, so it would tell
    of a lost piece if no face had it. An edge of 0.0004 mm does not: the kernel may leave one beside a corner."""
    from build123d import BuildLine, BuildPart, BuildSketch, Polyline, extrude, make_face

    from cad_for_ai.kernel import sections
    from cad_for_ai.kernel.brep import BrepModel

    with BuildPart() as plate:
        with BuildSketch():
            with BuildLine():
                Polyline((0, 0), (20, 0), (20, 9.9997), (19.9997, 10), (0, 10), close=True)
            make_face()
        extrude(amount=3)
    model = BrepModel.from_shape(plate.part, feature="plate")
    material, edges, pln = _surroundings(model, "plane:z=1", monkeypatch)
    lengths = [sections._rim([edge]) for edge in edges]
    assert sorted(round(length, 4) for length in lengths) == [0.0004, 9.9997, 10, 19.9997, 20]
    for edge, length in zip(edges, lengths):
        assert sections._ends_material(edge, [], material, pln, 1e-5) == (length > 1)


def _with_a_coarse_edge(shape: Any, highest: bool = False) -> Any:
    """A model of the shape whose lowest or highest edge misses its walls by 0.0044 mm, as one edge does in many files of other CAD systems."""
    from OCP.ShapeFix import ShapeFix_ShapeTolerance

    from cad_for_ai.kernel.brep import BrepModel

    model = BrepModel.from_shape(shape, feature="part")
    heights = [model.edge_props(k).midpoint_mm[2] for k in range(len(model.edges()))]
    ShapeFix_ShapeTolerance().LimitTolerance(model.edges()[heights.index((max if highest else min)(heights))], 0.0044)
    return model


@pytest.mark.parametrize(
    ("highest", "beside"), [(False, 0.0002), (False, 0.0013), (False, 0.0035), (False, 0.0095), (True, 0.0095)]
)
@pytest.mark.parametrize("bevelled", [False, True], ids=["rounded", "bevelled"])
def test_a_little_below_the_rim_of_a_part_with_a_coarse_edge(bevelled: bool, highest: bool, beside: float) -> None:
    """A plate 10 x 8 x 4 whose upper edges are rounded or bevelled with 1 mm, cut a little below its top, where it is wider by up to
    0.14 mm all round. The edges of the top are as close to the plane as the part is coarse, but they do not lie in it: the
    section was that of the top itself, 8 % too small."""
    from build123d import Axis, Box, chamfer, fillet

    plate = Box(10, 8, 4)
    rim = plate.faces().sort_by(Axis.Z)[-1].edges()
    model = _with_a_coarse_edge(chamfer(rim, 1) if bevelled else fillet(rim, 1), highest)
    narrower = 1 - beside if bevelled else 1 - math.sqrt(2 * beside - beside**2)
    sec = planar_section(model, f"plane:z={2 - beside}")
    assert sec.area_mm2 == pytest.approx((10 - 2 * narrower) * (8 - 2 * narrower), rel=1e-9) and len(sec.loops) == 1


def test_a_coarse_cut_takes_no_step_for_a_face(monkeypatch: pytest.MonkeyPatch) -> None:
    """Where the kernel finds a section only when it takes the part for coarse by 0.011 mm, a face that lies 0.008 mm below the plane
    would count: the whole plate instead of its boss. That is an error. The same way is right for the plane of the face."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel import sections

    common = sections._common

    def only_coarse(*args: Any) -> Any:
        if args[3] < 0.01:
            raise sections._section_failed("the kernel gave up")
        return common(*args)

    model = _with_a_coarse_edge(_boss())
    monkeypatch.setattr(sections, "_common", only_coarse)
    assert _numbers(planar_section(model, "plane:z=4")) == pytest.approx((2400, 200, 1, 0), rel=1e-6)
    with pytest.raises(CadError, match="the planar section failed"):
        planar_section(model, "plane:z=4.008")


@pytest.mark.parametrize(
    ("w", "d", "h", "r", "turn"),
    [(6, 5, 3, 0.5, (237, 313, 191)), (40, 30, 10, 1, (280, 171, 67)), (20, 12, 6, 2, (196, 298, 93))],
)
def test_a_round_and_a_bevel_that_meet_in_a_tip(
    w: float, d: float, h: float, r: float, turn: tuple[int, int, int], tmp_path: Any
) -> None:
    """A block with a round on one upright edge and a bevel as wide round the top there, askew, from a STEP file with four decimals.
    The cone between them ends in a tip on the top, and the file makes a crumb of it: edges of some thousandths of a
    millimetre that run down from the top. They do not lie in it, although the part is as coarse as they are long."""
    from build123d import Align, Axis, Box, GeomType, chamfer, fillet

    block = Box(w, d, h, align=(Align.CENTER, Align.CENTER, Align.MIN))
    block = fillet(block.edges().filter_by(Axis.Z).sort_by(lambda e: e.center().X + e.center().Y)[-1], r)
    back = [e for e in block.edges() if e.geom_type == GeomType.LINE and e.center().Y > d / 2 - 1e-6]
    block = chamfer([e for e in back if abs(e.center().Z - h) < 1e-6], r)
    model, axes, shift = _from_step(block, turn, 4, tmp_path)
    sec = planar_section(model, _plane(model, "z", h, axes, shift))
    assert sec.area_mm2 == pytest.approx((w - r) * (d - r), rel=2e-4) and len(sec.loops) == 1


def test_a_face_close_beside_the_plane_may_stay_out(monkeypatch: pytest.MonkeyPatch) -> None:
    """A plane 0.0006 mm above the plate, in a part with a tolerance of 0.0003 mm: the plate is looked for in every way, but
    when none takes it in, it does not lie in the plane, and its rim is no outline that is missing."""
    from OCP.ShapeFix import ShapeFix_ShapeTolerance

    from cad_for_ai.kernel import sections
    from cad_for_ai.kernel.brep import BrepModel

    shape = _boss().wrapped
    ShapeFix_ShapeTolerance().SetTolerance(shape, 3e-4)
    model = BrepModel.from_shape(shape, feature="part")
    monkeypatch.setattr(sections, "_COARSE_MM", (1.2345678e-9, 1.2345678e-9, 1.0987654e-2))  # finds the face in no way
    sec = planar_section(model, "plane:z=4.0006")
    assert sec.area_mm2 == pytest.approx(100 * PI, rel=1e-6) and len(sec.loops) == 1


def test_half_a_face_is_an_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    """The end of the large tube in the file crosses the plane. When it cannot be found as a whole, it does not count as a face
    beside the plane that may be left out."""
    from build123d import Align, Cylinder

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel import sections

    low = (Align.CENTER, Align.CENTER, Align.MIN)
    tube = Cylinder(60, 30, align=low) - Cylinder(20, 90, align=low)
    model, axes, shift = _from_step(tube, (230, 301, 264), 5, tmp_path)
    monkeypatch.setattr(sections, "_COARSE_MM", (1.0987654e-4, 1.0987654e-4, 1.0987654e-2))
    with pytest.raises(CadError, match="lost a piece"):
        planar_section(model, _plane(model, "z", 0, axes, shift))


def test_the_end_of_a_prism_in_a_cylinder_from_a_step_file(tmp_path: Any) -> None:
    """A cylinder r 10.5 and a hexagon prism r 7 that leaves its side. In the plane of the prism's lower end the kernel found that
    end alone, 33 mm2 without the 346 mm2 of the cylinder, in every way but with the part tilted by a ten-millionth; with a
    tilt ten times as large it is lost again."""
    from build123d import Align, Cylinder, Pos, RegularPolygon, extrude

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.model import Selection
    from cad_for_ai.kernel.sections import face_frame

    low = (Align.CENTER, Align.CENTER, Align.MIN)
    part = Pos(-3.5, 1.5, -3.75) * Cylinder(10.5, 6.5, align=low)
    part += Pos(-7, -5, -0.75) * extrude(RegularPolygon(7, 6), 5.5)
    turn = (340.09227184472843, 317.4480480608161, 133.54584199515295)
    model, _, _ = _from_step(part, turn, 5, tmp_path)
    (end,) = [f for f in map(model.face_props, range(len(model.faces()))) if abs(f.area_mm2 - 33.325) < 0.01]
    origin, x_dir, normal = face_frame(end.centroid_mm, end.normal)
    frame = {"origin_mm": origin, "x_dir": x_dir, "normal": normal}
    mesh = BrepModel.from_shape(part, feature="part").tessellate(0.005, 2.0)
    want = planar_section(mesh, "plane:z=-0.75").area_mm2
    assert want == pytest.approx(PI * 10.5**2 + 33.325, rel=1e-3)
    sec = planar_section(model, Selection(model, "plane", (), (), geometry=frame))
    assert sec.area_mm2 == pytest.approx(want, rel=1e-3) and len(sec.loops) == 1


GROOVE_CUTS = [("x", -1.4), ("x", -1.6), ("y", 9.35), ("y", 9.15), ("y", 5.65), ("y", 10.5)]


@functools.cache
def _grooved() -> tuple[Any, list[tuple[float, float, int, int]]]:
    """A disc r 9.5 with a bore and a round groove inside, and the numbers of its cuts from its mesh."""
    from build123d import Cylinder, Pos, Torus

    from cad_for_ai.kernel.brep import BrepModel

    disc = Pos(1.5, 8, -2) * Cylinder(9.5, 11) - Pos(-5, 7.5, -1) * Cylinder(3, 11) - Pos(-3.5, 7, -1.5) * Torus(4, 1)
    mesh = BrepModel.from_shape(disc, feature="disc").tessellate(0.01, 4.0)
    return disc, [_numbers(planar_section(mesh, _plane(mesh, axis, at))) for axis, at in GROOVE_CUTS]


@pytest.mark.parametrize(
    ("digits", "turn"), [(7, (48, 305, 274)), (6, (48, 305, 274)), (6, (178, 162, 161)), (4, (178, 162, 161))]
)
def test_a_cut_that_dips_into_a_round_groove(digits: int, turn: tuple[int, int, int], tmp_path: Any) -> None:
    """The disc askew, from a STEP file with few decimals. A cut through the wall of the groove leaves a hole of 3 to 12 mm2
    that crosses no edge of the part: the kernel filled it, or half of it where the plane touches the bore too (y = 10.5)."""
    disc, drawn = _grooved()
    model, axes, shift = _from_step(disc, turn, digits, tmp_path)
    for (axis, at), want in zip(GROOVE_CUTS, drawn):
        got = _numbers(planar_section(model, _plane(model, axis, at, axes, shift)))
        assert got[:2] == pytest.approx(want[:2], abs=0.5) and got[2:] == want[2:], (axis, at)


@pytest.mark.parametrize(
    ("digits", "turn"),
    [
        (7, (271, 260, 91)),
        (6, (30, 101, 46)),
        (5, (68, 291, 32)),
        (5, (247, 204, 275)),
        (4, (230, 6, 39)),
    ],
)
def test_a_plate_with_bores_from_a_step_file(digits: int, turn: tuple[int, int, int], tmp_path: Any) -> None:
    """A plate 40 x 28 x 6 with two bores, r 2.25 and 4, a blind hole r 3 from its middle up and a boss r 4, askew, from a STEP
    file with few decimals. In the plane of the top the kernel left out the foot of the boss, or the plate; in the plane of the
    floor of the blind hole that floor, or a half of it, because it lies a little askew."""
    from build123d import Align, Box, Cylinder, Pos

    base = (Align.CENTER, Align.CENTER, Align.MIN)
    plate = Box(40, 28, 6, align=base)
    plate -= [Pos(-10, 5, 0) * Cylinder(2.25, 6, align=base), Pos(8, -4, 0) * Cylinder(4, 6, align=base)]
    plate = plate - Pos(12, 9, 3) * Cylinder(3, 3, align=base) + Pos(-8, -8, 6) * Cylinder(4, 5, align=base)
    model, axes, shift = _from_step(plate, turn, digits, tmp_path)
    bored = 40 * 28 - PI * (2.25**2 + 4**2)
    for at, area, holes in ((0.0, bored, 2), (3.0, bored, 2), (4.5, bored - 9 * PI, 3), (6.0, bored - 9 * PI, 3)):
        sec = planar_section(model, _plane(model, "z", at, axes, shift))
        assert sec.area_mm2 == pytest.approx(area, rel=max(2e-4, 10.0**-digits)), at
        assert len(sec.faces) == 1 and len(sec.loops) == 1 + holes, at


def _from_file(part: Any, turn: tuple[int, int, int], fmt: str) -> tuple[Any, np.ndarray, np.ndarray]:
    """The part in a skew position, written to a file with all digits and read again; the turn and the shift."""
    from cad_for_ai.testing import call

    placed, axes, shift = _placed(part, turn)
    call("io.write", model=placed, path=f"out/part.{fmt}", sidecar=False)
    return call("io.read", path=f"out/part.{fmt}", as_kind="brep").models["out"], axes, shift


def _round_rim(part: str) -> tuple[Any, float, tuple[float, float, int, int]]:
    """A plate 40 x 30 with a bore r 2.5, one with a boss r 5, and a ring r 12 with a bore r 5, each with a round r 0.5 that begins
    or ends in its upper face; the height of that face, and the numbers of the section there."""
    from build123d import Align, Box, Cylinder, GeomType, Pos, fillet

    low = (Align.CENTER, Align.CENTER, Align.MIN)
    if part == "bore":
        solid, z, rims = Box(40, 30, 10, align=low) - Pos(3, -2, 0) * Cylinder(2.5, 30), 10, [2.5]
        want = (1200 - 9 * PI, 140 + 6 * PI, 1, 1)
    elif part == "boss":
        solid, z, rims = Box(40, 30, 8, align=low) + Pos(3, -2, 8) * Cylinder(5, 9, align=low), 8, [5]
        want = (1200, 140, 1, 0)
    else:
        solid, z, rims = Cylinder(12, 6, align=low) - Cylinder(5, 30), 6, [5, 12]
        want = (PI * (11.5**2 - 5.5**2), 34 * PI, 1, 1)
    for r in rims:
        circles = [e for e in solid.edges() if e.geom_type == GeomType.CIRCLE and abs(e.center().Z - z) < 1e-6]
        solid = fillet([e for e in circles if abs(e.radius - r) < 1e-6], 0.5)
    return solid, z, want


@pytest.mark.parametrize(
    ("part", "fmt", "turn"),
    [
        ("bore", "step", (0, 20, 0)),
        ("bore", "step", (40, 0, 0)),
        ("boss", "step", (0, 10, 0)),
        ("boss", "step", (110, 13, 167)),
        ("ring", "step", (0, 30, 0)),
        ("bore", "iges", (141, 57, 23)),
        ("boss", "iges", (10, 0, 0)),
        ("ring", "iges", (20, 35, 10)),
    ],
)
def test_a_round_at_the_face_in_a_file_with_all_digits(part: str, fmt: str, turn: tuple[int, int, int]) -> None:
    """Files with all digits do not hold everything that the kernel knows of a part either. Turned, in the plane of the face where
    a round begins, the kernel filled the bore, or left out the disc under the boss, without a word."""
    solid, z, want = _round_rim(part)
    model, axes, shift = _from_file(solid, turn, fmt)
    sec = planar_section(model, _plane(model, "z", z, axes, shift))
    assert _numbers(sec)[:2] == pytest.approx(want[:2], rel=1e-6) and _numbers(sec)[2:] == want[2:]
    assert sec.area_mm2 == pytest.approx(want[0], rel=1e-6) and len(sec.faces) == 1


@pytest.mark.parametrize(
    ("size", "turn"),
    [
        ((45, 42, 9, 5, 0.5), (139, 51, 186)),
        ((34, 30, 9, 9, 0.5), (137, 112, 180)),
        ((40, 41, 6, 6, 1.5), (185, 85, 254)),
    ],
)
def test_the_round_foot_of_a_boss_in_a_file_with_six_decimals(
    size: tuple[float, float, float, float, float], turn: tuple[int, int, int], tmp_path: Any
) -> None:
    """A plate with a boss whose foot is rounded, askew, cut in the plane of its upper face. That lies a hair off the face, and cuts
    the round just before it runs out. The kernel returned the plate and the thin ring between the two circles, but not the disc
    inside: a hole under the boss, and up to 28 % of the area missing."""
    from build123d import Align, Box, Cylinder, GeomType, Pos, fillet

    w, d, h, r, round_ = size
    low = (Align.CENTER, Align.CENTER, Align.MIN)
    part = Box(w, d, h, align=low) + Pos(2, 1, h) * Cylinder(r, 9, align=low)
    foot = [e for e in part.edges() if e.geom_type == GeomType.CIRCLE and abs(e.center().Z - h) < 1e-6]
    model, axes, shift = _from_step(fillet(foot, round_), turn, 6, tmp_path)
    faces = [f for f in map(model.face_props, range(len(model.faces()))) if f.type == "plane"]
    (top,) = [f for f in faces if abs((np.array(f.centroid_mm) - shift) @ axes[:, 2] - h) < 1e-3]
    sec = planar_section(model, f"plane({top.name})")
    assert _numbers(sec) == (pytest.approx(w * d, rel=1e-5), pytest.approx(2 * (w + d), rel=1e-5), 1, 0)


@pytest.mark.parametrize(
    ("ring", "size", "digits", "turn"),
    [
        (True, (19, 8, 12, 1.5), 5, (309, 5, 178)),
        (True, (14, 7, 8, 1), 5, (314, 224, 244)),
        (True, (16, 8, 5, 1), 4, (316, 40, 199)),
        (False, (52, 7, 13, 1), 5, (357, 43, 299)),
    ],
)
def test_a_hole_with_a_round_rim_in_a_file_with_few_decimals(
    ring: bool, size: tuple[float, float, float, float], digits: int, turn: tuple[int, int, int], tmp_path: Any
) -> None:
    """A ring with rounded edges, and a plate 40 mm deep with a blind hole whose rim is rounded, askew, in the plane of the upper
    face. The kernel returned the inside of the hole as a piece of the section, and its own point inside that piece lay so close
    to the rim that there was still material below: the hole was filled."""
    from build123d import Align, Box, Cylinder, GeomType, Pos, fillet

    w, r, h, round_ = size
    low = (Align.CENTER, Align.CENTER, Align.MIN)
    if ring:
        part, area = Cylinder(w, h, align=low) - Cylinder(r, 99), PI * ((w - round_) ** 2 - (r + round_) ** 2)
    else:
        part = Box(w, 40, h, align=low) - Pos(2, 1, h - 2.5) * Cylinder(r, 60, align=low)
        area = 40 * w - PI * (r + round_) ** 2
    for radius in (r, w):
        rims = [e for e in part.edges() if e.geom_type == GeomType.CIRCLE and abs(e.radius - radius) < 1e-6]
        part = fillet(rim, round_) if (rim := [e for e in rims if abs(e.center().Z - h) < 1e-6]) else part
    model, axes, shift = _from_step(part, turn, digits, tmp_path)
    faces = [f for f in map(model.face_props, range(len(model.faces()))) if f.type == "plane"]
    (top,) = [f for f in faces if abs((np.array(f.centroid_mm) - shift) @ axes[:, 2] - h) < 1e-2]
    sec = planar_section(model, f"plane({top.name})")
    assert sec.area_mm2 == pytest.approx(area, rel=5e-3) and _numbers(sec)[2:] == (1, 1)


def _circles(shape: Any, r: float, z: float) -> list[Any]:
    from build123d import GeomType

    circles = [e for e in shape.edges() if e.geom_type == GeomType.CIRCLE and abs(e.radius - r) < 1e-6]
    return [e for e in circles if abs(e.center().Z - z) < 1e-6]


@pytest.mark.parametrize(
    ("size", "below", "turn"),
    [
        ((11, 12, 4, 1.5, 1.5), 0.002, (71, 33, 20)),
        ((22, 10, 12, 3, 1), 0.002, (137, 333, 287)),
        ((15, 13, 10, 2, 1.5), 0.003, (196, 295, 4)),
        ((11, 13, 9, 2, 1.5), 0.004, (254, 190, 313)),
        ((13, 18, 12, 2.5, 1), 0.0015, (189, 145, 80)),
        ((19, 13, 12, 2.5, 1), 0.0015, (292, 32, 171)),
    ],
)
def test_a_countersunk_plate_a_little_below_its_top(
    size: tuple[float, float, float, float, float], below: float, turn: tuple[int, int, int], tmp_path: Any
) -> None:
    """A plate with a countersunk hole from a STEP file with three decimals, askew, cut a few thousandths below its top. The section
    was empty, or the hole was filled: the kernel had made one corner of its whole rim. In the last one the plane ends in the
    midst of the top, which the rounding tilts, and that edge of the section beside the rim is no sign that all is well."""
    from build123d import Align, Box, Cone, Cylinder, Pos

    w, d, h, r, sink = size
    low = (Align.CENTER, Align.CENTER, Align.MIN)
    part = Box(w, d, h, align=low) - Cylinder(r, 99) - Pos(0, 0, h - sink) * Cone(r, r + sink, sink, align=low)
    model, axes, shift = _from_step(part, turn, 3, tmp_path)
    sec = planar_section(model, _plane(model, "z", h - below, axes, shift))
    assert sec.area_mm2 == pytest.approx(w * d - PI * (r + sink - below) ** 2, rel=1e-3) and len(sec.loops) == 2


def test_a_ring_with_a_round_rim_a_little_below_its_top(tmp_path: Any) -> None:
    """A ring with rounded edges from a STEP file with four decimals, askew, cut 0.0015 mm below its top: its hole was filled. The
    round falls away from the plane so slowly that 0.01 mm beside the rim of the face it had not left it yet."""
    from build123d import Align, Cylinder, fillet

    part = Cylinder(14, 10, align=(Align.CENTER, Align.CENTER, Align.MIN)) - Cylinder(7, 99)
    part = fillet(_circles(part, 7, 10), 1)
    part = fillet(_circles(part, 14, 10), 1)
    model, axes, shift = _from_step(part, (51, 5, 30), 4, tmp_path)
    sec = planar_section(model, _plane(model, "z", 9.9985, axes, shift))
    assert PI * (13**2 - 8**2) * 0.999 < sec.area_mm2 < PI * (13.06**2 - 7.94**2) and len(sec.loops) == 2


@pytest.mark.parametrize(
    ("size", "above", "turn"),
    [((27, 24, 4, 2, 2), 0.008, (190, 313, 251)), ((28, 24, 5, 3, 0.5), 0.006, (260, 169, 29))],
)
def test_a_boss_with_a_round_foot_a_little_above_its_plate(
    size: tuple[float, float, float, float, float], above: float, turn: tuple[int, int, int], tmp_path: Any
) -> None:
    """A plate with a boss whose foot is rounded, from a STEP file with four decimals, askew, cut a few thousandths above the plate.
    The kernel lost the boss, and the section was empty: beside its foot there is material on both sides, so nobody asked."""
    from build123d import Align, Box, Cylinder, Pos, fillet

    w, d, h, r, round_ = size
    low = (Align.CENTER, Align.CENTER, Align.MIN)
    part = Box(w, d, h, align=low) + Pos(2, 1, h) * Cylinder(r, 8, align=low)
    model, axes, shift = _from_step(fillet(_circles(part, r, h), round_), turn, 4, tmp_path)
    sec = planar_section(model, _plane(model, "z", h + above, axes, shift))
    foot = r + round_ - math.sqrt(round_**2 - (round_ - above) ** 2)
    assert _numbers(sec) == (pytest.approx(PI * foot**2, rel=2e-3), pytest.approx(2 * PI * foot, rel=1e-3), 1, 0)


def test_a_plate_in_two_halves_a_little_below_its_top(tmp_path: Any) -> None:
    """A plate 24 x 20 with a channel 4 mm wide, 2 deep, from a STEP file with three decimals, askew, cut 0.008 mm below its top. One
    half of it was missing: the alarm asked for material 0.1 mm above the plane too, where there is none."""
    from build123d import Align, Box, Pos

    low = (Align.CENTER, Align.CENTER, Align.MIN)
    part = Box(24, 20, 12, align=low) - Pos(4, 0, 10) * Box(4, 99, 9, align=low)
    model, axes, shift = _from_step(part, (209, 203, 338), 3, tmp_path)
    sec = planar_section(model, _plane(model, "z", 11.992, axes, shift))
    assert _numbers(sec) == (pytest.approx(400, rel=1e-3), pytest.approx(120, rel=1e-3), 2, 0)


@pytest.mark.parametrize(
    ("size", "below", "turn"),
    [((34, 19, 5, 4, -2, 1), 0.015, (272, 218, 160)), ((40, 18, 4, 3, 2, 0.5), 0.02, (182, 114, 272))],
)
def test_a_plate_from_a_coarse_file_two_hundredths_below_its_top(
    size: tuple[float, float, float, float, float, float], below: float, turn: tuple[int, int, int], tmp_path: Any
) -> None:
    """The same with a bore in one half, cut 0.015 to 0.02 mm below the top. The edges there were too far off to count as lying in
    the plane, and too close for the rounding of the file to count as clear of it: one half was missing."""
    from build123d import Align, Box, Cylinder, Pos

    w, d, h, wide, x, r = size
    low = (Align.CENTER, Align.CENTER, Align.MIN)
    part = (
        Box(w, d, h, align=low)
        - Pos(x, 0, h - 2) * Box(wide, 99, 9, align=low)
        - Pos(w / 2 - 3, 0, 0) * Cylinder(r, 99)
    )
    model, axes, shift = _from_step(part, turn, 3, tmp_path)
    sec = planar_section(model, _plane(model, "z", h - below, axes, shift))
    assert sec.area_mm2 == pytest.approx(d * (w - wide) - PI * r**2, rel=1e-3) and len(sec.loops) == 3


@pytest.mark.parametrize(
    ("size", "digits", "above", "turn"),
    [
        ((14, 7, 2, 0.2, 2), 4, 0.0002, (33, 310, 6)),
        ((6, 8, 3, 0.25, 2), 4, 0.0001, (198, 218, 202)),
        ((7, 6, 3, 0.1, 1), 5, 0.00001, (230, 241, 333)),
    ],
)
def test_a_fine_ring_groove_in_a_file_with_few_decimals(
    size: tuple[float, float, float, float, float], digits: int, above: float, turn: tuple[int, int, int], tmp_path: Any
) -> None:
    """A disc with a ring groove 0.2 mm wide, askew, in a plane that misses its upper face by a unit of the last decimal: the groove
    was filled. Places 0.3 mm beside its rims lie beyond it, so nearer ones ask as well."""
    from build123d import Align, Cylinder, Pos

    a, h, r, wide, deep = size
    low = (Align.CENTER, Align.CENTER, Align.MIN)
    groove = Cylinder(r + wide, 99, align=low) - Cylinder(r, 99, align=low)
    model, axes, shift = _from_step(Cylinder(a, h, align=low) - Pos(0, 0, h - deep) * groove, turn, digits, tmp_path)
    sec = planar_section(model, _plane(model, "z", h + above, axes, shift))
    assert sec.area_mm2 == pytest.approx(PI * (a**2 - (r + wide) ** 2 + r**2), rel=1e-4) and len(sec.loops) == 3


@pytest.mark.parametrize(
    ("size", "turn"), [((7, 10, 5, 0.1, 1), (161, 215, 270)), ((11, 8, 5, 0.2, 0.2), (341, 30, 85))]
)
def test_pieces_that_cover_each_other_count_once(
    size: tuple[float, float, float, float, float], turn: tuple[int, int, int], tmp_path: Any
) -> None:
    """A disc with a ring groove whose rims are rounded, from a STEP file with four decimals, askew, in the plane of its top. The
    kernel returned two pieces that lie on each other, and the section was larger than the disc: 205 instead of 87 mm2."""
    from build123d import Align, Cylinder, Pos, fillet

    a, h, r, wide, round_ = size
    low = (Align.CENTER, Align.CENTER, Align.MIN)
    part = Cylinder(a, h, align=low) - Pos(0, 0, h - 2) * (
        Cylinder(r + wide, 99, align=low) - Cylinder(r, 99, align=low)
    )
    part = fillet(_circles(part, r, h) + _circles(part, r + wide, h), round_)
    model, axes, shift = _from_step(part, turn, 4, tmp_path)
    sec = planar_section(model, _plane(model, "z", h, axes, shift))
    assert (
        sec.area_mm2 == pytest.approx(PI * (a**2 - (r + wide + round_) ** 2 + (r - round_) ** 2), rel=5e-3)
        and len(sec.loops) == 3
    )


@pytest.mark.parametrize(("r", "gap", "turn"), [(5, 0.004, 0), (5, 0.001, 33), (7.5, 0.0025, 12.3), (30, 0.001, 77.7)])
def test_a_shaft_in_its_hub_with_a_fine_gap(r: float, gap: float, turn: float) -> None:
    """A shaft in a hub whose bore is wider by a few thousandths. Their circles do not touch, but the chords that stand for them in
    the loops cross. That is no piece which covers another: the outline keeps its true arcs."""
    from build123d import Align, Compound, Cylinder, Pos, Rot

    from cad_for_ai.kernel.brep import BrepModel

    low = (Align.CENTER, Align.CENTER, Align.MIN)
    hub = Cylinder(r + 6, 10, align=low) - Cylinder(r + gap, 10, align=low)
    shaft = Pos(0, 0, -3) * Rot(0, 0, turn) * Cylinder(r, 16, align=low)
    model = BrepModel.from_shape(Compound([hub.solid(), shaft.solid()]), feature="part")
    sec = planar_section(model, "plane:z=5")
    assert sec.area_mm2 == pytest.approx(PI * ((r + 6) ** 2 - (r + gap) ** 2 + r**2), rel=1e-9)
    assert len(sec.faces) == 2 and len(sec.loops) == 3 and {arc["loop"] for arc in sec.arcs} == {0, 1, 2}


def test_bevelled_cells_are_not_asked_one_by_one(monkeypatch: pytest.MonkeyPatch) -> None:
    """A plate with 4 x 4 hexagonal holes whose rims are bevelled, one edge coarse, cut 0.002 mm below its top. The outline passes on
    the bevels, a little beside every edge of the top, and that settles them: the inside test of the kernel, which takes some
    milliseconds, is not needed. With 14 x 14 holes it made one and a half minutes out of five seconds."""
    from build123d import Align, Box, Pos, RegularPolygon, extrude, loft

    from cad_for_ai.kernel import sections

    plate = Box(20, 20, 3, align=(Align.CENTER, Align.CENTER, Align.MIN))
    bevel = loft([RegularPolygon(1.3, 6).face(), Pos(0, 0, 0.4) * RegularPolygon(1.7, 6).face()], ruled=True)
    for x, y in itertools.product((-6.75, -2.25, 2.25, 6.75), repeat=2):
        plate = plate - Pos(x, y, 0) * extrude(RegularPolygon(1.3, 6), 9) - Pos(x, y, 2.6) * bevel
    model, asked, filled = _with_a_coarse_edge(plate.solid()), [], sections._Material.filled
    monkeypatch.setattr(sections._Material, "filled", lambda *args: asked.append(args) or filled(*args))
    sec = planar_section(model, "plane:z=2.998")
    cell = 1.5 * math.sqrt(3) * 1.698**2
    assert sec.area_mm2 == pytest.approx(400 - 16 * cell, rel=1e-9) and len(sec.loops) == 17
    assert len(asked) < 16


def test_an_inside_test_that_is_wrong_all_along_an_edge(monkeypatch: pytest.MonkeyPatch) -> None:
    """A coarse plate whose top has a disc of its own, as after a union that nobody cleaned, cut 0.004 mm below the top. In one real
    file the kernel denied the material at every place close to such an edge. The walls that meet there know better."""
    from build123d import Align, Box, Cylinder, Solid
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    from cad_for_ai.kernel import sections

    top = (Align.CENTER, Align.CENTER, Align.MAX)
    plug = Cylinder(5, 2, align=top)
    union = BRepAlgoAPI_Fuse((Box(30, 20, 4, align=top) - plug).solid().wrapped, plug.solid().wrapped).Shape()
    model = _with_a_coarse_edge(Solid(TopoDS.Solid(TopExp_Explorer(union, TopAbs_SOLID).Current())))
    filled, near = sections._Material.filled, []
    common, cuts = sections._common, []

    def wrong_near_the_disc(material: Any, at: Any, *heights: float) -> bool:
        close = abs(math.hypot(at.X(), at.Y()) - 5) < 0.2
        near.append(close)
        return not close and filled(material, at, *heights)

    monkeypatch.setattr(sections._Material, "filled", wrong_near_the_disc)
    monkeypatch.setattr(sections, "_common", lambda *args: cuts.append(args) or common(*args))
    assert _numbers(planar_section(model, "plane:z=-0.004")) == pytest.approx((600, 100, 1, 0), rel=1e-6)
    assert near and len(cuts) == 1  # the edge of the disc was asked, and the first cut was good enough


def test_the_outline_of_a_neighbour_settles_no_edge(monkeypatch: pytest.MonkeyPatch) -> None:
    """A comb with teeth 0.2 mm wide, 0.1 mm apart, cut 0.002 mm below its top. The front of all teeth is one wall, and the outline
    of the next tooth passes 0.2 mm beside the middle of an edge. It must not count for the tooth itself."""
    from build123d import Align, Box, Pos
    from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as IndexedMap
    from OCP.TopAbs import TopAbs_EDGE

    from cad_for_ai.kernel import sections
    from cad_for_ai.kernel.brep import _vec

    top = (Align.CENTER, Align.CENTER, Align.MAX)
    comb = Box(8, 6, 4, align=top)
    for x in (-0.15, 0.15, 0.45):
        comb = comb - Pos(x, 0, 1) * Box(0.1, 4, 2, align=top) - Pos(x, -3, 1) * Box(0.1, 4, 2, align=top)
    material, edges, pln = _surroundings(_with_a_coarse_edge(comb.solid()), "plane:z=-0.002", monkeypatch)
    middles = [_vec(sections._beside(edge, pln, 0.3)[0]) for edge in edges]
    seen = 0
    for wall, _ in material.walls:
        for edge in sections._explore(wall, TopAbs_EDGE):
            middle = sections._beside(edge, pln, 0.3)[0]
            if abs(middle.Y() + 3) > 1e-6 or abs(middle.Z()) > 1e-6 or sections._rim([edge]) > 0.21:
                continue
            seen += 1
            for lost in (False, True):
                outline = IndexedMap()
                for line, at in zip(edges, middles):
                    if not lost or np.linalg.norm(at - _vec(middle)) > 0.01:
                        outline.Add(line)
                material.chords.clear()
                assert material.passed(edge, middle, outline) != lost
    assert seen == 4  # two teeth, each edge once in the front and once in the top


def test_one_wrong_answer_of_the_inside_test_is_no_loss(monkeypatch: pytest.MonkeyPatch) -> None:
    """A coarse plate with a boss, cut 0.008 mm above the plate, where places beside the rim of the plate are asked for material. The
    kernel is now and then wrong about one that lies in line with a coarse corner: its neighbour has to say the same."""
    from cad_for_ai.kernel import sections

    model, places, filled = _with_a_coarse_edge(_boss()), [], sections._Material.filled

    def wrong_once(material: Any, at: Any, *heights: float) -> bool:
        places.append((at.X(), at.Y()))
        return places[-1] == places[0] or filled(material, at, *heights)

    monkeypatch.setattr(sections._Material, "filled", wrong_once)
    assert _numbers(planar_section(model, "plane:z=4.008")) == pytest.approx((100 * PI, 20 * PI, 1, 0), rel=1e-6)
    assert places.count(places[0]) > 1


def test_a_flat_face_a_little_off_its_own_rim_is_no_loss(tmp_path: Any) -> None:
    """A plate with a boss from a STEP file with three decimals, askew, cut 0.008 mm above the plate. The rounding tilts the top of
    the plate, so that a corner of it reaches the plane: the section is the boss all the same."""
    from build123d import Align, Box, Cylinder, Pos

    low = (Align.CENTER, Align.CENTER, Align.MIN)
    part = Box(26, 18, 5, align=low) + Pos(2, 1, 5) * Cylinder(3, 5, align=low)
    model, axes, shift = _from_step(part, (188, 13, 103), 3, tmp_path)
    sec = planar_section(model, _plane(model, "z", 5.008, axes, shift))
    assert _numbers(sec) == (pytest.approx(9 * PI, rel=3e-3), pytest.approx(6 * PI, rel=3e-3), 1, 0)


@pytest.mark.parametrize(
    ("size", "turn"), [((28, 21, 7, 6), (33, 310, 6)), ((39, 22, 12, 7), (7, 343, 32))], ids=["boss r 6", "boss r 7"]
)
def test_a_plane_that_only_touches_a_round_wall(
    size: tuple[int, int, int, int], turn: tuple[int, int, int], tmp_path: Any
) -> None:
    """A plate with a boss from a STEP file with five decimals, askew, cut across the plate in the plane that touches the boss: the
    section is that of the plate. By the rounding a hair of the round wall may reach beyond the plane, which is no lost piece."""
    from build123d import Align, Box, Cylinder, Pos

    w, d, h, r = size
    low = (Align.CENTER, Align.CENTER, Align.MIN)
    model, axes, shift = _from_step(
        Box(w, d, h, align=low) + Pos(2, 1, h) * Cylinder(r, 8, align=low), turn, 5, tmp_path
    )
    sec = planar_section(model, _plane(model, "x", 2 + r, axes, shift))
    assert sec.area_mm2 == pytest.approx(d * h, rel=1e-3) and len(sec.faces) == 1 and len(sec.loops) == 1


def test_two_cuts_beside_the_plane_make_up_for_each_other(tmp_path: Any) -> None:
    """A plate 60 x 32 with a channel, a boss with a rounded foot and a hole with a rounded rim, from a STEP file with four decimals,
    askew, in the plane of either half of its upper face. The kernel finds all of it only in two cuts, one on either side of
    the plane, and each of them lacks a piece that the other has."""
    from build123d import Align, Box, Cylinder, Pos, fillet

    low = (Align.CENTER, Align.CENTER, Align.MIN)
    part = (
        Box(60, 32, 12, align=low)
        - Pos(0, 0, 10) * Box(3, 99, 9, align=low)
        + Pos(-15, 0, 12) * Cylinder(5, 6, align=low)
    )
    part = fillet(_circles(part, 5, 12), 1.5) - Pos(15, 0, 0) * Cylinder(5, 99)
    part = fillet([e for e in _circles(part, 5, 12) if e.center().X > 0], 1.5)
    model, axes, shift = _from_step(part, (121, 324, 49), 4, tmp_path)
    faces = [f for f in map(model.face_props, range(len(model.faces()))) if f.type == "plane"]
    tops = [f for f in faces if abs((np.array(f.centroid_mm) - shift) @ axes[:, 2] - 12) < 1e-2]
    assert len(tops) == 2
    for top in tops:
        sec = planar_section(model, f"plane({top.name})")
        assert sec.area_mm2 == pytest.approx(57 * 32 - PI * 6.5**2, rel=1e-3) and len(sec.loops) == 3, top.name


def _coarse_as(shape: Any, by: float, edges: list[int] | None = None) -> Any:
    """A model of the shape with all of its edges, or those with these numbers, off their walls by so much."""
    from OCP.ShapeFix import ShapeFix_ShapeTolerance

    from cad_for_ai.kernel.brep import BrepModel

    model = BrepModel.from_shape(shape, feature="part")
    for k in range(len(model.edges())) if edges is None else edges:
        ShapeFix_ShapeTolerance().LimitTolerance(model.edges()[k], by)
    return model


def _pit(w: float, d: float, lean: float, below: float) -> Any:
    """A tool for a pit w x d at z = 0, whose walls lean by so many mm per mm, down to a depth and 1 mm up."""
    from build123d import Pos, Rectangle, loft

    faces = [Pos(0, 0, z) * Rectangle(w + 2 * lean * z, d + 2 * lean * z).face() for z in (-below, 1.0)]
    return loft(faces, ruled=True)


@pytest.mark.parametrize("beside", [0, 0.0005])
def test_a_shallow_groove_in_a_coarse_part(beside: float) -> None:
    """A plate 20 x 18 with a groove 0.3 mm wide and 0.009 deep, whose edges miss their walls by 0.0044 mm. Places 0.3 mm beside one
    edge of the groove lie on the other one, where nobody can say whether an outline holds them: that is no loss."""
    from build123d import Align, Box, Pos

    part = Box(20, 18, 4, align=(Align.CENTER, Align.CENTER, Align.MAX)) - Pos(-4, 0, 0) * _pit(0.3, 99, 0.1, 0.009)
    sec = planar_section(_coarse_as(part.solid(), 0.0044), f"plane:z={-beside}")
    assert _numbers(sec) == (pytest.approx(18 * 19.7, rel=1e-4), pytest.approx(4 * 18 + 2 * 19.7, rel=1e-3), 2, 0)


@pytest.mark.parametrize(
    ("size", "slot", "step", "beside", "coarse", "edge"),
    [
        ((19, 21, 3), (2, 8), (0.05, 0.05, 1), 0.009, 0.0032, (1.025, -0.5, 0)),
        ((16, 16, 6), (2, 3), (0.015, 0.2, 2), 0.008, 0.0044, None),
        ((34, 14, 4), (1, 3), (0.015, 0.1, 2), 0.006, 0.0032, None),
    ],
)
def test_a_slot_whose_wall_has_a_tiny_step(
    size: tuple[int, int, int],
    slot: tuple[int, int],
    step: tuple[float, float, int],
    beside: float,
    coarse: float,
    edge: tuple[float, float, float] | None,
) -> None:
    """A slot in a plate, and a second one across it that is 0.015 to 0.05 mm longer to one side, cut a little below the top. Beside
    an edge that is hardly longer than the part is coarse no place tells of a loss, and one place alone does not either: the
    section was refused."""
    from build123d import Align, Box, Pos

    (w, d, h), (a, b), (more, lean, across) = size, slot, step
    part = Box(w, d, h, align=(Align.CENTER, Align.CENTER, Align.MAX))
    part = part - Pos(0, 0, -2) * Box(a, b, 9, align=(Align.CENTER, Align.CENTER, Align.MIN))
    part = (part - Pos(a / 2 + more - 1, 0, 0) * _pit(2, across, lean, 1.5)).solid()
    model = _coarse_as(part, coarse, None if edge is None else [])
    if edge:
        near = [k for k in range(len(model.edges())) if np.allclose(model.edge_props(k).midpoint_mm, edge, atol=1e-6)]
        assert len(near) == 1
        model = _coarse_as(part, coarse, near)
    sec = planar_section(model, f"plane:z={-beside}")
    out = more - lean * beside  # so far the second slot reaches beyond the first, whose other end it passes by 1.. mm
    left = max(0.0, 2 - a - out - lean * beside)
    wide = across - 2 * lean * beside
    assert sec.area_mm2 == pytest.approx(w * d - a * b - (out + left) * wide, abs=0.03) and len(sec.loops) == 2


def _ring(profile: list[tuple[float, float]]) -> Any:
    """A profile of points (r, z) turned round the z axis."""
    from build123d import Axis, Face, Polyline, Vector, Wire, revolve

    return revolve(Face(Wire(Polyline(*[Vector(r, 0, z) for r, z in profile], close=True).edges())), Axis.Z, 360)


def test_a_groove_deeper_than_the_rounding_of_its_part_stays_open() -> None:
    """A ring r 3 to 6.9 whose face lies 0.0005 mm lower up to r 6 and has a groove 0.008 mm deep from r 6.2 to 6.4, some edges off
    their walls by 0.0032 mm. In the plane of the upper face the groove was filled: its floor is a step, not a face in the plane."""
    profile = [(3, -6), (3, -0.0005), (6, -0.0005), (6, 0), (6.2, 0), (6.2, -0.008), (6.4, -0.008), (6.4, 0), (6.9, 0)]
    sec = planar_section(_coarse_as(_ring([*profile, (6.9, -6)]), 0.0032, [1, 5, 7, 11, 12]), "plane:z=0")
    exact = PI * (6.2**2 - 6**2 + 6.9**2 - 6.4**2)
    level = exact + PI * (6**2 - 3**2)  # a face 0.0005 mm beside the plane may count as one in it
    assert any(sec.area_mm2 == pytest.approx(area, rel=1e-3) for area in (exact, level))


@pytest.mark.parametrize(("side", "sound"), [(0.02, True), (2.0, False)], ids=["sliver", "piece"])
def test_a_piece_that_is_inside_out(side: float, sound: bool) -> None:
    """A piece with less area than none, for its outline runs the wrong way round, is an error. A sliver of 0.0002 mm2 may be as the
    kernel left it: that says nothing about the rest of the section."""
    from build123d import Box
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt
    from OCP.ShapeFix import ShapeFix_ShapeTolerance

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel import sections
    from cad_for_ai.kernel.brep import BrepModel

    good = planar_section(BrepModel.from_shape(Box(10, 8, 4), feature="part"), "plane:z=1")
    corners = [gp_Pnt(20, 20, 1), gp_Pnt(20, 20 + side, 1), gp_Pnt(20 + side, 20, 1)]
    rim = BRepBuilderAPI_MakePolygon(*corners, True).Wire()
    turned = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0, 0, 1), gp_Dir(0, 0, 1)), rim, False).Face()
    ShapeFix_ShapeTolerance().SetTolerance(turned, 1e-4)  # as coarse as the parts in which it happens
    assert sections._area([turned], curved=False) == pytest.approx(-(side**2) / 2)
    if sound:
        assert sections._outlined([*good.faces, turned], good.plane).area_mm2 == pytest.approx(80, abs=1e-3)
    else:
        with pytest.raises(CadError, match="returned a hole for a piece"):
            sections._outlined([*good.faces, turned], good.plane)


def test_a_piece_has_no_negative_area() -> None:
    """A ring like that whose steps are hardly larger than its edges are coarse. The kernel returned a face that has the rim of its
    hole twice, and the section had -12.5 mm2."""
    profile = [(1, -6), (1, -1e-4), (4, -1e-4), (4, 0), (4.1, 0), (4.1, -0.007), (5.1, -0.007), (5.1, 0), (6.1, 0)]
    sec = planar_section(_coarse_as(_ring([*profile, (6.1, -6)]), 0.0032, [3, 8, 9, 10, 13]), "plane:z=0")
    assert sec.area_mm2 == pytest.approx(PI * (4.1**2 - 4**2 + 6.1**2 - 5.1**2), rel=1e-3)


@pytest.mark.parametrize("turn", [(0, 0, 0), (0, 20, 0), (141, 57, 23)])
def test_a_hole_that_just_reaches_the_side(turn: tuple[int, int, int]) -> None:
    """A plate 20.5 x 28 x 8.5 with a blind hole r 6, 3.5 mm deep, whose wall touches the side of the plate, cut through the axis of
    the hole and the line of contact. The wall of the hole and the side of the plate each say that there is material beyond
    them, but nothing is left between them, and no piece is missing."""
    from build123d import Align, Box, Cylinder, Pos

    low = (Align.CENTER, Align.CENTER, Align.MIN)
    plate = Box(20.5, 28, 8.5, align=low) - Pos(1, 8, 5) * Cylinder(6, 9, align=low)
    model, axes, shift = _from_file(plate, turn, "step")
    sec = planar_section(model, _plane(model, "x", 1, axes, shift))
    assert _numbers(sec) == pytest.approx((28 * 8.5 - 12 * 3.5, 73, 1, 0), rel=1e-6)


def test_a_knob_with_a_wavy_grip_and_a_rounded_edge() -> None:
    """A knob d 24 with 12 waves of 0.8 mm in its grip, one closed spline, and a round r 0.5 on its upper edge, cut below the
    round. The curve that the kernel draws lies up to 0.0002 mm beside the wall, as its tolerance says: no loop is missing."""
    from build123d import Axis, Edge, Vector, extrude, fillet, make_face

    from cad_for_ai.kernel.brep import BrepModel

    points = [(12 + 0.8 * math.cos(12 * t), t) for t in np.linspace(0, 2 * PI, 72, endpoint=False).tolist()]
    rim = Edge.make_spline([Vector(r * math.cos(t), r * math.sin(t)) for r, t in points], periodic=True)
    x, y = np.array([tuple(rim.position_at(k / 10000))[:2] for k in range(10000)]).T
    knob = extrude(make_face(rim), 8)
    model = BrepModel.from_shape(fillet(knob.edges().group_by(Axis.Z)[-1], 0.5), feature="knob")
    for z in (2, 4):
        sec = planar_section(model, f"plane:z={z}")
        assert sec.area_mm2 == pytest.approx(abs(float(x @ np.roll(y, -1) - np.roll(x, -1) @ y)) / 2, rel=1e-3)
        assert len(sec.loops) == 1


def test_two_pieces_beside_the_rim_of_the_plate(tmp_path: Any) -> None:
    """A hexagon plate with a boss, bored through and hollowed by a ball, askew, from a STEP file with four decimals, cut at the
    plate's top. The kernel returns the plate and the disc under the boss with an edge on the wall of the boss between them,
    0.0001 mm beside the plate's own rim. The wall says that there is nothing beside it, but there is the plate."""
    from build123d import Align, Cylinder, Pos, RegularPolygon, Sphere, extrude

    low, high = (Align.CENTER, Align.CENTER, Align.MIN), (Align.CENTER, Align.CENTER, Align.MAX)
    part = extrude(RegularPolygon(15.5, 6), 11) + Pos(-2, -1, 10) * Cylinder(4, 7, align=low)
    part -= [Pos(-1.5, -3, 0) * Cylinder(2.5, 118), Pos(-1.5, -3, 17) * Cylinder(5, 5, align=high)]
    part -= Pos(-0.5, -5.5, 17) * Sphere(4.5)
    model, axes, shift = _from_step(part, (323, 316, 148), 4, tmp_path)
    sec = planar_section(model, _plane(model, "z", 11, axes, shift))
    assert _numbers(sec)[0] == pytest.approx(1.5 * math.sqrt(3) * 15.5**2 - 6.25 * PI, rel=2e-4)
    assert _numbers(sec)[1:] == (pytest.approx(6 * 15.5 + 5 * PI, rel=1e-3), 1, 1)


@pytest.mark.parametrize(
    ("digits", "turn"), [(4, (185, 240, 246)), (4, (20, 35, 10)), (3, (0, 0, 37)), (3, (0, 0, 111))]
)
def test_a_hundredth_beside_a_face_of_a_coarse_file(digits: int, turn: tuple[int, int, int], tmp_path: Any) -> None:
    """0.01 mm above the plate there is the boss alone and 0.01 mm below its top the whole plate, also in a part from a STEP file
    with four decimals, or with three when the faces lie level."""
    model, axes, shift = _from_step(_boss(), turn, digits, tmp_path)
    for z, area, length in ((4.01, 100 * PI, 20 * PI), (3.99, 2400, 200)):
        got = _numbers(planar_section(model, _plane(model, "z", z, axes, shift)))
        assert got[:2] == pytest.approx((area, length), rel=1e-3) and got[2:] == (1, 0), z


def test_a_level_with_many_faces_is_asked_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """A plate with 8 x 8 pins, cut in the plane of their ends. Every end has to lie in the section, but each is looked for in the
    outline at its own place, not in all 64, which would take a minute for some hundred pins."""
    from build123d import Align, Box, BuildPart, Cylinder, GridLocations, Locations

    from cad_for_ai.kernel import sections

    low = (Align.CENTER, Align.CENTER, Align.MIN)
    with BuildPart() as part:
        Box(52, 52, 4, align=low)
        with Locations((0, 0, 4)), GridLocations(6, 6, 8, 8):
            Cylinder(1.5, 6, align=low)
    held, asked = sections._held, []
    monkeypatch.setattr(
        sections, "_held", lambda points, loops, *more: asked.append(len(loops)) or held(points, loops, *more)
    )
    sec = planar_section(_coarse(part.part), "plane:z=10")
    assert sec.area_mm2 == pytest.approx(64 * 2.25 * PI, rel=1e-6) and len(sec.loops) == 64
    assert len(asked) == 64 and sum(asked) <= 2 * 64


@pytest.mark.parametrize(
    ("ring", "turn", "digits", "axis", "at"),
    [
        ((17, 83, 107), (1, 144, 167), 6, "x", 0.5),
        ((41, 77, 173), (274, 8, 337), 5, "x", 0.0),
        ((178, 168, 56), (293, 115, 112), 6, "z", 0.0),
    ],
)
def test_a_hollow_ring_in_a_block(
    ring: tuple[int, int, int], turn: tuple[int, int, int], digits: int, axis: str, at: float, tmp_path: Any
) -> None:
    """A block with a hollow ring inside that points anywhere, askew, from a STEP file with few decimals. A cut leaves two holes
    whose outlines may cross no edge of the part, not even a seam: the kernel lost one of them, 6 to 14 % of the area, and no
    edge or corner told of it."""
    from build123d import Box, Rot, Torus

    from cad_for_ai.kernel.brep import BrepModel

    part = Box(40, 30, 20) - Rot(*ring) * Torus(6, 1.5)
    drawn = planar_section(BrepModel.from_shape(part.solids()[0].wrapped, feature="part"), f"plane:{axis}={at}")
    model, axes, shift = _from_step(part, turn, digits, tmp_path)
    sec = planar_section(model, _plane(model, axis, at, axes, shift))
    assert sec.area_mm2 == pytest.approx(drawn.area_mm2, rel=1e-4) and len(sec.loops) == len(drawn.loops) == 3


@pytest.mark.parametrize(
    ("op", "key", "params"),
    [
        ("gen.bracket", "out", {"kind": "corner", "width_mm": 28, "holes": "M4", "seat_d_mm": 8}),
        ("gen.enclosure", "lid", {"inner_mm": [50, 30, 20], "lid": "screw", "lift_mm": 10, "gap_variation_mm": 0.1}),
    ],
)
def test_bores_and_levels_of_a_part_from_a_step_file(op: str, key: str, params: dict[str, Any], tmp_path: Any) -> None:
    """A bracket with two bores and a lid with four, askew, from a STEP file with six decimals: cut in every flat face and just
    below it. There the kernel lost the circle of a bore, all but its corner inside the face, or returned the inside of a bore
    as a piece. The faces of one level lie up to 0.00003 mm apart in the file, and all of them belong to the section."""
    from cad_for_ai.kernel.model import Selection
    from cad_for_ai.kernel.sections import face_frame
    from cad_for_ai.testing import call

    drawn = call(op, **params).models[key]
    model, axes, shift = _from_step(drawn.b3d(), (141, 57, 23), 6, tmp_path)

    def flat_faces(part: Any) -> list[tuple[np.ndarray, np.ndarray]]:
        faces = [f for f in map(part.face_props, range(len(part.faces()))) if f.type == "plane"]
        return [(np.array(f.centroid_mm), np.array(f.normal)) for f in faces]

    def area(part: Any, centre: np.ndarray, normal: np.ndarray) -> float:
        geometry = dict(zip(("origin_mm", "x_dir", "normal"), face_frame(centre, normal)))
        return planar_section(part, Selection(part, "plane", (), (), geometry=geometry)).area_mm2

    own = flat_faces(drawn)
    for centre, normal in flat_faces(model):
        there = [np.linalg.norm(axes @ c + shift - centre) + 100 * np.linalg.norm(axes @ n - normal) for c, n in own]
        c, n = own[int(np.argmin(there))]
        for below in (0.0, 0.05):
            want = pytest.approx(area(drawn, c - below * n, n), rel=5e-4)
            assert area(model, centre - below * normal, normal) == want, (c.tolist(), n.tolist(), below)


def test_through_the_end_of_a_fillet() -> None:
    """A hexagonal bar with a round pocket r 4 from its end, and a fillet r 1 where the wall of the pocket meets its floor. The
    plane passes exactly through the end of the fillet, where the kernel loses the section, and what lies just below and
    just above the plane is the same: it counts once. The rectangle 8.5 x 8.5, less the pocket 6.5 wide, plus the
    corner that the fillet fills (between the wall and the cut through its torus)."""
    from build123d import Cylinder, GeomType, Pos, RegularPolygon, Rot, extrude, fillet

    from cad_for_ai.kernel.brep import BrepModel

    bar = Pos(-7.5, -7, -7.25) * extrude(RegularPolygon(5.5, 6), 8.5)
    bar -= Pos(-6.5, -3, -6.5) * Rot(0, 90, 0) * Cylinder(4, 6.5)
    (rim,) = [e for e in bar.edges().filter_by(GeomType.CIRCLE) if abs(e.center().X + 3.25) < 1e-6]
    y = 1.25 * math.sqrt(3) - 7
    off = y + 3  # from the axis of the pocket
    x = np.linspace(0, 1, 100001)
    wall = math.sqrt(16 - off**2)
    round_ = np.sqrt((3 + np.sqrt(np.maximum(0, 1 - x**2))) ** 2 - off**2)
    corner = float(((wall - round_)[1:] + (wall - round_)[:-1]).sum() / 2 * (x[1] - x[0]))
    sec = planar_section(BrepModel.from_shape(fillet([rim], 1), feature="bar"), f"plane:y={y!r}")
    assert sec.area_mm2 == pytest.approx(8.5 * 8.5 - 6.5 * (wall + 0.75) + corner, rel=1e-6)
    assert _numbers(sec)[2:] == (1, 0) and len(sec.faces) == 1


def test_a_hole_that_the_kernel_fills() -> None:
    """A round bar with a ring through its end and a short fillet on its rim, cut close above the lowest line of the ring,
    exactly at the end of the fillet. Between the ring and the end of the bar there is a hole of 21.9 mm2; the kernel gave the
    face without it and its rim as a line inside. A hair below and above the plane the section is the same, with the hole,
    and so is that of the mesh."""
    from build123d import Cylinder, GeomType, Pos, Rot, Torus, fillet

    from cad_for_ai.kernel.brep import BrepModel

    bar = Pos(-7, 1.5, 2.5) * Rot(0, 90, 0) * Cylinder(10.5, 9.5) + Pos(-5.5, -1.5, -2) * Torus(6, 2.5)
    (rim,) = [e for e in bar.edges().filter_by(GeomType.CIRCLE) if abs(e.center().X + 2.25) < 1e-6 and e.length < 9]
    model = BrepModel.from_shape(fillet([rim], 0.5), feature="bar")
    z = min((rim @ 0).Z, (rim @ 1).Z, key=lambda v: abs(v + 4.4937))
    here, above, below = (planar_section(model, f"plane:z={z + beside!r}") for beside in (0.0, 1e-5, -1e-5))
    assert _numbers(here)[2:] == (1, 1) and min(len(loop) for loop in here.loops) > 10
    assert here.area_mm2 == pytest.approx(above.area_mm2, abs=0.02) == pytest.approx(below.area_mm2, abs=0.02)
    assert here.area_mm2 == pytest.approx(
        planar_section(model.tessellate(0.01, 3.0), f"plane:z={z!r}").area_mm2, abs=0.2
    )


def test_pieces_that_are_counted_twice_are_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Should the kernel leave two pieces side by side that cover each other, their area is not the sum of both."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel import sections
    from cad_for_ai.kernel.brep import BrepModel

    model = BrepModel.from_shape(_overlapping(), feature="set")
    boolean = sections._boolean

    def idle(op: Any, objects: list[Any], tools: list[Any]) -> Any:
        from build123d import Compound, Face

        if type(op).__name__ == "BRepAlgoAPI_Fuse":
            return Compound([Face(f) for f in (*objects, *tools)]).wrapped
        return boolean(op, objects, tools)

    monkeypatch.setattr(sections, "_boolean", idle)
    with pytest.raises(CadError, match="do not join") as err:
        planar_section(model, "plane:z=5")
    assert err.value.code == "E_GEOM_OP_FAILED"


def test_a_piece_that_stays_lost_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the second try loses it too, there is an error with a way on instead of a smaller area or "misses the solid"."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel import sections
    from cad_for_ai.kernel.brep import BrepModel

    monkeypatch.setattr(sections, "_pieces", lambda *_: None)
    for part in (_notched(), _notched_with_legs()):
        with pytest.raises(CadError, match="lost a piece") as err:
            planar_section(BrepModel.from_shape(part, feature="part"), "plane:y=-2")
        assert err.value.code == "E_GEOM_OP_FAILED" and "model.convert" in str(err.value.fix)


def test_a_face_that_stays_out_is_an_error_in_the_plane_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """In a coarse part the faces of one level lie a little apart, so a face just beside the plane is looked for in every way.
    When none takes it in, it is an error if the face lies in the plane; farther off it does not belong to the section."""
    from OCP.ShapeFix import ShapeFix_ShapeTolerance

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel import sections
    from cad_for_ai.kernel.brep import BrepModel

    shape = _boss().wrapped
    ShapeFix_ShapeTolerance().SetTolerance(shape, 1e-4)
    model = BrepModel.from_shape(shape, feature="part")
    monkeypatch.setattr(sections, "_uncovered", lambda *_: 2e-4)
    assert planar_section(model, "plane:z=6").area_mm2 == pytest.approx(100 * PI, rel=1e-6)
    monkeypatch.setattr(sections, "_uncovered", lambda *_: 1e-6)
    with pytest.raises(CadError, match="lost a piece"):
        planar_section(model, "plane:z=6")


@pytest.mark.parametrize(("above", "want"), [(0.0, 2400.0), (5e-5, None), (1e-3, 100 * PI)])
def test_a_tilted_cut_does_not_cross_a_face_beside_the_plane(
    above: float, want: float | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When all else fails the part is tilted by a millionth, which lifts its rim by 0.0001 mm. In the plane of the plate's top
    under the boss, and 0.001 mm above it, that finds the section. 0.00005 mm above the plate the tilted cut would go through
    the plate on one side and miss it on the other: an error, not half a plate."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel import sections
    from cad_for_ai.kernel.brep import BrepModel

    pieces = sections._pieces
    tilted: list[float] = []
    common = sections._common
    monkeypatch.setattr(sections, "_common", lambda *args: tilted.append(args[-1]) or common(*args))
    monkeypatch.setattr(sections, "_pieces", lambda *args: pieces(*args) if tilted[-1] > 5e-7 else None)
    model = BrepModel.from_shape(_boss(), feature="part")
    if want is None:
        with pytest.raises(CadError, match="lost a piece"):
            planar_section(model, f"plane:z={4 + above}")
    else:
        sec = planar_section(model, f"plane:z={4 + above}")
        assert sec.area_mm2 == pytest.approx(want, rel=1e-6) and len(sec.loops) == 1


def test_a_circle_that_ends_before_it_closes() -> None:
    """The circle of a bore in a file with five decimals ends 0.00001 mm before its start. It is the whole outline of the hole
    all the same, so it is a full circle, which a sketch can hold."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.Geom import Geom_Circle
    from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pln, gp_Pnt
    from OCP.TopAbs import TopAbs_FORWARD, TopAbs_REVERSED
    from OCP.TopoDS import TopoDS_Edge, TopoDS_Vertex, TopoDS_Wire

    from cad_for_ai.kernel import sections
    from cad_for_ai.lib.sketch.profiles import section_outline

    build, edge, corner, rim = BRep_Builder(), TopoDS_Edge(), TopoDS_Vertex(), TopoDS_Wire()
    circle = Geom_Circle(gp_Circ(gp_Ax2(gp_Pnt(2, 1, 0), gp_Dir(0, 0, 1)), 3))
    build.MakeEdge(edge, circle, 1e-5)
    build.MakeVertex(corner, circle.Value(0.5), 2e-5)
    build.Add(edge, corner.Oriented(TopAbs_FORWARD))
    build.Add(edge, corner.Oriented(TopAbs_REVERSED))
    build.Range(edge, 0.5, 0.5 + 2 * PI - 4e-6)
    build.MakeWire(rim)
    build.Add(rim, edge)
    face = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), rim).Face()
    sec = sections._outlined([face], ((0, 0, 0), (1, 0, 0), (0, 0, 1)))
    (arc,) = sec.arcs
    assert abs(arc["a1_deg"] - arc["a0_deg"]) == pytest.approx(360, abs=1e-12)
    entities, summary = section_outline(sec)
    assert [e["type"] for e in entities] == ["circle"] and summary.area_mm2 == pytest.approx(9 * PI, rel=1e-6)


def test_a_cone_and_a_box_that_overlap() -> None:
    """A flat cone r 12, 3 mm high, on its tip, and a box from x = 7 to 11 and z = -5 to 3 that overlaps it. 0.5 mm beside the
    axis a hyperbola, x^2 = (4 z)^2 - 0.5^2, meets a rectangle. The kernel missed that they cross and could not join them."""
    from build123d import Align, Box, Compound, Cone, Pos

    from cad_for_ai.kernel.brep import BrepModel

    def under(z: float) -> float:  # between the axis and the hyperbola, from its lowest point up to z
        u, x = 4 * z, math.sqrt(16 * z * z - 0.25)
        return (u * x / 2 - 0.125 * math.log((u + x) / 0.5)) / 4

    cone = Cone(0, 12, 3, align=(Align.CENTER, Align.CENTER, Align.MIN))
    box = Pos(7, 0, -5) * Box(4, 8, 8, align=(Align.MIN, Align.CENTER, Align.MIN))
    enters, leaves = (
        math.sqrt(7**2 + 0.25) / 4,
        math.sqrt(11**2 + 0.25) / 4,
    )  # heights of the hyperbola at the sides of the box
    both = under(leaves) - under(enters) - 7 * (leaves - enters) + 4 * (3 - leaves)
    sec = planar_section(BrepModel.from_shape(Compound([cone, box]).wrapped, feature="part"), "plane:y=0.5")
    assert sec.area_mm2 == pytest.approx(2 * under(3) + 4 * 8 - both, rel=1e-9) and _numbers(sec)[2:] == (1, 0)


def test_an_edge_without_a_curve_in_space_stays_as_it_is() -> None:
    """The kernel may leave an edge that is known on its wall alone. To write that as a spline would end the whole program."""
    from OCP.BRep import BRep_Builder, BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.Geom2d import Geom2d_Line
    from OCP.gp import gp_Ax3, gp_Cylinder, gp_Dir2d, gp_Pnt2d
    from OCP.TopoDS import TopoDS_Edge

    from cad_for_ai.kernel import sections

    wall, edge, build = (
        BRepBuilderAPI_MakeFace(gp_Cylinder(gp_Ax3(), 5), 0, 1, 0, 9).Face(),
        TopoDS_Edge(),
        BRep_Builder(),
    )
    build.MakeEdge(edge)
    build.UpdateEdge(edge, Geom2d_Line(gp_Pnt2d(0, 1), gp_Dir2d(0.6, 0.8)), wall, 1e-7)
    build.Range(edge, 0, 1)
    assert BRep_Tool.Curve_s(edge, 0.0, 1.0) is None
    assert sections._as_spline(edge).IsSame(edge)


def test_planes_and_cylinders_written_as_splines() -> None:
    """IGES and many STEP files hold planes and cylinders as B-spline surfaces: the pieces at the step still meet."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.testing import call

    for build, at, want in (
        (_boss, 4.0, (2400, 200, 1, 0)),
        (_counterbore, 1.0, (1600 - 16 * PI, 160 + 8 * PI, 1, 1)),
    ):
        shape = BRepBuilderAPI_NurbsConvert(build().wrapped, True).Shape()
        d = call("measure.section", model=BrepModel.from_shape(shape, feature="part"), plane=f"plane:z={at}").data
        assert (d["area_mm2"], d["perimeter_mm"]) == pytest.approx(want[:2], rel=1e-9)
        assert (d["regions"], d["holes"]) == want[2:]


@pytest.mark.parametrize(
    ("digits", "turn"), [(6, (110, 13, 167)), (5, (48, 305, 274)), (5, (185, 240, 246)), (4, (178, 162, 161))]
)
def test_planes_written_as_splines_with_few_decimals(digits: int, turn: tuple[int, int, int], tmp_path: Any) -> None:
    """The plate with a pocket, askew, every surface written as a spline and every number rounded. The corners of its flat faces
    lie a little above and below the drawn planes, and the kernel took a part of the plate or nothing at all."""
    from build123d import Solid
    from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert

    shape = BRepBuilderAPI_NurbsConvert(_pocket().solids()[0].wrapped, True).Shape()
    model, axes, shift = _from_step(Solid(shape), turn, digits, tmp_path)
    for z, area, holes in ((-3, 2400, 0), (0, 2400, 0), (3, 2400 - 280, 1)):
        sec = planar_section(model, _plane(model, "z", z, axes, shift))
        assert sec.area_mm2 == pytest.approx(area, rel=2e-5) and len(sec.loops) == 1 + holes, z


def test_a_solid_whose_faces_share_no_edges() -> None:
    """A cube 10 whose six faces were never sewn together, as a mesh with UV seams gives it: every face plane still holds
    its face."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.TopoDS import TopoDS_Shell, TopoDS_Solid

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.fixtures import get_fixture

    builder, shell, solid = BRep_Builder(), TopoDS_Shell(), TopoDS_Solid()
    builder.MakeShell(shell)
    builder.MakeSolid(solid)
    for face in get_fixture("cube", kernel="brep")[0].faces():
        builder.Add(shell, BRepBuilderAPI_Copy(face).Shape())
    builder.Add(solid, shell)
    for plane in ("plane:z=0", "plane:z=10", "plane:x=-5", "plane:x=5", "plane:y=-5", "plane:y=5", "plane:z=3"):
        got = _numbers(planar_section(BrepModel.from_shape(solid, feature="cube"), plane))
        assert got == (pytest.approx(100), pytest.approx(40), 1, 0), plane


def test_a_coarse_file_counts_a_face_within_its_tolerance() -> None:
    """A part whose file states 0.001 mm: the top of the plate lies in a plane 0.0005 mm above it."""
    from OCP.ShapeFix import ShapeFix_ShapeTolerance

    from cad_for_ai.kernel.brep import BrepModel

    shape = _boss().wrapped
    ShapeFix_ShapeTolerance().SetTolerance(shape, 1e-3)
    got = _numbers(planar_section(BrepModel.from_shape(shape, feature="part"), "plane:z=4.0005"))
    assert got[:2] == pytest.approx((2400, 200), rel=1e-6) and got[2:] == (1, 0)


_NEARLY_FILLED = """
import math
from build123d import Box, Compound, Cylinder, Pos
from cad_for_ai.kernel.brep import BrepModel
from cad_for_ai.kernel.sections import planar_section
from cad_for_ai.lib.measure.sections import section_props

plate = Pos(0, 0, 5) * Box(40, 30, 10) - Pos(6, 2, 5) * Cylinder(5, 10)
for more in (1e-3, 1e-4, 1e-5, 1e-6, 3e-7, 1e-7, -1e-7, -3e-7, -1e-6, -1e-5, -2e-4, -1e-3):
    pin = Pos(6, 2, 8) * Cylinder(5 + more, 20)
    model = BrepModel.from_shape(Compound([p.solids()[0] for p in (plate, pin)]), feature="set")
    p = section_props(planar_section(model, "plane:z=5"))
    print(more, p.regions, p.holes, round(p.perimeter_mm, 3), round(p.area_mm2, 3))
"""


def test_a_pin_as_wide_as_its_hole_up_to_the_rounding() -> None:
    """Radii in a file are rounded: a pin of 5.0000003 or 4.99999 mm fills a hole of 5. A gap of 0.0002 mm is one (two
    regions, the plate with a hole). In a process of its own, because the kernel never came back at a difference of
    exactly 3e-7."""
    import subprocess
    import sys

    done = subprocess.run(
        [sys.executable, "-c", _NEARLY_FILLED], capture_output=True, text=True, timeout=300, check=True
    )
    rows = [line.split() for line in done.stdout.splitlines()]
    assert len(rows) == 12
    for more, regions, holes, perimeter, area in rows:
        apart = float(more) <= -2e-4
        assert (int(regions), int(holes)) == ((2, 1) if apart else (1, 0)), more
        assert float(perimeter) == pytest.approx(140 + (20 * PI if apart else 0), abs=0.01), more
        assert float(area) == pytest.approx(1200, abs=0.04), more


@pytest.mark.parametrize(("gap", "regions"), [(3e-6, 1), (5e-5, 1), (-5e-5, 1), (3e-4, 2)])
def test_blocks_side_by_side_up_to_the_rounding(gap: float, regions: int) -> None:
    """Two blocks 20 x 20 that share 15 mm of their side: one outline of 160 - 2 x 15 mm. 0.0003 mm apart they are two."""
    from build123d import Box, Pos

    from cad_for_ai.kernel.brep import BrepModel

    pair = _bodies(Pos(0, 0, 5) * Box(20, 20, 10), Pos(20 + gap, 5, 5) * Box(20, 20, 10))
    got = _numbers(planar_section(BrepModel.from_shape(pair, feature="pair"), "plane:z=5"))
    assert got[:2] == pytest.approx((800, 130 if regions == 1 else 160), abs=2e-3) and got[2:] == (regions, 0)


@pytest.mark.parametrize(
    "corners",
    [
        [
            (-10, -10, 10, 10),
            (9.9998525, -5.000003, 29.9997475, 14.999997),
            (10.0000014, -24.99992, 30.0000014, -4.99992),
        ],
        [(-10, -10, 10, 10), (9.9999491, -4.9999997, 30.0000541, 15.0000003), (9.99988, -24.999, 29.99988, -4.999)],
    ],
    ids=["a gap closed to a point", "an overlap thinner than its length allows"],
)
def test_three_blocks_that_meet_in_a_corner(corners: list[tuple[float, float, float, float]]) -> None:
    """Three blocks of 20 x 20 whose sides miss each other by 0.001 mm or less. Where the gaps meet, a speck of an outline or
    a sliver between two edges would be left. The section has the 1200 mm2 of the three and no hole."""
    from build123d import Box, Pos

    from cad_for_ai.kernel.brep import BrepModel

    blocks = [Pos((a + c) / 2, (b + d) / 2, 5) * Box(c - a, d - b, 10) for a, b, c, d in corners]
    area, _, _, holes = _numbers(planar_section(BrepModel.from_shape(_bodies(*blocks), feature="set"), "plane:z=5"))
    assert area == pytest.approx(1200, abs=0.03) and holes == 0


def test_a_broken_part_has_no_section() -> None:
    """A boolean of the kernel may leave a corner that is off by 9 mm, and more. Any number would be a guess, and a plane right
    through the part may find nothing at all: the error says what is wrong with the part, and the mesh is the way on."""
    from OCP.ShapeFix import ShapeFix_ShapeTolerance

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel.brep import BrepModel

    shape = _boss().wrapped
    ShapeFix_ShapeTolerance().SetTolerance(shape, 9)
    model = BrepModel.from_shape(shape, feature="part")
    for z in (0, 4, 10):
        with pytest.raises(CadError, match="miss each other by up to 9 mm") as err:
            planar_section(model, f"plane:z={z}")
        assert err.value.code == "E_GEOM_OP_FAILED" and "model.convert to=mesh" in str(err.value.fix)


def test_a_section_that_comes_out_wrong_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Should the kernel lose a loop, or leave the pieces of a step unjoined, there is an error instead of numbers. That holds for
    a very coarse part too, whose edges could miss each other by more than the lost hole all along the outline."""
    from OCP import ShapeUpgrade
    from OCP.ShapeFix import ShapeFix_ShapeTolerance

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel import sections
    from cad_for_ai.kernel.brep import BrepModel

    add = sections._add_loop
    monkeypatch.setattr(sections, "_add_loop", lambda *a: add(*a) if a[3] else 0.0)  # a[3]: an outer loop
    for coarse_mm in (1e-7, 0.4):
        shape = _counterbore().wrapped
        ShapeFix_ShapeTolerance().SetTolerance(shape, coarse_mm)
        with pytest.raises(CadError, match="its outline holds 1600 mm2, its faces 1549.73 mm2") as err:
            planar_section(BrepModel.from_shape(shape, feature="part"), "plane:z=-1")
        assert err.value.code == "E_GEOM_OP_FAILED" and "model.convert" in str(err.value.fix)
    monkeypatch.undo()

    class Idle:
        def __init__(self, shape: Any, *_: bool) -> None:
            self.shape = shape

        def Build(self) -> None:
            pass

        def Shape(self) -> Any:
            return self.shape

    monkeypatch.setattr(ShapeUpgrade, "ShapeUpgrade_UnifySameDomain", Idle)
    with pytest.raises(CadError, match="do not join"):
        planar_section(BrepModel.from_shape(_boss(), feature="part"), "plane:z=4")


def test_a_circle_that_stands_on_the_plane_is_no_arc() -> None:
    """Where the end of a fillet grazes the plane, 0.004 mm of a circle that stands upright may bound a section. In the
    outline it is a short straight piece, not an arc of that circle, which would lie 4 mm away."""
    from build123d import Edge, Vector

    from cad_for_ai.kernel import sections

    turn = 1e-3  # rad, on a circle r 4 round (0, 0, 4) that touches the plane in the origin
    end = Vector(4 * math.sin(turn), 0, 4 - 4 * math.cos(turn))
    middle = Vector(4 * math.sin(turn / 2), 0, 4 - 4 * math.cos(turn / 2))
    corners = [end, Vector(5, 0, 0), Vector(5, 3, 0), Vector(0, 3, 0), Vector(0, 0, 0)]
    edges = [Edge.make_three_point_arc(Vector(0, 0, 0), middle, end)]
    edges += [Edge.make_line(a, b) for a, b in itertools.pairwise(corners)]
    frame = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    points, arcs, chord_mm = sections._discretise([(edge.wrapped, True) for edge in edges], frame)
    assert arcs == [] and chord_mm == pytest.approx(0.004, rel=1e-3)
    assert sections._signed_area(points) == pytest.approx(15, rel=1e-9)


def test_an_arc_in_a_plane_a_little_askew_meets_its_neighbours() -> None:
    """In a file with three decimals the circle of an edge can lie 0.001 rad askew. Seen from the section plane its ends are up
    to 0.000003 mm off the circle: the arc that is saved has to end where the line beside it does."""
    from build123d import Edge, Vector

    from cad_for_ai.kernel import sections

    def on_circle(angle: float) -> Vector:  # r 6 round the origin, turned by 0.001 rad about y
        x = 6 * math.cos(angle)
        return Vector(x * math.cos(1e-3), 6 * math.sin(angle), -x * math.sin(1e-3))

    start, end = on_circle(0.3), on_circle(2.0)
    edges = [Edge.make_three_point_arc(start, on_circle(1.1), end), Edge.make_line(end, start)]
    frame = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    points, (arc,), _ = sections._discretise([(edge.wrapped, True) for edge in edges], frame)
    assert abs(math.hypot(start.X, start.Y) - 6) > 1e-6
    for angle, corner in ((arc["a0_deg"], start), (arc["a1_deg"], end)):
        turn = math.radians(angle)
        saved = arc["c"][0] + arc["r"] * math.cos(turn), arc["c"][1] + arc["r"] * math.sin(turn)
        assert math.dist(saved, (corner.X, corner.Y)) < 1e-9
    assert math.dist(points[0], (start.X, start.Y)) < 1e-9


def test_a_section_does_not_change_the_part() -> None:
    """The kernel widens the tolerances of the shapes it cuts. A measurement works on its own, so the text of the part
    (and with it the id of the version) stays, whatever was measured before."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

    from cad_for_ai.kernel.brep import BrepModel, _brep_text

    plain = BRepPrimAPI_MakeBox(60.0, 40.0, 8.0).Shape()  # a solid of its own, as in a stored model
    for shape in (_boss(), plain, _shaft(), _bolt_in_plate()):
        model = BrepModel.from_shape(shape, feature="part")
        before = _brep_text(model.shape)
        for z in (-1.0, 0.0, 4.0, 5.0, 6.0, 20.0, 100.0):  # the last one passes above the part
            planar_section(model, f"plane:z={z}")
        assert _brep_text(model.shape) == before


def _kept(verts: np.ndarray, digits: str) -> np.ndarray:
    """What a file keeps of the corners. Drawn far from the origin, the float32 numbers of a file are coarser."""
    if digits.startswith("float32"):
        away = 3000.0 if digits.endswith("far away") else 0.0
        return np.asarray(verts + away, dtype=np.float32).astype(np.float64) - away
    return np.asarray(np.round(verts, int(digits.split()[0])))


def _as_in_a_file(turn: tuple[float, float, float], digits: str) -> Any:
    """The mesh of a plate 60 x 40 x 4.1 with a boss d 20, turned about the origin, with the digits a file keeps, split
    into faces as io.read does it."""
    import manifold3d
    from build123d import Box, Cylinder, Pos, Rot

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.segment import segment

    part = Pos(0, 0, 2.05) * Box(60, 40, 4.1) + Pos(7, -4, 7) * Cylinder(10, 5.8)
    verts, tris, _ = BrepModel.from_shape(Rot(*turn) * part, feature="part").tessellate(0.01, 2.0).arrays()
    kept = _kept(verts, digits)
    assert np.abs(kept - verts).max() > 1e-8  # else the test proves nothing
    solid = manifold3d.Manifold(manifold3d.Mesh64(vert_properties=kept, tri_verts=tris.astype(np.uint64)))
    return segment(MeshModel.from_manifold(solid, feature="part"))


DIGITS = ["float32", "float32 far away", "5 decimals", "4 decimals", "3 decimals"]


@pytest.mark.parametrize("digits", DIGITS)
@pytest.mark.parametrize("turn", [(0, 0, 0), (20, 35, 10), (77, -12, 143)])
def test_a_mesh_with_the_digits_of_a_file(turn: tuple[float, float, float], digits: str) -> None:
    """STL, PLY and glTF files round every corner to float32, others write three to five decimals: a turned face is no longer
    flat to the last digit. Cut in the plane of the plate's top by its name, the whole face belongs to the section, without
    shreds: a rectangle of four corners. What the rounding may change is stated."""
    mesh = _as_in_a_file(turn, digits)
    faces = [mesh.face_props(label) for label in mesh.label_groups()]
    (top,) = [f for f in faces if f.type == "plane" and abs(f.area_mm2 - (2400 - 100 * PI)) < 1]
    sec = planar_section(mesh, f"plane({top.name})")
    assert _numbers(sec)[:2] == pytest.approx((2400, 200), rel=1e-5) and _numbers(sec)[2:] == (1, 0)
    assert [len(loop) for loop in sec.loops] == [4]
    limit = {"float32": 1e-2, "float32 far away": 0.1, "5 decimals": 1e-2, "4 decimals": 0.05, "3 decimals": 0.5}[
        digits
    ]
    assert abs(sec.area_mm2 - 2400) < max(sec.tol_mm2, 1e-3) < limit and (sec.tol_mm2 > 0) == any(turn)


@pytest.mark.parametrize("digits", ["double", *DIGITS])
@pytest.mark.parametrize("turn", [(20, 35, 10), (77, -12, 143)])
def test_every_face_on_the_level_of_the_named_one(turn: tuple[float, float, float], digits: str) -> None:
    """A turned block with pads of 6 x 5, 12 x 8.5 and 20 x 24 mm on one level and a fourth of 8 x 8 mm that is 0.05 mm lower. The
    plane is that of each of the three in turn: all of them lie in it, the fourth does not."""
    import manifold3d
    from build123d import Box, Pos, Rot

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.segment import segment

    part = Box(70, 40, 10)
    for x, y, w, d, h in ((-28, 12, 6, 5, 4), (-20, -10, 12, 8.5, 4), (18, 2, 20, 24, 4), (-6, 12, 8, 8, 3.95)):
        part += Pos(x, y, 5 + h / 2) * Box(w, d, h)
    verts, tris, _ = BrepModel.from_shape(Rot(*turn) * part, feature="part").tessellate(0.01, 2.0).arrays()
    kept = verts if digits == "double" else _kept(verts, digits)
    solid = manifold3d.Manifold(manifold3d.Mesh64(vert_properties=kept, tri_verts=tris.astype(np.uint64)))
    mesh = segment(MeshModel.from_manifold(solid, feature="part"))
    faces = [mesh.face_props(label) for label in mesh.label_groups()]
    for area in (30, 102, 480):
        (pad,) = [f for f in faces if f.type == "plane" and abs(f.area_mm2 - area) < 0.05]
        sec = planar_section(mesh, f"plane({pad.name})")
        assert _numbers(sec)[:2] == pytest.approx((30 + 102 + 480, 22 + 41 + 88), rel=1e-4), (area, digits)
        assert _numbers(sec)[2:] == (3, 0) and (sec.tol_mm2 == 0 or digits != "double")


@pytest.mark.parametrize("turn", [(0, 0, 0), (20, 35, 10)])
@pytest.mark.parametrize("r", [0.1, 0.5, 2.0, 4.0])
def test_the_rounds_beside_a_face_stay_out_of_it(r: float, turn: tuple[float, float, float]) -> None:
    """A block 40 x 20 x 10 with all edges rounded, as the mesh that model.convert makes of it: the first strips of the rounds
    leave the plane of the top by less than 0.003 mm. The section is the flat face alone, as in the exact part."""
    from build123d import Box, Pos, Rot, fillet

    from cad_for_ai.kernel.brep import BrepModel

    block = Box(40, 20, 10)
    block = Pos(12.3, 4.5, 6.7) * Rot(*turn) * fillet(block.edges(), r)
    exact = BrepModel.from_shape(block.solids()[0].wrapped, feature="block")
    for model in (exact, exact.tessellate(0.01, 2.0)):
        labels = model.label_groups() if model.kind == "mesh" else range(len(model.faces()))
        faces = [f for f in map(model.face_props, labels) if f.type == "plane"]
        for face in [f for f in faces if abs(f.area_mm2 - (40 - 2 * r) * (20 - 2 * r)) < 1e-6]:
            sec = planar_section(model, f"plane({face.name})")
            assert _numbers(sec) == pytest.approx(((40 - 2 * r) * (20 - 2 * r), 120 - 8 * r, 1, 0), rel=1e-9)
        assert len(faces) == 6


@pytest.mark.parametrize("digits", ["double", *DIGITS])
@pytest.mark.parametrize("turn", [(20, 35, 10), (77, -12, 143)])
def test_a_pad_with_rounded_edges_on_the_level_of_the_named_one(turn: tuple[float, float, float], digits: str) -> None:
    """A turned plate with a sharp pad of 12 x 9 mm and one of 20 x 14 mm with edges r 1 on its level. In a file the flat of the
    second and its rounds are one face. The plane of the first one holds both flats, 108 + 18 x 12 mm2, but no round. In the
    coarsest files the first strips of the rounds are within the rounding: the accuracy says so, and no slits are left."""
    import manifold3d
    from build123d import Axis, Box, Pos, Rot, fillet

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.segment import segment

    pad = Pos(12, 3, 5) * Box(20, 14, 4)
    part = Box(60, 40, 6) + Pos(-15, -5, 5) * Box(12, 9, 4) + fillet(pad.edges().group_by(Axis.Z)[-1], 1)
    verts, tris, _ = BrepModel.from_shape(Rot(*turn) * part, feature="part").tessellate(0.01, 2.0).arrays()
    kept = verts if digits == "double" else _kept(verts, digits)
    solid = manifold3d.Manifold(manifold3d.Mesh64(vert_properties=kept, tri_verts=tris.astype(np.uint64)))
    mesh = segment(MeshModel.from_manifold(solid, feature="part"))
    faces = [mesh.face_props(label) for label in mesh.label_groups()]
    (sharp,) = [f for f in faces if f.type == "plane" and abs(f.area_mm2 - 108) < 0.05]
    sec = planar_section(mesh, f"plane({sharp.name})")
    area, length, regions, holes = _numbers(sec)
    limit = {
        "double": 1e-6,
        "float32": 0.02,
        "5 decimals": 0.5,
        "4 decimals": 1,
        "float32 far away": 3,
        "3 decimals": 4,
    }
    assert abs(area - (108 + 18 * 12)) <= max(sec.tol_mm2, 1e-6) <= limit[digits]
    assert length == pytest.approx(42 + 60, rel=5e-3) and (regions, holes) == (2, 0)


@pytest.mark.parametrize("turn", [(0, 0, 0), (20, 35, 10)])
def test_a_step_of_a_thousandth_in_an_exact_mesh(turn: tuple[float, float, float]) -> None:
    """A pad of 6 x 5 mm on a block, and one of 20 x 24 mm that is 0.001 mm higher. The mesh is not from a file, so the plane of
    the lower one cuts the higher one below its top, and that of the higher one misses the lower one."""
    from build123d import Box, Pos, Rot

    from cad_for_ai.kernel.brep import BrepModel

    part = Box(70, 40, 10) + Pos(-28, 12, 7) * Box(6, 5, 4) + Pos(18, 2, 7.0005) * Box(20, 24, 4.001)
    exact = BrepModel.from_shape((Rot(*turn) * part).solids()[0].wrapped, feature="part")
    for model in (exact, exact.tessellate(0.01, 2.0)):
        labels = model.label_groups() if model.kind == "mesh" else range(len(model.faces()))
        faces = [f for f in map(model.face_props, labels) if f.type == "plane"]
        for own, want, regions in ((30, 30 + 480, 2), (480, 480, 1)):
            (pad,) = [f for f in faces if abs(f.area_mm2 - own) < 1e-3]
            sec = planar_section(model, f"plane({pad.name})")
            assert sec.area_mm2 == pytest.approx(want, rel=1e-6) and len(sec.loops) == regions, own


def test_the_drawn_height_of_a_step_in_an_stl_file() -> None:
    """The top drawn at 4.1 mm lies at 4.0999999 in the file. plane:z=4.1 means this face; 0.001 mm above it the boss is
    alone, and 0.001 mm below it the plate."""
    mesh = _as_in_a_file((0, 0, 0), "float32")
    assert 0 < 4.1 - max(z for _, _, z in mesh.arrays()[0].tolist() if z < 5) < 1e-6
    for z, area in ((4.1, 2400.0), (4.099, 2400.0), (4.101, 100 * PI)):
        got = _numbers(planar_section(mesh, f"plane:z={z}"))
        assert got[0] == pytest.approx(area, rel=1e-3) and got[2:] == (1, 0)


def _wedge(rise: float) -> Any:
    """60 x 40 x 5 mm, higher by so much at its right end."""
    from build123d import BuildLine, BuildPart, BuildSketch, Plane, Polyline, extrude, make_face

    with BuildPart() as wedge:
        with BuildSketch(Plane.XZ):
            with BuildLine():
                Polyline((-30, 0), (30, 0), (30, 5 + rise), (-30, 5), close=True)
            make_face()
        extrude(amount=20, both=True)
    return wedge.part


def test_a_slope_as_slight_as_the_rounding_of_its_file(tmp_path: Any) -> None:
    """The top of the wedge rises by 0.0003 mm in a part from a STEP file with seven decimals, askew. With so little to hold on to
    the kernel finds nothing when it takes the part for coarse. That is an error, not an empty section."""
    from build123d import Cylinder, Pos

    from cad_for_ai.core.errors import CadError

    part = _wedge(0.0003) + Pos(20, 0, 7) * Cylinder(5, 8)
    model, axes, shift = _from_step(part, (20, 35, 10), 7, tmp_path)
    try:
        area = planar_section(model, _plane(model, "z", 5.00015, axes, shift)).area_mm2
    except CadError as err:
        assert err.code == "E_GEOM_OP_FAILED"
    else:
        assert area == pytest.approx(1200, rel=0.01)


@pytest.mark.parametrize("rise", [0.03, 0.003, 0.0003])
def test_a_slight_slope_is_not_taken_for_a_flat_face(rise: float) -> None:
    """The top of a wedge rises by 0.03 mm over 60 mm, or by much less. Cut half way up, half of it is above the plane: 30 x 40
    mm."""
    from cad_for_ai.kernel.brep import BrepModel

    model = BrepModel.from_shape(_wedge(rise), feature="wedge")
    for m in (model, model.tessellate(0.01, 2.0)):
        got = _numbers(planar_section(m, f"plane:z={5 + rise / 2}"))
        assert got[:2] == pytest.approx((1200, 140), rel=1e-6) and got[2:] == (1, 0)
