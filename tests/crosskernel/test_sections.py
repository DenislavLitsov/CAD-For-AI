"""Sections of the same solid by both kernels, at every flat face, just below it and just above it: every fixture against
its other kernel, and 100 random stepped, drilled and turned parts against a third account, the outlines of their layers
united in the plane (shapely). A face lying in the plane belongs to the section on both kernels."""

from __future__ import annotations

import itertools
import math
import random
from collections.abc import Callable
from typing import Any

import numpy as np
import pytest

from cad_for_ai.kernel.sections import planar_section
from cad_for_ai.lib.measure.sections import section_props
from cad_for_ai.lib.sketch.profiles import section_outline
from cad_for_ai.testing import call

pytestmark = pytest.mark.brep

BESIDE_MM = (0.0, -0.01, 0.01)
ANALYTIC = ["box", "bracket", "chamfer_block", "cone", "cylinder", "part_plate", "part_sheet_flat", "part_sheet_l"]
ANALYTIC += ["part_solid_l", "plate_holes", "prism", "tube", "two_boxes"]
# meshes without a B-rep twin: the same polyhedron as a B-rep with flat faces
FACETED = ["asm_eccentric_cam", "cube_on_plate", "draft_box", "drill_plate", "mesh_cube_shifted", "mesh_l_bar", "neck"]
FACETED += [
    "pocket_block",
    "review_pair",
    "right_wedge",
    "side_hole_wall",
    "stepped_shaft",
    "t_bar",
    "t_joint",
    "t_slot",
]
FACETED += ["uv_cube"]


def _plane(model: Any, origin: Any, normal: Any, x_dir: Any = None) -> Any:
    from cad_for_ai.kernel.model import Selection
    from cad_for_ai.kernel.sections import face_frame

    o, x, n = face_frame(origin, normal)
    geometry = {"origin_mm": o, "x_dir": x if x_dir is None else x_dir, "normal": n}
    return Selection(model, "plane", (), (), geometry=geometry)


def _numbers(model: Any, plane: Any) -> tuple[float, float, int, int]:
    """Area, perimeter, regions and holes: of the exact part from the outline that is saved, which has to enclose the area
    of the section faces, one face per region; of the mesh from its polygons."""
    sec = planar_section(model, plane)
    if model.kind == "mesh" or not sec.loops:
        p = section_props(sec)
        return p.area_mm2, p.perimeter_mm, p.regions, p.holes
    _, drawn = section_outline(sec)
    assert drawn.area_mm2 == pytest.approx(sec.area_mm2, rel=1e-6, abs=2 * sec.tol_mm2)
    assert drawn.profiles == len(sec.faces)
    return drawn.area_mm2, drawn.perimeter_mm, drawn.profiles, drawn.holes


def _flat_faces(exact: Any) -> list[tuple[np.ndarray, np.ndarray]]:
    """A point and the normal of every plane that holds a flat face of a B-rep, at most twelve of them."""
    planes: dict[tuple[float, ...], tuple[np.ndarray, np.ndarray]] = {}
    for i in range(len(exact.faces())):
        f = exact.face_props(i)
        if f.type == "plane":
            c, n = np.asarray(f.centroid_mm), np.asarray(f.normal)
            n = n if tuple(n) > (0, 0, 0) else -n
            planes.setdefault(tuple(np.round([*n, c @ n], 6) + 0.0), (c, n))
    found = [planes[key] for key in sorted(planes)]
    return found[:: max(1, math.ceil(len(found) / 12))]


@pytest.mark.parametrize("name", [*ANALYTIC, *FACETED])
def test_every_fixture_at_its_faces(name: str) -> None:
    """The exact fixture and its mesh, or the mesh and the same polyhedron as a B-rep, give the same section in the plane
    of each flat face and 0.01 mm beside it: areas within the chords of the mesh, outlines with the same pieces."""
    from cad_for_ai.kernel.convert import to_brep
    from cad_for_ai.kernel.fixtures import get_fixture

    if name in ANALYTIC:
        exact, _ = get_fixture(name, kernel="brep")
        mesh, rel = exact.tessellate(0.001, 1.0), 2e-3
    else:
        mesh, _ = get_fixture(name)
        exact, rel = to_brep(mesh), 1e-7
    planes = _flat_faces(exact)
    assert planes
    for c, n in planes:
        for beside in BESIDE_MM:
            a, b = (_numbers(m, _plane(m, c + beside * n, n)) for m in (exact, mesh))
            assert b[:2] == pytest.approx(a[:2], rel=rel, abs=1e-6) and b[2:] == a[2:], (c, n, beside)


