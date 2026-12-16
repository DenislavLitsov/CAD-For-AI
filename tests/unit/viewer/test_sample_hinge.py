"""Exercise the sample's actual solids, including the pin, moving knuckle and coupled gears."""

from __future__ import annotations

import math
from pathlib import Path

import manifold3d as m3d
import numpy as np
import pytest
from shapely import Point, Polygon
from shapely.affinity import affine_transform

from cad_for_ai.core.execute import in_process
from cad_for_ai.kernel.asm import AsmModel
from cad_for_ai.ops.std import gear as _gear  # noqa: F401 - register std.gear without a full manifest scan
from cad_for_ai.viewer.samples import _gearbox


@pytest.fixture
def gearbox(tmp_path: Path) -> AsmModel:
    with in_process():
        return _gearbox(tmp_path)


def test_captive_pin_and_three_knuckles(gearbox):
    assert set(gearbox.parts) == {"base", "lid", "hinge_pin", "pinion", "wheel"}
    closed = gearbox.pose({"hinge": 0})
    solids = {}
    for part, matrix in closed.items():
        solid = gearbox.part_model(part).manifold.transform(matrix[:3])
        assert solid.status() == m3d.Error.NoError and solid.volume() > 0, part
        assert len(solid.decompose()) == 1, part
        solids[part] = solid

    joints = {joint.child: joint for joint in gearbox.joints}
    assert (joints["hinge_pin"].kind, joints["hinge_pin"].parent) == ("fixed", "base")
    hinge = joints["lid"]
    assert (hinge.kind, hinge.parent, hinge.range) == ("revolute", "base", (0, 110))
    assert hinge.origin_mm == pytest.approx((-40, 0, 8))
    assert hinge.axis == pytest.approx((0, -1, 0))
    x, _, z = hinge.origin_mm

    # A line between shaft and head radii crosses both heads and all three
    # knuckles, away from their leaves, feet and the pin's end chamfers.
    def axial(part):
        hits = solids[part].ray_cast((x - 2.05, -26, z + 0.17), (x - 2.05, 26, z + 0.17))
        return [hit.position[1] for hit in hits]

    heads = axial("hinge_pin")
    ears = axial("base")
    middle = axial("lid")
    assert ears == pytest.approx([-21, -10, 10, 21])
    assert middle == pytest.approx([-9.6, 9.6])
    assert heads == pytest.approx([-22.8, -21.4, 21.4, 22.8])
    gaps = [ears[0] - heads[1], middle[0] - ears[1], ears[2] - middle[1], heads[2] - ears[3]]
    assert gaps == pytest.approx([0.4] * 4)

    # Check clearance around the entire shaft at each knuckle. Sampling away
    # from the tessellation seams avoids grazing an edge at the probe endpoint.
    for part, y in (("base", -15.5), ("lid", 0.7), ("base", 15.5)):
        center = np.array([x, y, z])
        _, outside = solids[part].ray_cast(center, center + [-0.2, 0, 4])
        assert math.dist(center, outside.position) == pytest.approx(3.5, abs=0.01)
        for angle in 0.07 + np.arange(12) * math.pi / 6:
            end = center + 4 * np.array([math.cos(angle), 0, math.sin(angle)])
            shaft = solids["hinge_pin"].ray_cast(center, end)[0]
            bore = solids[part].ray_cast(center, end)[0]
            assert math.dist(center, shaft.position) == pytest.approx(1.5, abs=0.01)
            assert math.dist(center, bore.position) == pytest.approx(1.8, abs=0.01)
            assert np.dot(shaft.normal, bore.normal) < -0.98


@pytest.mark.parametrize(("part", "x"), [("pinion", -18.0), ("wheel", 9.0)])
def test_gear_runs_on_a_fixed_post_with_a_seat_and_an_open_top(gearbox, part, x):
    closed = gearbox.pose({"hinge": 0})
    base = gearbox.part_model("base").manifold.transform(closed["base"][:3])
    lid = gearbox.part_model("lid").manifold.transform(closed["lid"][:3])
    assert len(base.decompose()) == 1
    joint = next(joint for joint in gearbox.joints if joint.child == part)
    assert joint.origin_mm == pytest.approx((x, 0, 0))

    def levels(body, dx):
        hits = body.ray_cast((x + dx, 0.08, -5), (x + dx, 0.08, 12))
        return [hit.position[2] for hit in hits]

    # Each post grows continuously from the plate. Its tip clears the closed
    # lid by 0.5 mm and the step below the running face leaves 0.25 mm.
    assert levels(base, 0.18) == pytest.approx([-2, 7.5])
    assert levels(base, 3.5) == pytest.approx([-2, 2.75])
    assert levels(base, 4.5) == pytest.approx([-2, 2])
    assert levels(lid, 0.18) == pytest.approx([8, 10])
    for drive in (-180, -47, 0, 90, 180):
        pose = gearbox.pose({"input": drive})
        assert np.allclose(pose["base"], closed["base"])
        gear = gearbox.part_model(part).manifold.transform(pose[part][:3])
        assert levels(gear, 3.5) == pytest.approx([3, 7])
        assert levels(gear, 0.18) == []
        assert base.min_gap(gear, 1) == pytest.approx(0.25, abs=0.005)
        for z in (3.01, 5, 6.99):
            center = np.array([x, 0, z])
            for angle in 0.07 + np.arange(12) * math.pi / 6:
                end = center + 3.5 * np.array([math.cos(angle), math.sin(angle), 0])
                post = base.ray_cast(center, end)[0]
                bore = gear.ray_cast(center, end)[0]
                assert math.dist(center, post.position) == pytest.approx(2.2, abs=0.005)
                assert math.dist(center, bore.position) == pytest.approx(2.5, abs=0.005)
                assert np.dot(post.normal, bore.normal) < -0.98


