"""check.molding: can it be injection moulded? Draft against the pull, undercuts from both mould halves, wall
thickness and its spread, thick zones and sharp internal corners."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Annotated, Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.core.types import Dir3, NonNegLength, Point3, ProfileRef, Range, SolidIn, Unit

if TYPE_CHECKING:
    import numpy as np

    from cad_for_ai.lib.heightmap import molding as lib
    from cad_for_ai.lib.printcheck import sls as walls_lib
    from cad_for_ai.lib.printcheck.cluster import LabelNamer, Place, Spot

register_finding("MOLD_DRAFT", unit="mm2", doc="area of a face drafted less than the limit against the pull")
register_finding("MOLD_UNDERCUT", unit="mm2", doc="surface neither mould half releases (needs a side action)")
register_finding("MOLD_THIN_WALL", unit="mm", doc="a wall thinner than the profile's min_wall_mm (size: the shortfall)")
register_finding("MOLD_THICK_ZONE", unit="mm", doc="a section over max_thick_ratio x the nominal wall (sink marks)")
register_finding("MOLD_SHARP_CORNER", unit="mm", doc="an internal corner of radius under min_corner_r_ratio x wall")
register_finding("MOLD_SIZE", unit="mm", doc="predicted linear shrinkage exceeds the supplied size tolerance")

DraftDeg = Annotated[float, Unit("deg"), Range(ge=0, le=90)]

_T = "tests/ops/check/test_molding.py::"
DRAFT_GUARD_DEG = 1e-6  # faces drafted exactly min_draft_deg pass (float noise of exact normals)
_RETURNS = {
    "molding": Metric("ref", "effective molding process profile"),
    "wall_basis": Metric("enum", "source of the nominal wall used for thick zones and corner radii"),
    "nominal_wall_mm": Metric("mm", "wall reference used by the thickness and corner rules"),
    "median_wall_mm": Metric("mm", "median measured wall sample, null if unavailable"),
    "draft_limit_deg": Metric("deg", "effective minimum including the selected profile floor"),
    "corner_limit_mm": Metric("mm", "minimum internal fillet radius used"),
    "thick_limit_mm": Metric("mm", "sample thickness above which a zone is reported"),
    "area_below_draft_mm2": Metric("mm2", "area drafted less than the draft limit (measure.draft)", priority=0),
    "undercut_area_mm2": Metric("mm2", "surface neither mould half releases", priority=0),
    "wall_min_mm": Metric("mm", "thinnest wall (exact rays across the walls)", priority=0),
    "wall_max_mm": Metric("mm", "thickest wall (inscribed spheres)"),
    "wall_ratio": Metric("ratio", "wall_max_mm / wall_min_mm", priority=0),
    "sharp_internal_corners": Metric("count", "concave creases and fillets under min_corner_r_ratio x wall"),
    "thick_zones": Metric("count", "places thicker than max_thick_ratio x the selected wall reference"),
    "target_size_mm": Metric("mm", "finished model extents in XYZ for a shrinkage check", "vec3"),
    "cavity_size_mm": Metric("mm", "supplied or midpoint-compensated cavity dimensions", "vec3"),
    "cavity_basis": Metric("enum", "supplied or midpoint"),
    "finished_min_mm": Metric("mm", "predicted XYZ extents at maximum shrinkage", "vec3"),
    "finished_max_mm": Metric("mm", "predicted XYZ extents at minimum shrinkage", "vec3"),
    "max_size_error_mm": Metric("mm", "worst absolute deviation from a finished dimension", priority=0),
    "limiting_axis": Metric("enum", "X, Y or Z with the largest predicted deviation"),
}


def _shrinkage(bounds: tuple, shrink: tuple[float, float], cavity: Point3 | None) -> dict:
    low, high = shrink
    if not 0 <= low <= high < 100:
        raise CadError(
            "E_PARAM_RANGE",
            "Invalid shrinkage interval.",
            "Use 0 <= low <= high < 100 percent.",
            param="shrink_range_pct",
        )
    if cavity is not None and min(cavity) <= 0:
        raise CadError(
            "E_PARAM_RANGE", "Invalid cavity dimensions.", "Supply three positive lengths.", param="cavity_size_mm"
        )
    target = [b - a for a, b in zip(*bounds)]
    # Reference shrinkage to the tool dimension. Keep the two small
    # remainders separate when shrinkage is close to 100 percent.
    tool = list(cavity) if cavity is not None else [x * (200 / ((100 - low) + (100 - high))) for x in target]
    if not all(math.isfinite(x) for x in tool):
        raise CadError(
            "E_PARAM_RANGE",
            "Unrepresentable cavity dimensions.",
            "Check shrink_range_pct and model dimensions.",
            param="shrink_range_pct",
        )
    small = [x * ((100 - high) / 100) for x in tool]
    large = [x * ((100 - low) / 100) for x in tool]
    errors = [max(abs(a - x), abs(b - x)) for a, b, x in zip(small, large, target)]
    peak = max(errors)
    if peak < 8 * math.ulp(max(target)):
        peak = 0.0
    return {
        "target_size_mm": target,
        "cavity_size_mm": tool,
        "cavity_basis": "supplied" if cavity is not None else "midpoint",
        "finished_min_mm": small,
        "finished_max_mm": large,
        "max_size_error_mm": peak,
        "limiting_axis": "XYZ"[errors.index(max(errors))],
    }


@op(
    "check.molding",
    version="1.3.0",
    returns=_RETURNS,
    accepts=("mesh", "brep"),
    cost="slow",
    stability="stable",
    errors=("E_PARAM_RANGE", "E_PARAM_TYPE", "E_PROFILE_INVALID", "E_PARAM_MISSING"),
    findings=("MOLD_DRAFT", "MOLD_UNDERCUT", "MOLD_THIN_WALL", "MOLD_THICK_ZONE", "MOLD_SHARP_CORNER", "MOLD_SIZE"),
    keywords=(
        "injection moulding",
        "molding",
        "draft",
        "undercut",
        "mold pull direction",
        "side action",
        "wall thickness",
        "sink marks",
    ),
    validated_by=(
        _T + "test_sharp_internal_corners",
        _T + "test_side_hole_is_an_undercut",
        _T + "test_hollow_sphere_wall_ratio",
        _T + "test_undrafted_box_area_below_draft",
        _T + "test_one_degree_draft_against_two_rules",
        _T + "test_thin_wall_fails",
        _T + "test_nominal_wall_choice_controls_thick_zones",
        _T + "test_shrinkage_interval_in_tool_coordinates",
        _T + "test_missing_draft_does_not_report_zero",
    ),
    examples=[
        Example({"model": "fixture:side_hole_wall"}, expect={"undercut_area_mm2": (62.731, 1e-3)}),
        Example({"model": "fixture:draft_box", "min_draft_deg": 1.0}, expect={"area_below_draft_mm2": (0.0, 1e-6)}),
        Example(
            {
                "model": "fixture:box:x_mm=99,y_mm=49.5,z_mm=1.98",
                "shrink_range_pct": [0.5, 1.5],
                "size_tolerance_mm": 0.2,
            },
            expect={
                "cavity_size_mm[0]": (100, 1e-6),
                "finished_min_mm[0]": (98.5, 1e-6),
                "max_size_error_mm": (0.5, 1e-6),
            },
            note="A 100 mm cavity shrinks to 98.5 through 99.5 mm. The target tolerance is exceeded.",
        ),
    ],
)
def molding(
    ctx: Ctx,
    model: SolidIn,
    pull: Dir3 = "+z",  # type: ignore[assignment]
    parting: Literal["auto"] | float = "auto",
    min_draft_deg: DraftDeg = 1.0,
    molding: ProfileRef = "molding:generic_abs",
    wall_basis: Literal["measured", "profile"] = "measured",
    shrink_range_pct: Annotated[tuple[float, float], Unit("pct")] | None = None,
    cavity_size_mm: Point3 | None = None,
    size_tolerance_mm: NonNegLength | None = None,
) -> Result:
    """Can it be injection moulded? Draft, undercuts, walls, thick zones, sharp corners.

    Args:
        model: the part (a B-rep keeps its names).
        pull: the direction the mould opens.
        parting: "auto" or the parting height (mm) along pull.
        min_draft_deg: draft every face needs (or the profile's, if larger).
        molding: moulding profile.
        wall_basis: measured uses the median local wall. Profile uses the profile's nominal_wall_mm.
        shrink_range_pct: low and high linear shrinkage as percentages of the tool dimensions.
        cavity_size_mm: optional positive XYZ cavity dimensions. Otherwise compensate at the midpoint shrinkage.
        size_tolerance_mm: optional bilateral tolerance on each finished model extent. Requires shrink_range_pct.

    Notes:
        Draft uses measure.draft. An undercut releases from neither half. The shrinkage screen
        assumes a uniform linear change in the model axes. Flow, cooling, warpage and gates
        need separate review. Fillet detection uses labelled meshes or B-reps.
    """
    import numpy as np

    from cad_for_ai.lib.heightmap import molding as lib
    from cad_for_ai.lib.heightmap import visibility as vis
    from cad_for_ai.lib.printcheck import sls as walls_lib
    from cad_for_ai.lib.printcheck.cluster import LabelNamer, cluster_spots, num, summary_line

    source = ctx.load(model)
    if shrink_range_pct is None and (cavity_size_mm is not None or size_tolerance_mm is not None):
        raise CadError(
            "E_PARAM_MISSING",
            "Missing linear shrinkage range.",
            "Supply shrink_range_pct for the material and process.",
            param="shrink_range_pct",
        )
    shrink = _shrinkage(source.bbox(), shrink_range_pct, cavity_size_mm) if shrink_range_pct is not None else {}
    mesh = ctx.load(source, "mesh")
    prof = ctx.profile(molding)
    if prof.kind != "molding":
        raise CadError(
            "E_PARAM_TYPE",
            f"molding: {molding} is a {prof.kind} profile",
            "pass a moulding profile such as molding:generic_abs",
            param="molding",
            retry={"molding": "molding:generic_abs"},
        )
    try:
        p = vis.direction(pull)
    except (ValueError, TypeError) as exc:
        raise CadError(
            "E_PARAM_RANGE", "pull must be a non-zero direction", "pass +z or [x, y, z]", param="pull"
        ) from exc
    split = None if parting == "auto" else float(parting)
    data_p = prof.data
    m_profile = float(data_p.get("min_draft_deg", 0.0))
    m = max(float(min_draft_deg), m_profile)
    min_wall = float(data_p.get("min_wall_mm", 1.0))
    max_wall = data_p.get("max_wall_mm")
    max_ratio = data_p.get("max_wall_ratio")
    thick_ratio = float(data_p.get("max_thick_ratio", 2.0))
    corner_ratio = float(data_p.get("min_corner_r_ratio", 0.5))
    specified = data_p.get("nominal_wall_mm")
    if (
        not 0 <= m_profile <= 90
        or min_wall <= 0
        or (max_wall is not None and max_wall < min_wall)
        or (max_ratio is not None and max_ratio < 1)
        or thick_ratio <= 0
        or corner_ratio < 0
        or (specified is not None and specified <= 0)
        or (
            wall_basis == "profile"
            and specified is not None
            and (specified < min_wall or (max_wall is not None and specified > max_wall))
        )
    ):
        raise CadError(
            "E_PROFILE_INVALID",
            "The molding profile has inconsistent dimensions or ratios.",
            "Check wall dimensions, thickness ratios, draft angle and corner ratio.",
            param="molding",
        )
    if wall_basis == "profile" and specified is None:
        raise CadError(
            "E_PROFILE_INVALID",
            "The selected molding profile has no nominal_wall_mm.",
            "Supply a positive nominal_wall_mm or select wall_basis=measured.",
            param="molding",
        )

    draft = ctx.call("measure.draft", model=model, pull=pull, min_draft_deg=max(m - DRAFT_GUARD_DEG, 0.0))
    ctx.progress(0.2, "draft")
    cut = lib.undercut(mesh, p, split)
    ctx.progress(0.5, "undercuts")
    voxel, coarse = walls_lib.choose_voxel(mesh, 3.0 * min_wall)
    if coarse:
        ctx.warn("W_LOW_RESOLUTION", f"check.molding wall voxels coarsened to {voxel:.3g} mm for a large model")
    wall = walls_lib.walls(walls_lib.grid_for(mesh, voxel), mesh)
    spread = wall.samples if wall.samples is not None else wall.thin
    median = float(np.median(spread[:, 3])) if spread is not None and len(spread) else None
    nominal = specified if wall_basis == "profile" else median
    if nominal is None:
        nominal = min_wall
        ctx.warn("W_ESTIMATE", "No median wall sample is available. The corner rule uses min_wall_mm.")
    ctx.progress(0.8, "corners")
    corners = lib.sharp_corners(mesh, corner_ratio * nominal) if corner_ratio > 0 else []
    thick = cluster_spots(lib.thick_spots(wall.samples, thick_ratio * nominal))
    ratio = None
    if wall.min_mm is not None and wall.max_mm is not None and wall.min_mm > 0:
        ratio = wall.max_mm / wall.min_mm
    below = draft.data.get("area_below_mm2")
    data: dict[str, Any] = {
        **shrink,
        "molding": molding,
        "nominal_wall_mm": nominal,
        "wall_basis": "minimum" if wall_basis == "measured" and median is None else wall_basis,
        "median_wall_mm": median,
        "draft_limit_deg": m,
        "corner_limit_mm": corner_ratio * nominal,
        "thick_limit_mm": thick_ratio * nominal,
        "area_below_draft_mm2": below,
        "undercut_area_mm2": cut.area_mm2,
        "wall_min_mm": wall.min_mm,
        "wall_max_mm": wall.max_mm,
        "wall_ratio": ratio,
        "sharp_internal_corners": len(corners),
        "thick_zones": len(thick),
    }
    r = walls_lib.round_up
    accuracy = {
        "abs_mm": r(voxel / 2.0),
        "voxel_mm": r(voxel),
        "wall_min_mm": r(wall.min_accuracy_mm),
        "undercut_area_mm2": r(max(cut.bound_mm2, 1e-6)),
        "abs_deg": float((draft.accuracy or {}).get("abs_deg", 0.0) or 0.0),
    }
    if ratio is not None and wall.min_mm:
        accuracy["wall_ratio"] = r((voxel / 2.0 + ratio * wall.min_accuracy_mm) / wall.min_mm)
    checks = _checks(data, accuracy, min_wall, max_wall, max_ratio)
    if size_tolerance_mm is not None:
        if abs(data["max_size_error_mm"] - size_tolerance_mm) <= 8 * math.ulp(max(data["target_size_mm"])):
            data["max_size_error_mm"] = size_tolerance_mm
        checks.append(
            Check(
                "mold.max_size_error_mm",
                data["max_size_error_mm"],
                size_tolerance_mm,
                unit="mm",
                tol=0,
                why=f"worst predicted deviation on {data['limiting_axis']}",
            )
        )
    namer = LabelNamer(mesh)
    findings = _draft_findings(draft.data.get("faces"), m, mesh, p, below) if below is not None else []
    findings += _findings(mesh, cut, wall, min_wall, corner_ratio * nominal, corners, namer)
    findings += _thick_findings(thick, thick_ratio, nominal, namer)
    if size_tolerance_mm is not None and data["max_size_error_mm"] > size_tolerance_mm:
        findings.append(
            Finding(
                "MOLD_SIZE",
                "fail",
                value=data["max_size_error_mm"],
                limit=size_tolerance_mm,
                size=data["max_size_error_mm"] - size_tolerance_mm,
                unit="mm",
                hint=f"Review the cavity extent on {data['limiting_axis']} and the material shrinkage range.",
            )
        )
    parts = [
        f"draft {num(below, 4)} mm2 under {m:g} deg" if below is not None else "draft data incomplete",
        f"undercut {num(cut.area_mm2, 4)} mm2",
        None if wall.min_mm is None or wall.max_mm is None else f"wall {num(wall.min_mm)}-{num(wall.max_mm)} mm",
        f"sharp corners {len(corners)}" if corners else None,
        f"thick zones {len(thick)}" if thick else None,
    ]
    incomplete = wall.min_mm is None or wall.max_mm is None or (wall_basis == "measured" and median is None)
    if incomplete:
        ctx.warn("W_LOW_RESOLUTION", "Molding wall measurements are incomplete. Check the mesh and thin regions.")
        parts.insert(0, "wall data incomplete")
    if below is None or draft.verdict == "incomplete":
        incomplete = True
        ctx.warn("W_LOW_RESOLUTION", "Incomplete draft evidence. Review measure.draft before accepting this part.")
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


def _checks(data: dict[str, Any], acc: dict[str, float], min_wall: float, max_wall: Any, max_ratio: Any) -> list[Check]:
    from cad_for_ai.lib.printcheck.cluster import length_check

    out = [
        Check(
            "mold.undercut_area_mm2",
            data["undercut_area_mm2"],
            0.0,
            "<=",
            unit="mm2",
            tol=0.0,
            why="the mould cannot open over it without a side action",
        ),
    ]
    if data["area_below_draft_mm2"] is not None:
        out.insert(0, Check("mold.area_below_draft_mm2", data["area_below_draft_mm2"], 0.0, "<=", unit="mm2", tol=0.0))
    if data["wall_min_mm"] is not None:
        out.append(length_check("mold.wall_min_mm", data["wall_min_mm"], min_wall, accuracy=acc["wall_min_mm"]))
    if data["wall_max_mm"] is not None and max_wall is not None:
        widest, tol = data["wall_max_mm"], acc["abs_mm"]
        out.append(length_check("mold.wall_max_mm", widest, float(max_wall), "<=", accuracy=tol, sev="warn"))
    if data["wall_ratio"] is not None and max_ratio is not None:
        out.append(Check("mold.wall_ratio", data["wall_ratio"], float(max_ratio), "<=", unit="ratio", sev="warn"))
    out.append(Check("mold.thick_zones", data["thick_zones"], 0, "<=", sev="warn", why="thick zones sink and warp"))
    out.append(Check("mold.sharp_internal_corners", data["sharp_internal_corners"], 0, "<=", sev="warn"))
    return out


def _label_ref(mesh: Any) -> Any:
    def ref(place: Place) -> str | None:
        label = int(place.worst.data.get("label", 0) or 0)
        return mesh.names.name(label) if label else None

    return ref


def _corner_ref(mesh: Any) -> Any:
    from cad_for_ai.kernel.names import edge_name

    def ref(place: Place) -> str | None:
        labels = place.worst.data.get("labels") or ()
        names = [mesh.names.name(int(x)) for x in labels if int(x)]
        names = [n for n in names if n]
        if len(names) == 2 and names[0] != names[1]:
            return edge_name([names[0], names[1]])
        return names[0] if names else None

    return ref


def _face_ids(mesh: Any, ref: str) -> list[int]:
    try:
        return [int(i) for i in mesh.names.ids(str(ref))]
    except Exception:  # noqa: BLE001 - a ref the table does not hold has no triangles
        return []


def _face_at(mesh: Any, ids: list[int]) -> tuple[float, float, float] | None:
    import numpy as np

    if not ids:
        return None
    verts, tris, labels = mesh.arrays()
    sel = np.isin(labels, np.asarray(ids, dtype=labels.dtype))
    if not sel.any():
        return None
    c = verts[tris[sel].reshape(-1)].mean(axis=0)
    return (float(c[0]), float(c[1]), float(c[2]))


def _draft_findings(faces: Any, m: float, mesh: Any, pull: np.ndarray, total: float) -> list[Finding]:
    """One MOLD_DRAFT per face with area below the limit: the faces whose draft range (measure.draft) reaches
    under it, sized by their facet area with |draft| below the limit, scaled so the findings add up to
    area_below_draft_mm2 (faces whose range spans 0, such as a sphere, keep only their band near the parting)."""
    from cad_for_ai.lib.heightmap import molding as lib

    if not faces or total <= 0:
        return []
    cols = list(faces.get("cols") or [])
    if not {"ref", "min_deg", "max_deg", "area_mm2"} <= set(cols):
        return []
    i_ref, i_lo, i_hi, i_a = (cols.index(c) for c in ("ref", "min_deg", "max_deg", "area_mm2"))
    facets = lib.draft_below(mesh, pull, max(m - DRAFT_GUARD_DEG, 0.0))
    rows = []
    for row in faces.get("rows") or []:
        lo, hi = float(row[i_lo]), float(row[i_hi])
        least = 0.0 if lo <= 0.0 <= hi else min(abs(lo), abs(hi))
        if least >= m - DRAFT_GUARD_DEG:
            continue
        ids = _face_ids(mesh, str(row[i_ref]))
        rows.append((str(row[i_ref]), least, float(row[i_a]), ids, sum(facets.get(i, 0.0) for i in ids)))
    below = sum(r[4] for r in rows)
    weights = [r[4] for r in rows] if below > 0 else [r[2] for r in rows]
    scale = total / max(sum(weights), 1e-300)
    out = []
    for (ref, least, _, ids, _), w in zip(rows, weights):
        size = w * scale
        if size <= 0:
            continue
        out.append(
            Finding(
                "MOLD_DRAFT",
                "fail",
                at=_face_at(mesh, ids),
                size=size,
                value=least,
                limit=m,
                unit="deg",
                ref=ref,
                hint=f"{size:.4g} mm2 drafted under {m:g} deg (least {least:.2g}): taper it along the pull",
            )
        )
    return out


def _findings(
    mesh: Any,
    cut: lib.Undercut,
    wall: walls_lib.Walls,
    min_wall: float,
    corner_r: float,
    corners: list[Spot],
    namer: LabelNamer,
) -> list[Finding]:
    from cad_for_ai.lib.printcheck import sls as walls_lib
    from cad_for_ai.lib.printcheck.cluster import Spot, cluster_spots, findings_from

    out = findings_from(
        cluster_spots(cut.spots),
        "MOLD_UNDERCUT",
        "fail",
        namer=None,
        ref=_label_ref(mesh),
        hint="no mould half releases it: add a side action or open it along the pull",
    )
    thin = [Spot(x, y, z, min_wall - t, value=t) for x, y, z, t in walls_lib.thin_rows(wall, min_wall)]
    out += findings_from(
        cluster_spots(thin),
        "MOLD_THIN_WALL",
        "fail",
        namer=namer,
        unit="mm",
        size=lambda p: p.size_max,
        value=lambda p: min(s.value for s in p.spots if s.value is not None),
        limit=min_wall,
        hint=f"wall under {min_wall:g} mm does not fill: thicken it",
    )
    out += findings_from(
        cluster_spots(corners, radius_mm=0.0),
        "MOLD_SHARP_CORNER",
        "warn",
        namer=None,
        ref=_corner_ref(mesh),
        unit="mm",
        size=lambda p: p.worst.size,
        value=lambda p: p.worst.value,
        limit=corner_r,
        hint=f"internal corner: round it to r >= {corner_r:.2g} mm",
    )
    return out


def _thick_findings(thick: list[Place], ratio: float, nominal: float, namer: LabelNamer) -> list[Finding]:
    from cad_for_ai.lib.printcheck.cluster import findings_from

    return findings_from(
        thick,
        "MOLD_THICK_ZONE",
        "warn",
        namer=namer,
        unit="mm",
        size=lambda p: p.size_max,
        value=lambda p: p.size_max,
        limit=ratio * nominal,
        hint=f"over {ratio:g} x the {nominal:.2g} mm wall: core it out to an even wall",
    )
