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
