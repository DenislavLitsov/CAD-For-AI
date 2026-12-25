"""check.cnc: can it be milled on a 3-axis machine? Tool access per setup, inner radii against the tools, pocket
depth/width, thin walls and drilled holes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_error, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.core.types import NonNegLength, Point3, ProfileRef, SolidIn

if TYPE_CHECKING:
    from cad_for_ai.lib.heightmap import cnc as lib
    from cad_for_ai.lib.printcheck import sls as walls_lib
    from cad_for_ai.lib.printcheck.cluster import LabelNamer, Place, Spot

register_finding("CNC_INACCESSIBLE", unit="mm2", doc="surface no setup's tool reaches (undercut, or hidden under one)")
register_finding(
    "CNC_INNER_RADIUS", unit="mm2", doc="material a tool of the corner limit leaves in a corner (per section)"
)
register_finding("CNC_DEEP_POCKET", unit="ratio", doc="a pocket deeper than max_depth_width_ratio x its width")
register_finding("CNC_THIN_WALL", unit="mm", doc="a wall thinner than the machine's min_wall_mm (size: the shortfall)")
register_finding("CNC_DEEP_HOLE", unit="ratio", doc="a hole deeper than 10 x its diameter (size: depth / d)")
register_finding("CNC_DRILL_SIZE", unit="mm", doc="a hole of no standard or listed drill size (size: its diameter)")
register_finding("CNC_TRAVEL", unit="mm", doc="a requested setup exceeds the machine travel in its reference frame")
register_finding("CNC_DRILL_REACH", unit="mm", doc="hole depth beyond every matching drill's flute length")
register_finding("CNC_DRILL_UNLISTED", unit="count", doc="required drill size is missing from the selected tools")
register_error(
    "W_CHECK_NO_FEATURES",
    exit=0,
    fix="install the package that provides measure.features, or check holes by hand",
    doc="measure.features is not available: deep_holes and nonstandard_drills are null",
)

_T = "tests/ops/check/test_cnc.py::"
CORNER_VALUES = 10  # CNC_INNER_RADIUS places whose corner radius is measured (bisection per corner)
_RETURNS = {
    "machine": Metric("ref", "effective machine profile"),
    "travel_mm": Metric("mm", "available X, Y and Z motion, null when absent", "vec3"),
    "usable_travel_mm": Metric("mm", "travel after stock and fixture reservations, null without travel", "vec3"),
    "fixture_reserve_mm": Metric("mm", "total reserved machine travel along X, Y and Z", "vec3"),
    "stock_allowance_mm": Metric("mm", "uniform material allowance on each side"),
    "drill_extra_mm": Metric("mm", "extra flute length required beyond each measured depth"),
    "fits_travel": Metric(
        "bool", "each requested setup fits after an optional in-plane turn, null without travel", priority=0
    ),
    "setup_travel": Metric(
        "table", "setup index, spindle direction, aligned extents, initial fit, turn and final fit", "table"
    ),
    "inaccessible_area_mm2": Metric("mm2", "surface no setup reaches (stock faces excluded)", priority=0),
    "min_inner_radius_mm": Metric("mm", "largest tool radius that cuts every inner corner (null: none)", priority=0),
    "tool_r_mm": Metric("mm", "radius of the smallest end mill of the tools"),
    "max_depth_width_ratio": Metric("ratio", "deepest pocket depth / width (null: no pocket)", priority=0),
    "thin_wall_min_mm": Metric("mm", "thinnest wall (exact rays across the walls)"),
    "deep_holes": Metric("count", "holes deeper than 10 x d (null: measure.features missing)"),
    "nonstandard_drills": Metric("count", "holes of no standard or listed drill size (null: as deep_holes)"),
    "drill_reach": Metric("table", "per-hole diameter, depth, matching tool, flute, margin and status", "table", 2),
    "short_drills": Metric("count", "holes deeper than every matching listed flute"),
    "unlisted_drills": Metric("count", "recognised holes without a matching listed drill"),
    "unknown_reach": Metric("count", "holes with insufficient data to establish drill reach"),
}


@op(
    "check.cnc",
    version="1.3.0",
    returns=_RETURNS,
    accepts=("mesh", "brep"),
    cost="slow",
    stability="stable",
    errors=("E_PARAM_RANGE", "E_PARAM_TYPE", "E_PROFILE_INVALID", "W_CHECK_NO_FEATURES"),
    findings=(
        "CNC_INACCESSIBLE",
        "CNC_INNER_RADIUS",
        "CNC_DEEP_POCKET",
        "CNC_THIN_WALL",
        "CNC_DEEP_HOLE",
        "CNC_DRILL_SIZE",
        "CNC_TRAVEL",
        "CNC_DRILL_REACH",
        "CNC_DRILL_UNLISTED",
    ),
    keywords=(
        "machining",
        "machinability",
        "milling",
        "3-axis",
        "undercut",
        "end mill",
        "inner radius",
        "sharp internal corners",
        "pocket",
        "drill",
        "dfm",
    ),
    validated_by=(
        _T + "test_thin_wall",
        _T + "test_deep_pocket_ratio",
        _T + "test_t_slot_inaccessible_surface",
        _T + "test_sharp_pocket_corners_against_a_4mm_tool",
        _T + "test_holes_through_measure_features",
        _T + "test_setup_travel_is_checked_in_each_spindle_frame",
        "tests/ops/check/test_cnc_reach.py::test_drill_length_against_four_real_holes",
        "tests/ops/check/test_cnc_reach.py::test_fixture_reserve_and_drill_allowance",
    ),
    examples=[
        Example({"model": "fixture:pocket_block"}, expect={"max_depth_width_ratio": (5.0, 1e-6)}),
        Example({"model": "fixture:t_slot"}, expect={"inaccessible_area_mm2": (1120.0, 20.0)}),
        Example(
            {"model": "fixture:plate_holes", "tools": ["tool:endmill_3", "tool:drill_5"], "require_drill_reach": True},
            expect={
                "short_drills": (0, 0),
                "unlisted_drills": (0, 0),
                "unknown_reach": (0, 0),
                "drill_reach[0].depth_mm": (5, 1e-6),
            },
            note="Check the four 5 mm through holes against the selected drill's listed flute length.",
        ),
        Example(
            {
                "model": "fixture:plate_holes",
                "stock_allowance_mm": 1,
                "fixture_reserve_mm": [10, 20, 30],
                "require_drill_reach": True,
                "drill_extra_mm": 2,
            },
            expect={"usable_travel_mm[2]": (368, 1e-8), "drill_reach[0].margin_mm": (45, 1e-6)},
            note="Reserve machine travel and compare each 5 mm depth plus 2 mm with the 52 mm flute.",
        ),
    ],
)
def cnc(
    ctx: Ctx,
    model: SolidIn,
    machine: ProfileRef = "machine:cnc_3axis_generic",
    setups: list[str] = ["-z"],  # noqa: B006 - the 8.11 signature; never mutated
    tools: list[ProfileRef] | None = None,
    require_drill_reach: bool = False,
    stock_allowance_mm: NonNegLength = 0,
    fixture_reserve_mm: Point3 = (0, 0, 0),
    drill_extra_mm: NonNegLength = 0,
) -> Result:
    """Can it be milled on 3 axes? Access per setup, inner radii, pockets, walls, holes.

    Args:
        model: the part (a B-rep keeps its names).
        machine: CNC machine profile.
        setups: tool directions, spindle to tip: -z (from above) ... or "0,0,-1".
        tools: tool profiles (default the machine's).
        require_drill_reach: require a listed drill with sufficient flute length for each recognised hole.
        stock_allowance_mm: extra stock on each side of the part in each setup.
        fixture_reserve_mm: total X, Y and Z travel set aside for fixtures and holder clearance, counted once.
        drill_extra_mm: extra flute length required beyond each measured depth, for example for breakthrough.

    Notes:
        Inaccessible: surface no setup reaches (stock faces excluded). Corners: limit = max(smallest end mill,
        machine min_inner_radius_mm). Drill reach compares one-sided depth with listed flute lengths.
        The reservation checks extents. Verify actual holder paths, clamping and workholding separately.
    """
    import numpy as np

    from cad_for_ai.lib.heightmap import cnc as lib
    from cad_for_ai.lib.printcheck import sls as walls_lib
    from cad_for_ai.lib.printcheck.cluster import LabelNamer, num, summary_line

    source = ctx.load(model)
    mesh = ctx.load(source, "mesh")
    prof = ctx.profile(machine)
    if prof.kind != "machine":
        raise CadError(
            "E_PARAM_TYPE",
            f"machine: {machine} is a {prof.kind} profile, not a machine",
            "pass a machine profile such as machine:cnc_3axis_generic",
            param="machine",
            retry={"machine": "machine:cnc_3axis_generic"},
        )
    process = str(prof.data.get("process", "mill"))
    if process not in ("mill", "router"):
        raise CadError(
            "E_PARAM_RANGE",
            f"check.cnc checks milling; {machine} is process {process}",
            "pass a mill or router machine profile (use check.turning for lathe work)",
            param="machine",
            retry={"machine": "machine:cnc_3axis_generic"},
        )
    if int(prof.data.get("axes", 3) or 3) > 3:
        ctx.warn(
            "W_ESTIMATE",
            f"{machine} has {prof.data.get('axes')} axes; check.cnc checks the listed setups only "
            "(use check.cnc5 for tilted access)",
        )
    dirs = lib.parse_setups(setups)
    for key in ("min_wall_mm", "max_depth_width_ratio", "min_inner_radius_mm"):
        value = prof.get(key)
        if value is not None and (not np.isfinite(value) or value < 0 or (key != "min_inner_radius_mm" and value == 0)):
            raise CadError(
                "E_PROFILE_INVALID",
                f"Invalid {key} in {machine}.",
                "Use positive wall and depth limits and a nonnegative corner radius.",
                param="machine",
            )
    travel, oversize = lib.travel(mesh, dirs, prof.get("travel_mm"), stock_allowance_mm, fixture_reserve_mm)
    tool_list = _tools(ctx, prof, tools)
    mills = [t for t in tool_list if t.type in lib.MILLING_TYPES]
    if not mills:
        raise CadError(
            "E_PARAM_RANGE",
            "the tools include no end mill",
            "add an end mill profile, e.g. tool:endmill_3",
            param="tools",
            retry={"tools": ["tool:endmill_3"]},
        )
    tool_r = min(t.r_mm for t in mills)
    corner_limit = max(tool_r, float(prof.data.get("min_inner_radius_mm", 0.0) or 0.0))
    max_ratio = float(prof.data.get("max_depth_width_ratio", 4.0) or 4.0)
    min_wall = float(prof.data.get("min_wall_mm", 0.8) or 0.8)

    def tick(frac: float, note: str) -> None:
        ctx.progress(frac, note)

    rep = lib.analyse_cnc(mesh, dirs, corner_limit, max_ratio=max_ratio, tick=tick)
    voxel, coarse = walls_lib.choose_voxel(mesh, 3.0 * min_wall)
    if coarse:
        ctx.warn("W_LOW_RESOLUTION", f"check.cnc wall voxels coarsened to {voxel:.3g} mm for a large model")
    wall = walls_lib.walls(walls_lib.grid_for(mesh, voxel), mesh)
    ctx.progress(0.8, "holes")
    drills = [t for t in tool_list if t.type == "drill"]
    holes = _holes(ctx, model, drills, drill_extra_mm)
    reach = None if holes is None else holes["reach"]
    statuses = [] if reach is None else [row[-1] for row in reach["rows"]]
    data: dict[str, Any] = {
        "machine": machine,
        "drill_extra_mm": drill_extra_mm,
        **travel,
        "inaccessible_area_mm2": rep.metrics["inaccessible_area_mm2"],
        "min_inner_radius_mm": rep.metrics["min_inner_radius_mm"],
        "tool_r_mm": tool_r,
        "max_depth_width_ratio": rep.metrics["max_depth_width_ratio"],
        "thin_wall_min_mm": wall.min_mm,
        "deep_holes": None if holes is None else len(holes["deep"]),
        "nonstandard_drills": None if holes is None else len(holes["nonstandard"]),
        "drill_reach": reach,
        "short_drills": None if reach is None else statuses.count("short"),
        "unlisted_drills": None if reach is None else statuses.count("unlisted"),
        "unknown_reach": None if reach is None else sum(status.startswith("unknown_") for status in statuses),
    }
    r = walls_lib.round_up
    accuracy = {
        "abs_mm": r(voxel / 2.0),
        "voxel_mm": r(voxel),
        "thin_wall_min_mm": r(wall.min_accuracy_mm),
        "inaccessible_area_mm2": r(max(rep.accuracy["inaccessible_area_mm2"], 1e-6)),
        "min_inner_radius_mm": r(rep.accuracy["min_inner_radius_mm"]),
        "max_depth_width_ratio": 1e-6,
    }
    checks = _checks(data, accuracy, corner_limit, max_ratio, min_wall)
    namer = LabelNamer(mesh)
    findings = _findings(rep, wall, holes, mesh, namer, tool_r, corner_limit, max_ratio, min_wall, drills)
    if reach is not None:
        severity = "fail" if require_drill_reach else "warn"
        checks.append(Check("cnc.short_drills", data["short_drills"], 0, "<=", sev=severity))
        if require_drill_reach:
            checks.append(Check("cnc.unlisted_drills", data["unlisted_drills"], 0, "<="))
        for ref, d, depth, tool, length, margin, status in reach["rows"]:
            if status == "short":
                findings.append(
                    Finding(
                        "CNC_DRILL_REACH",
                        severity,
                        ref=ref,
                        at=_face_at(mesh, ref),
                        value=depth + drill_extra_mm,
                        limit=length,
                        size=-margin,
                        unit="mm",
                        hint=f"{tool} has {length:g} mm of flute. Review {depth + drill_extra_mm:g} mm required reach."[
                            :100
                        ],
                    )
                )
            elif status == "unlisted" and require_drill_reach:
                findings.append(
                    Finding(
                        "CNC_DRILL_UNLISTED",
                        "fail",
                        ref=ref,
                        at=_face_at(mesh, ref),
                        size=1,
                        hint=f"No matching listed drill for the {d:g} mm hole. Review the tool list.",
                    )
                )
    if travel["fits_travel"] is not None:
        checks.append(
            Check(
                "cnc.fits_travel",
                travel["fits_travel"],
                True,
                "==",
                why="all requested setups fit the available machine travel",
            )
        )
    findings.extend(
        Finding(
            "CNC_TRAVEL",
            "fail",
            at=tip,
            size=value - limit,
            value=value,
            limit=limit,
            unit="mm",
            hint=f"Setup {i} exceeds travel. Review orientation, stock allowances and machine size.",
        )
        for i, tip, value, limit in oversize
    )
    parts = [
        f"travel exceeded in {len(oversize)} setups" if oversize else None,
        f"inaccessible {num(data['inaccessible_area_mm2'], 4)} mm2",
        "no inner corner"
        if data["min_inner_radius_mm"] is None
        else f"inner r {num(data['min_inner_radius_mm'])} mm (min {num(corner_limit)})",
        None if data["max_depth_width_ratio"] is None else f"pocket {num(data['max_depth_width_ratio'])} x width",
        None if wall.min_mm is None else f"wall {num(wall.min_mm)} mm",
    ]
    missing = []
    if travel["fits_travel"] is None and (stock_allowance_mm or any(fixture_reserve_mm)):
        missing.append("setup travel")
        ctx.warn("W_ESTIMATE", "Stock and fixture checks require travel_mm on the selected machine.")
    if holes is None:
        missing.append("holes")
    elif require_drill_reach and data["unknown_reach"]:
        missing.append("drill reach")
        ctx.warn("W_ESTIMATE", "Drill reach needs known hole dimensions and matching tool flute lengths.")
    if wall.min_mm is None:
        missing.append("wall")
        ctx.warn("W_LOW_RESOLUTION", "No usable wall samples. Review the mesh and thin regions.")
    if missing:
        parts.insert(0, "unchecked " + ", ".join(missing))
    summary = summary_line(checks, findings, accuracy, [p for p in parts if p], incomplete=bool(missing))
    return Result(
        data=data,
        checks=checks,
        findings=findings,
        method="voxel",
        accuracy=accuracy,
        summary=summary,
        verdict="incomplete" if missing else None,
    )


def _tools(ctx: Ctx, prof: Any, tools: list[str] | None) -> list[lib.Tool]:
    from cad_for_ai.lib.heightmap import cnc as lib

    refs = list(tools) if tools is not None else list(prof.data.get("tools") or [])
    pairs = []
    for ref in refs:
        p = ctx.profile(ref)
        if p.kind != "tool":
            raise CadError(
                "E_PARAM_TYPE",
                f"tools: {ref} is a {p.kind} profile, not a tool",
                "pass tool profiles such as tool:endmill_6",
                param="tools",
            )
        pairs.append((f"tool:{p.id}", p.data))
    return lib.tools_from_profiles(pairs)


def _holes(ctx: Ctx, model: Any, drills: list[lib.Tool], extra_mm: float = 0) -> dict[str, Any] | None:
    from cad_for_ai.lib.heightmap import cnc as lib

    try:
        feats = ctx.call("measure.features", model=model, kinds=["holes"])
    except CadError as err:
        if err.code not in ("E_OP_UNKNOWN", "E_NOT_IMPLEMENTED", "E_DEP_MISSING", "E_KERNEL_MISMATCH"):
            raise
        ctx.warn("W_CHECK_NO_FEATURES", f"check.cnc could not inspect holes: {err.msg}"[:200])
        return None
    table = feats.data.get("holes")
    if not isinstance(table, dict) or not isinstance(table.get("rows"), list) or "d_mm" not in table.get("cols", []):
        ctx.warn("W_CHECK_NO_FEATURES", "measure.features did not return a hole table.")
        return None
    return {**lib.hole_report(table, drills), "reach": lib.drill_reach(table, drills, extra_mm)}


def _checks(
    data: dict[str, Any], acc: dict[str, float], corner_limit: float, max_ratio: float, min_wall: float
) -> list[Check]:
    from cad_for_ai.lib.printcheck.cluster import length_check

    out = [
        Check(
            "cnc.inaccessible_area_mm2",
            data["inaccessible_area_mm2"],
            0.0,
            "<=",
            unit="mm2",
            tol=0.0,
            why="no setup's tool reaches it",
        )
    ]
    if data["min_inner_radius_mm"] is not None:
        out.append(
            Check(
                "cnc.min_inner_radius_mm",
                data["min_inner_radius_mm"],
                corner_limit,
                ">=",
                unit="mm",
                tol=acc["min_inner_radius_mm"],
                why="the smallest end mill (or the machine's minimum) cannot cut sharper inner corners",
            )
        )
    if data["max_depth_width_ratio"] is not None:
        out.append(
            Check(
                "cnc.max_depth_width_ratio",
                data["max_depth_width_ratio"],
                max_ratio,
                "<=",
                unit="ratio",
                sev="warn",
                tol=acc["max_depth_width_ratio"],
                why="deep narrow pockets need long tools",
            )
        )
    if data["thin_wall_min_mm"] is not None:
        thin, tol = data["thin_wall_min_mm"], acc["thin_wall_min_mm"]
        out.append(length_check("cnc.thin_wall_min_mm", thin, min_wall, accuracy=tol, sev="warn"))
    if data["deep_holes"] is not None:
        out.append(Check("cnc.deep_holes", data["deep_holes"], 0, "<=", sev="warn"))
        out.append(Check("cnc.nonstandard_drills", data["nonstandard_drills"], 0, "<=", sev="warn"))
    return out


def _label_ref(mesh: Any) -> Any:
    def ref(place: Place) -> str | None:
        label = int(place.worst.data.get("label", 0) or 0)
        return mesh.names.name(label) if label else None

    return ref


def _face_at(mesh: Any, ref: Any) -> tuple[float, float, float] | None:
    import numpy as np

    if not ref:
        return None
    try:
        ids = mesh.names.ids(str(ref))
    except Exception:  # noqa: BLE001 - a ref the table does not hold has no position
        return None
    if not ids:
        return None
    verts, tris, labels = mesh.arrays()
    sel = np.isin(labels, np.asarray(list(ids), dtype=labels.dtype))
    if not sel.any():
        return None
    c = verts[tris[sel].reshape(-1)].mean(axis=0)
    return (float(c[0]), float(c[1]), float(c[2]))


def _per_face(spots: list[Spot]) -> list[Place]:
    """Places clustered within each face label separately (a finding names one face), largest first."""
    from cad_for_ai.lib.printcheck.cluster import cluster_spots

    groups: dict[int, list[Spot]] = {}
    for s in spots:
        groups.setdefault(int(s.data.get("label", 0) or 0), []).append(s)
    places = [p for label in sorted(groups) for p in cluster_spots(groups[label])]
    places.sort(key=lambda p: (-p.size_sum, p.at))
    return places


def _findings(
    rep: lib.CncReport,
    wall: walls_lib.Walls,
    holes: dict[str, Any] | None,
    mesh: Any,
    namer: LabelNamer,
    tool_r: float,
    corner_limit: float,
    max_ratio: float,
    min_wall: float,
    drills: list[lib.Tool],
) -> list[Finding]:
    from cad_for_ai.lib.heightmap import cnc as lib
    from cad_for_ai.lib.printcheck import sls as walls_lib
    from cad_for_ai.lib.printcheck.cluster import Spot, cluster_spots, findings_from

    out = findings_from(
        _per_face(rep.spots["inaccessible"]),
        "CNC_INACCESSIBLE",
        "fail",
        namer=None,
        ref=_label_ref(mesh),
        hint="no setup reaches it: add a setup from that side or remove the undercut",
    )
    corner_places = cluster_spots(rep.spots["inner_radius"])
    radii: dict[int, float | None] = {}
    for i, place in enumerate(corner_places[:CORNER_VALUES]):
        radii[i] = lib.corner_radius(rep.metrics["stacks"], place.worst, corner_limit)
    ranked = {id(p): i for i, p in enumerate(corner_places)}

    def radius(place: Place) -> float | None:
        return radii.get(ranked[id(place)])

    def corner_hint(place: Place) -> str:
        rc = radius(place)
        have = "" if rc is None else f"r {rc:.2g} mm "
        return f"corner {have}sharper than r {corner_limit:g} ({2 * tool_r:g} mm end mill): round it"

    out += findings_from(
        corner_places,
        "CNC_INNER_RADIUS",
        "fail",
        namer=namer,
        unit="mm",
        size=lambda p: p.size_max,
        value=radius,
        limit=corner_limit,
        hint=corner_hint,
    )
    out += findings_from(
        cluster_spots(rep.spots["deep_pocket"]),
        "CNC_DEEP_POCKET",
        "warn",
        namer=namer,
        unit="ratio",
        size=lambda p: p.size_max,
        value=lambda p: p.size_max,
        limit=max_ratio,
        hint=f"pocket deeper than {max_ratio:g} x its width: widen it or make it shallower",
    )
    thin = [Spot(x, y, z, min_wall - t, value=t) for x, y, z, t in walls_lib.thin_rows(wall, min_wall)]
    out += findings_from(
        cluster_spots(thin),
        "CNC_THIN_WALL",
        "warn",
        namer=namer,
        unit="mm",
        size=lambda p: p.size_max,
        value=lambda p: min(s.value for s in p.spots if s.value is not None),
        limit=min_wall,
        hint=f"wall under {min_wall:g} mm chatters or breaks: thicken it",
    )
    if holes:
        out += _hole_findings(holes, mesh, drills)
    return out


def _hole_findings(holes: dict[str, Any], mesh: Any, drills: list[lib.Tool]) -> list[Finding]:
    from cad_for_ai.lib.heightmap import cnc as lib

    out: list[Finding] = []
    for item in holes["deep"]:
        ratio = item["depth_mm"] / item["d_mm"]
        out.append(
            Finding(
                "CNC_DEEP_HOLE",
                "warn",
                at=_face_at(mesh, item["ref"]),
                size=ratio,
                value=ratio,
                limit=lib.DEEP_HOLE_RATIO,
                unit="ratio",
                ref=item["ref"],
                hint="deeper than 10 x d: needs a long drill and pecking",
            )
        )
    for item in holes["nonstandard"]:
        d = item["d_mm"]
        size = lib.nearest_drill(d, drills)
        use = f"use {size:g} mm or mill it" if size is not None else "mill it or list a drill of that size"
        out.append(
            Finding(
                "CNC_DRILL_SIZE",
                "warn",
                at=_face_at(mesh, item["ref"]),
                size=d,
                value=d,
                unit="mm",
                ref=item["ref"],
                hint=f"no standard drill of d {d:g}: {use}",
            )
        )
    return out
