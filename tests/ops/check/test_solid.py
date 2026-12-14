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
    edges of each pierce the other's faces, so self_intersections > 0 while every edge is still used twice. Their
    boolean union is one valid solid: 0 crossings."""
    bad = call("check.solid", model=_crossing_cubes(union=False))
    assert bad.data["self_intersections"] > 0
    assert bad.data["open_edges"] == 0 and bad.data["bodies"] == 2
    assert bad.verdict == "fail" and "SOLID_SELF_INTERSECTION" in _codes(bad)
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
