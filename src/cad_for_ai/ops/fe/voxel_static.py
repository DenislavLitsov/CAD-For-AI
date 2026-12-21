"""fe.voxel_static: linear static FE on voxels of the model or of the printed beads (section 8.14)."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Annotated, Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_error, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Finding, Result, apply_status, check_status, derive_verdict
from cad_for_ai.core.types import EntitySel, NonNegLength, PosLength, ProfileRef, Range, Ref, ToolpathIn, Unit
from cad_for_ai.core.units import register_unit

if TYPE_CHECKING:
    import numpy as np

__all__ = ["voxel_static"]

# a length counted in voxel edges (the stress-averaging radius); registered before the op that uses it
register_unit(
    "vox", dimension="voxel edges", si_factor=1.0, strings={"vox": 1.0, "voxel": 1.0, "voxels": 1.0}, step=0.01
)
VoxRadius = Annotated[float, Unit("vox"), Range(gt=0)]

register_error(
    "E_FE_DISCONNECTED",
    exit=3,
    fix="hold every body with a fixture (print-in-place parts are separate bodies), or join the bodies",
    doc="the voxel model's bodies do not match the fixtures: a body can move freely, or bodies a voxel apart fused",
)
register_error(
    "E_FE_NOT_CONVERGED",
    exit=3,
    fix="use a coarser voxel_mm (fewer DOFs converge faster), or check that the fixtures hold every body",
    doc="the conjugate-gradient solve did not reach its tolerance within its iteration cap",
)
register_error(
    "E_FE_EQUILIBRIUM",
    exit=3,
    fix="report it with the model; try another voxel_mm",
    doc="the relative force or moment imbalance exceeds 1e-6",
)
register_error(
    "W_FE_LARGE_DISPLACEMENT",
    exit=0,
    fix="treat the deflection as qualitative: stiffen the part or lower the load until it moves under 5 %",
    doc="the part moves more than 5 % of its size: the linear (small displacement) result is not valid",
    critical=True,
    marker="large displacement",
)
register_finding(
    "FE_HOTSPOT", unit="ratio", doc="a local maximum of the utilisation (size); value and limit: its stress in MPa"
)

SolidOrAsmIn = Annotated[str, Ref(("brep", "mesh", "asm"))]

_TESTS = "tests/ops/fe/test_voxel_static.py::"
_BALANCE_LIMIT = 1e-6
_DISP_REL = 0.03  # displacement and stiffness accuracy at >= 4 voxels through an exactly voxelised section
_WALL_VOX = 4.0  # fewer voxels through the thinnest wall warn W_LOW_RESOLUTION
_BENDING = 3.0  # a bent section's stiffness goes with its thickness cubed: 3 x the thickness error
_BENDING_SUM = 4.0  # thickness^3 x width (and span^3): 4 x the sum of the thickness and extent rounding
_ROUNDING_DEADBAND = 0.005  # smaller rounding errors are within the sampling of the measures
_HELD_LOAD_WARN = 0.1  # a load with more than this share on held DOFs is named in a warning
_LARGE_DISP = 0.05  # max displacement over the largest extent above which the linear result is not valid
_PRINTED_EXTRA_MM = 0.6  # labels reach this much further in printed mode (beads end within a bead width)


@op(
    "fe.voxel_static",
    version="1.5.0",
    returns={
        "safety_factor": Metric("factor", "1 / utilisation_ratio", priority=0),
        "max_disp_mm": Metric(
            "mm", "largest displacement magnitude of a node. Read all vectors from files.field.", priority=0
        ),
        "max_disp_ratio": Metric("ratio", "largest displacement divided by the largest model extent"),
        "max_von_mises_mpa": Metric(
            "mpa",
            "largest von Mises stress (surface patches). See files.field_samples for registered node positions and values.",
            priority=0,
        ),
        "stiffness_n_per_mm": Metric("n_per_mm", "|F|^2 / (f . u): net load over the deflection along it"),
        "utilisation_ratio": Metric("ratio", "max(von Mises / yield, interlayer tension / bond strength)"),
        "max_interlayer_tension_mpa": Metric("mpa", "largest tension across print layers (sigma_zz >= 0)"),
        "reaction_balance_ratio": Metric("ratio", "residual force magnitude / sum of applied nodal force magnitudes"),
        "moment_balance_ratio": Metric("ratio", "residual moment magnitude / (force scale x largest grid span)"),
        "applied_force_n": Metric("n", "net applied force in solver coordinates", "vec3"),
        "reaction_force_n": Metric("n", "total support reaction force", "vec3"),
        "balance_origin_mm": Metric("mm", "centre of the node bounds used for both moments", "vec3"),
        "applied_moment_nmm": Metric("nmm", "net applied moment about balance_origin_mm", "vec3"),
        "reaction_moment_nmm": Metric("nmm", "net support moment about balance_origin_mm", "vec3"),
        "fixture_reactions": Metric("table", "per-support reactions, moments and shared constraints", "table", 2),
        "load_resultants": Metric("table", "per-load applied force, moment and directly supported share", "table", 2),
        "shared_fixture_dofs": Metric("count", "constrained components shared by two or more fixtures"),
        "max_point_snap_mm": Metric("mm", "largest point or vertex distance to a selected surface node"),
        "force_scale_n": Metric("n", "sum of nodal force magnitudes for normalising residuals"),
        "balance_span_mm": Metric("mm", "largest extent of the finite element node bounds"),
        "strain_energy_nmm": Metric("nmm", "elastic energy for a linear ramp from zero load"),
        "voxel_mm": Metric("mm", "actual voxel edge used for this solve"),
        "elements": Metric("count", "solid elements in the solved mesh"),
        "dofs": Metric("count", "degrees of freedom solved"),
        "iterations": Metric("count", "conjugate-gradient iterations (0: direct solve)"),
        "converged": Metric("bool", "the solve reached its tolerance", priority=0),
        "comparison_voxel_mm": Metric("mm", "actual voxel edge used for an optional coarser solve"),
        "comparison_dofs": Metric("count", "degrees of freedom solved on the coarser grid"),
        "comparison_verdict": Metric("enum", "coarser grid verdict before comparing resolutions"),
        "grid_comparison": Metric(
            "table", "coarse and fine values and relative changes using the larger magnitude", "table", 2
        ),
        "max_grid_change_ratio": Metric(
            "ratio", "largest observed relative response change between the two grids", priority=0
        ),
        "grid_sensitive_metric": Metric("str", "response with largest relative change"),
        "grid_within_tolerance": Metric("bool", "all compared response changes within the supplied limit"),
        "grid_tolerance_ratio": Metric("ratio", "requested maximum relative change, absent without a limit"),
    },
    accepts=("brep", "mesh", "asm"),
    cost="heavy",
    mem_mb=2000,
    stability="stable",
    errors=(
        "E_FE_DISCONNECTED",
        "E_FE_NOT_CONVERGED",
        "E_FE_EQUILIBRIUM",
        "E_TOO_LARGE",
        "E_PARAM_MISSING",
        "E_PARAM_RANGE",
        "E_PARAM_CONFLICT",
        "E_REF_NOT_FOUND",
        "E_TWIN_REGISTRATION",
    ),
    findings=("FE_HOTSPOT",),
    keywords=(
        "finite elements",
        "fea",
        "fem",
        "stress",
        "strength",
        "load",
        "bend",
        "deflection",
        "deform",
        "displacement",
        "flex under load",
        "deformation",
        "stiffness",
        "structural",
        "break",
        "hold",
        "safety factor",
        "layer adhesion",
        "support reactions",
        "load placement",
        "moment balance",
        "mesh refinement",
        "grid convergence",
    ),
    validated_by=(
        _TESTS + "test_axial_bar",
        _TESTS + "test_cantilever",
        _TESTS + "test_kt_hole",
        _TESTS + "test_kt_semicircular_edge_notches",
        _TESTS + "test_lame_tube_peak_converges",
        _TESTS + "test_printed_bar_along_z",
        _TESTS + "test_printed_beads_along_versus_across",
        _TESTS + "test_printed_half_overlapping_layers_series_springs",
        _TESTS + "test_printed_hollow_neck_area_ratio",
        _TESTS + "test_reactions_balance",
        "tests/ops/fe/test_supports.py::test_two_supports_match_force_and_lever_balance",
        "tests/ops/fe/test_supports.py::test_overlapping_constraints_report_ambiguous_reactions_only_once",
        "tests/ops/fe/test_supports.py::test_distant_coordinate_rejected_instead_of_snap_to_an_unrelated_corner",
        _TESTS + "test_couple_and_nearly_opposed_loads",
        _TESTS + "test_cantilever_grid_refinement_and_load_scaling",
        _TESTS + "test_two_grid_comparison_keeps_fine_field",
        _TESTS + "test_grid_change_is_separate_from_solver_convergence",
        _TESTS + "test_unfixed_body_raises_disconnected",
        _TESTS + "test_dof_cap_raises_too_large",
    ),
    examples=[
        Example(
            {
                "model": "fixture:box:x_mm=100,y_mm=10,z_mm=10",
                "material": "material:pla",
                "voxel_mm": 2.5,
                "fixtures": ["box.side[-x]"],
                "loads": [{"at": "box.side[+x]", "force_n": [0, 0, -10]}],
            },
            expect={
                "max_disp_mm": (1.143, 0.04),
                "stiffness_n_per_mm": (8.75, 0.3),
                "shared_fixture_dofs": (0, 0),
                "reaction_balance_ratio": (0, 1e-6),
                "moment_balance_ratio": (0, 1e-6),
            },
            note=(
                "For a 100 x 10 x 10 mm PLA cantilever with E = 3500 MPa and 10 N at the tip, "
                "F L^3 / (3 E I) = 1.143 mm. files.field_samples gives undeformed node positions, "
                "von Mises stress and displacement magnitudes. Use files.field for the complete solution. "
                "Sample colors cannot establish a safety margin."
            ),
        ),
        Example(
            {
                "model": "fixture:box:x_mm=20,y_mm=8,z_mm=8",
                "voxel_mm": 1,
                "compare_voxel_mm": 2,
                "grid_tolerance_ratio": 0.001,
                "fixtures": ["box.side[-x]"],
                "loads": [{"at": "box.side[+x]", "force_n": [0, 0, -10]}],
            },
            expect={"comparison_voxel_mm": (2, 1e-8), "elements": (1280, 0), "grid_within_tolerance": (False, 0)},
            note="The linear solves converge but the refinement changes a response by more than 0.1 percent.",
        ),
    ],
)
def voxel_static(
    ctx: Ctx,
    model: SolidOrAsmIn,
    fixtures: list[EntitySel | dict] = [],  # noqa: B006 - the documented signature; never mutated
    loads: list[dict] = [],  # noqa: B006 - the documented signature; never mutated
    mode: Literal["model", "printed"] = "model",
    toolpath: ToolpathIn | None = None,
    material: ProfileRef = "material:pla",
    voxel_mm: PosLength | None = None,
    infill: Literal["solid", "homogenised"] = "solid",
    avg_radius_vox: VoxRadius = 1.0,
    max_dofs: int = 1500000,
    from_intents: bool = True,
    max_snap_mm: NonNegLength | None = None,
    compare_voxel_mm: PosLength | None = None,
    grid_tolerance_ratio: Annotated[float, Unit("ratio"), Range(ge=0, le=1)] | None = None,
) -> Result:
    """Static stress, deflection and safety factor of a part on voxels (model or printed beads).

    Args:
        model: the part (assembly: refs <part>/<selector> of one part).
        fixtures: refs held in xyz, or {"at": ref, "dofs": "z"} (roller).
        loads: {"at": ref, "force_n": [x, y, z]} or {"at": ref, "pressure_mpa": p}.
        mode: model (z = print direction) or printed (toolpath beads).
        toolpath: the toolpath (mode=printed).
        material: material profile.
        voxel_mm: voxel edge (default: thinnest wall / 6).
        infill: homogenised: soft core under the printer's shells.
        avg_radius_vox: patch radius of peak stresses (voxels).
        max_dofs: DOF cap (about 1 KB each).
        from_intents: use intents when not given.
        max_snap_mm: largest point or vertex offset to a voxel surface node. Default 1.5 voxel edges, plus 0.6 mm in printed mode.
        compare_voxel_mm: optional second, coarser edge. Supply a smaller explicit voxel_mm for the primary solve.
        grid_tolerance_ratio: optional maximum allowed response change, e.g. 0.05 for five percent. Requires both grids.

    Notes:
        Estimates. Supports, point loads and sharp corners can be singular. Use cad_show for
        fixture_reactions, load_resultants and grid_comparison. Grid agreement cannot certify strength.
    """
    if grid_tolerance_ratio is not None and compare_voxel_mm is None:
        raise CadError(
            "E_PARAM_MISSING", "No comparison grid.", "Supply compare_voxel_mm and voxel_mm.", param="compare_voxel_mm"
        )
    if compare_voxel_mm is not None:
        if voxel_mm is None:
            raise CadError(
                "E_PARAM_MISSING", "No primary grid.", "Supply voxel_mm below compare_voxel_mm.", param="voxel_mm"
            )
        if compare_voxel_mm <= voxel_mm:
            raise CadError(
                "E_PARAM_RANGE",
                "The comparison must use a coarser grid.",
                "Use compare_voxel_mm > voxel_mm.",
                param="compare_voxel_mm",
            )

    def run(edge: float | None, phase: str) -> Result:
        return _solve_grid(
            ctx,
            model,
            fixtures,
            loads,
            mode,
            toolpath,
            material,
            edge,
            infill,
            avg_radius_vox,
            max_dofs,
            from_intents,
            max_snap_mm,
            phase,
        )

    if compare_voxel_mm is None:
        return run(voxel_mm, "single")
    # Finish and release the coarse system before allocating the primary
    # system. No field or raw solver arrays escape the comparison run.
    start = len(ctx.warnings)
    try:
        coarse = run(compare_voxel_mm, "coarse")
    except CadError as exc:
        if exc.param == "voxel_mm":
            exc.param = "compare_voxel_mm"
        if exc.retry and "voxel_mm" in exc.retry:
            exc.retry = {"compare_voxel_mm": exc.retry["voxel_mm"]}
        raise
    split = len(ctx.warnings)
    ctx.check_cancel()
    fine = run(voxel_mm, "fine")
    # Keep every distinct warning, including critical flags. Repeating the
    # same support/material warning twice can crowd the actual grid results
    # out of a bounded MCP response.
    secondary = ctx.warnings[start:split]
    primary = ctx.warnings[split:]
    ctx.warnings[start:split] = [
        {**warning, "msg": "Comparison grid: " + warning["msg"]} for warning in secondary if warning not in primary
    ]
    _compare_grids(ctx, coarse, fine, grid_tolerance_ratio)
    return fine


def _compare_grids(ctx: Ctx, coarse: Result, fine: Result, tolerance: float | None) -> None:
    """Keep iterative convergence, observed grid sensitivity and strength checks separate."""
    data = fine.data
    if coarse.data["voxel_mm"] <= data["voxel_mm"]:
        raise CadError(
            "E_PARAM_RANGE",
            "The two grids resolved to the same or reversed spacing.",
            "Increase compare_voxel_mm or decrease voxel_mm.",
            param="compare_voxel_mm",
        )
    rows = []
    for key in ("max_disp_mm", "max_von_mises_mpa", "strain_energy_nmm", "utilisation_ratio"):
        a, b = coarse.data[key], data[key]
        if a is None or b is None:
            continue
        scale = max(abs(a), abs(b))
        rows.append([key, a, b, abs(a - b) / scale if scale else 0.0])
    worst = max(rows, key=lambda row: row[3])
    data.update(
        comparison_voxel_mm=coarse.data["voxel_mm"],
        comparison_dofs=coarse.data["dofs"],
        comparison_verdict=coarse.verdict,
        grid_comparison={"cols": ["metric", "coarse", "fine", "change_ratio"], "rows": rows},
        max_grid_change_ratio=worst[3],
        grid_sensitive_metric=worst[0],
    )
    review = coarse.verdict in {"incomplete", "fail"} and fine.verdict not in {"fail", "incomplete"}
    if tolerance is not None:
        data["grid_tolerance_ratio"] = tolerance
        data["grid_within_tolerance"] = worst[3] <= tolerance
        review |= not data["grid_within_tolerance"]
    if review:
        ctx.warn(
            "W_LOW_RESOLUTION",
            f"Review grid change and coarse verdict ({coarse.verdict}).",
        )
        fine.verdict = derive_verdict(fine.checks, fine.findings, "incomplete")
    status = "no grid limit" if tolerance is None else "within limit" if data["grid_within_tolerance"] else "over limit"
    response = {
        "max_disp_mm": "displacement",
        "max_von_mises_mpa": "stress",
        "strain_energy_nmm": "strain energy",
        "utilisation_ratio": "utilisation",
    }[worst[0]]
    fine.summary = (
        f"{(fine.verdict or 'estimate').upper()} fine displacement {data['max_disp_mm']:.4g} mm, "
        f"{response} changed {100 * worst[3]:.3g}% ({status})"
    )


def _solve_grid(
    ctx: Ctx,
    model: SolidOrAsmIn,
    fixtures: list,
    loads: list,
    mode: str,
    toolpath: ToolpathIn | None,
    material: ProfileRef,
    voxel_mm: float | None,
    infill: str,
    avg_radius_vox: float,
    max_dofs: int,
    from_intents: bool,
    max_snap_mm: float | None,
    phase: str,
) -> Result:
    import numpy as np

    from cad_for_ai.lib.fe import boundaries
    from cad_for_ai.lib.fe import loads as fe_loads
    from cad_for_ai.lib.fe import materials as fe_mat
    from cad_for_ai.lib.fe.assemble import assemble
    from cad_for_ai.lib.fe.grid import (
        build_mesh,
        default_voxel_mm,
        estimate_dofs,
        model_grid,
        voxel_for_dofs,
        wall_rays,
    )
    from cad_for_ai.lib.fe.solve import check_size, equilibrium, max_iterations, reactions, solve

    def progress(frac: float, note: str = "") -> None:
        if phase == "single":
            ctx.progress(frac, note)
        else:
            start, width = (0, 0.3) if phase == "coarse" else (0.3, 0.7)
            ctx.progress(start + width * frac, f"{phase} grid {note}")

    cap = int(max_dofs)
    if cap < 100:
        raise CadError("E_PARAM_RANGE", f"max_dofs {max_dofs} is too small", "pass at least 100", param="max_dofs")
    if mode == "printed" and toolpath is None:
        raise CadError(
            "E_PARAM_MISSING",
            "mode=printed needs the toolpath",
            "pass toolpath=<gcode.read result or .gcode>",
            param="toolpath",
        )
    if mode == "model" and toolpath is not None:
        raise CadError(
            "E_PARAM_CONFLICT",
            "toolpath is used by mode=printed only",
            "pass mode=printed, or drop toolpath",
            param="mode",
            retry={"mode": "printed"},
        )
    if mode == "printed" and infill == "homogenised":
        raise CadError(
            "E_PARAM_CONFLICT",
            "printed mode models the printed beads themselves; infill=homogenised is for mode=model",
            "drop infill (or use mode=model)",
            param="infill",
            retry={"infill": "solid"},
        )

    prof = ctx.profile(material)
    mat = fe_mat.material_from_profile(prof, ref=material)
    if mat.assumed:
        ctx.warn("W_ESTIMATE", f"material {material}: {', '.join(mat.assumed)} assumed (not in the profile)")

    # -- the part --------------------------------------------------------------------------------------------------
    loaded = ctx.load(model)
    part_qual = None
    fixture_specs = fe_loads.parse_fixtures(fixtures)
    load_specs = fe_loads.parse_loads(loads)
    if getattr(loaded, "kind", None) == "asm":
        part_qual, mesh, fixture_specs, load_specs = _asm_part(ctx, loaded, fixture_specs, load_specs, from_intents)
    else:
        mesh = ctx.load(loaded, "mesh")
    cases: list[str] = []
    case = ""
    if from_intents and (not fixture_specs or not load_specs):
        i_fix, i_load, cases, case = fe_loads.from_intents(mesh if part_qual is None else loaded)
        if part_qual is not None:
            i_fix = [
                fe_loads.Fixture(at=_strip_part(f.at, part_qual), dofs=f.dofs)
                for f in i_fix
                if _in_part(f.at, part_qual)
            ]
            i_load = [
                fe_loads.Load(at=_strip_part(x.at, part_qual), force_n=x.force_n, pressure_mpa=x.pressure_mpa)
                for x in i_load
                if _in_part(x.at, part_qual)
            ]
        if not fixture_specs:
            fixture_specs = i_fix
        if not load_specs:
            load_specs = i_load
        if len(cases) > 1:
            ctx.warn("W_ESTIMATE", f"load case {case or '(none)'} of {cases} solved; call per case with loads=")
    if not fixture_specs:
        raise CadError(
            "E_PARAM_MISSING",
            "no fixtures: nothing holds the part",
            'pass fixtures=["<face>"] (or {"at": "<face>", "dofs": "z"}), or add fixture intents',
            param="fixtures",
        )
    if not load_specs:
        raise CadError(
            "E_PARAM_MISSING",
            "no loads",
            'pass loads=[{"at": "<face>", "force_n": [0, 0, -10]}], or add load intents',
            param="loads",
        )

    # -- voxel size ------------------------------------------------------------------------------------------------
    volume, area = float(mesh.volume_mm3()), float(mesh.area_mm2())
    rays = wall_rays(mesh)
    (x0, y0, z0), (x1, y1, z1) = mesh.bbox()
    extent = np.array([x1 - x0, y1 - y0, z1 - z0], dtype=np.float64)
    wall = rays.min_wall_mm(float(extent[extent > 0].min()) if (extent > 0).any() else 1.0)
    bodies = mesh.decompose() if mesh.bodies() > 1 else []
    gap = _smallest_gap(bodies, wall / 3.0)
    explicit_v = voxel_mm is not None
    layer_mm = None
    if mode == "printed":
        layer_mm = _layer_height(ctx.load(toolpath, "toolpath"))
    why = "given"
    if explicit_v:
        v = float(voxel_mm)  # type: ignore[arg-type]
    else:
        v, _, why = default_voxel_mm(mesh, cap, wall_mm=wall, gap_mm=gap)
        if layer_mm is not None and v > layer_mm / 2.0:
            v = layer_mm / 2.0
            if estimate_dofs(volume, area, v) > 0.9 * cap:  # the DOF cap wins over the layer (W_LOW_RESOLUTION)
                v, why = voxel_for_dofs(volume, area, 0.9 * cap), "dofs"
    est = estimate_dofs(volume, area, v)
    # early, before voxelising or calling gcode.voxelize (the estimate is rough: 25 % slack)
    check_size(est, cap, v, _round_up(voxel_for_dofs(volume, area, 0.9 * cap)), estimated=True, slack=1.25)
    progress(0.05, f"voxel {v:g} mm")

    # -- grid and mesh -----------------------------------------------------------------------------------------------
    grid = None
    fem = None
    for _attempt in range(4):
        grid = _printed_grid(ctx, model, toolpath, v) if mode == "printed" else model_grid(mesh, v, progress=progress)
        if infill == "homogenised":
            _homogenise(ctx, grid)
        fem = build_mesh(grid, split_layers=(mode == "printed"))
        if fem.dofs <= cap or explicit_v:
            break
        scale = fem.dofs / max(1, estimate_dofs(volume, area, float(grid.voxel_mm)))
        v = voxel_for_dofs(volume, area, 0.9 * cap, scale=scale)
        if layer_mm is None and wall / v >= 1.0:  # whole voxels through the thinnest wall, coarser
            v = wall / math.floor(wall / v + 1e-9)
        why = "dofs"
    assert grid is not None and fem is not None
    retry_v = voxel_for_dofs(volume, area, 0.9 * cap, scale=fem.dofs / max(1, estimate_dofs(volume, area, v)))
    v = float(grid.voxel_mm)
    check_size(fem.dofs, cap, v, _round_up(retry_v))
    if mode == "printed" and layer_mm is not None and v > layer_mm / 2.0 + 1e-9:
        ctx.warn("W_LOW_RESOLUTION", f"voxel_mm {v:.4g} is over half the layer height {layer_mm:g} mm: beads blur")

    # -- bodies, loads and fixtures on the voxels ----------------------------------------------------------------------
    from cad_for_ai.lib.fe.grid import body_voxels

    body_vox = body_voxels(bodies, grid) if bodies else None
    if body_vox is not None and mode == "model":  # printed: the beads themselves decide what is joined
        _check_fused(fem, body_vox, bodies, mesh, v)
    d_max = 1.5 * v + (_PRINTED_EXTRA_MM if mode == "printed" else 0.0)
    index = fe_loads.surface_index(mesh, v / 2.0)
    fem, quads, labels, fix_targets, load_targets, dropped = _place(
        ctx, fem, grid, mesh, index, d_max, fixture_specs, load_specs, body_vox
    )
    limit = d_max if max_snap_mm is None else float(max_snap_mm)
    offsets = [
        boundaries.validate_snaps([t for t, _ in targets], param, limit)
        for targets, param in ((fix_targets, "fixtures"), (load_targets, "loads"))
    ]
    snap = max((x for x in offsets if x is not None), default=None)
    if snap is not None and snap > d_max:
        ctx.warn("W_ESTIMATE", f"A boundary point moved {snap:.6g} mm to the grid. Check the reported node before use.")
    fixed = fe_loads.apply_fixtures(fem, fix_targets)
    frame = boundaries.grid_frame(fem.node_xyz)
    f, applied = _load_vector(ctx, fem, quads, load_targets, fixed, part_qual, frame[0])
    _check_bodies(fem, fixed, f, labels, quads, mesh)
    if dropped:
        ctx.warn("W_ESTIMATE", f"{dropped} unloaded, unheld voxel islands (< 1 % of the volume) left out")

    # -- solve ---------------------------------------------------------------------------------------------------------
    ops_list = _element_ops(mat, mode, grid)
    progress(0.25, f"assembling {fem.dofs} dofs")
    k = assemble(fem.conn, fem.elem_mat, [o.ke for o in ops_list], fem.n_nodes, v)
    ctx.check_cancel()
    sol = solve(k, f, fixed, progress=progress)
    if not sol.converged:
        raise CadError(
            "E_FE_NOT_CONVERGED",
            f"CG reached relative residual {sol.residual_rel:.2e} (target 1e-08) after {sol.iterations} iterations "
            f"on {fem.dofs} DOFs: slender parts converge slowly",
            "use a coarser voxel_mm (or a lower max_dofs); check that every body is held",
            param="voxel_mm",
            retry={"voxel_mm": _round_up(1.5 * v)},
        )
    iterations = sol.iterations
    react = reactions(k, sol.u, f, fixed)
    balance = equilibrium(fem.node_xyz, f, react, frame=frame)
    if balance.worst > _BALANCE_LIMIT and sol.method == "pcg":
        # polish from the converged result; its own convergence does not matter, the balance does
        sol = solve(k, f, fixed, rtol=1e-11, x0=sol.u, max_iter=max(500, max_iterations(fem.dofs) // 5))
        iterations += sol.iterations
        react = reactions(k, sol.u, f, fixed)
        balance = equilibrium(fem.node_xyz, f, react, frame=frame)
    if balance.worst > _BALANCE_LIMIT:
        raise CadError(
            "E_FE_EQUILIBRIUM",
            f"force imbalance {balance.force_error:.2e}, moment imbalance {balance.moment_error:.2e} "
            f"(limit {_BALANCE_LIMIT:g})",
            "report it with the model; try another voxel_mm",
        )
    progress(0.9, "stresses")

    # -- results -------------------------------------------------------------------------------------------------------
    reactions_table, shared_dofs = boundaries.supports(
        fix_targets, [_qualify(t.ref, part_qual) or t.ref for t, _ in fix_targets], fem.node_xyz, react, balance.origin
    )
    return _results(
        ctx,
        comparison=phase == "coarse",
        source=loaded,
        registered=mode == "model" or isinstance(model, str),
        mesh=mesh,
        mat=mat,
        mode=mode,
        fem=fem,
        grid=grid,
        quads=quads,
        labels=labels,
        ops_list=ops_list,
        u=sol.u,
        f=f,
        fixed=fixed,
        react=react,
        balance=balance,
        reactions_table=reactions_table,
        shared_dofs=shared_dofs,
        snap=snap,
        applied=applied,
        iterations=iterations,
        avg_radius_vox=float(avg_radius_vox),
        wall=wall,
        rays=rays,
        volume=volume,
        extent=extent,
        why=why,
        part_qual=part_qual,
        case=case,
        fix_targets=fix_targets,
        load_targets=load_targets,
        index=index,
    )


# ---------------------------------------------------------------------------------------------------------------------
# helpers


def _round_up(x: float) -> float:
    """Up to 3 significant digits (a retry voxel that still fits)."""
    if x <= 0 or not math.isfinite(x):
        return x
    k = 2 - math.floor(math.log10(x))
    return math.ceil(x * 10**k) / 10**k


def _round_down(x: float) -> float:
    """Down to 3 significant digits (a retry voxel that still resolves)."""
    if x <= 0 or not math.isfinite(x):
        return x
    k = 2 - math.floor(math.log10(x))
    return math.floor(x * 10**k) / 10**k


def _strip_part(ref: str, part: str) -> str:
    text = ref.split("::", 1)[-1]
    if text == part:
        return "all"
    if text.startswith(part + "/"):
        return text[len(part) + 1 :] or "all"
    return text


def _in_part(ref: str, part: str) -> bool:
    text = ref.split("::", 1)[-1]
    return text == part or text.startswith(part + "/")


def _ref_part(ref: str, parts: Any) -> str | None:
    text = ref.split("::", 1)[-1]
    if text in parts:
        return text
    head, sep, _ = text.partition("/")
    if sep and head in parts:
        return head
    return None


def _asm_part(ctx: Ctx, asm: Any, fixtures: list[Any], loads: list[Any], from_intents: bool) -> tuple[Any, ...]:
    """The one part every ref names (<part>/<selector>), placed at the assembly's home pose, and the refs local to it."""
    import numpy as np

    from cad_for_ai.lib.fe.loads import Fixture, Load

    parts = list(asm.parts)
    refs = [x.at for x in fixtures] + [x.at for x in loads]
    if not refs and from_intents:
        refs = [t for it in getattr(asm, "intents", ()) if it.kind in ("fixture", "load") for t in it.targets]
    named = {_ref_part(r, parts) for r in refs}
    if None in named or len(named) != 1:
        raise CadError(
            "E_PARAM_TYPE",
            "with an assembly as model, every fixture and load names the same part: <part>/<selector>",
            "qualify the refs with one part, e.g. 'lid/hinge1.pin', or pass that part as model",
            param="fixtures",
            allowed=parts[:20],
        )
    (part,) = named
    assert part is not None
    placed = ctx.load(asm.part_model(part), "mesh").transform(np.asarray(asm.pose({})[part], dtype=np.float64))
    fix_local = [Fixture(at=_strip_part(x.at, part), dofs=x.dofs) for x in fixtures]
    load_local = [Load(at=_strip_part(x.at, part), force_n=x.force_n, pressure_mpa=x.pressure_mpa) for x in loads]
    return part, placed, fix_local, load_local


