"""Acceptance tests of check.solid (section 8.11 "Validity"): counts are exact integers of the triangle set, so every
expectation is a closed-form count derived in the docstring."""

from __future__ import annotations

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.surface import SurfaceModel
from cad_for_ai.testing import call, envelope, fixture_model


def _codes(result: object) -> list[str]:
    return [f.code for f in result.findings]  # type: ignore[attr-defined]


def test_clean_cube_passes() -> None:
    """fixture:cube is 12 outward triangles welded at 8 vertices: every edge is used twice, once in each direction,
    so open_edges = nonmanifold_edges = duplicate_tris = degenerate_tris = 0, 1 body, no crossing, no sliver."""
    res = call("check.solid", model="fixture:cube")
    assert res.data == {
        "valid": True,
        "watertight": True,
        "manifold": True,
        "bodies": 1,
        "open_edges": 0,
        "nonmanifold_edges": 0,
        "duplicate_tris": 0,
        "degenerate_tris": 0,
        "slivers": 0,
        "self_intersections": 0,
    }
    assert res.verdict == "pass" and not res.findings
    assert res.method == "exact_mesh"


def _cube_surface() -> tuple[np.ndarray, np.ndarray, np.ndarray, object]:
    cube, _ = fixture_model("cube")
    verts, tris, labels = cube.arrays()  # type: ignore[attr-defined]
    return np.array(verts), np.array(tris), np.array(labels), cube


def test_duplicated_face_is_counted_and_nonmanifold() -> None:
    """A cube surface with the two triangles of its top face repeated: duplicate_tris = 2. Duplicates stay in the
    edge counts, so the face's 4 boundary edges are used by 3 triangles (top, its copy, the side) and its diagonal
    by 4 (both top triangles and both copies): nonmanifold_edges = 4 + 1 = 5. The repaired cube (no copies) passes."""
    verts, tris, labels, cube = _cube_surface()
    top = cube.names.ids("cube.top")[0]  # type: ignore[attr-defined]
    dup = np.flatnonzero(labels == top)
    assert len(dup) == 2
    bad = SurfaceModel(
        verts=verts,
        tris=np.vstack([tris, tris[dup]]),
        labels=np.concatenate([labels, labels[dup]]),
        names=cube.names,  # type: ignore[attr-defined]
    )
    res = call("check.solid", model=bad)
    assert res.data["duplicate_tris"] == 2
    assert res.data["nonmanifold_edges"] == 5
    assert res.data["valid"] is False and res.data["watertight"] is False
    assert res.verdict == "fail"
    assert "SOLID_DUPLICATE" in _codes(res) and "SOLID_NONMANIFOLD" in _codes(res)
    repaired = SurfaceModel(verts=verts, tris=tris, labels=labels, names=cube.names)  # type: ignore[attr-defined]
    assert call("check.solid", model=repaired).verdict == "pass"


def _block_with_pocket(top_mm: float) -> MeshModel:
    block = MeshModel.from_manifold(m3d.Manifold.cube((10.0, 10.0, 10.0)), feature="block", roles_by_normal=True)
    depth = 8.0
    cutter = m3d.Manifold.cube((6.0, 6.0, depth)).translate((2.0, 2.0, top_mm - depth))
    pocket = MeshModel.from_manifold(cutter, feature="pocket", roles_by_normal=True)
    return block.boolean(pocket, "cut", feature="cut1")


def test_coplanar_cut_sliver_is_found() -> None:
    """A pocket cutter meant to be flush with the 10 mm block top stops 1e-4 mm below it: the cut leaves a 1e-4 mm
    skin over the pocket, thinner than the 0.01 mm sliver limit, so slivers >= 1 and SOLID_SLIVER reports a
    thickness below 0.01. The repaired cut (cutter top 1 mm above the block) leaves no skin: slivers = 0."""
    bad = call("check.solid", model=_block_with_pocket(10.0 - 1e-4))
    assert bad.data["slivers"] >= 1
    assert bad.verdict == "fail"
    sliver = [f for f in bad.findings if f.code == "SOLID_SLIVER"]
    assert sliver and sliver[0].value is not None and sliver[0].value < 0.01
    good = call("check.solid", model=_block_with_pocket(11.0))
    assert good.data["slivers"] == 0 and good.verdict == "pass"


