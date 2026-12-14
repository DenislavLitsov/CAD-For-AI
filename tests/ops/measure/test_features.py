"""measure.features acceptance: the plate with four d5 holes (mesh and B-rep), the test block
(holes, a counterbore, fillets, a pocket, a boss, a rib, a slot) on the B-rep and its tessellation, a blind drilled
hole, a countersink and a chamfer, kinds, and a closed void that is no pocket."""

from __future__ import annotations

import math

import manifold3d as m3d
import pytest

import cad_for_ai
from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.ops.measure import features as _features  # noqa: F401 - registers measure.features
from cad_for_ai.testing import approx, call, envelope


def _records(res: object, kind: str) -> list[dict[str, object]]:
    table = res.data[kind]  # type: ignore[attr-defined]
    return [dict(zip(table["cols"], row)) for row in table["rows"]]


def test_plate_four_holes_mesh() -> None:
    """fixture:plate_holes (mesh): four through holes of d 5 in an 80 x 20 x 5 plate. The hole walls are label groups
    whose vertices lie on the circle r 2.5, so the cylinder fit gives d = 5.000 exactly; depth = plate thickness 5;
    a 5.0 hole is the tap drill of M6 (6 - pitch 1.0, ISO 261 coarse)."""
    res = call("measure.features", model="fixture:plate_holes")
    holes = _records(res, "holes")
    assert res.data["counts"]["holes"] == 4 and len(holes) == 4
    assert [h["ref"] for h in holes] == [f"hole.wall[{k}]" for k in range(4)]
    for h in holes:
        assert h["d_mm"] == approx(5.0, abs=1e-9) and h["depth_mm"] == approx(5.0, abs=1e-9)
        assert h["through"] is True and h["cbore"] is None and h["csk"] is None and h["thread_match"] == "M6"
    assert sum(res.data["counts"].values()) == 4 and res.method == "exact_mesh"


@pytest.mark.brep
def test_plate_four_holes_brep() -> None:
    """The B-rep plate: the same four holes, d 5.000 from the exact cylinders."""
    res = call("measure.features", model="fixture:plate_holes:kernel=brep")
    holes = _records(res, "holes")
    assert len(holes) == 4 and all(h["d_mm"] == approx(5.0, abs=1e-12) and h["through"] for h in holes)
    assert res.method == "exact_brep" and res.summary.startswith("4 holes, 0 fillets")


def _test_block() -> object:
    """A 100 x 60 x 20 block (z 0..20) with r 2 fillets on its four vertical edges; d5 through holes at (-35, 20)
    and (-35, -20), the second counterbored d9 x 4 from the top; a 20 x 10 x 5 pocket centred at (-10, 0) from the
    top; a d10 x 5 boss at (15, 15) on the top; a rib 2 thick (x), 20 long (y), 10 high on the top at x 37..39; a
    through slot 20 x 6 (round ends r 3, centres 14 apart) centred at (12, -18)."""
    from build123d import Align, Axis, Box, Cylinder, Plane, Pos, SlotCenterToCenter, extrude, fillet

    from cad_for_ai.kernel.brep import BrepModel

    al = (Align.CENTER, Align.CENTER, Align.MIN)
    block = fillet(Box(100, 60, 20, align=al).edges().filter_by(Axis.Z), 2)
    block = block - Pos(-35, 20, 0) * Cylinder(2.5, 20, align=al)
    block = block - Pos(-35, -20, 0) * Cylinder(2.5, 20, align=al)
    block = block - Pos(-35, -20, 16) * Cylinder(4.5, 4, align=al)
    block = block - Pos(-10, 0, 15) * Box(20, 10, 5, align=al)
    block = block + Pos(15, 15, 20) * Cylinder(5, 5, align=al)
    block = block + Pos(38, -5, 20) * Box(2, 20, 10, align=al)
    block = block - Pos(12, -18, 0) * extrude(Plane.XY * SlotCenterToCenter(14, 6), 20)
    return BrepModel.from_shape(block, feature="blk")


