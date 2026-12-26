"""Exercise OpenUSD in ASCII, crate, package and composed stages."""

import math
import zipfile
from pathlib import Path

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope

pytest.importorskip("pxr")

HERE = Path(__file__).resolve().parents[2] / "data" / "io"
HEADER = '#usda 1.0\n(\n    metersPerUnit = 0.001\n    upAxis = "Z"\n)\n'


def save(ws, text):
    (ws.root / "model.usda").write_text(text, encoding="utf-8")
    return "model.usda"


@pytest.mark.parametrize("ext", ["usda", "usdc", "usdz"])
def test_formats(ws, ext):
    from pxr import Sdf, Usd, UsdUtils

    cube = ws.root / "model.usda"
    cube.write_bytes((HERE / "usd_cube.usda").read_bytes())
    dest = cube.with_suffix("." + ext)
    if ext == "usdc":
        assert Usd.Stage.Open(str(cube)).Export(str(dest))
    if ext == "usdz":
        assert UsdUtils.CreateNewUsdzPackage(Sdf.AssetPath(str(cube)), str(dest))
    r = call("io.usd", path=dest.name)
    assert r.data["prims"] == r.data["closed"] == 1
    assert r.data["volume_mm3"] == pytest.approx(1000)
    assert r.data["scale_applied"] == 10
    assert r.models["out"].to_mesh().volume_mm3() == pytest.approx(1000)
    assert call("io.usd", path=dest.name, units="mm").data["volume_mm3"] == pytest.approx(1)
    auto = call("io.read", path=dest.name)
    assert auto.data["format"] == "usd" and auto.data["kind"] == "surface" and auto.data["watertight"]


def test_mesh(ws):
    path = save(
        ws,
        HEADER
        + """
def Mesh "panel"
{
    uniform token subdivisionScheme = "none"
    point3f[] points = [(0,0,0),(4,0,0),(4,4,0),(2,2,0),(0,4,0)]
    int[] faceVertexCounts = [5]
    int[] faceVertexIndices = [0,1,2,3,4]
    texCoord2f[] primvars:st = [(0,0),(1,0),(1,1),(.5,.5),(0,1)] (
        interpolation = "faceVarying"
    )
    color3f[] primvars:displayColor = [(1,0,0)]
}
""",
    )
    r = call("io.usd", path=path)
    assert r.data["closed"] == 0 and r.data["volume_mm3"] is None
    surf = r.models["out"]
    assert surf.area_mm2() == pytest.approx(12)
    assert surf.attrs["uv"].shape == (9, 2)
    assert np.all(surf.attrs["color"] == [1, 0, 0, 1])
    assert len(surf.tris) == 3


def test_world_transform_and_visibility(ws):
    path = save(
        ws,
        HEADER.replace('"Z"', '"Y"')
        + """
def Xform "assembly"
{
    double3 xformOp:translate = (2,3,4)
    uniform token[] xformOpOrder = ["xformOp:translate"]
    def Cube "block"
    {
        double size = 2
        float3 xformOp:scale = (-1,2,1)
        uniform token[] xformOpOrder = ["xformOp:scale"]
    }
    def Sphere "hidden"
    {
        token visibility = "invisible"
    }
}
""",
    )
    r = call("io.usd", path=path)
    assert r.data["prims"] == 1 and r.data["volume_mm3"] == pytest.approx(16)
    assert r.data["nodes"]["rows"][0][0] == "/assembly/block"
    model = r.models["out"]
    assert np.asarray(model.bbox()) == pytest.approx(np.array([[1, -5, 1], [3, -3, 5]]))
    assert model.to_mesh().volume_mm3() == pytest.approx(16)


def test_local_layers(ws):
    (ws.root / "source.usda").write_text(HEADER + 'def Cube "shape" {\n double size = 3\n}\n')
    path = save(ws, HEADER + 'def "visible" (references=@source.usda@</shape>) {}\n')
    assert call("io.usd", path=path).data["volume_mm3"] == pytest.approx(27)
    assert call("io.read", path=path).models["out"].to_mesh().volume_mm3() == pytest.approx(27)
    (ws.root / "source.usda").write_text(HEADER + 'def Cube "shape" {\n double size = 4\n}\n')
    assert call("io.read", path=path).models["out"].to_mesh().volume_mm3() == pytest.approx(64)
    with zipfile.ZipFile(ws.root / "composed.usdz", "w") as archive:
        for name in ("model.usda", "source.usda"):
            archive.write(ws.root / name, name)
    assert call("io.usd", path="composed.usdz").data["volume_mm3"] == pytest.approx(64)


