"""Printer capacity and per-cavity outlet checks shared by resin and powder processes."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Metric
from cad_for_ai.core.result import Check, Finding

if TYPE_CHECKING:
    from cad_for_ai.core.profiles import Profile
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.lib.printcheck.cluster import LabelNamer
    from cad_for_ai.lib.printcheck.sls import Cavities

BED_METRICS = {
    "printer": Metric("ref", "effective printer profile"),
    "bed_mm": Metric("mm", "available X, Y and Z build dimensions", "vec3"),
    "size_mm": Metric("mm", "current model extents in X, Y and Z", "vec3"),
    "fits_bed": Metric("bool", "fits after translation in this orientation", priority=0),
    "fits_bed_rotated_deg": Metric("deg", "suggested Z rotation in one-degree steps, null if no fit found"),
    "bed_excess_mm": Metric("mm", "largest dimension overshoot in the current orientation"),
}


CAVITY_METRICS = {
    "cavities": Metric("count", "sealed voids and narrow regions included in the opening check"),
    "min_holes_per_cavity": Metric(
        "count", "fewest usable openings in one such region, null without cavities", priority=0
    ),
    "hole_limit_mm": Metric("mm", "profile opening diameter plus expected diameter loss"),
    "opening_target": Metric("count", "usable openings sought in every cavity"),
    "cavities_below_target": Metric("count", "chambers with fewer usable openings than the target"),
    "opening_loss_mm": Metric("mm", "diameter loss applied to the required opening width"),
    "cavity_details": Metric(
        "table", "centres, volumes, trapped state, exit width, usable count and opening widths", "table", 2
    ),
}


def cavity_review(
    cav: Cavities,
    namer: LabelNamer,
    process: str,
    limit: float,
    required_openings: int | None = None,
    opening_loss_mm: float = 0.0,
) -> tuple[dict, list[Check], list[Finding]]:
    """Total openings on the model cannot vent a separate closed or single-exit chamber."""
    minimum = cav.minimum_holes
    target = required_openings if required_openings is not None else 2
    severity = "fail" if required_openings is not None else "warn"
    data = {
        "cavities": len(cav.regions),
        "min_holes_per_cavity": minimum,
        "hole_limit_mm": limit,
        "opening_loss_mm": opening_loss_mm,
        "opening_target": target,
        "cavities_below_target": sum(region.usable < target for region in cav.regions),
        "cavity_details": cav.details(),
    }
    if minimum is None:
        return data, [], []
    purpose = "drain" if process == "sla" else "escape"
    check = Check(
        f"{process}.{purpose}_holes",
        minimum,
        target,
        ">=",
        sev=severity,
        why=f"Fewest usable {purpose} holes in any cavity. Target {target} per region.",
    )
    issues = []
    for i, region in enumerate(cav.regions, 1):
        if region.trapped or region.usable >= target:
            continue  # Trapped regions already have a separate, failing finding.
        center = region.center
        at = (center.x, center.y, center.z)
        count = str(region.usable) if region.usable else "no"
        label = "opening" if region.usable == 1 else "openings"
        issues.append(
            Finding(
                f"{process.upper()}_{purpose.upper()}_COUNT",
                severity,
                at=at,
                ref=namer.name(at),
                size=target - region.usable,
                value=region.usable,
                limit=target,
                hint=f"Cavity {i} has {count} usable {purpose} {label}. Check for {target} at least {limit:g} mm wide.",
            )
        )
    return data, [check], issues


def powder_findings(cav: Cavities, namer: LabelNamer, process: str, limit: float) -> list[Finding]:
    """Powder that cannot leave, and openings too narrow to count, in every powder-bed process."""
    from cad_for_ai.lib.printcheck.cluster import cluster_spots, findings_from

    out = findings_from(
        cluster_spots(cav.trapped),
        f"{process.upper()}_TRAPPED",
        "fail",
        namer=namer,
        hint="Trapped powder. Review opening size, exit path and count in each chamber.",
    )
    return out + small_openings(cav, namer, f"{process.upper()}_ESCAPE_SMALL", "Escape hole", limit)


def small_openings(cav: Cavities, namer: LabelNamer, code: str, what: str, limit: float) -> list[Finding]:
    """Openings that are too narrow, and those that the voxels cannot tell from the limit: exactly that wide, or less."""
    from cad_for_ai.lib.printcheck.cluster import cluster_spots, findings_from

    out = []
    for holes, hint in (
        ([h for h in cav.holes if not h.value], f"{what} below the effective {limit:g} mm minimum. Widen it."),
        (
            [h for h in cav.holes if h.data["near"]],
            f"{what} of about the {limit:g} mm minimum, read on {cav.voxel_mm:.2g} mm voxels. Measure it or widen it.",
        ),
    ):
        out += findings_from(
            cluster_spots(holes),
            code,
            "warn",
            namer=namer,
            unit="mm",
            value=lambda p: max(float(s.data.get("d_mm", 0.0)) for s in p.spots),
            limit=limit,
            hint=hint,
        )
    return out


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
    from cad_for_ai.kernel.bed import bed_fit_report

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