def test_open_surface_counts_its_hole() -> None:
    """A cube surface without its top face's 2 triangles has a square hole: 4 open edges, not watertight; an open
    surface has no thickness, so slivers is null (not measured)."""
    verts, tris, labels, cube = _cube_surface()
    top = cube.names.ids("cube.top")[0]  # type: ignore[attr-defined]
    keep = labels != top
    surf = SurfaceModel(verts=verts, tris=tris[keep], labels=labels[keep], names=cube.names)  # type: ignore[attr-defined]
    res = call("check.solid", model=surf)
    assert res.data["open_edges"] == 4
    assert res.data["watertight"] is False and res.data["valid"] is False
    assert res.data["slivers"] is None
    assert "SOLID_OPEN_EDGES" in _codes(res)


def _crossing_cubes(union: bool) -> object:
    a = m3d.Manifold.cube((10.0, 10.0, 10.0))
    b = m3d.Manifold.cube((10.0, 10.0, 10.0)).rotate((10.0, 20.0, 30.0)).translate((5.3, 4.7, 5.1))
    if union:
        return MeshModel.from_manifold(a + b, feature="joined")
    ma, mb = a.to_mesh64(), b.to_mesh64()
    va = np.asarray(ma.vert_properties)[:, :3]
    vb = np.asarray(mb.vert_properties)[:, :3]
    tris = np.vstack([np.asarray(ma.tri_verts), np.asarray(mb.tri_verts) + len(va)])
    return SurfaceModel(verts=np.vstack([va, vb]), tris=tris)


def test_crossing_bodies_self_intersect() -> None:
    """Two closed cubes overlapping in general position (rotated 10/20/30 deg) stored as one triangle set: some
    edges of each pierce the other's faces, so self_intersections > 0 while every edge is still used twice. They make
    one piece of material, as their boolean union does, which is one valid solid: 0 crossings."""
    bad = call("check.solid", model=_crossing_cubes(union=False))
    assert bad.data["self_intersections"] > 0
    assert bad.data["open_edges"] == 0 and bad.data["bodies"] == 1
    assert bad.verdict == "fail" and {"SOLID_SELF_INTERSECTION", "SOLID_OVERLAP"} <= set(_codes(bad))
    good = call("check.solid", model=_crossing_cubes(union=True))
    assert good.data["self_intersections"] == 0 and good.data["valid"] is True


def test_envelope_is_compact() -> None:
    """The rendered envelope of the example stays within the 600-token budget (estimate_tokens = bytes / 3.5)."""
    from cad_for_ai.core.render import estimate_tokens

    env = envelope("check.solid", model="fixture:two_boxes")
    assert env["ok"] and env["data"]["bodies"] == 2
    import json

    assert estimate_tokens(json.dumps(env, separators=(",", ":"))) <= 600


@pytest.mark.brep
def test_brep_bracket_is_valid() -> None:
    """fixture:bracket is one valid closed solid: BRepCheck and BOPAlgo report nothing, no free or non-manifold
    edges (its 27 edges each bound two faces; the hole's seam bounds the same face twice), 1 solid."""
    res = call("check.solid", model="fixture:bracket")
    assert res.method == "exact_brep"
    assert res.data["valid"] is True and res.data["bodies"] == 1
    assert res.data["open_edges"] == 0 and res.data["nonmanifold_edges"] == 0
    assert res.verdict == "pass"


def test_invalid_input_never_passes() -> None:
    """Invalid triangles fail solid.valid whatever else they pass: the cube surface with every triangle reversed is
    closed and consistently oriented but encloses -1000 mm3 (normals inward): valid false, SOLID_INSIDE_OUT, verdict
    fail; an empty surface has no body (solid.bodies 0 < 1, fail); a single degenerate triangle (three collinear
    points) is not watertight (no triangle with area) and not valid."""
    verts, tris, labels, cube = _cube_surface()
    inside_out = SurfaceModel(verts=verts, tris=tris[:, ::-1].copy(), labels=labels, names=cube.names)  # type: ignore[attr-defined]
    res = call("check.solid", model=inside_out)
    assert res.data["valid"] is False and res.verdict == "fail"
    assert "SOLID_INSIDE_OUT" in _codes(res)
    assert next(c for c in res.checks if c.id == "solid.valid").status == "fail"
    empty = SurfaceModel(verts=np.zeros((0, 3)), tris=np.zeros((0, 3), dtype=np.uint32), labels=np.zeros(0, np.uint32))
    res = call("check.solid", model=empty)
    assert res.data["bodies"] == 0 and res.verdict == "fail"
    assert next(c for c in res.checks if c.id == "solid.bodies").status == "fail"
    flat = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [2.0, 0.0, 0.0]])
    one = SurfaceModel(verts=flat, tris=np.array([[0, 1, 2]], dtype=np.uint32), labels=np.zeros(1, np.uint32))
    res = call("check.solid", model=one)
    assert res.data["watertight"] is False and res.data["valid"] is False and res.verdict == "fail"


