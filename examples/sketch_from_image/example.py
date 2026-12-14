"""Trace a high-contrast frame with a through opening into a solid."""

import json
from pathlib import Path

from PIL import Image, ImageDraw

from cad_for_ai import call, session


def main():
    session(Path.cwd())
    # A reproducible 40 x 20 mm frame with a 10 x 8 mm opening at 0.25 mm/pixel.
    raster = Image.new("L", (180, 100), 255)
    pen = ImageDraw.Draw(raster)
    pen.rectangle((10, 10, 169, 89), fill=0)
    pen.rectangle((70, 34, 109, 65), fill=255)
    raster.save("frame.png")
    profile = call("sketch.from_image", path="frame.png", mm_per_px=0.25, simplify_mm=0)
    dims = profile.unwrap().data
    assert dims["holes"] == 1 and dims["loops"] == 2
    solid = call("mesh.extrude", profile=profile.models["out"], height_mm=3)
    solid.unwrap()
    call("io.write", model=solid.models["out"], path="frame.stl").unwrap()
    reloaded = call("io.read", path="frame.stl", units="mm")
    reloaded.unwrap()
    info = call("measure.summary", model=reloaded.models["out"]).unwrap()
    assert info.data["watertight"] and info.data["genus"] == 1
    return {
        "file": "frame.stl",
        "size_mm": info.data["size_mm"],
        "holes": dims["holes"],
        "area_mm2": dims["area_mm2"],
        "volume_mm3": info.data["volume_mm3"],
        "trace_accuracy_mm": profile.unwrap().accuracy["abs_mm"],
    }


if __name__ == "__main__":
    result = {"ok": True, "recipe": "sketch_from_image", "data": main(), "files": ["frame.png", "frame.stl"]}
    print(json.dumps(result, sort_keys=True, allow_nan=False))
