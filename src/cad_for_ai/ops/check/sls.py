"""check.sls: powder-bed printing checks: trapped powder, escape holes, the thinnest wall, clearance between bodies
and the thickest section."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.core.types import MeshIn, ProfileRef
from cad_for_ai.lib.printcheck import sls as lib
from cad_for_ai.lib.printcheck.cluster import LabelNamer, Spot, cluster_spots, findings_from, num, summary_line

register_finding("SLS_TRAPPED", unit="mm3", doc="powder in a void without an escape hole of min_escape_hole_mm")
register_finding("SLS_ESCAPE_SMALL", unit="count", doc="an escape hole under min_escape_hole_mm (value: its width)")
register_finding("SLS_THIN_WALL", unit="mm", doc="a wall thinner than the printer's min_wall_mm")
register_finding("SLS_CLEARANCE", unit="mm", doc="bodies closer than the printer's min_clearance_mm (they sinter)")


@op(
    "check.sls",
    version="1.0.0",
    returns={
        "trapped_powder_volume_mm3": Metric("mm3", "powder in voids without a large enough escape hole", priority=0),
        "escape_holes": Metric("count", "holes of at least min_escape_hole_mm into cavities (sealed or narrow)"),
        "min_wall_mm": Metric("mm", "thinnest wall (exact rays across the walls)", priority=0),
        "min_clearance_mm": Metric("mm", "smallest gap between bodies within 10 mm (null: one body)", priority=0),
        "thick_section_max_mm": Metric("mm", "largest inscribed sphere diameter"),
    },
    accepts=("mesh", "brep"),
    cost="slow",
    stability="beta",
    errors=("W_CHECK_DEFAULT_PRINTER",),
    findings=("SLS_TRAPPED", "SLS_ESCAPE_SMALL", "SLS_THIN_WALL", "SLS_CLEARANCE"),
    keywords=("powder", "selective laser sintering", "pa12", "nylon", "escape hole", "clearance", "hollow"),
    validated_by=(
        "tests/ops/check/test_sls.py::test_hollow_sphere_traps_powder",
        "tests/ops/check/test_sls.py::test_escape_holes_release_it",
        "tests/ops/check/test_sls.py::test_parts_too_close_fail_the_clearance",
        "tests/ops/check/test_sls.py::test_walls_and_thick_sections",
    ),
    examples=[Example({"model": "fixture:two_boxes:gap_mm=0.3"}, expect={"min_clearance_mm": (0.3, 1e-6)})],
)
def sls(ctx: Ctx, model: MeshIn, printer: ProfileRef = "printer:sls_generic_pa12") -> Result:
    """Powder-bed print check: trapped powder, escape holes, walls, clearance, thick sections.

    Args:
        model: the part or parts as printed (a B-rep is tessellated at tess_tol_mm).
        printer: powder-bed printer profile: min_wall_mm, min_escape_hole_mm, min_clearance_mm.

    Notes:
        Trapped powder: voids whose every way out is narrower than min_escape_hole_mm (voxels, +- voxel);
        walls exact (rays), thick sections from inscribed spheres; clearance exact (min_gap). Beta: warping and
        depowdering effort are not estimated.
    """
    source = ctx.load(model)
    mesh = ctx.load(source, "mesh")
    printer, prof = lib.process_profile(ctx, printer, "sls", "printer:sls_generic_pa12", "check.sls")
    min_wall = float(prof["min_wall_mm"])
    min_hole = float(prof["min_escape_hole_mm"])
    min_clear = float(prof["min_clearance_mm"])
    voxel, coarse = lib.choose_voxel(mesh, min(min_hole, 3.0 * min_wall))
    if coarse:
        ctx.warn("W_LOW_RESOLUTION", f"check.sls voxels coarsened to {voxel:.3g} mm for a large model")
    ctx.progress(0.1, f"voxels {voxel:.3g} mm")
    grid = lib.grid_for(mesh, voxel)
    cav = lib.cavities(grid, min_hole)
    ctx.progress(0.6, "walls")
    wall = lib.walls(grid, mesh)
    ctx.progress(0.8, "clearance")
    clear, clear_spots = lib.body_clearance(mesh)
    namer = LabelNamer(mesh)
    good = [h for h in cav.holes if h.value]
    data = {
        "trapped_powder_volume_mm3": cav.trapped_volume_mm3,
        "escape_holes": len(good),
        "min_wall_mm": wall.min_mm,
        "min_clearance_mm": clear,
        "thick_section_max_mm": wall.max_mm,
    }
    checks = [Check("sls.trapped_powder_volume_mm3", cav.trapped_volume_mm3, 0.0, "<=", unit="mm3", tol=0.0)]
    if clear is not None:
        checks.append(Check("sls.min_clearance_mm", clear, min_clear, ">=", unit="mm", tol=1e-6))
    if wall.min_mm is not None:
        checks.append(Check("sls.min_wall_mm", wall.min_mm, min_wall, ">=", unit="mm"))
    if cav.cavity_volume_mm3 > 0:
        checks.append(Check("sls.escape_holes", len(good), 2, ">=", sev="warn", why="two holes let powder out"))
    findings = _findings(cav, wall, clear_spots, min_wall, min_clear, min_hole, namer)
    r = lib.round_up
    accuracy = {
        "voxel_mm": r(voxel),
        "abs_mm": r(voxel / 2.0),
        "min_wall_mm": r(wall.min_accuracy_mm),
        "min_clearance_mm": 1e-6,
        "trapped_powder_volume_mm3": r(max(cav.trapped_bound_mm3, voxel**3)),
    }
    parts = [
        f"trapped {num(cav.trapped_volume_mm3, 4)} mm3",
        f"escape holes {len(good)}" if cav.cavity_volume_mm3 > 0 else None,
        None if wall.min_mm is None else f"wall {num(wall.min_mm)} mm",
        None if clear is None else f"clearance {num(clear)} mm",
        None if wall.max_mm is None else f"thickest {num(wall.max_mm)} mm",
    ]
    summary = summary_line(checks, findings, accuracy, [x for x in parts if x])
    return Result(data=data, checks=checks, findings=findings, method="voxel", accuracy=accuracy, summary=summary)


def _findings(
    cav: lib.Cavities,
    wall: lib.Walls,
    clear_spots: list[Spot],
    min_wall: float,
    min_clear: float,
    min_hole: float,
    namer: LabelNamer,
) -> list[Finding]:
    out = findings_from(
        cluster_spots(cav.trapped),
        "SLS_TRAPPED",
        "fail",
        namer=namer,
        hint="trapped powder: add two escape holes or print it solid",
    )
    out += findings_from(
        cluster_spots([h for h in cav.holes if not h.value]),
        "SLS_ESCAPE_SMALL",
        "warn",
        namer=namer,
        unit="mm",
        value=lambda p: max(float(s.data.get("d_mm", 0.0)) for s in p.spots),
        limit=min_hole,
        hint=f"escape hole below the printer's {min_hole:g} mm minimum: widen it",
    )
    close = [Spot(s.x, s.y, s.z, min_clear - s.size, value=s.size) for s in clear_spots if s.size < min_clear]
    out += findings_from(
        cluster_spots(close),
        "SLS_CLEARANCE",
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
        "SLS_THIN_WALL",
        "fail",
        namer=namer,
        unit="mm",
        size=lambda p: p.size_max,
        value=lambda p: min(s.value for s in p.spots if s.value is not None),
        limit=min_wall,
        hint=f"wall under {min_wall:g} mm: thicken it",
    )
    return out
