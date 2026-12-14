"""Verify the planned assembly examples against their actual joint trees and cam geometry."""

import math

import numpy as np
import pytest

from cad_for_ai.core.op import acceptance
from cad_for_ai.ops.asm import planned  # noqa: F401 - register interfaces and fixtures
from cad_for_ai.testing import fixture_model


def test_solved_rocker_closes_the_four_bar() -> None:
    (case,) = acceptance("asm.solve")
    asm, _ = fixture_model(case.params["asm"].removeprefix("fixture:"))
    drive, closure = case.params["constraints"]
    # At the claimed angle the rocker tip must be exactly one coupler length from the driven crank tip.
    rocker = asm.joints[2]
    assert rocker.name == case.expect["angles[2].joint"][0]
    pose = asm.pose({drive["joint"]: drive["angle_deg"], rocker.name: case.expect["angles[2].angle_deg"][0]})
    coupler_tip, rocker_tip = map(np.array, closure["points_mm"])
    home = asm.pose({})
    crank_tip = pose["crank"] @ np.linalg.solve(home["crank"], [*asm.joints[1].origin_mm, 1])
    solved_tip = pose["rocker"] @ np.linalg.solve(home["rocker"], [*rocker_tip, 1])
    assert solved_tip[1] > 0
    assert np.linalg.norm(solved_tip - crank_tip) == pytest.approx(
        np.linalg.norm(coupler_tip - asm.joints[1].origin_mm)
    )


def test_velocity_matches_displacement_per_second_at_home() -> None:
    (case,) = acceptance("asm.velocity")
    asm, _ = fixture_model(case.params["asm"].removeprefix("fixture:"))
    part = case.params["part"]
    local = np.linalg.solve(asm.pose({})[part], [*case.params["point_mm"], 1])
    dt = 1e-5
    angle = float(case.params["rate"].split()[0]) * dt
    before, after = (asm.pose({case.params["joint"]: q})[part] @ local for q in (-angle, angle))
    velocity = (after - before) / (2 * dt)
    assert np.linalg.norm(velocity) == pytest.approx(case.expect["speed_mm_s"][0])
    assert velocity[1] == pytest.approx(case.expect["velocity_mm_s[1]"][0])


def test_eccentric_cam_support_at_the_claimed_peak() -> None:
    (case,) = acceptance("asm.cam_follower")
    cam, _ = fixture_model(case.params["cam"].removeprefix("fixture:"))
    vertices = cam.arrays()[0]
    theta = math.radians(case.expect["lift[180].angle_deg"][0])
    lift = (vertices @ [math.cos(theta), -math.sin(theta), 0]).max() - vertices[:, 0].max()
    assert lift == pytest.approx(case.expect["lift[180].lift_mm"][0])
    assert lift == pytest.approx(case.expect["lift_max_mm"][0])


def test_ball_joint_case_uses_a_free_child() -> None:
    (case,) = acceptance("asm.add_joint")
    asm, _ = fixture_model(case.params["asm"].removeprefix("fixture:"))
    assert set(asm.parts) == {case.params["parent"], case.params["child"]}
    assert not asm.joints
    assert case.params["kind"] == "ball" and case.expect["dof"] == (3, 0)
