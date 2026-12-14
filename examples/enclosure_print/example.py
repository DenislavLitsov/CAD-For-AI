"""Build an open electronics housing from a trusted script and check or slice it locally."""

import argparse
import json
from pathlib import Path

from cad_for_ai import call, session

DESIGN = """
import manifold3d as m
from cad_for_ai.script import P, design


@design(params={"wall_mm": P(2.0, "mm", ge=0.8, le=5)})
def build(wall_mm):
    width_mm, depth_mm, height_mm = 34, 22, 12
    outer = m.Manifold.cube((width_mm, depth_mm, height_mm))
    pocket = m.Manifold.cube((width_mm - 2*wall_mm, depth_mm - 2*wall_mm, height_mm))
    return outer - pocket.translate((wall_mm, wall_mm, wall_mm))
"""


def main():
    session(Path.cwd())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slice", action="store_true", help="also run a local OrcaSlicer installation")
    args = parser.parse_args()
    design = call("model.script", source=DESIGN, params={"wall_mm": "2 mm"}, save_as="housing")
    design.unwrap()
    part = design.models["out"]
    info = call("measure.summary", model=part).unwrap().data
    assert info["watertight"] and abs(info["volume_mm3"] - (34 * 22 * 12 - 30 * 18 * 10)) < 1e-6
    check = call("check.fdm", model=part).unwrap()
    call("io.write", model=part, path="housing.stl").unwrap()
    summary = {
        "file": "housing.stl",
        "size_mm": info["size_mm"],
        "volume_mm3": info["volume_mm3"],
        "fdm_verdict": check.verdict,
        "issues": [f.code for f in check.findings],
        "sliced": False,
    }
    if args.slice:
        sliced = call("slice.run", model=part, slicer="orca", compare_to="none")
        data = sliced.unwrap().data
        summary.update(
            sliced=True,
            verdict=sliced.verdict,
            version=data["slicer_version"],
            layers=data["layers"],
            time_s=data["time_s"],
            filament_g=data["filament_g"],
            toolpath=sliced.models["toolpath"],
        )
    return summary


if __name__ == "__main__":
    result = {"ok": True, "recipe": "enclosure_print", "data": main(), "files": ["housing.stl"]}
    print(json.dumps(result, sort_keys=True, allow_nan=False))
