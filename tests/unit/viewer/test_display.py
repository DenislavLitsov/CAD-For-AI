"""Parse the encoded binary independently and check geometry, placements and picking ranges."""

import json
import math
import struct

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.asm import AsmModel, Coupling, Joint, PartRef
from cad_for_ai.kernel.flat import FlatModel
from cad_for_ai.kernel.mesh import Material
from cad_for_ai.kernel.model import Intent
from cad_for_ai.kernel.names import NameTable
from cad_for_ai.kernel.pointcloud import PointCloudModel
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.kernel.surface import SurfaceModel
from cad_for_ai.kernel.toolpath import COLUMNS, ToolpathModel
from cad_for_ai.testing import call, fixture_model
from cad_for_ai.viewer.display import _GLB, export_model


class Scene:
    def __init__(self, model, **options):
        self.raw, self.index = export_model(model, quality="0123abcd", **options)
        assert self.index["q"] == "0123abcd" and self.index["hash"] == model.version_hash()
        assert self.index["units"] == "mm" and self.index["cadforai_view"] == 1
        assert json.loads(json.dumps(self.index, allow_nan=False)) == self.index
        magic, version, length, n, tag = struct.unpack_from("<4sIII4s", self.raw)
        assert (magic, version, length, tag) == (b"glTF", 2, len(self.raw), b"JSON")
        self.doc = json.loads(self.raw[20 : 20 + n])
        assert self.doc["asset"]["version"] == "2.0"
        if not self.index["unsupported"]:
            count, tag = struct.unpack_from("<I4s", self.raw, 20 + n)
            assert tag == b"BIN\0" and count == length - n - 28
            assert self.doc["buffers"] == [{"byteLength": count}]
            self.payload = self.raw[28 + n :]
            for view in self.doc["bufferViews"]:
                assert view["byteOffset"] % 4 == 0
                assert view["byteOffset"] + view["byteLength"] <= len(self.payload)

    def array(self, number):
        acc = self.doc["accessors"][number]
        view = self.doc["bufferViews"][acc["bufferView"]]
        dtype = np.dtype({5123: "<u2", 5125: "<u4", 5126: "<f4"}[acc["componentType"]])
        n = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[acc["type"]]
        size = n * acc["count"]
        assert size * dtype.itemsize == view["byteLength"]
        values = np.frombuffer(self.payload, dtype=dtype, count=size, offset=view["byteOffset"]).reshape(-1, n)
        if "min" in acc:
            assert values.min(axis=0).tolist() == acc["min"] and values.max(axis=0).tolist() == acc["max"]
        return values

    def primitive(self, mode=4, node=1):
        m = self.doc["nodes"][node]["mesh"]
        (primitive,) = (p for p in self.doc["meshes"][m]["primitives"] if p["mode"] == mode)
        return primitive

    def rows(self, name):
        table = self.index[name]
        return [dict(zip(table["cols"], r, strict=True)) for r in table["rows"]]


@pytest.mark.parametrize(
    "largest,component,width", [(254, 5123, 2), (65534, 5123, 2), (65535, 5125, 4), (65536, 5125, 4)]
)
def test_index_width_preserves_restart_boundary_and_next_attribute(largest, component, width):
    out = _GLB(np.zeros(3))
    values = np.array([3, largest, 7], dtype=np.uint32)
    i = out.accessor(values, index=True)
    end = 3 * width
    assert out.doc["accessors"][i]["componentType"] == component
    assert out.doc["bufferViews"][0]["byteLength"] == end
    assert len(out.binary) == (end + 3) // 4 * 4
    assert out.binary[end:] == bytes(len(out.binary) - end)
    assert np.array_equal(np.frombuffer(out.binary, dtype=f"<u{width}", count=3), values)
    normal = np.array([[0, 0, 1]], dtype=float)
    out.accessor(normal)
    offset = out.doc["bufferViews"][1]["byteOffset"]
    assert offset % 4 == 0 and offset >= end
    assert np.array_equal(np.frombuffer(out.binary, dtype="<f4", count=3, offset=offset), normal[0])


