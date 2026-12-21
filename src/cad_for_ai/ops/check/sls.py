"""check.sls: powder-bed printing checks: trapped powder, escape holes, the thinnest wall, clearance between bodies
and the thickest section."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import BED_FIT_DOC, CadError, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.core.types import MeshIn, NonNegLength, PosLength, ProfileRef, Range
from cad_for_ai.lib.printcheck.envelope import (
    BED_METRICS,
    CAVITY_METRICS,
    build_volume,
    cavity_review,
    positive_dimensions,
)

if TYPE_CHECKING:
    from cad_for_ai.lib.printcheck import sls as lib
    from cad_for_ai.lib.printcheck.cluster import LabelNamer, Spot

register_finding("SLS_TRAPPED", unit="mm3", doc="powder in a void without an escape hole of min_escape_hole_mm")
register_finding("SLS_ESCAPE_SMALL", unit="count", doc="an escape hole under min_escape_hole_mm (value: its width)")
register_finding("SLS_ESCAPE_COUNT", unit="count", doc="missing usable openings in a powder cavity with an exit")
register_finding("SLS_THIN_WALL", unit="mm", doc="a wall thinner than the printer's min_wall_mm")
register_finding("SLS_CLEARANCE", unit="mm", doc="bodies closer than the printer's min_clearance_mm (they sinter)")
register_finding("SLS_BED_FIT", unit="mm", doc=BED_FIT_DOC)
register_finding("SLS_THICK_SECTION", unit="mm", doc="sampled inscribed diameter exceeds the requested section limit")


@op(
    "check.sls",
    version="1.3.0",
    returns={
        **BED_METRICS,
        **CAVITY_METRICS,
        "trapped_powder_volume_mm3": Metric("mm3", "powder in voids without a large enough escape hole", priority=0),
        "escape_holes": Metric("count", "holes of at least min_escape_hole_mm into cavities (sealed or narrow)"),
        "min_wall_mm": Metric("mm", "thinnest wall (exact rays across the walls)", priority=0),
        "min_clearance_mm": Metric("mm", "smallest gap between separate bodies, null for a single body", priority=0),
        "thick_section_max_mm": Metric("mm", "largest inscribed sphere diameter"),
        "section_basis": Metric("enum", "inscribed_sphere, ray_percentile or missing"),
        "thick_section_at_mm": Metric("mm", "centre of a largest sampled sphere in model coordinates", "vec3"),
        "section_margin_mm": Metric("mm", "requested section maximum minus sampled sphere diameter"),
    },
    accepts=("mesh", "brep"),
    cost="slow",
    stability="stable",
    errors=("W_CHECK_DEFAULT_PRINTER", "E_PROFILE_INVALID", "E_PARAM_RANGE"),
    findings=(
        "SLS_BED_FIT",
        "SLS_TRAPPED",
        "SLS_ESCAPE_SMALL",
        "SLS_ESCAPE_COUNT",
        "SLS_THIN_WALL",
        "SLS_CLEARANCE",
        "SLS_THICK_SECTION",
    ),
    keywords=("powder", "selective laser sintering", "pa12", "nylon", "escape hole", "clearance", "hollow"),
    validated_by=(
        "tests/ops/check/test_process_envelopes.py::test_print_size_and_rotation",
        "tests/ops/check/test_sls.py::test_hollow_sphere_traps_powder",
        "tests/ops/check/test_sls.py::test_escape_holes_release_it",
        "tests/ops/check/test_cavity_outlets.py::test_holes_are_checked_on_each_chamber",
        "tests/ops/check/test_sls.py::test_parts_too_close_fail_the_clearance",
        "tests/ops/check/test_sls.py::test_walls_and_thick_sections",
        "tests/ops/check/test_sls.py::test_section_limit_and_location",
        "tests/ops/check/test_cavity_outlets.py::test_explicit_outlet_requirement_and_diameter_loss",
    ),
    examples=[
        Example({"model": "fixture:two_boxes:gap_mm=0.3"}, expect={"min_clearance_mm": (0.3, 1e-6)}),
        Example(
            {"model": "fixture:cube", "max_section_mm": 8},
            expect={"thick_section_max_mm": (10, 0.3), "section_margin_mm": (-2, 0.3)},
            note="A 10 mm cube exceeds the requested 8 mm section limit.",
        ),
    ],
)
def sls(
    ctx: Ctx,
    model: MeshIn,
    printer: ProfileRef = "printer:sls_generic_pa12",
    required_openings: Annotated[int, Range(ge=1)] | None = None,
    opening_loss_mm: NonNegLength = 0,
    max_section_mm: PosLength | None = None,
) -> Result:
    """Powder-bed print check: trapped powder, escape holes, walls, clearance, thick sections.

    Args:
        model: the part or parts as printed (a B-rep is tessellated at tess_tol_mm).
        printer: powder-bed profile with bed_mm, min_wall_mm, min_escape_hole_mm and min_clearance_mm.
        required_openings: minimum usable exits per cavity. A supplied count is mandatory. Default warns below two.
        opening_loss_mm: expected reduction in escape diameter, added to the printer requirement.
        max_section_mm: optionally limit the largest inscribed sphere diameter. Requires sphere samples.

    Notes:
        A region without a wide enough path traps powder. Check cavity_details per region.
        Hole width uncertainty is about one voxel. Walls use rays and inscribed spheres.
        Warping and cleaning effort are not estimated.
    """
    from cad_for_ai.lib.printcheck import sls as lib

    source = ctx.load(model)
    mesh = ctx.load(source, "mesh")
    printer, prof = lib.process_profile(ctx, printer, "sls", "printer:sls_generic_pa12", "check.sls")
    return analyze_powder(ctx, mesh, printer, prof, "sls", required_openings, opening_loss_mm, max_section_mm)


def analyze_powder(ctx, mesh, printer, prof, process, required_openings, opening_loss_mm, max_section_mm):
    """Use the selected powder process limits and a shared geometry engine."""
    from cad_for_ai.lib.printcheck import sls as lib
    from cad_for_ai.lib.printcheck.cluster import LabelNamer, num, summary_line

    positive_dimensions(prof, ("min_wall_mm", "min_escape_hole_mm"))
    capacity, bed_check, bed_issue = build_volume(mesh, printer, prof, process)
    min_wall = float(prof["min_wall_mm"])
    min_hole = float(prof["min_escape_hole_mm"]) + opening_loss_mm
    min_clear = float(prof["min_clearance_mm"])
    if min_clear < 0:
        raise CadError(
            "E_PROFILE_INVALID",
            "Negative printer clearance.",
            "Choose a nonnegative min_clearance_mm.",
            param="printer",
        )
    voxel, coarse = lib.choose_voxel(mesh, min(float(prof["min_escape_hole_mm"]), 3.0 * min_wall))
    if coarse:
        ctx.warn("W_LOW_RESOLUTION", f"check.{process} voxels coarsened to {voxel:.3g} mm for a large model")
    ctx.progress(0.1, f"voxels {voxel:.3g} mm")
    grid = lib.grid_for(mesh, voxel)
    cav = lib.cavities(grid, min_hole)
    ctx.progress(0.6, "walls")
    wall = lib.walls(grid, mesh)
    ctx.progress(0.8, "clearance")
    clear, clear_spots = lib.body_clearance(mesh, search_mm=max(min_clear, 1e-6), check_cancel=ctx.check_cancel)
    namer = LabelNamer(mesh)
    good = [h for h in cav.holes if h.value]
    regions, opening_checks, issues = cavity_review(cav, namer, process, min_hole, required_openings, opening_loss_mm)
    data = {
        **capacity,
        **regions,
        "trapped_powder_volume_mm3": cav.trapped_volume_mm3,
        "escape_holes": len(good),
        "min_wall_mm": wall.min_mm,
        "min_clearance_mm": clear,
        "thick_section_max_mm": wall.max_mm,
    }
    checks = [Check(f"{process}.trapped_powder_volume_mm3", cav.trapped_volume_mm3, 0.0, "<=", unit="mm3", tol=0.0)]
    if clear is not None:
        checks.append(Check(f"{process}.min_clearance_mm", clear, min_clear, ">=", unit="mm", tol=1e-6))
    if wall.min_mm is not None:
        checks.append(Check(f"{process}.min_wall_mm", wall.min_mm, min_wall, ">=", unit="mm"))
    checks.extend(opening_checks)
    findings = _findings(cav, wall, clear_spots, min_wall, min_clear, min_hole, namer, process)
    findings.extend(issues)
    spheres = wall.samples
    has_centres = spheres is not None and len(spheres) > 0 and wall.max_mm is not None
    data["section_basis"] = (
        "inscribed_sphere" if has_centres else "ray_percentile" if wall.max_mm is not None else "missing"
    )
    if has_centres:
        at = tuple(float(v) for v in spheres[spheres[:, 3].argmax(), :3])
        data["thick_section_at_mm"] = list(at)
        if max_section_mm is not None:
            data["section_margin_mm"] = max_section_mm - wall.max_mm
            checks.append(
                Check(
                    f"{process}.thick_section_max_mm",
                    wall.max_mm,
                    max_section_mm,
                    unit="mm",
                    tol=voxel,
                    at=at,
                    near_policy="fail",
                )
            )
            if wall.max_mm > max_section_mm:
                findings.append(
                    Finding(
                        f"{process.upper()}_THICK_SECTION",
                        "fail",
                        at=at,
                        ref=namer.name(at),
                        size=wall.max_mm - max_section_mm,
                        value=wall.max_mm,
                        limit=max_section_mm,
                        unit="mm",
                        hint="Review the thick section and powder escape paths before hollowing.",
                    )
                )
    r = lib.round_up
    accuracy = {
        "fits_bed_rotated_deg": 1.0,
        "voxel_mm": r(voxel),
        "abs_mm": r(voxel / 2.0),
        "min_wall_mm": r(wall.min_accuracy_mm),
        "min_clearance_mm": 1e-6,
        "trapped_powder_volume_mm3": r(max(cav.trapped_bound_mm3, voxel**3)),
    }
    checks.append(bed_check)
    if bed_issue:
        findings.append(bed_issue)
    parts = [
        f"over bed by {num(capacity['bed_excess_mm'])} mm" if bed_issue else None,
        f"trapped {num(cav.trapped_volume_mm3, 4)} mm3",
        f"escape holes {len(good)}, min {cav.minimum_holes} per cavity" if cav.regions else None,
        None if wall.min_mm is None else f"wall {num(wall.min_mm)} mm",
        None if clear is None else f"clearance {num(clear)} mm",
        None if wall.max_mm is None else f"thickest {num(wall.max_mm)} mm",
    ]
    missing_section = max_section_mm is not None and not has_centres
    incomplete = wall.min_mm is None or missing_section
    if missing_section:
        ctx.warn("W_LOW_RESOLUTION", "No sphere samples. A wall percentile cannot verify the section limit.")
        parts.insert(0, "section data incomplete")
    if wall.min_mm is None:
        ctx.warn("W_LOW_RESOLUTION", "No usable wall samples. Review the mesh and thin regions.")
        parts.insert(0, "wall data incomplete")
    summary = summary_line(checks, findings, accuracy, [x for x in parts if x], incomplete=incomplete)
    return Result(
        data=data,
        checks=checks,
        findings=findings,
        method="voxel",
        accuracy=accuracy,
        summary=summary,
        verdict="incomplete" if incomplete else None,
    )


def _findings(
    cav: lib.Cavities,
    wall: lib.Walls,
    clear_spots: list[Spot],
    min_wall: float,
    min_clear: float,
    min_hole: float,
    namer: LabelNamer,
    process: str = "sls",
) -> list[Finding]:
    from cad_for_ai.lib.printcheck import sls as lib
    from cad_for_ai.lib.printcheck.cluster import Spot, cluster_spots, findings_from

    out = findings_from(
        cluster_spots(cav.trapped),
        f"{process.upper()}_TRAPPED",
        "fail",
        namer=namer,
        hint="Trapped powder. Review opening size, exit path and count in each chamber.",
    )
    out += findings_from(
        cluster_spots([h for h in cav.holes if not h.value]),
        f"{process.upper()}_ESCAPE_SMALL",
        "warn",
        namer=namer,
        unit="mm",
        value=lambda p: max(float(s.data.get("d_mm", 0.0)) for s in p.spots),
        limit=min_hole,
        hint=f"Escape hole below the effective {min_hole:g} mm minimum. Widen it.",
    )
    close = [Spot(s.x, s.y, s.z, min_clear - s.size, value=s.size) for s in clear_spots if s.size < min_clear]
    out += findings_from(
        cluster_spots(close),
        f"{process.upper()}_CLEARANCE",
        "fail",
        namer=namer,
        unit="mm",
        size=lambda p: p.size_max,
        value=lambda p: min(s.value for s in p.spots if s.value is not None),
        limit=min_clear,
        hint=f"parts closer than {min_clear:g} mm sinter together: widen the gap",
        z_mm=False,
    )
    thin = [Spot(x, y, z, min_wall - t, value=t) for x, y, z, t in lib.thin_rows(wall, min_wall)]
    out += findings_from(
        cluster_spots(thin),
        f"{process.upper()}_THIN_WALL",
        "fail",
        namer=namer,
        unit="mm",
        size=lambda p: p.size_max,
        value=lambda p: min(s.value for s in p.spots if s.value is not None),
        limit=min_wall,
        hint=f"wall under {min_wall:g} mm: thicken it",
    )
    return out
