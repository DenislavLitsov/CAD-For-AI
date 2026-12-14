"""measure.deviation acceptance: concentric spheres with signs, a sphere against its own
tessellation, spheres r10 and r10.5, a scan cloud against a sphere, concentric squares in 2D, ICP and the signed map."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import cad_for_ai
from cad_for_ai.kernel.pointcloud import PointCloudModel
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.ops.measure import deviation as _deviation  # noqa: F401 - registers measure.deviation
from cad_for_ai.testing import approx, call, envelope, fixture_model


def _fibonacci_sphere(r: float, n: int, centre: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> np.ndarray:
    """n points exactly on the sphere of radius r (golden-angle spiral)."""
    i = np.arange(n) + 0.5
    phi = np.arccos(1.0 - 2.0 * i / n)
    theta = math.pi * (1.0 + math.sqrt(5.0)) * i
    unit = np.column_stack([np.cos(theta) * np.sin(phi), np.sin(theta) * np.sin(phi), np.cos(phi)])
    return r * unit + np.asarray(centre)


def _brep_spheres() -> None:
    from build123d import Sphere

    from cad_for_ai.kernel.brep import BrepModel

    cad_for_ai.save(BrepModel.from_shape(Sphere(10), feature="s10"), "s10")
    cad_for_ai.save(BrepModel.from_shape(Sphere(10.5), feature="s105"), "s105")


@pytest.mark.brep
def test_concentric_spheres_signed() -> None:
    """Concentric B-rep spheres R = 10 and R + d = 10.5: every sample of b lies d = 0.5 outside a along a's outward
    normal: signed mean +0.500 (exact projection onto the B-rep faces, abs 1e-6); with a and b swapped, b lies
    inside a: -0.500."""
    _brep_spheres()
    out = call("measure.deviation", a="s10", b="s105", samples=1000)
    assert out.data["mean_mm"] == approx(0.5, abs=1e-6) and out.data["rms_mm"] == approx(0.5, abs=1e-6)
    inside = call("measure.deviation", a="s105", b="s10", samples=1000)
    assert inside.data["mean_mm"] == approx(-0.5, abs=1e-6)
    assert inside.summary.startswith("hausdorff 0.500 mm, signed mean -0.500 mm")


@pytest.mark.brep
def test_sphere_vs_its_tessellation_within_sagitta() -> None:
    """A B-rep sphere r 10 against its own tessellation at a 0.05 mm chord tolerance: the inscribed triangles stay
    within the sagitta of the surface, so the Hausdorff distance is <= 0.05 and the tessellation lies inside
    (negative mean)."""
    from build123d import Sphere

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.convert import to_mesh

    exact = BrepModel.from_shape(Sphere(10), feature="s10")
    cad_for_ai.save(exact, "s10")
    cad_for_ai.save(to_mesh(exact, tol_mm=0.05, angle_deg=5.0), "s10mesh")
    res = call("measure.deviation", a="s10", b="s10mesh", samples=2000)
    assert 0.0 < res.data["hausdorff_mm"] <= 0.05
    assert res.data["mean_mm"] < 0.0


@pytest.mark.brep
def test_spheres_r10_r105() -> None:
    """Spheres r 10 and r 10.5 (B-rep, concentric): every distance either way is 0.500 (both maxima, the Hausdorff
    distance and p95) within the declared accuracy; the overlap ratio is (10 / 10.5)^3 = 0.863838."""
    _brep_spheres()
    res = call("measure.deviation", a="s10", b="s105", samples=1000)
    tol = res.accuracy["abs_mm"]
    for key in ("hausdorff_mm", "a_to_b_max_mm", "b_to_a_max_mm", "p95_mm"):
        assert res.data[key] == approx(0.5, abs=tol)
    assert res.data["overlap_ratio"] == approx((10 / 10.5) ** 3, rel=1e-3)


def test_scan_cloud_on_larger_sphere() -> None:
    """2000 points exactly on the sphere r 10.5 around the mesh fixture sphere's centre (0, 0, 10). The fixture
    polyhedron is inscribed in r = 10 (vertices on the sphere), so every point is at least 10.5 - 10 = 0.5 outside,
    and at most 10.5 - min_f h_f, where h_f = sqrt(r^2 - rho_f^2) is the distance of facet f's plane from the
    centre (rho_f its circumradius): the signed mean lies in that polygon-exact band. The cloud's points are the
    data: hausdorff_mm is their largest distance (b_to_a), not the surface-to-points spacing (a_to_b). With the cloud
    as a, the statistics are still read at its points, against b's surface and signed by it: b lies inside a, so the
    mean lies in [-upper, -0.5]. Two clouds (a without normals) give unsigned distances and the critical warning
    W_DEVIATION_UNSIGNED."""
    cad_for_ai.save(PointCloudModel(points=_fibonacci_sphere(10.5, 2000, (0.0, 0.0, 10.0))), "scan")
    res = call("measure.deviation", a="fixture:sphere", b="scan")
    model, _ = fixture_model("sphere")
    verts, tris, _ = model.arrays()
    p = verts[tris.astype(np.int64)] - np.array([0.0, 0.0, 10.0])
    ab, ac = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
    cross = np.cross(ab, ac)
    rho = np.linalg.norm(ab, axis=1) * np.linalg.norm(ac, axis=1) * np.linalg.norm(p[:, 2] - p[:, 1], axis=1)
    rho /= 2.0 * np.linalg.norm(cross, axis=1)
    upper = 10.5 - float(np.sqrt(100.0 - rho**2).min())
    assert 0.5 - 1e-9 <= res.data["mean_mm"] <= upper and res.data["b_to_a_max_mm"] <= upper + 1e-9
    assert res.data["hausdorff_mm"] == res.data["b_to_a_max_mm"] < res.data["a_to_b_max_mm"]
    assert res.summary.startswith("hausdorff ") and "from the cloud" in res.summary
    env = envelope("measure.deviation", a="scan", b="fixture:sphere", samples=2000)
    assert not env.get("warn") and -upper - 1e-9 <= env["data"]["mean_mm"] <= -0.5 + 1e-9
    assert env["data"]["hausdorff_mm"] == env["data"]["a_to_b_max_mm"] <= upper + 1e-9
    cad_for_ai.save(PointCloudModel(points=_fibonacci_sphere(10.0, 1500, (0.0, 0.0, 10.0))), "inner")
    both = envelope("measure.deviation", a="inner", b="scan")
    assert [w["code"] for w in both["warn"]] == ["W_DEVIATION_UNSIGNED"] and both["summary"].endswith("(unsigned)")


@pytest.mark.brep
def test_scan_cloud_on_larger_sphere_brep() -> None:
    """The same cloud around the origin against the B-rep sphere r 10: +0.500 for every point (exact projection)."""
    _brep_spheres()
    cad_for_ai.save(PointCloudModel(points=_fibonacci_sphere(10.5, 2000)), "scan")
    res = call("measure.deviation", a="s10", b="scan")
    assert res.data["mean_mm"] == approx(0.5, abs=1e-6) and res.data["b_to_a_max_mm"] == approx(0.5, abs=1e-6)


def _square(name: str, half: float) -> str:
    pts = [[-half, -half], [half, -half], [half, half], [-half, half]]
    cad_for_ai.save(SketchModel(entities=[{"id": "e0", "type": "polyline", "pts": pts, "closed": True}]), name)
    return name


def test_concentric_squares_2d() -> None:
    """Concentric squares 10 and 10.2 as sketches. From a's outline every point is 0.1 from b's (a_to_b_max 0.100);
    b's corner (5.1, 5.1) is 0.1 sqrt 2 = 0.141421 from a's corner (5, 5), the largest distance, so the Hausdorff
    distance is 0.141421 (exact; 0.1 is the one-sided a_to_b value).
    overlap_ratio = 10^2 / 10.2^2 = 0.961169 (shapely areas, exact)."""
    res = call("measure.deviation", a=_square("sq10", 5.0), b=_square("sq102", 5.1))
    assert res.data["a_to_b_max_mm"] == approx(0.1, abs=1e-12)
    assert res.data["hausdorff_mm"] == approx(0.1 * math.sqrt(2.0), abs=1e-12)
    assert res.data["overlap_ratio"] == approx(100.0 / 10.2**2, rel=1e-12)
    assert res.data["mean_mm"] > 0.1 - 1e-12  # b lies outside a everywhere
    assert res.summary.startswith("outlines: hausdorff 0.1414 mm, overlap 0.9612")


def test_icp_recovers_a_shift() -> None:
    """b is the 10 x 20 x 30 box moved by (0.3, -0.2, 0.1). Without alignment the deviation is up to the shift;
    with align=icp (and pca, whose principal axes are distinct here) the transform moves b back by
    (-0.3, 0.2, -0.1) and the remaining deviation vanishes (< 1e-9)."""
    model, _ = fixture_model("box")
    cad_for_ai.save(model.translate((0.3, -0.2, 0.1)), "moved")
    raw = call("measure.deviation", a="fixture:box", b="moved", samples=3000)
    assert raw.data["hausdorff_mm"] > 0.25
    for align in ("icp", "pca"):
        res = call("measure.deviation", a="fixture:box", b="moved", align=align, samples=3000)
        move = np.asarray(res.data["transform"])
        assert move[:3, 3] == approx([-0.3, 0.2, -0.1], abs=1e-9)
        assert move[:3, :3] == approx(np.eye(3), abs=1e-9)
        assert res.data["hausdorff_mm"] < 1e-9 and res.data["overlap_ratio"] == approx(1.0)


def test_signed_map_file(ws: Any) -> None:
    """files.signed_map is an npz in the workspace holding b's sample points and their signed deviations: the box
    11 wide against the box 10 wide gives +0.5 on the moved x sides and the largest |deviation| equals
    b_to_a_max_mm = 0.500."""
    res = call("measure.deviation", a="fixture:box", b="fixture:box:x_mm=11", samples=4000)
    path = Path(ws.root) / res.files["signed_map"]
    assert res.files["signed_map"].endswith(".npz") and path.is_file()
    with np.load(path) as got:
        points, dev = got["points_mm"], got["deviation_mm"]
    assert points.shape == (len(dev), 3) and float(np.abs(dev).max()) == approx(res.data["b_to_a_max_mm"])
    on_sides = np.abs(np.abs(points[:, 0]) - 5.5) < 1e-9
    assert on_sides.any() and dev[on_sides] == approx(0.5)


def test_spike_vertex_counts_in_the_maxima() -> None:
    """a = a 10 x 20 x 30 box; b = the same box with a 0.2 x 0.2 x 2 spike on its top face. The spike's tip is a
    vertex of b, 2 above a's top: b_to_a_max = hausdorff = 2.000 exactly, whatever the sample count (vertices are
    measured with the samples); swapped, a_to_b_max = 2.000. The sampled maxima declare their own accuracy: how far
    the true maximum may lie above (a positive bound); abs_mm stays 1e-6 (every distance is exact on meshes)."""
    import manifold3d as m3d

    from cad_for_ai.kernel.mesh import MeshModel

    box = m3d.Manifold.cube((10, 20, 30))
    spike = m3d.Manifold.cube((0.2, 0.2, 2)).translate((4.9, 9.9, 30))
    cad_for_ai.save(MeshModel.from_manifold(box, feature="box"), "plain")
    cad_for_ai.save(MeshModel.from_manifold(box + spike, feature="box"), "spiked")
    for n in (200, 2000):
        res = call("measure.deviation", a="plain", b="spiked", samples=n)
        assert res.data["b_to_a_max_mm"] == approx(2.0, abs=1e-12) and res.data["hausdorff_mm"] == approx(2.0)
        assert res.accuracy["abs_mm"] == approx(1e-6) and res.accuracy["hausdorff_mm"] > 0
    swapped = call("measure.deviation", a="spiked", b="plain", samples=200)
    assert swapped.data["a_to_b_max_mm"] == approx(2.0, abs=1e-12)


@pytest.mark.brep
def test_bspline_spheres_project_exactly() -> None:
    """Spheres r 10 and r 10.5 converted to B-spline faces (BRepBuilderAPI_NurbsConvert): no closed form, so samples
    are projected onto the exact faces by OCCT (one projector per face); every distance is 0.500 (abs 1e-6), as for
    the analytic spheres, and abs_mm stays 1e-6 because no sample is left on the tessellation."""
    from build123d import Sphere
    from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert

    from cad_for_ai.kernel.brep import BrepModel

    for r in (10.0, 10.5):
        shape = BRepBuilderAPI_NurbsConvert(Sphere(r).wrapped, True).Shape()
        cad_for_ai.save(BrepModel.from_shape(shape, feature="ns"), f"ns{int(r * 10)}")
    res = call("measure.deviation", a="ns100", b="ns105", samples=1000)
    assert res.accuracy["abs_mm"] == approx(1e-6)
    for key in ("hausdorff_mm", "a_to_b_max_mm", "b_to_a_max_mm", "mean_mm", "p95_mm"):
        assert res.data[key] == approx(0.5, abs=1e-6), key