def test_face_ranges_and_normals():
    model, _ = fixture_model("cube")
    scene = Scene(model)
    prim = scene.primitive()
    assert scene.doc["accessors"][prim["indices"]]["componentType"] == 5123
    idx = scene.array(prim["indices"]).reshape(-1, 3)
    coords = scene.array(prim["attributes"]["POSITION"])
    normals = scene.array(prim["attributes"]["NORMAL"])
    assert "COLOR_0" not in prim["attributes"]
    assert len(coords) == 24 and len(idx) == 12
    used = set()
    end = 0
    for face in scene.rows("faces"):
        begin = face["start"]
        assert begin == end
        end = begin + face["count"]
        ids = np.unique(idx[begin:end])
        assert used.isdisjoint(ids)
        used.update(ids)
        assert len(ids) == 4 and face["area_mm2"] == 100
        assert np.allclose(normals[ids], face["normal"])
        assert np.allclose(coords[ids].mean(axis=0) + scene.index["origin_mm"], face["centroid_mm"])
        assert model.names.name(face["label"]) == face["name"]
    assert end == len(idx) == scene.index["tess"]["tris"]
    lines = scene.array(scene.primitive(1)["attributes"]["POSITION"])
    expected = model.edge_names()
    assert len(lines) == 24
    for edge in scene.rows("edges"):
        assert edge["length_mm"] == 10
        start = 2 * edge["start"]
        assert np.allclose(lines[start : start + 2] + scene.index["origin_mm"], expected[edge["name"]])


def test_far_from_origin_and_repeatability(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source, _ = fixture_model("cube")
    translation = np.eye(4)
    translation[:3, 3] = [1e9, -3e8, 100]
    model = source.transform(translation)
    scene = Scene(model)
    assert scene.raw == Scene(model).raw
    root, child = scene.doc["nodes"]
    assert root["translation"] == pytest.approx([1e6, 0.105, 3e5])
    assert root["rotation"] == pytest.approx([-math.sqrt(0.5), 0, 0, math.sqrt(0.5)])
    assert root["scale"] == [0.001] * 3 and child["matrix"] == np.eye(4).ravel().tolist()
    p = scene.array(scene.primitive()["attributes"]["POSITION"])
    assert np.allclose(np.ptp(p, axis=0), [10, 10, 10])
    assert not list(tmp_path.iterdir())


def test_assembly_sharing_pose_and_driven_joint():
    cube, _ = fixture_model("cube")
    parts = {name: PartRef(cube.version_hash(), "part@v1") for name in ("pinion", "wheel", "base")}
    wheel = np.array([[0, -1, 0, 15], [1, 0, 0, 2], [0, 0, 1, 1], [0, 0, 0, 1]], dtype=float)
    model = AsmModel(
        parts=parts,
        placements={"wheel": wheel},
        joints=(
            Joint("input", "revolute", "base", "pinion", (0, 0, 0), range=(-90, 90)),
            Joint("output", "revolute", "base", "wheel", (15, 2, 1)),
        ),
        couplings=(Coupling("input", "output", -2),),
    ).with_parts({name: cube for name in parts})
    scene = Scene(model)
    assert len(scene.doc["meshes"]) == 1 and scene.index["tess"]["tris"] == 36
    assert scene.doc["nodes"][0]["children"] == [1, 2, 3]
    assert [r["name"] for r in scene.rows("parts")] == ["base", "pinion", "wheel"]
    for part in scene.rows("parts"):
        node = scene.doc["nodes"][part["node"]]
        transform = np.array(node["matrix"]).reshape(4, 4).T
        transform[:3, 3] += scene.index["origin_mm"]
        assert np.allclose(transform, model.pose({})[part["name"]])
        faces = [f for f in scene.rows("faces") if f["prim"] == part["node"] - 1]
        assert len(faces) == 6 and faces[0]["start"] == 0 and faces[-1]["start"] == 10
        assert all(f["name"].startswith(part["name"] + "/") for f in faces)
    driven = scene.rows("joints")[1]
    assert driven["driver"] == "input" and driven["ratio"] == -2 and driven["unit"] == "deg"
    assert driven["range"] is None and driven["origin_mm"] == [15, 2, 1]
    top = next(f for f in scene.rows("faces") if f["name"] == "wheel/cube.top")
    assert top["centroid_mm"] == [15, 2, 11]


def test_surface_corner_colors_and_labels():
    verts = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]])
    colors = np.repeat([[1, 0, 0, 1], [0, 1, 0, 1]], 3, axis=0)
    model = SurfaceModel(
        verts=verts,
        tris=np.array([[0, 1, 2], [0, 2, 3]]),
        labels=np.array([9, 4]),
        attrs={"color": colors},
        names=NameTable({9: "a.red", 4: "a.green"}),
    )
    scene = Scene(model)
    p = scene.primitive()
    assert scene.doc["materials"][p["material"]]["doubleSided"]
    assert [f["name"] for f in scene.rows("faces")] == ["a.green", "a.red"]
    rgba = scene.array(p["attributes"]["COLOR_0"])
    assert np.array_equal(rgba, colors[::-1])
    assert not scene.index["unsupported"]


