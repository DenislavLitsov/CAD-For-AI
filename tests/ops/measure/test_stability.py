"""measure.stability acceptance (ARCHITECTURE.md 8.9): a 20 x 20 x 30 box stands with tip angle 33.690; an
overhanging arm whose centre of mass projects outside the foot falls, and the same part with a short arm stands
(negative control); other up directions, B-reps and per-part materials of assemblies."""

from __future__ import annotations

import math

import manifold3d
import numpy as np
import pytest

from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.ops.measure import stability as _stability  # noqa: F401 - registers measure.stability
from cad_for_ai.testing import approx, call, envelope, profile


def test_box_on_its_base() -> None:
    """Box 20 x 20 x 30 on its 20 x 20 base: centre of mass 15 above the middle, 10 from every edge: stable,
    tip_angle_deg = atan(10 / 15) = 33.690, support area 400, the tip edge's midpoint 10 from the axis."""
    res = call("measure.stability", model="fixture:box:x_mm=20,y_mm=20,z_mm=30")
    assert res.data["stable"] is True
    assert res.data["tip_angle_deg"] == approx(math.degrees(math.atan(10 / 15)))
    assert round(res.data["tip_angle_deg"], 3) == 33.690
    assert res.data["support_area_mm2"] == approx(400.0) and res.data["com_height_mm"] == approx(15.0)
    assert res.data["com_mm"] == approx([0.0, 0.0, 15.0], abs=1e-12)
    edge = res.data["tip_edge_mm"]
    assert edge[2] == approx(0.0, abs=1e-12) and abs(edge[0]) + abs(edge[1]) == approx(10.0)


def _arm(length: float) -> MeshModel:
    """A 10 x 10 x 4 foot, a 4 x 4 post 40 high on it and a 4 x 4 arm of `length` along +x at the top."""
    foot = manifold3d.Manifold.cube((10, 10, 4)).translate((-5.0, -5.0, 0.0))
    post = manifold3d.Manifold.cube((4, 4, 40)).translate((-2.0, -2.0, 4.0))
    arm = manifold3d.Manifold.cube((length, 4, 4)).translate((-2.0, -2.0, 40.0))
    return MeshModel.from_manifold(foot + post + arm, feature="stand", roles_by_normal=True)


def _com_x(length: float) -> float:
    """x of the centre of mass by volume weights: foot 400 at 0, post 640 at 0, arm 16 L at L / 2 - 2, minus the
    post-arm overlap 64 (4 x 4 x 4) at 0."""
    v_arm = 16 * length
    return (v_arm * (length / 2 - 2)) / (400 + 640 + v_arm - 64)


def test_overhanging_arm_falls() -> None:
    """Arm 120 mm: com x = 16 L (L/2 - 2) / (976 + 16 L) = 16.49 > 5 (the foot's edge): not stable, tip angle
    negative = -atan((com x - 5) / com z). Arm 20 mm (com x 1.65 < 5): stable. Both from exact polyhedral COMs."""
    falls = call("measure.stability", model=_arm(120.0))
    cx = _com_x(120.0)
    assert falls.data["stable"] is False and falls.data["com_mm"][0] == approx(cx)
    z = falls.data["com_height_mm"]
    assert falls.data["tip_angle_deg"] == approx(-math.degrees(math.atan2(cx - 5.0, z)))
    assert falls.data["tip_edge_mm"] == approx([5.0, 0.0, 0.0], abs=1e-9)
    stands = call("measure.stability", model=_arm(20.0))
    assert stands.data["stable"] is True and stands.data["com_mm"][0] == approx(_com_x(20.0))
    assert stands.data["tip_angle_deg"] == approx(
        math.degrees(math.atan2(5.0 - _com_x(20.0), stands.data["com_height_mm"]))
    )
    env = envelope("measure.stability", model=_arm(120.0))
    assert env["summary"].startswith("NOT stable")


def test_up_direction_and_brep() -> None:
    """up = +x: the 20 x 20 x 30 box rests on its x = -10 face (20 x 30): com height 10, 10 to the nearest edge:
    45 deg. The B-rep box gives the same 33.690 on its base (the flat foot's tessellation is exact)."""
    res = call("measure.stability", model="fixture:box:x_mm=20,y_mm=20,z_mm=30", up="+x")
    assert res.data["tip_angle_deg"] == approx(45.0) and res.data["support_area_mm2"] == approx(600.0)


@pytest.mark.brep
def test_up_direction_brep() -> None:
    """The B-rep 20 x 20 x 30 box: 33.690 on its base."""
    res = call("measure.stability", model="fixture:box:x_mm=20,y_mm=20,z_mm=30,kernel=brep")
    assert res.data["tip_angle_deg"] == approx(math.degrees(math.atan(10 / 15)), abs=1e-9)
    assert res.method == "exact_brep"


