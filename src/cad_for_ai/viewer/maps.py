"""Viewer overlays from the CAD operations' original point samples and layer sections."""

from __future__ import annotations

import math
from pathlib import Path
from typing import TYPE_CHECKING

from cad_for_ai.core.errors import CadError

if TYPE_CHECKING:
    from cad_for_ai.kernel.model import Model


def inspect_map(model: Model, args: dict, work: Path) -> dict:
    import json

    from cad_for_ai import call
    from cad_for_ai.core.registry import Registry, use_registry
    from cad_for_ai.core.workspace import PROFILES_DIR
    from cad_for_ai.kernel.plate import inspect_plate, is_plate
    from cad_for_ai.viewer.print_profiles import _bundled

    identity = model.version_hash()
    if args.get("expected") != identity:
        raise CadError("E_VIEW_STALE_REV", "This model changed.", "Reload the model before calculating a map.")
    keys = set(args) - {"model", "v", "file", "expected", "mode"}
    if ("file" in args) == ("model" in args):
        raise ValueError("Choose exactly one revision or file.")
    bed = None
    if is_plate(model):
        plate = inspect_plate(model)
        model = plate.combined()
        bed = plate.bed.dimensions
    if model.kind not in ("mesh", "brep"):
        raise ValueError("Choose a solid or a checked print plate.")
    mode = args.get("mode")
    if mode == "thickness":
        limit = args.get("limit_mm")
        n = args.get("samples")
        if (
            keys != {"limit_mm", "samples"}
            or type(limit) not in (int, float)
            or not 0 < limit <= 1e5
            or type(n) is not int
            or n not in (2000, 10000, 30000)
        ):
            raise ValueError("Choose a positive wall limit in mm and a listed sample density.")
        operation = "measure.thickness"
        options = {"limit_mm": limit, "samples": n, "sample_file": True, "method": "ray"}
    elif mode == "draft":
        pull = args.get("pull")
        threshold = args.get("min_draft_deg")
        if (
            bed is not None
            or keys != {"pull", "min_draft_deg"}
            or pull not in ("+x", "-x", "+y", "-y", "+z", "-z")
            or type(threshold) not in (int, float)
            or not 0 < threshold <= 90
        ):
            raise ValueError("Choose a single solid, an axis and a draft requirement above 0 and up to 90 degrees.")
        operation = "measure.draft"
        options = {"pull": pull, "min_draft_deg": threshold}
    elif mode == "overhang":
        angle = args.get("overhang_deg")
        nozzle = args.get("nozzle_mm")
        if (
            keys != {"overhang_deg", "nozzle_mm"}
            or type(angle) not in (int, float)
            or not 0 <= angle <= 90
            or type(nozzle) not in (int, float)
            or nozzle not in (0.4, 0.6)
        ):
            raise ValueError("Choose an angle from 0 to 90 degrees and a 0.4 mm or 0.6 mm nozzle.")
        operation = "check.fdm"
        printer = f"fdm_generic_{nozzle}"
        target = work / PROFILES_DIR / "printer"
        target.mkdir(parents=True, exist_ok=True)
        for pid in {"fdm_generic_0.4", printer}:
            preset = _bundled("printer", pid)
            if bed is not None:
                preset["bed_mm"] = list(bed)
            (target / (pid + ".json")).write_text(json.dumps(preset), encoding="utf-8")
        options = {"printer": "printer:" + printer, "overhang_deg": angle, "overhang_file": True}
    else:
        raise ValueError("Choose wall thickness, draft angles or FDM overhangs.")

    with use_registry(Registry(packages=("cad_for_ai.ops." + operation,), plugins=False, cache_dir=work)):
        answer = call(operation, model=model, cache=False, workspace=work, **options)
    result = answer.unwrap()
    if mode == "thickness":
        samples = result.raw["samples"]
        data = {k: result.data[k] for k in ("min_mm", "median_mm", "max_mm", "thin_area_mm2")}
        data.update(sampled=len(samples), below=int((samples[:, 3] < limit).sum()), points=samples[:, :4].tolist())
        data["at_mm"] = samples[int(samples[:, 3].argmin()), :3].tolist()
    elif mode == "draft":
        rows = result.data["faces"]["rows"]
        if not rows or result.data["min_draft_deg"] is None:
            raise ValueError("No measurable faces were found on this model.")
        if len(rows) > 4096:
            raise CadError(
                "E_TOO_LARGE",
                "The draft map exceeds 4,096 faces.",
                "Use measure.draft directly for the complete table.",
            )
        data = {key: result.data[key] for key in ("min_draft_deg", "area_below_mm2", "negative_area_mm2")}
        data["faces"] = [list(row) for row in rows]
    else:
        triangles = result.raw["overhang"]
        if len(triangles) > 130000:
            raise CadError(
                "E_TOO_LARGE",
                "The overhang map exceeds 130,000 triangles.",
                "Use check.fdm with overhang_file=true for the complete map.",
            )
        data = {k: result.data[k] for k in ("layers", "overhang_mm2", "islands", "bodies_off_bed")}
        data.update(triangles=triangles.tolist(), bed_z_mm=float(model.bbox()[0][2]))
    if not all(math.isfinite(v) for v in data.values() if type(v) is float):
        raise ValueError("The engine returned an incomplete measurement.")
    return {
        "hash": identity,
        "mode": mode,
        "data": data,
        "options": options,
        "method": result.method,
        "accuracy": result.accuracy,
        "verdict": answer.verdict,
        "warnings": [w["code"] for w in answer.warn],
    }
