"""Report printer capacity in the same orientation as the manufacturing checks."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Metric
from cad_for_ai.core.result import Check, Finding

if TYPE_CHECKING:
    from cad_for_ai.core.profiles import Profile
    from cad_for_ai.kernel.mesh import MeshModel

BED_METRICS = {
    "printer": Metric("ref", "effective printer profile"),
    "bed_mm": Metric("mm", "available X, Y and Z build dimensions", "vec3"),
    "size_mm": Metric("mm", "current model extents in X, Y and Z", "vec3"),
    "fits_bed": Metric("bool", "fits after translation in this orientation", priority=0),
    "fits_bed_rotated_deg": Metric("deg", "suggested Z rotation in one-degree steps, null if no fit found"),
    "bed_excess_mm": Metric("mm", "largest dimension overshoot in the current orientation"),
}


def positive_dimensions(profile: Profile, keys: tuple[str, ...]) -> None:
    for key in keys:
        value = profile.get(key)
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise CadError(
                "E_PROFILE_INVALID",
                f"Invalid {key} in printer profile.",
                "Use a positive dimension in mm.",
                param="printer",
            )


def build_volume(mesh: MeshModel, printer: str, profile: Profile, process: str) -> tuple[dict, Check, Finding | None]:
    from cad_for_ai.lib.printcheck.fdm import bed_fit_report

    bed = profile.get("bed_mm")
    if (
        not isinstance(bed, (list, tuple))
        or len(bed) != 3
        or any(type(d) not in (float, int) or not math.isfinite(d) or d <= 0 for d in bed)
    ):
        raise CadError(
            "E_PROFILE_INVALID",
            "Invalid printer build volume.",
            "Supply three positive bed_mm dimensions.",
            param="printer",
        )
    low, high = mesh.bbox()
    size = [hi - lo for lo, hi in zip(low, high)]
    vertices, _, _ = mesh.arrays()
    fits, rotation, excess = bed_fit_report(vertices, size[2], bed)
    data = {
        "printer": printer,
        "bed_mm": list(bed),
        "size_mm": size,
        "fits_bed": fits,
        "fits_bed_rotated_deg": rotation,
        "bed_excess_mm": excess,
    }
    check = Check(process + ".fits_bed", fits, True, "==", why="model extents against the selected build volume")
    if fits:
        return data, check, None
    axis = max(range(3), key=lambda i: size[i] - bed[i])
    tip = vertices[vertices[:, axis].argmax()]
    problem = Finding(
        process.upper() + "_BED_FIT",
        "fail",
        at=tuple(float(v) for v in tip),
        size=excess,
        value=size[axis],
        limit=float(bed[axis]),
        unit="mm",
        hint="Choose a larger build volume or change the orientation."
        if rotation is None
        else f"Try a {rotation:g} degree rotation about Z, then recheck the model.",
        fix=None if rotation is None else {"op": "model.transform", "with": {"rotate_deg": [0, 0, rotation]}},
    )
    return data, check, problem