def _assert_block(res: object, tol: float) -> None:
    assert res.data["counts"] == {  # type: ignore[attr-defined]
        "holes": 2,
        "fillets": 4,
        "chamfers": 0,
        "pockets": 1,
        "bosses": 1,
        "ribs": 1,
        "slots": 1,
    }
    holes = _records(res, "holes")
    assert all(
        h["d_mm"] == approx(5.0, abs=tol) and h["through"] and h["depth_mm"] == approx(20.0, abs=tol) for h in holes
    )
    cbores = [h["cbore"] for h in holes if h["cbore"] is not None]
    assert len(cbores) == 1 and cbores[0] == approx([9.0, 4.0], abs=tol)
    assert all(f["r_mm"] == approx(2.0, abs=tol) and f["convex"] is True for f in _records(res, "fillets"))
    (pocket,) = _records(res, "pockets")
    assert pocket["depth_mm"] == approx(5.0, abs=tol) and pocket["min_width_mm"] == approx(10.0, abs=tol)
    assert len(pocket["refs"]) == 5  # the floor and its four walls
    (boss,) = _records(res, "bosses")
    assert boss["d_mm"] == approx(10.0, abs=tol) and boss["h_mm"] == approx(5.0, abs=tol)
    (rib,) = _records(res, "ribs")
    assert [rib["thickness_mm"], rib["height_mm"], rib["length_mm"]] == approx([2.0, 10.0, 20.0], abs=tol)
    (slot,) = _records(res, "slots")
    assert [slot["width_mm"], slot["length_mm"]] == approx([6.0, 20.0], abs=tol)


@pytest.mark.brep
def test_block_counts_and_sizes() -> None:
    """The test block: exact counts (2 holes, 4 fillets, no chamfer, 1 pocket, 1 boss, 1 rib, 1 slot) and sizes:
    holes d 5 through 20 deep, one counterbore [9, 4]; fillets r 2 convex; pocket depth 20 - 15 = 5 and width 10;
    boss d 10, h 25 - 20 = 5; rib 2 thick, 30 - 20 = 10 high, 20 long; slot 6 wide, 14 + 6 = 20 long. The B-rep is
    exact; its tessellation (labels = face names, every face fitted) gives the same within its declared accuracy."""
    from cad_for_ai.kernel.convert import to_mesh

    model = _test_block()
    cad_for_ai.save(model, "block")
    exact = call("measure.features", model="block")
    assert exact.method == "exact_brep"
    _assert_block(exact, 1e-9)
    cad_for_ai.save(to_mesh(model, tol_mm=0.01, angle_deg=2.0), "block_mesh")
    tess = call("measure.features", model="block_mesh")
    assert tess.method == "tess"
    _assert_block(tess, tess.accuracy["abs_mm"])


@pytest.mark.brep
def test_blind_hole_countersink_and_chamfer() -> None:
    """A 40 x 30 x 10 block with: a blind d6 hole 8 deep from the top with a 118 deg drill point (the point is not
    counted in the depth; no thread matches 6.0); a d4 through hole with a 90 deg countersink of d8 at the top (a
    cone from r 2 to r 4 over 2 mm: half angle 45); a 2 mm x 45 deg chamfer on a top edge: angle 45, width_mm the
    setback 2.000 on the top face (part.chamfer's distance_mm; the bevel face itself is 2 sqrt 2 wide)."""
    from build123d import Align, Axis, Box, Cone, Cylinder, Pos, chamfer

    from cad_for_ai.kernel.brep import BrepModel

    al = (Align.CENTER, Align.CENTER, Align.MIN)
    tip = 3.0 / math.tan(math.radians(59.0))
    blk = Box(40, 30, 10, align=al)
    blk = blk - Pos(-10, 0, 2) * Cylinder(3, 8, align=al) - Pos(-10, 0, 2 - tip) * Cone(0, 3, tip, align=al)
    blk = blk - Pos(10, 0, 0) * Cylinder(2, 10, align=al) - Pos(10, 0, 8) * Cone(2, 4, 2, align=al)
    edge = next(e for e in blk.edges().filter_by(Axis.X) if e.center().Z > 9.9 and e.center().Y > 14)
    cad_for_ai.save(BrepModel.from_shape(chamfer(edge, 2), feature="cb"), "cb")
    res = call("measure.features", model="cb")
    blind, sunk = _records(res, "holes")
    assert blind["d_mm"] == approx(6.0) and blind["depth_mm"] == approx(8.0, abs=1e-9) and blind["through"] is False
    assert blind["thread_match"] is None and blind["csk"] is None
    assert sunk["d_mm"] == approx(4.0) and sunk["through"] is True and sunk["csk"] == approx([8.0, 90.0], abs=1e-9)
    (cham,) = _records(res, "chamfers")
    assert cham["angle_deg"] == approx(45.0, abs=1e-9) and cham["width_mm"] == approx(2.0, abs=1e-9)


