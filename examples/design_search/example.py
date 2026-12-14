"""Find a thin wall that passes a 0.8 mm sampled thickness requirement."""

import json
from pathlib import Path

from cad_for_ai import call, session


def main():
    session(Path.cwd())
    pipeline = {
        "cadforai": 1,
        "name": "web",
        "vars": {"wall_mm": 1.0},
        "steps": {
            "coupon": {"op": "mesh.primitive", "with": {"shape": "box", "size_mm": [20, 8, "=vars.wall_mm"]}},
            "wall": {"op": "measure.thickness", "with": {"model": "$coupon", "samples": 500}},
        },
    }
    sweep = call(
        "design.sweep",
        pipeline=pipeline,
        grid={"wall_mm": [0.4, 0.8, 1.2]},
        metrics=["wall.min_mm", "coupon.volume_mm3"],
    ).unwrap()
    search = call(
        "design.search",
        pipeline=pipeline,
        var="wall_mm",
        range=[0.4, 1.2],
        constraint="wall.min_mm >= 0.8mm",
        tol=0.001,
    ).unwrap()
    assert search.data["converged"] and search.data["value"] >= 0.8 - 1e-8
    return {
        "best_mm": search.data["best"],
        "measured_mm": search.data["value"],
        "evaluations": len(search.data["evaluations"]["rows"]),
        "sweep": sweep.data["rows"],
    }


if __name__ == "__main__":
    result = {"ok": True, "recipe": "design_search", "data": main(), "files": []}
    print(json.dumps(result, sort_keys=True, allow_nan=False))
