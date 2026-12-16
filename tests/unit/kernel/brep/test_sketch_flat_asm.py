"""Sketch, flat and assembly models (ARCHITECTURE.md 4.10.5): profiles with holes and normalised orientation,
CrossSection via even_odd, true-arc B-rep faces, nearest-edge labels; flat regions; assembly forward kinematics with
couplings, unit strings and conflicts; save/load round trips of each kind."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError


def _plate_sketch(**kw: Any) -> Any:
    """A 60 x 40 rectangle (e0..e3, drawn clockwise) with a r5 circle at (15, 0) (e4)."""
    from cad_for_ai.kernel.sketch import SketchModel

    return SketchModel(
        entities=[
            {"id": "e0", "type": "line", "p0": [-30, -20], "p1": [-30, 20]},
            {"id": "e1", "type": "line", "p0": [-30, 20], "p1": [30, 20]},
            {"id": "e2", "type": "line", "p0": [30, -20], "p1": [30, 20]},  # reversed on purpose
            {"id": "e3", "type": "line", "p0": [30, -20], "p1": [-30, -20]},
            {"id": "e4", "type": "circle", "c": [15, 0], "r": 5},
            {"id": "e5", "type": "point", "p": [0, 0]},
        ],
        **kw,
    )


def test_profiles_resolve_holes_and_orientation() -> None:
    """One profile: the rectangle (CCW after normalisation) with the circle as a hole (CW); area 2400 - P(n, 5)
    for the n-gon the arcs are discretised to (sagitta 0.01 mm), within the sagitta of the exact 2400 - 25 pi."""
    sk = _plate_sketch()
    profiles = sk.profiles()
    assert len(profiles) == 1
    p = profiles[0]
    assert len(p.holes) == 1
    area = lambda q: 0.5 * float(np.dot(q[:, 0], np.roll(q[:, 1], -1)) - np.dot(np.roll(q[:, 0], -1), q[:, 1]))
    assert area(p.outer) == pytest.approx(2400.0, rel=1e-12)
    assert area(p.holes[0]) < 0
    assert p.area_mm2 == pytest.approx(2400 - 25 * math.pi, abs=2 * math.pi * 5 * 0.01)
    assert set(p.edge_ids) == {"e0", "e1", "e2", "e3", "e4"}
    assert len(p.edge_ids) == len(p.outer) + len(p.holes[0])


def test_profile_areas_are_exact_for_arcs_and_circles() -> None:
    """Section 2.5 rule 1 (a sketch is more exact than a mesh): area_mm2 follows the true curves although the loops
    are polylines. The bracket outline (60 x 40, r2 corner arcs) with a d10 hole: 2400 - 4 (4 - pi) - 25 pi =
    2318.0266; a 20 x 20 square with a semicircular r5 notch bulging into it (a concave arc): 400 - 25 pi / 2;
    a circle r5 alone: 25 pi. The polylines themselves keep their discretised (smaller) areas."""
    from cad_for_ai.kernel.sketch import SketchModel

    def arc(eid: str, c: list[float], a0: float, a1: float, r: float = 2.0) -> dict[str, Any]:
        return {"id": eid, "type": "arc", "c": c, "r": r, "a0_deg": a0, "a1_deg": a1}

    def line(eid: str, p0: list[float], p1: list[float]) -> dict[str, Any]:
        return {"id": eid, "type": "line", "p0": p0, "p1": p1}

    bracket = SketchModel(
        entities=[
            line("e0", [-28, -20], [28, -20]),
            arc("e1", [28, -18], -90, 0),
            line("e2", [30, -18], [30, 18]),
            arc("e3", [28, 18], 0, 90),
            line("e4", [28, 20], [-28, 20]),
            arc("e5", [-28, 18], 90, 180),
            line("e6", [-30, 18], [-30, -18]),
            arc("e7", [-28, -18], 180, 270),
            {"id": "e8", "type": "circle", "c": [15, 0], "r": 5},
        ]
    )
    (p,) = bracket.profiles()
    assert p.area_mm2 == pytest.approx(2400 - 4 * (4 - math.pi) - 25 * math.pi, rel=1e-12)
    notched = SketchModel(
        entities=[
            line("e0", [0, 0], [5, 0]),
            arc("e1", [10, 0], 0, 180, r=5.0),  # from (15, 0) over (10, 5) to (5, 0): into the square
            line("e2", [15, 0], [20, 0]),
            line("e3", [20, 0], [20, 20]),
            line("e4", [20, 20], [0, 20]),
            line("e5", [0, 20], [0, 0]),
        ]
    )
    (q,) = notched.profiles()
    assert q.area_mm2 == pytest.approx(400 - 25 * math.pi / 2, rel=1e-12)
    circle = SketchModel(entities=[{"id": "e0", "type": "circle", "c": [0, 0], "r": 5}])
    (c,) = circle.profiles()
    assert c.area_mm2 == pytest.approx(25 * math.pi, rel=1e-12)
    polyline = 0.5 * float(
        np.dot(c.outer[:, 0], np.roll(c.outer[:, 1], -1)) - np.dot(np.roll(c.outer[:, 0], -1), c.outer[:, 1])
    )
    assert polyline < c.area_mm2


def test_cross_section_uses_even_odd() -> None:
    """to_cross_section keeps the hole whatever the loop orientation (even-odd fill) and an open outline is
    E_GEOM_EMPTY."""
    from cad_for_ai.kernel.sketch import SketchModel

    cs = _plate_sketch().to_cross_section(0.01)
    assert cs.area() == pytest.approx(2400 - 25 * math.pi, abs=2 * math.pi * 5 * 0.01)
    open_sk = SketchModel(entities=[{"id": "e0", "type": "line", "p0": [0, 0], "p1": [1, 0]}])
    with pytest.raises(CadError) as err:
        open_sk.to_cross_section(0.01)
    assert err.value.code == "E_GEOM_EMPTY"


@pytest.mark.brep
def test_to_faces_has_true_arcs_on_the_sketch_plane() -> None:
    """The B-rep face of the plate sketch has the exact area 2400 - 25 pi; on the plane z = 5 (normal +z) it lies
    at z = 5; arcs given as a0/a1 become circular edges."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    from cad_for_ai.kernel.sketch import SketchModel

    faces = _plate_sketch(plane=((0, 0, 5), (1, 0, 0), (0, 0, 1))).to_faces()
    assert len(faces) == 1
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(faces[0].wrapped, props)
    assert props.Mass() == pytest.approx(2400 - 25 * math.pi, rel=1e-12)
    assert props.CentreOfMass().Z() == pytest.approx(5.0, abs=1e-12)
    slot = SketchModel(
        entities=[
            {"id": "e0", "type": "line", "p0": [0, -5], "p1": [20, -5]},
            {"id": "e1", "type": "arc", "c": [20, 0], "r": 5, "a0_deg": -90, "a1_deg": 90},
            {"id": "e2", "type": "line", "p0": [20, 5], "p1": [0, 5]},
            {"id": "e3", "type": "arc", "c": [0, 0], "r": 5, "a0_deg": 90, "a1_deg": 270},
        ]
    )
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(slot.to_faces()[0].wrapped, props)
    assert props.Mass() == pytest.approx(200 + 25 * math.pi, rel=1e-12)


