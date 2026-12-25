"""Acceptance tests of mesh.repair (section 8.5): holes, duplicates, orientation, attributes, voxel fallback."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.select import select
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
