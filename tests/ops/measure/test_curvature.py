"""measure.curvature acceptance: sphere r10, cylinder r5, a concave hole, points, the
bracket's fillets and hole, and the discrete estimate on a mesh torus."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.ops.measure import curvature as _curvature  # noqa: F401 - registers measure.curvature
from cad_for_ai.testing import approx, call, envelope


def _assert_sphere(res: object, r: float, rel: float) -> None:
    data = res.data  # type: ignore[attr-defined]
    assert data["k1_per_mm"] == approx(1 / r, rel=rel) and data["k2_per_mm"] == approx(1 / r, rel=rel)
    assert data["mean_per_mm"] == approx(1 / r, rel=rel) and data["gauss_per_mm2"] == approx(1 / r**2, rel=rel)
    assert data["min_convex_radius_mm"] == approx(r, rel=rel) and data["min_concave_radius_mm"] is None


def test_sphere_mesh() -> None:
    """Sphere r 10: k1 = k2 = mean = 1/10 = 0.1, Gaussian 1/100 = 0.01 everywhere. The mesh fixture's one label group
    fits a sphere, so it takes the fitted sphere's exact curvature (method exact_mesh, rel 1e-6)."""
    res = call("measure.curvature", target="fixture:sphere")
    assert res.method == "exact_mesh" and res.accuracy == {"rel": 1e-6}
    _assert_sphere(res, 10.0, 1e-6)
    assert res.data["spots"]["top"][0]["ref"] == "sphere.surface"


@pytest.mark.brep
def test_sphere_brep() -> None:
    """The B-rep sphere r 10 (BRepLProp_SLProps, exact): the same values."""
    res = call("measure.curvature", target="fixture:sphere:kernel=brep")
    assert res.method == "exact_brep"
    _assert_sphere(res, 10.0, 1e-6)


def test_cylinder_wall_mesh() -> None:
    """Cylinder r 5: across the axis k1 = 1/5 = 0.2, along it k2 = 0; mean 0.1, Gaussian 0. On the mesh fixture the
    wall (cylinder.wall) fits a cylinder; the planar caps add k = 0 samples, so the whole model's median k1 is still
    the wall's when the wall holds most of the area (2 pi 5 20 = 628 against 2 pi 25 = 157)."""
    wall = call("measure.curvature", target="fixture:cylinder::cylinder.wall")
    assert wall.data["k1_per_mm"] == approx(0.2) and wall.data["k2_per_mm"] == 0.0
    assert wall.data["mean_per_mm"] == approx(0.1) and wall.data["gauss_per_mm2"] == 0.0
    whole = call("measure.curvature", target="fixture:cylinder")
    assert whole.data["k1_per_mm"] == approx(0.2) and whole.data["min_convex_radius_mm"] == approx(5.0)


@pytest.mark.brep
def test_cylinder_wall_brep() -> None:
    """The B-rep cylinder r 5 selected by type: k1 0.2, k2 0 (exact)."""
    res = call("measure.curvature", target="fixture:cylinder:kernel=brep::faces(type=cyl)")
    assert res.method == "exact_brep"
    assert res.data["k1_per_mm"] == approx(0.2) and res.data["k2_per_mm"] == 0.0


def test_hole_is_concave() -> None:
    """The bore of the tube (inner r 8) curves away from the material: k1 = 0, k2 = -1/8 = -0.125, mean -0.0625,
    min concave radius 8.000 and nothing convex."""
    res = call("measure.curvature", target="fixture:tube::tube.inner")
    assert res.data["k1_per_mm"] == 0.0 and res.data["k2_per_mm"] == approx(-0.125)
    assert res.data["mean_per_mm"] == approx(-0.0625)
    assert res.data["min_concave_radius_mm"] == approx(8.0) and res.data["min_convex_radius_mm"] is None
    assert "min concave r 8.000 mm" in res.summary


@pytest.mark.brep
def test_at_points() -> None:
    """B-rep tube 20/16: at (10, 0, 5) on the outer wall k1 = 1/10, k2 = 0; at (-8, 0, 5) on the bore k1 = 0,
    k2 = -1/8; at (0, 9, 20) on the flat end both 0 (exact). The mesh sphere at its pole: 1/10 both."""
    res = call("measure.curvature", target="fixture:tube:kernel=brep", at_mm=[[10, 0, 5], [-8, 0, 5], [0, 9, 20]])
    assert res.data["k1_per_mm"] == approx([0.1, 0.0, 0.0], abs=1e-9)
    assert res.data["k2_per_mm"] == approx([0.0, -0.125, 0.0], abs=1e-9)
    assert res.data["mean_per_mm"] == approx([0.05, -0.0625, 0.0], abs=1e-9)
    assert res.summary.startswith("3 points: k1 0.1, k2 0 1/mm")
    pole = call("measure.curvature", target="fixture:sphere", at_mm=[[0, 0, 20]])
    assert pole.data["k1_per_mm"] == approx([0.1]) and pole.data["gauss_per_mm2"] == approx([0.01])


