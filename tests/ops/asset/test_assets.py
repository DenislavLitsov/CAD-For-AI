"""Exercise physical surface preservation, UV charts and pixel colors."""

import numpy as np
import pytest
import shapely
from PIL import Image

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.select import select
from cad_for_ai.testing import call, envelope, fixture_model


def test_materials():
    original = fixture_model("cube")[0]
    sha = original.version_hash()
    r = call(
        "asset.materials",
        model=original,
        assign={"cube.top": "paint_red", "cube.bottom": "dark"},
        palette={"dark": {"base_color": "#2266ab", "metallic": 0.3, "roughness": 0.4}},
    )
    assert r.data["materials"] == 2 and r.data["tris_assigned"] == 4
    m = r.models["out"]
    top = m.materials[m.names.material(m.names.ids("cube.top")[0])]
    bottom = m.materials[m.names.material(m.names.ids("cube.bottom")[0])]
    assert top.base_color == (1.0, 0.0, 0.0, 1.0)
    assert bottom.base_color == pytest.approx((34 / 255, 102 / 255, 171 / 255, 1))
    assert bottom.metallic == 0.3 and bottom.roughness == 0.4
    assert not original.materials and original.version_hash() == sha
    other = call("asset.materials", model=m, assign={"cube.top": "dark"})
    assert other.data["materials"] == 2 and other.data["tris_assigned"] == 2
    assert m.to_mesh().volume_mm3() == pytest.approx(1000)


@pytest.mark.parametrize("ref,expected", [("cube", 6), ("cylinder", 3), ("icosphere:k=2", None)])
def test_uv_unwrap(ref, expected):
    r = call("asset.uv_unwrap", model="fixture:" + ref, max_stretch_ratio=0.1)
    if expected is not None:
        assert r.data["islands"] == expected
    t = r.models["out"]
    assert t.stats()["watertight"]
    uv = t.attrs["uv"].reshape(-1, 3, 2)
    assert uv.min() >= 0 and uv.max() <= 1
    patches = shapely.polygons(uv)
    areas = shapely.area(patches)
    assert min(areas) > 0
    assert shapely.union_all(patches).area == pytest.approx(areas.sum(), abs=1e-8)
    assert areas.sum() == pytest.approx(r.data["coverage_ratio"])
    p, q, s = t.verts[t.tris].transpose(1, 0, 2)
    surface_area = np.linalg.norm(np.cross(q - p, s - p), axis=1) / 2.0
    distortion = float(np.max(abs(areas * r.data["atlas_scale_mm"] ** 2 / surface_area - 1)))
    assert distortion == pytest.approx(r.data["stretch_ratio"], abs=1e-9)
    assert distortion <= 0.1 + 1e-10
    assert not t.attrs["uv"].flags.writeable
    assert t.to_mesh().props[:2] == ("u", "v")


def test_chart_budget():
    loose = call("asset.uv_unwrap", model="fixture:icosphere:k=2", max_stretch_ratio=0.2)
    tight = call("asset.uv_unwrap", model="fixture:icosphere:k=2", max_stretch_ratio=0.01)
    assert tight.data["stretch_ratio"] <= 0.01 and tight.data["islands"] >= loose.data["islands"]


def test_texture_bake(ws):
    constant = call("asset.texture_bake", model="fixture:uv_cube", source="fixture:cube", size_px=64)
    assert constant.data["coverage_ratio"] == 1 and constant.data["colors"] == 1
    img = np.asarray(Image.open(ws.root / constant.files["texture"]))
    assert img.shape == (64, 64, 4) and (img == [204, 204, 204, 255]).all()
    src = call("asset.materials", model="fixture:cube", assign={"cube.top": "red"}).models["out"]
    stacked = envelope("asset.texture_bake", model="fixture:uv_cube", source=src, size_px=64)
    assert stacked["verdict"] == "warn" and stacked["data"]["overlapping_texels"] > 0
    unwrapped = call("asset.uv_unwrap", model=src).models["out"]
    baked = call("asset.texture_bake", model=unwrapped, source=src, size_px=128)
    assert baked.data["colors"] == 2
    assert baked.data["overlapping_texels"] == 0 and baked.data["transfer_mm"] == 0.0
    img = np.asarray(Image.open(ws.root / baked.files["texture"]))
    assert (img == [255, 0, 0, 255]).all(axis=-1).sum() > 1500
    assert np.mean(img[:, :, 3] > 0) == pytest.approx(baked.data["coverage_ratio"])


def test_vertex_colors(ws):
    target = call("asset.uv_unwrap", model="fixture:cube").models["out"]
    colors = (target.verts - target.verts.min(axis=0)) / 10
    src = target.evolve(attrs={"color": colors})
    result = call("asset.texture_bake", model=target, source=src, size_px=128)
    assert result.data["colors"] > 1000
    pixels = np.asarray(Image.open(ws.root / result.files["texture"]))
    assert np.all(pixels.max(axis=(0, 1)) == 255)


def test_lod():
    r = call("asset.lod", model="fixture:icosphere:k=3", ratios=[1, 0.5, 0.25])
    values = r.data["levels"]["rows"]
    assert [row[1] for row in values] == [1280, 640, 320]
    assert values[0][2] == 0 and 0 < values[1][2] < values[2][2]
    for i, level in enumerate(values):
        out = r.models[f"lod{i}"]
        assert len(out.tris) == level[1]
        assert out.stats()["watertight"] and out.to_mesh().bodies() == 1


def test_the_levels_have_the_tags_of_the_model():
    """A tag and a requirement written as filters, which cannot be read on the open surface that the levels are made of. Both
    levels have them, so nothing speaks of a loss."""
    part = call("model.tag", model="fixture:cylinder", name="walls", select="faces(type=cyl)").models["out"]
    part = call("model.intent", model=part, kind="no_seam", targets=["faces(type=cyl)"], id="smooth").models["out"]
    env = envelope("asset.lod", model=part, ratios=[1, 0.5], save_as="level")
    assert "lost" not in env["summary"] and not env.get("warn")
    for out in call("asset.lod", model=part, ratios=[1, 0.5]).models.values():
        (name,) = select(out, "walls").names
        assert name.endswith(".wall") and out.intents[0].targets == (name,)


@pytest.mark.parametrize(
    "op,kw",
    [
        ("materials", {"assign": {}}),
        ("materials", {"assign": {"cube.top": "a", "all": "b"}}),
        ("materials", {"assign": {"all": "a"}, "palette": {"a": [2, 0, 0]}}),
        ("materials", {"assign": {"cube.top": "red"}, "palette": {"red": {"texture": "../external.png"}}}),
        ("uv_unwrap", {"max_stretch_ratio": -1}),
        ("uv_unwrap", {"padding_ratio": 0.5}),
        ("texture_bake", {"source": "fixture:cube"}),
        ("texture_bake", {"source": "fixture:cube", "size_px": 9999}),
        ("lod", {"ratios": [2]}),
        ("lod", {"ratios": [0.01]}),
        ("lod", {"ratios": []}),
    ],
)
def test_invalid(op, kw):
    with pytest.raises(CadError) as err:
        call("asset." + op, model="fixture:cube", **kw)
    assert err.value.code != "E_INTERNAL"
