"""measure.section acceptance (ARCHITECTURE.md 8.9): a 20 x 10 rectangle has ixx 1666.667 and iyy 6666.667, a
sphere's section at height z is pi (R^2 - z^2) (B-rep exact, mesh polygon-exact), a tube 12/8 has 20 pi = 62.832,
the bracket at mid height 2318.027, and the section comes back as a flat model."""

from __future__ import annotations

import math

import pytest

import cad_for_ai
from cad_for_ai.ops.measure import section as _section  # noqa: F401 - registers measure.section
from cad_for_ai.testing import approx, call, fixture_model


def _flat(res):
    out = res.models["section"]
    return cad_for_ai.load(out) if isinstance(out, str) else out


def test_rectangle_moments() -> None:
    """Section of a 20 (x) x 10 (y) box at z = 15: A = 200, ixx = b h^3 / 12 = 20 x 10^3 / 12 = 1666.667,
    iyy = h b^3 / 12 = 6666.667, ixy 0, i1 = ixx <= i2 = iyy, j = 8333.333, perimeter 60, width 10, centroid
    (0, 0, 15); one region, no hole."""
    res = call("measure.section", model="fixture:box:x_mm=20,y_mm=10,z_mm=30", plane="plane:z=15")
    d = res.data
    assert d["area_mm2"] == approx(200.0) and d["perimeter_mm"] == approx(60.0)
    assert d["ixx_mm4"] == approx(20 * 1000 / 12) and d["iyy_mm4"] == approx(10 * 8000 / 12)
    assert round(d["ixx_mm4"], 3) == 1666.667 and round(d["iyy_mm4"], 3) == 6666.667
    assert d["ixy_mm4"] == approx(0.0, abs=1e-9) and d["i1_mm4"] == approx(d["ixx_mm4"])
    assert d["j_mm4"] == approx(d["ixx_mm4"] + d["iyy_mm4"]) and d["min_width_mm"] == approx(10.0)
    assert d["centroid_mm"] == approx([0.0, 0.0, 15.0], abs=1e-12) and (d["regions"], d["holes"]) == (1, 0)


@pytest.mark.brep
@pytest.mark.parametrize("z", [3.0, 10.0, 16.5, 19.9])
def test_sphere_section_brep(z: float) -> None:
    """B-rep sphere r 10 centred at height 10: the section at height z is a disc of radius sqrt(R^2 - (z - 10)^2):
    area pi (R^2 - (z - 10)^2), second moment pi rho^4 / 4, perimeter 2 pi rho (exact arcs)."""
    res = call("measure.section", model="fixture:sphere:kernel=brep", plane=f"plane:z={z}")
    rho2 = 100 - (z - 10) ** 2
    assert res.data["area_mm2"] == approx(math.pi * rho2)
    assert res.data["ixx_mm4"] == approx(math.pi * rho2**2 / 4)
    assert res.data["perimeter_mm"] == approx(2 * math.pi * math.sqrt(rho2))


def test_sphere_section_mesh_polygon_exact() -> None:
    """The UV sphere (n segments, n/2 bands): between two rings the band's quads are planar trapezoids, so the
    section at height z is the regular n-gon whose circumradius is the rings' radii interpolated linearly in z:
    area n/2 rho^2 sin(2 pi / n)."""
    model, exact = fixture_model("sphere")
    n, r = int(exact["segments"]), 10.0
    k = n // 2
    z = 3.0
    rings = [(r * math.sin(math.pi * j / k), r - r * math.cos(math.pi * j / k)) for j in range(k + 1)]
    j = max(i for i in range(k) if rings[i][1] <= z)
    (xa, za), (xb, zb) = rings[j], rings[j + 1]
    rho = xa + (xb - xa) * (z - za) / (zb - za)
    res = call("measure.section", model=model, plane=f"plane:z={z}")
    assert res.data["area_mm2"] == approx(n / 2 * rho * rho * math.sin(2 * math.pi / n))


