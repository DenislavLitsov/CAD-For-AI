"""Acceptance tests of mesh.pattern (section 8.5)."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call, envelope, fixture_model


def test_linear_copies_and_names() -> None:
    """Three 10 mm cubes 15 apart along x do not touch: V = 3 x 1000, 3 bodies; copy 0 keeps its names (cube.top),
    copy k >= 1 is named pat.<role>[<key>,k] (2.6), e.g. pat.side[+x,2] and pat.top[1]; there is no pat.top[0]."""
    res = call("mesh.pattern", model="fixture:cube", linear={"n": 3, "step_mm": 15, "dir": "+x"}, feature="pat")
    assert res.data["copies"] == 3 and res.data["bodies"] == 3
    assert res.data["volume_mm3"] == approx(3000.0)
    names = res.models["out"].names.names()
    assert "pat.side[+x,2]" in names and "pat.top[1]" in names and "cube.top" in names
    assert "pat.top[0]" not in names and len(names) == 18
    lo, hi = res.models["out"].bbox()
    assert lo[0] == approx(-5.0) and hi[0] == approx(35.0)


def _plate_with_boss() -> object:
    """A 20 x 20 x 4 plate (feature plate) united with a cylinder r 3, h 10 standing on it at (10, 10) (feature
    boss): both have a face with the role top."""
    plate = call("mesh.primitive", shape="box", size_mm=[20, 20, 4], center=False, feature="plate").models["out"]
    boss = call("mesh.primitive", shape="cylinder", r_mm=3, h_mm=10, center=False, feature="boss").models["out"]
    return call("mesh.boolean", a=plate, b=boss.translate((10.0, 10.0, 0.0)), op="union").models["out"]


def test_copies_of_several_features_keep_distinct_names() -> None:
    """A plate with a boss (two features with a top face each) patterned twice 30 apart along x: copy 1's faces are
    named with their own feature first in the key, pat.top[plate,1] and pat.top[boss,1], two distinct planar faces
    with the areas of plate.top and boss.top (a pure translation keeps areas); every name of the input has exactly
    one copy, so no two faces share a name (negative control: without the source feature both were pat.top[1])."""
    model = _plate_with_boss()
    res = call("mesh.pattern", model=model, linear={"n": 2, "step_mm": 30, "dir": "+x"}, feature="pat")
    out = res.models["out"]
    names = out.names.names()
    assert len(names) == 2 * len(model.names.names())
    for src, copy in (("plate.top", "pat.top[plate,1]"), ("boss.top", "pat.top[boss,1]")):
        (a,) = out.names.ids(src)
        (b,) = out.names.ids(copy)
        pa, pb = out.face_props(a), out.face_props(b)
        assert pa.type == pb.type == "plane"
        assert pb.area_mm2 == approx(pa.area_mm2, rel=1e-9)
        assert pb.centroid_mm == approx(np.asarray(pa.centroid_mm) + [30.0, 0.0, 0.0], abs=1e-9)


def test_copy_zero_keeps_tags_and_intents() -> None:
    """A cube carrying the tag mount (cube.bottom) and an intent on cube.top patterned twice: copy 0 keeps its face
    names, so the tag and the intent still resolve on the result (no W_TAG_LOST or W_INTENT_LOST)."""
    from cad_for_ai.kernel.model import Intent

    cube, _ = fixture_model("cube")
    tagged = cube.evolve(
        tags={"mount": "cube.bottom"}, intents=(Intent("top_wall", "min_wall", ("cube.top",), {"min_mm": 1.0}),)
    )
    env = envelope("mesh.pattern", model=tagged, linear={"n": 2, "step_mm": 20, "dir": "+x"})
    assert env["ok"] and not {"W_TAG_LOST", "W_INTENT_LOST"} & {w["code"] for w in env.get("warn", [])}
    out = call("mesh.pattern", model=tagged, linear={"n": 2, "step_mm": 20, "dir": "+x"}).models["out"]
    assert out.tags == {"mount": "cube.bottom"} and [i.id for i in out.intents] == ["top_wall"]


def test_feature_in_use_is_a_conflict() -> None:
    """Negative control: a cube whose top face is split into cube.top and cube.top[1] (one triangle each), patterned
    with the input's own feature id cube: copy 1 of cube.top would be cube.top[1], a name the model already has, so
    the call is E_PARAM_CONFLICT on feature with a retry naming a free id (cube_2)."""
    cube, _ = fixture_model("cube")
    _, _, labels = cube.arrays()
    labels = np.asarray(labels).copy()
    names = cube.names.copy()
    new = names.next_label()
    labels[np.flatnonzero(labels == names.ids("cube.top")[0])[0]] = new
    names.add("cube.top[1]", [new])
    split = cube.relabel(labels.astype(np.uint32), names)
    with pytest.raises(CadError) as info:
        call("mesh.pattern", model=split, linear={"n": 2, "step_mm": 20}, feature="cube")
    assert info.value.code == "E_PARAM_CONFLICT" and info.value.retry == {"feature": "cube_2"}


def test_polar_copies_overlap() -> None:
    """Six 2 mm cubes at radius 10 about z (60 deg steps) are separate: V = 6 x 8 = 48, 6 bodies; two 10 mm cubes
    turned 0 and 90 deg about their own axis coincide: V = 1000, 1 body."""
    small = call("mesh.primitive", shape="box", size_mm=[2, 2, 2]).models["out"].translate((10.0, 0.0, 0.0))
    res = call("mesh.pattern", model=small, polar={"n": 6})
    assert res.data["volume_mm3"] == approx(48.0) and res.data["bodies"] == 6
    res = call("mesh.pattern", model="fixture:cube", polar={"n": 2, "angle_deg": 90})
    assert res.data["volume_mm3"] == approx(1000.0) and res.data["bodies"] == 1


def test_pattern_parameter_errors() -> None:
    """Neither linear nor polar is E_PARAM_MISSING; both is E_PARAM_CONFLICT (exclusive); a bad n is E_PARAM_RANGE;
    an unknown key is E_PARAM_UNKNOWN."""
    with pytest.raises(CadError) as info:
        call("mesh.pattern", model="fixture:cube")
    assert info.value.code == "E_PARAM_MISSING"
    with pytest.raises(CadError) as info:
        call("mesh.pattern", model="fixture:cube", linear={"n": 2, "step_mm": 1}, polar={"n": 2})
    assert info.value.code == "E_PARAM_CONFLICT"
    with pytest.raises(CadError) as info:
        call("mesh.pattern", model="fixture:cube", linear={"n": 0, "step_mm": 1})
    assert info.value.code == "E_PARAM_RANGE"
    with pytest.raises(CadError) as info:
        call("mesh.pattern", model="fixture:cube", linear={"n": 2, "spacing": 1})
    assert info.value.code == "E_PARAM_UNKNOWN"


def test_size_guard() -> None:
    """Negative control: 10^6 copies of the 12-triangle cube would make 1.2e7 triangles, over settings.max_tris
    (5e6): E_TOO_LARGE on linear before any copy is made, with a retry keeping the other keys and n = 5e6 // 12."""
    with pytest.raises(CadError) as info:
        call("mesh.pattern", model="fixture:cube", linear={"n": 1_000_000, "step_mm": 15})
    assert info.value.code == "E_TOO_LARGE" and info.value.param == "linear"
    assert info.value.retry == {"linear": {"n": 5_000_000 // 12, "step_mm": 15}}
