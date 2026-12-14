"""Lay out six butt-jointed plywood panels, verify the contour graph and offset the tool paths."""

import json
from pathlib import Path

from cad_for_ai import call, session


def main():
    session(Path.cwd())
    width, depth, height, t = 80, 60, 44, 3
    # Lid and bottom cover both pairs of walls. The side walls fit between front and back.
    sizes = [(width, depth), (width, height - 2 * t), (depth - 2 * t, height - 2 * t)]
    panels = []
    y = 0
    for w, h in sizes:
        for x in (0, width + 5):
            panels.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}"/>')
        y += h + 5
    W = 2 * width + 5
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}mm" height="{y}mm" viewBox="0 0 {W} {y}">'
        '<g id="CUT">' + "".join(panels) + "</g></svg>"
    )
    layout = call("io.read", format="svg", content=svg, as_kind="flat").unwrap().models["out"]
    check = call("check.laser", target=layout, cut2d="cut2d:co2_60w_plywood_3mm", thickness_mm=t).unwrap()
    if check.verdict in ("fail", "incomplete"):
        raise ValueError(check.summary)
    path = call("draw.kerf", target=layout, kerf_mm=check.data["kerf_mm"]).unwrap()
    call("io.write", model=path.models["out"], path="box_paths.dxf").unwrap()
    return {
        "ok": True,
        "recipe": "laser_box",
        "files": ["box_paths.dxf"],
        "data": {
            "panel_sizes_mm": sizes,
            "panels": path.data["contours_outer"],
            "laser_verdict": check.verdict,
            "nominal_cut_length_mm": check.data["cut_length_mm"],
            "kerf_mm": check.data["kerf_mm"],
            "area_change_mm2": path.data["area_change_mm2"],
        },
    }


if __name__ == "__main__":
    print(json.dumps(main(), sort_keys=True, allow_nan=False))
