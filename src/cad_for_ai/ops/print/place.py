"""print.place: put a model on a printer's bed and test the fit (section 8.6)."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import BED_FIT_DOC, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.core.types import Angle, MeshIn, Point2, ProfileRef

if TYPE_CHECKING:
    from cad_for_ai.lib.prep import place as lib

# <PROCESS>_BED_FIT, like the check id <process>.fits_bed: the same code and text as check.fdm's FDM_BED_FIT (one
# code per concept; registering identical values again is a no-op)
for _code in ("FDM_BED_FIT", "SLA_BED_FIT", "SLS_BED_FIT"):
    register_finding(_code, unit="mm", doc=BED_FIT_DOC)


@op(
    "print.place",
    version="1.0.0",
    produces="mesh",
    accepts=("mesh", "brep"),
    returns={
        "fits_bed": Metric("bool", "the placed model lies on the bed and within the build height", priority=0),
        "plate_transform": Metric("factor", "4x4 model -> plate transform (translation column in mm)", shape="list"),
        "bbox_min_mm": Metric("mm", "min corner on the plate", shape="vec3", priority=0),
        "bbox_max_mm": Metric("mm", "max corner on the plate", shape="vec3", priority=0),
    },
    cost="fast",
    stability="stable",
    findings=("FDM_BED_FIT", "SLA_BED_FIT", "SLS_BED_FIT"),
    keywords=("place on bed", "bed fit", "build plate", "position", "fits printer", "lay flat", "build volume"),
    validated_by=(
        "tests/ops/print/test_place.py::test_bar_fits_only_turned",
        "tests/ops/print/test_place.py::test_transform_centres_on_bed",
        "tests/ops/print/test_place.py::test_off_bed_and_too_tall",
    ),
    examples=[
        Example(
            {"model": "fixture:box:x_mm=40,y_mm=20,z_mm=10", "rotate_deg": 90},
            expect={"bbox_min_mm[0]": (100.0, 1e-6), "bbox_max_mm[1]": (130.0, 1e-6)},
            note="the generic 220 x 220 bed: turned 90 deg, the 40 mm side runs along y around the centre (110, 110)",
        )
    ],
)
def place(
    ctx: Ctx,
    model: MeshIn,
    printer: ProfileRef = "printer:fdm_generic_0.4",
    rotate_deg: Angle = 0,
    at_mm: Point2 | None = None,
) -> Result:
    """Place a model on the bed: turn about z, centre its footprint, lowest point to z = 0.

    Args:
        model: the part (a B-rep is tessellated).
        printer: printer profile whose bed_mm [x, y, height] is the build volume.
        rotate_deg: turn about z before placing.
        at_mm: plate point for the footprint centre (default: the bed centre); the bed spans 0..x, 0..y.

    Notes:
        The footprint centre is the centre of the turned vertices' xy bounding box (slice.run uses the same
        convention). fits_bed needs the turned footprint's extents within the bed (kernel.bed.bed_fit), the placed
        box inside the bed rectangle and the height within the build height. When it does not fit, <PROCESS>_BED_FIT
        carries the fix: a rotate_deg that fits, or at_mm back to the bed centre.
    """
    import numpy as np

    from cad_for_ai.lib.prep import place as lib

    mesh = ctx.load(model, "mesh")
    prof = ctx.profile(printer)
    bed = prof["bed_mm"]
    verts = np.asarray(mesh.arrays()[0])  # type: ignore[attr-defined]
    p = lib.place_points(verts, bed, float(rotate_deg), at_mm)
    placed = mesh.transform(p.matrix)  # type: ignore[attr-defined]
    process = str(prof.get("process") or "fdm")
    domain = process if process in ("fdm", "sla", "sls") else "fdm"
    checks = [Check(f"{domain}.fits_bed", p.fits, True, "==", why="the placed model fits the build volume")]
    findings = []
    if not p.fits:
        bx, by, bz = lib.bed_size(bed)
        fix = None
        hint = "larger than the build volume: split it or use a larger printer"
        if not p.height_fits:
            hint = f"taller than the build height {bz:g} mm: lay it down (print.orient)"
        elif not p.extents_fit and p.turn_deg is not None:
            turn = round(float(rotate_deg) + p.turn_deg, 6)
            fix = {"param": "rotate_deg", "value": turn}
            hint = f"turn it to rotate_deg={turn:g} to fit the bed"
        elif p.extents_fit and not p.on_bed:
            fix = {"param": "at_mm", "value": [bx / 2.0, by / 2.0]}
            hint = "at_mm pushes it off the bed: move it back to the bed centre"
        lo, hi = np.asarray(p.bbox_min), np.asarray(p.bbox_max)
        findings.append(
            Finding(
                f"{domain.upper()}_BED_FIT",
                "fail",
                at=tuple(float(v) for v in (lo + hi) / 2.0),  # type: ignore[arg-type]
                extent=(*p.bbox_min, *p.bbox_max),  # type: ignore[arg-type]
                size=p.overshoot_mm,
                unit="mm",
                hint=hint,
                fix=fix,
            )
        )
    return Result(
        data={
            "fits_bed": p.fits,
            "plate_transform": p.matrix.tolist(),
            "bbox_min_mm": list(p.bbox_min),
            "bbox_max_mm": list(p.bbox_max),
        },
        checks=checks,
        findings=findings,
        models={"out": placed},
        summary=_summary(p, lib.bed_size(bed), float(rotate_deg), findings),
        method="exact_mesh",
        accuracy={"abs_mm": lib.FIT_TOL_MM},
    )


def _summary(p: lib.Placement, bed: tuple[float, float, float], rotate: float, findings: list[Finding]) -> str:
    """PASS with the bed, the turn and the placed box; FAIL with the size, the overshoot and the way out."""
    bx, by, bz = bed
    size = f"{bx:g} x {by:g}" + (f" x {bz:g}" if math.isfinite(bz) else "")
    (x0, y0, _), (x1, y1, z1) = p.bbox_min, p.bbox_max
    if p.fits:
        return f"PASS fits the {size} bed at rotate {rotate:g} deg: x {x0:.1f}..{x1:.1f}, y {y0:.1f}..{y1:.1f}, z 0..{z1:.1f} mm"
    hint = findings[0].hint if findings else ""
    text = (
        f"FAIL {x1 - x0:.1f} x {y1 - y0:.1f} x {z1:.1f} mm overshoots the {size} bed by {p.overshoot_mm:.1f} mm; {hint}"
    )
    return text[:160]
