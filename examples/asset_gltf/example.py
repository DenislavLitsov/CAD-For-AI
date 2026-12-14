"""Fill a missing triangle and check a simplified GLB after reopening it."""

import json
from pathlib import Path

from cad_for_ai import call, session


def main():
    session(Path.cwd())
    # Build a reproducible damaged input. Substitute the surface from io.read for a real asset.
    sphere = call("mesh.primitive", shape="sphere", r_mm=10, segments=64).model().to_surface()
    open_surface = sphere.evolve(tris=sphere.tris[1:], labels=sphere.labels[1:])
    fixed = call("mesh.repair", model=open_surface, voxel_fallback=False)
    fixed.unwrap()
    reduced = call("mesh.decimate", model=fixed.models["out"], tol_mm=0.08)
    reduced.unwrap()
    path = Path("asset.glb")
    call("io.write", model=reduced.models["out"], path=str(path), sidecar=False).unwrap()
    reopened = call("io.read", path=str(path))
    reopened.unwrap()
    info = call("measure.summary", model=reopened.models["out"]).unwrap()
    assert info.data["watertight"] and info.data["bodies"] == 1
    assert fixed.data["holes_filled"] == 1
    assert reduced.data["tris_after"] < reduced.data["tris_before"]
    return {
        "file": str(path),
        "bytes": path.stat().st_size,
        "watertight": info.data["watertight"],
        "holes_filled": fixed.data["holes_filled"],
        "tris_before": reduced.data["tris_before"],
        "tris_after": info.data["tris"],
        "hausdorff_mm": reduced.unwrap().data["hausdorff_mm"],
    }


if __name__ == "__main__":
    result = {"ok": True, "recipe": "asset_gltf", "data": main(), "files": ["asset.glb"]}
    print(json.dumps(result, sort_keys=True, allow_nan=False))