def test_edge_of_labels_points_by_nearest_entity() -> None:
    """edge_of returns the nearest sketch entity id per point."""
    ids = _plate_sketch().edge_of(np.array([[-30, 0], [0, 20], [30, 1], [0, -20], [20, 0], [15, 4.9]]))
    assert list(ids) == ["e0", "e1", "e2", "e3", "e4", "e4"]


def test_sketch_storage_hash_and_bbox(tmp_path: Path) -> None:
    """save/load keeps the entities and the version hash; bbox is in model space (plane origin + x_dir)."""
    from cad_for_ai.kernel.sketch import SketchModel

    sk = _plate_sketch(plane=((0, 0, 5), (0, 1, 0), (0, 0, 1)))
    lo, hi = sk.bbox()
    assert lo == pytest.approx((-20, -30, 5)) and hi == pytest.approx((20, 30, 5))
    sk.save(tmp_path / "s")
    back = SketchModel.load(tmp_path / "s")
    assert back.version_hash() == sk.version_hash()
    assert [dict(e) for e in back.entities] == [dict(e) for e in sk.entities]
    with pytest.raises(CadError):
        SketchModel(entities=[{"id": "x", "type": "point", "p": [0, 0]}])


def test_flat_regions_even_odd_and_storage(tmp_path: Path) -> None:
    """regions(CUT) of a 60 x 40 outline with a r10 hole circle and a r4 island inside it (even-odd):
    2400 - P(n10, 10) + P(n4, 4) for the inscribed n-gons the circles are discretised to, n = ceil(2 pi / (2 acos(1 -
    0.01 / r))) (sagitta 0.01 mm), P(n, r) = n/2 r^2 sin(2 pi / n)."""
    pytest.importorskip("shapely")
    from cad_for_ai.kernel.flat import FlatModel

    flat = FlatModel(
        layers={
            "CUT": [
                {"id": "e0", "type": "polyline", "pts": [[-30, -20], [30, -20], [30, 20], [-30, 20]], "closed": True},
                {"id": "e1", "type": "circle", "c": [0, 0], "r": 10},
                {"id": "e2", "type": "circle", "c": [0, 0], "r": 4},
            ],
            "DIM": [{"id": "e0", "type": "dim", "p0": [-30, -25], "p1": [30, -25], "value_mm": 60}],
        }
    )
    region = flat.regions("CUT")

    def polygon(r: float) -> float:
        n = math.ceil(360.0 / (2 * math.degrees(math.acos(1 - 0.01 / r))))
        return n / 2 * r * r * math.sin(2 * math.pi / n)

    assert region.area == pytest.approx(2400 - polygon(10) + polygon(4), rel=1e-9)
    assert abs(region.area - (2400 - 84 * math.pi)) < 2 * math.pi * (10 + 4) * 0.01  # within the sagitta bound
    assert flat.regions("DIM").is_empty
    lo, hi = flat.bbox()
    assert lo == (-30.0, -25.0, 0.0) and hi == (30.0, 20.0, 0.0)
    flat.save(tmp_path / "f")
    assert FlatModel.load(tmp_path / "f").version_hash() == flat.version_hash()
    with pytest.raises(CadError):
        FlatModel(layers={"cut": []})
    with pytest.raises(CadError):
        flat.regions("HATCH")


