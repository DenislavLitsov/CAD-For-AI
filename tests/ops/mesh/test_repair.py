"""Acceptance tests of mesh.repair (section 8.5): holes, duplicates, orientation, attributes, voxel fallback."""

from __future__ import annotations

from pathlib import Path

import manifold3d
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.select import select
from cad_for_ai.kernel.surface import SurfaceModel
from cad_for_ai.testing import approx, call, envelope, fixture_model


def test_cube_missing_a_face_closes() -> None:
    """A 10 mm cube surface without its top face (2 triangles) repairs to a watertight mesh: the square loop is
    ear-clipped into 2 triangles named <feature>.fill, V = 10^3 = 1000.000, the five other names kept."""
    res = call("mesh.repair", model="fixture:mesh_open_cube", feature="fix")
    assert res.data["holes_filled"] == 1 and res.data["watertight"] is True
    assert res.data["voxel_remeshed"] is False and res.data["volume_delta_pct"] == 0.0
    out = res.models["out"]
    assert out.kind == "mesh" and out.volume_mm3() == approx(1000.0, rel=1e-12)
    assert "fix.fill" in out.names.names() and "cube.side[+x]" in out.names.names()
    assert len(out.label_groups()[out.names.ids("fix.fill")[0]]) == 2


def test_a_tag_stays_on_its_faces_when_a_hole_is_closed() -> None:
    """On a cube without its top the four sides are the highest faces: a tag written as faces(max=z) is on them. The top that
    the repair puts in is higher, but the tag and the requirement stay on the sides."""
    cube, _ = fixture_model("mesh_open_cube")
    cube = call("model.tag", model=cube, name="sides", select="faces(max=z)").models["out"]
    cube = call("model.intent", model=cube, kind="no_seam", targets=["faces(max=z)"], id="smooth").models["out"]
    out = call("mesh.repair", model=cube, feature="fix").models["out"]
    sides = {f"cube.side[{d}]" for d in ("+x", "-x", "+y", "-y")}
    assert set(select(out, "sides", one=False).names) == sides
    assert set(select(out, out.intents[0].targets[0], one=False).names) == sides


def test_duplicates_and_flips() -> None:
    """A closed cube with one face's two triangles duplicated repairs with duplicates_removed 2 (V 1000); a cube with
    both bottom triangles reversed is re-oriented (flipped 2); a cube turned inside out is flipped whole (12)."""
    res = call("mesh.repair", model="fixture:mesh_open_cube:missing_tris=0,dup_tris=2")
    assert res.data["duplicates_removed"] == 2 and res.data["holes_filled"] == 0
    assert res.models["out"].volume_mm3() == approx(1000.0)
    res = call("mesh.repair", model="fixture:mesh_open_cube:missing_tris=0,flip_tris=2")
    assert res.data["flipped"] == 2 and res.models["out"].volume_mm3() == approx(1000.0)
    inside_out, _ = fixture_model("mesh_open_cube", missing_tris=0)
    inside_out = inside_out.evolve(tris=np.asarray(inside_out.tris)[:, ::-1])
    res = call("mesh.repair", model=inside_out)
    assert res.data["flipped"] == 12 and res.models["out"].volume_mm3() == approx(1000.0)


def test_nested_shell_stays_a_cavity() -> None:
    """A hollow sphere given as a surface (outer and inner shell) keeps its cavity: V = the fixture's exact
    polygon-exact volume of ro 10 minus ri 8, not the full ball."""
    model, exact = fixture_model("hollow_sphere")
    res = call("mesh.repair", model=model.to_surface())
    assert res.models["out"].volume_mm3() == approx(exact["volume_mm3"], rel=1e-9)


def test_textured_hole_keeps_uv_and_materials() -> None:
    """A textured cube (per-corner UVs, materials grey and red) missing one top triangle: the triangular hole is
    filled by one triangle that takes the red material of the coplanar top triangle and UVs copied from the corners
    at its vertices; the mesh keeps the channels u, v and the material table (2 entries)."""
    res = call("mesh.repair", model="fixture:mesh_open_cube:missing_tris=1,uv=1", feature="fix")
    out = res.models["out"]
    assert res.data["holes_filled"] == 1 and out.volume_mm3() == approx(1000.0)
    assert out.props == ("u", "v") and [m.name for m in out.materials] == ["grey", "red"]
    fill = out.names.ids("fix.fill")[0]
    assert out.materials[out.names.material(fill)].name == "red"
    vp, tris, labels = out.prop_arrays()
    uv = vp[tris[labels == fill].reshape(-1).astype(np.int64), 3:5]
    xy = vp[tris[labels == fill].reshape(-1).astype(np.int64), 0:2]
    assert uv == approx((xy + 5.0) / 10.0, abs=1e-12)  # the fixture's UV = (x - min) / size


