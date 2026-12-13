"""Acceptance tests of io.read (section 8.2). Expected values are closed forms in the docstrings; files are written by
io.write or made in the test with an independent writer (numpy, zipfile, trimesh, OCP); mesh.repair is stubbed."""

from __future__ import annotations

import base64
import io
import json
import shutil
import zipfile
from pathlib import Path

import numpy as np
import pytest

import cad_for_ai as cad
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.kernel.model import Intent
from cad_for_ai.lib.formats import sidecar
from cad_for_ai.testing import call, envelope, fixture_model, stub_op

MESH_FORMATS = [
    ("stl", {"binary": True}),
    ("stl", {"binary": False}),
    ("obj", {}),
    ("ply", {}),
    ("off", {}),
    ("3mf", {}),
    ("glb", {}),
]
CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
UNIT_CUBE_V = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
UNIT_CUBE_T = [
    (0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
    (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7),
]  # fmt: skip


def _model(out: object) -> object:
    """The produced model: Result.models loads "name@vN" refs on access; a ref string is loaded here."""
    return cad.load(out) if isinstance(out, str) else out


def _root() -> Path:
    root = Path(Workspace.find().root)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _stl_bytes(corners: np.ndarray) -> bytes:
    """A binary STL of triangle corners (m, 3, 3) written with numpy (an independent writer)."""
    rec = np.zeros(len(corners), dtype=[("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["v"] = corners
    return b"\0" * 80 + np.uint32(len(corners)).tobytes() + rec.tobytes()


def _box_corners() -> np.ndarray:
    box, _ = fixture_model("box")
    verts, tris, _labels = box.arrays()
    return verts[tris]


@pytest.mark.parametrize(("fmt", "opts"), MESH_FORMATS, ids=["stl-bin", "stl-ascii", "obj", "ply", "off", "3mf", "glb"])
def test_box_round_trips_every_mesh_format(fmt: str, opts: dict) -> None:
    """fixture:box 10 x 20 x 30 through io.write + io.read: V = 10 x 20 x 30 = 6000 mm3 within 1e-6 (integer
    coordinates are exact in float32 and in text), a closed mesh, the six box names restored."""
    call("io.write", model="fixture:box", path=f"out/box.{fmt}", **opts)
    res = call("io.read", path=f"out/box.{fmt}")
    assert res.data["kind"] == "mesh" and res.data["watertight"] is True
    assert res.data["volume_mm3"] == pytest.approx(6000.0, abs=1e-6)
    assert res.data["bbox_max_mm"] == pytest.approx([5.0, 10.0, 30.0], abs=1e-6)
    assert res.data["restored"] in ("sidecar", "embedded") and res.data["names"] == 6
    model = _model(res.models["out"])
    assert sorted(model.names.names()) == sorted(fixture_model("box")[0].names.names())


@pytest.mark.brep
def test_step_inch_box_volume(tmp_path: Path) -> None:
    """A STEP box written by OCP itself with header unit INCH (1 x 1 x 1 in) reads as 25.4^3 = 16387.064 mm3."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.Interface import Interface_Static
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Controller, STEPControl_Writer

    STEPControl_Controller.Init_s()
    old = Interface_Static.CVal_s("write.step.unit")
    Interface_Static.SetCVal_s("write.step.unit", "INCH")
    try:
        writer = STEPControl_Writer()
        writer.Transfer(BRepPrimAPI_MakeBox(25.4, 25.4, 25.4).Shape(), STEPControl_AsIs)
        writer.Write(str(tmp_path / "inch.step"))
    finally:
        Interface_Static.SetCVal_s("write.step.unit", old)
    res = call("io.read", path=(tmp_path / "inch.step").as_posix())
    assert res.data["kind"] == "brep" and res.data["volume_mm3"] == pytest.approx(16387.064, rel=1e-9)
    assert res.data["units_source"] == "step_header" and res.data["scale_applied"] == 25.4
    assert res.method == "exact_brep"


def test_gltf_metre_cube_reads_as_1000_mm(tmp_path: Path) -> None:
    """A glTF cube of 1 m edge (trimesh writes metres as they are) reads x1000: edge 1000 mm, V = 1e9 mm3."""
    import trimesh

    target = tmp_path / "m.glb"
    target.write_bytes(trimesh.creation.box((1.0, 1.0, 1.0)).export(file_type="glb"))
    res = call("io.read", path=target.as_posix())
    size = np.subtract(res.data["bbox_max_mm"], res.data["bbox_min_mm"])
    assert size == pytest.approx([1000.0, 1000.0, 1000.0], abs=1e-9)
    assert res.data["volume_mm3"] == pytest.approx(1e9, rel=1e-12)
    assert res.data["units_source"] == "gltf_metres" and res.data["scale_applied"] == 1000.0


def test_3mf_inch_unit_scales_by_25_4(tmp_path: Path) -> None:
    """A 3MF with unit="inch" holding a 1 in cube: scale_applied 25.4, V = 25.4^3 = 16387.064 mm3."""
    vs = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in UNIT_CUBE_V)
    ts = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in UNIT_CUBE_T)
    xml = (
        f'<model unit="inch" xmlns="{CORE}"><resources><object id="1" type="model"><mesh><vertices>{vs}</vertices>'
        f'<triangles>{ts}</triangles></mesh></object></resources><build><item objectid="1"/></build></model>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("3D/3dmodel.model", xml)
    target = tmp_path / "inch.3mf"
    target.write_bytes(buf.getvalue())
    res = call("io.read", path=target.as_posix())
    assert res.data["scale_applied"] == 25.4 and res.data["units_source"] == "3mf_unit"
    assert res.data["volume_mm3"] == pytest.approx(25.4**3, rel=1e-12)


def test_stl_units_assumed_and_inch(tmp_path: Path) -> None:
    """An STL without units warns W_UNITS_ASSUMED, kept at detail=summary (trust-critical) with the summary marker;
    units="in" records scale_applied 25.4 and V = 6000 x 25.4^3 = 98322384 mm3 (negative control: no warning)."""
    target = tmp_path / "plain.stl"
    target.write_bytes(_stl_bytes(_box_corners()))
    env = envelope("io.read", detail="summary", path=target.as_posix())
    assert env["warn"] == ["W_UNITS_ASSUMED"] and env["summary"].endswith("(units assumed)")
    res = call("io.read", path=target.as_posix(), units="in")
    assert res.data["scale_applied"] == 25.4 and res.data["units_source"] == "param"
    assert res.data["volume_mm3"] == pytest.approx(6000.0 * 25.4**3, rel=1e-9)
    clean = envelope("io.read", path=target.as_posix(), units="mm")
    assert "warn" not in clean


def test_open_stl(tmp_path: Path) -> None:
    """A box without its top face plus one duplicated face (11 triangles) is no closed solid: a surface with
    W_NOT_SOLID, watertight false, no volume; the closed box (negative control) is a mesh without the warning."""
    corners = _box_corners()
    top = np.flatnonzero(corners[:, :, 2].min(axis=1) > 29.999)
    broken = np.concatenate([np.delete(corners, top, axis=0), corners[:1]])
    target = tmp_path / "open.stl"
    target.write_bytes(_stl_bytes(broken))
    env = envelope("io.read", path=target.as_posix(), units="mm")
    assert env["data"]["kind"] == "surface" and env["data"]["watertight"] is False
    assert "volume_mm3" not in env["data"] and env["data"]["tris"] == len(broken)
    assert [w["code"] for w in env["warn"]] == ["W_NOT_SOLID"]
    good = tmp_path / "closed.stl"
    good.write_bytes(_stl_bytes(corners))
    ok = envelope("io.read", path=good.as_posix(), units="mm")
    assert ok["data"]["kind"] == "mesh" and "warn" not in ok


def test_xyz_cloud(tmp_path: Path) -> None:
    """An XYZ file with 5 points reads as a pointcloud of 5 points with their bounding box."""
    target = tmp_path / "scan.xyz"
    target.write_text("0 0 0\n10 0 0\n0 20 0\n0 0 30\n1.5 2.5 3.5\n", encoding="utf-8")
    res = call("io.read", path=target.as_posix(), units="mm")
    assert res.data["kind"] == "pointcloud" and res.data["points"] == 5
    assert res.data["bbox_max_mm"] == pytest.approx([10.0, 20.0, 30.0])


def test_inline_content_equals_file(tmp_path: Path) -> None:
    """content= with ASCII STL text (format="stl") and content= with base64 of the binary STL (format sniffed) give
    the triangles, names and volume of the file read; content above settings.max_inline_mb is E_TOO_LARGE."""
    from cad_for_ai.kernel.stl import write_stl

    box, _ = fixture_model("box")
    write_stl(box, tmp_path / "box.stl", binary=True)
    write_stl(box, tmp_path / "box_ascii.stl", binary=False)
    ascii_text = (tmp_path / "box_ascii.stl").read_text(encoding="ascii")
    b64 = base64.b64encode((tmp_path / "box.stl").read_bytes()).decode("ascii")
    from_file = _model(call("io.read", path=(tmp_path / "box.stl").as_posix(), units="mm").models["out"])
    from_text = _model(call("io.read", content=ascii_text, format="stl", units="mm").models["out"])
    from_b64 = _model(call("io.read", content=b64, encoding="base64", units="mm").models["out"])
    ref = sidecar.canonical_triangles(np.asarray(from_file.arrays()[0])[from_file.arrays()[1]])[1]
    for model in (from_text, from_b64):
        verts, tris, _ = model.arrays()
        assert sidecar.canonical_triangles(verts[tris])[1] == ref
        assert model.names.names() == from_file.names.names() and model.volume_mm3() == pytest.approx(6000.0)
    (_root() / "cadforai.json").write_text(json.dumps({"cadforai": 1, "settings": {"max_inline_mb": 0.001}}))
    with pytest.raises(CadError) as info:
        call("io.read", content=ascii_text, format="stl")
    assert info.value.code == "E_TOO_LARGE" and info.value.param == "content"


def test_heal(tmp_path: Path) -> None:
    """heal=true on an open STL calls mesh.repair once with the surface (stubbed: it returns the closed box) and
    returns its mesh without W_NOT_SOLID; heal=false (negative control) returns the surface and never calls it."""
    corners = _box_corners()
    top = np.flatnonzero(corners[:, :, 2].min(axis=1) > 29.999)
    target = tmp_path / "open.stl"
    target.write_bytes(_stl_bytes(np.delete(corners, top, axis=0)))
    repaired, _ = fixture_model("box")
    with stub_op("mesh.repair", returns={"holes_filled": 1, "watertight": True}, models={"out": repaired}) as calls:
        env = envelope("io.read", path=target.as_posix(), units="mm", heal=True)
        assert len(calls) == 1 and calls[0]["model"].kind == "surface"
        assert env["data"]["kind"] == "mesh" and env["data"]["volume_mm3"] == pytest.approx(6000.0)
        assert "warn" not in env
        plain = envelope("io.read", path=target.as_posix(), units="mm", heal=False)
        assert len(calls) == 1 and plain["data"]["kind"] == "surface"


def test_names_tags_intents_round_trip(tmp_path: Path) -> None:
    """Names, a tag and one intent survive a 3MF round trip (embedded) and an STL round trip (sidecar); the STL moved
    by 1 mm after writing falls back with W_REF_UNSTABLE: c_pos = 1 / 37.417 = 0.027, confidence 0.989, so all six
    names re-match and the tag and intent still resolve."""
    box, _ = fixture_model("box")
    tagged = box.evolve(
        tags={"mount": "box.bottom"}, intents=(Intent("wall", "min_wall", ("box.top",), {"min_mm": 1.2}),)
    )
    ref = cad.save(tagged, "tagged")
    for fmt, how in (("3mf", "embedded"), ("stl", "sidecar")):
        call("io.write", model=ref, path=f"out/t.{fmt}")
        res = call("io.read", path=f"out/t.{fmt}")
        model = _model(res.models["out"])
        assert res.data["restored"] == how
        assert sorted(model.names.names()) == sorted(box.names.names())
        assert dict(model.tags) == {"mount": "box.bottom"}
        assert [(i.id, i.kind, i.targets) for i in model.intents] == [("wall", "min_wall", ("box.top",))]
    stl = _root() / "out" / "t.stl"
    data = bytearray(stl.read_bytes())
    rec = np.frombuffer(bytes(data[84:]), dtype=[("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")]).copy()
    rec["v"][:, :, 0] += 1.0
    stl.write_bytes(bytes(data[:84]) + rec.tobytes())
    env = envelope("io.read", path="out/t.stl")
    assert [w["code"] for w in env["warn"]] == ["W_REF_UNSTABLE"] and env["data"]["restored"] == "none"
    moved = cad.load(env["models"]["out"])
    assert sorted(moved.names.names()) == sorted(box.names.names())
    assert dict(moved.tags) == {"mount": "box.bottom"} and [i.id for i in moved.intents] == ["wall"]


def test_textured_glb_keeps_uvs_and_materials(tmp_path: Path) -> None:
    """A GLB made by trimesh (two materials, one with a base-colour texture, UVs) keeps its UVs (per corner), its
    material table (names, colours, texture content hash) and its volume through read -> write -> read. The source
    holds float32 metres (resolution 2^-24 x 0.03 m = 1.9e-6 mm at the far corner), so its volume is 6000 mm3 within
    2200 mm2 x 1.9e-6 mm = 4e-3 mm3 (rel 1e-6), and the written copy (mm positions) agrees with it to that bound."""
    import trimesh
    from PIL import Image

    box = trimesh.creation.box((0.01, 0.02, 0.03))
    up = np.flatnonzero(box.face_normals[:, 2] > 0.5)
    rest = np.flatnonzero(box.face_normals[:, 2] <= 0.5)
    image = Image.new("RGB", (4, 4), (200, 30, 30))

    def part(idx: np.ndarray, material: object) -> object:
        m = box.submesh([idx], append=True)
        uv = (m.vertices[:, :2] - m.vertices[:, :2].min(axis=0)) / 0.02
        m.visual = trimesh.visual.TextureVisuals(uv=uv, material=material)
        return m

    scene = trimesh.Scene()
    pbr = trimesh.visual.material.PBRMaterial
    scene.add_geometry(part(up, pbr(name="painted", baseColorTexture=image)), node_name="top", geom_name="top")
    scene.add_geometry(
        part(rest, pbr(name="steel", baseColorFactor=[128, 128, 140, 255])), node_name="r", geom_name="r"
    )
    target = tmp_path / "asset.glb"
    target.write_bytes(trimesh.exchange.gltf.export_glb(scene))

    def snapshot(ref: object) -> tuple:
        model = _model(ref)
        vp, tris, _ = model.prop_arrays()
        cols = [model.props.index("u") + 3, model.props.index("v") + 3]
        corners = {tuple(np.round(np.r_[vp[i, :3], vp[i, cols]], 6)) for i in tris.reshape(-1)}
        mats = [(m.name, tuple(np.round(m.base_color, 6)), m.texture) for m in model.materials]
        return model.kind, model.volume_mm3(), corners, mats

    first = snapshot(call("io.read", path=target.as_posix()).models["out"])
    call("io.write", model=call("io.read", path=target.as_posix()).models["out"], path="out/asset.glb")
    second = snapshot(call("io.read", path="out/asset.glb").models["out"])
    assert first[0] == second[0] == "mesh" and first[1] == pytest.approx(6000.0, rel=1e-6)
    assert second[1] == pytest.approx(first[1], rel=1e-6)
    assert second[2] == first[2]
    assert second[3] == first[3] and sorted(m[0] for m in first[3]) == ["painted", "steel"]
    assert sum(1 for m in first[3] if m[2]) == 1


def _openscad_missing() -> bool:
    return shutil.which("openscad") is None


@pytest.mark.tool
@pytest.mark.skipif(_openscad_missing(), reason="OpenSCAD is not installed")
def test_scad_cube_volume(tmp_path: Path) -> None:
    """io.read path=cube.scad params={"s": 10} renders cube([s, s, s]): V = 10^3 = 1000 mm3."""
    src = tmp_path / "cube.scad"
    src.write_text("s = 1;\ncube([s, s, s]);\n", encoding="utf-8")
    res = call("io.read", path=src.as_posix(), params={"s": 10})
    assert res.data["volume_mm3"] == pytest.approx(1000.0, rel=1e-9)


def test_scad_without_openscad_is_tool_missing(tmp_path: Path) -> None:
    """Without the OpenSCAD program (tools.openscad.exe names one that does not exist) io.read of a .scad raises
    E_TOOL_MISSING."""
    (_root() / "cadforai.json").write_text(
        json.dumps({"cadforai": 1, "tools": {"openscad": {"exe": "no-such-openscad-program"}}}), encoding="utf-8"
    )
    src = tmp_path / "cube.scad"
    src.write_text("cube([10, 10, 10]);\n", encoding="utf-8")
    with pytest.raises(CadError) as info:
        call("io.read", path=src.as_posix(), params={"s": 10})
    assert info.value.code == "E_TOOL_MISSING"


def test_errors_name_their_parameter(tmp_path: Path) -> None:
    """A missing file is E_REF_NOT_FOUND (param path); an unknown format E_PARAM_RANGE listing the formats; neither
    path nor content E_PARAM_MISSING; both E_PARAM_CONFLICT."""
    with pytest.raises(CadError) as info:
        call("io.read", path=(tmp_path / "missing.stl").as_posix())
    assert (info.value.code, info.value.param) == ("E_REF_NOT_FOUND", "path")
    (tmp_path / "x.abc").write_text("hello", encoding="utf-8")
    with pytest.raises(CadError) as info:
        call("io.read", path=(tmp_path / "x.abc").as_posix())
    assert info.value.code == "E_PARAM_RANGE" and "stl" in info.value.allowed
    with pytest.raises(CadError) as info:
        call("io.read")
    assert info.value.code == "E_PARAM_MISSING"
    with pytest.raises(CadError) as info:
        call("io.read", path="a.stl", content="solid")
    assert info.value.code == "E_PARAM_CONFLICT"


def test_as_kind_conversions(tmp_path: Path) -> None:
    """as_kind=surface reads a closed STL as a surface (lossless); as_kind=pointcloud gives its 8 corners; as_kind=brep
    of a mesh is E_KERNEL_MISMATCH (meshes never become B-reps implicitly)."""
    target = tmp_path / "box.stl"
    target.write_bytes(_stl_bytes(_box_corners()))
    assert call("io.read", path=target.as_posix(), units="mm", as_kind="surface").data["kind"] == "surface"
    cloud = call("io.read", path=target.as_posix(), units="mm", as_kind="pointcloud")
    assert cloud.data["points"] == 8
    with pytest.raises(CadError) as info:
        call("io.read", path=target.as_posix(), units="mm", as_kind="brep")
    assert info.value.code == "E_KERNEL_MISMATCH"


def test_dxf_reads_as_sketch_with_exact_area(tmp_path: Path) -> None:
    """A DXF written by ezdxf: a 100 x 50 rectangle and four circles r 2.5 read as a sketch with area
    100 x 50 - 4 pi 2.5^2 = 4921.460 mm2 (exact for circles) and 1 closed profile with 4 holes."""
    ezdxf = pytest.importorskip("ezdxf")
    doc = ezdxf.new("R2000")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (100, 0), (100, 50), (0, 50)], close=True)
    for x, y in ((10, 10), (90, 10), (90, 40), (10, 40)):
        msp.add_circle((x, y), 2.5)
    doc.saveas(tmp_path / "plate.dxf")
    res = call("io.read", path=(tmp_path / "plate.dxf").as_posix())
    assert res.data["kind"] == "sketch" and res.data["faces"] == 1
    assert res.data["area_mm2"] == pytest.approx(5000.0 - 25.0 * np.pi, abs=1e-9)
    assert res.data["units_source"] == "dxf_insunits"