@pytest.mark.brep
def test_tube_and_bracket_exact() -> None:
    """Tube od 12 id 8 (B-rep): area pi (6^2 - 4^2) = 20 pi = 62.832, ixx = pi (6^4 - 4^4) / 4, perimeter
    2 pi (6 + 4), 1 region with 1 hole, width 12 (the outer circle, within 1e-5). Bracket at z = 4:
    2400 - 4 (4 - pi) - 25 pi = 2318.027."""
    tube = call("measure.section", model="fixture:tube:od_mm=12,id_mm=8,kernel=brep", plane="plane:z=10")
    assert tube.data["area_mm2"] == approx(20 * math.pi) and round(tube.data["area_mm2"], 3) == 62.832
    assert tube.data["ixx_mm4"] == approx(math.pi * (6**4 - 4**4) / 4)
    assert tube.data["perimeter_mm"] == approx(20 * math.pi)
    assert (tube.data["regions"], tube.data["holes"]) == (1, 1)
    assert tube.data["min_width_mm"] == approx(12.0, abs=tube.accuracy["min_width_mm"])
    flat = _flat(tube)
    types = sorted(e["type"] for e in flat.layers["SECTION"])
    assert types == ["circle", "circle"]
    bracket = call("measure.section", model="fixture:bracket", plane="plane:z=4")
    assert bracket.data["area_mm2"] == approx(2400 - 4 * (4 - math.pi) - 25 * math.pi)
    assert round(bracket.data["area_mm2"], 3) == 2318.027
    assert bracket.data["centroid_mm"][0] == approx(-3000 * math.pi / (19072 - 168 * math.pi), rel=1e-9)
    face = call("measure.section", model="fixture:bracket", plane="plane(plate.end)")
    assert face.data["area_mm2"] == approx(bracket.data["area_mm2"])


def test_mesh_polygon_exact_and_flat() -> None:
    """Mesh tube od 12 id 8 (n-gons of the sagitta rule for r 6): area n/2 sin(2 pi / n) (6^2 - 4^2); the flat
    model (layer SECTION, closed polylines in plane coordinates) has the same region area."""
    model, exact = fixture_model("tube", od_mm=12, id_mm=8)
    n = int(exact["segments"])
    res = call("measure.section", model=model, plane="plane:z=5")
    assert res.data["area_mm2"] == approx(n / 2 * math.sin(2 * math.pi / n) * (36 - 16))
    flat = _flat(res)
    assert flat.kind == "flat" and set(flat.layers) == {"SECTION"}
    assert flat.regions("SECTION").area == approx(res.data["area_mm2"], rel=1e-9)
    side = call("measure.section", model="fixture:box", plane="xz")
    assert side.data["area_mm2"] == approx(10 * 30) and side.data["centroid_mm"] == approx([0, 0, 15], abs=1e-12)


@pytest.mark.brep
def test_tilted_cylinder_ellipse_exact() -> None:
    """A cylinder r 5 tilted 30 deg about x, cut by z = 0: an ellipse with semi-axes a = 5 / cos 30 = 5.7735 (along
    y) and b = 5 (along x). Exact values: A = pi a b = 90.690, ixx = int y^2 dA = pi b a^3 / 4 = 755.750, iyy =
    pi a b^3 / 4 = 566.812, ixy 0, width 2 b = 10, perimeter = int_0^2pi sqrt(a^2 sin^2 t + b^2 cos^2 t) dt =
    33.8896 (adaptive quadrature to 1e-13, an independent integral). The section curves are ellipses, not arcs: the
    integrals come from the exact section faces, within the declared rel 1e-9 (a 0.01 mm polyline loses 2e-3)."""
    from build123d import Cylinder, Rot
    from scipy.integrate import quad

    from cad_for_ai.kernel.brep import BrepModel

    a, b = 5.0 / math.cos(math.radians(30.0)), 5.0
    model = BrepModel.from_shape(Rot(30, 0, 0) * Cylinder(5, 40), feature="rod")
    res = call("measure.section", model=model, plane="plane:z=0")
    d, rel = res.data, res.accuracy["rel"]
    assert res.method == "exact_brep" and rel <= 1e-9
    assert d["area_mm2"] == approx(math.pi * a * b, rel=10 * rel)
    assert d["ixx_mm4"] == approx(math.pi * b * a**3 / 4, rel=10 * rel)
    assert d["iyy_mm4"] == approx(math.pi * a * b**3 / 4, rel=10 * rel)
    assert abs(d["ixy_mm4"]) <= res.accuracy["abs_mm4"]
    perimeter = quad(lambda t: math.hypot(a * math.sin(t), b * math.cos(t)), 0.0, 2 * math.pi, epsabs=1e-13)[0]
    assert d["perimeter_mm"] == approx(perimeter, rel=10 * rel)
    assert abs(d["min_width_mm"] - 2 * b) <= res.accuracy["min_width_mm"]