def _layer_height(tp: Any) -> float | None:
    from cad_for_ai.kernel.layers import LayerPlan

    try:
        return float(LayerPlan.from_toolpath(tp).height_mm)
    except (ValueError, KeyError):
        return None


def _smallest_gap(bodies: list[Any], search_mm: float) -> float | None:
    """The smallest gap between two bodies when it is under search_mm and not a touch (None otherwise)."""
    if len(bodies) < 2:
        return None
    from cad_for_ai.lib.fe.grid import body_gaps

    gaps = [g for _, _, g in body_gaps(bodies, search_mm) if g > 1e-6]
    return min(gaps) if gaps else None


def _check_fused(fem: Any, body_vox: np.ndarray, bodies: list[Any], mesh: Any, v: float) -> None:
    """E_FE_DISCONNECTED when separate bodies of the model (a gap between them) became one voxel body: closer than
    a voxel, they would carry load across the gap."""
    import numpy as np

    ijk = fem.elem_ijk
    owner = body_vox[ijk[:, 0], ijk[:, 1], ijk[:, 2]]
    ok = owner >= 0
    if not ok.any():
        return
    pairs = np.unique(np.column_stack([fem.comp[ok], owner[ok]]), axis=0)
    comp_ids, counts = np.unique(pairs[:, 0], return_counts=True)
    for c in comp_ids[counts > 1]:
        members = pairs[pairs[:, 0] == c, 1]
        for a_i, a in enumerate(members):
            for b in members[a_i + 1 :]:
                gap = float(bodies[int(a)].min_gap(bodies[int(b)], 3.0 * v))
                if gap <= 1e-6:
                    continue  # touching bodies are one part
                names = [_body_label(bodies[int(x)]) for x in (a, b)]
                retry = _round_down(gap / 2.0)
                raise CadError(
                    "E_FE_DISCONNECTED",
                    f"bodies {int(a) + 1} ({names[0]}) and {int(b) + 1} ({names[1]}) are {gap:.3g} mm apart, closer "
                    f"than voxel_mm {v:.4g}: the voxels join them and would carry load across the gap",
                    f"use voxel_mm <= {retry:g} (half the gap), or solve one body as the model",
                    param="voxel_mm",
                    retry={"voxel_mm": retry},
                    candidates=[
                        {"body": int(x) + 1, "faces": names[i], "gap_mm": round(gap, 4)} for i, x in enumerate((a, b))
                    ],
                )