def test_kinds_limits_the_tables() -> None:
    """kinds=["holes"] returns the holes table and its count only; so do the strings "holes", "holes,fillets" (two
    tables) and "[holes,fillets]" (a JSON list whose quotes a shell stripped). An unknown kind is a range error
    listing the allowed kinds; near misses ("hole") come back as a retry patch."""
    res = call("measure.features", model="fixture:plate_holes", kinds=["holes"])
    assert sorted(res.data) == ["counts", "holes"] and res.data["counts"] == {"holes": 4}
    assert res.summary == "4 holes"
    assert call("measure.features", model="fixture:plate_holes", kinds="holes").data["counts"] == {"holes": 4}
    for text in ("holes,fillets", "[holes,fillets]"):
        two = call("measure.features", model="fixture:plate_holes", kinds=text)
        assert two.data["counts"] == {"holes": 4, "fillets": 0}, text
    with pytest.raises(CadError) as info:
        call("measure.features", model="fixture:plate_holes", kinds=["holes", "gears"])
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "kinds" and "pockets" in info.value.allowed
    with pytest.raises(CadError) as near:
        call("measure.features", model="fixture:plate_holes", kinds="hole,fillet")
    assert near.value.retry == {"kinds": ["holes", "fillets"]}
    env = envelope("measure.features", model="fixture:plate_holes", kinds="all")
    assert env["data"]["counts"]["holes"] == 4


def test_closed_void_is_no_pocket() -> None:
    """A 20 mm cube with a closed 10 mm cubic void: the void's faces are planes with only concave links, but no wall
    reaches the outside, so there is no pocket (negative control). The same 10 x 10 cutter raised through the top
    opens it: one pocket, floor void.bottom at z 5, walls 20 - 5 = 15 high, 10 wide."""
    outer = MeshModel.from_manifold(m3d.Manifold.cube((20, 20, 20)), feature="box", roles_by_normal=True)
    void = MeshModel.from_manifold(
        m3d.Manifold.cube((10, 10, 10)).translate((5, 5, 5)), feature="void", roles_by_normal=True
    )
    cad_for_ai.save(outer.boolean(void, "cut", feature="cut1"), "hollow")
    assert call("measure.features", model="hollow").data["counts"]["pockets"] == 0
    cutter = MeshModel.from_manifold(
        m3d.Manifold.cube((10, 10, 20)).translate((5, 5, 5)), feature="void", roles_by_normal=True
    )
    cad_for_ai.save(outer.boolean(cutter, "cut", feature="cut1"), "pocketed")
    (pocket,) = _records(call("measure.features", model="pocketed"), "pockets")
    assert pocket["refs"][0] == "void.bottom" and len(pocket["refs"]) == 5
    assert pocket["depth_mm"] == approx(15.0) and pocket["min_width_mm"] == approx(10.0)


