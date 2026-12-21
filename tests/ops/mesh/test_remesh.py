"""Acceptance tests of mesh.remesh (section 8.5)."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call, fixture_model


def test_remesh_preserves_through_holes_and_islands(monkeypatch):
    import manifold3d as m3d

    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.lib.meshops import smooth

    block = m3d.Manifold.cube((16, 8, 2))
    for x in (2, 10):
        block -= m3d.Manifold.cube((4, 4, 4)).translate((x, 2, -1))
    item = block + m3d.Manifold.cube().translate((3, 3, 0))
    mesh = MeshModel.from_manifold(item.translate((-3000, 1000, 0)), feature="mount")
    result = call("mesh.remesh", model=mesh, edge_mm=0.65)
    # One closed genus-two surface (-2) and a separate cube (+2).
    assert result.data["euler_characteristic"] == 0
    assert result.data["bodies"] == 2
    assert result.data["bbox_error_mm"] < 1e-10
    assert result.models["out"].volume_mm3() == pytest.approx((16 * 8 - 2 * 4**2) * 2 + 1)
    # A kernel returning a shorter-edged but topologically different part must fail closed.
    monkeypatch.setattr(smooth, "refine_to_edge", lambda *a, **k: (fixture_model("cube")[0], 0.1))
    with pytest.raises(CadError) as err:
        call("mesh.remesh", model=mesh, edge_mm=0.6)
    assert err.value.code == "E_GEOM_OP_FAILED"


def test_edges_within_length_and_shape_kept() -> None:
    """Remeshing fixture:cube at edge 2: every edge (diagonals included) <= 2 mm, the geometry unchanged (V 1000.000,
    bbox the same) and the six face names kept; the triangle count grows from 12."""
    res = call("mesh.remesh", model="fixture:cube", edge_mm=2)
    out = res.models["out"]
    assert res.data["max_edge_mm"] <= 2.0 and res.data["tris"] > 12
    verts, tris, _ = out.arrays()
    t = tris.astype(np.int64)
    e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    assert np.linalg.norm(verts[e[:, 0]] - verts[e[:, 1]], axis=1).max() <= 2.0
    assert out.volume_mm3() == approx(1000.0)
    assert np.asarray(out.bbox()) == approx(np.array([[-5.0, -5.0, 0.0], [5.0, 5.0, 10.0]]), abs=1e-12)
    assert len(out.names.names()) == 6


def test_size_guard_before_refining() -> None:
    """Negative control: edge_mm 0.01 on the 10 mm cube would split each face triangle (longest edge 14.14) into
    ceil(14.14 / 0.01)^2 = 1415^2 pieces, 12 x 2.0e6 = 2.4e7 triangles (an earlier run made 5.7e7 and a 1.6 GB file):
    E_TOO_LARGE on edge_mm before any work, with a retry edge whose estimate fits settings.max_tris (5e6) while 5 %
    less would not fit uniform subdivision on this cube."""
    from cad_for_ai.lib.meshops import smooth as sm

    with pytest.raises(CadError) as info:
        call("mesh.remesh", model="fixture:cube", edge_mm=0.01)
    assert info.value.code == "E_TOO_LARGE" and info.value.param == "edge_mm"
    edge = info.value.retry["edge_mm"]
    cube, _ = fixture_model("cube")
    assert sm.refine_estimate(cube, 0.01) == 12 * 1415**2
    assert sm.refine_estimate(cube, edge) <= 5_000_000 < sm.refine_estimate(cube, edge * 0.95)


def test_budget_is_checked_before_each_split(monkeypatch):
    from cad_for_ai.lib.meshops import smooth as sm

    cube, _ = fixture_model("cube")
    result, length = sm.refine_to_edge(cube, 2, limit=768)
    assert result.tris() == 768 and length <= 2
    with pytest.raises(CadError) as fault:
        sm.refine_to_edge(cube, 1e-260, limit=768)
    assert fault.value.code == "E_TOO_LARGE"
    # This wall fits the initial strip subdivision, then needs extra splits
    # for the remaining diagonals. No pass can allocate over the configured cap.
    wall, _ = fixture_model("box", x_mm=100, y_mm=2, z_mm=1)
    cap = 700
    sizes = []

    def trace(func):
        def guarded(*args):
            sizes.append(args[-1])
            assert args[-1] <= cap
            return func(*args)

        return guarded

    monkeypatch.setattr(sm, "_split", trace(sm._split))
    monkeypatch.setattr(sm, "_strips", trace(sm._strips))
    with pytest.raises(CadError) as fault:
        sm.refine_to_edge(wall, 3, limit=cap)
    assert sizes and fault.value.code == "E_TOO_LARGE"
    edge = fault.value.retry["edge_mm"]
    retry, length = sm.refine_to_edge(wall, edge, limit=cap)
    assert retry.tris() <= cap and length <= edge


def test_adaptive_channel_seams():
    from cad_for_ai.kernel.mesh import Material, MeshModel

    wall, _ = fixture_model("box", x_mm=100, y_mm=2, z_mm=1)
    verts, tris, labels = wall.arrays()
    # Give each triangle its own property vertices. The first attribute
    # identifies a face and the other is a linear function of position.
    xyz = verts[tris.ravel()]
    props = np.column_stack([np.repeat(labels, 3), xyz[:, 0] / 100 + xyz[:, 1] * 0.1])
    mapping = wall.names.copy()
    mapping.set_material([int(label) for label in np.unique(labels)], 0)
    mesh = MeshModel.from_arrays(
        xyz, np.arange(len(xyz)).reshape(-1, 3), labels, mapping, props=props, prop_names=("u", "v")
    )
    mesh = mesh.evolve(materials=(Material("brass"),))
    result = call("mesh.remesh", model=mesh, edge_mm=3)
    out = result.models["out"]
    assert result.data["tris_before"] == 12 and 12 < result.data["tris"] < 1000
    assert result.data["max_edge_mm"] <= 3
    assert result.data["volume_delta_mm3"] == pytest.approx(0, abs=1e-9)
    assert result.data["area_delta_mm2"] == pytest.approx(0, abs=1e-9)
    assert out.materials == mesh.materials and out.props == mesh.props
    v, t, l = out.prop_arrays()
    assert sorted(mesh.names.names()) == sorted(out.names.names())
    assert all(out.names.material(int(i)) == 0 for i in np.unique(l))
    np.testing.assert_allclose(v[t, 3], np.tile(l[:, None], (1, 3)), atol=1e-10)
    np.testing.assert_allclose(v[:, 4], v[:, 0] / 100 + v[:, 1] * 0.1, atol=1e-10)


@pytest.mark.parametrize(
    "name,params,edge",
    [
        ("tube", {"od_mm": 10.4, "id_mm": 10, "h_mm": 2}, 0.75),
        ("two_boxes", {"gap_mm": 0.0005}, 1.7),
        ("plate_holes", {"d_mm": 3}, 3.5),
        ("cylinder", {"r_mm": 5, "h_mm": 10}, 0.75),
    ],
)
def test_adaptive_refinement_retains_shape_and_labels(name, params, edge):
    model, _ = fixture_model(name, **params)
    result = call("mesh.remesh", model=model, edge_mm=edge)
    out = result.models["out"]
    assert out.bodies() == model.bodies() and out.genus() == model.genus()
    assert result.data["max_edge_mm"] <= edge * (1 + 1e-9)
    assert out.area_mm2() == pytest.approx(model.area_mm2(), rel=1e-10)
    assert out.volume_mm3() == pytest.approx(model.volume_mm3(), rel=1e-10)
    assert set(out.names.names()) == set(model.names.names())
    # Compare every original surface patch independently of the vertex order.
    for label in model.label_groups():
        assert out.face_props(label).area_mm2 == pytest.approx(model.face_props(label).area_mm2, rel=1e-9)


def test_noop_limit_and_cancellation():
    from cad_for_ai.lib.meshops import smooth as sm

    mesh, _ = fixture_model("tube")
    assert sm.refine_to_edge(mesh, 100)[0] is mesh
    with pytest.raises(CadError) as fault:
        sm.refine_to_edge(mesh, 100, limit=12)
    assert fault.value.code == "E_TOO_LARGE" and not fault.value.retry

    def stop():
        raise InterruptedError

    with pytest.raises(InterruptedError):
        sm.refine_to_edge(mesh, 2, check_cancel=stop)


def test_refinement_does_not_apply_embedded_smoothing_tangents():
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.lib.meshops.smooth import refine_to_edge

    cube, _ = fixture_model("cube")
    smooth = cube.manifold.calculate_normals(180).smooth_by_normals()
    marked = MeshModel(manifold=smooth, names=cube.names.copy())
    assert len(smooth.to_mesh64().halfedge_tangent) > 0
    assert marked.refine(8).volume_mm3() > 1000
    result, length = refine_to_edge(marked, 2)
    assert length <= 2 and result.tris() == 768
    assert result.volume_mm3() == pytest.approx(1000)
    assert result.area_mm2() == pytest.approx(600)
    assert result.props == marked.props