def test_gearbox_bounds_follow_the_moving_surfaces(gearbox):
    vertices = {part: gearbox.part_model(part).arrays()[0] for part in gearbox.parts}
    for hinge, drive in ((0, 0), (12, -42), (65, 0), (80, 120), (110, 180)):
        values = {"hinge": hinge, "input": drive}
        points = np.vstack(
            [vertices[part] @ frame[:3, :3].T + frame[:3, 3] for part, frame in gearbox.pose(values).items()]
        )
        lo, hi = gearbox.bbox(values)
        assert lo == pytest.approx(points.min(axis=0), abs=1e-8)
        assert hi == pytest.approx(points.max(axis=0), abs=1e-8)


def _outline(gear):
    # The full projection, including the bore, must have exactly two contours.
    # The inner one bounds the empty core common to every rotation.
    full, bore = sorted(map(Polygon, gear.project().to_polygons()), key=lambda p: -p.area)
    assert bore.contains(Point(0, 0)) and bore.boundary.distance(Point(0, 0)) > 2.49
    assert full.contains(bore)
    # Bound simplification error before using the smaller polygon for the motion sweep.
    outline = full.simplify(0.001)
    assert outline.buffer(0.002).covers(full)
    return outline


def _placed(outline, matrix):
    return affine_transform(outline, [*matrix[0, :2], *matrix[1, :2], *matrix[:2, 3]])


def test_clearance_over_full_hinge_and_drive_ranges(gearbox):
    closed = gearbox.pose({"hinge": 0})
    parts = {p: gearbox.part_model(p).manifold for p in gearbox.parts}
    stationary = {p: parts[p].transform(closed[p][:3]) for p in ("base", "hinge_pin")}
    assert stationary["base"].min_gap(stationary["hinge_pin"], 0.5) == pytest.approx(0.3, abs=0.01)

    # Bound every possible drive angle by a box minus the proven open core.
    # A polygonal cut inside the clearance circle gives a conservative envelope.
    obstacles = stationary.copy()
    radii = {}
    outlines = {}
    heights = []
    assert sum(gearbox.part_model(k).tris() for k in ("pinion", "wheel")) < 50000
    for name in ("pinion", "wheel"):
        joint = next(joint for joint in gearbox.joints if joint.child == name)
        assert joint.parent == "base" and joint.axis == pytest.approx([0, 0, 1])
        matrix = closed[name]
        assert matrix[:2, 3] == pytest.approx(joint.origin_mm[:2])
        assert matrix[:3, 2] == pytest.approx([0, 0, 1])
        vertices = gearbox.part_model(name).arrays()[0]
        r = radii[name] = np.linalg.norm(vertices[:, :2], axis=1).max()
        lo, hi = np.asarray(gearbox.part_model(name).bbox())[:, 2] + matrix[2, 3]
        heights.append((lo, hi))
        outlines[name] = _outline(parts[name])
        box = m3d.Manifold.cube((2 * r, 2 * r, hi - lo), center=True)
        core = m3d.Manifold.cylinder(hi - lo + 2, 2.49, quality=64, center=True)
        envelope = (box - core).translate((*matrix[:2, 3], (lo + hi) / 2))
        for part, solid in stationary.items():
            assert solid.min_gap(envelope, 0.25) > 0.20, (part, name)
        obstacles[name] = envelope
    assert max(lo for lo, _ in heights) < min(hi for _, hi in heights)

    # The worst displacement to the nearest sample is at most the maximum
    # pivot radius times half an angular step. Require clearance beyond that bound.
    lid_axis = np.array([-40, 0, -1, 1])
    lid = gearbox.part_model("lid").arrays()[0]
    reach = np.linalg.norm((lid - lid_axis[:3])[:, [0, 2]], axis=1).max()
    step = 0.25
    bound = reach * math.radians(step / 2)
    for angle in np.arange(0, 110 + step, step):
        pose = gearbox.pose({"hinge": float(angle)})
        assert np.allclose(pose["hinge_pin"], closed["hinge_pin"])
        assert np.allclose(pose["lid"] @ lid_axis, [-40, 0, 8, 1])
        radians = math.radians(angle)
        assert np.allclose(pose["lid"][:3, 0], [math.cos(radians), 0, math.sin(radians)])
        moving = parts["lid"].transform(pose["lid"][:3])
        for name, body in obstacles.items():
            assert moving.min_gap(body, 0.25) > bound, (angle, name)

    assert gearbox.joint_values({"input": 90})["output"] == pytest.approx(-45)
    step = 0.5
    bound = (radii["pinion"] + radii["wheel"] / 2) * math.radians(step / 2) + 2 * 0.002
    for angle in np.arange(-180, 180 + step, step):
        pose = gearbox.pose({"input": float(angle)})
        p, w = (_placed(outlines[k], pose[k]) for k in ("pinion", "wheel"))
        assert bound < p.distance(w) < 0.25, angle