@pytest.mark.brep
def test_prism_sides_are_no_chamfers() -> None:
    """A chamfer is a narrow planar bevel replacing the edge between two planar faces. The sides of regular prisms
    (n = 6, 8 and 64, B-rep and mesh) are equally wide, each between two others: none is a chamfer. A d10 shaft with a
    flat links its flat to one cylinder: none. A 20 x 20 x 10 block with 2 mm chamfers on its four vertical edges (an
    octagon of long and short sides): the four short sides are chamfers, 45 deg with the setback 2.000. A 60 x 40 x
    10 plate with a 1 mm chamfer on one top edge and a d5 hole countersunk to d10 (90 deg): one chamfer (45 deg,
    1.000); the top face is none (its countersink link is a circle) and the hole has csk [10, 90]."""
    from build123d import Align, Axis, Box, Cone, Cylinder, Pos, chamfer

    from cad_for_ai.kernel.brep import BrepModel

    for n in (6, 8, 64):
        for kernel in ("brep", "mesh"):
            res = call("measure.features", model=f"fixture:prism:n={n},kernel={kernel}", kinds=["chamfers"])
            assert res.data["counts"]["chamfers"] == 0, (n, kernel)
    al = (Align.CENTER, Align.CENTER, Align.MIN)
    shaft = Cylinder(5, 30, align=al) - Pos(0, 9, 15) * Box(20, 10, 40)
    cad_for_ai.save(BrepModel.from_shape(shaft, feature="dflat"), "dflat")
    assert call("measure.features", model="dflat").data["counts"]["chamfers"] == 0
    octagon = chamfer(Box(20, 20, 10, align=al).edges().filter_by(Axis.Z), 2)
    cad_for_ai.save(BrepModel.from_shape(octagon, feature="oct"), "oct")
    bevels = _records(call("measure.features", model="oct"), "chamfers")
    assert len(bevels) == 4 and all(c["angle_deg"] == approx(45.0) and c["width_mm"] == approx(2.0) for c in bevels)
    mn = (Align.MIN, Align.MIN, Align.MIN)
    plate = Box(60, 40, 10, align=mn) - Pos(50, 10, 0) * Cylinder(2.5, 10, align=al)
    plate = plate - Pos(50, 10, 7.5) * Cone(2.5, 5, 2.5, align=al)
    edge = next(e for e in plate.edges().filter_by(Axis.Y) if e.center().X < 1e-6 and e.center().Z > 9.9)
    cad_for_ai.save(BrepModel.from_shape(chamfer(edge, 1), feature="bev"), "bev")
    res = call("measure.features", model="bev")
    (bevel,) = _records(res, "chamfers")
    assert bevel["angle_deg"] == approx(45.0) and bevel["width_mm"] == approx(1.0)
    (hole,) = _records(res, "holes")
    assert hole["through"] is True and hole["csk"] == approx([10.0, 90.0], abs=1e-9)


@pytest.mark.brep
def test_filleted_pocket_and_rounded_hole_rim() -> None:
    """A 60 x 40 x 20 block with a 30 x 10 x 10 pocket from the top whose four floor edges carry r1 fillets: the floor
    reaches its walls through the fillets (smooth links), so it is one pocket of depth 20 - 10 = 10.000 and width
    10.000 between the walls (not the 8 mm floor), refs the floor and its four walls; the four r1 blends stay fillets
    and no slot is read. A 40 x 40 x 10 plate with a d5 through hole whose top rim carries an r0.5 fillet: the rim is
    a convex blend joined smoothly to the bore, so the hole opens there: through, d 5.000, depth 10.000 (the bore
    itself ends 0.5 below the top)."""
    from build123d import Align, Box, Cylinder, GeomType, Pos, fillet

    from cad_for_ai.kernel.brep import BrepModel

    al = (Align.CENTER, Align.CENTER, Align.MIN)
    blk = Box(60, 40, 20, align=al) - Pos(0, 0, 10) * Box(30, 10, 10, align=al)
    floor = [
        e
        for e in blk.edges()
        if abs(e.center().Z - 10) < 1e-6
        and abs(e.center().X) <= 15 + 1e-6
        and abs(e.center().Y) <= 5 + 1e-6
        and abs(e.start_point().Z - e.end_point().Z) < 1e-9
    ]
    cad_for_ai.save(BrepModel.from_shape(fillet(floor, 1.0), feature="pk"), "pk")
    res = call("measure.features", model="pk")
    (pocket,) = _records(res, "pockets")
    assert pocket["depth_mm"] == approx(10.0, abs=1e-9) and pocket["min_width_mm"] == approx(10.0, abs=1e-9)
    assert len(pocket["refs"]) == 5 and res.data["counts"]["slots"] == 0
    fillets = _records(res, "fillets")
    assert len(fillets) == 4 and all(f["r_mm"] == approx(1.0) and f["convex"] is False for f in fillets)
    plate = Box(40, 40, 10, align=al) - Cylinder(2.5, 10, align=al)
    rim = [e for e in plate.edges() if e.geom_type == GeomType.CIRCLE and e.center().Z > 9.9]
    cad_for_ai.save(BrepModel.from_shape(fillet(rim, 0.5), feature="rim"), "rim")
    (hole,) = _records(call("measure.features", model="rim"), "holes")
    assert hole["through"] is True and hole["d_mm"] == approx(5.0) and hole["depth_mm"] == approx(10.0, abs=1e-9)