def test_material_and_intent():
    cube, _ = fixture_model("cube")
    names = cube.names.copy()
    names.add("cube.top", [1], material=0)
    model = cube.evolve(
        names=names,
        materials=(Material("Red", (1, 0, 0, 1)),),
        tags={"pick": "cube.top"},
        intents=(
            Intent(id="sample", kind="dimension", targets=("cube.top", "cube.bottom"), params={"nominal_mm": 10}),
        ),
    )
    scene = Scene(model)
    assert scene.index["tags"] == {"pick": "cube.top"}
    assert scene.index["intents"][0]["params"]["nominal_mm"] == 10
    assert scene.index["materials"][0]["name"] == "Red"
    colors = scene.array(scene.primitive()["attributes"]["COLOR_0"])
    assert np.sum(np.all(colors == [1, 0, 0, 1], axis=1)) == 4


def test_nonmanifold_reduction_preserves_names():
    source, _ = fixture_model("cube")
    v, t, l = source.arrays()
    model = SurfaceModel(verts=v, tris=np.tile(t, (100, 1)), labels=np.tile(l, 100), names=source.names)
    digest = model.version_hash()
    scene = Scene(model, max_tris=12)
    assert scene.index["tess"]["decimated"] and scene.index["tess"]["tris"] <= 12
    assert {"W_LOW_RESOLUTION"} == set(scene.index["warn"])
    assert model.version_hash() == digest and len(model.tris) == 1200
    assert {r["name"] for r in scene.rows("faces")} == set(source.names.names())
    assert all(r["area_mm2"] == 10000 for r in scene.rows("faces"))
    with pytest.raises(CadError) as err:
        export_model(model, quality="0123abcd", max_tris=5)
    assert err.value.code == "E_TOO_LARGE"


def test_sketch_and_flat_paths():
    entities = [
        {"id": "e1", "type": "circle", "c": [3, 4], "r": 2},
        {"id": "e0", "type": "line", "p0": [0, 0], "p1": [1, 2]},
    ]
    sk = SketchModel(entities=entities, plane=((10, 20, 30), (1, 0, 0), (0, -1, 0)))
    flat = FlatModel(layers={"CUT": entities})
    for model, names, end in [(sk, ["e0", "e1"], [11, 20, 32]), (flat, ["CUT/e0", "CUT/e1"], [1, 2, 0])]:
        scene = Scene(model)
        rows = scene.rows("edges")
        assert [r["name"] for r in rows] == names
        points = scene.array(scene.primitive(1)["attributes"]["POSITION"]) + scene.index["origin_mm"]
        assert np.allclose(points[1], end)
        assert rows[1]["start"] == 1 and rows[1]["count"] == len(points) // 2 - 1
        assert np.allclose(points[2], points[-1])
        assert rows[1]["length_mm"] == pytest.approx(4 * math.pi, rel=0.01)


