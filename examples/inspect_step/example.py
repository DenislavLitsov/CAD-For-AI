"""Inspect a STEP or STL in the current folder. With no arguments generate a sample plate."""

import argparse
import json
from pathlib import Path

from cad_for_ai import call, session


def main():
    session(Path.cwd())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?", type=Path)
    parser.add_argument("--material", default="material:al6061", help="density profile for the mass estimate")
    parser.add_argument("--units", choices=["mm", "cm", "m", "in"], default="mm", help="unit of an STL")
    args = parser.parse_args()
    files = []
    if args.input is None:
        args.input = Path("plate.stl")
        call("io.write", model="fixture:plate_holes", path=str(args.input), sidecar=False).unwrap()
        files.append(str(args.input))
    options = {"units": args.units} if args.input.suffix.lower() == ".stl" else {}
    imported = call("io.read", path=str(args.input), **options)
    imported.unwrap()
    part = imported.models["out"]
    box = call("measure.bbox", model=part).unwrap()
    solid = call("check.solid", model=part).unwrap()
    report = {"size_mm": box.data["size_mm"], "valid": solid.data["valid"], "model": part}
    if solid.data["valid"]:
        mass = call("measure.mass", model=part, material=args.material).unwrap()
        features = call("measure.features", model=part).unwrap()
        wall = call("measure.thickness", model=part, samples=4000).unwrap()
        report.update(
            material=args.material,
            mass_g=mass.data["mass_g"],
            features=features.data["counts"],
            sampled_wall_min_mm=wall.data["min_mm"],
            wall_method=wall.method,
        )
    else:
        report["findings"] = sorted({f.code for f in solid.findings})
    return {"ok": True, "recipe": "inspect_step", "data": report, "files": files}


if __name__ == "__main__":
    print(json.dumps(main(), sort_keys=True, allow_nan=False))
