"""Confirm formed volumes and bend lines against independent geometric references."""

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.model import raw_ref
from cad_for_ai.kernel.select import select
from cad_for_ai.testing import call, envelope, fixture_model

pytestmark = pytest.mark.brep
FLAT = "fixture:part_sheet_flat:w_mm=40,h_mm=40,t_mm=1"
WALL = "fixture:part_sheet_l:a_mm=30,b_mm=24,w_mm=30"


@pytest.mark.parametrize("kind,lift", [("dimple", 2), ("emboss", 1), ("louver", 3)])
def test_press(kind, lift):
    r = call("sheet.form_tool", model=FLAT, face="base.face", tool=kind, at_mm=[[-8, 2], [8, 2]], depth_mm=lift)
    d = r.data
    model = r.models["out"]
    assert d["features"] == 2
    assert model.sheet is None and d["blank_volume_mm3"] == pytest.approx(1600)
    assert d["relief_mm3"] == pytest.approx(0.8 if kind == "louver" else 0)
    assert d["volume_mm3"] == pytest.approx(1600 - d["relief_mm3"])
    assert model.bbox()[1][2] == pytest.approx(lift, rel=0.02)
    assert envelope("check.solid", model=model)["verdict"] == "pass"
    area = call("measure.summary", model=model).data["area_mm2"]
    assert area > 2 * 1600 + 40 * 4
    assert r.verdict == "warn"


@pytest.mark.parametrize(
    "bad",
    [
        {"at_mm": []},
        {"at_mm": [[18, 0]]},
        {"at_mm": [[1, 2], [2, 3]]},
        {"at_mm": [[80, 0]]},
        {"depth_mm": 10},
        {"tool": "dimple", "length_mm": 15},
    ],
)
def test_invalid_press(bad):
    params = {"model": FLAT, "face": "base.face", "tool": "emboss", "at_mm": [[0, 0]], "depth_mm": 1}
    with pytest.raises(CadError) as err:
        call("sheet.form_tool", **{**params, **bad})
    assert err.value.code in {"E_PARAM_RANGE", "E_PARAM_CONFLICT"}


@pytest.mark.parametrize("angle,height,edge,position", [(90, 10, "e", 0.5), (45, -6, "w", 0.3), (60, 7, "s", 0.6)])
def test_jog(angle, height, edge, position):
    r = call(
        "sheet.jog",
        model=FLAT,
        edge=f"base.edge[{edge}]",
        offset_mm=height,
        angle_deg=angle,
        position_ratio=position,
        feature="step",
    )
    model = r.models["out"]
    flat = call("sheet.unfold", model=model)
    assert r.data["bends"] == 2 and r.data["flat_length_mm"] == pytest.approx(40)
    expected = (abs(height) - 1 - 3 * (1 - math.cos(math.radians(angle)))) / math.sin(math.radians(angle))
    assert r.data["run_mm"] == pytest.approx(expected)
    assert model.sheet and {"base.face", "step.web", "step.step"} <= set(model.names.names())
    assert model.bbox()[1][2] - model.bbox()[0][2] == pytest.approx(abs(height))
    assert model.face_props(model.names.ids("step.step")[0]).centroid_mm[2] == pytest.approx(
        math.copysign(abs(height) - 1, height)
    )
    assert flat.data["area_mm2"] == pytest.approx(1600)
    assert flat.data["flat_size_mm"] == pytest.approx([40, 40])
    assert sorted(row[-1] for row in flat.data["bends"]["rows"]) == [False, True]
    assert all(len(flat.models["out"].layers[k]) == 1 for k in ("BEND_UP", "BEND_DOWN"))
    assert envelope("check.solid", model=model)["verdict"] == "pass"


@pytest.mark.parametrize(
    "bad",
    [{"offset_mm": 1}, {"offset_mm": 41}, {"angle_deg": 0}, {"angle_deg": 180}, {"model": WALL}, {"position_ratio": 1}],
)
def test_invalid_jog(bad):
    params = {"model": FLAT, "edge": "base.edge[e]", "offset_mm": 10}
    with pytest.raises(CadError) as err:
        call("sheet.jog", **{**params, **bad})
    assert err.value.code != "E_INTERNAL"


@pytest.mark.parametrize("end,angle", [("first", 45), ("last", 30), ("both", 20), ("last", -12)])
def test_miter(end, angle):
    r = call("sheet.miter", model=WALL, vertices="fl.edge[tip]", angle_deg=angle, end=end)
    area = (2 if end == "both" else 1) * 200 * math.tan(math.radians(angle))
    assert r.data["removed_mm2"] == pytest.approx(area)
    assert r.data["flange_area_mm2"] == pytest.approx(600 - area)
    after = r.models["out"]
    assert "fl.edge[tip]" in after.edge_name_list()
    blank = call("sheet.unfold", model=after)
    original = call("sheet.unfold", model=WALL)
    assert blank.data["area_mm2"] == pytest.approx(original.data["area_mm2"] - area)
    assert envelope("check.solid", model=after)["verdict"] == "pass"


def test_vertex_miter():
    model, _ = fixture_model("part_sheet_l", a_mm=30, b_mm=24, w_mm=30)
    idx = int(np.argmax([model.vertex_point(i)[2] for i in range(len(model.vertices()))]))
    result = call("sheet.miter", model=model, vertices=raw_ref(model, "vertex", idx), angle_deg=45)
    assert result.data["flange_area_mm2"] == pytest.approx(400)


@pytest.mark.parametrize("bad", [{"vertices": "base.face"}, {"vertices": "bogus"}, {"angle_deg": 0}, {"angle_deg": 90}])
def test_invalid_miter(bad):
    params = {"model": WALL, "vertices": "fl.edge[tip]", "angle_deg": 30}
    with pytest.raises(CadError) as err:
        call("sheet.miter", **{**params, **bad})
    assert err.value.code != "E_INTERNAL"


def test_a_miter_keeps_the_tag_on_its_flange():
    """The flange that is cut keeps its tag, with the area that is left; the tag on the base stays there."""
    model = call("model.tag", model=WALL, name="wall", select="face(near=(28, 0, 12))").models["out"]
    model = call("model.tag", model=model, name="floor", select="base.face").models["out"]
    before = model.face_props(select(model, "wall").ids[0])
    r = call("sheet.miter", model=model, vertices="fl.edge[tip]", angle_deg=30)
    after = r.models["out"]
    (wall,) = (after.face_props(i) for i in select(after, "wall").ids)
    assert before.name.startswith("fl.") and wall.name == before.name
    assert wall.area_mm2 == pytest.approx(r.data["flange_area_mm2"]) and wall.area_mm2 < before.area_mm2
    assert select(after, "floor").names == ("base.face",)
