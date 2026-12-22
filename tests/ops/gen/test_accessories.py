"""Cross-section, bore, fit and connectivity checks on generated parts."""

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call


def test_hinge_box():
    result = call("gen.hinge_box", inner_mm=[50, 30, 20], wall_mm=2, feature="case")
    assert result.data["outer_mm"] == [54, 34, 24]
    assert set(result.models) == {"out", "base", "lid", "assembly"}
    printed, assembly = result.models["out"], result.models["assembly"]
    assert printed.bodies() == 2 and printed.bbox()[0][2] == pytest.approx(0)
    assert np.subtract(*printed.bbox()[::-1]) == pytest.approx(result.data["print_size_mm"])
    assert np.subtract(*assembly.bbox()[::-1]) == pytest.approx(result.data["closed_size_mm"])
    assert result.data["range_max_deg"] == 180
    assert {i.kind for i in printed.intents} == {"solid_zone", "clearance", "z_gap_layers"}
    assert {"case_hinge.pin", "case_hinge.pocket", "case_hinge.knuckle_a", "case_hinge.knuckle_b"} <= set(
        printed.names.names()
    )
    for name in ("base", "lid"):
        assert result.models[name].bodies() == 1
    assert np.allclose(assembly.pose({"lid_open": 180})["lid"], np.eye(4))
    assert assembly.pose({})["lid"][2, 3] == 24
    assert printed.volume_mm3() == pytest.approx(sum(result.models[k].volume_mm3() for k in ("base", "lid")))


def test_missing_hinge_target_is_an_error(monkeypatch):
    from cad_for_ai.lib.gen import hinged

    original = hinged.resolves

    def missing_assembly_pocket(model, target):
        if model.kind == "asm" and target.endswith(".pocket"):
            return False
        return original(model, target)

    monkeypatch.setattr(hinged, "resolves", missing_assembly_pocket)
    with pytest.raises(CadError) as error:
        call("gen.hinge_box", inner_mm=[36, 24, 16], wall_mm=2)
    assert error.value.code == "E_GEOM_OP_FAILED" and "pocket" in error.value.msg


@pytest.mark.parametrize(("inner", "wall"), [([50, 30, 20], 2), ([24, 18, 12], 1.6), ([80, 20, 8], 1.2)])
def test_hinge_fit(inner, wall):
    result = call("gen.hinge_box", inner_mm=inner, wall_mm=wall)
    assert result.data["pin_gap_mm"] == pytest.approx(0.3462)
    for position in (0, 15, 37, 90, 165, 180):
        actual = call("asm.interference", asm=result.models["assembly"], pose={result.data["joint"]: position}).data
        assert actual["max_overlap_mm3"] == 0
        assert actual["min_gap_mm"] >= result.data["pin_gap_mm"]


@pytest.mark.parametrize(("diameter", "play", "width"), [(6, 0.2, 8), (10, 0.5, 12), (3, 0, 6)])
def test_clip(diameter, play, width):
    result = call("gen.cable_clip", cable_d_mm=diameter, width_mm=width, clearance_mm=play, feature="clip")
    mesh = result.models["out"]
    assert result.data["inner_d_mm"] == pytest.approx(diameter + 2 * play)
    assert 0 < result.data["opening_mm"] < diameter
    assert mesh.bodies() == 1 and mesh.bbox()[0][2] == pytest.approx(0)
    assert mesh.bbox()[1][1] - mesh.bbox()[0][1] == pytest.approx(width)
    assert {"clip.mount", "clip.ring", "clip.foot"} == set(mesh.names.names())
    # The mounting bore goes all the way through and is surrounded by the foot.
    cross = mesh.manifold.slice(0.5)
    assert len(cross.to_polygons()) == 2
    from shapely import Polygon

    outlines = sorted((Polygon(p) for p in cross.to_polygons()), key=lambda poly: poly.area)
    assert outlines[0].centroid.x == pytest.approx(result.data["mount_center_mm"][0])
    assert outlines[0].boundary.distance(outlines[0].centroid) * 2 == pytest.approx(result.data["mount_d_mm"], abs=1e-6)


@pytest.mark.parametrize(("nx", "ny", "nz", "pitch", "height"), [(2, 1, 3, 42, 7), (1, 3, 1, 32, 8), (3, 3, 5, 40, 5)])
def test_bin(nx, ny, nz, pitch, height):
    r = call("gen.grid_bin", units_x=nx, units_y=ny, units_z=nz, grid_mm=pitch, height_unit_mm=height)
    m = r.models["out"]
    expected = [nx * pitch - 0.5, ny * pitch - 0.5, nz * height]
    assert r.data["outer_mm"] == expected
    assert np.subtract(*m.bbox()[::-1]) == pytest.approx(expected, abs=1e-6)
    assert m.bodies() == 1
    assert len(m.manifold.slice(0.1).decompose()) == nx * ny == r.data["feet"]
    assert len(m.manifold.slice(expected[2] - 0.1).to_polygons()) == 2
    assert 0 < m.volume_mm3() < math.prod(expected)


@pytest.mark.parametrize("grip", ["none", "knurl", "flutes"])
def test_knob(grip):
    from shapely import Polygon

    result = call("gen.knob", d_mm=20, h_mm=10, shaft_d_mm=6, grip=grip)
    out = result.models["out"]
    assert out.bodies() == 1
    assert out.bbox()[1][2] == pytest.approx(10)
    assert result.data["min_wall_mm"] > 6
    section = out.manifold.slice(5.1)
    profiles = sorted((Polygon(p) for p in section.to_polygons()), key=lambda p: p.area)
    assert len(profiles) == 2
    assert profiles[0].boundary.distance(profiles[0].centroid) == pytest.approx(3, abs=1e-6)
    exact = 910 * math.pi
    if grip == "none":
        assert out.volume_mm3() == pytest.approx(exact, rel=1e-3)
    else:
        assert out.volume_mm3() < 0.99 * exact
        assert result.data["grip_depth_mm"] > 0
        assert result.data["repeats"] >= 8
        _, t, labels = out.arrays()
        wall_label = next(idx for idx, name in out.names.items() if name.endswith(".grip"))
        points = out.arrays()[0][np.unique(t[labels == wall_label])]
        assert (len(np.unique(points[:, 2])) > 2) == (grip == "knurl")


@pytest.mark.parametrize(
    ("name", "params"),
    [
        ("gen.hinge_box", {"inner_mm": [10, 2, 2]}),
        ("gen.hinge_box", {"inner_mm": [40, 20, 15], "wall_mm": 0.1}),
        ("gen.grid_bin", {"units_x": 0, "units_y": 1, "units_z": 2}),
        ("gen.grid_bin", {"units_x": 2, "units_y": 1, "units_z": 2, "clearance_mm": 41}),
        ("gen.cable_clip", {"cable_d_mm": 8, "width_mm": 0.5}),
        ("gen.knob", {"d_mm": 10, "h_mm": 5, "shaft_d_mm": 10}),
    ],
)
def test_invalid_sizes(name, params):
    with pytest.raises(CadError) as err:
        call(name, **params)
    assert err.value.code == "E_PARAM_RANGE"