def test_units_and_time(ws):
    path = save(
        ws,
        HEADER
        + """
def Cylinder "shaft"
{
    double radius = 3
    double height = 8
    uniform token axis = "X"
    double3 xformOp:translate.timeSamples = {0:(0,0,0), 2:(4,0,0)}
    uniform token[] xformOpOrder = ["xformOp:translate"]
}
""",
    )
    r = call("io.usd", path=path, frame=1)
    assert r.data["time_code"] == 1
    assert r.data["volume_mm3"] == pytest.approx(math.pi * 9 * 8, rel=0.001)
    assert r.models["out"].bbox()[0] == pytest.approx((-2, -3, -3))
    assert r.models["out"].bbox()[1] == pytest.approx((6, 3, 3))
    assert call("io.usd", path=path, units="in").data["volume_mm3"] == pytest.approx(r.data["volume_mm3"] * 25.4**3)


@pytest.mark.parametrize("ref", ["../other.usda", "/remote.usda", "https://example.invalid/part.usda"])
def test_confined_composition(ws, ref):
    path = save(ws, HEADER + f'def "thing" (references=@{ref}@</x>) {{}}\n')
    with pytest.raises(CadError) as err:
        call("io.usd", path=path)
    assert err.value.code == "E_PATH_OUTSIDE"


def test_invalid(ws):
    with zipfile.ZipFile(ws.root / "bad.usdz", "w") as archive:
        archive.writestr("../escaped.usda", HEADER)
    assert envelope("io.usd", path="bad.usdz")["error"]["code"] == "E_PATH_OUTSIDE"
    assert not (ws.root.parent / "escaped.usda").exists()
    save(ws, "invalid USD input")
    assert envelope("io.usd", path="model.usda")["error"]["code"] == "E_MODEL_LOAD"
    assert envelope("io.usd", path="model.usda", units="bad")["error"]["code"] == "E_PARAM_RANGE"


# --- scenes of several bodies ------------------------------------------------------------------------------------------

BOX = ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))


def boxes(*parts, colour=False) -> str:
    """The body of a mesh prim that holds boxes: (size, lowest corner, faces outwards or not)."""
    points, faces = [], []
    for size, at, outwards in parts:
        faces += [[len(points) + i for i in face[:: 1 if outwards else -1]] for face in BOX]
        points += [tuple(np.add(at, np.multiply(size, c)).tolist()) for c in np.ndindex(2, 2, 2)]
    text = f"""
    uniform token subdivisionScheme = "none"
    point3f[] points = [{", ".join(str(q) for q in points)}]
    int[] faceVertexCounts = [{", ".join("4" for _ in faces)}]
    int[] faceVertexIndices = [{", ".join(str(i) for face in faces for i in face)}]
"""
    if colour:  # red and green tell the x and y of a corner, blue its z
        where = np.array([points[i] for face in faces for i in face]) / 100
        rows = ", ".join(str(tuple(row)) for row in where.tolist())
        text += f'    color3f[] primvars:displayColor = [{rows}] (interpolation = "faceVarying")\n'
    return text


def prim(name: str, *parts, extra: str = "", colour: bool = False) -> str:
    return f'def Mesh "{name}"\n{{{boxes(*parts, colour=colour)}{extra}}}\n'


def faulty(env: dict) -> list[str]:
    return [w["msg"] for w in env.get("warn", []) if w["code"] == "W_BODIES_FAULTY"]


BIG, SMALL = ((10, 10, 10), (0, 0, 0)), ((8, 8, 8), (20, 0, 0))  # 1000 and 512 mm3, beside each other


