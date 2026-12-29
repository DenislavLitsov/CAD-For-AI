"""Acceptance tests of sketch.from_section (ARCHITECTURE.md 8.3): sections of fixtures with polygon-exact (mesh)
and exact (B-rep, true arcs) areas."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call, fixture_model, polygon


def test_box_mesh() -> None:
    """The 10 x 20 x 30 box cut at z = 15: one 10 x 20 region (200 mm2) on the plane z = 15; a plane above the box
    cuts nothing (E_GEOM_EMPTY, negative control)."""
    res = call("sketch.from_section", model="fixture:box", plane="plane:z=15")
    assert res.data == {"area_mm2": approx(200.0, rel=1e-12), "regions": 1, "holes": 0}
    assert res.models["out"].plane[0] == (0.0, 0.0, 15.0)
    with pytest.raises(CadError) as err:
        call("sketch.from_section", model="fixture:box", plane="plane:z=40")
    assert err.value.code == "E_GEOM_EMPTY"


def test_plate_holes() -> None:
    """fixture:plate_holes (80 x 20 x 5, four d5 holes as n-gons, n from the fixture) cut at mid-thickness: one
    region with 4 holes, area 80 x 20 - 4 P(n, 2.5) (polygon-exact, P = n/2 r^2 sin(2 pi / n))."""
    _model, exact = fixture_model("plate_holes")
    n = int(exact["segments"])
    res = call("sketch.from_section", model="fixture:plate_holes", plane="plane:z=2.5")
    assert res.data["regions"] == 1 and res.data["holes"] == 4
    assert res.data["area_mm2"] == approx(1600 - 4 * polygon(n).area_mm2(2.5), rel=1e-9)


@pytest.mark.brep
def test_brep_arcs() -> None:
    """The B-rep plate_holes at mid-thickness: the exact area 1600 - 4 pi 2.5^2 = 1521.460, and each hole is a true
    circle entity of r 2.5 in the sketch (the arcs of the B-rep section)."""
    res = call("sketch.from_section", model="fixture:plate_holes:kernel=brep", plane="plane:z=2.5")
    assert res.data["area_mm2"] == approx(1600 - 25 * math.pi, rel=1e-9)
    circles = [e for e in res.models["out"].entities if e["type"] == "circle"]
    assert len(circles) == 4 and all(c["r"] == approx(2.5, rel=1e-12) for c in circles)
    assert res.method == "exact_brep"


def _stepped(kernel: str):
    """A plate 60 x 40 x 8 (z -4..4) with a boss d 20 on its top and, beside it, a blind hole d 10 down to z = 1."""
    from build123d import Box, Cylinder, Pos

    from cad_for_ai.kernel.brep import BrepModel

    part = Box(60, 40, 8) + Pos(12, -4, 10) * Cylinder(10, 12) - Pos(-15, 6, 2.5) * Cylinder(5, 3)
    model = BrepModel.from_shape(part, feature="plate")
    return model if kernel == "brep" else model.tessellate(0.01, 5.0)


@pytest.mark.brep
@pytest.mark.parametrize("kernel", ["brep", "mesh"])
@pytest.mark.parametrize(
    ("z", "area", "holes"),
    [(1.0, 2400.0, 0), (4.0, 2400 - 25 * math.pi, 1)],
    ids=["floor of the hole", "foot of the boss"],
)
def test_at_a_step_the_saved_outline_is_whole(kernel: str, z: float, area: float, holes: int) -> None:
    """Cut in the plane of a face, the outline unites both sides: at the floor of the hole it is the full plate, at the
    foot of the boss the plate with the mouth of the hole. The reply states the area of the outline that is
    saved, and that outline can be extruded."""
    tol = 1e-9 if kernel == "brep" else 1e-3
    res = call("sketch.from_section", model=_stepped(kernel), plane=f"plane:z={z}")
    assert res.data == {"area_mm2": approx(area, rel=tol), "regions": 1, "holes": holes}
    saved = call("sketch.info", sketch=res.models["out"]).data
    assert saved["area_mm2"] == approx(res.data["area_mm2"]) and saved["loops"] == 1 + holes
    if kernel == "brep":
        assert [e["type"] for e in res.models["out"].entities] == ["polyline", "circle"][: 1 + holes]
        assert len(res.models["out"].entities[0]["pts"]) == 4
    pad = call("part.extrude", profile=res.models["out"], distance_mm=2)
    assert pad.data["volume_mm3"] == approx(2 * area, rel=max(tol, 1e-6))


@pytest.mark.brep
@pytest.mark.parametrize("kernel", ["brep", "mesh"])
def test_bodies_that_meet_count_once(kernel: str) -> None:
    """A bolt d 10 that fills its hole in a plate 40 x 30 leaves no line in the outline (1200 mm2, no hole), and a second
    plate that lies across the first by 10 x 30 mm adds what lies beside it (30 x 30 more)."""
    from build123d import Box, Compound, Cylinder, Pos

    from cad_for_ai.kernel.brep import BrepModel

    plate = Pos(0, 0, 5) * Box(40, 30, 10) - Pos(6, 2, 5) * Cylinder(5, 10)
    bolt, other = Pos(6, 2, 8) * Cylinder(5, 20), Pos(-30, 0, 5) * Box(40, 30, 10)
    for parts, area in (((plate, bolt), 1200.0), ((plate, bolt, other), 2100.0)):
        model = BrepModel.from_shape(Compound([p.solids()[0] for p in parts]), feature="set")
        model = model if kernel == "brep" else model.tessellate(0.01, 5.0)
        res = call("sketch.from_section", model=model, plane="plane:z=5")
        assert res.data == {"area_mm2": approx(area, rel=1e-5), "regions": 1, "holes": 0}
        pad = call("part.extrude", profile=res.models["out"], distance_mm=1)
        assert pad.data["volume_mm3"] == approx(area, rel=1e-5)


@pytest.mark.brep
@pytest.mark.parametrize("op", ["sketch.from_section", "draw.section"])
def test_a_plane_that_only_touches_two_pipes(op: str) -> None:
    """Two pipes d 20 lie side by side on the plane xy: no outline there and at their highest line, and an error that says so."""
    from build123d import Compound, Cylinder, Pos, Rot

    from cad_for_ai.kernel.brep import BrepModel

    pipe = Cylinder(10, 60) - Cylinder(8, 60)
    lying = Compound([(Pos(x, 0, 10) * Rot(90, 0, 0) * pipe).solids()[0] for x in (0, 20)])
    for plane in ("xy", "plane:z=20"):
        with pytest.raises(CadError) as err:
            call(op, model=BrepModel.from_shape(lying, feature="pipes"), plane=plane)
        assert err.value.code == "E_GEOM_EMPTY" and err.value.param == "plane"


def _read_with_few_digits(part, turn, digits: int, folder):
    """The part in a skew position, read from a STEP file whose numbers end after so many decimals."""
    import re

    from build123d import Pos, Rot, export_step
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform

    from cad_for_ai.kernel.brep import BrepModel

    place = (Pos(12.345678, -4.56789, 6.7891) * Rot(*turn)).wrapped.Transformation()
    turned = BRepBuilderAPI_Transform(part.solids()[0].wrapped, place, True).Shape()  # the turn in every number
    export_step(BrepModel.from_shape(turned, feature="p").b3d(), str(folder / "part.step"))
    head, data = (folder / "part.step").read_text().split("DATA;", 1)
    data = re.sub(r"(?<![#\w'])-?\d+\.\d*(?:E[-+]?\d+)?", lambda m: f"{float(m.group()):.{digits}f}", data)
    (folder / "few.step").write_text(head + "DATA;" + data)
    return call("io.read", path=(folder / "few.step").as_posix(), as_kind="brep").models["out"]


@pytest.mark.brep
@pytest.mark.parametrize("digits", [7, 6, 5, 4, 3])
def test_a_part_from_a_file_with_few_digits(digits: int, tmp_path) -> None:
    """STEP files that hold a turned part with few decimals: its lines and arcs end up to 0.02 mm beside each other. The
    outline of the plate (60 x 40 with corners r 6) is closed all the same in every position, arcs stay arcs, and it can be
    extruded."""
    from build123d import Align, Cylinder, Pos, RectangleRounded, extrude

    base = (Align.CENTER, Align.CENTER, Align.MIN)
    part = extrude(RectangleRounded(60, 40, 6), 8) + Pos(7, -4, 8) * Cylinder(8, 6, align=base)
    area = 2400 - (4 - math.pi) * 36
    for turn in ((20, 35, 10), (48, 305, 274), (178, 162, 161), (274, 34, 10)):
        model = _read_with_few_digits(part, turn, digits, tmp_path)
        faces = [model.face_props(i) for i in range(len(model.faces()))]
        top = min((f for f in faces if f.type == "plane"), key=lambda f: abs(f.area_mm2 - (area - 64 * math.pi)))
        res = call("sketch.from_section", model=model, plane=f"plane({top.name})")
        assert res.data == {"area_mm2": approx(area, rel=2e-4), "regions": 1, "holes": 0}, turn
        arcs = [e["r"] for e in res.models["out"].entities if e["type"] == "arc"]
        assert arcs == [approx(6.0, abs=1e-3)] * 4, turn
        assert call("sketch.info", sketch=res.models["out"]).data["open_ends"] == [], turn
        pad = call("part.extrude", profile=res.models["out"], distance_mm=2)
        assert pad.data["volume_mm3"] == approx(2 * res.data["area_mm2"], rel=1e-6), turn


@pytest.mark.brep
@pytest.mark.parametrize("digits", [7, 6, 5, 4])
def test_two_arcs_from_a_file_with_few_digits(digits: int, tmp_path) -> None:
    """A lens of two arcs r 5 and r 4 without a line between them: their ends miss each other by some of the last digits. The
    saved outline is two arcs that meet, and it can be extruded."""
    from build123d import Box, Cylinder, Pos

    lens = Pos(-1.5, 0, 0) * Cylinder(5, 12) & Pos(3, 0, 0) * Cylinder(4, 12)
    lens = lens - Pos(0, 0, 5) * Box(20, 20, 4)  # its top lies at z = 3
    apart = 4.5
    half5, half4 = (math.acos((apart**2 + r**2 - s**2) / (2 * apart * r)) for r, s in ((5, 4), (4, 5)))
    area = 25 * (half5 - math.sin(2 * half5) / 2) + 16 * (half4 - math.sin(2 * half4) / 2)
    for turn in ((20, 35, 10), (48, 305, 274), (178, 162, 161), (274, 34, 10)):
        model = _read_with_few_digits(lens, turn, digits, tmp_path)
        (top, *_) = [f for f in (model.face_props(i) for i in range(len(model.faces()))) if f.type == "plane"]
        res = call("sketch.from_section", model=model, plane=f"plane({top.name})")
        assert res.data == {"area_mm2": approx(area, rel=2e-3 if digits == 4 else 2e-4), "regions": 1, "holes": 0}, turn
        arcs = sorted(e["r"] for e in res.models["out"].entities if e["type"] == "arc")
        assert arcs == [approx(4, abs=2e-3), approx(5, abs=2e-3)], turn
        pad = call("part.extrude", profile=res.models["out"], distance_mm=2)
        assert pad.data["volume_mm3"] == approx(2 * res.data["area_mm2"], rel=1e-6), turn


@pytest.mark.brep
def test_chords_of_a_curve_are_stated() -> None:
    """A rod r 5 that leans by 60 deg gives an ellipse 5 x 10. The outline holds it as chords within 0.01 mm: the reply
    states the area of these chords, and how far they may be off the true pi x 5 x 10."""
    from build123d import Cylinder, Rot

    from cad_for_ai.kernel.brep import BrepModel

    rod = BrepModel.from_shape(Rot(60, 0, 0) * Cylinder(5, 60), feature="rod")
    res = call("sketch.from_section", model=rod, plane="plane:z=0")
    saved = call("sketch.info", sketch=res.models["out"]).data["area_mm2"]
    assert res.data["area_mm2"] == approx(saved) and saved < 50 * math.pi - 1e-3
    assert 50 * math.pi - saved < res.accuracy["abs_mm2"] < 1.0
    straight = call("sketch.from_section", model="fixture:plate_holes:kernel=brep", plane="plane:z=2.5")
    assert dict(straight.accuracy) == {"rel": 1e-9}


@pytest.mark.brep
@pytest.mark.parametrize(("radius", "wave", "points"), [(20, 4, 60), (2, 0.5, 45)])
def test_a_wavy_spline_outline(radius: float, wave: float, points: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """A disc with 9 waves in its rim, drawn as one spline. Its area is taken from 10,000 points of the drawn curve (a
    polygon that misses less than 1e-5 of it). A quick integration of the face is off by 1.3 % on the large disc, and
    chords that run across the waves add 4.6 % to the small one: the saved outline stays within the stated limit. It does so
    with the first cut. An outline that does not hold its section would send the search through all its other ways."""
    import numpy as np
    from build123d import Edge, Vector, extrude, make_face

    from cad_for_ai.kernel import sections
    from cad_for_ai.kernel.brep import BrepModel

    angles = [2 * math.pi * k / points for k in range(points)]
    radii = [radius + wave * math.cos(9 * t) for t in angles]
    rim = Edge.make_spline([Vector(r * math.cos(t), r * math.sin(t)) for r, t in zip(radii, angles)], periodic=True)
    x, y = np.array([tuple(rim.position_at(k / 10000))[:2] for k in range(10000)]).T
    area = abs(float(x @ np.roll(y, -1) - np.roll(x, -1) @ y)) / 2
    disc = BrepModel.from_shape(extrude(make_face(rim), 5), feature="disc")
    cut, cuts = sections._common, []
    monkeypatch.setattr(sections, "_common", lambda *args: cuts.append(args) or cut(*args))
    res = call("sketch.from_section", model=disc, plane="plane:z=2")
    assert abs(res.data["area_mm2"] - area) < res.accuracy["abs_mm2"] < 0.02 * area and len(cuts) == 1
    assert call("measure.section", model=disc, plane="plane:z=2").data["area_mm2"] == approx(area, rel=1e-5)


@pytest.mark.brep
def test_an_outline_that_misses_a_piece_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """The pieces of a step that are not joined read as a plate with a hole under the boss. Should the kernel ever return
    them like that, there is no reply with one area and an outline with another."""
    from cad_for_ai.kernel import sections

    monkeypatch.setattr(sections, "_united", lambda cuts, *_: [face for cut in cuts for face in cut])
    for op in ("sketch.from_section", "draw.section"):
        with pytest.raises(CadError) as err:
            call(op, model=_stepped("brep"), plane="plane:z=4")
        assert err.value.code == "E_GEOM_OP_FAILED"
        assert "2007.3" in err.value.msg and "2321.46" in err.value.msg  # 2400 - 25 pi, less the 100 pi of the boss


@pytest.mark.brep
def test_what_touches_in_a_point_is_refused_with_a_way_on() -> None:
    """Two holes r 4 that touch in the middle of a plate 40 x 20: 800 - 32 pi mm2. The outline of the exact part would lose
    one of them, so there is an error. Its advice works: measure.section has the numbers, and the mesh has an outline."""
    from build123d import Box, Cylinder, Pos

    from cad_for_ai.kernel.brep import BrepModel

    plate = Box(40, 20, 6) - Pos(-4, 0, 0) * Cylinder(4, 6) - Pos(4, 0, 0) * Cylinder(4, 6)
    model = BrepModel.from_shape(plate, feature="plate")
    for op in ("sketch.from_section", "draw.section"):
        with pytest.raises(CadError) as err:
            call(op, model=model, plane="plane:z=1")
        assert err.value.code == "E_GEOM_OP_FAILED"
        assert "measure.section" in err.value.fix and "model.convert to=mesh" in err.value.fix
    want = 800 - 32 * math.pi
    d = call("measure.section", model=model, plane="plane:z=1").data
    assert (d["area_mm2"], d["regions"], d["holes"]) == (approx(want), 1, 2)
    mesh = call("model.convert", model=model, to="mesh").models["out"]
    assert call("sketch.from_section", model=mesh, plane="plane:z=1").data["area_mm2"] == approx(want, rel=1e-3)


@pytest.mark.brep
@pytest.mark.parametrize("coarse_mm", [1e-7, 1e-5])
@pytest.mark.parametrize("op", ["sketch.from_section", "draw.section", "measure.section"])
def test_an_inside_out_solid_has_no_section(op: str, coarse_mm: float) -> None:
    """A box whose faces point inwards holds all of space but the box: its section was the cutting face with a hole. Beside a
    sound body, and in a part as coarse as one from a file too."""
    from build123d import Box, Compound, Pos
    from OCP.ShapeFix import ShapeFix_ShapeTolerance

    from cad_for_ai.kernel.brep import BrepModel

    box = Box(10, 10, 10).wrapped.Reversed()
    two = Compound([Pos(30, 0, 0) * Box(10, 10, 10), Box(10, 10, 10)])
    two = Compound([two.solids()[0], type(two.solids()[1])(two.solids()[1].wrapped.Reversed())]).wrapped
    for shape in (box, two):
        ShapeFix_ShapeTolerance().LimitTolerance(shape, coarse_mm)
        with pytest.raises(CadError) as err:
            call(op, model=BrepModel.from_shape(shape, feature="box"), plane="plane:z=1")
        assert err.value.code == "E_MODEL_INVALID" and "inside out" in err.value.msg and "part.heal" in err.value.fix


@pytest.mark.parametrize("op", ["sketch.from_section", "draw.section", "measure.section", "check.laser"])
def test_an_agent_is_told_that_a_section_can_fail(op: str) -> None:
    from cad_for_ai.core.registry import active

    assert {"E_GEOM_EMPTY", "E_GEOM_OP_FAILED", "E_MODEL_INVALID"} <= set(active().describe(op).errors)
