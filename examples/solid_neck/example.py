"""Check the filled fraction of a load path and compare printed stiffness estimates."""

import argparse
import json
from pathlib import Path

from cad_for_ai import call, session


def printed_stiffness(fill):
    # A companion cylindrical coupon isolates the two-wall cross section from end effects.
    coupon = "fixture:cylinder:r_mm=2.8,h_mm=10,segments=64"
    toolpath = f"fixture:gcode_neck:r_mm=2.8,walls=2,fill={fill}"
    analysis = call(
        "fe.voxel_static",
        model=coupon,
        mode="printed",
        toolpath=toolpath,
        material="material:pla",
        voxel_mm=0.4,
        fixtures=["cylinder.bottom"],
        loads=[{"at": "cylinder.top", "force_n": [0, 0, 10]}],
    ).unwrap()
    assert analysis.data["converged"]
    return analysis.data["stiffness_n_per_mm"]


def live_fill(part):
    # Fix the region for both runs. Only the six straight millimeters of the neck count.
    mask = call("model.transform", model="fixture:cylinder:r_mm=2.8,h_mm=6,segments=64", translate_mm=[0, 0, 4])
    mask.unwrap()
    values = {}
    for mode in ("none", "intents"):
        sliced = call(
            "slice.run",
            model=part,
            slicer="orca",
            zones=mode,
            compare_to="none",
            overrides={"minimum_sparse_infill_area": "0", "infill_anchor": "0", "infill_anchor_max": "0"},
        )
        sliced.unwrap()
        coverage = call("gcode.coverage", toolpath=sliced.models["toolpath"], model=part, zones=[mask.models["out"]])
        data = coverage.unwrap().data
        values[mode] = {
            "fill_min_ratio": data["fill_min_ratio"],
            "layers": data["zones"]["rows"][0][-1],
            "verdict": coverage.verdict,
            "slicer_version": sliced.data["slicer_version"],
        }
    return values


def main():
    session(Path.cwd())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slice", action="store_true", help="compare actual slices with OrcaSlicer")
    args = parser.parse_args()
    report = call("check.fdm", model="fixture:neck").unwrap()
    part = call(
        "model.intent",
        model="fixture:neck",
        kind="solid_zone",
        id="neck_solid",
        targets=["neck.wall"],
        params={"direction": [0, 0, 1]},
    )
    part.unwrap()
    zones = call("print.zones", model=part.models["out"], source="intents").unwrap()
    hollow, solid = printed_stiffness("none"), printed_stiffness("solid")
    assert solid > hollow > 0
    return {
        "predicted_fill_min_ratio": report.data["predicted_fill_min_ratio"],
        "zone_count": len(zones.data["zones"]["rows"]),
        "coupon_hollow_n_per_mm": hollow,
        "coupon_solid_n_per_mm": solid,
        "slices": live_fill(part.models["out"]) if args.slice else None,
    }


if __name__ == "__main__":
    result = {"ok": True, "recipe": "solid_neck", "data": main(), "files": []}
    print(json.dumps(result, sort_keys=True, allow_nan=False))
