"""Unit tests of lib/formats/meshfmt.py: the triangle pipeline, STL, trimesh formats, sniffing, kind conversions and
textures."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import manifold3d
import numpy as np
import pytest

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.pointcloud import PointCloudModel
from cad_for_ai.kernel.surface import SurfaceModel
from cad_for_ai.lib.formats import meshfmt, sidecar


def _box() -> MeshModel:
    return MeshModel.from_manifold(manifold3d.Manifold.cube((10, 20, 30)), feature="plate", roles_by_normal=True)


@pytest.mark.parametrize("fmt", ["stl", "obj", "ply", "off", "glb", "gltf"])
def test_round_trip_exact_volume_and_names(tmp_path: Path, fmt: str) -> None:
    """10 x 20 x 30 box: V = 6000 mm3 exactly (integer coordinates survive float32 and 10-digit text); names restored
    from the sidecar (embedded for glTF)."""
    target = tmp_path / f"box.{fmt}"
    getattr(meshfmt, f"write_{fmt}")(_box(), target, units="mm", ctx=Ctx(op="io.write"))
    ctx = Ctx(op="io.read")
    back = getattr(meshfmt, f"read_{fmt}")(target, ctx=ctx)
    assert back.kind == "mesh" and back.volume_mm3() == pytest.approx(6000.0, abs=1e-6)
    assert back.meta["restored"] == ("embedded" if fmt in ("glb", "gltf") else "sidecar")
    assert sorted(back.names.names()) == sorted(_box().names.names())
    assert [w["code"] for w in ctx.warnings] == []


def test_glb_is_metres_through_a_node_scale(tmp_path: Path) -> None:
    """The GLB holds mm positions under a 0.001 node scale: a viewer (trimesh's scene graph) sees metres (0.01 x
    0.02 x 0.03 m), the reader gets mm back bit-exact."""
    import trimesh

    target = tmp_path / "box.glb"
    meshfmt.write_glb(_box(), target, ctx=Ctx(op="io.write"))
    scene = trimesh.load(str(target), force="scene")
    assert scene.extents == pytest.approx([0.01, 0.02, 0.03], abs=1e-9)
    back = meshfmt.read_glb(target, ctx=Ctx(op="io.read"))
    assert back.bbox() == ((-0.0, 0.0, 0.0), (10.0, 20.0, 30.0)) or back.bbox()[1] == (10.0, 20.0, 30.0)
    assert back.meta["scale_applied"] == 1000.0 and back.meta["units_source"] == "gltf_metres"


def test_stl_writer_units_and_sidecar_unit(tmp_path: Path) -> None:
    """units=in writes coordinates / 25.4 and records the unit; reading back without units= uses the sidecar's unit
    (no W_UNITS_ASSUMED); without the sidecar the file reads in mm with W_UNITS_ASSUMED."""
    from cad_for_ai.kernel.stl import parse_stl

    target = tmp_path / "box.stl"
    meshfmt.write_stl(_box(), target, units="in", ctx=Ctx(op="io.write"))
    corners, _binary = parse_stl(target.read_bytes())
    assert corners.max() == pytest.approx(30.0 / 25.4, rel=1e-6)
    ctx = Ctx(op="io.read")
    back = meshfmt.read_stl(target, ctx=ctx)
    assert back.meta["units_source"] == "sidecar" and back.volume_mm3() == pytest.approx(6000.0, rel=1e-5)
    assert ctx.warnings == []
    sidecar.sidecar_path(target).unlink()
    ctx = Ctx(op="io.read")
    bare = meshfmt.read_stl(target, ctx=ctx)
    assert [w["code"] for w in ctx.warnings] == ["W_UNITS_ASSUMED"]
    assert bare.volume_mm3() == pytest.approx(6000.0 / 25.4**3, rel=1e-5)


def test_ascii_stl_parity(tmp_path: Path) -> None:
    """ASCII and binary STL of one model give one digest and the same restored names."""
    a, b = tmp_path / "a.stl", tmp_path / "b.stl"
    meshfmt.write_stl(_box(), a, binary=True)
    meshfmt.write_stl(_box(), b, binary=False)
    assert b.read_bytes().startswith(b"solid")
    ra = json.loads(sidecar.sidecar_path(a).read_text(encoding="utf-8"))
    rb = json.loads(sidecar.sidecar_path(b).read_text(encoding="utf-8"))
    assert ra["digest"] == rb["digest"]
    assert meshfmt.read_stl(b, ctx=Ctx(op="io.read")).meta["restored"] == "sidecar"


def test_an_open_mesh_reads_as_a_surface_and_an_inside_out_one_is_turned_round(tmp_path: Path) -> None:
    """A box without its top (open) reads as a surface with W_NOT_SOLID naming the reason; as_kind=mesh raises
    E_MODEL_INVALID with retry heal=true. A box with every triangle flipped (inside out) is closed: it reads as the solid of
    6000 mm3 with W_BODIES_FAULTY, or as the surface it is with the same warning."""
    from cad_for_ai.kernel.stl import write_stl

    verts, tris, _labels = _box().arrays()
    top = np.flatnonzero(verts[tris][:, :, 2].min(axis=1) > 29.999)
    open_box = SurfaceModel(verts=verts, tris=np.delete(tris, top, axis=0))
    write_stl(open_box, tmp_path / "open.stl")
    ctx = Ctx(op="io.read")
    got = meshfmt.read_stl(tmp_path / "open.stl", units="mm", ctx=ctx)
    assert got.kind == "surface" and got.stats()["open_edges"] == 4
    assert [w["code"] for w in ctx.warnings] == ["W_NOT_SOLID"] and "open edges" in ctx.warnings[0]["msg"]
    write_stl(SurfaceModel(verts=verts, tris=tris[:, [0, 2, 1]]), tmp_path / "flip.stl")
    ctx = Ctx(op="io.read")
    turned = meshfmt.read_stl(tmp_path / "flip.stl", units="mm", ctx=ctx)
    assert turned.kind == "mesh" and turned.volume_mm3() == pytest.approx(6000.0)
    assert [w["code"] for w in ctx.warnings] == ["W_BODIES_FAULTY"]
    assert "1 body is inside out, turned round: 6000 mm3" in ctx.warnings[0]["msg"]
    ctx = Ctx(op="io.read")
    kept = meshfmt.read_stl(tmp_path / "flip.stl", units="mm", ctx=ctx, as_kind="surface")
    assert kept.kind == "surface" and "1 body is inside out: 6000 mm3" in ctx.warnings[0]["msg"]
    a, b, c = (np.asarray(kept.verts)[np.asarray(kept.tris)[:, k]] for k in range(3))
    assert np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6 == pytest.approx(-6000.0)
    with pytest.raises(CadError) as info:
        meshfmt.read_stl(tmp_path / "open.stl", units="mm", ctx=Ctx(op="io.read"), as_kind="mesh")
    assert info.value.code == "E_MODEL_INVALID" and info.value.retry == {"heal": True}
    ctx = Ctx(op="io.read")
    meshfmt.read_stl(tmp_path / "open.stl", units="mm", ctx=ctx, heal=True)
    assert ctx.warnings == []  # heal=true: io.read repairs instead of warning


def test_segmentation_names_import_faces(tmp_path: Path) -> None:
    """Without a record, a box segments into 6 planar faces import.f1..f6 (feature "import", 2.6), numbered by
    area-weighted centroid; feature= renames them."""
    from cad_for_ai.kernel.stl import write_stl

    write_stl(_box(), tmp_path / "plain.stl")
    model = meshfmt.read_stl(tmp_path / "plain.stl", units="mm", ctx=Ctx(op="io.read"), sidecar=False)
    assert model.names.names() == [f"import.f{k}" for k in range(1, 7)]
    named = meshfmt.read_stl(tmp_path / "plain.stl", units="mm", ctx=Ctx(op="io.read"), feature="lid")
    assert named.names.names() == [f"lid.f{k}" for k in range(1, 7)]


def test_ply_point_cloud_round_trip(tmp_path: Path) -> None:
    """A PLY without faces reads as a pointcloud (vertices and colours kept)."""
    pts = np.array([[0, 0, 0], [10, 0, 0], [0, 20, 0], [0, 0, 30.5]], dtype=float)
    cols = np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 1, 1]], dtype=float)
    meshfmt.write_ply(PointCloudModel(points=pts, colors=cols), tmp_path / "c.ply")
    back = meshfmt.read_ply(tmp_path / "c.ply", units="mm", ctx=Ctx(op="io.read"))
    assert back.kind == "pointcloud" and np.allclose(back.points, pts)
    assert np.allclose(back.colors[:, :3], cols)


def test_obj_with_two_materials_and_a_texture(tmp_path: Path) -> None:
    """An OBJ written with two materials (one textured) writes .mtl and .png next to it; reading it back gives the
    same material names, the texture by content hash, and the UVs per corner."""
    import io

    from PIL import Image

    from cad_for_ai.kernel.mesh import Material
    from cad_for_ai.kernel.names import NameTable

    buf = io.BytesIO()
    Image.new("RGB", (2, 2), (255, 0, 0)).save(buf, format="PNG")
    png = buf.getvalue()
    ctx = Ctx(op="io.write")
    tex = meshfmt.store_texture(ctx, png, "png")
    box = _box()
    verts, tris, labels = box.arrays()
    uv = verts[:, :2] / 20.0
    table = NameTable()
    for label, nm in box.names.items():
        table.add(nm, [label], material=0 if nm == "plate.top" else 1)
    surface = SurfaceModel(
        verts=verts,
        tris=tris,
        labels=labels,
        attrs={"uv": uv},
        names=table,
        materials=(Material("painted", (1, 1, 1, 1), texture=tex), Material("steel", (0.5, 0.5, 0.6, 1.0))),
    )
    model = surface.to_mesh()
    out = meshfmt.write_obj(model, tmp_path / "part.obj", ctx=ctx)
    assert set(out["extra_files"]) >= {"part.mtl"}
    back = meshfmt.read_obj(tmp_path / "part.obj", units="mm", ctx=Ctx(op="io.read"))
    assert sorted(m.name for m in back.materials) == ["painted", "steel"]
    textured = [m for m in back.materials if m.texture]
    assert len(textured) == 1
    assert back.props[:2] == ("u", "v") and back.volume_mm3() == pytest.approx(6000.0, abs=1e-6)


def test_sniff_formats(tmp_path: Path) -> None:
    """Content sniffing recognises the formats written here."""
    for fmt in ("stl", "obj", "ply", "off", "glb", "gltf"):
        target = tmp_path / f"b.{fmt}"
        getattr(meshfmt, f"write_{fmt}")(_box(), target)
        assert meshfmt.sniff(target.read_bytes()) == fmt, fmt
    ascii_stl = tmp_path / "a.stl"
    meshfmt.write_stl(_box(), ascii_stl, binary=False)
    assert meshfmt.sniff(ascii_stl.read_bytes()) == "stl"
    assert meshfmt.sniff(b"0 0 0\n1 2 3\n") == "xyz"
    assert meshfmt.sniff(b"ISO-10303-21;\nHEADER;") == "step"
    assert meshfmt.sniff(b'<?xml version="1.0"?><svg xmlns="x"/>') == "svg"
    assert meshfmt.sniff(b"  0\nSECTION\n  2\nHEADER\n") == "dxf"
    assert meshfmt.sniff(b"hello") is None


def test_convert_kind_rules() -> None:
    """mesh -> surface -> mesh is lossless; triangles -> pointcloud keeps the 8 box corners; mesh -> brep is never
    implicit (E_KERNEL_MISMATCH)."""
    box = _box()
    surf = meshfmt.convert_kind(box, "surface", ctx=None, tol_mm=0.01, angle_deg=2.0)
    assert surf.kind == "surface"
    again = meshfmt.convert_kind(surf, "mesh", ctx=None, tol_mm=0.01, angle_deg=2.0)
    assert again.volume_mm3() == pytest.approx(6000.0)
    cloud = meshfmt.convert_kind(box, "pointcloud", ctx=None, tol_mm=0.01, angle_deg=2.0)
    assert len(cloud.points) == 8
    with pytest.raises(CadError) as info:
        meshfmt.convert_kind(box, "brep", ctx=None, tol_mm=0.01, angle_deg=2.0)
    assert info.value.code == "E_KERNEL_MISMATCH"


def test_stl_of_a_textured_mesh_warns_attributes_lost(tmp_path: Path) -> None:
    """STL cannot store UV: W_ATTRIBUTES_LOST (trust-critical) names it."""
    verts, tris, _labels = _box().arrays()
    textured = SurfaceModel(verts=verts, tris=tris, attrs={"uv": verts[:, :2]}).to_mesh()
    ctx = Ctx(op="io.write")
    meshfmt.write_stl(textured, tmp_path / "t.stl", ctx=ctx)
    assert [w["code"] for w in ctx.warnings] == ["W_ATTRIBUTES_LOST"] and "UV" in ctx.warnings[0]["msg"]


def test_info_mesh_headers(tmp_path: Path) -> None:
    """io.info counts from headers: binary STL 12 triangles; PLY 12 faces; glTF 2.0 in metres with 12 triangles."""
    meshfmt.write_stl(_box(), tmp_path / "b.stl")
    meshfmt.write_ply(_box(), tmp_path / "b.ply")
    meshfmt.write_glb(_box(), tmp_path / "b.glb")
    assert meshfmt.info_mesh(tmp_path / "b.stl", "stl") == {"tris": 12, "objects": 1, "version": "binary"}
    assert meshfmt.info_mesh(tmp_path / "b.ply", "ply")["faces"] == 12
    glb = meshfmt.info_mesh(tmp_path / "b.glb", "glb")
    assert (glb["tris"], glb["version"], glb["units_declared"]) == (12, "2.0", "m")
    data = (tmp_path / "b.glb").read_bytes()
    assert struct.unpack("<I", data[8:12])[0] == len(data)


# --- fixes after the reviews (fix-io) ----------------------------------------------------------------------------------


def test_watertight_means_a_valid_closed_solid() -> None:
    """A surface with closed edges is not a solid when it is inside out or has a flipped triangle: watertight false
    (review rev-io-correct F16); the box surface as it is (negative control) is watertight."""
    surf = _box().to_surface()
    assert meshfmt.model_stats(surf)["watertight"] is True
    tris = np.asarray(surf.tris)
    inside_out = SurfaceModel(verts=surf.verts, tris=tris[:, ::-1].copy(), labels=surf.labels, names=surf.names)
    one = tris.copy()
    one[0] = one[0][::-1]
    flipped = SurfaceModel(verts=surf.verts, tris=one, labels=surf.labels, names=surf.names)
    assert meshfmt.model_stats(inside_out)["watertight"] is False
    assert meshfmt.model_stats(flipped)["watertight"] is False


def test_cmyk_texture_is_converted_not_dropped(tmp_path: Path) -> None:
    """An OBJ whose MTL maps a CMYK JPEG (Pillow writes it; PNG cannot hold CMYK) keeps a texture: the image is
    converted to RGB before it is stored (review rev-io-correct F26)."""
    from PIL import Image

    Image.new("CMYK", (4, 4), (0, 255, 255, 0)).save(tmp_path / "t.jpg", format="JPEG")
    verts = "v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n"
    (tmp_path / "t.obj").write_text(f"mtllib t.mtl\n{verts}usemtl skin\nf 1/1 2/2 3/3\nf 1/1 3/3 4/4\n")
    (tmp_path / "t.mtl").write_text("newmtl skin\nKd 1 1 1\nmap_Kd t.jpg\n")
    ctx = Ctx(op="io.read")
    model = meshfmt.read_obj(tmp_path / "t.obj", units="mm", ctx=ctx)
    assert model.materials and model.materials[0].texture is not None
    assert "W_ATTRIBUTES_LOST" not in [w["code"] for w in ctx.warnings]


@pytest.mark.parametrize(("fmt", "opts"), [("ply", {"binary": True}), ("ply", {"binary": False}), ("off", {})])
def test_info_counts_triangles_of_ply_and_off(tmp_path: Path, fmt: str, opts: dict) -> None:
    """io.info of the 12-triangle box as PLY (binary and ASCII) and OFF reports tris 12 next to faces 12 (review
    rev-io-use N6); a quad face counts as 2 triangles (4 - 2)."""
    target = tmp_path / f"box.{fmt}"
    getattr(meshfmt, f"write_{fmt}")(_box(), target, units="mm", sidecar=False, **opts)
    info = meshfmt.info_mesh(target, fmt)
    assert info["faces"] == 12 and info["tris"] == 12
    quad = tmp_path / "quad.off"
    quad.write_text("OFF\n4 1 0\n0 0 0\n1 0 0\n1 1 0\n0 1 0\n4 0 1 2 3\n")
    assert meshfmt.info_mesh(quad, "off") == {"faces": 1, "tris": 2, "objects": 1}


def test_base64_hint() -> None:
    """Text that is base64 of a recognisable file names that format; plain model text (ASCII STL, XYZ) does not."""
    import base64

    stl = (b"\0" * 80) + struct.pack("<I", 1) + bytes(50)
    assert meshfmt.base64_hint(base64.b64encode(stl).decode("ascii")) == "stl"
    assert meshfmt.base64_hint("solid t\nfacet normal 0 0 1\nendsolid t\n") is None
    assert meshfmt.base64_hint("0 0 0\n10 0 0\n") is None
