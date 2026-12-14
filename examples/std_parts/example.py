"""Select an M4 fastener stack and size a spur gear bore from a 608 bearing."""

import json
from pathlib import Path

from cad_for_ai import call, session


def main():
    session(Path.cwd())
    size = "M4"
    plate_mm = 8
    screw = call("std.screw", size=size, length_mm=16, kernel="mesh").unwrap()
    nut = call("std.nut", size=size, kernel="mesh").unwrap()
    washer = call("std.washer", size=size, kernel="mesh").unwrap()
    clearance = call("std.hole_spec", size=size, kind="clearance").unwrap()
    bearing = call("std.bearing", designation="608", kernel="mesh").unwrap()
    gear = call("std.gear", teeth=20, bore_mm=bearing.data["d_mm"], width_mm=5).unwrap()
    call("io.write", model=gear.models["out"], path="gear.stl", sidecar=False).unwrap()
    # One washer beneath the nut, no blind hole. This is a length check before tolerancing.
    left = 16 - plate_mm - washer.data["h_mm"] - nut.data["m_mm"]
    report = {
        "clearance_hole_mm": clearance.data["diameter_mm"],
        "drive_s_mm": screw.data["drive_s_mm"],
        "nut_s_mm": nut.data["s_mm"],
        "protrusion_mm": left,
        "spare_pitches": left / screw.data["pitch_mm"],
        "gear_bore_mm": bearing.data["d_mm"],
        "gear_root_mm": gear.data["root_d_mm"],
        "nominal_rim_mm": (gear.data["root_d_mm"] - bearing.data["d_mm"]) / 2,
    }
    return {"ok": True, "recipe": "std_parts", "data": report, "files": ["gear.stl"]}


if __name__ == "__main__":
    print(json.dumps(main(), sort_keys=True, allow_nan=False))
