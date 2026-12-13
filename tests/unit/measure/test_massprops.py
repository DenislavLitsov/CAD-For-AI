"""lib/measure/massprops.py: polyhedral volume integrals, B-rep volume properties, principal axes, the parallel-axis
combination of parts, rigid motions, areas, projected areas and lengths."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.lib.measure import massprops as mp


def _box(lo: tuple[float, float, float], hi: tuple[float, float, float]) -> tuple[np.ndarray, np.ndarray]:
    """8 vertices and 12 outward triangles of an axis-aligned box."""
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    v = np.array(
        [[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0], [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]]
    )
    quads = [(4, 5, 6, 7), (0, 3, 2, 1), (1, 2, 6, 5), (0, 4, 7, 3), (3, 7, 6, 2), (0, 1, 5, 4)]
    t = []
    for a, b, c, d in quads:
        t += [(a, b, c), (a, c, d)]
    return v, np.array(t)


def _rot(ax: float, ay: float, az: float) -> np.ndarray:
    cx, sx, cy, sy, cz, sz = math.cos(ax), math.sin(ax), math.cos(ay), math.sin(ay), math.cos(az), math.sin(az)
    rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return rz @ ry @ rx


def test_box_volume_centroid_and_tensor() -> None:
    """Box a x b x c = 2 x 4 x 6 at (1, 2, 3): V = 48, centroid = its centre, I_xx = V (b^2 + c^2) / 12 = 208,
    I_yy = V (a^2 + c^2) / 12 = 160, I_zz = V (a^2 + b^2) / 12 = 80 at unit density, no products."""
    v, t = _box((0.0, 0.0, 0.0), (2.0, 4.0, 6.0))
    p = mp.polyhedron_props(v + [0.0, 0.0, 0.0], t)
    assert p.volume_mm3 == pytest.approx(48.0, rel=1e-12)
    assert p.centroid_mm == pytest.approx([1.0, 2.0, 3.0], abs=1e-12)
    assert np.allclose(p.tensor_mm5, np.diag([208.0, 160.0, 80.0]), rtol=1e-12, atol=1e-9)


def test_tetrahedron_closed_form() -> None:
    """Unit tetrahedron (0,0,0),(1,0,0),(0,1,0),(0,0,1): V = 1/6, centroid 1/4 each; int x^2 dV = 1/60 and
    int x y dV = 1/120 about the origin, so about the centroid S_xx = 1/60 - V/16 = 3/480 = 1/160 and
    S_xy = 1/120 - V/16 = -1/480; I_xx = S_yy + S_zz = 1/80, product -S_xy = +1/480 in the tensor."""
    v = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])
    t = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])
    p = mp.polyhedron_props(v, t)
    assert p.volume_mm3 == pytest.approx(1 / 6, rel=1e-12)
    assert p.centroid_mm == pytest.approx([0.25, 0.25, 0.25], rel=1e-12)
    assert p.tensor_mm5[0, 0] == pytest.approx(1 / 80, rel=1e-12)
    assert p.tensor_mm5[0, 1] == pytest.approx(1 / 480, rel=1e-12)


def test_rotated_box_tensor_and_moved() -> None:
    """A rotated box has T = R diag(I) R^T; VolumeProps.moved gives the same as integrating the moved vertices."""
    v, t = _box((-1.0, -2.0, -3.0), (1.0, 2.0, 3.0))
    r = _rot(0.3, -0.7, 1.1)
    m4 = np.eye(4)
    m4[:3, :3] = r
    m4[:3, 3] = [5.0, -2.0, 7.0]
    moved_v = v @ r.T + m4[:3, 3]
    direct = mp.polyhedron_props(moved_v, t)
    base = mp.polyhedron_props(v, t)
    via = base.moved(m4)
    assert direct.volume_mm3 == pytest.approx(48.0, rel=1e-12)
    assert np.allclose(direct.centroid_mm, [5.0, -2.0, 7.0], atol=1e-12)
    assert np.allclose(direct.tensor_mm5, r @ np.diag([208.0, 160.0, 80.0]) @ r.T, rtol=1e-11, atol=1e-9)
    assert np.allclose(via.tensor_mm5, direct.tensor_mm5, rtol=1e-11, atol=1e-9)
    assert np.allclose(via.centroid_mm, direct.centroid_mm, atol=1e-12)


def test_principal_conventions() -> None:
    """Moments ascend; axes are sign-normalised rows; equal moments are flagged and get world-aligned axes."""
    r = _rot(0.2, 0.4, -0.9)
    t = r @ np.diag([3.0, 1.0, 2.0]) @ r.T
    w, axes, deg = mp.principal(t)
    assert w == pytest.approx([1.0, 2.0, 3.0], rel=1e-12)
    assert not deg
    for k, col in enumerate((1, 2, 0)):
        ref = mp.sign_normalised(r[:, col])
        assert axes[k] == pytest.approx(ref, abs=1e-9)
        assert axes[k][int(np.argmax(np.abs(axes[k])))] > 0
    # a cylinder along z: two equal moments, canonical x and y axes
    w, axes, deg = mp.principal(np.diag([5.0, 5.0, 2.0]))
    assert w == pytest.approx([2.0, 5.0, 5.0])
    assert deg == [[1, 2]]
    assert np.allclose(axes, [[0, 0, 1], [1, 0, 0], [0, 1, 0]])
    w, axes, deg = mp.principal(np.eye(3) * 7.0)
    assert deg == [[0, 1], [0, 2], [1, 2]] and np.allclose(axes, np.eye(3))


def test_combine_two_cubes_parallel_axis() -> None:
    """Cubes [0,10]^3 (1 g/cm3) and [10,20]x[0,10]^2 (3 g/cm3): m = 1 + 3 = 4 g, com x = (5 + 45) / 4 = 12.5,
    Ixx = 4 x 200 / 12 = 66.667 g mm2 (no offset in y, z), Iyy = 66.667 + 1 x 7.5^2 + 3 x 2.5^2 = 141.667."""
    va, ta = _box((0.0, 0.0, 0.0), (10.0, 10.0, 10.0))
    vb, tb = _box((10.0, 0.0, 0.0), (20.0, 10.0, 10.0))
    c = mp.combine([(mp.polyhedron_props(va, ta), 1.0), (mp.polyhedron_props(vb, tb), 3.0)])
    assert c.mass_g == pytest.approx(4.0, rel=1e-12)
    assert c.com_mm == pytest.approx([12.5, 5.0, 5.0], rel=1e-12)
    assert c.inertia_g_mm2[0, 0] == pytest.approx(800 / 12, rel=1e-12)
    assert c.inertia_g_mm2[1, 1] == pytest.approx(800 / 12 + 56.25 + 18.75, rel=1e-12)
    assert c.volume_mm3 == pytest.approx(2000.0)


def test_tri_areas_and_projected_area() -> None:
    """Two overlapping unit squares (offset 0.5 in x) cast a 1.5 x 1 shadow: the union counts the overlap once;
    a square tilted 60 deg about x casts cos(60) = 0.5 of its area along z."""
    sq = np.array([[[0, 0, 0], [1, 0, 0], [1, 1, 0]], [[0, 0, 0], [1, 1, 0], [0, 1, 0]]], dtype=float)
    two = np.concatenate([sq, sq + [0.5, 0.0, 1.0]])
    assert mp.projected_area(two, [0, 0, 1]) == pytest.approx(1.5, rel=1e-12)
    assert mp.tri_areas(two.reshape(-1, 3), np.arange(12).reshape(-1, 3)).sum() == pytest.approx(2.0)
    tilt = sq @ _rot(math.radians(60), 0, 0).T
    assert mp.projected_area(tilt, [0, 0, -1]) == pytest.approx(0.5, rel=1e-12)


def test_accuracy_of_tessellations() -> None:
    """B-reps are exact_brep; plain meshes exact_mesh; meshes with provenance.tess carry the tessellation bound:
    abs_mm = the chord tolerance, rel = 4 (1 - cos 2 deg) = 2.4363e-3."""
    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.model import Provenance

    mesh, _ = get_fixture("cube")
    assert mp.accuracy_of(mesh) == ("exact_mesh", {"rel": 1e-9})
    tess = mesh.evolve(provenance=Provenance("x", "", (), {}, tess={"tol_mm": 0.02, "angle_deg": 2.0}))
    method, acc = mp.accuracy_of(tess)
    assert method == "tess" and acc["abs_mm"] == 0.02
    assert acc["rel"] == pytest.approx(4 * (1 - math.cos(math.radians(2.0))))


@pytest.mark.brep
def test_brep_props_lengths_and_loops() -> None:
    """BRepGProp on a cylinder r 5 h 20: V = 500 pi, Izz = V r^2 / 2, Ixx = V (3 r^2 + h^2) / 12; the wall's
    geometric boundary is its two rims (2 x 10 pi, the seam left out); the circle edge is 10 pi long."""
    from cad_for_ai.kernel.fixtures import get_fixture

    m, _ = get_fixture("cylinder", kernel="brep")
    p = mp.brep_props(m.solid())
    v = 500 * math.pi
    assert p.volume_mm3 == pytest.approx(v, rel=1e-12)
    assert p.tensor_mm5[2, 2] == pytest.approx(v * 12.5, rel=1e-10)
    assert p.tensor_mm5[0, 0] == pytest.approx(v * (75 + 400) / 12, rel=1e-10)
    wall = m.names.ids("cylinder.wall")[0]
    outer, inner, holes = mp.brep_face_loops(m.faces()[wall])
    assert outer == pytest.approx(20 * math.pi, rel=1e-12) and inner == 0 and holes == 0
    circles = [i for i in range(len(m.edges())) if m.edge_props(i).type == "circle"]
    assert mp.brep_length([m.edges()[circles[0]]]) == pytest.approx(10 * math.pi, rel=1e-12)
    assert mp.brep_area(m.faces()) == pytest.approx(2 * math.pi * 25 + 2 * math.pi * 5 * 20, rel=1e-12)
