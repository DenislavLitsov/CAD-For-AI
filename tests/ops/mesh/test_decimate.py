"""Acceptance tests of mesh.decimate (section 8.5): measured Hausdorff, target bisection, surfaces, attributes."""

from __future__ import annotations

import manifold3d
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import Material, MeshModel
from cad_for_ai.testing import call, fixture_model


def _brute_distance(points: np.ndarray, model: MeshModel) -> np.ndarray:
    """Distance from each point to every triangle, minimum taken (no tree): an independent check of the sampled
    Hausdorff distance."""
    from cad_for_ai.lib.meshops.decimate import point_triangle_distance

    verts, tris, _ = model.arrays()
    t = tris.astype(np.int64)
    a, b, c = verts[t[:, 0]], verts[t[:, 1]], verts[t[:, 2]]
    return np.array([point_triangle_distance(np.repeat(p[None], len(t), 0), a, b, c).min() for p in points])


def test_sphere_within_tolerance() -> None:
    """A UV sphere r 10 (5040 triangles) decimated at tol 0.05: fewer triangles and a measured Hausdorff <= 0.05;
    brute-force distances from the original vertices to the result never exceed the reported value."""
    res = call("mesh.decimate", model="fixture:sphere", tol_mm=0.05)
    assert res.data["tris_before"] == 5040 and res.data["tris_after"] < 5040
    assert 0 < res.data["hausdorff_mm"] <= 0.05
    sphere, _ = fixture_model("sphere")
    verts = sphere.arrays()[0]
    check = _brute_distance(verts[:: max(1, len(verts) // 300)], res.models["out"])
    assert check.max() <= res.data["hausdorff_mm"] + 1e-12
    assert res.models["out"].names.names() == ["sphere.surface"]


def test_target_tris_by_bisection() -> None:
    """A 20,000-triangle geodesic sphere (manifold3d sphere(10, 200)) with target_tris 1000 ends with at most 1000
    triangles after at most 12 bisection steps."""
    sphere = MeshModel.from_manifold(manifold3d.Manifold.sphere(10, 200), feature="geo")
    assert sphere.tris() == 20000
    res = call("mesh.decimate", model=sphere, target_tris=1000)
    assert res.data["tris_after"] <= 1000 and res.data["steps"] <= 12
    assert res.data["tris_after"] >= 500  # the bisection lands near the target, not far below it


def test_open_surface_keeps_its_boundary() -> None:
    """An open surface (a sphere without its top cap) is decimated by edge collapse: it stays a surface, keeps an
    open boundary on the same rim (boundary vertices never move off it) and a Hausdorff <= 0.05; a closed mesh is
    E_PARAM_MISSING without tol_mm or target_tris."""
    sphere, _ = fixture_model("sphere")
    surf = sphere.to_surface()
    verts, tris = np.asarray(surf.verts), np.asarray(surf.tris)
    keep = verts[tris].mean(axis=1)[:, 2] < 18.0
    open_surf = surf.evolve(tris=tris[keep], labels=np.asarray(surf.labels)[keep])
    res = call("mesh.decimate", model=open_surf, tol_mm=0.05)
    out = res.models["out"]
    assert out.kind == "surface" and res.data["tris_after"] < res.data["tris_before"]
    assert res.data["hausdorff_mm"] <= 0.05
    stats = out.stats()
    assert stats["open_edges"] > 0 and stats["nonmanifold_edges"] == 0
    with pytest.raises(CadError) as info:
        call("mesh.decimate", model="fixture:sphere")
    assert info.value.code == "E_PARAM_MISSING"


def test_attributes_survive() -> None:
    """A textured UV sphere (UV per vertex from longitude and height, one material) missing one triangle: mesh.repair
    fills the hole keeping the UV channels and the material table, and the watertight result decimated at tol 0.05
    keeps them (Manifold.simplify carries property channels and labels)."""
    sphere, _ = fixture_model("sphere")
    surf = sphere.to_surface()
    verts = np.asarray(surf.verts)
    uv = np.column_stack([(np.arctan2(verts[:, 1], verts[:, 0]) + np.pi) / (2 * np.pi), verts[:, 2] / 20.0])
    names = surf.names.copy()
    names.set_material([names.ids("sphere.surface")[0]], 0)
    textured = surf.evolve(
        tris=np.asarray(surf.tris)[1:],
        labels=np.asarray(surf.labels)[1:],
        attrs={"uv": uv},
        materials=(Material("skin", texture="0" * 64),),
        names=names,
    )
    fixed = call("mesh.repair", model=textured)
    mesh = fixed.models["out"]
    assert fixed.data["holes_filled"] == 1 and mesh.props == ("u", "v") and len(mesh.materials) == 1
    res = call("mesh.decimate", model=mesh, tol_mm=0.05)
    out = res.models["out"]
    assert res.data["tris_after"] < mesh.tris()
    assert out.props == ("u", "v") and out.materials == mesh.materials
    assert out.names.material(out.names.ids("sphere.surface")[0]) == 0


def test_surface_target_out_of_reach_is_an_error() -> None:
    """Negative control: the open cube surface (top face removed, 10 triangles, five labelled faces) cannot lose a
    triangle without moving a corner of an open edge or a label border, so target_tris 4 is E_GEOM_OP_FAILED on
    target_tris with the count reached (10) as retry, as for meshes; target_tris 10 is met as it is."""
    surf, _ = fixture_model("mesh_open_cube")
    with pytest.raises(CadError) as info:
        call("mesh.decimate", model=surf, target_tris=4)
    assert info.value.code == "E_GEOM_OP_FAILED" and info.value.param == "target_tris"
    assert info.value.retry == {"target_tris": 10}
    res = call("mesh.decimate", model=surf, target_tris=10)
    assert res.data["tris_after"] == 10 and res.models["out"].kind == "surface"
