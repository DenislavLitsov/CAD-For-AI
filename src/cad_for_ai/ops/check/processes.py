"""Machining, casting, powder-bed, forming and weld preparation checks."""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_finding
from cad_for_ai.core.extensions import fixture
from cad_for_ai.core.op import Case, Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import Angle, Dir3, MeshIn, NonNegLength, Point2, Point3, PosLength, ProfileRef, SolidIn
from cad_for_ai.lib.printcheck.envelope import BED_METRICS, CAVITY_METRICS


@fixture("cube_on_plate", kernels=("mesh",))
def _cube_on_plate(
    kernel: str, cube_mm: float = 20.0, plate_mm: float = 60.0, plate_t_mm: float = 5.0
) -> tuple[Any, dict[str, float]]:
    """A cube (cube.*) standing on the middle of a square plate (plate.*) on z = 0: V = P^2 t + c^3. The largest
    inscribed sphere sits at the cube's centre (0, 0, t + c / 2) with radius c / 2; the plate's walls are t."""
    import manifold3d

    from cad_for_ai.kernel.mesh import MeshModel

    c, p, t = float(cube_mm), float(plate_mm), float(plate_t_mm)
    if min(c, p, t) <= 0 or c >= p:
        raise CadError("E_PARAM_RANGE", "cube_on_plate: sizes > 0 and cube_mm < plate_mm", "pass a smaller cube")
    plate = MeshModel.from_manifold(
        manifold3d.Manifold.cube((p, p, t)).translate((-p / 2, -p / 2, 0.0)), feature="plate", roles_by_normal=True
    )
    cube = MeshModel.from_manifold(
        manifold3d.Manifold.cube((c, c, c)).translate((-c / 2, -c / 2, t)), feature="cube", roles_by_normal=True
    )
    model = plate.boolean(cube, "union", feature="cube_on_plate", expect_bodies=1)
    return model, {"volume_mm3": p * p * t + c**3, "hot_spot_r_mm": c / 2.0, "hot_spot_z_mm": t + c / 2.0}


@fixture("stepped_shaft", kernels=("mesh",))
def _stepped_shaft(
    kernel: str, d1_mm: float = 20.0, l1_mm: float = 30.0, d2_mm: float = 10.0, l2_mm: float = 20.0
) -> tuple[Any, dict[str, float]]:
    """A shaft along z from z = 0: d1 x l1 (big.*), then d2 x l2 (small.*), n-gons with n = sagitta_segments of each
    radius. Turnable about z with max_d = d1; V = l1 P(d1) + l2 P(d2) with P the n-gon areas."""
    import manifold3d

    from cad_for_ai.kernel.fixtures import sagitta_segments
    from cad_for_ai.kernel.mesh import MeshModel

    d1, l1, d2, l2 = (float(v) for v in (d1_mm, l1_mm, d2_mm, l2_mm))
    if min(d1, l1, d2, l2) <= 0:
        raise CadError("E_PARAM_RANGE", "stepped_shaft sizes must be > 0", "pass positive sizes", param="d1_mm")
    n1, n2 = sagitta_segments(d1 / 2), sagitta_segments(d2 / 2)
    big = MeshModel.from_manifold(
        manifold3d.Manifold.cylinder(l1, d1 / 2, d1 / 2, n1), feature="big", role="wall", roles_by_normal=True
    )
    small = MeshModel.from_manifold(
        manifold3d.Manifold.cylinder(l2, d2 / 2, d2 / 2, n2).translate((0.0, 0.0, l1)),
        feature="small",
        role="wall",
        roles_by_normal=True,
    )
    model = big.boolean(small, "union", feature="stepped_shaft", expect_bodies=1)

    def area(d: float, n: int) -> float:
        return n / 2.0 * (d / 2) ** 2 * math.sin(2.0 * math.pi / n)

    return model, {"volume_mm3": l1 * area(d1, n1) + l2 * area(d2, n2), "max_d_mm": max(d1, d2)}