def _body_label(body: Any) -> str:
    """'<feature>.*' of the most common face feature of a body (its face names), else 'unnamed'."""
    import numpy as np

    names = [str(n) for n in body.names.names()]
    if not names:
        return "unnamed"
    feats = [n.split(".", 1)[0] for n in names]
    vals, counts = np.unique(feats, return_counts=True)
    return f"{vals[np.argmax(counts)]}.*"


def _printed_grid(ctx: Ctx, model: Any, toolpath: Any, v: float) -> Any:
    """The FE grid from gcode.voxelize (region <model>::all registers the beads to the model frame)."""
    import numpy as np

    from cad_for_ai.lib.fe.grid import FeGrid
    from cad_for_ai.lib.fe.materials import DIR_BINS

    params: dict[str, Any] = {"toolpath": toolpath, "voxel_mm": v}
    if isinstance(model, str):
        params["region"] = f"{model}::all"
    else:
        ctx.warn("W_ESTIMATE", "the model is not a ref: printed voxels are used in the toolpath's recorded frame")
    try:
        res = ctx.call("gcode.voxelize", **params)
    except CadError as exc:
        # the nested op's parameter names are not this op's: report them as toolpath (voxel_mm stays)
        raise CadError(
            exc.code,
            exc.msg,
            exc.fix,
            param="voxel_mm" if exc.param == "voxel_mm" else "toolpath",
            retry={"voxel_mm": exc.retry["voxel_mm"]} if exc.retry and "voxel_mm" in exc.retry else None,
            did_you_mean=exc.did_you_mean,
            allowed=exc.allowed,
            candidates=exc.candidates,
            log=exc.log,
        ) from exc
    vox = (getattr(res, "raw", None) or {}).get("voxels")
    if vox is None:
        path = (getattr(res, "files", None) or {}).get("voxels")
        if not path:
            raise CadError(
                "E_INTERNAL", "gcode.voxelize returned no voxels", "report it: gcode.voxelize must return files.voxels"
            )
        vox = _read_npz(ctx, path)
    occ = np.asarray(_attr(vox, "occ"), dtype=bool)
    dir_bin = np.asarray(_attr(vox, "dir_bin"))
    mat = np.where(occ & (dir_bin < DIR_BINS), dir_bin, 0).astype(np.uint8)
    z_layer = _attr(vox, "z_layer")
    return FeGrid(
        origin_mm=np.asarray(_attr(vox, "origin_mm"), dtype=np.float64).reshape(3),
        voxel_mm=float(np.asarray(_attr(vox, "voxel_mm"))),
        occ=occ,
        mat=mat,
        z_layer=None if z_layer is None else np.asarray(z_layer, dtype=np.int64),
        frame=str(np.asarray(_attr(vox, "frame", "model"))),
    )


