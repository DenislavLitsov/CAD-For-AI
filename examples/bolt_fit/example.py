"""Screen a bolt preload and ISO size limits for a bearing housing and matching pilot."""

import json
from pathlib import Path

from cad_for_ai import call, session


def main():
    session(Path.cwd())
    # Example inputs for comparing alternatives. Set torque, nut factor and loads from your application.
    bolt = call(
        "calc.bolt", size="M6", grade="8.8", torque_nmm=10000, k_factor=0.2, k_factor_range=[0.12, 0.25]
    ).unwrap()
    bearing = call("std.bearing", designation="608", kernel="mesh").unwrap()
    diameter = bearing.data["outer_d_mm"]
    fit = call("fit.iso286", nominal_mm=diameter, hole="H7", shaft="g6").unwrap()
    return {
        "ok": True,
        "recipe": "bolt_fit",
        "files": [],
        "data": {
            "bolt": bolt.data,
            "bolt_verdict": bolt.verdict,
            "bearing_od_mm": diameter,
            "fit": {
                k: fit.data[k]
                for k in (
                    "kind",
                    "hole_min_mm",
                    "hole_max_mm",
                    "shaft_min_mm",
                    "shaft_max_mm",
                    "clearance_min_mm",
                    "clearance_max_mm",
                )
            },
        },
    }


if __name__ == "__main__":
    print(json.dumps(main(), sort_keys=True, allow_nan=False))