@pytest.mark.parametrize("prims", [1, 2])
def test_a_body_that_is_inside_out_is_turned_round(ws, prims):
    """A 10 mm cube and beside it an 8 mm cube whose faces are listed the wrong way round, as two prims or in one: 1512 mm3 in
    the reply, in the saved surface, in the solid made of it and in a file written from it. The warning names the cube, and
    the colour of each corner stays at its corner."""
    good, bad = (*BIG, True), (*SMALL, False)
    scene = (
        prim("both", good, bad, colour=True)
        if prims == 1
        else prim("a", good, colour=True) + prim("b", bad, colour=True)
    )
    path = save(ws, HEADER + scene)
    env = envelope("io.usd", path=path, save_as="scene")
    assert env["data"]["volume_mm3"] == pytest.approx(1512) and env["data"]["closed"] == prims
    assert sum(row[-1] for row in env["data"]["nodes"]["rows"]) == pytest.approx(1512)
    words = "1 body is inside out, turned round: 512 mm3 at (24, 4, 4)"
    assert faulty(env) == [f"model.usda: {words}; as a solid 1512 mm3, the plain sum is 488 mm3 (+210 %)"]
    look = call("measure.summary", model="scene").data
    assert look["volume_mm3"] == pytest.approx(1512) and look["bodies"] == 2 and look["valid"] is True
    assert call("check.solid", model="scene").verdict == "pass"
    model = call("io.usd", path=path).models["out"]
    corners = np.asarray(model.verts)[np.asarray(model.tris).reshape(-1)]
    assert model.attrs["color"][:, :3] == pytest.approx(corners / 100, abs=1e-6)
    call("io.write", model="scene", path="scene.stl")
    assert call("io.read", path="scene.stl", units="mm").data["volume_mm3"] == pytest.approx(1512)
    for params in ({"as_kind": "mesh"}, {"heal": True}):
        solid = envelope("io.read", path=path, save_as="solid", **params)
        assert solid["data"]["kind"] == "mesh" and len(faulty(solid)) == 1
        assert call("measure.mass", model="solid", density_g_cm3=1.0).data["mass_g"] == pytest.approx(1.512)


def test_the_scene_itself_is_judged_as_it_is(ws):
    """The same two cubes: read as a surface they are as in the file, 1000 - 512 = 488 mm3 as the plain sum, with a warning
    that says nothing of turning; check.solid of the file finds the small one inside out."""
    path = save(ws, HEADER + prim("a", (*BIG, True)) + prim("b", (*SMALL, False)))
    env = envelope("io.read", path=path, as_kind="surface", save_as="scene")
    assert faulty(env)[0].startswith("model.usda: 1 body is inside out: 512 mm3 at (24, 4, 4); as a solid 1512 mm3")
    surface = call("io.read", path=path, as_kind="surface").models["out"]
    a, b, c = (np.asarray(surface.verts)[np.asarray(surface.tris)[:, k]] for k in range(3))
    assert np.einsum("ij,ij->", a, np.cross(b, c)) / 6 == pytest.approx(488)
    env = envelope("check.solid", model=path)
    assert env["verdict"] == "fail" and env["data"]["valid"] is False and env["data"]["bodies"] == 2
    assert "invalid: a body inside out" in env["summary"] and len(faulty(env)) == 1


def test_prims_that_overlap_count_once(ws):
    """Three prims: 1000 mm3, the same again, and one of 1000 that covers half of it: 1500 mm3 of material, as the solid made
    of the scene has. The prims stay prims of their own, each with its volume, and a mirrored one is no fault."""
    half = prim("c", ((10, 10, 10), (5, 0, 0), True))
    path = save(ws, HEADER + prim("a", (*BIG, True)) + prim("b", (*BIG, True)) + half)
    env = envelope("io.usd", path=path, save_as="scene")
    assert env["data"]["volume_mm3"] == pytest.approx(1500) and env["data"]["closed"] == 3
    assert [row[-1] for row in env["data"]["nodes"]["rows"]] == pytest.approx([1000] * 3)
    (msg,) = faulty(env)
    assert "1 body is there twice: 1000 mm3" in msg and "2 bodies overlap: 1000 + 1000 mm3" in msg
    assert "as a solid 1500 mm3, the plain sum is 3000 mm3 (-50 %)" in msg
    solid = envelope("io.read", path=path, as_kind="mesh")
    assert solid["data"]["volume_mm3"] == pytest.approx(1500) and solid["data"]["bodies"] == 1
    mirror = '    float3 xformOp:scale = (-1,1,1)\n    uniform token[] xformOpOrder = ["xformOp:scale"]\n'
    path = save(ws, HEADER + prim("a", (*BIG, True)) + prim("b", ((10, 10, 10), (20, 0, 0), True), extra=mirror))
    env = envelope("io.usd", path=path)
    assert env["data"]["volume_mm3"] == pytest.approx(2000) and "warn" not in env


def test_a_cavity_of_a_scene_stays_one(ws):
    """A box of 6 mm in the middle of a 10 mm cube, facing inwards, in the prim of the cube: a room of 216 mm3, no fault."""
    path = save(ws, HEADER + prim("hollow", (*BIG, True), ((6, 6, 6), (2, 2, 2), False)))
    env = envelope("io.usd", path=path, save_as="scene")
    assert env["data"]["volume_mm3"] == pytest.approx(784) and "warn" not in env
    assert call("measure.summary", model="scene").data["volume_mm3"] == pytest.approx(784)
    assert call("check.solid", model="scene").data["bodies"] == 1
