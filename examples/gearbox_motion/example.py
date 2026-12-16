"""Mate two gears to a base, couple their rotations, and replay the minimum-gap pose."""

import json
import math
from pathlib import Path

from cad_for_ai import call, session


def main():
    session(Path.cwd())
    z1, z2 = 18, 36
    pair = call("calc.gear_pair", module_mm=1, teeth_1=z1, teeth_2=z2, width_mm=4).unwrap()
    spacing = pair.data["center_distance_mm"]
    base = call("mesh.primitive", shape="box", size_mm=[100, 60, 2], feature="base").unwrap().models["out"]
    parts = {"base": base}
    joints = []
    placements = {}
    for name, joint, teeth, x, phase in [("pinion", "input", z1, 0, 0), ("wheel", "output", z2, spacing, math.pi / z2)]:
        # Tessellate an exact-width gear at a fixed tolerance for the motion preview.
        gear = (
            call("std.gear", kernel="brep", teeth=teeth, width_mm=4, bore_mm=5, backlash_mm=0.15, feature=name)
            .unwrap()
            .models["out"]
        )
        parts[name] = call("model.convert", model=gear, to="mesh", tol_mm=0.02, angle_deg=10).unwrap().models["out"]
        c, s = math.cos(phase), math.sin(phase)
        placements[name] = [[c, -s, 0, x], [s, c, 0, 0], [0, 0, 1, 7], [0, 0, 0, 1]]
        joints.append(
            {
                "name": joint,
                "kind": "revolute",
                "parent": "base",
                "child": name,
                "axis": "+z",
                "origin_mm": [x, 0, 0],
                "range_deg": [-180, 180],
            }
        )
    coupling = {"driver": "input", "driven": "output", "ratio": pair.data["coupling_ratio"]}
    rig = (
        call("asm.create", parts=parts, joints=joints, placements=placements, couplings=[coupling])
        .unwrap()
        .models["out"]
    )
    for name in ("pinion", "wheel"):
        rig = (
            call("asm.mate", asm=rig, a="base/base.top", b=f"{name}/{name}.bottom", kind="distance", value_mm=1)
            .unwrap()
            .models["out"]
        )
    pairs = [["pinion", "wheel"]]
    # One tooth pitch repeats this pair's geometry. Sample every 0.5 degrees for a quick screen.
    run = call(
        "asm.sweep",
        asm=rig,
        joint="input",
        range_deg=[0, 360 / z1],
        step_deg=0.5,
        pairs=pairs,
        min_gap_mm=0.05,
        refine=False,
    ).unwrap()
    pose = run.data["at_pose"]
    replay = call("asm.interference", asm=rig, pose=pose, pairs=pairs).unwrap()
    end = call("asm.pose", asm=rig, pose={"input": 360 / z1}).unwrap()
    rotations = {part: angles[2] for part, _, angles in end.data["transforms"]["rows"]}
    data = {
        "spacing_mm": spacing,
        "ratio": coupling["ratio"],
        "end_deg": rotations,
        "verdict": run.verdict,
        "min_gap_mm": run.data["min_gap_mm"],
        "min_gap_lower_mm": run.data["min_gap_lower_mm"],
        "unresolved_intervals": run.data["unresolved_intervals"],
        "max_step_deg": run.data["max_step_deg"],
        "max_overlap_mm3": run.data["max_overlap_mm3"],
        "poses": run.data["poses"],
        "uncertainty_mm": run.accuracy["abs_mm"],
        "at_pose": pose,
        "replayed_gap_mm": replay.data["min_gap_mm"],
    }
    return {"ok": True, "recipe": "gearbox_motion", "data": data, "files": []}


if __name__ == "__main__":
    print(json.dumps(main(), sort_keys=True, allow_nan=False))
