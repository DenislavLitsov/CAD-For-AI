"""Measure a tube's diameters from saved dimension intents and propagate their tolerances."""

import json
from pathlib import Path

from cad_for_ai import call, session


def main():
    session(Path.cwd())
    model = "fixture:tube:od_mm=20,id_mm=16,h_mm=20"
    for name, tolerance, direction in [("outer", 0.10, 1), ("inner", 0.20, -1)]:
        env = call(
            "model.intent",
            model=model,
            id=name,
            kind="dimension",
            targets=[f"tube.{name}"],
            params={"plus_mm": tolerance, "minus_mm": tolerance, "dir": direction, "measure": "diameter"},
        )
        env.unwrap()
        model = env.models["out"]
    data = {"model": model}
    for method in ("worst", "rss", "mc"):
        diameters = call("fit.stackup", model=model, intents=["outer", "inner"], method=method, seed=0).unwrap().data
        # Diametral difference gives twice the radial wall thickness on a concentric tube.
        data[method] = {k: diameters[k] / 2 for k in ("nominal_mm", "min_mm", "max_mm")}
        data[method]["contributions"] = diameters["contributions"]
    return {"ok": True, "recipe": "stackup", "data": data, "files": []}


if __name__ == "__main__":
    print(json.dumps(main(), sort_keys=True, allow_nan=False))