@fixture("t_joint", kernels=("mesh",))
def _t_joint(
    kernel: str, base_mm: float = 60.0, web_mm: float = 30.0, t_mm: float = 5.0, gap_mm: float = 1.5
) -> tuple[Any, dict[str, float]]:
    """Two plates t thick, 40 deep: a base (base.*) of width base_mm on z = 0 and a web (web.*) standing on its middle
    gap_mm above it (the root gap of a T-joint before welding): two bodies, root gap = gap_mm."""
    import manifold3d

    from cad_for_ai.kernel.mesh import MeshModel

    b, w, t, g = (float(v) for v in (base_mm, web_mm, t_mm, gap_mm))
    if min(b, w, t) <= 0 or g < 0 or t >= b:
        raise CadError("E_PARAM_RANGE", "t_joint: sizes > 0, gap >= 0", "pass positive sizes", param="t_mm")
    base = MeshModel.from_manifold(
        manifold3d.Manifold.cube((b, 40.0, t)).translate((-b / 2, -20.0, 0.0)), feature="base", roles_by_normal=True
    )
    web = MeshModel.from_manifold(
        manifold3d.Manifold.cube((t, 40.0, w)).translate((-t / 2, -20.0, t + g)), feature="web", roles_by_normal=True
    )
    model = base.boolean(web, "union", feature="t_joint")
    return model, {"volume_mm3": (b * t + t * w) * 40.0, "root_gap_mm": g}


register_finding("CNC5_ACCESS", unit="mm2", doc="surface beyond all tested spindle directions")
register_finding("TURNING_PROFILE", unit="mm", doc="radial variation around a spindle section")
register_finding("TURNING_UNDERCUT", unit="mm2", doc="surface inaccessible from outside along a radial ray")
register_finding("CASTING_HOT_SPOT", unit="mm", doc="radius of a local inscribed sphere above the screening threshold")
register_finding("CASTING_WALL", unit="mm", doc="wall shortfall for the selected casting process")
register_finding("CASTING_UNDERCUT", unit="mm2", doc="surface the pattern cannot release along the pull (needs a core)")
register_finding("DMLS_WALL", unit="mm", doc="wall shortfall for metal powder-bed fusion")
register_finding("DMLS_DOWN_SKIN", unit="mm2", doc="down-facing area beyond the angular limit without nearby support")
register_finding("DMLS_BED_FIT", unit="mm", doc="build volume exceeded")
register_finding("DMLS_TRAPPED", unit="mm3", doc="metal powder in a void without an escape hole of min_escape_hole_mm")
register_finding("DMLS_ESCAPE_SMALL", unit="count", doc="an escape hole under min_escape_hole_mm (value: its width)")
register_finding("DMLS_ESCAPE_COUNT", unit="count", doc="missing usable openings in a powder cavity with an exit")
register_finding("MJF_TRAPPED", unit="mm3", doc="powder without an adequate escape path")
register_finding("MJF_ESCAPE_SMALL", unit="count", doc="escape below the minimum opening width")
register_finding("MJF_ESCAPE_COUNT", unit="count", doc="insufficient usable escape holes in a chamber")
register_finding("MJF_THIN_WALL", unit="mm", doc="wall below the MJF profile limit")
register_finding("MJF_CLEARANCE", unit="mm", doc="shortfall in component separation")
register_finding("MJF_BED_FIT", unit="mm", doc="build volume exceeded")
register_finding("MJF_THICK_SECTION", unit="mm", doc="inscribed diameter exceeds specified maximum")
register_finding("THERMOFORM_UNDERCUT", unit="mm2", doc="negative draw faces")
register_finding("WELD_GAP", unit="mm", doc="root gap above the weld limit")
register_finding("WELD_ACCESS", unit="count", doc="sampled torch envelope blocked")