@pytest.mark.brep
def test_bracket_fillets_and_hole() -> None:
    """The bracket fixture: r 2 fillets on the four vertical edges (convex, 1/2) and the d10 hole (concave, -1/5):
    min convex radius 2.000, min concave radius 5.000; the planar faces hold most of the area, so the medians are
    0. The tightest spots are the fillets, named round.blend[...]."""
    res = call("measure.curvature", target="fixture:bracket")
    assert res.data["min_convex_radius_mm"] == approx(2.0, rel=1e-6)
    assert res.data["min_concave_radius_mm"] == approx(5.0, rel=1e-6)
    assert res.data["k1_per_mm"] == 0.0 and res.data["k2_per_mm"] == 0.0
    spots = res.data["spots"]
    assert spots["n"] == 4 and all(s["ref"].startswith("round.blend[") for s in spots["top"][:4])


def test_freeform_mesh_estimate() -> None:
    """The mesh torus (R 20, r 5) fits no primitive, so it takes the discrete vertex curvature (method estimate,
    rel 0.05, W_ESTIMATE). Closed forms: around the tube k1 = 1/r = 0.2 everywhere; along the major circle
    k2 = cos v / (R + r cos v): 1/25 = 0.04 at the outer equator (25, 0, 5) and -1/15 at the inner one (15, 0, 5)."""
    res = call("measure.curvature", target="fixture:torus", at_mm=[[25, 0, 5], [15, 0, 5]])
    assert res.method == "estimate" and res.accuracy == {"rel": 0.05}
    assert res.data["k1_per_mm"] == approx([0.2, 0.2], rel=0.05)
    assert res.data["k2_per_mm"] == approx([1 / 25, -1 / 15], rel=0.05)
    assert res.data["min_convex_radius_mm"] == approx(5.0, rel=0.05)
    env = envelope("measure.curvature", target="fixture:torus")
    assert [w["code"] for w in env["warn"]] == ["W_ESTIMATE"] and env["summary"].endswith("(estimate)")


@pytest.mark.brep
def test_torus_brep_medians_and_inner_equator() -> None:
    """B-rep torus R 20, r 5: around the tube k1 = 1/r = 0.2 everywhere (exact); along the ring
    k2 = cos v / (R + r cos v), increasing in cos v, over the area element (R + r cos v) dv. Half the area has |v| >= v0 where R (pi - 2 v0) =
    2 r sin v0 (solved by bisection), so the median k2 = cos v0 / (R + r cos v0) = 0.011334, within the declared
    abs_per_mm (linear interpolation on the faces' triangles). The inner equator v = pi is a closed-form extreme:
    min concave radius R - r = 15.000 exactly; min convex radius r = 5.000. The cone r 10, h 20 (apex at the top):
    k1 = cos(a) / rho over dA ~ rho drho, median at rho = 10 / sqrt 2: cos(a) sqrt 2 / 10 with tan a = 10 / 20; its
    apex is a point of infinite curvature: min convex radius 0."""
    res = call("measure.curvature", target="fixture:torus:kernel=brep")
    lo, hi = 0.0, math.pi / 2
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if 20.0 * (math.pi - 2.0 * mid) > 10.0 * math.sin(mid):
            lo = mid
        else:
            hi = mid
    median_k2 = math.cos(lo) / (20.0 + 5.0 * math.cos(lo))
    assert res.method == "exact_brep" and res.data["k1_per_mm"] == approx(0.2, rel=1e-9)
    assert res.data["k2_per_mm"] == approx(median_k2, abs=res.accuracy["abs_per_mm"])
    assert res.data["min_concave_radius_mm"] == approx(15.0, rel=1e-9)
    assert res.data["min_convex_radius_mm"] == approx(5.0, rel=1e-9)
    cone = call("measure.curvature", target="fixture:cone:kernel=brep::cone.wall")
    expect = math.cos(math.atan(0.5)) * math.sqrt(2.0) / 10.0
    assert cone.data["k1_per_mm"] == approx(expect, abs=cone.accuracy["abs_per_mm"])
    assert cone.data["min_convex_radius_mm"] == 0.0 and cone.data["k2_per_mm"] == 0.0
