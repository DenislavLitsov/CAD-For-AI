"""check.cnc: can it be milled on a 3-axis machine? Tool access per setup, inner radii against the tools, pocket
depth/width, thin walls and drilled holes."""

from __future__ import annotations

from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_error, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.core.types import ProfileRef, SolidIn
from cad_for_ai.lib.heightmap import cnc as lib
from cad_for_ai.lib.printcheck import sls as walls_lib
from cad_for_ai.lib.printcheck.cluster import LabelNamer, Place, Spot, cluster_spots, findings_from, num, summary_line

register_finding("CNC_INACCESSIBLE", unit="mm2", doc="surface no setup's tool reaches (undercut, or hidden under one)")
register_finding(
    "CNC_INNER_RADIUS", unit="mm2", doc="material a tool of the corner limit leaves in a corner (per section)"
)
register_finding("CNC_DEEP_POCKET", unit="ratio", doc="a pocket deeper than max_depth_width_ratio x its width")
register_finding("CNC_THIN_WALL", unit="mm", doc="a wall thinner than the machine's min_wall_mm (size: the shortfall)")
register_finding("CNC_DEEP_HOLE", unit="ratio", doc="a hole deeper than 10 x its diameter (size: depth / d)")
register_finding("CNC_DRILL_SIZE", unit="mm", doc="a hole of no standard or listed drill size (size: its diameter)")
register_finding("CNC_TRAVEL", unit="mm", doc="a requested setup exceeds the machine travel in its reference frame")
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
}


@op(
    "check.cnc",
    version="1.1.0",
    returns=_RETURNS,
    accepts=("mesh", "brep"),
    cost="slow",
    stability="beta",
    errors=("E_PARAM_RANGE", "E_PARAM_TYPE", "E_PROFILE_INVALID", "W_CHECK_NO_FEATURES"),
    findings=(
        "CNC_INACCESSIBLE",
        "CNC_INNER_RADIUS",
        "CNC_DEEP_POCKET",
        "CNC_THIN_WALL",
        "CNC_DEEP_HOLE",
        "CNC_DRILL_SIZE",
        "CNC_TRAVEL",
    ),
    keywords=("machining", "milling", "3-axis", "undercut", "end mill", "inner radius", "pocket", "drill", "dfm"),
    validated_by=(
        _T + "test_thin_wall",
        _T + "test_deep_pocket_ratio",
        _T + "test_t_slot_inaccessible_surface",
        _T + "test_sharp_pocket_corners_against_a_4mm_tool",
        _T + "test_holes_through_measure_features",
        _T + "test_setup_travel_is_checked_in_each_spindle_frame",
    ),
    examples=[
        Example({"model": "fixture:pocket_block"}, expect={"max_depth_width_ratio": (5.0, 1e-6)}),
        Example({"model": "fixture:t_slot"}, expect={"inaccessible_area_mm2": (1120.0, 20.0)}),
    ],
)
def cnc(
    ctx: Ctx,
    model: SolidIn,
    machine: ProfileRef = "machine:cnc_3axis_generic",
    setups: list[str] = ["-z"],  # noqa: B006 - the 8.11 signature; never mutated
    tools: list[ProfileRef] | None = None,
) -> Result:
    """Can it be milled on 3 axes? Access per setup, inner radii, pockets, walls, holes.

    Args:
        model: the part (a B-rep keeps its names).
        machine: CNC machine profile.
        setups: tool directions, spindle to tip: -z (from above) ... or "0,0,-1".
        tools: tool profiles (default the machine's).

    Notes:
        Inaccessible: surface no setup reaches (stock faces excluded). Corners: limit = max(smallest end mill,
        machine min_inner_radius_mm). Travel checks each setup in one-degree steps. Holders, stock margins
        and tool length require separate review. Holes come from measure.features.
    """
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
            "pass a mill or router machine profile (turning: check.turning is planned)",
            param="machine",
            retry={"machine": "machine:cnc_3axis_generic"},
        )
    if int(prof.data.get("axes", 3) or 3) > 3:
        ctx.warn(
            "W_ESTIMATE",
            f"{machine} has {prof.data.get('axes')} axes; check.cnc checks the listed setups only "
            "(tilted access is check.cnc5, planned)",
        )
    dirs = lib.parse_setups(setups)
    travel, oversize = lib.travel(mesh, dirs, prof.get("travel_mm"))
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
    holes = _holes(ctx, model, drills)
    data: dict[str, Any] = {
        "machine": machine,
        **travel,
        "inaccessible_area_mm2": rep.metrics["inaccessible_area_mm2"],
        "min_inner_radius_mm": rep.metrics["min_inner_radius_mm"],
        "tool_r_mm": tool_r,
        "max_depth_width_ratio": rep.metrics["max_depth_width_ratio"],
        "thin_wall_min_mm": wall.min_mm,
        "deep_holes": None if holes is None else len(holes["deep"]),
        "nonstandard_drills": None if holes is None else len(holes["nonstandard"]),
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
    summary = summary_line(checks, findings, accuracy, [p for p in parts if p])
    return Result(data=data, checks=checks, findings=findings, method="voxel", accuracy=accuracy, summary=summary)


def _tools(ctx: Ctx, prof: Any, tools: list[str] | None) -> list[lib.Tool]:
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


def _holes(ctx: Ctx, model: Any, drills: list[lib.Tool]) -> dict[str, Any] | None:
    try:
        feats = ctx.call("measure.features", model=model, kinds=["holes"])
    except CadError as err:
        if err.code not in ("E_OP_UNKNOWN", "E_NOT_IMPLEMENTED", "E_DEP_MISSING", "E_KERNEL_MISMATCH"):
            raise
        ctx.warn("W_CHECK_NO_FEATURES", f"check.cnc found no holes: {err.msg}"[:200])
        return None
    return lib.hole_report(feats.data.get("holes"), drills)


def _checks(
    data: dict[str, Any], acc: dict[str, float], corner_limit: float, max_ratio: float, min_wall: float
) -> list[Check]:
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
        out.append(Check("cnc.thin_wall_min_mm", data["thin_wall_min_mm"], min_wall, ">=", unit="mm", sev="warn"))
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