# --- random parts ------------------------------------------------------------------------------------------------------

Outline = tuple[str, float, float, float, float]  # "rect", x, y, width, height or "disc", x, y, radius, 0
Layer = tuple[float, float, list[Outline], list[Outline]]  # from z, to z, material, cut out of it


def _number(rng: random.Random, low: int, high: int) -> float:
    return rng.randint(2 * low, 2 * high) / 2  # half millimetres, so that sides often lie flush


def _stepped(rng: random.Random) -> list[Layer]:
    """Two to four blocks and discs on top of each other, some of them with a pocket."""
    layers, z = [], 0.0
    for _ in range(rng.randint(2, 4)):
        top = z + _number(rng, 2, 8)
        x, y = _number(rng, -6, 6), _number(rng, -5, 5)
        disc = ("disc", x, y, _number(rng, 6, 14), 0.0)
        solid = [disc if rng.random() < 0.4 else ("rect", x, y, _number(rng, 14, 36), _number(rng, 12, 28))]
        cut = [("rect", x + 1, y - 1, _number(rng, 2, 9), _number(rng, 2, 8))] if rng.random() < 0.4 else []
        layers.append((z, top, solid, cut))
        z = top
    return layers


def _drilled(rng: random.Random) -> list[Layer]:
    """A plate with a boss, and holes of several depths from its top."""
    w, h, t = _number(rng, 30, 60), _number(rng, 24, 40), 8.0
    places = rng.sample([(-w / 4, -h / 4), (w / 4, -h / 4), (-w / 4, h / 4)], 3)
    holes = [(("disc", x, y, _number(rng, 1, 5), 0.0), _number(rng, 0, 6)) for x, y in places]
    depths = sorted({0.0, t, *(floor for _, floor in holes)})
    plate: list[Outline] = [("rect", 0.0, 0.0, w, h)]
    layers = [(a, b, plate, [hole for hole, floor in holes if floor <= a]) for a, b in itertools.pairwise(depths)]
    return [*layers, (t, t + _number(rng, 2, 9), [("disc", w / 4, h / 4, _number(rng, 2, 6), 0.0)], [])]


def _turned(rng: random.Random) -> list[Layer]:
    """A shaft with shoulders and grooves; a bore from one end, sometimes stepped."""
    layers, z, bore = [], 0.0, _number(rng, 1, 3)
    for _ in range(rng.randint(3, 5)):
        top = z + _number(rng, 2, 9)
        cut: list[Outline] = [("disc", 0.0, 0.0, bore, 0.0)] if bore else []
        layers.append((z, top, [("disc", 0.0, 0.0, _number(rng, 5, 15), 0.0)], cut))
        z, bore = top, rng.choice([bore, max(0.0, bore - 0.5), 0.0])
    return layers


def _solid(layers: list[Layer], lathe: bool) -> Any:
    import build123d as bd

    if lathe:  # one turn of the outline, without booleans
        outer = [(o[0][3], z) for a, b, o, _ in layers for z in (a, b)]
        inner = [(c[0][3] if c else 0.0, z) for a, b, _, c in layers for z in (a, b)]
        with bd.BuildPart() as part:
            with bd.BuildSketch(bd.Plane.XZ):
                with bd.BuildLine():
                    pts = [*outer, *reversed(inner)]
                    bd.Polyline(*[p for i, p in enumerate(pts) if p != pts[i - 1]], close=True)
                bd.make_face()
            bd.revolve(axis=bd.Axis.Z)
        return part.part
    align = (bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)

    def body(o: Outline, a: float, b: float) -> Any:
        kind, x, y, p, q = o
        solid = bd.Box(p, q, b - a, align=align) if kind == "rect" else bd.Cylinder(p, b - a, align=align)
        return bd.Pos(x, y, a) * solid

    whole = None
    for a, b, solid, cut in layers:
        piece = body(solid[0], a, b)
        for o in cut:
            piece = piece - body(o, a, b)
        whole = piece if whole is None else whole + piece
    return whole


