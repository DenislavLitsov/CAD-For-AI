"""Acceptance tests of gen.vessel (section 8.6)."""

from __future__ import annotations

import itertools
import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.layers import LayerPlan
from cad_for_ai.testing import approx, call, envelope, polygon


def _wall_layers(height: float, floor: float, lip_z: float) -> np.ndarray:
    mids = LayerPlan(0.2, 0.2).mids(height)
    return mids[(mids > floor) & (mids < lip_z)]


def _columns(mesh: object, z: float) -> int:
    """The number of columns of a round vessel: the vertices of the exact section's outer contour that lie on its
    circumcircle (where the section crosses the columns' vertical edges; it also crosses the diagonals, inside)."""
    outer = max((np.asarray(p) for p in mesh.manifold.slice(z).to_polygons()), key=len)  # type: ignore[attr-defined]
    radii = np.linalg.norm(outer, axis=1)
    return int(np.sum(radii >= radii.max() - 1e-9))


def test_cylinder_wall_and_capacity() -> None:
    """Cylinder vessel r 30 (wall centre), wall 1.6, floor 1.6, height 50, round lip (starting at 50 - 0.8). The
    columns n are a multiple of 8 whose chords stay within 0.002 mm of the outer circle: 30.8 (1 - cos(pi/n)) <= 0.002.
    On every 0.2 mm layer between floor and lip (exact Manifold.slice at the mid heights, 238 layers) the contours are
    the n-gons of circumradius 30.8 and 29.2 (slice vertices at the corners, radius R, or on the cut diagonals, the
    edge midpoints at R cos(pi/n)): the wall is 1.600 wide (1.6 cos(pi/n) between vertex and edge, within 0.005); the
    reported widths agree. Capacity = the n-gon area of r 29.2 x (H - floor) / 1000 ml (the mesh's own cavity), and
    pi x 29.2^2 x 48.4 / 1000 within the polygon's 2 pi^2 / (3 n^2) relative."""
    res = call("gen.vessel", mid_radius_mm="30", height_mm=50, wall_mm=1.6, floor_mm=1.6)
    mesh = res.models["out"]
    n = _columns(mesh, 10.1)
    assert n % 8 == 0 and 30.8 * (1 - math.cos(math.pi / n)) <= 0.002 and n >= 64
    assert res.data["wall_width_min_mm"] == approx(1.6, abs=0.005)
    assert res.data["wall_width_max_mm"] == approx(1.6, abs=0.005)
    assert res.data["capacity_ml"] == approx(polygon(n).area_mm2(29.2) * 48.4 / 1000.0, rel=1e-9)
    assert res.data["capacity_ml"] == approx(math.pi * 29.2**2 * 48.4 / 1000.0, rel=2 * math.pi**2 / (3 * n**2))
    layers = _wall_layers(50.0, 1.6, 49.2)
    assert len(layers) == 238
    for z in layers:
        polys = [np.asarray(p) for p in mesh.manifold.slice(float(z)).to_polygons()]
        radii = sorted((np.linalg.norm(p, axis=1) for p in polys), key=lambda r: r.mean())
        assert len(radii) == 2
        for r, big in zip(radii, (29.2, 30.8)):
            assert r.max() == approx(big, abs=1e-9) and r.min() >= big * math.cos(math.pi / n) - 1e-9
    assert sorted(mesh.names.names()) == [f"vessel1.{r}" for r in ("bottom", "floor", "inner", "lip", "outer")]


def _cavity_by_slices(mesh: object, zs: np.ndarray, height: float) -> float:
    """The cavity from exact sections: between two rings z0 < z1 the inner contour's area is a quadratic in z (the
    section's vertices run along the band's edges), so the 2-point Gauss rule (z0 + z1) / 2 -+ dz / (2 sqrt 3) is
    exact for it; the top ring's area (a section just under it) is held to the full height."""

    def inner_area(z: float) -> float:
        polys = [np.asarray(p) for p in mesh.manifold.slice(float(z)).to_polygons()]  # type: ignore[attr-defined]
        areas = [
            abs(0.5 * float(np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1]))) for p in polys
        ]
        assert len(areas) == 2
        return min(areas)

    total = 0.0
    for z0, z1 in itertools.pairwise(zs):
        mid, half = (z0 + z1) / 2.0, (z1 - z0) / (2.0 * math.sqrt(3.0))
        total += (inner_area(mid - half) + inner_area(mid + half)) * (z1 - z0) / 2.0
    return total + inner_area(zs[-1] - 1e-7) * (height - zs[-1])


def test_twisted_capacity_is_the_meshs_cavity() -> None:
    """12 ribs of depth 3 (r = 30 + 3 sin(12 theta)) turned a full turn over 20 mm, wall 1.6, floor 1.6, round lip from
    19.2: the reported capacity is the mesh's own cavity, integrated independently from exact sections band by band
    (rings at the floor, every 0.2 mm and the lip start), within the declared relative 1e-9."""
    res = call(
        "gen.vessel",
        mid_radius_mm="30 + 3*sin(radians(12*theta))",
        height_mm=20,
        wall_mm=1.6,
        floor_mm=1.6,
        twist_deg=360,
    )
    zs = np.round(np.arange(1.6, 19.2 + 1e-9, 0.2), 12)
    expect = _cavity_by_slices(res.models["out"], zs, 20.0)
    assert res.data["capacity_ml"] * 1000.0 == approx(expect, rel=1e-9)


