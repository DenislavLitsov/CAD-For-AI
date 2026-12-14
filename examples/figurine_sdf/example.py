"""Sculpt a two-part owl and pose its head on a vertical revolute joint."""

import json
from pathlib import Path

from cad_for_ai import call, session


def sculpt(parts, name):
    shape = call("sdf.sculpt", parts=parts, voxel_mm=0.5, save_as=name)
    assert shape.unwrap().data["bodies"] == 1
    return shape.models["out"]


def main():
    session(Path.cwd())
    body = sculpt(
        [
            {"id": "belly", "shape": "sphere", "center_mm": [0, 0, 9], "r_mm": 9},
            {"id": "left", "shape": "sphere", "center_mm": [0, 6, 9], "r_mm": 4, "blend_mm": 1},
            {"id": "right", "shape": "sphere", "center_mm": [0, -6, 9], "r_mm": 4, "blend_mm": 1},
        ],
        "owl_body",
    )
    head = sculpt(
        [
            {"id": "head", "shape": "sphere", "center_mm": [0, 0, 25], "r_mm": 6},
            {"id": "beak", "shape": "sphere", "center_mm": [5, 0, 24], "r_mm": 2, "blend_mm": 1},
            {"id": "eye_l", "shape": "sphere", "center_mm": [4, 3, 27], "r_mm": 1.5, "op": "cut"},
            {"id": "eye_r", "shape": "sphere", "center_mm": [4, -3, 27], "r_mm": 1.5, "op": "cut"},
        ],
        "owl_head",
    )
    assembly = call(
        "asm.create",
        parts={"body": body, "head": head},
        joints=[
            {
                "name": "neck",
                "kind": "revolute",
                "parent": "body",
                "child": "head",
                "origin_mm": [0, 0, 18.5],
                "axis": "+z",
                "range_deg": [-60, 60],
            }
        ],
    )
    assembly.unwrap()
    pose = call("asm.pose", asm=assembly.models["out"], pose={"neck": "40deg"})
    pose.unwrap()
    joint = call("asm.interference", asm=pose.models["out"]).unwrap()
    assert joint.data["min_gap_mm"] > 0
    posed = call("asm.pose", asm=assembly.models["out"], pose={"neck": "40deg"}, merge=True)
    posed.unwrap()
    call("io.write", model=posed.models["out"], path="owl.glb").unwrap()
    return {
        "file": "owl.glb",
        "assembly": assembly.models["out"],
        "pose": pose.models["out"],
        "dof": assembly.data["dof"],
        "min_gap_mm": joint.data["min_gap_mm"],
        "transforms": pose.data["transforms"],
    }


if __name__ == "__main__":
    result = {"ok": True, "recipe": "figurine_sdf", "data": main(), "files": ["owl.glb"]}
    print(json.dumps(result, sort_keys=True, allow_nan=False))
