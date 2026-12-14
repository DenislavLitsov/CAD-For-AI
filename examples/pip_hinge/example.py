"""Build the two halves of a print-in-place hinge and inspect its angular motion."""

import json
from pathlib import Path

from cad_for_ai import call, session


def main():
    session(Path.cwd())
    hinge = call(
        "print.pip_hinge", origin_mm=[0, 0, 4], feature="hinge", knuckles=[{"length_mm": 8, "part": p} for p in "aba"]
    )
    joint = hinge.unwrap().data["joint"]
    assembly = call("asm.create", parts={p: hinge.models["add_" + p] for p in ("a", "b")}, joints=[joint])
    assembly.unwrap()
    model = assembly.models["out"]
    sweep = call("asm.sweep", asm=model, joint="hinge", range_deg=[0, 110], min_gap_mm=0.30)
    data = sweep.unwrap().data
    replay = call("asm.interference", asm=model, pose=data["at_pose"]).unwrap()
    assert abs(replay.data["min_gap_mm"] - data["min_gap_mm"]) < 1e-5
    return {
        "assembly": model,
        "radial_gap_mm": hinge.data["radial_gap_mm"],
        "face_gap_mm": hinge.data["face_gap_mm"],
        "verdict": sweep.verdict,
        "min_gap_mm": data["min_gap_mm"],
        "at_pose": data["at_pose"],
        "poses": data["poses"],
        "replay_gap_mm": replay.data["min_gap_mm"],
    }


if __name__ == "__main__":
    result = {"ok": True, "recipe": "pip_hinge", "data": main(), "files": []}
    print(json.dumps(result, sort_keys=True, allow_nan=False))
