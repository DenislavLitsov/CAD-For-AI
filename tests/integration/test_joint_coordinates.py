"""Motion results survive JSON, versioned storage, swept paths and the 3MF assembly metadata."""

import math

import numpy as np
import pytest

pytestmark = [pytest.mark.integration, pytest.mark.mcp]


def test_closure_and_velocity_over_mcp(ws, mcp_workflow):
    async def workflow(tool):
        loop = {"coincident": ["coupler", "rocker"], "points_mm": [[140, 0, 0], [200, 0, 0]], "branch": "open"}
        args = {"asm": "fixture:asm_four_bar", "constraints": [{"joint": "crank", "angle_deg": 90}, loop]}
        solution = await tool("asm.solve", **args)
        precise = ws.result(solution["id"])["data"]
        assert precise["dof"] == 0 and precise["residual_mm"] < 1e-6
        placed = await tool("asm.pose", asm=args["asm"], pose=precise["pose"], save_as="closed")
        mechanism = ws.load(placed["models"]["out"])
        assert mechanism.joint_values()["rocker"] == pytest.approx(109.349407845944)
        velocity = await tool(
            "asm.velocity", asm=args["asm"], joint="rocker", part="rocker", point_mm=[170, 0, 0], rate="10 rpm"
        )
        assert ws.result(velocity["id"])["data"]["speed_mm_s"] == pytest.approx(50 * math.pi / 3)
        motion = await tool("asm.cam_follower", cam="fixture:asm_eccentric_cam", follower="roller", roller_r_mm=3)
        report = ws.result(motion["id"])["data"]
        assert report["lift_max_mm"] == pytest.approx(10, abs=1e-6) and len(report["lift"]["rows"]) == 360

    mcp_workflow(workflow)


def test_combined_sweep_and_3mf_roundtrip(ws, mcp_workflow):
    async def workflow(tool):
        rig = await tool(
            "asm.add_joint",
            asm="fixture:asm_free_lid",
            name="bearing",
            parent="base",
            child="lid",
            kind="cylindrical",
            origin_mm=[0, 0, 10],
            save_as="rig",
        )
        assert rig["data"]["dof"] == 2
        ref = rig["models"]["out"]
        path = [{"bearing.z": 5, "bearing.rz": 15}, {"bearing.z": 8, "bearing.rz": 35}]
        sweep = await tool("asm.sweep", asm=ref, path=path, step_deg=5, step_mm=1, refine=False)
        details = ws.result(sweep["id"])["data"]
        assert details["max_step_deg"] <= 5 and details["max_step_mm"] <= 1 and details["max_overlap_mm3"] == 0
        placed = await tool("asm.pose", asm=ref, pose=path[-1], save_as="rig")
        assert placed["models"]["out"] == "rig@v2"
        before = ws.load(ref)
        posed = ws.load("rig@v2")
        assert np.allclose(before.pose(path[0])["lid"], posed.pose(path[0])["lid"])
        # 3MF carries joint information in the optional embedded CAD_For_AI record.
        await tool("io.write", model="rig@v2", path="rig.3mf")
        loaded = await tool("io.read", path="rig.3mf", save_as="reloaded")
        replay = ws.load(loaded["models"]["out"])
        assert replay.kind == "asm"
        assert replay.joint_values() == pytest.approx(path[-1])
        assert np.allclose(replay.pose(path[0])["lid"], posed.pose(path[0])["lid"])
        await tool("io.write", model="rig@v2", path="static.3mf", sidecar=False)
        plain = await tool("io.read", path="static.3mf", save_as="static_copy")
        geometry = ws.load(plain["models"]["out"])
        assert not geometry.joints
        assert np.allclose(geometry.bbox(), posed.bbox(), atol=1e-6)

    mcp_workflow(workflow)