def _box(lo: tuple[float, ...], hi: tuple[float, ...]) -> m3d.Manifold:
    return m3d.Manifold.cube(tuple(float(b - a) for a, b in zip(lo, hi))).translate(tuple(map(float, lo)))


def _as_stored(*bodies: tuple[m3d.Manifold, int], turn: tuple[float, ...] = (0, 0, 0)) -> SurfaceModel:
    """Bodies side by side in one triangle set, not united; -1: with its faces inwards."""
    verts, tris, n = [], [], 0
    for body, sense in bodies:
        mesh = body.rotate(turn).to_mesh64()
        t = np.asarray(mesh.tri_verts).astype(np.int64)
        verts.append(np.asarray(mesh.vert_properties)[:, :3])
        tris.append((t if sense > 0 else t[:, ::-1]) + n)
        n += len(verts[-1])
    return SurfaceModel(verts=np.vstack(verts), tris=np.vstack(tris))


BLOCK = _box((0, 0, 0), (20, 20, 20))
ROOM = _box((7, 7, 7), (13, 13, 13))
NUT = _box((9, 9, 9), (11, 11, 11))
FAR = _box((40, 0, 0), (45, 5, 5))
ROD = m3d.Manifold.cylinder(20.0, 4.0, 4.0, 64).translate((10.0, 10.0, 0.0))  # flush with the top and the bottom
WRONG = {
    # case: bodies, code, place, words of the summary, pieces of material
    "small one inside out": ([(BLOCK, 1), (FAR, -1)], "SOLID_INSIDE_OUT", (42.5, 2.5, 2.5), "a body inside out", 2),
    "both inside out": ([(BLOCK, -1), (FAR, -1)], "SOLID_INSIDE_OUT", (10, 10, 10), "2 bodies inside out", 2),
    "twice": ([(BLOCK, 1), (FAR, 1), (FAR, 1)], "SOLID_OVERLAP", (42.5, 2.5, 2.5), "a body twice", 2),
    "one in the other": ([(BLOCK, 1), (ROOM, 1)], "SOLID_OVERLAP", (10, 10, 10), "in the material of another", 1),
    "rod flush in the block": ([(BLOCK, 1), (ROD, 1)], "SOLID_OVERLAP", (10, 10, 10), "in the material of another", 1),
    "half in the other": ([(BLOCK, 1), (_box((18, 5, 5), (30, 9, 9)), 1)], "SOLID_OVERLAP", (19, 7, 7), "2 bodies overlap", 1),
    "cavity in a cavity": ([(BLOCK, 1), (ROOM, -1), (NUT, -1)], "SOLID_OVERLAP", (10, 10, 10), "a cavity in a cavity", 1),
    "cavity through the top": ([(BLOCK, 1), (_box((5, 5, 10), (15, 15, 20.005)), -1)], "SOLID_OVERLAP", (10, 10, 15), "a cavity through the surface", 1),
}  # fmt: skip
RIGHT = {
    "apart": ([(BLOCK, 1), (FAR, 1)], 2),
    "cavity": ([(BLOCK, 1), (ROOM, -1)], 1),
    "loose body in a cavity": ([(BLOCK, 1), (ROOM, -1), (NUT, 1)], 2),
    "face to face, the same corners": ([(BLOCK, 1), (_box((20, 0, 0), (40, 20, 20)), 1)], 2),
    "beam of three plates": (
        [(_box((0, 0, 0), (20, 2, 50)), 1), (_box((9, 2, 0), (11, 18, 50)), 1), (_box((0, 18, 0), (20, 20, 50)), 1)],
        3,
    ),
    "pin in a hole": ([(BLOCK - ROD, 1), (ROD, 1)], 2),
    "edge to edge": ([(BLOCK, 1), (_box((20, 20, 0), (40, 40, 20)), 1)], 2),
}


