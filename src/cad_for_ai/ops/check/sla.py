"""check.sla: resin printing checks: islands (local minima per layer), suction cups, trapped resin, drain holes, the
thinnest wall and the largest peel area."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.core.types import MeshIn, ProfileRef
from cad_for_ai.lib.printcheck import sla as lib
from cad_for_ai.lib.printcheck import sls as vox
from cad_for_ai.lib.printcheck.cluster import LabelNamer, Spot, cluster_spots, findings_from

register_finding(
    "SLA_ISLAND", unit="mm2", doc="a layer piece that starts in mid-air (a local minimum): needs a support"
)
register_finding("SLA_CUP", unit="mm3", doc="a cavity open downward that traps resin and sucks on every peel")
register_finding("SLA_TRAPPED", unit="mm3", doc="resin sealed in a void without a large enough drain hole")
register_finding("SLA_DRAIN_SMALL", unit="count", doc="a drain hole smaller than the printer's min_drain_hole_mm")
register_finding("SLA_THIN_WALL", unit="mm", doc="a wall thinner than the printer's min_wall_mm")


@op(
    "check.sla",
    version="1.0.0",
    returns={
        "islands": Metric("count", "places where a layer starts in mid-air (needs a support)", priority=0),
        "cups": Metric("count", "cavities open downward (suction, trapped resin)", priority=0),
        "trapped_volume_mm3": Metric("mm3", "resin in voids without a large enough drain", priority=0),
        "drain_holes": Metric("count", "holes of at least min_drain_hole_mm into cavities"),
        "min_wall_mm": Metric("mm", "thinnest wall (inscribed spheres)"),
        "peel_area_max_mm2": Metric("mm2", "largest layer section (peel force)"),
    },
    accepts=("mesh", "brep"),
    cost="slow",
    stability="beta",
    errors=("W_CHECK_DEFAULT_PRINTER",),
    findings=("SLA_ISLAND", "SLA_CUP", "SLA_TRAPPED", "SLA_DRAIN_SMALL", "SLA_THIN_WALL"),
    keywords=("resin", "msla", "dlp", "hollow", "drain hole", "suction cup", "supports", "peel"),
    validated_by=(
        "tests/ops/check/test_sla.py::test_hollow_sphere_traps_its_void",
        "tests/ops/check/test_sla.py::test_two_drain_holes_drain_it",
        "tests/ops/check/test_sla.py::test_upside_down_cup_is_a_cup",
        "tests/ops/check/test_sla.py::test_floating_sphere_is_an_island",
        "tests/ops/check/test_sla.py::test_peel_area_and_walls",
    ),
    examples=[Example({"model": "fixture:hollow_sphere"}, expect={"trapped_volume_mm3": (2144.66, 110.0)})],
)
def sla(ctx: Ctx, model: MeshIn, printer: ProfileRef = "printer:sla_generic_msla") -> Result:
    """Resin print check: islands, suction cups, trapped resin, drain holes, walls, peel area.

    Args:
        model: the part as printed (a B-rep is tessellated at tess_tol_mm).
        printer: resin printer profile: layer_mm, min_wall_mm, min_drain_hole_mm.

    Notes:
        Islands come from exact layer sections; cups, trapped resin, holes and walls from a voxel grid
        (accuracy.voxel_mm, walls +- voxel/2, trapped volume within accuracy.trapped_volume_mm3).
    """
    from cad_for_ai.kernel.layers import LayerPlan

    source = ctx.load(model)
    mesh = ctx.load(source, "mesh")
    printer, prof = vox.process_profile(ctx, printer, "sla", "printer:sla_generic_msla", "check.sla")
    min_wall = float(prof["min_wall_mm"])
    min_drain = float(prof["min_drain_hole_mm"])

    def tick(frac: float, note: str) -> None:
        ctx.progress(0.4 * frac, note)

    layers = lib.layer_report(mesh, LayerPlan.from_profile(prof), tick=tick)
    voxel, coarse = vox.choose_voxel(mesh, min(min_drain, 3.0 * min_wall))
    if coarse:
        ctx.warn("W_LOW_RESOLUTION", f"check.sla voxels coarsened to {voxel:.3g} mm for a large model")
    ctx.progress(0.5, f"voxels {voxel:.3g} mm")
    grid = vox.grid_for(mesh, voxel)
    cav = vox.cavities(grid, min_drain)
    ctx.progress(0.7, "cups")
    _, cup_spots = lib.cups(grid, cav.outside)
    wall = vox.walls(grid, mesh)
    ctx.progress(0.9, "walls")
    namer = LabelNamer(mesh)
    islands = cluster_spots(layers.islands)
    good_holes = [h for h in cav.holes if h.value]
    data = {
        "islands": len(islands),
        "cups": len(cup_spots),
        "trapped_volume_mm3": cav.trapped_volume_mm3,
        "drain_holes": len(good_holes),
        "min_wall_mm": wall.min_mm,
        "peel_area_max_mm2": layers.peel_area_max_mm2,
    }
    findings = _findings(layers.islands, islands, cup_spots, cav, wall, min_wall, namer)
    checks = [
        Check("sla.islands", data["islands"], 0, "<=", why="every local minimum needs a support"),
        Check("sla.trapped_volume_mm3", data["trapped_volume_mm3"], 0.0, "<=", unit="mm3", tol=0.0),
        Check("sla.cups", data["cups"], 0, "<=", sev="warn", why="cups pull on the film at every peel"),
    ]
    if cav.cavity_volume_mm3 > 0:
        checks.append(Check("sla.drain_holes", data["drain_holes"], 2, ">=", sev="warn", why="two holes: one vents"))
    if wall.min_mm is not None:
        checks.append(Check("sla.min_wall_mm", wall.min_mm, min_wall, ">=", unit="mm"))
    accuracy = {
        "voxel_mm": voxel,
        "abs_mm": voxel / 2.0,
        "abs_mm2": 0.01,
        "trapped_volume_mm3": max(cav.trapped_bound_mm3, voxel**3),
    }
    return Result(data=data, checks=checks, findings=findings, method="voxel", accuracy=accuracy)


def _findings(
    island_spots: list[Spot],
    islands: list[Any],
    cup_spots: list[Spot],
    cav: vox.Cavities,
    wall: vox.Walls,
    min_wall: float,
    namer: LabelNamer,
) -> list[Finding]:
    out = findings_from(islands, "SLA_ISLAND", "fail", namer=namer, unit="mm2", hint="local minimum: add a support")
    out += findings_from(
        cluster_spots(cav.trapped),
        "SLA_TRAPPED",
        "fail",
        namer=namer,
        unit="mm3",
        hint="sealed resin: add two drain holes or print it solid",
    )
    out += findings_from(
        cluster_spots(cup_spots),
        "SLA_CUP",
        "warn",
        namer=namer,
        unit="mm3",
        hint="cavity open downward: reorient it or add a vent at its top",
    )
    small = [h for h in cav.holes if not h.value]
    out += findings_from(
        cluster_spots(small),
        "SLA_DRAIN_SMALL",
        "warn",
        namer=namer,
        unit="count",
        hint="drain hole below the printer's minimum: widen it",
    )
    if wall.samples is not None:
        thin = [
            Spot(float(x), float(y), float(z), min_wall - float(t), value=float(t))
            for x, y, z, t in wall.samples
            if t < min_wall
        ]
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