def test_voxel_fallback_warns() -> None:
    """A fin triangle hanging from a top edge makes that edge non-manifold (3 triangles), so the cleaned triangles
    cannot form a manifold: the voxel fallback rebuilds the cube (V 1000 within the voxel bound area x voxel/2 =
    600 x voxel/2), names come from the nearest input faces, and the UVs are lost (W_ATTRIBUTES_LOST); without the
    fallback the repair fails (E_GEOM_OP_FAILED, retry voxel_fallback=true)."""
    env = envelope("mesh.repair", model="fixture:mesh_open_cube:missing_tris=0,fin=1,uv=1")
    assert env["data"]["voxel_remeshed"] is True
    assert "W_ATTRIBUTES_LOST" in [w["code"] for w in env["warn"]] or "W_ATTRIBUTES_LOST" in env["warn"]
    res = call("mesh.repair", model="fixture:mesh_open_cube:missing_tris=0,fin=1,uv=1")
    v = res.accuracy["voxel_mm"]
    assert abs(res.models["out"].volume_mm3() - 1000.0) <= 600.0 * v / 2.0
    assert "cube.top" in res.models["out"].names.names()
    with pytest.raises(CadError) as info:
        call("mesh.repair", model="fixture:mesh_open_cube:missing_tris=0,fin=1", voxel_fallback=False)
    assert info.value.code == "E_GEOM_OP_FAILED" and info.value.retry == {"voxel_fallback": True}


def test_max_hole_negative_control() -> None:
    """Negative control: the missing top face spans a 14.14 mm loop diagonal, so max_hole_mm=5 leaves it open and the
    repair fails (E_GEOM_OP_FAILED on max_hole_mm); max_hole_mm=20 fills it."""
    with pytest.raises(CadError) as info:
        call("mesh.repair", model="fixture:mesh_open_cube", max_hole_mm=5)
    assert info.value.code == "E_GEOM_OP_FAILED" and info.value.param == "max_hole_mm"
    assert call("mesh.repair", model="fixture:mesh_open_cube", max_hole_mm=20).data["holes_filled"] == 1


def test_stl_cube_with_a_duplicated_face(tmp_path: Path) -> None:
    """A cube STL (binary, unwelded corners, no names) with one face's two triangles written twice reads as a surface
    (the duplicates make edges non-manifold) and repairs with duplicates_removed 2 to a watertight V 1000.000."""
    from cad_for_ai.kernel.stl import read_stl, write_stl

    surf, _ = fixture_model("mesh_open_cube", missing_tris=0, dup_tris=2)
    path = tmp_path / "dup.stl"
    write_stl(surf, path)
    loaded = read_stl(path)
    assert loaded.kind == "surface" and len(loaded.tris) == 14
    res = call("mesh.repair", model=loaded)
    assert res.data["duplicates_removed"] == 2 and res.data["watertight"] is True
    assert res.data["holes_filled"] == 0 and res.models["out"].volume_mm3() == approx(1000.0, rel=1e-12)


def _box(lo: tuple[float, ...], hi: tuple[float, ...]) -> manifold3d.Manifold:
    return manifold3d.Manifold.cube(tuple(float(b - a) for a, b in zip(lo, hi))).translate(tuple(map(float, lo)))


def _surface(*bodies: tuple[manifold3d.Manifold, int], seed: int | None = None, missing: int = 0) -> SurfaceModel:
    """Bodies in one triangle set as they are, not united; -1: with the faces inwards. seed: the triangles and the corners
    of each in a random order; missing: leave out so many triangles of the first body."""
    verts, tris, n = [], [], 0
    for k, (body, sense) in enumerate(bodies):
        mesh = body.to_mesh64()
        t = np.asarray(mesh.tri_verts).astype(np.int64)[missing if k == 0 else 0 :]
        verts.append(np.asarray(mesh.vert_properties)[:, :3])
        tris.append((t if sense > 0 else t[:, ::-1]) + n)
        n += len(verts[-1])
    t = np.vstack(tris)
    if seed is not None:
        rng = np.random.default_rng(seed)
        t = np.array([np.roll(tri, k) for tri, k in zip(t[rng.permutation(len(t))], rng.integers(0, 3, len(t)))])
    return SurfaceModel(verts=np.vstack(verts), tris=t)


CUBE = _box((0, 0, 0), (20, 20, 20))
ROOM = _box((7, 7, 7), (13, 13, 13))