def _attr(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _read_npz(ctx: Ctx, path: str) -> dict[str, Any]:
    from pathlib import Path

    import numpy as np

    p = Path(path)
    if not p.is_absolute():
        p = Path(ctx.workspace.root) / p
    with np.load(p, allow_pickle=False) as z:
        return {k: z[k] for k in z.files}


def _homogenise(ctx: Ctx, grid: Any) -> None:
    """Material 1 (homogenised infill) for voxels deeper than the default printer's shells; material 0 the shells."""
    import numpy as np

    from cad_for_ai.lib.fe.grid import shell_core

    printer = ctx.profile(str(ctx.settings.defaults.get("printer", "printer:fdm_generic_0.4")))
    walls = int(_prof(printer, "walls", 2))
    outer = float(_prof(printer, "line_width_mm.outer", 0.42))
    inner = float(_prof(printer, "line_width_mm.inner", 0.45))
    shell_xy = outer + max(0, walls - 1) * inner
    layer = float(_prof(printer, "layer_mm", 0.2))
    shell_z = max(int(_prof(printer, "top_layers", 4)), int(_prof(printer, "bottom_layers", 4))) * layer
    core = shell_core(grid.occ, grid.voxel_mm, shell_xy, shell_z)
    grid.mat = np.where(core, 1, 0).astype(np.uint8)
    grid.infill_ratio = float(_prof(printer, "infill.density_ratio", 0.15))
    ctx.warn(
        "W_ESTIMATE",
        f"infill homogenised: core under {shell_xy:.3g} mm walls and {shell_z:.3g} mm top/bottom at "
        f"{grid.infill_ratio:g} x stiffness and strength",
    )


def _prof(profile: Any, key: str, default: Any) -> Any:
    try:
        value = profile[key]
    except (KeyError, TypeError, CadError):
        return default
    return default if value is None else value


def _element_ops(mat: Any, mode: str, grid: Any) -> list[Any]:
    from cad_for_ai.lib.fe import materials as fe_mat
    from cad_for_ai.lib.fe.elements import hex_ops

    if mode == "printed":
        base = fe_mat.orthotropic_d(
            mat.e_mpa, mat.e_mpa * mat.e_across_ratio, mat.e_mpa * mat.e_z_ratio, mat.poisson_ratio
        )
        return [
            hex_ops(fe_mat.rotate_d(base, fe_mat.rotation_z(fe_mat.bin_angle_deg(b)))) for b in range(fe_mat.DIR_BINS)
        ]
    d = fe_mat.isotropic_d(mat.e_mpa, mat.poisson_ratio)
    out = [hex_ops(d)]
    ratio = getattr(grid, "infill_ratio", None)
    if ratio is not None:
        out.append(hex_ops(d * float(ratio)))
    return out


def _select(ctx: Ctx, at: str, mesh: Any, param: str) -> Any:
    """ctx.entities on the solved mesh; reference errors name the parameter that holds the ref."""
    try:
        return ctx.entities(at, model=mesh)
    except CadError as exc:
        if exc.param not in (None, "model"):
            raise
        raise CadError(
            exc.code,
            f"{param}: {exc.msg}",
            exc.fix,
            param=param,
            did_you_mean=exc.did_you_mean,
            allowed=exc.allowed,
            candidates=exc.candidates,
            log=exc.log,
        ) from exc


def _place(
    ctx: Ctx,
    fem: Any,
    grid: Any,
    mesh: Any,
    index: Any,
    d_max: float,
    fixture_specs: list[Any],
    load_specs: list[Any],
    body_vox: np.ndarray | None,
) -> tuple[Any, ...]:
    """Quads, labels and targets; unloaded, unheld debris bodies (< 1 % of the voxels) are removed once."""
    import numpy as np

    from cad_for_ai.lib.fe import loads as fe_loads
    from cad_for_ai.lib.fe.grid import build_mesh, exposed_quads

    selections: dict[tuple[str, str], Any] = {}
    for param, specs in (("fixtures", fixture_specs), ("loads", load_specs)):
        for s in specs:
            if (param, s.at) not in selections:
                selections[(param, s.at)] = _select(ctx, s.at, mesh, param)
    dropped = 0
    for _ in range(2):
        quads = exposed_quads(fem)
        labels = fe_loads.label_quads(quads, index, d_max, on_surface=fem.grid.z_layer is None)
        surface_nodes = np.unique(quads.nodes.reshape(-1))
        on = (fem, quads, labels, surface_nodes, mesh)
        fix_targets = [(_target(selections, "fixtures", s.at, on, body_vox), s.dofs) for s in fixture_specs]
        load_targets = [(_target(selections, "loads", s.at, on, body_vox), s) for s in load_specs]
        touched = np.zeros(fem.n_comp, dtype=bool)
        node_comp = np.zeros(fem.n_nodes, dtype=np.int64)
        node_comp[fem.conn.reshape(-1)] = np.repeat(fem.comp, 8)
        for t, _ in [*fix_targets, *load_targets]:
            touched[node_comp[t.nodes]] = True
        sizes = np.bincount(fem.comp, minlength=fem.n_comp)
        debris = (~touched) & (sizes < 0.01 * fem.n_el)
        if not debris.any() or dropped:
            return fem, quads, labels, fix_targets, load_targets, dropped
        drop_el = debris[fem.comp]
        ijk = fem.elem_ijk[drop_el]
        grid.occ[ijk[:, 0], ijk[:, 1], ijk[:, 2]] = False
        dropped = int(debris.sum())
        fem = build_mesh(grid, split_layers=fem.interfaces > 0)
    return fem, quads, labels, fix_targets, load_targets, dropped


def _target(selections: dict, param: str, at: str, on: tuple, body_vox: np.ndarray | None) -> Any:
    from cad_for_ai.lib.fe import loads as fe_loads

    fem, quads, labels, surface_nodes, mesh = on
    return fe_loads.resolve_target(
        at, selections[(param, at)], fem, quads, labels, surface_nodes, mesh, body_vox=body_vox, param=param
    )


def _load_vector(
    ctx: Ctx, fem: Any, quads: Any, load_targets: list[Any], fixed: np.ndarray, part: str | None, origin: np.ndarray
) -> tuple[np.ndarray, dict]:
    """The load vector; E_PARAM_RANGE for zero loads, E_PARAM_CONFLICT when every load acts on held DOFs, and a
    warning naming each load with more than 10 % of it on held DOFs (the supports take that part directly)."""
    import numpy as np

    from cad_for_ai.lib.fe import boundaries
    from cad_for_ai.lib.fe.loads import load_vector

    f = np.zeros(fem.dofs)
    rows = []
    held_share: list[tuple[int, str, float]] = []
    for i, (t, load) in enumerate(load_targets):
        fi = load_vector(fem, quads, t, load)
        total = float(np.abs(fi).sum())
        share = float(np.abs(fi[fixed]).sum()) / total if total > 0 else None
        if share is not None:
            held_share.append((i, t.ref, share))
        rows.append(boundaries.applied_row(i, _qualify(t.ref, part) or t.ref, t, fem.node_xyz, fi, origin, share))
        f += fi
    total = float(np.abs(f).sum())
    if total == 0.0:
        raise CadError(
            "E_PARAM_RANGE",
            "the loads are all zero: nothing to solve",
            'give a non-zero force_n or pressure_mpa, e.g. {"at": "<face>", "force_n": [0, 0, -10]}',
            param="loads",
        )
    if float(np.abs(f[~fixed]).sum()) <= 1e-9 * total:
        refs = ", ".join(dict.fromkeys(r for _, r, _ in held_share))
        raise CadError(
            "E_PARAM_CONFLICT",
            f"every load acts on held DOFs ({refs}): the supports take it all and nothing deforms",
            "load faces that are not held by a fixture",
            param="loads",
        )
    for i, ref, share in held_share:
        if share > _HELD_LOAD_WARN:
            ctx.warn(
                "W_ESTIMATE", f"loads[{i}] ({ref}): {100 * share:.0f} % of it acts on held DOFs (the supports take it)"
            )
    return f, boundaries.load_table(rows)


_FREE = ("translation along x", "translation along y", "translation along z")


def _check_bodies(fem: Any, fixed: np.ndarray, f: np.ndarray, labels: np.ndarray, quads: Any, mesh: Any) -> None:
    """E_FE_DISCONNECTED for every body whose fixtures leave a rigid-body motion free (none, a point, a line or a
    roller in one direction), naming the bodies and their free motions."""
    import numpy as np

    node_comp = np.zeros(fem.n_nodes, dtype=np.int64)
    node_comp[fem.conn.reshape(-1)] = np.repeat(fem.comp, 8)
    fixed3 = fixed.reshape(-1, 3)
    bad: list[dict[str, Any]] = []
    order = np.argsort(node_comp, kind="stable")
    cuts = np.searchsorted(node_comp[order], np.arange(fem.n_comp + 1))
    el_order = np.argsort(fem.comp, kind="stable")
    el_cuts = np.searchsorted(fem.comp[el_order], np.arange(fem.n_comp + 1))
    for c in range(fem.n_comp):
        nodes = order[cuts[c] : cuts[c + 1]]
        if len(nodes) == 0:
            continue
        xyz = fem.node_xyz[nodes]
        ctr = xyz.mean(axis=0)
        scale = float(np.linalg.norm(xyz.max(axis=0) - xyz.min(axis=0))) or 1.0
        d = (xyz - ctr) / scale
        rows = []
        for a in range(3):
            sel = fixed3[nodes, a]
            if not sel.any():
                continue
            da = d[sel]
            r = np.zeros((len(da), 6))
            r[:, a] = 1.0
            # rotations about x, y, z: (w x d)_a
            for w in range(3):
                e = np.zeros(3)
                e[w] = 1.0
                r[:, 3 + w] = np.cross(e, da)[:, a]
            rows.append(r)
        gram = np.concatenate(rows).T @ np.concatenate(rows) if rows else np.zeros((6, 6))
        ev, vec = np.linalg.eigh(gram)
        free = ev <= 1e-9 * max(float(ev.max()), 1e-300)
        held = int((~free).sum())
        if held < 6:
            el = el_order[el_cuts[c] : el_cuts[c + 1]]
            q = np.flatnonzero(np.isin(quads.elem, el))
            name = _body_name(labels[q], mesh)
            vol = len(el) * fem.grid.voxel_mm**3
            loaded = bool(np.abs(f.reshape(-1, 3)[nodes]).sum() > 0)
            motions = _free_motions(vec[:, free]) if held else ["every motion"]
            bad.append(
                {
                    "body": c + 1,
                    "ref": name,
                    "faces": name.split(".", 1)[0] + ".*" if "." in name else name,
                    "volume_mm3": round(vol, 3),
                    "at_mm": [round(float(x), 3) for x in ctr],
                    "held_dofs": held,
                    "free": ", ".join(motions),
                    "loaded": loaded,
                }
            )
    if bad:
        names = "; ".join(
            f"the body of the {b['faces']} faces ({b['volume_mm3']:g} mm3, most of it {b['ref']}): "
            f"{b['held_dofs']}/6 rigid motions held, free: {b['free']}"
            for b in bad[:3]
        )
        raise CadError(
            "E_FE_DISCONNECTED",
            f"{len(bad)} of {fem.n_comp} bodies can move freely: {names}",
            "hold every body with a fixture that stops all 6 rigid motions (a face, or points off one line; "
            "print-in-place parts are separate bodies), or join them",
            param="fixtures",
            candidates=bad[:5],
        )


def _free_motions(vectors: np.ndarray) -> list[str]:
    """Words for the free rigid motions (columns of 6-vectors: translations x y z, rotations about x y z)."""
    import numpy as np

    out = []
    for col in np.asarray(vectors).T:
        k = int(np.argmax(np.abs(col)))
        if k < 3:
            out.append(_FREE[k])
        else:
            out.append(f"rotation about {'xyz'[k - 3]}")
    return list(dict.fromkeys(out))


def _body_name(labels: np.ndarray, mesh: Any) -> str:
    import numpy as np

    lab = labels[labels >= 0]
    if len(lab) == 0:
        return "body"
    vals, counts = np.unique(lab, return_counts=True)
    name = mesh.names.name(int(vals[np.argmax(counts)]))
    return str(name) if name else f"face:{int(vals[np.argmax(counts)])}"


# ---------------------------------------------------------------------------------------------------------------------
# results


def _results(ctx: Ctx, **kw: Any) -> Result:
    import numpy as np

    from cad_for_ai.lib.fe import loads as fe_loads
    from cad_for_ai.lib.fe import recover

    mesh, mat, mode, fem, grid = kw["mesh"], kw["mat"], kw["mode"], kw["fem"], kw["grid"]
    quads, labels, ops_list, u, f = kw["quads"], kw["labels"], kw["ops_list"], kw["u"], kw["f"]
    v = float(grid.voxel_mm)
    u3 = u.reshape(-1, 3)
    disp = np.linalg.norm(u3, axis=1)
    max_disp = float(disp.max()) if len(disp) else 0.0
    stiff = recover.stiffness(f, u)
    cen, cor = recover.element_stresses(fem, ops_list, u)
    nod = recover.nodal_stresses(fem, cor)
    k_vox = float(kw["avg_radius_vox"])
    face_rho = _face_patch_radii(mesh, kw["index"], quads, labels, recover.von_mises(nod), fem.node_xyz, v)
    sig, szz_s = recover.patch_stresses(fem, quads, labels, nod, k_vox, face_rho)
    vm = recover.von_mises(sig)
    node_scale, yield_lim = _yield_limits(fem, grid, mat)
    util_vm = vm / yield_lim
    szz = np.maximum(szz_s, 0.0)
    inter_nodes = _interlayer_nodes(fem, grid, mode)
    bond = mat.bond_mpa
    tension = szz[inter_nodes] if inter_nodes is not None else szz
    max_tension = float(tension.max()) if len(tension) else 0.0
    util_il = np.zeros(fem.n_nodes)
    if bond is not None and bond > 0:
        mask = np.zeros(fem.n_nodes, dtype=bool)
        if inter_nodes is None:
            mask[:] = True
        else:
            mask[inter_nodes] = True
        util_il = np.where(mask, szz / (bond * node_scale), 0.0)
    util = np.maximum(util_vm, util_il)
    is_il = util_il > util_vm
    stress = np.where(is_il, szz, vm)
    limit = np.where(is_il, (bond or 1.0) * node_scale, yield_lim)
    utilisation = float(util.max()) if len(util) else 0.0
    safety = 1.0 / utilisation if utilisation > 0 else None

    # -- hotspots, their resolution and singular places ------------------------------------------------------------
    clamp = fe_loads.clamp_nodes(quads, kw["fix_targets"], fem.n_nodes)
    point_nodes = [t.nodes for t, _ in kw["load_targets"] if t.concentrated]
    concentrated = np.unique(np.concatenate(point_nodes)) if point_nodes else np.zeros(0, dtype=np.int64)
    quad_tree = None
    if len(quads.elem):
        from scipy.spatial import cKDTree

        quad_tree = cKDTree(quads.center)
    spots = (
        recover.hotspots(fem.node_xyz, util, stress, limit, is_il, spacing_mm=max(2.0, 3.0 * v))
        if utilisation > 0
        else []
    )
    stress_rel = recover.BANDS[0][1]
    vox_per_r = math.inf
    main_ref = None
    main_reason = None
    sens: float | None = None
    findings: list[Finding] = []
    for i, group in enumerate(recover.group_hotspots(spots)[:3]):
        sp = group[0]
        at = np.asarray(sp.at_mm)
        ref, radius = _spot_face(at, quad_tree, labels, mesh, kw["index"], v)
        reason = _singular_reason(at, sp, fem, grid, mode, clamp, concentrated, kw["index"], v, k_vox)
        band = recover.SINGULAR_BAND if reason else recover.band_for((radius / v) if radius else math.inf)
        if i == 0:
            main_ref, main_reason, stress_rel = ref, reason, band
            vox_per_r = (radius / v) if radius is not None else math.inf
            sens = _sensitivity(fem, quads, labels, nod, k_vox, face_rho, sp.node, float(vm[sp.node]), v)
            if reason:
                ctx.warn(
                    "W_LOW_RESOLUTION",
                    f"the peak at {_qualify(ref, kw['part_qual']) or 'the hotspot'} sits at {reason}: singular, it "
                    "grows as voxel_mm shrinks (stress_rel 0.5); compare variants at one voxel_mm",
                )
            elif radius is not None and vox_per_r < recover.LOW_RESOLUTION_VOX * recover.BAND_SLACK:
                ctx.warn(
                    "W_LOW_RESOLUTION",
                    f"hotspot radius {radius:.3g} mm spans {vox_per_r:.1f} voxels (< 4): use voxel_mm <= {radius / 8:.3g}",
                )
        sev = _hotspot_sev(sp.utilisation, band + mat.uncertainty_ratio)
        what = "interlayer tension" if sp.interlayer else "von Mises"
        hint = f"{what} {sp.stress_mpa:.3g} of {sp.limit_mpa:.3g} MPa"
        if reason:
            hint += f"; {reason}: depends on voxel_mm"
        pts = np.asarray([g.at_mm for g in group], dtype=np.float64)
        extent = None
        if len(group) > 1:
            lo, hi = pts.min(axis=0), pts.max(axis=0)
            extent = tuple(round(float(x), 4) for x in (*lo, *hi))
        findings.append(
            Finding(
                "FE_HOTSPOT",
                sev,  # type: ignore[arg-type]
                at=tuple(round(float(x), 4) for x in sp.at_mm),  # type: ignore[arg-type]
                extent=extent,  # type: ignore[arg-type]
                count=len(group),
                size=sp.utilisation,
                value=sp.stress_mpa,
                limit=sp.limit_mpa,
                unit="mpa",
                ref=_qualify(ref, kw["part_qual"]),
                hint=hint[:100],
            )
        )

    # -- accuracy of the displacements --------------------------------------------------------------------------------
    rel = _displacement_rel(ctx, kw, fem, grid, mode, mat, max_disp, v)
    est_note = f"voxel FE: compare variants; material spread {mat.uncertainty_ratio:g}"
    if mode == "model" and bond is not None:
        est_note += "; model z taken as the print direction (interlayer term)"
    ctx.warn("W_ESTIMATE", est_note)
    displacement_ratio = max_disp / float(kw["extent"].max())
    large_displacement = displacement_ratio > _LARGE_DISP
    if large_displacement:
        ctx.warn(
            "W_FE_LARGE_DISPLACEMENT",
            f"max displacement {max_disp:.4g} mm is over 5 % of the part's size {float(kw['extent'].max()):.4g} mm: "
            "the linear result is not valid",
        )

    # -- check, verdict, summary ----------------------------------------------------------------------------------
    react = kw["react"]
    checks = []
    if safety is not None:
        checks.append(
            Check(
                "fe.safety_factor",
                safety,
                1.0,
                ">=",
                unit="factor",
                tol=safety * (stress_rel + mat.uncertainty_ratio),
                near_policy="fail",
                why="1 / utilisation; tolerance from accuracy.stress_rel and the material's uncertainty_ratio",
            )
        )
    for c in checks:
        apply_status(c)
    verdict = derive_verdict(checks, findings, "incomplete" if large_displacement else None)
    accuracy: dict[str, float] = {"rel": round(rel, 4), "voxel_mm": round(v, 6), "stress_rel": stress_rel}
    if sens is not None:
        accuracy["stress_sensitivity"] = round(sens, 3)
    balance = kw["balance"]
    data: dict[str, Any] = {
        "safety_factor": safety,
        "max_disp_mm": max_disp,
        "max_disp_ratio": displacement_ratio,
        "max_von_mises_mpa": float(vm.max()) if len(vm) else 0.0,
        "stiffness_n_per_mm": stiff,
        "utilisation_ratio": utilisation,
        "max_interlayer_tension_mpa": max_tension,
        "reaction_balance_ratio": balance.force_error,
        "moment_balance_ratio": balance.moment_error,
        "applied_force_n": balance.applied.tolist(),
        "reaction_force_n": balance.reaction.tolist(),
        "balance_origin_mm": balance.origin.tolist(),
        "applied_moment_nmm": balance.applied_moment.tolist(),
        "reaction_moment_nmm": balance.reaction_moment.tolist(),
        "fixture_reactions": kw["reactions_table"],
        "load_resultants": kw["applied"],
        "shared_fixture_dofs": kw["shared_dofs"],
        "max_point_snap_mm": kw["snap"],
        "force_scale_n": balance.force_scale,
        "balance_span_mm": balance.span,
        "strain_energy_nmm": 0.5 * float(np.dot(f, u)),
        "voxel_mm": v,
        "elements": int(fem.n_el),
        "dofs": int(fem.dofs),
        "iterations": int(kw["iterations"]),
        "converged": True,
    }
    if kw["comparison"]:
        return Result(data=data, verdict=verdict, accuracy=accuracy, method="voxel")
    top = findings[0] if findings else None
    governs = " (interlayer)" if top is not None and "interlayer" in (top.hint or "") else ""
    where = f" at {top.ref}" if top is not None and top.ref else ""
    sf_txt = f"SF {safety:.3g}{governs}" if safety is not None else "SF -"
    summary = f"{(verdict or 'pass').upper()} {sf_txt}{where}; max disp {max_disp:.4g} mm"
    files: dict[str, str] = {}
    try:
        files["field"] = ctx.artifact("fe_field", _field_npz(fem, u, vm, sig, f, react, kw["fixed"]), ext="npz")
        # A printed field without registration uses toolpath coordinates and
        # cannot safely be overlaid on this model.
        if kw["registered"]:
            from cad_for_ai.lib.fe.field_samples import samples

            source = kw["source"]
            points = samples(
                fem.node_xyz,
                vm,
                disp,
                result=ctx.rid,
                source_hash=source.version_hash(),
                kind=source.kind,
                part=kw["part_qual"],
                mode=mode,
                voxel_mm=v,
            )
            files["field_samples"] = ctx.artifact("fe_nodes", points)
    except NotImplementedError:
        pass
    raw = {
        "fem": fem,
        "u": u,
        "f": f,
        "fixed": kw["fixed"],
        "reactions": react,
        "sigma_nodes": nod,
        "sigma_peak": sig,
        "von_mises_nodes": vm,
        "sigma_centroid": cen,
        "utilisation_nodes": util,
        "hotspots": spots,
        "vox_per_radius": vox_per_r,
        "singular": main_reason,
        "main_ref": main_ref,
        "labels": labels,
        "quads": quads,
        "wall_mm": kw["wall"],
        "voxel_set_by": kw["why"],
        "case": kw["case"],
    }
    return Result(
        data=data,
        checks=checks,
        findings=findings,
        files=files,
        method="voxel",
        verdict=verdict,
        accuracy=accuracy,
        summary=summary[:150],
        raw=raw,
    )


def _yield_limits(fem: Any, grid: Any, mat: Any) -> tuple[np.ndarray, np.ndarray]:
    """(strength scale per node (homogenised infill voxels), yield stress per node)."""
    import numpy as np

    ratio = getattr(grid, "infill_ratio", None)
    node_scale = np.ones(fem.n_nodes)
    if ratio is not None:
        el_scale = np.where(fem.elem_mat == 1, float(ratio), 1.0)
        node_scale = np.zeros(fem.n_nodes)
        np.maximum.at(node_scale, fem.conn.reshape(-1), np.repeat(el_scale, 8))
    return node_scale, mat.yield_mpa * node_scale


def _hotspot_sev(utilisation: float, band: float) -> str:
    """The safety-factor check's status at a hotspot (near_policy fail): fail, warn (near) or info."""
    sf = 1.0 / utilisation if utilisation > 0 else math.inf
    status, _ = check_status(Check("fe.safety_factor", sf, 1.0, ">=", tol=sf * band, near_policy="fail"))
    return {"fail": "fail", "near": "warn"}.get(status, "info")


def _face_patch_radii(
    mesh: Any, index: Any, quads: Any, labels: np.ndarray, vm_raw: np.ndarray, node_xyz: np.ndarray, v: float
) -> dict[int, float]:
    """label -> the least patch radius of its surface nodes (mm): a tenth of the face's radius of curvature - the
    fitted radius of cylinders, cones and spheres, else the local curvature at the face's most stressed node;
    planes none."""
    import numpy as np

    from cad_for_ai.lib.fe import recover

    out: dict[int, float] = {}
    for lab in np.unique(labels[labels >= 0]):
        lab = int(lab)
        try:
            props = mesh.face_props(lab)
        except CadError:
            props = None
        if props is not None and props.type == "plane":
            continue
        r = None
        if props is not None and props.type in ("cyl", "cone", "sphere") and props.radius_mm:
            r = float(props.radius_mm)
        else:
            nodes = np.unique(quads.nodes[labels == lab].reshape(-1))
            if len(nodes):
                node = int(nodes[np.argmax(vm_raw[nodes])])
                r = recover.local_radius(index, node_xyz[node], lab, max(3.0 * v, 1e-6))
        if r is not None and r > 0:
            out[lab] = recover.PATCH_FACE_SHARE * r
    return out


def _qualify(ref: str | None, part: str | None) -> str | None:
    if ref is None or part is None:
        return ref
    return f"{part}/{ref}"


def _near(p: np.ndarray, pts: np.ndarray, dist: float) -> bool:
    import numpy as np

    if len(pts) == 0:
        return False
    return bool(np.min(np.linalg.norm(pts - p, axis=1)) <= dist)


def _singular_reason(
    at: np.ndarray,
    sp: Any,
    fem: Any,
    grid: Any,
    mode: str,
    clamp: np.ndarray,
    concentrated: np.ndarray,
    index: Any,
    v: float,
    k_vox: float,
) -> str | None:
    """Why a hotspot is singular (its stress grows without bound as the voxels shrink), or None: within the patch
    radius + 1.5 voxels of a clamped support or a point, vertex or edge support, or of a point, vertex or edge load,
    on a sharp concave edge of the model, or (interlayer tension, printed mode) at the edge of a partly bonded
    layer."""
    from cad_for_ai.lib.fe import recover

    reach = (k_vox + 1.5) * v + 1e-9
    if clamp.any() and _near(at, fem.node_xyz[clamp], reach):
        return "a support"
    if len(concentrated) and _near(at, fem.node_xyz[concentrated], reach):
        return "a point or edge load"
    if recover.sharp_concave(index, at, reach, v):
        return "a sharp inner corner"
    if mode == "printed" and sp.interlayer and _bond_edge(grid, at):
        return "the edge of a partly bonded layer"
    return None


def _bond_edge(grid: Any, at: np.ndarray) -> bool:
    """True when a layer interface through `at` bonds only part of the voxel columns within 2 voxels (a crack-like
    edge between bonded and unbonded columns)."""
    import numpy as np

    v = float(grid.voxel_mm)
    occ = np.asarray(grid.occ, dtype=bool)
    k = round((float(at[2]) - float(grid.origin_mm[2])) / v)
    if k <= 0 or k >= occ.shape[2]:
        return False
    i = round((float(at[0]) - float(grid.origin_mm[0])) / v)
    j = round((float(at[1]) - float(grid.origin_mm[1])) / v)
    sl = (slice(max(0, i - 2), i + 2), slice(max(0, j - 2), j + 2))
    below, above = occ[:, :, k - 1][sl], occ[:, :, k][sl]
    bonded = below & above
    one_sided = below ^ above
    return bool(bonded.any() and one_sided.any())


def _interlayer_nodes(fem: Any, grid: Any, mode: str) -> np.ndarray | None:
    """Nodes on print-layer interfaces (printed mode); None: every node (model mode, z is the build direction)."""
    import numpy as np

    if mode != "printed" or grid.z_layer is None:
        return None
    zl = np.asarray(grid.z_layer)
    nz = len(zl)
    planes = [k for k in range(1, nz) if zl[k] != zl[k - 1] and zl[k] >= 0 and zl[k - 1] >= 0]
    if not planes:
        return np.zeros(0, dtype=np.int64)
    k = np.round((fem.node_xyz[:, 2] - grid.origin_mm[2]) / grid.voxel_mm).astype(np.int64)
    return np.flatnonzero(np.isin(k, np.asarray(planes)))


def _spot_face(
    at: np.ndarray, tree: Any, labels: np.ndarray, mesh: Any, index: Any, v: float
) -> tuple[str | None, float | None]:
    """The labelled face at a hotspot and its radius there: among the faces of the 8 nearest voxel faces, the one
    with the smallest radius (the fitted radius of a cylinder, cone or sphere face, else the local curvature of its
    surface samples; None: flat), else the nearest face."""
    import numpy as np

    from cad_for_ai.lib.fe.recover import local_radius

    if tree is None:
        return None, None
    _, idx = tree.query(at, k=min(8, tree.n))
    idx = np.atleast_1d(idx)
    labs = [int(labels[i]) for i in idx if labels[i] >= 0]
    if not labs:
        return None, None
    lab = labs[0]
    radius = None
    for lb in dict.fromkeys(labs):
        r = None
        try:
            props = mesh.face_props(lb)
        except CadError:
            props = None
        if props is not None and props.type in ("cyl", "cone", "sphere") and props.radius_mm:
            r = float(props.radius_mm)
        elif props is None or props.type != "plane":
            r = local_radius(index, at, lb, max(3.0 * v, 1e-6))
        if r is not None and (radius is None or r < radius):
            radius, lab = r, lb
    name = mesh.names.name(lab)
    return (str(name) if name else f"face:{lab}"), radius


def _sensitivity(
    fem: Any,
    quads: Any,
    labels: np.ndarray,
    nod: np.ndarray,
    k_vox: float,
    face_rho: dict,
    node: int,
    peak: float,
    v: float,
) -> float | None:
    """The peak von Mises near the main hotspot with 1.5 x the patch radius over the reported one (1: flat field;
    well below 1: a steep peak the averaging cuts)."""
    import numpy as np

    from cad_for_ai.lib.fe import recover

    if peak <= 0:
        return None
    reach = 2.0 * max(recover.PATCH_MAX_VOX, k_vox) * 1.5 * v + 3.0 * v
    near = np.linalg.norm(fem.node_xyz - fem.node_xyz[node], axis=1) <= reach
    wide, _ = recover.patch_stresses(fem, quads, labels, nod, k_vox, face_rho, scale=1.5, nodes=near)
    local = np.linalg.norm(fem.node_xyz - fem.node_xyz[node], axis=1) <= 3.0 * v
    return float(recover.von_mises(wide[local]).max()) / peak


def _displacement_rel(ctx: Ctx, kw: dict, fem: Any, grid: Any, mode: str, mat: Any, max_disp: float, v: float) -> float:
    """accuracy.rel of displacements and stiffness from the resolution, warning W_LOW_RESOLUTION when it is not the
    3 % of a resolved section. Model mode: a voxel is solid when its centre is inside, so walls and extents come out
    a whole number of voxels; a bent section's stiffness goes with thickness^3 x width and a span's compliance with
    length^3, so rel >= 3 % + 4 x (thickness error of the thinnest walls + largest extent error), and >= 3 x the
    voxel over model volume error. Fewer than 4 voxels through the thinnest wall: rel >= 10 %. Point, vertex and edge
    loads and supports dent the surface by 2 (1 - nu^2) F / (pi a E) (a = v / 2), which depends on the voxel."""
    import numpy as np

    from cad_for_ai.lib.fe.grid import voxel_wall_ratio

    wall = float(kw["wall"])
    n_wall = wall / v
    rel = _DISP_REL
    notes, fixes = [], []
    if mode == "model":
        thin = voxel_wall_ratio(grid, kw["rays"], wall)
        vol_ratio = fem.n_el * v**3 / max(float(kw["volume"]), 1e-12)
        ijk = fem.elem_ijk
        span = (ijk.max(axis=0) - ijk.min(axis=0) + 1) * v
        ext = np.asarray(kw["extent"], dtype=np.float64)
        ext_err = float(np.max(np.abs(span[ext > 0] / ext[ext > 0] - 1.0))) if (ext > 0).any() else 0.0
        thick_err = abs(thin - 1.0) if thin is not None else 0.0
        terms = [x if x > _ROUNDING_DEADBAND else 0.0 for x in (thick_err, ext_err, abs(vol_ratio - 1.0))]
        rounded = max(_DISP_REL + _BENDING_SUM * (terms[0] + terms[1]), _BENDING * terms[2])
        if rounded > _DISP_REL:
            rel = max(rel, rounded)
            notes.append(
                f"voxels hold {100 * (vol_ratio - 1):+.1f} % of the volume, extents off by {100 * ext_err:.1f} %"
                + (f", the thinnest walls {100 * (thin - 1):+.0f} % thick" if thin is not None else "")
            )
            fixes.append(f"pick voxel_mm dividing the walls (thinnest {wall:.3g} mm)")
    if n_wall < _WALL_VOX * (1.0 - 1e-3):  # ray thicknesses carry a 1e-6 x diagonal offset
        rel = max(rel, 0.1)
        notes.insert(0, f"the thinnest wall ({wall:.3g} mm) spans {n_wall:.1f} voxels (< 4)")
        fixes.insert(0, f"use voxel_mm <= {wall / 6:.3g}")
    dent = _point_dent(kw, fem, mat, v)
    if max_disp > 0 and dent > 0.01 * max_disp:
        rel = max(rel, dent / max_disp)
        notes.append(
            f"point or edge loads and supports dent about {dent:.3g} mm locally (it grows as voxel_mm shrinks)"
        )
        fixes.append("spread them over faces")
    if rel > _DISP_REL:
        ctx.warn(
            "W_LOW_RESOLUTION",
            f"{'; '.join(notes)}: displacements within about {100 * rel:.0f} %; {'; '.join(dict.fromkeys(fixes))}",
        )
    return rel


def _point_dent(kw: dict, fem: Any, mat: Any, v: float) -> float:
    """Local displacement of the largest concentrated (node-only) load or support force: Boussinesq's uniform
    pressure on a circle of radius a = v / 2 at its centre, 2 (1 - nu^2) F / (pi a E)."""
    import numpy as np

    forces = []
    f3 = np.asarray(kw["f"]).reshape(-1, 3)
    r3 = np.asarray(kw["react"]).reshape(-1, 3)
    for t, _ in kw["load_targets"]:
        if t.concentrated and len(t.nodes):
            forces.append(float(np.linalg.norm(f3[t.nodes].sum(axis=0))) / len(t.nodes))
    for t, _ in kw["fix_targets"]:
        if t.concentrated and len(t.nodes):
            forces.append(float(np.linalg.norm(r3[t.nodes].sum(axis=0))) / len(t.nodes))
    if not forces:
        return 0.0
    a = 0.5 * v
    return 2.0 * (1.0 - mat.poisson_ratio**2) * max(forces) / (math.pi * a * mat.e_mpa)


def _field_npz(
    fem: Any, u: np.ndarray, vm: np.ndarray, sig: np.ndarray, forces: np.ndarray, react: np.ndarray, fixed: np.ndarray
) -> bytes:
    import io

    import numpy as np

    # Keep double precision for equilibrium audits. Only loaded or supported
    # nodes need these arrays. The existing display fields stay unchanged.
    force3, held = forces.reshape(-1, 3), fixed.reshape(-1, 3)
    rows = np.flatnonzero(np.any(held, axis=1) | np.any(force3 != 0, axis=1))
    buf = io.BytesIO()
    np.savez_compressed(
        buf,
        node_xyz=fem.node_xyz.astype(np.float32),
        u_mm=u.reshape(-1, 3).astype(np.float32),
        von_mises_mpa=vm.astype(np.float32),
        sigma_mpa=sig.astype(np.float32),
        conn=fem.conn.astype(np.int32),
        boundary_nodes=rows.astype(np.int32),
        boundary_xyz_mm=fem.node_xyz[rows],
        boundary_u_mm=u.reshape(-1, 3)[rows],
        applied_n=force3[rows],
        reactions_n=react.reshape(-1, 3)[rows],
        fixed_dofs=held[rows],
    )
    return buf.getvalue()