@pytest.mark.brep
def test_width_band_and_empty_or_open() -> None:
    """Sphere r 10 (centre at z 10) at its equator: width 20 within the declared min_width_mm (2 x the 1e-5 mm
    sampling sagitta: an inscribed polygon narrows a width from both sides); the tangent plane z = 0 touches it in
    one point: no section region. A plane missing the bracket (z 0..8) is E_GEOM_EMPTY with a retry through the
    middle (plane:z=4), not an empty section; an open B-rep shell (a box without its top) has no section region:
    E_MODEL_INVALID."""
    from build123d import Box, Shell

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel.brep import BrepModel

    res = call("measure.section", model="fixture:sphere:kernel=brep", plane="plane:z=10")
    assert res.accuracy["min_width_mm"] == 2e-5
    assert abs(res.data["min_width_mm"] - 20.0) <= res.accuracy["min_width_mm"]
    with pytest.raises(CadError) as info:
        call("measure.section", model="fixture:sphere:kernel=brep", plane="plane:z=0")
    assert info.value.code == "E_GEOM_EMPTY"
    with pytest.raises(CadError) as info:
        call("measure.section", model="fixture:bracket", plane="plane:z=100")
    assert info.value.code == "E_GEOM_EMPTY" and info.value.param == "plane"
    assert info.value.retry == {"plane": "plane:z=4"} and "z 0..8" in info.value.msg
    faces = [f for f in Box(10, 10, 10).faces() if f.normal_at().Z < 0.5]
    shell = BrepModel.from_shape(Shell(faces), feature="tray")
    with pytest.raises(CadError) as info:
        call("measure.section", model=shell, plane="plane:z=0")
    assert info.value.code == "E_MODEL_INVALID"


def _lying_pipes():
    """Two pipes d 20 side by side on the plane xy."""
    from build123d import Compound, Cylinder, Pos, Rot

    from cad_for_ai.kernel.brep import BrepModel

    pipe = Cylinder(10, 60) - Cylinder(8, 60)
    lying = [(Pos(x, 0, 10) * Rot(90, 0, 0) * pipe).solids()[0] for x in (0, 20)]
    return BrepModel.from_shape(Compound(lying), feature="pipes")


@pytest.mark.brep
@pytest.mark.parametrize("plane", ["xy", "plane:z=20"])
def test_a_plane_that_only_touches_two_pipes(plane: str) -> None:
    """Two pipes d 20 lie on the plane xy side by side: there is no section at their lowest and highest line, but an error
    that names a plane through them. Half way up there are the walls: four strips 2 x 60."""
    from cad_for_ai.core.errors import CadError

    with pytest.raises(CadError) as info:
        call("measure.section", model=_lying_pipes(), plane=plane)
    assert info.value.code == "E_GEOM_EMPTY" and info.value.param == "plane"
    assert info.value.retry == {"plane": "plane:z=10"} and "z 0..20" in info.value.msg
    d = call("measure.section", model=_lying_pipes(), plane="plane:z=10").data
    assert d["area_mm2"] == approx(480.0) and d["holes"] == 0


