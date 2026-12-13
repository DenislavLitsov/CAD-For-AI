"""measure.bbox acceptance (ARCHITECTURE.md 8.9): axis-aligned boxes, a randomly rotated box gets an oriented box
equal to its dimensions within 1e-6 (both kernels), exact boxes of curved shapes, assemblies at a pose."""

from __future__ import annotations

import math

import numpy as np
import pytest

import cad_for_ai
from cad_for_ai.ops.measure import bbox as _bbox  # noqa: F401 - registers measure.bbox
from cad_for_ai.testing import approx, call


def test_box_aabb() -> None:
    """fixture:box 10 x 20 x 30, centred on z with its base at z = 0: min (-5, -10, 0), max (5, 10, 30); axis-aligned
    parts get the identity as oriented axes and obb_size_mm = size_mm."""
    res = call("measure.bbox", model="fixture:box", oriented=True)
    assert res.data["min_mm"] == approx([-5, -10, 0]) and res.data["max_mm"] == approx([5, 10, 30])
    assert res.data["size_mm"] == approx([10, 20, 30])
    assert np.allclose(res.data["obb_axes"], np.eye(3)) and res.data["obb_size_mm"] == approx([10, 20, 30])
    assert "obb_size_mm" not in call("measure.bbox", model="fixture:box").data


def _random_rotation(seed: int) -> np.ndarray:
    """A random proper rotation (QR of a Gaussian matrix, sign-fixed)."""
    q, r = np.linalg.qr(np.random.default_rng(seed).normal(size=(3, 3)))
    q = q @ np.diag(np.sign(np.diag(r)))
    return q if np.linalg.det(q) > 0 else -q


def test_rotated_box_obb_mesh() -> None:
    """The 10 x 20 x 30 mesh box under random rotations: the oriented box's sizes are 10, 20, 30 within 1e-6, and its
    axes are the rotated box axes."""
    from cad_for_ai.kernel.fixtures import get_fixture

    box, _ = get_fixture("box")
    for seed in (1, 2, 3):
        rot = _random_rotation(seed)
        m4 = np.eye(4)
        m4[:3, :3] = rot
        m4[:3, 3] = [3.0, -7.0, 11.0]
        res = call("measure.bbox", model=box.transform(m4), oriented=True)
        assert sorted(res.data["obb_size_mm"]) == approx([10.0, 20.0, 30.0], abs=1e-6)
        for axis in res.data["obb_axes"]:
            assert max(abs(float(np.dot(axis, rot[:, k]))) for k in range(3)) == approx(1.0, abs=1e-9)


@pytest.mark.brep
def test_rotated_box_obb_both_kernels() -> None:
    """The same box as a B-rep (build123d) under a random rotation: the axes found on its tessellation (a hull face
    lies on each box face) and the exact extents along them give 10, 20, 30 within 1e-6; its tessellation gives the
    same."""
    from build123d import Box, Location

    rot = _random_rotation(7)
    angles = _euler_deg(rot)
    shape = Location((3, -7, 11), angles) * Box(10, 20, 30)
    cad_for_ai.save(shape, "tilted")
    res = call("measure.bbox", model="tilted", oriented=True)
    assert sorted(res.data["obb_size_mm"]) == approx([10.0, 20.0, 30.0], abs=1e-6)
    assert res.method == "exact_brep"
    tess = cad_for_ai.load("tilted").tessellate(0.01, 2.0)
    mesh = call("measure.bbox", model=tess, oriented=True)
    assert sorted(mesh.data["obb_size_mm"]) == approx([10.0, 20.0, 30.0], abs=1e-6)


def _euler_deg(r: np.ndarray) -> tuple[float, float, float]:
    """Intrinsic XYZ angles (build123d Location's order) of a rotation matrix."""
    y = math.asin(max(-1.0, min(1.0, float(r[0, 2]))))
    x = math.atan2(-float(r[1, 2]), float(r[2, 2]))
    z = math.atan2(-float(r[0, 1]), float(r[0, 0]))
    return math.degrees(x), math.degrees(y), math.degrees(z)


