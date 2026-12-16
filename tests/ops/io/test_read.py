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
    # the stale sidecar's unit is not used either: mm is assumed with W_UNITS_ASSUMED (review rev-io-use F8)
    codes = sorted(w["code"] for w in env["warn"])
    assert codes == ["W_REF_UNSTABLE", "W_UNITS_ASSUMED"] and env["data"]["restored"] == "none"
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


# --- fixes after the reviews (fix-io) ----------------------------------------------------------------------------------


def _codes(env: dict) -> list[str]:
    return sorted(w["code"] for w in env.get("warn", []))


def test_units_override_of_a_declared_unit_warns(tmp_path: Path) -> None:
    """units= replaces a unit the file declares, and says so with W_UNITS_ASSUMED (review rev-io-use F4): a 10 mm
    cube written as an inch STEP reads V = 1000 mm3; with units=mm its inch coordinates are taken as mm,
    V = (10 / 25.4)^3 = 0.0610237 mm3. A mm 3MF read with units=in: V = 1000 x 25.4^3 = 16387064 mm3. A GLB (metres)
    read with units=mm: V = 1000 x 0.001^3 = 1e-6 mm3, and its embedded record still matches (no W_REF_UNSTABLE).
    Negative control: units equal to the declared unit warns nothing."""
    pytest.importorskip("OCP")
    call("io.write", model="fixture:cube:kernel=brep", path="b/cube_in.step", units="in")
    plain = envelope("io.read", path="b/cube_in.step")
    assert call("io.read", path="b/cube_in.step").data["volume_mm3"] == pytest.approx(1000.0, rel=1e-9)
    assert "warn" not in plain
    over = envelope("io.read", path="b/cube_in.step", units="mm")
    got = call("io.read", path="b/cube_in.step", units="mm").data["volume_mm3"]
    assert got == pytest.approx((10 / 25.4) ** 3, rel=1e-9)
    assert _codes(over) == ["W_UNITS_ASSUMED"] and "overrides" in over["warn"][0]["msg"]
    same = envelope("io.read", path="b/cube_in.step", units="in")
    assert "warn" not in same and same["data"]["volume_mm3"] == pytest.approx(1000.0, rel=1e-9)
    call("io.write", model="fixture:cube", path="m/cube.3mf")
    big = envelope("io.read", path="m/cube.3mf", units="in")
    assert call("io.read", path="m/cube.3mf", units="in").data["volume_mm3"] == pytest.approx(1000 * 25.4**3)
    assert _codes(big) == ["W_UNITS_ASSUMED"]
    call("io.write", model="fixture:cube", path="m/cube.glb")
    small = envelope("io.read", path="m/cube.glb", units="mm")
    assert call("io.read", path="m/cube.glb", units="mm").data["volume_mm3"] == pytest.approx(1e-6, rel=1e-6)
    assert _codes(small) == ["W_UNITS_ASSUMED"] and small["data"]["restored"] == "embedded"


def test_stale_sidecar_sets_no_unit(tmp_path: Path) -> None:
    """A sidecar that no longer matches its file is not used for the unit (review rev-io-use F8). (1) io.write
    sidecar=false over a file that had one deletes the old record: the cylinder written in mm then reads in mm
    (V of fixture:cylinder) with W_UNITS_ASSUMED, not x25.4^3. (2) A box STL written in inches and edited afterwards
    (every vertex moved by 1 file unit: same volume) reads as mm with W_UNITS_ASSUMED naming the stale unit:
    V = 6000 / 25.4^3 = 0.366142 mm3."""
    call("io.write", model="fixture:box", path="s/part.stl", units="in")
    side = _root() / "s" / "part.stl.cadforai.json"
    assert side.is_file()
    res = call("io.write", model="fixture:cylinder", path="s/part.stl", sidecar=False)
    assert not side.exists() and "removed the old part.stl.cadforai.json" in res.summary
    _cyl, exact = fixture_model("cylinder")
    back = envelope("io.read", path="s/part.stl")
    assert call("io.read", path="s/part.stl").data["volume_mm3"] == pytest.approx(exact["volume_mm3"], rel=1e-6)
    assert _codes(back) == ["W_UNITS_ASSUMED"] and back["data"]["units_source"] == "assumed"
    call("io.write", model="fixture:box", path="s/edited.stl", units="in")
    stl = _root() / "s" / "edited.stl"
    data = bytearray(stl.read_bytes())
    rec = np.frombuffer(bytes(data[84:]), dtype=[("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")]).copy()
    rec["v"][:, :, 0] += 1.0
    stl.write_bytes(bytes(data[:84]) + rec.tobytes())
    edited = envelope("io.read", path="s/edited.stl")
    assert call("io.read", path="s/edited.stl").data["volume_mm3"] == pytest.approx(6000.0 / 25.4**3, rel=1e-6)
    assert "W_UNITS_ASSUMED" in _codes(edited) and edited["data"]["units_source"] == "assumed"
    assert any("unit in" in w["msg"] for w in edited["warn"] if w["code"] == "W_UNITS_ASSUMED")


