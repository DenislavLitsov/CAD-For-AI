"""Acceptance tests of mesh.primitive (section 8.5): polygon-exact volumes and areas, roles by normal, placement."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call, fixture_model, polygon


def _revolved_volume(profile: list[tuple[float, float]], n: int) -> float:
    """V = n sin(2 pi / n) Int_P r dA of the discrete revolution of the (r, z) polygon P (Green's theorem:
    Int_P r dA = sum (r_a + r_b)(r_a z_b - r_b z_a) / 6 over the edges)."""
    m = len(profile)
    acc = 0.0
    for i in range(m):
        ra, za = profile[i]
        rb, zb = profile[(i + 1) % m]
        acc += (ra + rb) * (ra * zb - rb * za) / 6.0
    return n * math.sin(2.0 * math.pi / n) * acc


def test_box() -> None:
    """Box 10 x 20 x 30: V = 6000, A = 2 (200 + 600 + 300) = 2200, 12 triangles; six faces named by normal and the
    bounding-box centre at the origin."""
    res = call("mesh.primitive", shape="box", size_mm=[10, 20, 30], feature="blk")
    assert res.data["volume_mm3"] == approx(6000.0)
    assert res.data["area_mm2"] == approx(2200.0)
    assert res.data["tris"] == 12
    model = res.models["out"]
    assert model.names.names() == [
        "blk.bottom",
        "blk.side[+x]",
        "blk.side[+y]",
        "blk.side[-x]",
        "blk.side[-y]",
        "blk.top",
    ]
    assert model.bbox() == ((-5.0, -10.0, -15.0), (5.0, 10.0, 15.0))
    top = model.face_props(model.names.ids("blk.top")[0])
    assert top.type == "plane" and top.normal == (0.0, 0.0, 1.0)
    side = model.face_props(model.names.ids("blk.side[+x]")[0])
    assert side.normal == (1.0, 0.0, 0.0) and side.area_mm2 == approx(600.0)


def test_box_min_corner_placement() -> None:
    """center=false puts a box's min corner at the origin: bbox (0, 0, 0)..(10, 20, 30)."""
    model = call("mesh.primitive", shape="box", size_mm=[10, 20, 30], center=False).models["out"]
    assert model.bbox() == ((0.0, 0.0, 0.0), (10.0, 20.0, 30.0))


def test_cylinder() -> None:
    """A 64-segment cylinder r 5 h 20: V = 32 r^2 sin(2 pi/64) h (the inscribed 64-gon prism), A = 2 x polygon area
    + perimeter x h; roles bottom wall top; resting on z = 0 with center=false; the wall fits a cylinder of
    radius 5 (the fit runs through the polygon vertices, which lie on the true circle)."""
    res = call("mesh.primitive", shape="cylinder", r_mm=5, h_mm=20, segments=64, center=False)
    p = polygon(64)
    assert res.data["volume_mm3"] == approx(p.cylinder_mm3(5, 20))
    assert res.data["area_mm2"] == approx(2 * p.area_mm2(5) + p.perimeter_mm(5) * 20)
    model = res.models["out"]
    assert sorted(n.split(".", 1)[1] for n in model.names.names()) == ["bottom", "top", "wall"]
    lo, hi = model.bbox()
    assert lo[2] == 0.0 and hi[2] == approx(20.0)
    wall = model.face_props(model.names.ids(f"{model.names.names()[0].split('.')[0]}.wall")[0])
    assert wall.type == "cyl" and wall.radius_mm == approx(5.0, rel=1e-9)  # vertices lie on r = 5


def test_sphere() -> None:
    """A sphere r 10 at the default tolerance (72 segments, 36 bands) is the UV sphere of fixture:sphere, whose exact
    polygon volume is computed independently by the core (n sin(2 pi/n) Int_P x dA)."""
    _, exact = fixture_model("sphere", r_mm=10)
    res = call("mesh.primitive", shape="sphere", r_mm=10)
    assert res.data["volume_mm3"] == approx(exact["volume_mm3"], rel=1e-12)
    assert res.data["area_mm2"] == approx(exact["area_mm2"], rel=1e-12)
    assert res.accuracy["abs_mm"] == approx(2 * 10 * (1 - math.cos(math.pi / 72)))  # both chords of 72 segments


