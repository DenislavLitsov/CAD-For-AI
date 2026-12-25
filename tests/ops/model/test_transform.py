"""Acceptance tests of model.transform (section 8.5): composition order, every model kind, names kept."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef
from cad_for_ai.kernel.flat import FlatModel
from cad_for_ai.kernel.pointcloud import PointCloudModel
from cad_for_ai.kernel.select import select
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.kernel.toolpath import COLUMNS, FDM_COLUMNS, ToolpathModel
from cad_for_ai.testing import approx, call, envelope, fixture_model


def test_translate_rotate_scale_mirror_mesh() -> None:
    """fixture:cube (x, y -5..5, z 0..10): rotate 90 deg about z then move +5 in x gives x 0..10, y -5..5; scale 2
    about the origin gives V = 8 x 1000; mirror x keeps V = 1000 (triangles flipped outward) and the face named
    side[+x] then faces -x."""
    res = call("model.transform", model="fixture:cube", translate_mm=[5, 0, 0], rotate_deg=[0, 0, 90])
    assert res.data["bbox_min_mm"] == approx([0.0, -5.0, 0.0], abs=1e-12)
    assert res.data["bbox_max_mm"] == approx([10.0, 5.0, 10.0], abs=1e-12)
    assert call("model.transform", model="fixture:cube", scale=2).models["out"].volume_mm3() == approx(8000.0)
    mirrored = call("model.transform", model="fixture:cube", mirror="x").models["out"]
    assert mirrored.volume_mm3() == approx(1000.0)
    side = mirrored.face_props(mirrored.names.ids("cube.side[+x]")[0])
    assert side.normal == approx((-1.0, 0.0, 0.0), abs=1e-12)


def test_rotation_order_and_axis_angle() -> None:
    """rotate_deg = (90, 0, 90) is extrinsic: x first, then z. A box 10 x 20 x 30: Rx(90) maps the extents to
    (10, 30, 20), then Rz(90) to (30, 10, 20). An axis-angle turn of 180 deg about +z through about (5, 0, 0) moves the
    cube's centre (0, 0, 5) to (10, 0, 5); an axis with angle 0 is the identity (no error: a sweep may start at 0);
    an angle without an axis is E_PARAM_MISSING on axis."""
    res = call("model.transform", model="fixture:box", rotate_deg=[90, 0, 90])
    ext = np.asarray(res.data["bbox_max_mm"]) - np.asarray(res.data["bbox_min_mm"])
    assert ext == approx([30.0, 10.0, 20.0], abs=1e-9)
    res = call("model.transform", model="fixture:cube", axis="+z", angle_deg=180, about_mm=[5, 0, 0])
    lo, hi = np.asarray(res.data["bbox_min_mm"]), np.asarray(res.data["bbox_max_mm"])
    assert (lo + hi) / 2 == approx([10.0, 0.0, 5.0], abs=1e-9)
    same = call("model.transform", model="fixture:cube", axis="+z", angle_deg=0)  # 0 deg: one point of a sweep
    assert np.asarray([same.data["bbox_min_mm"], same.data["bbox_max_mm"]]) == approx(
        np.array([[-5.0, -5.0, 0.0], [5.0, 5.0, 10.0]]), abs=1e-12
    )
    with pytest.raises(CadError) as info:
        call("model.transform", model="fixture:cube", angle_deg=30)
    assert info.value.code == "E_PARAM_MISSING" and info.value.param == "axis"


def test_every_kind() -> None:
    """Point clouds move their points; surfaces their vertices; a sketch's plane follows the rigid part (origin
    (0, 0, 0) moved by +5 z); a flat line (0,0)-(10,0) turned 90 deg about z becomes (0,0)-(0,10) and an arc's angles
    shift by 90; an assembly's placements and joint frames move; a toolpath moves in its plane, and scaling it is
    E_PARAM_RANGE."""
    cloud = PointCloudModel(points=np.array([[0.0, 0, 0], [1, 2, 3]]))
    moved = call("model.transform", model=cloud, translate_mm=[1, 1, 1]).models["out"]
    assert moved.points.tolist() == [[1.0, 1.0, 1.0], [2.0, 3.0, 4.0]]
    surf = fixture_model("cube")[0].to_surface()
    out = call("model.transform", model=surf, mirror="z").models["out"]
    assert out.bbox() == ((-5.0, -5.0, -10.0), (5.0, 5.0, 0.0))
    sk = SketchModel(entities=[{"id": "e0", "type": "circle", "c": [1, 2], "r": 3}])
    out = call("model.transform", model=sk, translate_mm=[0, 0, 5], scale=2).models["out"]
    assert out.plane[0] == (0.0, 0.0, 5.0) and out.entities[0]["r"] == 6.0 and list(out.entities[0]["c"]) == [2.0, 4.0]
    flat = FlatModel(
        layers={
            "CUT": [
                {"id": "e0", "type": "line", "p0": [0, 0], "p1": [10, 0]},
                {"id": "e1", "type": "arc", "c": [0, 0], "r": 5, "a0_deg": 0, "a1_deg": 90},
            ]
        }
    )
    out = call("model.transform", model=flat, rotate_deg=[0, 0, 90]).models["out"]
    line, arc = out.layers["CUT"]
    assert list(line["p1"]) == approx([0.0, 10.0], abs=1e-12)
    assert (arc["a0_deg"], arc["a1_deg"]) == approx((90.0, 180.0))
    cube = fixture_model("cube")[0]
    asm = AsmModel(
        parts={"a": PartRef(cube.version_hash(), "cube@v1"), "b": PartRef(cube.version_hash(), "cube@v1")},
        placements={"a": np.eye(4), "b": np.eye(4)},
        joints=(Joint("j", "revolute", "a", "b", (5.0, 0.0, 0.0), (0.0, 0.0, 1.0)),),
    ).with_parts({"a": cube, "b": cube})
    out = call("model.transform", model=asm, translate_mm=[0, 0, 3]).models["out"]
    assert out.placements["b"][2, 3] == 3.0 and out.joints[0].origin_mm == (5.0, 0.0, 3.0)
    cols = {k: np.zeros(2) for k in COLUMNS + FDM_COLUMNS}
    cols["x1_mm"] = np.array([10.0, 10.0])
    tp = ToolpathModel(cols=cols, header={"process": "fdm"})
    out = call("model.transform", model=tp, rotate_deg=[0, 0, 90], translate_mm=[0, 0, 0.2]).models["out"]
    assert out.cols["y1_mm"].tolist() == approx([10.0, 10.0]) and out.cols["z0_mm"].tolist() == approx([0.2, 0.2])
    with pytest.raises(CadError) as info:
        call("model.transform", model=tp, scale=2)
    assert info.value.code == "E_PARAM_RANGE"


@pytest.mark.brep
def test_brep_keeps_names() -> None:
    """fixture:bracket (V 18544.2124, 11 faces) mirrored, turned and scaled 2: V x 8, the same 11 face names."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    model, exact = fixture_model("bracket")
    out = call("model.transform", model=model, rotate_deg=[0, 0, 90], mirror="x", scale=2).models["out"]
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(out.solid(), props)
    assert props.Mass() == approx(exact["volume_mm3"] * 8, rel=1e-9)
    assert out.names.names() == model.names.names()
    assert math.isclose(out.bbox()[1][2] - out.bbox()[0][2], 16.0, rel_tol=1e-9)


