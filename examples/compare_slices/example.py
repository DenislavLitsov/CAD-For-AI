"""Check an actual saved slicer output against a controlled missing-fill variant."""

import json
from pathlib import Path

from cad_for_ai import call, session


def main():
    session(Path.cwd())
    records = Path(__file__).resolve().parents[2] / "tests" / "data" / "slicers"
    refs = []
    for name in ("orca242_comb.gcode", "orca242_comb_dropout.gcode"):
        result = call("gcode.read", content=(records / name).read_text(encoding="utf-8"))
        result.unwrap()
        refs.append(result.models["out"])
    comparison = call("gcode.compare", a=refs[0], b=refs[1]).unwrap()
    data = comparison.data
    a, b = (call("gcode.stats", toolpath=ref).unwrap().data for ref in refs)
    assert abs(b["travel_m"] - a["travel_m"] - data["travel_delta_m"]) < 1e-6
    assert comparison.verdict == "fail" and data["solid_fill_short_layers"] == 2
    return {
        "verdict": comparison.verdict,
        "time_a_s": data["time_a_s"],
        "time_b_s": data["time_b_s"],
        "seams_moved": data["seams_moved"],
        "solid_fill_short_layers": data["solid_fill_short_layers"],
        "travel_delta_m": data["travel_delta_m"],
        "layers_compared": data["layers_compared"],
    }


if __name__ == "__main__":
    result = {"ok": True, "recipe": "compare_slices", "data": main(), "files": []}
    print(json.dumps(result, sort_keys=True, allow_nan=False))