@pytest.mark.parametrize("missing", [0, 1], ids=["closed", "one triangle missing"])
@pytest.mark.parametrize("way", [(0, 0, 0), (180, 0, 0), (90, 0, 0), (0, 90, 0), (25, 40, 10)])
def test_a_body_that_sticks_in_another_one_is_no_cavity(way: tuple[float, ...], missing: int) -> None:
    """A 4 x 4 x 25 post that starts 5 mm inside a 20 mm cube, in five directions, with the triangles in the order they were
    made and in random ones: always the union 8000 + 400 - 80 = 8320 mm3, with a warning that names both numbers. One
    corner of the post inside the cube used to make it a cavity (7600)."""
    post = _box((8, 8, 15), (12, 12, 40))
    for seed in (None, 1, 2, 3):
        surface = _surface((CUBE.rotate(way), 1), (post.rotate(way), 1), seed=seed, missing=missing)
        env = envelope("mesh.repair", model=surface)
        res = call("mesh.repair", model=surface)
        assert res.models["out"].volume_mm3() == approx(8320.0) and res.data["holes_filled"] == missing
        (msg,) = [w["msg"] for w in env["warn"] if w["code"] == "W_BODIES_FAULTY"]
        assert "2 bodies overlap, united: " in msg and "volume 8320 mm3, the plain sum is 8400 mm3" in msg
        assert call("check.solid", model=res.models["out"]).verdict == "pass"


def test_bodies_keep_the_sense_that_most_of_their_faces_have() -> None:
    """A cube with a room in it and a small cube beside it, one triangle of each reversed. Whatever triangle comes first,
    the room stays a cavity and the small cube a body: 8000 - 216 + 125 = 7909, three triangles turned, no warning."""
    good = _surface((CUBE, 1), (ROOM, -1), (_box((40, 0, 0), (45, 5, 5)), 1))
    for k in range(12):
        tris = np.array(good.tris)
        rows = [k, 12 + k, 24 + k]
        tris[rows] = tris[rows][:, ::-1]
        surface = SurfaceModel(verts=good.verts, tris=np.roll(tris, -k, axis=0))
        res = call("mesh.repair", model=surface)
        assert res.models["out"].volume_mm3() == approx(7909.0)
        assert res.data["flipped"] == 3 and res.data["voxel_remeshed"] is False
        assert not envelope("mesh.repair", model=surface).get("warn")


def test_a_good_closed_mesh_keeps_its_triangles() -> None:
    """Two cubes with a common face, a cavity and a loose body in it: the 48 triangles come out as they went in, each cube
    still a body of its own (welding the corners of the common face used to break it)."""
    parts = (CUBE, 1), (_box((20, 0, 0), (40, 20, 20)), 1), (ROOM, -1), (_box((9, 9, 9), (11, 11, 11)), 1)
    surface = _surface(*parts, seed=4)
    res = call("mesh.repair", model=surface)
    out = res.models["out"]
    assert res.data == {
        "holes_filled": 0,
        "faces_removed": 0,
        "duplicates_removed": 0,
        "flipped": 0,
        "volume_delta_pct": 0.0,
        "watertight": True,
        "voxel_remeshed": False,
    }
    assert out.tris() == 48 and out.bodies() == 3 and out.volume_mm3() == approx(16000.0 - 216.0 + 8.0)
    assert not envelope("mesh.repair", model=surface).get("warn")


def test_a_flat_triangle_goes_without_a_hole() -> None:
    """A block of 30 x 30 x 10 mm whose top is a grid of 72 triangles with a texture that is not linear across it. One bottom
    edge has an extra point, closed by a triangle without area. That triangle goes, its neighbour takes the point in, and
    every other triangle stays with its texture: neither a hole nor a top of two triangles with another picture."""
    g = np.arange(7) * 5.0
    verts = [(x, y, 10.0) for y in g for x in g]
    tris = [t for k in range(48) if k % 7 < 6 and k < 42 for t in ((k, k + 1, k + 8), (k, k + 8, k + 7))]
    rim = [*range(6), *range(6, 48, 7), *range(48, 42, -1), *range(42, 0, -7)]
    low = {k: 49 + i for i, k in enumerate(rim)}
    verts += [(*verts[k][:2], 0.0) for k in rim] + [(15.0, 15.0, 0.0), (2.5, 0.0, 0.0)]
    middle, extra = len(verts) - 2, len(verts) - 1
    for a, b in zip(rim, rim[1:] + rim[:1]):
        tris += [(a, low[a], low[b]), (a, low[b], b)]
        tris += [(extra, low[a], middle), (low[b], extra, middle)] if a == 0 else [(low[b], low[a], middle)]
    tris.append((low[0], extra, low[1]))
    verts, tris = np.array(verts), np.array(tris)

    def picture(p: np.ndarray) -> np.ndarray:
        return np.column_stack([np.sin(p[:, 0] / 6), np.cos(p[:, 1] / 7)]) / 2 + 0.5

    block = SurfaceModel(verts=verts, tris=tris, attrs={"uv": picture(verts[tris.reshape(-1)])})
    res = call("mesh.repair", model=block)
    out = res.models["out"]
    assert res.data["faces_removed"] == 1 and res.data["holes_filled"] == 0
    assert out.tris() == len(tris) == 146 and out.volume_mm3() == approx(9000.0)
    assert call("check.solid", model=out).data["degenerate_tris"] == 0
    p, t, _ = out.prop_arrays()
    corners = p[np.asarray(t).astype(int)]
    top = corners[corners[:, :, 2].min(axis=1) > 9.9]
    assert len(top) == 72 and top[:, :, 3:5].reshape(-1, 2) == approx(picture(top[:, :, :3].reshape(-1, 3)))