def test_points_and_unsupported_toolpath():
    points = np.array([[1, 2, 3], [2, 2, 2]], dtype=float)
    model = PointCloudModel(points=points, colors=np.array([[255, 0, 0], [0, 0, 255]]))
    scene = Scene(model)
    attrs = scene.primitive(0)["attributes"]
    assert np.allclose(scene.array(attrs["POSITION"]) + scene.index["origin_mm"], points)
    assert np.allclose(scene.array(attrs["COLOR_0"]), model.colors / 255)
    path = ToolpathModel(cols={k: np.array([0]) for k in COLUMNS}, header={"process": "laser"})
    unsupported = Scene(path)
    assert unsupported.index["unsupported"] and "meshes" not in unsupported.doc


@pytest.mark.brep
def test_brep_full_and_preview():
    model, _ = fixture_model("bracket", kernel="brep")
    full = Scene(model)
    low = Scene(model, preview=True)
    assert full.index["tess"]["tris"] > low.index["tess"]["tris"]
    assert low.index["tess"]["preview"] and low.index["tess"]["angle_deg"] == 20
    assert full.index["vertices"]["rows"]
    for face in full.rows("faces"):
        props = model.face_props(face["label"] - 1)
        assert props.name == face["name"]
        assert props.area_mm2 == face["area_mm2"]
        assert props.radius_mm == face["radius_mm"]
    capped = Scene(model, max_tris=500)
    assert capped.index["tess"]["tris"] <= 500 and capped.index["tess"]["coarsened"]
    assert "W_LOW_RESOLUTION" in capped.index["warn"]


def test_stl_round_trip_and_pick(ws):
    """A plain STL carries neither face labels nor units. Pick on the reconstructed geometry."""
    from cad_for_ai.kernel.select import select

    call("io.write", model="fixture:plate_holes", path="plate.stl", sidecar=False)
    original = (ws.root / "plate.stl").read_bytes()
    model = call("io.read", path="plate.stl", units="mm").models["out"]
    scene = Scene(model)
    holes = [f for f in scene.rows("faces") if f["type"] == "cyl"]
    assert len(holes) == 4
    for hole in holes:
        selected = select(model, hole["name"], one=True)
        assert selected.ids[0] == hole["label"]
        assert hole["radius_mm"] == pytest.approx(2.5, abs=1e-5)
        assert hole["count"] > 10
    assert (ws.root / "plate.stl").read_bytes() == original


def test_clustered_surface_keeps_distinct_ranges_and_areas():
    # A thin, unevenly tessellated sheet with two labels sharing its long boundary.
    x, y = np.meshgrid(np.linspace(0, 20, 81), np.linspace(0, 10, 41))
    verts = np.column_stack([x.ravel(), y.ravel(), np.zeros(x.size)])
    a = np.arange(x.size).reshape(x.shape)[:-1, :-1].ravel()
    tris = np.vstack([np.column_stack([a, a + 1, a + 81]), np.column_stack([a + 1, a + 82, a + 81])])
    labels = np.tile(np.where(verts[a, 0] < 10, 10, 20), 2)
    sheet = SurfaceModel(verts=verts, tris=tris, labels=labels, names=NameTable({10: "plate.left", 20: "plate.right"}))
    scene = Scene(sheet, max_tris=512)
    left, right = scene.rows("faces")
    assert left["area_mm2"] == right["area_mm2"] == 100
    assert left["centroid_mm"] == pytest.approx([5, 5, 0])
    assert right["centroid_mm"] == pytest.approx([15, 5, 0])
    assert left["count"] == right["start"]
    assert left["count"] + right["count"] <= 512
    assert min(left["count"], right["count"]) > 1
