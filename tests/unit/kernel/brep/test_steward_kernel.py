"""Kernel issues fixed by the core steward: stored free-edge names are selectable (impl-part/C1) and sketch sides
are named by the entities' edge keys (impl-sketch/C1)."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.kernel.select import select
from cad_for_ai.kernel.sketch import SketchModel, edge_key


@pytest.mark.brep
def test_a_stored_free_edge_name_selects_its_edge() -> None:
    """2.6: free edges of sheet models carry their own name (fl.edge[tip]); 4.9: output refs paste back, so the
    one-operand name selects that edge when no face has the name (impl-part/C1)."""
    from build123d import Box

    from cad_for_ai.kernel.brep import BrepModel

    model = BrepModel.from_shape(Box(10, 10, 2), feature="plate")
    names = model.names.copy()
    names.add_edge("lid.edge[tip]", [3])
    named = model.evolve(names=names)
    assert named.edge_name(3) == "lid.edge[tip]"
    sel = select(named, "lid.edge[tip]")
    assert sel.kind == "edge" and list(sel.ids) == [3]
    faces = select(named, "plate.face")
    assert faces.kind == "face" and len(faces.ids) == 6  # face names still win: every piece of plate.face
    with pytest.raises(Exception) as info:
        select(named, "lid.edge[none]")
    assert getattr(info.value, "code", "") == "E_REF_NOT_FOUND"


def test_sides_are_named_by_edge_keys() -> None:
    """8.3: sketch.rect's edges are n e s w; the entities keep ids e<k> (4.9) and carry the key, which edge_of (the
    side labels of extrusions) and edge_keys return; an entity without a valid key answers with its id."""
    ents = [
        {"id": "e0", "type": "line", "p0": [-5, -5], "p1": [5, -5], "key": "s"},
        {"id": "e1", "type": "line", "p0": [5, -5], "p1": [5, 5], "key": "e"},
        {"id": "e2", "type": "line", "p0": [5, 5], "p1": [-5, 5], "key": "n"},
        {"id": "e3", "type": "line", "p0": [-5, 5], "p1": [-5, -5], "key": "bad key"},
    ]
    sketch = SketchModel(entities=ents)
    assert list(sketch.edge_of(np.array([[0, -5], [5, 0], [0, 5], [-5, 0]]))) == ["s", "e", "n", "e3"]
    assert sketch.edge_keys() == {"e0": "s", "e1": "e", "e2": "n", "e3": "e3"}
    assert edge_key({"id": "e9", "key": "side[x]"}) == "e9" and edge_key({"id": "e9"}) == "e9"
    assert sketch.profiles()[0].area_mm2 == pytest.approx(100.0)


@pytest.mark.brep
def test_an_inside_out_solid_is_reported_and_can_be_turned_outward() -> None:
    """fix-measure-a/C3: a reversed box (faces pointing inwards, BRepGProp volume -1000) is not a valid solid:
    check() reports SOLID_BREP_INSIDE_OUT and inside_out() names its body (measuring ops report it invalid, as
    MeshModel rejects inside-out meshes); outward() turns it outward with W_BREP_REORIENTED, names kept, +1000."""
    from build123d import Box
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    from cad_for_ai.kernel import guards
    from cad_for_ai.kernel.brep import BrepModel

    model = BrepModel.from_shape(Box(10, 10, 10).wrapped.Reversed(), feature="box")
    assert model.inside_out() == [0] and [f.code for f in model.check()] == ["SOLID_BREP_INSIDE_OUT"]
    with guards.collect_warnings() as warned:
        fixed = model.outward()
    assert [w["code"] for w in warned] == ["W_BREP_REORIENTED"]
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(fixed.shape, props)
    assert props.Mass() == pytest.approx(1000.0, rel=1e-9)
    assert fixed.inside_out() == [] and fixed.check() == [] and fixed.names.names() == model.names.names()
    assert fixed.outward() is fixed


@pytest.mark.brep
def test_crossing_loops_fill_even_odd_as_faces() -> None:
    """Two r 5 circles 5 mm apart: to_faces fills them even-odd like to_cross_section (fix-part/C2). Exact area
    2 (25 pi) - 2 lens, lens = 2 r^2 acos(d / 2r) - (d / 2) sqrt(4 r^2 - d^2) = 50 pi / 3 - 2.5 sqrt(75)."""
    import math

    sk = SketchModel(
        entities=[
            {"id": "e0", "type": "circle", "c": [20, 0], "r": 5},
            {"id": "e1", "type": "circle", "c": [25, 0], "r": 5},
        ]
    )
    lens = 50 * math.pi / 3 - 2.5 * math.sqrt(75)
    exact = 50 * math.pi - 2 * lens
    assert sum(f.area for f in sk.to_faces()) == pytest.approx(exact, rel=1e-9)
    assert sk.to_cross_section(0.001).area() == pytest.approx(exact, rel=1e-3)
    nested = SketchModel(
        entities=[
            {"id": "e0", "type": "circle", "c": [0, 0], "r": 10},
            {"id": "e1", "type": "circle", "c": [0, 0], "r": 5},
        ]
    )
    faces = nested.to_faces()
    assert len(faces) == 1 and faces[0].area == pytest.approx(75 * math.pi, rel=1e-9)


@pytest.mark.brep
def test_to_mesh_probes_cheaply_before_meshing_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """impl-measure-a/C1: the size probe runs at 16 x tol and 4 x angle (the count grows at most 16-fold from it),
    so a small curved part is meshed once at full resolution plus one cheap probe, not twice at full cost."""
    from cad_for_ai.kernel import brep as brep_module
    from cad_for_ai.kernel.convert import to_mesh
    from cad_for_ai.testing import fixture_model

    model, _ = fixture_model("sphere", kernel="brep")
    calls: list[tuple[float, float, int]] = []
    real = brep_module._mesh_copy

    def spy(shape: object, tol: float, angle: float) -> object:
        out = real(shape, tol, angle)
        calls.append((tol, angle, out[2]))
        return out

    monkeypatch.setattr(brep_module, "_mesh_copy", spy)
    mesh = to_mesh(model, tol_mm=0.01, angle_deg=2.0)
    assert len(calls) == 2 and calls[0][1] == pytest.approx(8.0) and calls[0][2] * 4 < calls[1][2]
    assert mesh.tris() == pytest.approx(calls[1][2], rel=1e-3)  # the final mesh (welding drops a few slivers)


@pytest.mark.brep
def test_b_rep_sections_carry_their_exact_faces() -> None:
    """fix-measure-a/C2: a cylinder r 5 tilted 30 deg about x, cut by z = 0: the section is an ellipse with semi-axes
    5 / cos 30 and 5, area pi a b = 25 pi / cos 30 = 90.690; Section2D.faces holds the exact face, whose BRepGProp
    area is that value while the loops are polylines."""
    import math

    from build123d import Cylinder, Rot
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.sections import planar_section

    model = BrepModel.from_shape(Rot(30, 0, 0) * Cylinder(5, 40), feature="rod")
    section = planar_section(model, "plane:z=0")
    exact = 25 * math.pi / math.cos(math.radians(30))
    assert len(section.faces) == 1 and section.area_mm2 == pytest.approx(exact, rel=1e-9)
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(section.faces[0], props)
    assert props.Mass() == pytest.approx(exact, rel=1e-9)


def test_the_assembly_fixture_places_and_stores_its_parts(ws: object) -> None:
    """fix-measure-a/C4: fixture:asm_hinge, base 40 x 40 x 10 (pla) and lid 40 x 40 x 4 (petg) on a revolute hinge
    about -y at (-20, 0, 10): V = 16000 + 6400 = 22400; opened 90 deg the lid's corner (20, 0, 0) moves from
    (20, 0, 10) to (-20, 0, 50). Saved to a workspace, the assembly brings its in-memory parts along."""
    from cad_for_ai.core.workspace import Workspace
    from cad_for_ai.testing import fixture_model

    asm, exact = fixture_model("asm_hinge")
    assert exact["volume_mm3"] == pytest.approx(22400.0)
    assert {name: ref.material for name, ref in asm.parts.items()} == {"base": "material:pla", "lid": "material:petg"}
    corner = np.array([20.0, 0.0, 0.0, 1.0])
    assert asm.pose({})["lid"] @ corner == pytest.approx([20.0, 0.0, 10.0, 1.0])
    assert asm.pose({"hinge": "90deg"})["lid"] @ corner == pytest.approx([-20.0, 0.0, 50.0, 1.0], abs=1e-9)
    assert isinstance(ws, Workspace)
    ws.save(asm, "hinged", op="test", result=None)
    loaded = Workspace(ws.root).load("hinged")
    assert loaded.part_model("lid").volume_mm3() == pytest.approx(6400.0)


@pytest.mark.brep
def test_public_b_rep_adjacency_and_shape_lookups() -> None:
    """fix-measure-b/mb-2, impl-part/C2: a 10 x 10 x 10 box has 6 faces, 12 edges and 8 vertices; every edge bounds
    2 faces, every corner joins 3 faces and 3 edges, one body holds the 6 faces, and shapes map back to their ids;
    a loose face (no model) has its props; an edge's polyline runs between its ends; a sketch arc gives one true
    build123d arc edge."""
    import math

    from build123d import Box

    from cad_for_ai.kernel.brep import BrepModel, edge_polyline, face_centroid, face_props
    from cad_for_ai.kernel.sketch import entity_edges

    model = BrepModel.from_shape(Box(10, 10, 10), feature="box")
    assert all(len(set(model.edge_faces(i))) == 2 for i in range(12))
    assert all(len(model.vertex_faces(i)) == 3 and len(model.vertex_edges(i)) == 3 for i in range(8))
    assert model.solid_faces() == [list(range(6))]
    faces, edges, vertices = model.faces(), model.edges(), model.vertices()
    assert [model.face_id(f) for f in faces] == list(range(6))
    assert model.edge_id(edges[7]) == 7 and model.vertex_id(vertices[5]) == 5
    assert model.face_id(Box(1, 1, 1).faces()[0]) == -1  # a face of another shape
    props = face_props(Box(2, 3, 4).faces()[0])
    assert props.type == "plane" and props.area_mm2 in (pytest.approx(6.0), pytest.approx(8.0), pytest.approx(12.0))
    assert face_centroid(faces[0]).shape == (3,)
    line = edge_polyline(edges[0])
    assert len(line) == 2 and math.dist(line[0], line[1]) == pytest.approx(10.0)
    arc = entity_edges({"id": "e0", "type": "arc", "c": [0, 0], "r": 5, "a0_deg": 0, "a1_deg": 90})
    assert len(arc) == 1 and arc[0].length == pytest.approx(2.5 * math.pi, rel=1e-9)
    with pytest.raises(Exception) as info:
        model.edge_faces(12)
    assert getattr(info.value, "code", "") == "E_REF_NOT_FOUND"


def _lines(pairs: list[tuple[tuple[float, float], tuple[float, float]]]) -> list[dict[str, object]]:
    return [{"id": f"e{i}", "type": "line", "p0": list(a), "p1": list(b)} for i, (a, b) in enumerate(pairs)]


def test_branch_points_give_the_faces_of_the_drawing() -> None:
    """impl-sketch/C2: a 10 x 10 square drawn as six lines through (0, -5) and (0, 5) plus the midline: the profiles
    are the drawing's two 50 mm2 faces whatever the entity order (chaining gave one 100 or one 50 loop); without the
    midline the square is one 100 mm2 loop. A bridge to an inner square fills both faces (300 and 100, every face of
    a branched component, as WP-sketch's regions), and a dangling line is reported open."""
    square = [((-5, -5), (0, -5)), ((0, -5), (5, -5)), ((5, -5), (5, 5)), ((5, 5), (0, 5)), ((0, 5), (-5, 5))]
    square.append(((-5, 5), (-5, -5)))
    mid = ((0, -5), (0, 5))
    for pairs in (square + [mid], [mid, *square]):
        sketch = SketchModel(entities=_lines(pairs))
        assert sorted(p.area_mm2 for p in sketch.profiles()) == pytest.approx([50.0, 50.0])
    assert [p.area_mm2 for p in SketchModel(entities=_lines(square)).profiles()] == pytest.approx([100.0])
    outer = [((-10, -10), (10, -10)), ((10, -10), (10, 10)), ((10, 10), (-10, 10)), ((-10, 10), (-10, 0))]
    outer.append(((-10, 0), (-10, -10)))
    inner = [((-5, -5), (-5, 0)), ((-5, 0), (-5, 5)), ((-5, 5), (5, 5)), ((5, 5), (5, -5)), ((5, -5), (-5, -5))]
    bridged = SketchModel(entities=_lines([*outer, *inner, ((-10, 0), (-5, 0)), ((10, 10), (15, 15))]))
    assert sorted(p.area_mm2 for p in bridged.profiles()) == pytest.approx([100.0, 300.0])
    from cad_for_ai.kernel.sketch import entity_loops

    assert entity_loops(bridged.entities)[1] == ["e11"]