def test_ribbed_twisted_wall_stays_constant() -> None:
    """Six ribs, r = 30 + 2 sin(6 theta), turned 90 deg over 30 mm: every horizontal section's wall is still 1.6
    wide: the reported min and max lie within 0.005 of 1.6, and shapely's distance between the outer and inner
    contours (an independent library) agrees on sampled layers."""
    from shapely.geometry import LinearRing

    res = call(
        "gen.vessel",
        mid_radius_mm="30 + 2*sin(radians(6*theta))",
        height_mm=30,
        wall_mm=1.6,
        floor_mm=1.6,
        twist_deg=90,
    )
    assert res.data["wall_width_min_mm"] == approx(1.6, abs=0.005)
    assert res.data["wall_width_max_mm"] == approx(1.6, abs=0.005)
    mesh = res.models["out"]
    for z in (2.1, 10.3, 20.5, 28.9):
        polys = [np.asarray(p) for p in mesh.manifold.slice(z).to_polygons()]
        outer, inner = sorted(polys, key=lambda p: -abs(LinearRing(p).length))
        assert LinearRing(outer).distance(LinearRing(inner)) == approx(1.6, abs=0.005)
    # the ribs turn: the radius maximum moves by twist(z) = 90 z / 30 deg
    low = np.asarray(mesh.manifold.slice(1.0).to_polygons()[0])
    high = np.asarray(mesh.manifold.slice(28.0).to_polygons()[0])
    peak = [math.degrees(math.atan2(*p[np.argmax(np.linalg.norm(p, axis=1))][::-1])) % 60.0 for p in (low, high)]
    assert (peak[1] - peak[0]) % 60.0 == approx((90.0 * 27.0 / 30.0) % 60.0, abs=1.0)


def test_table_radius_and_flat_lip() -> None:
    """A table cone, r = 20 + z/4 from z 0 to 40, wall 1.2, floor 2, flat lip: the inner rings are n-gons of
    circumradius u(z) = r(z) - 0.6, so capacity = c x integral_2^40 u^2 dz = c x 4/3 (29.4^3 - 19.9^3) with
    c = n/2 sin(2 pi/n) (the n-gon area factor, n read from a section); the flat lip keeps the wall to the full
    height."""
    res = call("gen.vessel", mid_radius_mm=[[0, 20], [40, 30]], height_mm=40, wall_mm=1.2, floor_mm=2, lip="flat")
    n = _columns(res.models["out"], 20.1)
    c = n / 2 * math.sin(2 * math.pi / n)
    assert res.data["capacity_ml"] * 1000.0 == approx(c * 4.0 / 3.0 * (29.4**3 - 19.9**3), rel=1e-9)
    assert res.data["wall_width_min_mm"] == approx(1.2, abs=0.005) and res.data["wall_width_max_mm"] == approx(
        1.2, abs=0.005
    )
    lo, hi = res.models["out"].bbox()
    assert hi[2] == approx(40.0) and lo[2] == 0.0


def test_bad_radius() -> None:
    """Negative controls: an unknown name in the expression (E_EXPR_INVALID), ridges sharper than the half wall
    (60 ribs of depth 3 with a 4 mm wall fold the offset: E_GEOM_OP_FAILED), a radius below half the wall
    (E_PARAM_RANGE), a floor up to the lip (E_PARAM_RANGE); the repaired call (6 ribs, wall 1.6) builds."""
    with pytest.raises(CadError) as info:
        call("gen.vessel", mid_radius_mm="30 + rib", height_mm=20, wall_mm=1.6, floor_mm=1.6)
    assert info.value.code == "E_EXPR_INVALID" and info.value.param == "mid_radius_mm"
    with pytest.raises(CadError) as info:
        call("gen.vessel", mid_radius_mm="30 +* 2", height_mm=20, wall_mm=1.6, floor_mm=1.6)
    assert info.value.code == "E_EXPR_INVALID" and info.value.param == "mid_radius_mm"
    with pytest.raises(CadError) as info:
        call("gen.vessel", mid_radius_mm="30 + 3*sin(radians(60*theta))", height_mm=20, wall_mm=4, floor_mm=1.6)
    assert info.value.code == "E_GEOM_OP_FAILED"
    with pytest.raises(CadError) as info:
        call("gen.vessel", mid_radius_mm="0.5", height_mm=20, wall_mm=1.6, floor_mm=1.6)
    assert info.value.code == "E_PARAM_RANGE"
    with pytest.raises(CadError) as info:
        call("gen.vessel", mid_radius_mm="30", height_mm=20, wall_mm=1.6, floor_mm=19.5)
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "floor_mm"
    ok = call("gen.vessel", mid_radius_mm="30 + 3*sin(radians(6*theta))", height_mm=10, wall_mm=1.6, floor_mm=1.6)
    assert ok.data["wall_width_min_mm"] == approx(1.6, abs=0.005)


def test_quantity_radius() -> None:
    """A constant radius given as a quantity string ("3 cm", "30 mm") is the cylinder r 30: the same capacity as
    "30", and the conversion is echoed in meta.converted."""
    plain = call("gen.vessel", mid_radius_mm="30", height_mm=10, wall_mm=1.6, floor_mm=1.6)
    for text in ("3 cm", "30 mm"):
        res = call("gen.vessel", mid_radius_mm=text, height_mm=10, wall_mm=1.6, floor_mm=1.6)
        assert res.data["capacity_ml"] == approx(plain.data["capacity_ml"], rel=1e-9)
    env = envelope("gen.vessel", mid_radius_mm="3 cm", height_mm=10, wall_mm=1.6, floor_mm=1.6)
    assert any("mid_radius_mm" in c for c in env["meta"]["converted"])