@pytest.mark.brep
def test_through_the_axis_of_a_notch() -> None:
    """A wedge with a round notch r 6 in its side, cut through the axis of the notch: 2.9625 x 5.0875 mm. The kernel finds
    nothing exactly there. With a leg 4 x 3 of the same body in that plane it found the leg alone, without a word."""
    from build123d import Box, Cylinder, Pos, Wedge

    from cad_for_ai.kernel.brep import BrepModel

    notched = Wedge(10.5, 10, 5.5, 2.625, 1.375, 5.25, 5.5) - Pos(4.5, -2, -2) * Cylinder(6, 10)
    legged = notched + Pos(9, 6, 0.5) * Box(22, 4, 3) + Pos(18, 0, 0.5) * Box(4, 16, 3)
    for part, more, regions in ((notched, 0.0, 1), (legged, 12.0, 2)):
        res = call("measure.section", model=BrepModel.from_shape(part, feature="part"), plane="plane:y=-2")
        assert res.data["area_mm2"] == approx(2.9625 * 5.0875 + more, rel=1e-6)
        assert (res.data["regions"], res.data["holes"]) == (regions, 0) and f"in {regions} region" in res.summary


@pytest.mark.brep
@pytest.mark.parametrize(
    ("size", "length", "cuts"),
    [
        ("M3", 4, {"plane:x=1.455": (14.558, 9), "plane:x=-1.455": (14.557, 9)}),
        ("M4", 5, {"plane:y=-1.6": (31.534, 8), "plane:x=1.94": (24.264, 9)}),
    ],
)
def test_lengthwise_through_the_crests_of_a_screw(size: str, length: float, cuts: dict) -> None:
    """A screw with a modelled thread, cut so far beside its axis that the head and the crests of the thread are left: every
    crest counts, on both sides of the axis. The values are those of a mesh of the screw within 0.002 mm of the thread. The
    kernel denies that there is material in some of the crests, so they were missing, or the section was refused."""
    screw = call("std.screw", size=size, length_mm=length, kernel="brep", thread="modelled").models["out"]
    for plane, (area, regions) in cuts.items():
        d = call("measure.section", model=screw, plane=plane).data
        assert d["area_mm2"] == approx(area, rel=2e-3) and (d["regions"], d["holes"]) == (regions, 0), plane


@pytest.mark.brep
@pytest.mark.parametrize(("radius", "wave", "waves"), [(25, 1, 24), (30, 0.6, 36)])
def test_half_way_up_a_knob_with_a_wavy_grip(radius: float, wave: float, waves: int) -> None:
    """A knob whose grip is one closed spline, cut half way up: the area of the sketch that it was extruded from. The kernel draws
    the cut through such a wall as a curve that is good to about 0.001 mm, which is no sign that a piece is missing."""
    points = []
    for t in (2 * math.pi * k / (6 * waves) for k in range(6 * waves)):
        r = radius + wave * math.cos(waves * t)
        points.append((r * math.cos(t), r * math.sin(t)))
    grip = call("sketch.spline_fit", points_mm=points, closed=True, feature="grip").models["out"]
    knob = call("part.extrude", profile=grip, distance_mm=8, feature="knob").models["out"]
    d = call("measure.section", model=knob, plane="plane:z=4").data
    assert d["area_mm2"] == approx(call("sketch.info", sketch=grip).data["area_mm2"], rel=1e-3)
    assert (d["regions"], d["holes"]) == (1, 0)