def _open_box(tmp_path: Path) -> Path:
    corners = _box_corners()
    top = np.flatnonzero(corners[:, :, 2].min(axis=1) > 29.999)
    target = tmp_path / "open.stl"
    target.write_bytes(_stl_bytes(np.delete(corners, top, axis=0)))
    return target


def test_heal_before_as_kind_mesh(tmp_path: Path) -> None:
    """as_kind=mesh on an open STL raises E_MODEL_INVALID with the retry heal=true; following the retry heals first
    and returns the mesh (review rev-io-correct F11): V = 10 x 20 x 30 = 6000 from the stubbed repair."""
    target = _open_box(tmp_path)
    with pytest.raises(CadError) as info:
        call("io.read", path=target.as_posix(), units="mm", as_kind="mesh")
    assert info.value.code == "E_MODEL_INVALID" and info.value.retry == {"heal": True}
    repaired, _ = fixture_model("box")
    with stub_op("mesh.repair", returns={"holes_filled": 1, "watertight": True}, models={"out": repaired}) as calls:
        res = call("io.read", path=target.as_posix(), units="mm", as_kind="mesh", **info.value.retry)
    assert len(calls) == 1 and res.data["kind"] == "mesh" and res.data["volume_mm3"] == pytest.approx(6000.0)
    assert res.data["healed"] is True and res.method == "exact_mesh"


def test_heal_reports_a_voxel_rebuild(tmp_path: Path) -> None:
    """heal=true keeps mesh.repair's method and accuracy (review rev-io-use F3, rev-io-correct F12): a voxel rebuild
    (method voxel, accuracy abs_mm 0.05) is reported as such with W_ESTIMATE, data healed true and the repair counts
    in the summary. Negative control: an exact repair keeps exact_mesh and warns nothing."""
    from cad_for_ai.core.result import Result

    target = _open_box(tmp_path)
    repaired, _ = fixture_model("box")

    def voxel(**_params: object) -> Result:
        data = {"holes_filled": 1, "watertight": True, "voxel_remeshed": True, "volume_delta_pct": 1.5}
        return Result(data=data, models={"out": repaired}, method="voxel", accuracy={"abs_mm": 0.05})

    with stub_op("mesh.repair", fn=voxel):
        env = envelope("io.read", path=target.as_posix(), units="mm", heal=True)
    assert env["method"] == "voxel" and env["accuracy"] == {"abs_mm": 0.05}
    assert env["data"]["healed"] is True and _codes(env) == ["W_ESTIMATE"]
    assert "healed by mesh.repair (holes_filled 1), voxel rebuild" in env["summary"]
    second = tmp_path / "open2.stl"
    shutil.copyfile(target, second)
    with stub_op("mesh.repair", returns={"holes_filled": 1, "watertight": True}, models={"out": repaired}):
        exact = envelope("io.read", path=second.as_posix(), units="mm", heal=True)
    assert exact["method"] == "exact_mesh" and "warn" not in exact and exact["data"]["healed"] is True


