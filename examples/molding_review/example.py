"""Review draft, undercuts and walls on a STEP part with two candidate pull directions."""

import json
from pathlib import Path

from cad_for_ai import call, session


def main():
    session(Path.cwd())
    # A through bore in a 3 mm wall illustrates a feature requiring a different parting direction.
    wall = call("part.primitive", shape="box", size_mm=[25, 3, 20]).unwrap().models["out"]
    tool = call("part.primitive", shape="cylinder", r_mm=3, h_mm=8).unwrap().models["out"]
    tool = call("model.transform", model=tool, rotate_deg=[90, 0, 0]).unwrap().models["out"]
    part = call("part.boolean", a=wall, b=tool, op="cut").unwrap().models["out"]
    call("io.write", model=part, path="wall.step").unwrap()
    step = call("io.read", path="wall.step").unwrap().models["out"]
    data = {}
    for axis in ("+z", "+y"):
        review = call("check.molding", model=step, pull=axis, min_draft_deg=1, molding="molding:generic_abs").unwrap()
        data[axis] = {
            "verdict": review.verdict,
            "findings": sorted({f.code for f in review.findings}),
            **{k: review.data[k] for k in ("undercut_area_mm2", "area_below_draft_mm2", "wall_min_mm", "wall_max_mm")},
        }
    return {"ok": True, "recipe": "molding_review", "data": data, "files": ["wall.step"]}


if __name__ == "__main__":
    print(json.dumps(main(), sort_keys=True, allow_nan=False))