def test_cone_torus_capsule() -> None:
    """Polygon-exact volumes: cone r 10 h 20 = (1/3) A_n h; frustum r 10/5 h 20 = h/3 (A1 + A2 + sqrt(A1 A2));
    torus R 20 r 5 = n sin(2 pi/n) R (k/2 r^2 sin(2 pi/k)) (Pappus on the k-gon tube, n x k segments 32 x 16);
    capsule r 5 h 30 = n sin(2 pi/n) Int_P r dA of its meridian polygon (n = 32)."""
    n = 72
    a1 = polygon(n).area_mm2(10)
    res = call("mesh.primitive", shape="cone", r_mm=10, h_mm=20)
    assert res.data["volume_mm3"] == approx(a1 * 20 / 3)
    a2 = polygon(n).area_mm2(5)
    res = call("mesh.primitive", shape="cone", r_mm=10, r2_mm=5, h_mm=20)
    assert res.data["volume_mm3"] == approx(20 / 3 * (a1 + a2 + math.sqrt(a1 * a2)))
    res = call("mesh.primitive", shape="torus", r_mm=20, minor_r_mm=5, segments=32)
    assert res.data["volume_mm3"] == approx(32 * math.sin(2 * math.pi / 32) * 20 * polygon(32).area_mm2(5))
    k = 8  # quarter circle segments of a 32-segment capsule
    low = [(5 * math.sin(math.pi / 2 * j / k), 5 - 5 * math.cos(math.pi / 2 * j / k)) for j in range(k + 1)]
    high = [
        (5 * math.sin(math.pi / 2 + math.pi / 2 * j / k), 25 - 5 * math.cos(math.pi / 2 + math.pi / 2 * j / k))
        for j in range(k + 1)
    ]
    profile = [(0.0 if abs(r) < 1e-12 else r, z) for r, z in low + high]
    res = call("mesh.primitive", shape="capsule", r_mm=5, h_mm=30, segments=32)
    assert res.data["volume_mm3"] == approx(_revolved_volume(profile, 32), rel=1e-9)
    assert sorted(n.split(".", 1)[1] for n in res.models["out"].names.names()) == ["bottom", "top", "wall"]


def test_parameter_errors() -> None:
    """A box without size_mm is E_PARAM_MISSING; a radius on a box is E_PARAM_CONFLICT; a short capsule and a torus
    tube wider than its major radius are E_PARAM_RANGE (with a retry for the capsule)."""
    with pytest.raises(CadError) as info:
        call("mesh.primitive", shape="box")
    assert info.value.code == "E_PARAM_MISSING" and info.value.param == "size_mm"
    with pytest.raises(CadError) as info:
        call("mesh.primitive", shape="box", size_mm=[1, 2, 3], r_mm=2)
    assert info.value.code == "E_PARAM_CONFLICT"
    with pytest.raises(CadError) as info:
        call("mesh.primitive", shape="capsule", r_mm=5, h_mm=6)
    assert info.value.code == "E_PARAM_RANGE" and info.value.retry == {"h_mm": 10.0}
    with pytest.raises(CadError) as info:
        call("mesh.primitive", shape="torus", r_mm=5, minor_r_mm=5)
    assert info.value.code == "E_PARAM_RANGE"


def test_size_guard_and_retry() -> None:
    """Negative control: a sphere of 100000 segments has 50000 bands, about 2 x 100001 x 50001 = 1e10 triangles, far
    over settings.max_tris (5e6): E_TOO_LARGE on segments before building, with a retry whose sphere fits (sphere
    of n segments: n x ceil(n/2) bands, 2 (n + 1) (bands + 1) triangles at most)."""
    with pytest.raises(CadError) as info:
        call("mesh.primitive", shape="sphere", r_mm=10, segments=100000)
    assert info.value.code == "E_TOO_LARGE" and info.value.param == "segments"
    n = info.value.retry["segments"]
    assert 2 * (n + 1) * (math.ceil(n / 2) + 1) <= 5_000_000 < 2 * (n + 2) * (math.ceil((n + 1) / 2) + 1)


def test_cone_wider_at_the_top_and_declared_accuracy() -> None:
    """A cone r 5 at the bottom and r2 20 at the top: the segment count follows the wider rim, so its chord sagitta
    20 (1 - cos(pi/n)) stays within tess_tol_mm 0.01, and accuracy.abs_mm is that sagitta (the review found 52
    segments: 0.0365 on the top rim). A sphere r 10 (72 segments, 36 bands) declares the sum of both chords,
    2 x 10 (1 - cos(pi/72)) = 0.019034, and no point of its facets lies farther than that from the ideal sphere
    (dense barycentric samples; the face centres sit below both chords, about 0.019, twice one sagitta)."""
    res = call("mesh.primitive", shape="cone", r_mm=5, r2_mm=20, h_mm=10, center=False)
    sag = res.accuracy["abs_mm"]
    assert sag <= 0.01
    verts, _, _ = res.models["out"].arrays()
    top = np.asarray(verts)[np.abs(np.asarray(verts)[:, 2] - 10.0) < 1e-9]
    n = len(top) - 1 if np.any(np.linalg.norm(top[:, :2], axis=1) < 1e-9) else len(top)
    assert sag == approx(20 * (1 - math.cos(math.pi / n)), rel=1e-9)
    res = call("mesh.primitive", shape="sphere", r_mm=10)
    assert res.accuracy["abs_mm"] == approx(2 * 10 * (1 - math.cos(math.pi / 72)), rel=1e-9)
    verts, tris, _ = res.models["out"].arrays()
    tv = np.asarray(verts)[np.asarray(tris, dtype=np.int64)]
    w = np.array([(a, b, 1 - a - b) for a in np.linspace(0, 1, 7) for b in np.linspace(0, 1, 7) if a + b <= 1])
    pts = np.einsum("kj,tjd->tkd", w, tv).reshape(-1, 3)
    dev = np.abs(np.linalg.norm(pts - [0.0, 0.0, 0.0], axis=1) - 10.0)
    assert dev.max() <= res.accuracy["abs_mm"] and dev.max() > 0.015
