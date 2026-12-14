"""Compare a deep pocket with a shallower round-corner version using the same end mill."""

import json
from pathlib import Path

from cad_for_ai import call, session


def main():
    session(Path.cwd())
    data = {}
    for label, depth, radius in [("before", 50, 0), ("after", 30, 2.5)]:
        model = f"fixture:pocket_block:depth_mm={depth},corner_r_mm={radius}"
        review = call("check.cnc", model=model, setups=["-z"], tools=["tool:endmill_4"]).unwrap()
        data[label] = {
            "verdict": review.verdict,
            "depth_mm": depth,
            "specified_radius_mm": radius,
            "findings": sorted({f.code for f in review.findings}),
            **{
                k: review.data[k]
                for k in ("tool_r_mm", "min_inner_radius_mm", "inaccessible_area_mm2", "max_depth_width_ratio")
            },
        }
    return {"ok": True, "recipe": "cnc_pocket", "files": [], "data": data}


if __name__ == "__main__":
    print(json.dumps(main(), sort_keys=True, allow_nan=False))
