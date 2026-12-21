"""Cross-check generated mechanisms through their saved solids and independent geometry queries."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai import call
from cad_for_ai.core.execute import in_process

pytestmark = [pytest.mark.integration, pytest.mark.brep]


@pytest.fixture(autouse=True)
def local_ops():
    with in_process():
        yield


def _reopen(model, name):
    call("io.write", model=model, path=name + ".step", sidecar=False).unwrap()
    return call("io.read", path=name + ".step", save_as=name, as_kind="brep").unwrap().models["out"]


@pytest.mark.parametrize("size,wall,clearance", [([50, 30, 20], 2, 0.2), ([36, 19, 10], 1.6, 0.3)])
def test_slide_withdrawal_and_pinned_replay(ws, size, wall, clearance):
    made = call(
        "gen.enclosure", inner_mm=size, wall_mm=wall, lid="slide", corner_r_mm=1, clearance_mm=clearance, save_as="case"
    )
    ref = made.models["out"]
    assert ref == "case@v1"
    rig = ws.load(ref)
    travel = made.unwrap().data["lid_travel_mm"]
    assert travel == pytest.approx(size[0] + wall)
    assert rig.joint_values() == {"lid_slide": 0}
    assert math.isclose(rig.joints[0].range[1], travel)
    for position in (0, travel / 2, travel):
        pose = {"lid_slide": position}
        placed = rig.pose(pose)
        assert np.allclose(placed["base"], np.eye(4))
        assert np.allclose(placed["lid"][:3, 3] - rig.placements["lid"][:3, 3], [position, 0, 0])
        report = call("asm.interference", asm=ref, pose=pose).unwrap().data
        assert report["max_overlap_mm3"] == 0 and report["min_gap_mm"] >= clearance - 1e-6
    assert placed["lid"][0, 3] == pytest.approx(size[0] + 2 * wall + clearance)
    run = call("asm.sweep", asm=ref, joint="lid_slide", min_gap_mm=clearance / 2, refine=False).unwrap()
    assert run.verdict in {"pass", "warn"}
    assert run.data["min_gap_mm"] == pytest.approx(clearance, abs=1e-6)
    assert run.data["min_gap_lower_mm"] >= clearance / 2 - 1e-6
    assert run.data["max_overlap_mm3"] == 0 and run.data["unresolved_intervals"] == 0
    assert run.data["first_contact_mm"] is None
    opened = call("asm.pose", asm=ref, pose={"lid_slide": travel}, save_as="pulled")
    assert opened.ok and opened.model().joint_values() == {"lid_slide": travel}
    assert ws.load(ref).joint_values() == {"lid_slide": 0}
    # A user-supplied lookalike is not itself a nested generator step.
    call("mesh.primitive", shape="box", size_mm=[10, 8, 2], save_as="user_tmp_case").unwrap()
    names = ws.names()
    assert "intermediate" not in names["user_tmp_case"][-1]
    generated = [v for k, v in names.items() if k.startswith("enclosure1_tmp_")]
    assert len(generated) >= 5 and all(v[-1]["intermediate"] for v in generated)


@pytest.mark.parametrize("fastener", ["M3", "M4", "M6"])
def test_screw_pattern_aligns_with_both_reopened_parts(ws, fastener):
    made = call("gen.enclosure", inner_mm=[60, 44, 20], lid="screw", fastener=fastener, save_as="case")
    data = made.unwrap().data
    rig = ws.load(made.models["out"])
    assert data["lid_travel_mm"] is None and not rig.joints
    tap = call("std.hole_spec", size=fastener, kind="tap").unwrap().data["tap_drill_mm"]
    drill = call("std.hole_spec", size=fastener, kind="clearance", fit="medium").unwrap().data["diameter_mm"]
    pattern = data["fastener_pattern"]["rows"]
    assert len(pattern) == 4 and all(row[1:] == [tap, drill] for row in pattern)
    screw = call("std.screw", size=fastener, length_mm=12, kernel="mesh").unwrap()
    assert tap < screw.data["d_mm"] < drill
    for role, diameter in [("base", tap), ("lid", drill)]:
        part = _reopen(made.models[role], "new_" + role)
        table = call("measure.features", model=part, kinds=["holes"]).unwrap().data["holes"]["rows"]
        assert len(table) == 4
        centers = []
        for ref, d, depth, through, *_ in table:
            assert d == pytest.approx(diameter)
            assert through is (role == "lid")
            assert depth == pytest.approx(2 if through else data["tap_depth_mm"])
            face = part.face_props(part.names.ids(ref)[0])
            center = rig.placements[role] @ np.array([*face.axis_point_mm, 1])
            centers.append(center[:2])
        for location, _, _ in pattern:
            assert location[2] == pytest.approx(22)
            assert sum(np.allclose(xy, location[:2], atol=1e-6) for xy in centers) == 1


def test_lift_unscrewed_lid_and_measure_the_actual_gap(ws):
    params = {"inner_mm": [50, 30, 20], "lid": "screw", "fastener": "M3", "gap_variation_mm": 0.1}
    case = call("gen.enclosure", **params, lift_mm=10, save_as="unscrewed").unwrap()
    data = case.data
    assert data["lid_joint"] == "lid_lift" and data["lid_travel_mm"] == 10
    assert data["withdrawal_margin_mm"] == pytest.approx(6)
    rig = ws.load("unscrewed@v1")
    assert rig.kind == "asm" and rig.joint_values() == {"lid_lift": 0}
    assert case.verdict == "pass"
    for z in (0, 3, 5, 10):
        placement = rig.pose({"lid_lift": z})
        assert placement["lid"][:3, 3] == pytest.approx([0, 34, 24 + z])
        report = call("asm.interference", asm="unscrewed@v1", pose={"lid_lift": z}).unwrap().data
        assert report["max_overlap_mm3"] == pytest.approx(0, abs=1e-8)
        if z > 4:
            # The lip is above the cavity at withdrawal. Its closest edge
            # is 0.2 mm inside the rim and z - 4 mm above the rim plane.
            assert report["min_gap_mm"] == pytest.approx(math.hypot(z - 4, 0.2), abs=1e-6)
    short = call("gen.enclosure", **params, lift_mm=3).unwrap()
    assert short.verdict == "fail" and short.data["withdrawal_margin_mm"] == -1


@pytest.mark.parametrize("series", ["fine", "coarse"])
def test_bracket_series_survives_step_export(ws, series):
    made = call("gen.bracket", kind="corner", holes="M4", width_mm=28, seat_d_mm=8, hole_fit=series).unwrap()
    drill = call("std.hole_spec", size="M4", kind="clearance", fit=series).unwrap().data["diameter_mm"]
    imported = _reopen(made.models["out"], "assembly_mount")
    holes = call("measure.features", model=imported, kinds=["holes"]).unwrap().data["holes"]["rows"]
    assert len(holes) == 4 and all(row[1] == pytest.approx(drill) and row[3] for row in holes)
    assert made.data["edge_margin_mm"] == pytest.approx(1.5)


@pytest.mark.parametrize("shape", ["L", "T", "corner"])
def test_reopened_bracket_bores_intersect_planned_hole_centres(ws, shape):
    generated = call("gen.bracket", kind=shape, holes="M4", save_as="mount")
    data = generated.unwrap().data
    bracket = _reopen(generated.models["out"], "returned")
    holes = call("measure.features", model=bracket, kinds=["holes"]).unwrap().data["holes"]["rows"]
    assert len(holes) == len(data["hole_locations"]["rows"]) == data["holes"]
    walls = [bracket.face_props(bracket.names.ids(row[0])[0]) for row in holes]
    for _, center in data["hole_locations"]["rows"]:
        distances = [np.linalg.norm(np.cross(np.subtract(center, wall.axis_point_mm), wall.axis)) for wall in walls]
        assert min(distances) < 1e-6
    assert all(row[1] == pytest.approx(4.5) and row[3] for row in holes)
