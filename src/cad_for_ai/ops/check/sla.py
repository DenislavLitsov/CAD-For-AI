"""check.sla: resin printing checks: islands (local minima per layer), suction cups, trapped resin, drain holes, the
thinnest wall and the largest peel area."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import BED_FIT_DOC, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.core.types import MeshIn, NonNegLength, ProfileRef, Range, Unit
from cad_for_ai.lib.printcheck.envelope import (
    BED_METRICS,
    CAVITY_METRICS,
    build_volume,
    cavity_review,
    positive_dimensions,
)

if TYPE_CHECKING:
    from cad_for_ai.lib.printcheck import sls as vox
    from cad_for_ai.lib.printcheck.cluster import LabelNamer, Spot

register_finding(
    "SLA_ISLAND", unit="mm2", doc="a layer piece that starts in mid-air (a local minimum): needs a support"
)
register_finding("SLA_CUP", unit="mm3", doc="a cavity open downward that traps resin and sucks on every peel")
register_finding("SLA_TRAPPED", unit="mm3", doc="resin in a void without a drain hole of min_drain_hole_mm")
register_finding("SLA_DRAIN_SMALL", unit="count", doc="a drain hole smaller than min_drain_hole_mm (value: its width)")
register_finding("SLA_DRAIN_COUNT", unit="count", doc="missing usable openings in a drainable resin cavity")
register_finding("SLA_THIN_WALL", unit="mm", doc="a wall thinner than the printer's min_wall_mm")
register_finding("SLA_BED_FIT", unit="mm", doc=BED_FIT_DOC)
register_finding("SLA_PEEL_AREA", unit="mm2", doc="largest sampled layer area exceeds the supplied process limit")


@op(
    "check.sla",
    version="1.3.0",
    returns={
        **BED_METRICS,
        **CAVITY_METRICS,
        "islands": Metric("count", "places where a layer starts in mid-air (needs a support)", priority=0),
        "cups": Metric("count", "cavities open downward (suction, trapped resin)", priority=0),
        "trapped_volume_mm3": Metric("mm3", "resin in voids without a large enough drain", priority=0),
        "drain_holes": Metric("count", "holes of at least min_drain_hole_mm into cavities (sealed or narrow)"),
        "min_wall_mm": Metric("mm", "thinnest wall (exact rays across the walls)"),
        "peel_area_max_mm2": Metric("mm2", "largest sampled layer area"),
        "peel_layer": Metric("count", "first one-based layer at the maximum area"),
        "peel_z_mm": Metric("mm", "sample plane of the maximum area in model coordinates"),
        "layers": Metric("count", "sampled layers"),
        "peel_margin_mm2": Metric("mm2", "requested area limit less the maximum sampled area"),
        "cup_volume_mm3": Metric("mm3", "estimated total volume of downward cups, separate from sealed cavities"),
    },
    accepts=("mesh", "brep"),
    cost="slow",
    stability="stable",
    errors=("W_CHECK_DEFAULT_PRINTER", "E_PROFILE_INVALID", "E_PARAM_RANGE"),
    findings=(
        "SLA_BED_FIT",
        "SLA_ISLAND",
        "SLA_CUP",
        "SLA_TRAPPED",
        "SLA_DRAIN_SMALL",
        "SLA_DRAIN_COUNT",
        "SLA_THIN_WALL",
        "SLA_PEEL_AREA",
    ),
    keywords=("resin", "msla", "dlp", "hollow", "drain hole", "suction cup", "supports", "peel"),
    validated_by=(
        "tests/ops/check/test_process_envelopes.py::test_print_size_and_rotation",
        "tests/ops/check/test_sla.py::test_hollow_sphere_traps_its_void",
        "tests/ops/check/test_sla.py::test_two_drain_holes_drain_it",
        "tests/ops/check/test_cavity_outlets.py::test_holes_are_checked_on_each_chamber",
        "tests/ops/check/test_sla.py::test_upside_down_cup_is_a_cup",
        "tests/ops/check/test_sla.py::test_floating_sphere_is_an_island",
        "tests/ops/check/test_sla.py::test_peel_area_and_walls",
        "tests/ops/check/test_sla.py::test_peel_budget_locates_a_raised_flange",
        "tests/ops/check/test_cavity_outlets.py::test_explicit_outlet_requirement_and_diameter_loss",
    ),
    examples=[
        Example(
            {"model": "fixture:hollow_sphere"},
            expect={"trapped_volume_mm3": (2144.66, 110.0), "cavities": (1, 0), "min_holes_per_cavity": (0, 0)},
        ),
        Example(
            {"model": "fixture:cube", "max_peel_area_mm2": 90, "required_openings": 2},
            expect={"peel_area_max_mm2": (100, 1e-6), "peel_margin_mm2": (-10, 1e-6), "layers": (200, 0)},
            note="A 10 mm cube has a 100 square millimetre cross-section and exceeds the given limit.",
        ),
    ],
)
def sla(
    ctx: Ctx,
    model: MeshIn,
    printer: ProfileRef = "printer:sla_generic_msla",
    required_openings: Annotated[int, Range(ge=1)] | None = None,
    opening_loss_mm: NonNegLength = 0,
    max_peel_area_mm2: Annotated[float, Unit("mm2"), Range(gt=0)] | None = None,
) -> Result:
    """Resin print check: islands, suction cups, trapped resin, drain holes, walls, peel area.

    Args:
        model: the part as printed (a B-rep is tessellated at tess_tol_mm).
        printer: resin profile with bed_mm, layer_mm, min_wall_mm and min_drain_hole_mm.
        required_openings: minimum usable drains per cavity. A supplied count is mandatory. Default warns below two.
        opening_loss_mm: expected reduction in drain diameter, added to the printer requirement.
        max_peel_area_mm2: optionally fail above this sampled cross-section area, independent of peel force.

    Notes:
        Layer sections identify islands. Voxel hole width uncertainty is about one voxel.
        Check the minimum per cavity and cavity_details. Wall rays are sampled.
        Supports and peel forces are not simulated.
    """
    from cad_for_ai.kernel.layers import LayerPlan
    from cad_for_ai.lib.printcheck import sla as lib
    from cad_for_ai.lib.printcheck import sls as vox
    from cad_for_ai.lib.printcheck.cluster import LabelNamer, cluster_spots, num, summary_line

    source = ctx.load(model)
    mesh = ctx.load(source, "mesh")
    printer, prof = vox.process_profile(ctx, printer, "sla", "printer:sla_generic_msla", "check.sla")
    positive_dimensions(prof, ("min_wall_mm", "min_drain_hole_mm", "layer_mm"))
    capacity, bed_check, bed_issue = build_volume(mesh, printer, prof, "sla")
    min_wall = float(prof["min_wall_mm"])
    min_drain = float(prof["min_drain_hole_mm"]) + opening_loss_mm

    def tick(frac: float, note: str) -> None:
        ctx.progress(0.4 * frac, note)

    layers = lib.layer_report(mesh, LayerPlan.from_profile(prof), tick=tick)
    voxel, coarse = vox.choose_voxel(mesh, min(float(prof["min_drain_hole_mm"]), 3.0 * min_wall))
    if coarse:
        ctx.warn("W_LOW_RESOLUTION", f"check.sla voxels coarsened to {voxel:.3g} mm for a large model")
    ctx.progress(0.5, f"voxels {voxel:.3g} mm")
    grid = vox.grid_for(mesh, voxel)
    cav = vox.cavities(grid, min_drain)
    ctx.progress(0.7, "cups")
    cup_volume, cup_spots = lib.cups(grid, cav.outside)
    wall = vox.walls(grid, mesh)
    ctx.progress(0.9, "walls")
    namer = LabelNamer(mesh)
    islands = cluster_spots(layers.islands)
    good_holes = [h for h in cav.holes if h.value]
    regions, opening_checks, issues = cavity_review(cav, namer, "sla", min_drain, required_openings, opening_loss_mm)
    data = {
        **capacity,
        **regions,
        "islands": len(islands),
        "cups": len(cup_spots),
        "cup_volume_mm3": cup_volume,
        "trapped_volume_mm3": cav.trapped_volume_mm3,
        "drain_holes": len(good_holes),
        "min_wall_mm": wall.min_mm,
        "peel_area_max_mm2": layers.peel_area_max_mm2,
        "peel_layer": layers.peel_layer,
        "peel_z_mm": layers.peel_z_mm,
        "layers": layers.layers,
    }
    findings = _findings(islands, cup_spots, cav, wall, min_wall, min_drain, namer)
    checks = [
        Check("sla.islands", data["islands"], 0, "<=", why="every local minimum needs a support"),
        Check("sla.trapped_volume_mm3", data["trapped_volume_mm3"], 0.0, "<=", unit="mm3", tol=0.0),
        Check("sla.cups", data["cups"], 0, "<=", sev="warn", why="cups pull on the film at every peel"),
    ]
    checks.extend(opening_checks)
    findings.extend(issues)
    if max_peel_area_mm2 is not None and layers.peel_layer is not None:
        area = layers.peel_area_max_mm2
        data["peel_margin_mm2"] = max_peel_area_mm2 - area
        checks.append(Check("sla.peel_area_max_mm2", area, max_peel_area_mm2, unit="mm2", tol=0.01, near_policy="fail"))
        if area > max_peel_area_mm2:
            findings.append(
                Finding(
                    "SLA_PEEL_AREA",
                    "fail",
                    size=area - max_peel_area_mm2,
                    value=area,
                    limit=max_peel_area_mm2,
                    unit="mm2",
                    hint=f"Review layer {layers.peel_layer}. Reorient the model and compare peak layer area.",
                )
            )
    if wall.min_mm is not None:
        checks.append(Check("sla.min_wall_mm", wall.min_mm, min_wall, ">=", unit="mm"))
    r = vox.round_up
    accuracy = {
        "fits_bed_rotated_deg": 1.0,
        "voxel_mm": r(voxel),
        "abs_mm": r(voxel / 2.0),
        "min_wall_mm": r(wall.min_accuracy_mm),
        "abs_mm2": 0.01,
        "trapped_volume_mm3": r(max(cav.trapped_bound_mm3, voxel**3)),
    }
    checks.append(bed_check)
    if bed_issue:
        findings.append(bed_issue)
    parts = [
        f"over bed by {num(capacity['bed_excess_mm'])} mm" if bed_issue else None,
        f"islands {len(islands)}",
        f"trapped {num(cav.trapped_volume_mm3, 4)} mm3",
        f"cups {len(cup_spots)}" if cup_spots else None,
        f"drain holes {len(good_holes)}, min {cav.minimum_holes} per cavity" if cav.regions else None,
        None if wall.min_mm is None else f"wall {num(wall.min_mm)} mm",
        f"peel {num(layers.peel_area_max_mm2, 4)} mm2",
    ]
    incomplete = wall.min_mm is None or layers.peel_layer is None or layers.peel_area_max_mm2 <= 0
    if layers.peel_layer is None or layers.peel_area_max_mm2 <= 0:
        ctx.warn("W_LOW_RESOLUTION", "No positive layer area. Check the layer height against the model.")
        parts.insert(0, "layer data incomplete")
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
    islands: list[Any],
    cup_spots: list[Spot],
    cav: vox.Cavities,
    wall: vox.Walls,
    min_wall: float,
    min_drain: float,
    namer: LabelNamer,
) -> list[Finding]:
    from cad_for_ai.lib.printcheck import sls as vox
    from cad_for_ai.lib.printcheck.cluster import Spot, cluster_spots, findings_from

    out = findings_from(islands, "SLA_ISLAND", "fail", namer=namer, hint="local minimum: add a support")
    out += findings_from(
        cluster_spots(cav.trapped),
        "SLA_TRAPPED",
        "fail",
        namer=namer,
        hint="Trapped resin. Review drain count, opening size and orientation for each cavity.",
    )
    out += findings_from(
        cluster_spots(cup_spots),
        "SLA_CUP",
        "warn",
        namer=namer,
        hint="cavity open downward: reorient it or add a vent at its top",
    )
    small = [h for h in cav.holes if not h.value]
    out += findings_from(
        cluster_spots(small),
        "SLA_DRAIN_SMALL",
        "warn",
        namer=namer,
        unit="mm",
        value=lambda p: max(float(s.data.get("d_mm", 0.0)) for s in p.spots),
        limit=min_drain,
        hint=f"Drain hole below the effective {min_drain:g} mm minimum. Widen it.",
    )
    thin = [Spot(x, y, z, min_wall - t, value=t) for x, y, z, t in vox.thin_rows(wall, min_wall)]
    out += findings_from(
        cluster_spots(thin),
        "SLA_THIN_WALL",
        "fail",
        namer=namer,
        unit="mm",
        size=lambda p: p.size_max,
        value=lambda p: min(s.value for s in p.spots if s.value is not None),
        limit=min_wall,
        hint=f"wall under {min_wall:g} mm: thicken it",
    )
    return out
