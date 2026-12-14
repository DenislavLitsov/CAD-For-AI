"""Compare XYZ points on a machined top face against a nominal box in a shared coordinate frame."""

import json
from pathlib import Path

from cad_for_ai import call, session


def main():
    session(Path.cwd())
    part = call("mesh.primitive", shape="box", size_mm=[20, 20, 10], center=True).unwrap().models["out"]
    # The nominal top is at z=5 mm. A centered patch stands 0.30 mm proud, elsewhere 0.05 mm.
    points = [(x, y, 5.30 if abs(x) <= 2 and abs(y) <= 2 else 5.05) for x in range(-8, 9) for y in range(-8, 9)]
    Path("scan.xyz").write_text("".join(f"{x} {y} {z}\n" for x, y, z in points), encoding="ascii")
    scan = call("io.read", path="scan.xyz", units="mm", as_kind="pointcloud").unwrap().models["out"]
    comparison = call("measure.deviation", a=part, b=scan, align="none", signed=True, samples=2000).unwrap()
    report = {key: comparison.data[key] for key in ("mean_mm", "rms_mm", "p95_mm", "b_to_a_max_mm")}
    report["points"] = len(points)
    report["within_0_2_mm"] = report["b_to_a_max_mm"] <= 0.2
    return {
        "ok": True,
        "recipe": "scan_deviation",
        "data": report,
        "files": ["scan.xyz", comparison.files["signed_map"]],
    }


if __name__ == "__main__":
    print(json.dumps(main(), sort_keys=True, allow_nan=False))
