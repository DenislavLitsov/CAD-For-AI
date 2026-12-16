"""Reference calculations for the scoped inputs in cases.json. Python standard library only.

Run with python -I -S from a directory containing just the relevant input file.
The request supplies case and inputs. It never includes expected results.
"""

from __future__ import annotations

import json
import math
import struct
import sys
from pathlib import Path


def cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def stl(file: Path, density: float) -> dict:
    """Integrate signed tetrahedra formed by the origin and each oriented triangle."""
    raw = file.read_bytes()
    size = struct.unpack_from("<I", raw, 80)[0]
    if len(raw) != 84 + 50 * size:
        raise ValueError("unexpected binary STL length")
    volume = 0.0
    moment = [0.0] * 3
    for i in range(size):
        fields = struct.unpack_from("<12fH", raw, 84 + i * 50)
        a, b, c = fields[3:6], fields[6:9], fields[9:12]
        dv = math.fsum(x * y for x, y in zip(a, cross(b, c))) / 6
        volume += dv
        for axis in range(3):
            moment[axis] += dv * (a[axis] + b[axis] + c[axis]) / 4
    if volume <= 0:
        raise ValueError("empty or inverted solid")
    return {
        "volume_mm3": volume,
        "mass_g": density * volume / 1000,
        **{axis + "_mm": x / volume for axis, x in zip("xyz", moment)},
    }


def travel(file: Path) -> dict:
    """Read only the absolute millimetre linear moves used by this fixture."""
    point = dict.fromkeys("XYZE", 0.0)
    distance = 0.0
    layers = set()
    retracts = 0
    for raw in file.read_text(encoding="ascii").splitlines():
        words = raw.partition(";")[0].split()
        if not words or words[0] in ("G21", "G90", "M82"):
            continue
        if words[0] not in ("G0", "G1", "G92") or any(token[0] not in "XYZEF" for token in words[1:]):
            raise ValueError("outside the benchmark toolpath grammar")
        target = {**point, **{token[0]: float(token[1:]) for token in words[1:]}}
        if words[0] != "G92":
            segment = math.dist([point[k] for k in "XYZ"], [target[k] for k in "XYZ"])
            if point["E"] == target["E"]:
                distance += segment
            elif target["E"] < point["E"]:
                retracts += 1
            elif segment > 0:
                layers.add(target["Z"])
        point = target
    return {"layers": len(layers), "retractions": retracts, "travel_m": distance / 1000}


def solve(case: str, inputs: dict) -> dict:
    """Calculate the requested observables from dimensions or fixture bytes."""
    p = inputs
    if case == "offset_stl":
        return stl(Path("input.stl"), p["density_g_cm3"])
    if case == "travel":
        return travel(Path("travel.gcode"))
    if case == "ring":
        n = p["segments"]
        # Difference between two regular polygons, each a fan of n triangles.
        area = n * math.sin(math.tau / n) * (p["outer_d_mm"] ** 2 - p["inner_d_mm"] ** 2) / 8
        volume = area * p["height_mm"]
        return {"volume_mm3": volume, "mass_g": volume * p["density_g_cm3"] / 1000}
    if case == "perforated_plate":
        x, y = p["center_mm"]
        cut = math.pi * (p["hole_mm"] / 2) ** 2
        area = p["width_mm"] * p["depth_mm"] - cut
        return {"volume_mm3": area * p["thickness_mm"], "x_mm": -x * cut / area, "y_mm": -y * cut / area}
    if case == "slide":
        # Parallel aligned boxes close monotonically and remain separated throughout this case.
        end = p["stroke_mm"]
        gap = p["axis_spacing_mm"] - (p["fixed_mm"] + p["moving_mm"]) / 2 - end
        if end < 0 or gap <= 0:
            raise ValueError("expected a separated closing stroke")
        return {"gap_mm": gap, "at_mm": end, "overlap_mm3": 0.0}
    if case == "stack":
        value = math.fsum(x for x, _ in p["terms_mm"])
        band = math.hypot(*(t for _, t in p["terms_mm"]))
        return {"nominal_mm": value, "min_mm": value - band, "max_mm": value + band}
    if case == "offset_fit":
        gap = p["hole_mm"] - p["shaft_mm"]
        variation = p["hole_variation_mm"] + p["shaft_variation_mm"]
        lower = (gap - variation) / 2 - p["offset_mm"]
        upper = (gap + variation) / 2 + p["offset_mm"]
        margin = lower - p["required_mm"]
        return {
            "diametral_mm": gap,
            "radial_min_mm": lower,
            "radial_max_mm": upper,
            "margin_mm": margin,
            "meets_gap": margin >= 0,
        }
    if case == "bend":
        angle = math.radians(abs(p["angle_deg"]))
        neutral = p["radius_mm"] + p["thickness_mm"] * p["k_factor"]
        arc = neutral * angle
        return {
            "allowance_mm": arc,
            "deduction_mm": 2 * (p["radius_mm"] + p["thickness_mm"]) * math.tan(angle / 2) - arc,
        }
    if case == "supports":
        length = p["length_mm"]
        combined = p["pressure_mpa"] * length * p["width_mm"] + p["point_n"]
        difference = p["point_n"] * p["from_center_mm"] / length
        return {"left_n": combined / 2 - difference, "right_n": combined / 2 + difference}
    if case == "spring":
        rate = p["shear_mpa"] * p["wire_d_mm"] ** 4 / (8 * p["mean_d_mm"] ** 3 * p["turns"])
        solid = (p["turns"] + 2) * p["wire_d_mm"]
        return {
            "rate_n_per_mm": rate,
            "force_n": rate * p["compression_mm"],
            "remaining_mm": p["free_mm"] - p["compression_mm"] - solid,
        }
    if case == "gears":
        teeth, driven = p["teeth"]
        angle = math.radians(p["pressure_deg"])
        pitch_r = teeth * p["module_mm"] / 2
        # Torque divided by the radius of the base circle gives the normal force.
        force = abs(p["torque_nmm"]) / (pitch_r * math.cos(angle))
        return {
            "spacing_mm": pitch_r + driven * p["module_mm"] / 2,
            "coupling_ratio": -teeth / driven,
            "radial_n": force * math.sin(angle),
            "normal_n": force,
        }
    if case == "blank":
        length = 2 * (p["width_mm"] + p["height_mm"])
        return {"length_mm": length, "pierces": 1, "time_s": length / p["speed_mm_s"] + p["pierce_s"]}
    raise ValueError("unknown comparison case")


if __name__ == "__main__":
    request = json.load(sys.stdin)
    if set(request) != {"case", "inputs"}:
        raise ValueError("expected only case and inputs")
    print(json.dumps(solve(**request), allow_nan=False, separators=(",", ":"), sort_keys=True))