def test_a_thin_pad_on_a_board() -> None:
    """A round copper pad r 10, 0.035 mm thick, on a board 60 x 40 (meshes): in the pad and at its top there is the pad alone,
    at the top of the board the board."""
    board = call("mesh.primitive", shape="box", size_mm=[60, 40, 1.6], center=False).models["out"]
    pad = call("mesh.primitive", shape="cylinder", r_mm=10, h_mm=0.035, center=False, segments=128).models["out"]
    pad = call("model.transform", model=pad, translate_mm=[30, 20, 1.6]).models["out"]
    model = call("mesh.boolean", a=board, b=pad, op="union").models["out"]
    disc = 64 * 100 * math.sin(2 * math.pi / 128)
    for z, area in ((1.6175, disc), (1.635, disc), (1.6, 2400.0)):
        d = call("measure.section", model=model, plane=f"plane:z={z}").data
        assert d["area_mm2"] == approx(area) and (d["regions"], d["holes"]) == (1, 0)


@pytest.mark.brep
@pytest.mark.parametrize("fmt", ["stl", "obj"])
def test_a_turned_part_from_a_file(fmt: str) -> None:
    """A plate 60 x 40 with a boss, turned, written and read again, cut in the plane of the plate's top. An STL file rounds its
    corners to float32: the area is still 2400, and the accuracy says what the rounding may change. The numbers of an OBJ
    file are fine enough to change nothing."""
    from build123d import Box, Cylinder, Pos, Rot

    from cad_for_ai.kernel.brep import BrepModel

    part = Rot(20, 35, 10) * (Box(60, 40, 8) + Pos(12, -4, 10) * Cylinder(10, 12))
    mesh = BrepModel.from_shape(part, feature="plate").tessellate(0.01, 5.0)
    call("io.write", model=mesh, path=f"out/turned.{fmt}", sidecar=False)
    model = call("io.read", path=f"out/turned.{fmt}", units="mm").models["out"]
    faces = [model.face_props(label) for label in model.label_groups()]
    (top,) = [f for f in faces if f.type == "plane" and abs(f.area_mm2 - (2400 - 100 * math.pi)) < 1]
    res = call("measure.section", model=model, plane=f"plane({top.name})")
    assert res.data["area_mm2"] == approx(2400.0, rel=1e-6) and (res.data["regions"], res.data["holes"]) == (1, 0)
    assert res.data["perimeter_mm"] == approx(200.0, rel=1e-6)
    if fmt == "stl":
        assert abs(res.data["area_mm2"] - 2400) < res.accuracy["abs_mm2"] < 0.01
        assert res.accuracy["abs_mm4"] > 1e-7 * (res.data["ixx_mm4"] + res.data["iyy_mm4"])
    else:
        assert "abs_mm2" not in res.accuracy or res.accuracy["abs_mm2"] < 1e-6


@pytest.mark.brep
@pytest.mark.parametrize("kernel", ["brep", "mesh"])
def test_at_an_inner_step(kernel: str) -> None:
    """Plate 60 x 40 x 6 with a pocket 20 x 14 x 3 beside its middle, cut at the pocket's floor: the floor lies in the
    plane and belongs to the section, so it is the full rectangle: A 2400, perimeter 200, one region without a hole,
    ixx 60 x 40^3 / 12 = 320000, iyy 40 x 60^3 / 12 = 720000. 0.01 mm above the floor the pocket is a hole."""
    from build123d import Box, Pos

    from cad_for_ai.kernel.brep import BrepModel

    model = BrepModel.from_shape(Box(60, 40, 6) - Pos(5, -3, 1.5) * Box(20, 14, 3), feature="plate")
    model = model if kernel == "brep" else model.tessellate(0.01, 2.0)
    res = call("measure.section", model=model, plane="plane:z=0")
    d = res.data
    assert (d["area_mm2"], d["perimeter_mm"]) == approx((2400.0, 200.0)) and (d["regions"], d["holes"]) == (1, 0)
    assert (d["ixx_mm4"], d["iyy_mm4"], d["min_width_mm"]) == approx((320000.0, 720000.0, 40.0), rel=1e-6)
    assert d["centroid_mm"] == approx([0.0, 0.0, 0.0], abs=1e-9)
    assert res.summary == "section 2400 mm2 in 1 region, ixx 320000, iyy 720000 mm4"
    (outline,) = _flat(res).layers["SECTION"]
    assert outline["type"] == "polyline" and (kernel == "mesh" or len(outline["pts"]) == 4)
    above = call("measure.section", model=model, plane="plane:z=0.01").data
    assert (above["area_mm2"], above["perimeter_mm"], above["holes"]) == approx((2400.0 - 280.0, 200.0 + 68.0, 1))