@pytest.mark.parametrize("open_part", [False, True])
def test_rotated_assembly_import_bounds_the_geometry_and_agrees_with_measurement(tmp_path: Path, open_part) -> None:
    """The first tetrahedron's four transformed y values are -2, 4, 2 and -2.
    Its empty local (10, 5) corner would reach y=8. A second instance fixes the outer x and lower y limits.
    """
    vertices = [(0, 0, 0), (10, 0, 0), (0, 5, 0), (0, 0, 2)]
    triangles = [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]
    if open_part:
        triangles.pop()
    vs = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in vertices)
    ts = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in triangles)
    source = tmp_path / "tilted.3mf"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr(
            "3D/3dmodel.model",
            f'<model unit="millimeter" xmlns="{CORE}"><resources><object id="1" type="model"><mesh>'
            f"<vertices>{vs}</vertices><triangles>{ts}</triangles></mesh></object></resources><build>"
            '<item objectid="1" transform="0.8 0.6 0 -0.6 0.8 0 0 0 1 1 -2 3"/>'
            '<item objectid="1" transform="1 0 0 0 1 0 0 0 1 20 -12 -6"/></build></model>',
        )
    read = call("io.read", path=source.as_posix(), save_as="placed")
    assert read.data["kind"] == "asm"
    assert read.data["bbox_min_mm"] == pytest.approx([-2, -12, -6])
    assert read.data["bbox_max_mm"] == pytest.approx([30, 4, 5])
    summary = call("measure.summary", model="placed@v1").data
    bounds = call("measure.bbox", model="placed@v1").data
    for key in ("min_mm", "max_mm"):
        assert read.data["bbox_" + key] == pytest.approx(summary["bbox_" + key])
        assert read.data["bbox_" + key] == pytest.approx(bounds[key])
    assert summary["size_mm"] == pytest.approx([32, 16, 11])


