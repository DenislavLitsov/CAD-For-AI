"""Check a bent 2 mm bracket, unfold it and save the cut and bend lines as DXF."""

import json
from pathlib import Path

from cad_for_ai import call, session


def main():
    session(Path.cwd())
    base = (
        call(
            "sheet.base",
            profile="fixture:part_rect:w_mm=20,h_mm=10",
            thickness_mm=2,
            bend_radius_mm=2,
            k_factor=0.5,
            feature="base",
        )
        .unwrap()
        .models["out"]
    )
    bracket = (
        call("sheet.flange", model=base, edge="base.edge[e]", length_mm=30, angle_deg=90, position="material_outside")
        .unwrap()
        .models["out"]
    )
    review = call("check.sheet", model=bracket, sheet="sheet:steel_2mm").unwrap()
    flat = call("sheet.unfold", model=bracket).unwrap()
    call("io.write", model=flat.models["out"], path="blank.dxf").unwrap()
    return {
        "ok": True,
        "recipe": "sheet_bracket_dxf",
        "files": ["blank.dxf"],
        "data": {
            "bends": review.data["bends"],
            "sheet_verdict": review.verdict,
            "findings": sorted({f.code for f in review.findings}),
            "flat_size_mm": flat.data["flat_size_mm"],
            "area_mm2": flat.data["area_mm2"],
        },
    }


if __name__ == "__main__":
    print(json.dumps(main(), sort_keys=True, allow_nan=False))