@pytest.mark.parametrize("turn", [(0, 0, 0), (17, 31, 5)], ids=["straight", "turned"])
@pytest.mark.parametrize("case", WRONG)
def test_every_body_is_judged(case: str, turn: tuple[float, ...]) -> None:
    """One wrong body beside or in a good one: invalid, with a finding at its place that names what is wrong, whatever the
    sign of the total volume; the same for the mesh as an earlier version may have stored it. mesh.repair and reading the
    triangles as a solid both give a valid one."""
    bodies, code, at, words, pieces = WRONG[case]
    surface = _as_stored(*bodies, turn=turn)
    place = m3d.Manifold.cube((1e-3,) * 3, True).translate(tuple(map(float, at))).rotate(turn).bounding_box()
    for model in (surface, surface.to_mesh(as_stored=True)):
        res = call("check.solid", model=model)
        assert res.data["valid"] is False and res.verdict == "fail"
        assert res.data["watertight"] is True and res.data["bodies"] == pieces
        assert words in res.summary and next(c for c in res.checks if c.id == "solid.valid").status == "fail"
        found = [f for f in res.findings if f.code == code]
        assert any(np.allclose(f.at, np.reshape(place, (2, 3)).mean(axis=0), atol=1e-3) for f in found)
        assert all(f.hint and "mesh.repair" in f.hint for f in found)
    for solid in (call("mesh.repair", model=surface).models["out"], surface.to_mesh()):
        good = call("check.solid", model=solid)
        assert good.verdict == "pass" and good.data["bodies"] == pieces


def test_the_size_of_an_overlap_is_what_the_bodies_share() -> None:
    """Two crossing bars of 750 and 360 mm3 share 4 x 5 x 3 = 60 mm3 around (12, 2.5, 2.5), two cavities 1 x 6 x 6 = 36, and a
    body in the material of another one lies there with all of its 216 mm3."""
    bars = (_box((0, 0, 0), (30, 5, 5)), 1), (_box((10, -10, 1), (14, 20, 4)), 1)
    rooms = (BLOCK, 1), (_box((4, 7, 7), (10, 13, 13)), -1), (_box((9, 7, 7), (15, 13, 13)), -1)
    for bodies, size, at in (
        (bars, 60, (12, 2.5, 2.5)),
        (rooms, 36, (9.5, 10, 10)),
        (((BLOCK, 1), (ROOM, 1)), 216, (10,) * 3),
    ):
        (found,) = [f for f in call("check.solid", model=_as_stored(*bodies)).findings if f.code == "SOLID_OVERLAP"]
        assert found.size == pytest.approx(size) and found.unit == "mm3" and found.at == pytest.approx(at)


@pytest.mark.parametrize("deep", [-0.005, -0.001, 0.001, 0.005], ids=["skin 5", "skin 1", "out 1", "out 5"])
def test_the_verdict_does_not_depend_on_the_turn(deep: float) -> None:
    """A block with a room under its top, a skin of 0.001 or 0.005 mm over it, or none and the room 0.001 or 0.005 mm above the
    top: invalid either way and however it stands, with one body, as a mesh and as the surface it came from. Beside another
    block, whose room is a good one, the same."""
    room = _box((5, 5, 10), (15, 15, 20 + deep))
    other = [(_box((40, 0, 0), (60, 20, 20)), 1), (_box((45, 5, 5), (55, 15, 15)), -1)]
    for beside, bodies in (([], 1), (other, 2)):
        seen = set()
        for turn in ((0, 0, 0), (17, 31, 5), (0, 0, 45), (90, 0, 0)):
            surface = _as_stored((BLOCK, 1), (room, -1), *beside, turn=turn)
            for model in (surface, surface.to_mesh(as_stored=True)):
                res = call("check.solid", model=model)
                assert res.verdict == "fail" and res.data["valid"] is False and res.data["bodies"] == bodies, turn
                seen.add((res.data["self_intersections"], res.data["slivers"], tuple(sorted(set(_codes(res))))))
        assert len(seen) == 1, seen


@pytest.mark.parametrize("turn", [(0, 0, 0), (17, 31, 5)], ids=["straight", "turned"])
@pytest.mark.parametrize("case", RIGHT)
def test_good_bodies_pass(case: str, turn: tuple[float, ...]) -> None:
    """Separate bodies, real cavities and bodies that touch in a face, an edge or all round are valid: 'the same edge used
    four times' or 'an edge in the face of the neighbour' is no fault of either body."""
    bodies, pieces = RIGHT[case]
    surface = _as_stored(*bodies, turn=turn)
    for model in (surface, surface.to_mesh()):
        res = call("check.solid", model=model)
        assert res.verdict == "pass" and res.data["valid"] is True and res.data["bodies"] == pieces, res.summary
        assert res.data["self_intersections"] == res.data["slivers"] == res.data["nonmanifold_edges"] == 0