def test_exact_curved_boxes() -> None:
    """A sketch arc of r 10 from 30 to 150 deg: its box reaches y = 10 at 90 deg and x = +-10 cos 30 (exact, not
    sampled); a mesh sphere's box is its vertex box (exact for the polyhedron: poles and equator at +-r)."""
    from cad_for_ai.kernel.sketch import SketchModel

    cad_for_ai.save(
        SketchModel(entities=[{"id": "e0", "type": "arc", "c": [0, 0], "r": 10, "a0_deg": 30, "a1_deg": 150}]), "bow"
    )
    res = call("measure.bbox", model="bow")
    c30 = 10 * math.cos(math.radians(30))
    assert res.data["min_mm"] == approx([-c30, 5.0, 0.0], abs=1e-12) and res.data["max_mm"] == approx([c30, 10.0, 0.0])
    ball = call("measure.bbox", model="fixture:sphere")
    assert ball.data["size_mm"] == approx([20.0, 20.0, 20.0])


@pytest.mark.brep
def test_exact_curved_boxes_brep() -> None:
    """B-rep sphere r 10 and torus R 20 r 5: exact boxes 20^3 and 50 x 50 x 10 within 1e-6 (optimal BRepBndLib)."""
    assert call("measure.bbox", model="fixture:sphere:kernel=brep").data["size_mm"] == approx([20, 20, 20], abs=1e-6)
    torus = call("measure.bbox", model="fixture:torus:kernel=brep", oriented=True)
    assert torus.data["size_mm"] == approx([50, 50, 10], abs=1e-6)
    assert torus.data["obb_size_mm"] == approx([50, 50, 10], abs=1e-6)


def test_assembly_at_pose() -> None:
    """An arm (x 0..40, y -2..2, z 0..4) on a revolute joint about z: at 0 deg the assembly with a 10 mm base cube
    (x, y in [-5, 5], z in [-10, 0]) spans x -5..40; at 90 deg the arm points along +y: y -5..40, x -5..5."""
    import manifold3d

    from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef
    from cad_for_ai.kernel.mesh import MeshModel

    base = MeshModel.from_manifold(
        manifold3d.Manifold.cube((10, 10, 10), True).translate((0.0, 0.0, -5.0)), feature="base", roles_by_normal=True
    )
    arm = MeshModel.from_manifold(
        manifold3d.Manifold.cube((40, 4, 4)).translate((0.0, -2.0, 0.0)), feature="arm", roles_by_normal=True
    )
    parts = {"base": PartRef(base.version_hash(), "base@v1"), "arm": PartRef(arm.version_hash(), "arm@v1")}
    joint = Joint("hinge", "revolute", "base", "arm", (0.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    asm = AsmModel(parts=parts, joints=(joint,)).with_parts({"base": base, "arm": arm})
    home = call("measure.bbox", model=asm)
    assert home.data["min_mm"] == approx([-5, -5, -10]) and home.data["max_mm"] == approx([40, 5, 4])
    turned = call("measure.bbox", model=asm, pose={"hinge": 90})
    assert turned.data["min_mm"] == approx([-5, -5, -10], abs=1e-9)
    assert turned.data["max_mm"] == approx([5, 40, 4], abs=1e-9)


@pytest.mark.brep
def test_brep_obb_invariant_under_rigid_motion() -> None:
    """A B-rep cone r 10 h 20 whose geometry is rotated and moved (BRepBuilderAPI_Transform, a copy: new surfaces)
    three times gets the same oriented box: sizes equal within the declared obb_size_mm band (the axes are picked
    on the tessellation, which turns with the part; the extents are exact), and smaller than its 20 x 20 x 20
    axis-aligned box (about 17.889 x 17.889 x 21.817 = 6981 mm3; OCCT's Bnd_OBB gave 7382 to 8470 depending on
    the pose, so it is not used)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf

    from cad_for_ai.kernel.brep import BrepModel

    base = cad_for_ai.load("fixture:cone:kernel=brep").solid()
    volumes, sizes, bands = [], [], []
    for seed in (1, 2, 3):
        rot = _random_rotation(seed)
        t = gp_Trsf()
        t.SetValues(*[float(v) for row in np.hstack([rot, [[seed * 3.0], [-seed], [2.0]]]) for v in row])
        model = BrepModel.from_shape(BRepBuilderAPI_Transform(base, t, True).Shape(), feature="cone")
        res = call("measure.bbox", model=model, oriented=True)
        sizes.append(sorted(res.data["obb_size_mm"]))
        volumes.append(float(np.prod(res.data["obb_size_mm"])))
        bands.append(res.accuracy["obb_size_mm"])
    for other in sizes[1:]:
        assert np.all(np.abs(np.array(other) - np.array(sizes[0])) <= 2 * max(bands))
    assert max(volumes) < 7000.0 and sizes[0] == approx([17.889, 17.889, 21.817], abs=0.01)