def _arm() -> Any:
    """base (fixed root), arm on a revolute hinge about +z through (10, 0, 0), slider on a prismatic joint along +x
    on the arm, a gear coupled to the hinge with ratio -2 and a rack coupled to the gear at pi m z / 360 mm/deg."""
    from cad_for_ai.kernel.asm import AsmModel, Coupling, Joint, PartRef

    parts = {n: PartRef(f"{i:064x}", f"{n}@v1") for i, n in enumerate(["base", "arm", "slider", "gear", "rack"], 1)}
    return AsmModel(
        parts=parts,
        joints=(
            Joint("hinge", "revolute", "base", "arm", (10.0, 0.0, 0.0), (0.0, 0.0, 1.0), (-90.0, 90.0)),
            Joint("slide", "prismatic", "arm", "slider", (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 50.0)),
            Joint("spin", "revolute", "base", "gear", (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
            Joint("travel", "prismatic", "base", "rack", (0.0, 0.0, 0.0), (1.0, 0.0, 0.0)),
        ),
        couplings=(Coupling("hinge", "spin", -2.0), Coupling("spin", "travel", math.pi * 2 * 20 / 360)),
    )


def test_assembly_forward_kinematics() -> None:
    """Hinge 90 deg about +z through (10, 0, 0) maps the arm's origin to (10, -10, 0); the slider 5 mm along the
    arm's x follows the arm (+5 along +y after the turn); couplings: spin = -2 x 30 = -60 deg, rack travel per pinion
    turn pi m z = 125.664 mm (m 2, z 20)."""
    asm = _arm()
    pose = asm.pose({"hinge": 90, "slide": "5 mm"})
    assert pose["arm"][:3, 3] == pytest.approx([10.0, -10.0, 0.0], abs=1e-12)
    assert pose["slider"][:3, 3] == pytest.approx([10.0, -5.0, 0.0], abs=1e-12)
    values = asm.joint_values({"hinge": "30deg"})
    assert values["spin"] == pytest.approx(-60.0)
    assert values["travel"] == pytest.approx(-60 * math.pi * 40 / 360)
    assert 360 * math.pi * 40 / 360 == pytest.approx(125.664, abs=1e-3)
    home = asm.pose({})
    assert all(np.allclose(m, np.eye(4)) for m in home.values())


def test_assembly_pose_errors() -> None:
    """'30deg' on a prismatic joint is E_UNIT_DIMENSION; a value for a driven joint E_PARAM_CONFLICT; outside the
    range E_PARAM_RANGE; an unknown joint E_PARAM_UNKNOWN; a second parent joint E_MODEL_INVALID."""
    from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef

    asm = _arm()
    for values, code in (
        ({"slide": "30deg"}, "E_UNIT_DIMENSION"),
        ({"spin": 10}, "E_PARAM_CONFLICT"),
        ({"hinge": 120}, "E_PARAM_RANGE"),
        ({"hinje": 1}, "E_PARAM_UNKNOWN"),
    ):
        with pytest.raises(CadError) as err:
            asm.pose(values)
        assert err.value.code == code
    with pytest.raises(CadError) as err:
        AsmModel(
            parts={"a": PartRef("1", "a"), "b": PartRef("2", "b"), "c": PartRef("3", "c")},
            joints=(Joint("j1", "fixed", "a", "c", (0, 0, 0)), Joint("j2", "fixed", "b", "c", (0, 0, 0))),
        )
    assert err.value.code == "E_MODEL_INVALID"


def test_assembly_storage_and_bbox(tmp_path: Path) -> None:
    """save/load keeps parts, placements, joints and couplings (same hash); bbox places the part boxes at the
    pose: two 10 mm cubes, the second at x + 20, span x -5..25."""
    from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef
    from cad_for_ai.kernel.fixtures import get_fixture

    asm = _arm()
    asm.save(tmp_path / "a")
    back = AsmModel.load(tmp_path / "a")
    assert back.version_hash() == asm.version_hash()
    assert back.joints == asm.joints and back.couplings == asm.couplings
    cube, _ = get_fixture("cube")
    m = np.eye(4)
    m[0, 3] = 20
    two = AsmModel(
        parts={"a": PartRef(cube.version_hash(), "cube"), "b": PartRef(cube.version_hash(), "cube")},
        placements={"b": m},
        joints=(Joint("j", "fixed", "a", "b", (0, 0, 0)),),
    ).with_parts({"a": cube, "b": cube})
    lo, hi = two.bbox()
    assert lo == pytest.approx((-5, -5, 0)) and hi == pytest.approx((25, 5, 10))
    assert Joint.from_dict(Joint("h", "revolute", "a", "b", (1, 2, 3), (0, 0, 2), (0, 90), 10).to_dict()) == Joint(
        "h", "revolute", "a", "b", (1, 2, 3), (0, 0, 1), (0, 90), 10
    )


def test_rotated_scan_includes_the_last_chunk_and_empty_geometry_keeps_its_error() -> None:
    from cad_for_ai.kernel.asm import AsmModel, PartRef
    from cad_for_ai.kernel.pointcloud import PointCloudModel
    from cad_for_ai.kernel.surface import SurfaceModel

    def assembly(part):
        frame = np.array([[0.8, -0.6, 0, 10], [0.6, 0.8, 0, 3], [0, 0, 1, 0], [0, 0, 0, 1]])
        return AsmModel(parts={"scan": PartRef(part.version_hash(), "scan")}, placements={"scan": frame}).with_parts(
            {"scan": part}
        )

    points = np.zeros((65537, 3))
    points[0] = [10, 0, 0]
    points[-1] = [0, 5, 1]
    lo, hi = assembly(PointCloudModel(points=points)).bbox()
    assert lo == pytest.approx((7, 3, 0))
    assert hi == pytest.approx((18, 9, 1))
    empty = points[:0]
    for part in (PointCloudModel(points=empty), SurfaceModel(verts=empty, tris=np.empty((0, 3), dtype=np.uint32))):
        with pytest.raises(CadError) as err:
            assembly(part).bbox()
        assert err.value.code == "E_GEOM_EMPTY"


@pytest.mark.brep
def test_rotated_cylinder_has_no_empty_corner_allowance() -> None:
    """A circular profile stays 10 mm across when spun about its own axis."""
    from cad_for_ai.kernel.asm import AsmModel, PartRef
    from cad_for_ai.kernel.fixtures import get_fixture

    cylinder, _ = get_fixture("cylinder", kernel="brep")
    frame = np.array([[0.8, -0.6, 0, 12], [0.6, 0.8, 0, -4], [0, 0, 1, 3], [0, 0, 0, 1]])
    assembly = AsmModel(
        parts={"rotor": PartRef(cylinder.version_hash(), "rotor")},
        placements={"rotor": frame},
    ).with_parts({"rotor": cylinder})
    lo, hi = assembly.bbox()
    assert lo == pytest.approx((7, -9, 3), abs=1e-6)
    assert hi == pytest.approx((17, 1, 23), abs=1e-6)
    # Measuring the placed shape must leave the reusable source at its own origin.
    assert cylinder.bbox()[0] == pytest.approx((-5, -5, 0), abs=1e-6)


def test_attached_parts_survive_evolve_and_missing_parts_are_model_load_errors() -> None:
    """Part models attached with with_parts() stay attached in every evolve() copy (kernel.carry makes one), so
    bbox and part-qualified selection keep working: a 10 mm cube and the cylinder r 5 h 20 span (-5, -5, 0) to
    (5, 5, 20). A part neither attached nor saved in the workspace is E_MODEL_LOAD, as part_model() documents; a
    changed PartRef drops the attached model of that part only."""
    from cad_for_ai.kernel.asm import AsmModel, PartRef
    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.select import select

    cube, _ = get_fixture("cube")
    cyl, _ = get_fixture("cylinder")
    parts = {"base": PartRef(cube.version_hash(), "base@v1"), "lid": PartRef(cyl.version_hash(), "lid@v1")}
    asm = AsmModel(parts=parts).with_parts({"base": cube, "lid": cyl})
    tagged = asm.evolve(tags={"grip": "lid/cylinder.top"})
    lo, hi = tagged.bbox()
    assert lo == pytest.approx((-5, -5, 0)) and hi == pytest.approx((5, 5, 20))
    assert select(tagged, "cylinder.top", qual="lid").names == ("cylinder.top",)
    assert tagged.part_model("lid") is cyl
    swapped = asm.evolve(parts={**parts, "lid": PartRef("0" * 64, "lid@v2")})
    assert swapped.part_model("base") is cube
    with pytest.raises(CadError) as err:
        swapped.part_model("lid")
    assert err.value.code == "E_MODEL_LOAD"
    with pytest.raises(CadError) as err:
        AsmModel(parts=parts).part_model("base")
    assert err.value.code == "E_MODEL_LOAD" and "with_parts" in (err.value.fix or "")