def _drawn(layers: list[Layer], z: float) -> Any:
    """The section of the closed part at z: the outlines of the layers that end or begin there, united."""
    from shapely.geometry import Point, box
    from shapely.ops import unary_union

    def shape(o: Outline) -> Any:
        kind, x, y, p, q = o
        return box(x - p / 2, y - q / 2, x + p / 2, y + q / 2) if kind == "rect" else Point(x, y).buffer(p, 256)

    here = [(solid, cut) for a, b, solid, cut in layers if a - 1e-9 <= z <= b + 1e-9]
    return unary_union([shape(solid[0]).difference(unary_union([shape(o) for o in cut])) for solid, cut in here])


def _expected(drawn: Any) -> tuple[float, float, int, int] | None:
    """The numbers of an outline; None when it all but touches itself, where the count of its pieces is open."""

    def count(g: Any) -> tuple[int, int]:
        pieces = [p for p in getattr(g, "geoms", [g]) if p.area > 1e-6]
        return len(pieces), sum(len(p.interiors) for p in pieces)

    wider, narrower = (drawn.buffer(d, join_style="mitre").buffer(-d, join_style="mitre") for d in (0.05, -0.05))
    if not count(wider) == count(narrower) == count(drawn):
        return None
    return float(drawn.area), float(drawn.length), *count(drawn)


MAKERS: list[Callable[[random.Random], list[Layer]]] = [_stepped, _drilled, _turned]


@pytest.mark.parametrize("tens", range(10))
def test_random_parts(tens: int) -> None:
    """Ten parts, every second one in a skew position. At each step, 0.01 mm below and above it, both kernels give the
    area, the perimeter, the regions and the holes of the drawn layers. Cut in the plane of a face at an inner step, named
    as an agent names it, the outline that sketch.from_section saves can be extruded to the volume that belongs to it."""
    from build123d import Pos, Rot

    from cad_for_ai.kernel.brep import BrepModel

    judged = extruded = 0
    for seed in range(10 * tens, 10 * tens + 10):
        rng = random.Random(seed)
        maker = MAKERS[seed % 3]
        layers = maker(rng)
        place = Pos(12.5, -7.3, 4.1) * Rot(rng.uniform(0, 360), rng.uniform(0, 360), 17) if seed % 2 else Pos(0, 0, 0)
        m = place.wrapped.Transformation()
        turn = np.array([[m.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)])
        shift = np.array([m.Value(i, 4) for i in (1, 2, 3)])
        exact = BrepModel.from_shape(place * _solid(layers, maker is _turned), feature="part")
        mesh = exact.tessellate(0.05, 5.0)
        steps = sorted({z for a, b, _, _ in layers for z in (a, b)})
        for z in (step + beside for step in steps for beside in BESIDE_MM):
            want = _expected(_drawn(layers, z)) if steps[0] <= z <= steps[-1] else None
            if want is None:
                continue
            judged += 1
            for model, rel in ((exact, 1e-4), (mesh, 4e-3)):
                got = _numbers(model, _plane(model, turn @ (0, 0, z) + shift, turn[:, 2], turn[:, 0]))
                assert got[:2] == pytest.approx(want[:2], rel=rel) and got[2:] == want[2:], (seed, model.kind, z)
        name, z = next(
            (f.name, step)
            for f in (exact.face_props(i) for i in range(len(exact.faces())))
            for step in steps[1:-1]
            if f.type == "plane"
            and abs(f.normal @ turn[:, 2]) > 0.999
            and abs((np.asarray(f.centroid_mm) - shift) @ turn[:, 2] - step) < 1e-6
        )
        want = _expected(_drawn(layers, z))
        if want is not None:
            outline = call("sketch.from_section", model=exact, plane=f"plane({name})")
            assert outline.data["area_mm2"] == pytest.approx(want[0], rel=1e-4), seed
            pad = call("part.extrude", profile=outline.models["out"], distance_mm=2)
            assert pad.data["volume_mm3"] == pytest.approx(2 * outline.data["area_mm2"], rel=1e-6), seed
            extruded += 1
    assert judged > 60 and extruded > 7
