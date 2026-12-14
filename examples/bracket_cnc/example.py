"""Create an L bracket, export STEP and an orthographic drawing, then screen tool access."""

import json
from pathlib import Path

from cad_for_ai import call, session


def main():
    session(Path.cwd())
    part = call("gen.bracket", kind="L", thickness_mm=3, leg_a_mm=30, leg_b_mm=40, width_mm=20, holes="M4", fillet_mm=2)
    part.unwrap()
    model = part.models["out"]
    drawing = call("draw.views", model=model, views=["front", "top", "right"], hidden=True).unwrap()
    call("io.write", model=model, path="bracket.step").unwrap()
    call("io.write", model=drawing.models["out"], path="bracket.dxf").unwrap()
    review = call("check.cnc", model=model, setups=["-z", "-x"], tools=["tool:endmill_4"]).unwrap()
    return {
        "ok": True,
        "recipe": "bracket_cnc",
        "files": ["bracket.step", "bracket.dxf"],
        "data": {
            "model": model,
            "holes": part.data["holes"],
            "volume_mm3": part.data["volume_mm3"],
            "views": drawing.data["views"],
            "cnc_verdict": review.verdict,
            "inaccessible_area_mm2": review.data["inaccessible_area_mm2"],
            "findings": sorted({f.code for f in review.findings}),
        },
    }


if __name__ == "__main__":
    print(json.dumps(main(), sort_keys=True, allow_nan=False))