@pytest.mark.brep
@pytest.mark.parametrize("kernel", ["brep", "mesh"])
def test_two_blocks_in_contact(kernel: str) -> None:
    """Two blocks 20 x 30 on top of each other, cut where they touch: one area of 600 with ixx 20 x 30^3 / 12 = 45000,
    not twice that. A block 10 x 12 on a block 20 x 30: the contact is part of the larger face (600 again)."""
    from build123d import Box, Compound, Pos

    from cad_for_ai.kernel.brep import BrepModel

    low = Pos(0, 0, 5) * Box(20, 30, 10)
    for top in (Pos(0, 0, 15) * Box(20, 30, 10), Pos(2, -3, 15) * Box(10, 12, 10)):
        model = BrepModel.from_shape(Compound([low, top]), feature="blocks")
        model = model if kernel == "brep" else model.tessellate(0.01, 2.0)
        d = call("measure.section", model=model, plane="plane:z=10").data
        assert (d["area_mm2"], d["perimeter_mm"]) == approx((600.0, 100.0)) and (d["regions"], d["holes"]) == (1, 0)
        assert (d["ixx_mm4"], d["iyy_mm4"]) == approx((45000.0, 20000.0), rel=1e-6)


@pytest.mark.brep
def test_two_blocks_side_by_side_from_an_stl_file() -> None:
    """Two blocks 20 x 20 that share 15 mm of a side, turned by 20 degrees, written to one STL file and read as two bodies: one
    region with the outline of both, 160 - 2 x 15 mm, that can be extruded. The rounding of the file leaves a slit between them,
    which made the perimeter 141.7 mm and the outline unfit."""
    from build123d import Box, Compound, Pos, Rot

    from cad_for_ai.kernel.brep import BrepModel

    pair = Compound([block.solids()[0] for block in (Box(20, 20, 10), Pos(20, 5, 0) * Box(20, 20, 10))])
    mesh = BrepModel.from_shape(Pos(12.3, -4.5, 6.7) * Rot(0, 0, 20) * pair, feature="pair").tessellate(0.01, 5.0)
    call("io.write", model=mesh, path="out/pair.stl", sidecar=False)
    model = call("io.read", path="out/pair.stl", units="mm").models["out"]
    res = call("measure.section", model=model, plane="plane:z=6.7")
    assert (res.data["area_mm2"], res.data["perimeter_mm"]) == approx((800.0, 130.0), rel=1e-6)
    assert (res.data["regions"], res.data["holes"]) == (1, 0) and res.accuracy["abs_mm2"] < 1e-3
    outline = call("sketch.from_section", model=model, plane="plane:z=6.7").models["out"]
    assert call("part.extrude", profile=outline, distance_mm=1).data["volume_mm3"] == approx(800.0, rel=1e-6)


@pytest.mark.brep
def test_a_plane_that_touches_a_wall() -> None:
    """A block 40 x 20 x 10 with a hole r 5, through or blind, cut by the plane y = 5 that touches its wall: the line of
    contact has no width, so the section is the full 40 x 10 rectangle with a perimeter of 100 mm."""
    from build123d import Box, Cylinder, Pos

    from cad_for_ai.kernel.brep import BrepModel

    for hole in (Cylinder(5, 10), Pos(-6, 0, 3) * Cylinder(5, 4)):
        model = BrepModel.from_shape(Box(40, 20, 10) - hole, feature="block")
        d = call("measure.section", model=model, plane="plane:y=5").data
        assert (d["area_mm2"], d["perimeter_mm"]) == approx((400.0, 100.0)) and (d["regions"], d["holes"]) == (1, 0)
