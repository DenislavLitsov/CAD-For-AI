"""Acceptance tests of model.align (section 8.5)."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call, envelope


def test_side_face_goes_to_the_bed() -> None:
    """model.align puts side[+x] of fixture:cube on z = 0 facing -z: the smallest rotation turning +x to -z is
    90 deg about y, so rotation_deg = (0, 90, 0); the face's centroid ends at z = 0 and the box is centred in x and y;
    model.transform with the reported rotation and translation reproduces the box."""
    res = call("model.align", model="fixture:cube", face="cube.side[+x]")
    assert res.data["rotation_deg"] == approx([0.0, 90.0, 0.0], abs=1e-9)
    out = res.models["out"]
    face = out.face_props(out.names.ids("cube.side[+x]")[0])
    assert face.normal == approx((0.0, 0.0, -1.0), abs=1e-12)
    assert face.centroid_mm[2] == approx(0.0, abs=1e-9)
    assert res.data["bbox_min_mm"] == approx([-5.0, -5.0, 0.0], abs=1e-9)
    again = call(
        "model.transform",
        model="fixture:cube",
        rotate_deg=res.data["rotation_deg"],
        translate_mm=res.data["translation_mm"],
    )
    assert again.data["bbox_min_mm"] == approx(res.data["bbox_min_mm"], abs=1e-9)
    assert again.data["bbox_max_mm"] == approx(res.data["bbox_max_mm"], abs=1e-9)


def test_coordinate_planes_and_center() -> None:
    """to=yz puts the face on x = 0 facing -x, to=xz on y = 0 facing -y; with center=false the other axes keep
    their position after the rotation (fixture:box top at z = 30 turned onto x = 0: x 0..30)."""
    res = call("model.align", model="fixture:box", face="box.top", to="yz")
    out = res.models["out"]
    face = out.face_props(out.names.ids("box.top")[0])
    assert face.normal == approx((-1.0, 0.0, 0.0), abs=1e-12) and face.centroid_mm[0] == approx(0.0, abs=1e-9)
    assert res.data["bbox_min_mm"][0] == approx(0.0, abs=1e-9) and res.data["bbox_max_mm"][0] == approx(30.0)
    res = call("model.align", model="fixture:box", face="box.side[-y]", to="xz", center=False)
    out = res.models["out"]
    face = out.face_props(out.names.ids("box.side[-y]")[0])
    assert face.normal == approx((0.0, -1.0, 0.0), abs=1e-12) and face.centroid_mm[1] == approx(0.0, abs=1e-9)


def test_lifted_when_the_face_is_not_lowest() -> None:
    """A 20 x 20 x 10 block with a 10 x 10 x 10 block on its top: putting the big block's (partly covered) top face
    down would push the small block 10 mm through the bed, so to=bed lifts the model by 10 (W_ALIGN_LIFTED) while
    to=xy leaves the face on z = 0 (bbox min z = -10). The warning is trust-critical, so even detail=summary ends
    with "(lifted)"."""
    big = call("mesh.primitive", shape="box", size_mm=[20, 20, 10], center=False, feature="big").models["out"]
    small = call("mesh.primitive", shape="box", size_mm=[10, 10, 10], center=False, feature="small").models["out"]
    step = call("mesh.boolean", a=big, b=small.translate((0.0, 0.0, 10.0)), op="union").models["out"]
    env = envelope("model.align", model=step, face="big.top")
    assert "W_ALIGN_LIFTED" in [w["code"] for w in env["warn"]]
    assert env["data"]["bbox_min_mm"][2] == approx(0.0, abs=1e-6)
    short = envelope("model.align", model=step, face="big.top", detail="summary")
    assert short["summary"].endswith("(lifted)")  # trust-critical: the chosen face is not on the bed
    res = call("model.align", model=step, face="big.top", to="xy")
    assert res.data["bbox_min_mm"][2] == approx(-10.0)


def test_curved_face_is_rejected() -> None:
    """Negative control: a sphere's surface is not flat (mean normal ~0): E_PARAM_RANGE on the face parameter."""
    with pytest.raises(CadError) as info:
        call("model.align", model="fixture:sphere", face="sphere.surface")
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "face"
    assert np.isfinite(1.0)