@op(
    "check.dmls",
    version="1.0.0",
    accepts=("mesh", "brep"),
    returns={
        **BED_METRICS,
        "downskin_mm2": Metric("mm2", "area beyond angular limit before checking supports"),
        "layers": Metric("count", "layers sampled"),
        "overhang_deg": Metric("deg", "profile overhang limit from vertical"),
        "layer_mm": Metric("mm", "profile layer height"),
        "overhang_layers": Metric("table", "one-based layer, height and projected overhang area", shape="table"),
        "overhang_mm2": Metric("mm2", "projected area steeper than the printer's overhang limit", priority=0),
        "unsupported_downskin_mm2": Metric("mm2", "down-facing area without support", priority=0),
        "thin_wall_min_mm": Metric("mm", "thinnest wall"),
        **CAVITY_METRICS,
        # not in the short signature, which would lose the required printer
        "min_holes_per_cavity": replace(CAVITY_METRICS["min_holes_per_cavity"], priority=1),
        "trapped_powder_volume_mm3": Metric("mm3", "powder in voids without a large enough escape hole", priority=0),
        "escape_holes": Metric("count", "holes of at least min_escape_hole_mm into cavities (sealed or narrow)"),
    },
    acceptance=[
        Case(
            params={"model": "fixture:chamfer_block:angle_deg=45,segments=24", "printer": "printer:dmls_generic"},
            expect={"overhang_mm2": (0.0, 0.0)},
            derivation="a 45 deg chamfer under a 45 deg rule: exact layer offsets, as check.fdm, give overhang 0",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_PROFILE_INVALID",
        "E_KERNEL_MISMATCH",
        "E_GEOM_EMPTY",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_REF_AMBIGUOUS",
        "E_TOO_LARGE",
        "W_LOW_RESOLUTION",
        "W_ESTIMATE",
    ],
    keywords=[
        "metal powder bed fusion",
        "DMLS",
        "SLM",
        "unsupported downskin",
        "laser melting",
        "trapped metal powder",
        "escape holes",
    ],
    validated_by=[
        "tests/ops/check/test_processes.py::test_dmls",
        "tests/ops/check/test_processes.py::test_dmls_finds_powder_that_cannot_leave",
        "tests/ops/check/test_processes.py::test_dmls_takes_the_escape_hole_of_the_metal_profile",
        "tests/ops/check/test_processes.py::test_invalid_process",
    ],
    findings=[
        "DMLS_WALL",
        "DMLS_DOWN_SKIN",
        "DMLS_BED_FIT",
        "DMLS_TRAPPED",
        "DMLS_ESCAPE_SMALL",
        "DMLS_ESCAPE_COUNT",
    ],
)
def dmls(
    ctx: Ctx,
    model: MeshIn,
    printer: ProfileRef,
    supports: MeshIn | None = None,
    support_gap_mm: NonNegLength = 0.1,
) -> Result:
    """Metal powder-bed (DMLS/SLM) check: overhang, unsupported down-skin, walls, trapped powder.

    Args:
        model: the part as printed.
        printer: metal powder-bed printer profile (layer, overhang limit, minimum wall, min_escape_hole_mm).
        supports: separate support geometry placed in the same frame.
        support_gap_mm: maximum acceptable vertical distance to support.

    Notes:
        Layer offsets estimate projected overhang. Downskin area uses downward facets beyond the profile limit.
        An optional support mesh is sampled directly below these facets. The check excludes thermal and stress effects.
        A void without an escape hole of the profile's size fails. One usable hole per void is a warning.
    """
    from cad_for_ai.lib.printcheck.foundry import dmls as analyze

    return analyze(ctx, model, printer, supports, support_gap_mm)


@op(
    "check.casting",
    version="1.0.0",
    accepts=("mesh", "brep"),
    returns={
        "hot_spot_limit_mm": Metric("mm", "threshold for an inscribed radius"),
        "peaks": Metric("table", "hot spot radii and centres", shape="table"),
        "voxel_mm": Metric("mm", "distance field resolution"),
        "hot_spots": Metric("count", "local maxima of the inscribed sphere above the radius threshold", priority=0),
        "wall_min_mm": Metric("mm", "thinnest wall", priority=0),
        "area_below_draft_mm2": Metric("mm2", "area drafted below the chosen threshold against the pull"),
        "undercut_area_mm2": Metric("mm2", "surface the pattern cannot release along the pull", priority=0),
    },
    acceptance=[
        Case(
            params={"model": "fixture:cube_on_plate", "pull": "+z", "min_wall_mm": 3},
            expect={"hot_spots": (1, 0.0), "wall_min_mm": (5.0, 1e-3)},
            derivation="largest inscribed sphere: one at the 20 mm cube's centre, r 10; the plate's wall is 5",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_PROFILE_INVALID",
        "E_KERNEL_MISMATCH",
        "E_GEOM_EMPTY",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_REF_AMBIGUOUS",
        "E_TOO_LARGE",
        "W_LOW_RESOLUTION",
        "W_ESTIMATE",
    ],
    keywords=["casting draft", "hot spots", "foundry", "cast metal", "shrinkage", "pattern undercut", "core"],
    validated_by=[
        "tests/ops/check/test_processes.py::test_casting",
        "tests/ops/check/test_processes.py::test_casting_reports_what_the_pattern_cannot_release",
        "tests/ops/check/test_processes.py::test_draft_the_wrong_way_is_an_undercut",
        "tests/ops/check/test_processes.py::test_invalid_process",
    ],
    findings=["CASTING_HOT_SPOT", "CASTING_WALL", "CASTING_UNDERCUT"],
)
def casting(
    ctx: Ctx,
    model: SolidIn,
    pull: Dir3 = "+z",
    min_wall_mm: PosLength = 3,
    min_draft_deg: Angle = 1,
    hot_spot_factor: float = 1.5,
) -> Result:
    """Metal casting check: hot spots (last to solidify), the thinnest wall, draft, undercuts.

    Args:
        model: the cast part.
        pull: the pattern's pull direction.
        min_wall_mm: the thinnest wall that fills; hot spots are inscribed spheres over 1.5 x this.
        min_draft_deg: least draft of a wall, whichever way it leans. A wall that leans the wrong way is an undercut.
        hot_spot_factor: inscribed radius threshold divided by minimum wall.

    Notes:
        Hot spots are connected peaks of the voxel distance to the surface. Reported radii have grid uncertainty.
        Undercuts are a warning, because a core or a loose piece can form them.
        This geometry screen does not simulate solidification, flow or feeding.
    """
    from cad_for_ai.lib.heightmap.molding import undercut
    from cad_for_ai.lib.heightmap.visibility import direction
    from cad_for_ai.lib.printcheck.cluster import cluster_spots, findings_from
    from cad_for_ai.lib.printcheck.foundry import casting as analyze
    from cad_for_ai.lib.printcheck.sls import round_up
    from cad_for_ai.ops.check.molding import _label_ref

    result = analyze(ctx, model, pull, min_wall_mm, min_draft_deg, hot_spot_factor)
    mesh = ctx.load(model, "mesh")
    hidden = undercut(mesh, direction(pull))
    result.data["undercut_area_mm2"] = hidden.area_mm2
    result.accuracy["undercut_area_mm2"] = round_up(max(hidden.bound_mm2, 1e-6))
    result.checks.append(
        Check(
            "casting.undercut_area_mm2",
            hidden.area_mm2,
            0.0,
            unit="mm2",
            sev="warn",
            tol=0.0,
            why="the pattern does not come out along the pull without a core or a loose piece",
        )
    )
    result.findings += findings_from(
        cluster_spots(hidden.spots),
        "CASTING_UNDERCUT",
        "warn",
        namer=None,
        ref=_label_ref(mesh),
        hint="Hidden from both sides of the pull. Plan a core, change the pull or open the shape.",
    )
    return result


@op(
    "check.turning",
    version="1.0.0",
    accepts=("mesh", "brep"),
    returns={
        "axis_origin_mm": Metric("mm", "axis point", shape="vec3"),
        "axis": Metric("factor", "spindle direction", shape="vec3"),
        "radial_error_mm": Metric("mm", "maximum radius range in one ring"),
        "profile": Metric("table", "axial station, ring maximum and minimum radius, radial variation", shape="table"),
        "sampled_bands": Metric("count", "axial bands selected"),
        "turnable": Metric("bool", "the part is a solid of revolution about the axis", priority=0),
        "max_d_mm": Metric("mm", "largest diameter about the axis (the stock diameter)", priority=0),
        "undercut_area_mm2": Metric("mm2", "area a lathe tool cannot reach from outside"),
    },
    acceptance=[
        Case(
            params={"model": "fixture:stepped_shaft", "axis": "+z"},
            expect={"turnable": (True, 0.0), "max_d_mm": (20.0, 1e-3), "undercut_area_mm2": (0.0, 0.0)},
            derivation="the axisymmetric profile of d20 x 30 + d10 x 20 about z: turnable, max_d = 20",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_PROFILE_INVALID",
        "E_KERNEL_MISMATCH",
        "E_GEOM_EMPTY",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_REF_AMBIGUOUS",
        "E_TOO_LARGE",
        "W_LOW_RESOLUTION",
        "W_ESTIMATE",
    ],
    keywords=["lathe", "turn a shaft", "turning stock", "radial undercut", "rotational symmetry"],
    validated_by=[
        "tests/ops/check/test_processes.py::test_turning",
        "tests/ops/check/test_processes.py::test_invalid_process",
    ],
    findings=["TURNING_PROFILE", "TURNING_UNDERCUT"],
)
def turning(
    ctx: Ctx,
    model: SolidIn,
    axis: Dir3 = "+z",
    axis_origin_mm: Point3 = (0, 0, 0),
    tol_mm: PosLength = 0.02,
) -> Result:
    """Lathe check: is it a solid of revolution about the axis, its stock diameter, undercuts.

    Args:
        model: the part.
        axis: the spindle axis.
        axis_origin_mm: point on the spindle axis.
        tol_mm: permitted ring radius range including mesh chord error.

    Notes:
        Tests radial variation across axial profile bands, including polygon chord error.
        Undercuts use sampled radial rays. Internal boring and cutting tool envelopes are separate considerations.
    """
    from cad_for_ai.lib.heightmap.access import turning as analyze

    return analyze(ctx, model, axis, axis_origin_mm, tol_mm)


@op(
    "check.cnc5",
    version="1.0.0",
    accepts=("mesh", "brep"),
    returns={
        "machine": Metric("ref", "evaluated machine"),
        "samples": Metric("count", "number of surface samples"),
        "directions": Metric("count", "number of tested directions"),
        "machined_area_mm2": Metric("mm2", "surface area excluding bounding stock planes"),
        "boundary_area_mm2": Metric("mm2", "sampled boundary area near access transitions"),
        "tool_d_min_mm": Metric("mm", "smallest listed milling tool"),
        "setups": Metric("table", "angles that expose additional surface in test order", shape="table"),
        "inaccessible_area_mm2": Metric("mm2", "surface no tilted tool direction reaches", priority=0),
    },
    acceptance=[
        Case(
            params={"model": "fixture:t_slot", "machine": "machine:cnc_5axis_generic", "tilt_max_deg": 90},
            expect={"inaccessible_area_mm2": (0.0, 0.0)},
            derivation="a T-slot has hidden faces from -z. A 90 degree tilt provides side access.",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_PROFILE_INVALID",
        "E_KERNEL_MISMATCH",
        "E_GEOM_EMPTY",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_REF_AMBIGUOUS",
        "E_TOO_LARGE",
        "W_LOW_RESOLUTION",
        "W_ESTIMATE",
    ],
    keywords=["5 axis milling", "five axis CNC access", "tilted cutter", "spindle reach"],
    validated_by=[
        "tests/ops/check/test_processes.py::test_cnc5",
        "tests/ops/check/test_processes.py::test_invalid_process",
    ],
    findings=["CNC5_ACCESS"],
)
def cnc5(
    ctx: Ctx,
    model: SolidIn,
    machine: ProfileRef,
    tilt_max_deg: Angle = 90,
    step_deg: Angle = 15,
) -> Result:
    """5-axis milling access: surface no tool direction within tilt_max_deg reaches.

    Args:
        model: the part.
        machine: machine profile with 5 axes and its tools.
        tilt_max_deg: the largest tilt of the tool from the machine's z axis.
        step_deg: maximum tilt step and approximate sampling interval, 5 to 90 degrees.

    Notes:
        Tests line of sight along a cone of spindle directions. The original stock faces are excluded.
        Check the sampled setups and boundary area. Holder, shank and finite cutter interference require separate verification.
    """
    from cad_for_ai.lib.heightmap.access import cnc5 as analyze

    return analyze(ctx, model, machine, tilt_max_deg, step_deg)


_SEALED_MJF = Case(
    params={"model": "fixture:hollow_sphere", "printer": "printer:sls_generic_pa12"},
    expect={"trapped_powder_volume_mm3": (2144.661, 0.02), "escape_holes": (0, 0.0)},
    derivation="hollow sphere 10/8 without escape holes traps its cavity, 4/3 pi 8^3 = 2144.661 mm3",
)


@op(
    "check.mjf",
    version="1.0.0",
    accepts=("mesh", "brep"),
    returns={
        **BED_METRICS,
        **CAVITY_METRICS,
        "min_clearance_mm": Metric("mm", "gap between separate bodies, null for a single component"),
        "thick_section_max_mm": Metric("mm", "largest sampled section diameter"),
        "section_basis": Metric("enum", "basis of the largest section estimate"),
        "thick_section_at_mm": Metric("mm", "largest sampled sphere centre", shape="vec3"),
        "section_margin_mm": Metric("mm", "requested maximum minus sampled maximum"),
        "trapped_powder_volume_mm3": Metric("mm3", "powder sealed in voids without an escape hole", priority=0),
        "min_wall_mm": Metric("mm", "thinnest wall", priority=0),
        "escape_holes": Metric("count", "holes into cavities of at least the printer's minimum"),
    },
    acceptance=[_SEALED_MJF],
    examples=[
        _SEALED_MJF.example(),
        Example(
            {"model": "fixture:cube", "printer": "printer:mjf_generic_pa12", "max_section_mm": 8},
            expect={"thick_section_max_mm": (10, 0.3), "section_margin_mm": (-2, 0.3)},
            note="A 10 mm cube exceeds the requested 8 mm section limit. Review the failing section check.",
        ),
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_PROFILE_INVALID",
        "E_KERNEL_MISMATCH",
        "E_GEOM_EMPTY",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_REF_AMBIGUOUS",
        "E_TOO_LARGE",
        "W_LOW_RESOLUTION",
        "W_ESTIMATE",
    ],
    keywords=["multi jet fusion", "MJF", "powder removal", "escape holes", "PA12"],
    validated_by=[
        "tests/ops/check/test_processes.py::test_mjf",
        "tests/ops/check/test_processes.py::test_invalid_process",
    ],
    findings=[
        "MJF_TRAPPED",
        "MJF_ESCAPE_SMALL",
        "MJF_ESCAPE_COUNT",
        "MJF_THIN_WALL",
        "MJF_CLEARANCE",
        "MJF_BED_FIT",
        "MJF_THICK_SECTION",
    ],
)
def mjf(
    ctx: Ctx,
    model: MeshIn,
    printer: ProfileRef,
    required_openings: int | None = None,
    opening_loss_mm: NonNegLength = 0,
    max_section_mm: PosLength | None = None,
) -> Result:
    """Multi Jet Fusion print check: trapped powder, the thinnest wall and escape holes.

    Args:
        model: the part as printed.
        printer: powder-bed fusion printer profile (min_wall_mm, min_escape_hole_mm).
        required_openings: minimum usable outlets in each chamber. Omit for a warning below two.
        opening_loss_mm: diameter loss added to the opening limit.
        max_section_mm: largest allowed inscribed sphere diameter.

    Notes:
        Uses powder connectivity, clearance and local thickness checks per printer. SLS profiles are accepted as proxies with W_ESTIMATE.
        Use printer:mjf_generic_pa12 as a starting point and verify the actual process limits.
    """
    from cad_for_ai.ops.check.sls import analyze_powder

    profile = ctx.profile(printer)
    if profile.kind != "printer" or profile.get("process") not in ("mjf", "sls"):
        raise CadError(
            "E_PROFILE_INVALID", "a powder printer profile is required", "use printer:mjf_generic_pa12", param="printer"
        )
    if profile.get("process") == "sls":
        ctx.warn("W_ESTIMATE", "SLS profile used as a proxy for MJF. Replace it with qualified process limits.")
    if required_openings is not None and required_openings < 1:
        raise CadError(
            "E_PARAM_RANGE",
            "invalid required opening count",
            "choose at least one escape hole",
            param="required_openings",
        )
    if type(profile.get("min_clearance_mm")) not in (int, float) or not math.isfinite(profile["min_clearance_mm"]):
        raise CadError("E_PROFILE_INVALID", "invalid component clearance", "set min_clearance_mm in the powder profile")
    return analyze_powder(
        ctx, ctx.load(model, "mesh"), printer, profile, "mjf", required_openings, opening_loss_mm, max_section_mm
    )


@op(
    "check.weld",
    version="1.0.0",
    accepts=("mesh", "brep"),
    returns={
        "seams": Metric("table", "face pair, type, gap, access, sampling, location and direction", shape="table"),
        "gap_max_mm": Metric("mm", "largest root gap of the welds", priority=0),
        "access_ok": Metric("bool", "every weld can be reached by the torch", priority=0),
    },
    acceptance=[
        Case(
            params={
                "model": "fixture:t_joint",
                "welds": [{"a": "base.top", "b": "web.bottom", "type": "fillet"}],
                "max_gap_mm": 1.0,
            },
            expect={"gap_max_mm": (1.5, 1e-6), "access_ok": (True, 0.0)},
            derivation="a T-joint with a 1.5 mm root gap: measured gap 1.500 > the 1.0 mm rule (verdict fail)",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_PROFILE_INVALID",
        "E_KERNEL_MISMATCH",
        "E_GEOM_EMPTY",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_REF_AMBIGUOUS",
        "E_TOO_LARGE",
        "W_LOW_RESOLUTION",
        "W_ESTIMATE",
    ],
    keywords=["welding gap", "root gap", "torch access", "butt weld", "fillet weld"],
    validated_by=[
        "tests/ops/check/test_processes.py::test_weld",
        "tests/ops/check/test_processes.py::test_invalid_process",
    ],
    findings=["WELD_GAP", "WELD_ACCESS"],
)
def weld(
    ctx: Ctx,
    model: SolidIn,
    welds: list[dict],
    max_gap_mm: NonNegLength = 1.0,
    torch_d_mm: NonNegLength = 6,
    stand_off_mm: PosLength = 10,
) -> Result:
    """Weld preparation check: root gaps of the listed welds and torch access.

    Args:
        model: the weldment (its parts as bodies).
        welds: one dict per weld: a and b (the faces it joins) and type (fillet, butt, ...).
        max_gap_mm: the largest root gap allowed.
        torch_d_mm: screening diameter of the nozzle. Zero tests a centre ray.
        stand_off_mm: distance from seam to nozzle plane.

    Notes:
        Choose opposed flat root faces. Types fillet and lap use a 45 degree approach. Butt uses a lateral approach.
        Set side to either, both, first or last. Straight seam samples check the torch cone and nozzle rays.
    """
    from cad_for_ai.lib.heightmap.weld import weld as analyze

    return analyze(ctx, model, welds, max_gap_mm, torch_d_mm, stand_off_mm)


@op(
    "check.thermoform",
    version="1.0.0",
    accepts=("mesh", "brep"),
    returns={
        "formed_mm2": Metric("mm2", "mold skin area"),
        "blank_mm2": Metric("mm2", "supplied sheet area"),
        "fits_blank": Metric("bool", "XY part within available sheet"),
        "undercut_mm2": Metric("mm2", "down-facing surface away from base"),
        "thinnest_at_mm": Metric("mm", "centroid of estimated thinnest region", shape="vec3"),
        "uniform_thickness_ratio": Metric("ratio", "uniform thinning estimate"),
        "draw_ratio": Metric("ratio", "areal draw ratio: formed area / blank area", priority=0),
        "min_thickness_ratio": Metric("ratio", "thinnest formed wall / sheet thickness", priority=0),
    },
    acceptance=[
        Case(
            params={"model": "fixture:box:x_mm=100,y_mm=100,z_mm=50", "sheet_mm": [100, 100]},
            expect={"draw_ratio": (3.0, 1e-6)},
            derivation="a 100 x 100 x 50 box mould from a 100 x 100 blank: (100^2 + 4 x 100 x 50) / 100^2 = 3.0",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_PROFILE_INVALID",
        "E_KERNEL_MISMATCH",
        "E_GEOM_EMPTY",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_REF_AMBIGUOUS",
        "E_TOO_LARGE",
        "W_LOW_RESOLUTION",
        "W_ESTIMATE",
    ],
    keywords=["thermoforming", "vacuum forming", "draw ratio", "local thinning"],
    validated_by=[
        "tests/ops/check/test_processes.py::test_thermoform",
        "tests/ops/check/test_processes.py::test_invalid_process",
    ],
    findings=["THERMOFORM_UNDERCUT"],
)
def thermoform(ctx: Ctx, model: SolidIn, sheet_mm: Point2, draw_ratio_max: float = 3.0) -> Result:
    """Vacuum-forming check: areal draw ratio against the blank and the thinnest formed wall.

    Args:
        model: the mould (the formed shape).
        sheet_mm: the blank's size in x and y.
        draw_ratio_max: the largest areal draw ratio the sheet takes.

    Notes:
        Excludes the bottom plane. A free-edge conformal map provides a geometric thinning estimate (W_ESTIMATE).
        Check the ratio, negative draw and blank fit separately. Friction, temperature and clamping are excluded.
    """
    from cad_for_ai.lib.heightmap.forming import thermoform as analyze

    return analyze(ctx, model, sheet_mm, draw_ratio_max)