def test_a_body_without_thickness_is_invalid() -> None:
    """A tetrahedron squeezed flat beside a block encloses nothing: not valid, a sliver at its place."""
    flat = m3d.Manifold.tetrahedron().warp_batch(
        lambda p: np.ascontiguousarray(np.asarray(p) * [1.0, 1.0, 0.0] + [50.0, 0.0, 0.0])
    )
    alone = call("check.solid", model=_as_stored((_box((0, 0, 0), (10, 20, 1e-6)), 1)))
    assert alone.verdict == "fail" and "invalid: a body without thickness" in alone.summary
    assert alone.data["bodies"] == 0 and alone.findings[0].at == pytest.approx((5, 10, 0), abs=1e-5)
    res = call("check.solid", model=_as_stored((BLOCK, 1), (flat, 1)))
    assert res.verdict == "fail" and "a body without thickness" in res.summary
    assert any(f.code == "SOLID_SLIVER" and f.at[0] == pytest.approx(50.0, abs=1.0) for f in res.findings)


@pytest.mark.brep
@pytest.mark.parametrize(
    "case", ["good", "apart", "reversed", "one reversed", "crossing", "box in box", "twice", "open", "skin"]
)
def test_broken_exact_solids_fail(case: str) -> None:
    """Exact boxes put together by hand: two good ones pass; reversed ones, crossing ones, one in the other, the same twice,
    one without a face and a closed skin that is no solid fail, with valid false and the reason in the summary. Where the
    pieces can be compared as triangles, their mesh gets the same verdict."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SHELL
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS_Compound, TopoDS_Shell

    from cad_for_ai.kernel.brep import BrepModel

    def box(lo: tuple[float, ...], size: float) -> object:
        return BRepPrimAPI_MakeBox(gp_Pnt(*map(float, lo)), size, size, size).Shape()

    def together(*shapes: object) -> TopoDS_Compound:
        builder, out = BRep_Builder(), TopoDS_Compound()
        builder.MakeCompound(out)
        for shape in shapes:
            builder.Add(out, shape)
        return out

    big, far, inner = box((0, 0, 0), 20.0), box((40, 0, 0), 5.0), box((5, 5, 5), 10.0)
    solid = {"big": BLOCK, "far": FAR, "inner": _box((5, 5, 5), (15, 15, 15)), "next": _box((15, 15, 15), (35, 35, 35))}
    lid = TopoDS_Shell()
    BRep_Builder().MakeShell(lid)
    faces = TopExp_Explorer(big, TopAbs_FACE)
    for _ in range(5):
        BRep_Builder().Add(lid, faces.Current())
        faces.Next()
    shape, words, bodies, mesh = {
        "good": (big, "valid", 1, [("big", 1)]),
        "apart": (together(big, far), "valid", 2, [("big", 1), ("far", 1)]),
        "reversed": (big.Reversed(), "inside out", 1, [("big", -1)]),
        "one reversed": (together(big, far.Reversed()), "inside out", 2, [("big", 1), ("far", -1)]),
        "crossing": (together(big, box((15, 15, 15), 20.0)), "self-intersecting", 2, [("big", 1), ("next", 1)]),
        "box in box": (together(big, inner), "self-intersecting", 2, [("big", 1), ("inner", 1)]),
        "twice": (together(big, box((0, 0, 0), 20.0)), "self-intersecting", 2, [("big", 1), ("big", 1)]),
        "open": (lid, "open", 0, None),
        "skin": (TopExp_Explorer(big, TopAbs_SHELL).Current(), "a closed skin, not a solid", 0, None),
    }[case]
    good = case in ("good", "apart")
    res = call("check.solid", model=BrepModel.from_shape(shape, feature="p"))
    assert res.method == "exact_brep" and res.data["valid"] is good and res.data["bodies"] == bodies
    assert res.verdict == ("pass" if good else "fail") and words in res.summary
    assert next(c for c in res.checks if c.id == "solid.valid").status == ("pass" if good else "fail")
    if mesh is not None:
        assert call("check.solid", model=_as_stored(*((solid[k], s) for k, s in mesh))).verdict == res.verdict