@pytest.mark.parametrize("fixture", ["fixture:box", pytest.param("fixture:box:kernel=brep", marks=pytest.mark.brep)])
def test_points_planes_and_axes_move_with_the_part(fixture: str) -> None:
    """Tags for a point, a plane at a coordinate, the plane of a face and the axis of an edge of the box (x -5..5, y
    -10..10, z 0..30). After a quarter turn about x (y to z, z to -y) and 4 mm in x they are at the same place of the
    part: (1, 2, 3) went to (5, -3, 2), the plane z = 7 is y = -7. A plane that lies along no axis afterwards cannot be
    written, so its tag is dropped with a warning; the plane of the face is still there."""
    picks = {
        "spot": "point(1,2,3)",
        "level": "plane:z=7",
        "lid": "plane(box.top)",
        "hinge": "axis(box.top^box.side[+x])",
    }
    model = fixture
    for name, pick in picks.items():
        model = call("model.tag", model=model, name=name, select=pick).models["out"]
    out = call("model.transform", model=model, rotate_deg=[90, 0, 0], translate_mm=[4, 0, 0]).models["out"]
    where = {name: select(out, name).geometry for name in picks}
    assert where["spot"]["at_mm"] == pytest.approx((5, -3, 2))
    for name, y in (("level", -7), ("lid", -30)):
        assert abs(where[name]["normal"][1]) == pytest.approx(1) and where[name]["origin_mm"][1] == pytest.approx(y)
    assert abs(where["hinge"]["dir"][2]) == pytest.approx(1)
    assert where["hinge"]["point_mm"][:2] == pytest.approx((9, -30))
    env = envelope("model.transform", model=model, rotate_deg=[30, 0, 0], detail="full")
    assert [w["msg"] for w in env["warn"]] == ["model.transform: tag level lost: lies along no axis any more"]
    tilted = call("model.transform", model=model, rotate_deg=[30, 0, 0]).models["out"]
    assert set(tilted.tags) == {"spot", "lid", "hinge"}
    assert select(tilted, "lid").geometry["normal"] == pytest.approx((0, -0.5, 0.75**0.5))