def _3mf_two_items(target: Path, open_second: bool) -> None:
    """A 3MF (zipfile + text, an independent writer) of two unit cubes as two build items, x 0 and x 5 (mm); the
    second loses its top face when open_second."""
    vs = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in UNIT_CUBE_V)
    tri_b = UNIT_CUBE_T[:2] + UNIT_CUBE_T[4:] if open_second else UNIT_CUBE_T
    obj = []
    for oid, tris in ((1, UNIT_CUBE_T), (2, tri_b)):
        ts = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in tris)
        obj.append(f'<object id="{oid}" type="model"><mesh><vertices>{vs}</vertices><triangles>{ts}</triangles>'
                   "</mesh></object>")  # fmt: skip
    xml = (
        f'<model unit="millimeter" xmlns="{CORE}"><resources>{"".join(obj)}</resources><build>'
        '<item objectid="1"/><item objectid="2" transform="1 0 0 0 1 0 0 0 1 5 0 0"/></build></model>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("3D/3dmodel.model", xml)
    target.write_bytes(buf.getvalue())


def test_heal_repairs_each_open_part_of_an_assembly(tmp_path: Path) -> None:
    """A 3MF of two build items, the second an open unit cube (its top removed): heal=false keeps it a surface with
    W_NOT_SOLID; heal=true repairs that part through mesh.repair (stubbed: a closed unit cube), so the asm holds two
    meshes, V = 2 x 1 mm3 (review rev-io-correct F18)."""
    target = tmp_path / "two.3mf"
    _3mf_two_items(target, open_second=True)
    plain = envelope("io.read", path=target.as_posix())
    assert plain["data"]["kind"] == "asm" and "W_NOT_SOLID" in _codes(plain) and "volume_mm3" not in plain["data"]
    cube, _ = fixture_model("cube", size_mm=1.0)
    with stub_op("mesh.repair", returns={"holes_filled": 1, "watertight": True}, models={"out": cube}) as calls:
        healed = call("io.read", path=target.as_posix(), heal=True)
    assert len(calls) == 1 and healed.data["kind"] == "asm" and healed.data["healed"] is True
    assert healed.data["volume_mm3"] == pytest.approx(2.0, rel=1e-9)


def test_assembly_as_mesh_is_a_tessellation_with_part_names(tmp_path: Path) -> None:
    """A STEP assembly of two B-rep boxes and a cylinder read as_kind=mesh: method tess with accuracy.abs_mm (not
    exact, review rev-io-correct F19), and every part keeps its own labels (F14): 6 + 6 + 3 = 15 faces, names
    qualified by part. V = 2 x 6000 + the cylinder's within its tessellation (rel 1e-3)."""
    pytest.importorskip("OCP")
    from cad_for_ai.kernel.asm import AsmModel, PartRef
    from cad_for_ai.lib.formats import step

    box, _ = fixture_model("box", kernel="brep")
    cyl, exact = fixture_model("cylinder", kernel="brep")
    moves = {}
    for part, dx in (("b", 50.0), ("c", 100.0)):
        moves[part] = np.eye(4)
        moves[part][0, 3] = dx
    asm = AsmModel(
        parts={"a": PartRef(box.version_hash(), "a"), "b": PartRef(box.version_hash(), "b"),
               "c": PartRef(cyl.version_hash(), "c")},
        placements=moves,
    ).with_parts({"a": box, "b": box, "c": cyl})  # fmt: skip
    target = _root() / "asm.step"
    step.write_step(asm, target, sidecar=False)
    res = call("io.read", path="asm.step", as_kind="mesh")
    assert res.method == "tess" and res.accuracy["abs_mm"] > 0
    assert res.data["faces"] == 15
    names = _model(res.models["out"]).names.names()
    assert len(names) == 15 and all(n.split(".")[0].split("_")[0] in ("a", "b", "c") for n in names)
    assert res.data["volume_mm3"] == pytest.approx(12000.0 + exact["volume_mm3"], rel=1e-3)
    written = call("io.write", model=asm, path="out/asm.3mf")
    assert written.method == "tess"
    merged = call("io.write", model=asm, path="out/asm.stl")
    assert merged.method == "tess"


def test_base64_sent_as_text_gets_a_retry(tmp_path: Path) -> None:
    """Base64 of a binary STL sent without encoding=base64 fails with E_PARAM_RANGE param encoding and the retry
    encoding=base64 (review rev-io-use F7), with and without format=; the retry reads V = 6000."""
    data = _stl_bytes(_box_corners())
    text = base64.b64encode(data).decode("ascii")
    for fmt in ("stl", None):
        with pytest.raises(CadError) as info:
            call("io.read", content=text, format=fmt, units="mm")
        assert info.value.code == "E_PARAM_RANGE" and info.value.param == "encoding"
        assert info.value.retry == {"encoding": "base64"}
    res = call("io.read", content=text, format="stl", units="mm", **info.value.retry)
    assert res.data["volume_mm3"] == pytest.approx(6000.0)
    with pytest.raises(CadError) as info:
        call("io.info", content=text, format="3mf")
    assert info.value.retry == {"encoding": "base64"}


def test_edited_buffer_or_material_is_not_served_from_the_cache(tmp_path: Path) -> None:
    """Files a reader opens besides its own are cache dependencies (review rev-io-correct F17): a glTF whose .bin is
    rewritten (positions x2, JSON unchanged) reads V = 8 x 1000 mm3 fresh, not the cached 1000; an OBJ whose .mtl
    colour changes reads the new colour. Negative control: an unchanged re-read is served from the cache."""
    import trimesh

    folder = _root() / "g"
    folder.mkdir(parents=True, exist_ok=True)
    cube = trimesh.creation.box((0.01, 0.01, 0.01))
    files = trimesh.exchange.gltf.export_gltf(trimesh.Scene(cube), embed_buffers=False)
    for fname, blob in files.items():
        (folder / fname).write_bytes(blob)
    gltf = next(n for n in files if n.endswith(".gltf"))
    first = envelope("io.read", path=f"g/{gltf}")
    again = envelope("io.read", path=f"g/{gltf}")
    assert first["data"]["volume_mm3"] == pytest.approx(1000.0, rel=1e-6) and again["meta"].get("cached") is True
    doc = json.loads(files[gltf])
    acc = doc["accessors"][doc["meshes"][0]["primitives"][0]["attributes"]["POSITION"]]
    view = doc["bufferViews"][acc["bufferView"]]
    binary = bytearray((folder / doc["buffers"][view["buffer"]]["uri"]).read_bytes())
    start = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
    pos = np.frombuffer(bytes(binary[start : start + 12 * acc["count"]]), dtype="<f4") * 2.0
    binary[start : start + 12 * acc["count"]] = pos.astype("<f4").tobytes()
    (folder / doc["buffers"][view["buffer"]]["uri"]).write_bytes(bytes(binary))
    edited = envelope("io.read", path=f"g/{gltf}")
    assert edited["meta"].get("cached") is not True
    assert edited["data"]["volume_mm3"] == pytest.approx(8000.0, rel=1e-6)
    folder = _root() / "o"
    folder.mkdir(parents=True, exist_ok=True)
    faces = "".join(f"f {a + 1} {b + 1} {c + 1}\n" for a, b, c in UNIT_CUBE_T)
    verts = "".join(f"v {x} {y} {z}\n" for x, y, z in UNIT_CUBE_V)
    (folder / "c.obj").write_text(f"mtllib c.mtl\n{verts}usemtl paint\n{faces}", encoding="utf-8")
    (folder / "c.mtl").write_text("newmtl paint\nKd 0 0 1\n", encoding="utf-8")
    blue = call("io.read", path="o/c.obj", units="mm")
    assert _model(blue.models["out"]).materials[0].base_color[:3] == pytest.approx((0.0, 0.0, 1.0))
    (folder / "c.mtl").write_text("newmtl paint\nKd 1 0 0\n", encoding="utf-8")
    red = envelope("io.read", path="o/c.obj", units="mm")
    assert red["meta"].get("cached") is not True
    assert cad.load(red["models"]["out"]).materials[0].base_color[:3] == pytest.approx((1.0, 0.0, 0.0))


def test_identical_bytes_with_and_without_a_sidecar_read_differently(tmp_path: Path) -> None:
    """Two byte-identical STLs, one with an inch sidecar and one without (io.write sidecar=false): each read must
    describe its own file (rev-io-use F1). The core keys a FileIn by content only (core issue fix-io/C1), so the
    second read is served the first file's cached envelope (scale 25.4, no W_UNITS_ASSUMED)."""
    call("io.write", model="fixture:box", path="c/inch.stl", units="in")
    call("io.write", model="fixture:box", path="c/plain.stl", units="in", sidecar=False)
    assert (_root() / "c" / "inch.stl").read_bytes() == (_root() / "c" / "plain.stl").read_bytes()
    call("io.read", path="c/inch.stl")
    plain = envelope("io.read", path="c/plain.stl")
    assert plain["data"]["units_source"] == "assumed" and "W_UNITS_ASSUMED" in _codes(plain)


def test_a_sidecar_created_after_a_read_is_read(tmp_path: Path) -> None:
    """A read records the sidecar it looked for and did not find as a cache dependency (absent), so a sidecar that
    appears later is read instead of a cache hit: fixture:box (10 x 20 x 30 = 6000 mm3) written in inches reads
    without its record in assumed mm, V = 6000 / 25.4^3 = 0.366142 mm3 with W_UNITS_ASSUMED; with the record put
    back the same bytes read in inches, V = 6000 mm3."""
    call("io.write", model="fixture:box", path="late/box.stl", units="in")
    side = _root() / "late" / "box.stl.cadforai.json"
    kept = side.read_bytes()
    side.unlink()
    first = envelope("io.read", path="late/box.stl")
    assert first["data"]["units_source"] == "assumed" and "W_UNITS_ASSUMED" in _codes(first)
    assert call("io.read", path="late/box.stl").data["volume_mm3"] == pytest.approx(6000.0 / 25.4**3, rel=1e-6)
    side.write_bytes(kept)
    second = envelope("io.read", path="late/box.stl")
    assert second["data"]["units_source"] != "assumed" and "W_UNITS_ASSUMED" not in _codes(second)
    assert call("io.read", path="late/box.stl").data["volume_mm3"] == pytest.approx(6000.0, rel=1e-6)
