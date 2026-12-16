"""Exercise file-only meshes with narrow walls and deliberately bounded computation."""

from __future__ import annotations

import numpy as np
import pytest
import trimesh

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.testing import call

pytestmark = pytest.mark.integration


def _box(dims, center):
    item = trimesh.creation.box(extents=dims)
    item.apply_translation(center)
    return item


def _read(ws, source, name):
    path = ws.root / (name + ".stl")
    source.export(path)
    return call("io.read", path=path.name, units="mm", save_as=name).models["out"]


def _roundtrip(name, result):
    path = name + ".3mf"
    call("io.write", model=result, path=path, sidecar=False)
    return call("io.read", path=path, save_as=name, as_kind="mesh").models["out"]


def test_remesh_reopened_thin_walls_and_separate_bodies(ws):
    # The profile is external STL data, including a 0.125 mm step. The two
    # solids have independent vertex numbering and very different aspect ratios.
    thin = _box((8, 3, 0.125), (-5, 2, 1.5))
    square = _box((1, 1, 1), (3, -1, 4))
    src = _read(ws, trimesh.util.concatenate((thin, square)), "two")
    expected = thin.volume + square.volume
    assert src.bodies() == 2 and src.volume_mm3() == pytest.approx(expected)
    out = call("mesh.remesh", model=src, edge_mm=0.5, triangle_limit=30000)
    assert out.data["triangle_limit"] == 30000
    assert out.data["growth_ratio"] == pytest.approx(out.data["tris"] / src.tris())
    assert out.data["max_edge_mm"] <= 0.50000001
    reopened = _roundtrip("dense", out.models["out"])
    report = call("measure.summary", model=reopened).data
    assert report["volume_mm3"] == pytest.approx(expected, rel=1e-6)
    assert report["area_mm2"] == pytest.approx(thin.area + square.area, rel=1e-6)
    assert report["bodies"] == 2 and report["watertight"]
    vertices, triangles, _ = reopened.arrays()
    pts = vertices[triangles]
    assert np.max(np.linalg.norm(pts - np.roll(pts, 1, axis=1), axis=2)) <= 0.500001


def test_minkowski_stl_void_orientation_and_world_offsets(ws):
    center = np.array([3, -2, 4.0])
    outer = _box((10, 10, 10), center)
    cavity = _box((6, 6, 6), center)
    cavity.invert()
    shell = _read(ws, trimesh.util.concatenate((outer, cavity)), "hollow")
    shift = np.array([-5, 7, 8.0])
    tool = _read(ws, _box((2, 2, 2), shift), "offset")
    # Outer edges grow, the inner void loses the same distance. The relative
    # origin of the tool contributes to the answer, including a negative X.
    result = call("mesh.minkowski", a=shell, b=tool, max_body_pairs=1)
    assert result.data["body_pairs"] == 1
    assert result.data["bbox_min_mm"] == pytest.approx(center + shift - 6)
    assert result.data["bbox_max_mm"] == pytest.approx(center + shift + 6)
    assert result.data["volume_mm3"] == pytest.approx(12**3 - 4**3)
    saved = _roundtrip("sum", result.models["out"])
    metrics = call("measure.summary", model=saved).data
    assert metrics["bodies"] == 1 and metrics["watertight"]
    assert metrics["volume_mm3"] == pytest.approx(12**3 - 4**3)
    probes = np.array([center + shift, center + shift + [3, 0, 0], center + shift + [7, 0, 0]])
    assert saved.winding(probes).tolist() == [0, 1, 0]


@pytest.mark.parametrize("spec,pitch", [("M4", 0.7), ("M6", 1.0)])
@pytest.mark.parametrize("ext", ["stl", "3mf"])
def test_reopened_screw_and_thread_follow_a_pitch_per_turn(ws, spec, pitch, ext):
    import manifold3d as md

    screw = call("std.screw", size=spec, thread="modelled", length_mm=3 * pitch, kernel="mesh")
    tool = call("std.thread", spec=spec, internal=True, length_mm=3 * pitch, allowance_mm=0.1)
    assert [screw.data["pitch_mm"], tool.data["pitch_mm"]] == pytest.approx([pitch, pitch])
    assert tool.data["turns"] == pytest.approx(3)

    def reopen(model, name):
        path = f"{name}.{ext}"
        call("io.write", model=model, path=path, sidecar=False)
        item = call("io.read", path=path, units="mm", save_as=name, as_kind="mesh").models["out"]
        report = call("measure.summary", model=item).data
        assert report["volume_mm3"] == pytest.approx(model.volume_mm3(), rel=1e-5)
        assert report["watertight"] and report["bodies"] == 1
        return item.manifold

    rod = reopen(screw.models["out"], "sample_screw")
    cutter = reopen(tool.models["out"], "sample_bore")
    sleeve = md.Manifold.cylinder(2 * pitch, 8, quality=64).translate((0, 0, pitch / 2)) - cutter
    for angle in (0, 90, 180):
        adjusted = rod.rotate((0, 0, angle)).translate((0, 0, pitch * angle / 360))
        assert (adjusted ^ sleeve).volume() == pytest.approx(0, abs=1e-7)
    # Rotation without advancement is a deliberately mismatched phase.
    assert (rod.rotate((0, 0, 180)) ^ sleeve).volume() > 0.05


def test_reject_large_body_product_before_any_native_sum(ws, monkeypatch):
    shapes = [_box((1, 2, 3), (i * 4, 1, 2)) for i in range(6)]
    model = _read(ws, trimesh.util.concatenate(shapes), "array")
    before = ws.names()

    def forbidden(*args, **kwargs):
        pytest.fail("Native sum started despite the body-pair cap")

    monkeypatch.setattr(MeshModel, "minkowski", forbidden)
    with pytest.raises(CadError) as fault:
        call("mesh.minkowski", a="array@v1", b=model, max_body_pairs=35, save_as="not_written")
    assert fault.value.code == "E_TOO_LARGE" and fault.value.param == "max_body_pairs"
    assert "36 body pairs" in fault.value.msg and not fault.value.retry
    assert ws.names() == before


def test_call_limit_cannot_enlarge_workspace_budget_and_retry_obeys_it(ws):
    from cad_for_ai.lib.meshops.smooth import refine_estimate

    model = _read(ws, _box((10, 10, 10), (0, 0, 0)), "unit")
    result = call("mesh.remesh", model=model, edge_mm=15, triangle_limit=999999999)
    assert result.data["triangle_limit"] == 5000000 and result.data["growth_ratio"] == 1
    with pytest.raises(CadError) as error:
        call("mesh.remesh", model=model, edge_mm=0.1, triangle_limit=3000)
    assert error.value.code == "E_TOO_LARGE" and error.value.param == "edge_mm"
    retry = error.value.retry
    assert refine_estimate(model, retry["edge_mm"]) <= 3000
    repaired = call("mesh.remesh", model=model, triangle_limit=3000, **retry)
    assert repaired.data["tris"] <= 3000
    assert repaired.data["max_edge_mm"] <= retry["edge_mm"] + 1e-8
    for limit in (0, -1):
        with pytest.raises(CadError, match="E_PARAM_RANGE"):
            call("mesh.remesh", model=model, edge_mm=2, triangle_limit=limit)
        with pytest.raises(CadError, match="E_PARAM_RANGE"):
            call("mesh.minkowski", a=model, b=model, max_body_pairs=limit)