def test_the_voxel_rebuild_knows_cavities_and_overlaps() -> None:
    """A fin on the outside keeps the triangles from forming a mesh, so voxels rebuild it: a cube with a room in it keeps the
    room (7784), one with a post in it gets the union (8320), a small cube that is inside out beside it stays (8125), each
    within the voxel bound area x voxel / 2."""
    fin = np.array([[0.0, 0.0, 20.0], [20.0, 0.0, 20.0], [10.0, 0.0, 26.0]])
    cases = (
        ((ROOM, -1), 8000 - 216, 2400 + 216),
        ((_box((8, 8, 15), (12, 12, 40)), 1), 8320, 2400 + 432),
        ((_box((40, 0, 0), (45, 5, 5)), -1), 8125, 2400 + 150),
    )
    for other, volume, area in cases:
        surface = _surface((CUBE, 1), other)
        n = len(surface.verts)
        broken = SurfaceModel(
            verts=np.vstack([surface.verts, fin]), tris=np.vstack([surface.tris, [[n, n + 1, n + 2]]])
        )
        res = call("mesh.repair", model=broken)
        assert res.data["voxel_remeshed"] is True
        got = res.models["out"].volume_mm3()
        assert abs(got - volume) <= area * res.accuracy["voxel_mm"] / 2
        assert res.data["volume_delta_pct"] == approx((got - volume) / volume * 100, abs=1e-6)


def test_what_encloses_nothing_is_an_error() -> None:
    """An open sheet has no volume to repair: closing it onto itself used to give a 'watertight' solid of 0 mm3."""
    sheet = SurfaceModel(
        verts=np.array([[0, 0, 0], [30, 0, 0], [30, 20, 0], [0, 20, 0]], float), tris=[[0, 1, 2], [0, 2, 3]]
    )
    with pytest.raises(CadError) as info:
        call("mesh.repair", model=sheet)
    assert info.value.code == "E_GEOM_EMPTY" and "encloses nothing" in info.value.msg


def test_names_and_colours_of_united_bodies() -> None:
    """Two named boxes that overlap, each with a colour per corner: the union has the faces that are left under their names
    and in their colours; the side of each box inside the other one is gone."""
    a = MeshModel.from_manifold(_box((0, 0, 0), (10, 20, 30)), feature="left", roles_by_normal=True).to_surface()
    b = MeshModel.from_manifold(_box((5, 2, 2), (15, 18, 28)), feature="right", roles_by_normal=True).to_surface()
    names = a.names.copy()
    names = names.merge(b.names.offset(100))
    colour = np.vstack(
        [np.tile([1.0, 0.0, 0.0, 1.0], (len(a.verts), 1)), np.tile([0.0, 0.0, 1.0, 1.0], (len(b.verts), 1))]
    )
    both = SurfaceModel(
        verts=np.vstack([a.verts, b.verts]),
        tris=np.vstack([np.asarray(a.tris), np.asarray(b.tris) + len(a.verts)]),
        labels=np.concatenate([a.labels, np.asarray(b.labels) + 100]),
        names=names,
        attrs={"color": colour},
    )
    out = call("mesh.repair", model=both).models["out"]
    assert out.volume_mm3() == approx(6000.0 + 10 * 16 * 26 - 5 * 16 * 26)
    assert set(both.names.names()) - set(out.names.names()) == {"right.side[-x]"}
    verts, tris, labels = out.prop_arrays()
    for label, name in out.names.items():
        shade = verts[tris[labels == label].astype(int)][:, :, 3:]
        assert np.allclose(shade, [1, 0, 0, 1] if name.startswith("left") else [0, 0, 1, 1]), name