def test_assembly_materials_shift_the_com() -> None:
    """A 10 x 10 x 4 foot (part a, 1 g/cm3) and a 10 x 10 x 10 cube on it shifted +4 in x (part b, 3 g/cm3): com x =
    3 x 1000 x 4 / (400 + 3000) = 3.529 (its densities matter), height (400 x 2 + 3000 x 9) / 3400; support = the
    foot (x -5..5): margin 5 - 3.529 to the +x edge."""
    from cad_for_ai.kernel.asm import AsmModel, PartRef

    foot = MeshModel.from_manifold(
        manifold3d.Manifold.cube((10, 10, 4)).translate((-5.0, -5.0, 0.0)), feature="foot", roles_by_normal=True
    )
    top = MeshModel.from_manifold(
        manifold3d.Manifold.cube((10, 10, 10)).translate((-1.0, -5.0, 4.0)), feature="top", roles_by_normal=True
    )
    with (
        profile("material", "test_light", {"density_g_cm3": 1.0}) as d1,
        profile("material", "test_heavy", {"density_g_cm3": 3.0}) as d3,
    ):
        parts = {
            "a": PartRef(hash=foot.version_hash(), source="foot@v1", material=d1),
            "b": PartRef(hash=top.version_hash(), source="top@v1", material=d3),
        }
        asm = AsmModel(parts=parts, placements={"a": np.eye(4), "b": np.eye(4)}).with_parts({"a": foot, "b": top})
        res = call("measure.stability", model=asm)
    cx = 3 * 1000 * 4 / 3400
    cz = (400 * 2 + 3000 * 9) / 3400
    assert res.data["com_mm"] == approx([cx, 0.0, cz], abs=1e-9)
    assert res.data["tip_angle_deg"] == approx(math.degrees(math.atan2(5 - cx, cz)))


@pytest.mark.brep
@pytest.mark.parametrize("kernel", ["mesh", "brep"])
def test_curved_contacts_are_points_and_lines(kernel: str) -> None:
    """A sphere r 10 touches the floor at one point and the cylinder r 5 h 20 lying on its side (up = +x) along one
    line, each with its centre of mass right above: not stable, tip angle 0, support area 0, on both kernels (a
    point or line contact is neutral at best). On the B-rep a tessellation vertex within 0.01 mm of the floor is
    no contact of the exact surface: the band alone gave a patch 2 sqrt(2 r 0.01) = 0.63 mm wide, read as stable
    at atan(0.32 / 5) = 3.0 deg."""
    ball = call("measure.stability", model=f"fixture:sphere:kernel={kernel}")
    assert ball.data["stable"] is False and ball.data["tip_angle_deg"] == 0.0
    assert ball.data["support_area_mm2"] == 0.0 and ball.data["com_height_mm"] == approx(10.0)
    side = call("measure.stability", model=f"fixture:cylinder:kernel={kernel}", up="+x")
    assert side.data["stable"] is False and side.data["tip_angle_deg"] == 0.0
    assert side.data["support_area_mm2"] == 0.0 and side.data["com_height_mm"] == approx(5.0)


@pytest.mark.brep
def test_brep_contacts_are_exact() -> None:
    """B-rep cylinder r 5 h 20 standing: the support is its bottom disc (area 25 pi = 78.540), tip angle
    atan(5 / 10) = 26.565 within the declared abs_deg (the disc's outline is sampled at 1e-5 mm). Lying on its
    side with the seam 1 deg off the bottom: the seam is a line 5 (1 - cos 1 deg) = 0.00076 mm above the floor,
    inside the 0.01 mm band but no contact: still a line contact, angle 0. A cone r 10 h 20 lying on a generator
    (tilted by 90 + atan(10 / 20) deg): the line from apex to base rim carries the centre of mass (on the axis, a
    quarter of the height from the base): neutral, angle 0. A box tilted by 0.01 deg stays on its 20 x 20 foot
    (0.0035 mm of tilt across it, within the band): stable, area 400 cos(0.01 deg)."""
    from build123d import Box, Cone, Cylinder, Rot

    from cad_for_ai.kernel.brep import BrepModel

    up = call("measure.stability", model="fixture:cylinder:kernel=brep")
    assert up.data["stable"] is True
    assert abs(up.data["tip_angle_deg"] - math.degrees(math.atan(0.5))) <= up.accuracy["abs_deg"]
    assert abs(up.data["support_area_mm2"] - 25 * math.pi) <= up.accuracy["abs_mm2"]
    assert up.data["support_area_mm2"] == approx(25 * math.pi, rel=1e-5)
    seam = BrepModel.from_shape(Rot(1, 0, 0) * Rot(0, 90, 0) * Cylinder(5, 20), feature="roll")
    res = call("measure.stability", model=seam)
    assert res.data["stable"] is False and res.data["tip_angle_deg"] == 0.0 and res.data["support_area_mm2"] == 0.0
    cone = BrepModel.from_shape(Rot(0, 90 + math.degrees(math.atan(0.5)), 0) * Cone(10, 0, 20), feature="cone")
    res = call("measure.stability", model=cone)
    assert res.data["stable"] is False and res.data["tip_angle_deg"] == 0.0
    tilted = BrepModel.from_shape(Rot(0.01, 0, 0) * Box(20, 20, 30), feature="box")
    res = call("measure.stability", model=tilted)
    assert res.data["stable"] is True
    assert res.data["support_area_mm2"] == approx(400 * math.cos(math.radians(0.01)), rel=1e-6)
