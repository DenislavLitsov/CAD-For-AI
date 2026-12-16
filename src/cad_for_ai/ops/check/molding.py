"""check.molding: can it be injection moulded? Draft against the pull, undercuts from both mould halves, wall
thickness and its spread, thick zones and sharp internal corners."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.core.types import Dir3, ProfileRef, Range, SolidIn, Unit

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
}


@op(
    "check.molding",
    version="1.2.0",
    returns=_RETURNS,
    accepts=("mesh", "brep"),
    cost="slow",
    stability="beta",
    errors=("E_PARAM_RANGE", "E_PARAM_TYPE", "E_PROFILE_INVALID"),
    findings=("MOLD_DRAFT", "MOLD_UNDERCUT", "MOLD_THIN_WALL", "MOLD_THICK_ZONE", "MOLD_SHARP_CORNER"),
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
    ),
    examples=[
        Example({"model": "fixture:side_hole_wall"}, expect={"undercut_area_mm2": (62.731, 1e-3)}),
        Example({"model": "fixture:draft_box", "min_draft_deg": 1.0}, expect={"area_below_draft_mm2": (0.0, 1e-6)}),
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
) -> Result:
    """Can it be injection moulded? Draft, undercuts, walls, thick zones, sharp corners.

    Args:
        model: the part (a B-rep keeps its names).
        pull: the direction the mould opens.
        parting: "auto" or the parting height (mm) along pull.
        min_draft_deg: draft every face needs (or the profile's, if larger).
        molding: moulding profile.
        wall_basis: measured uses the median local wall. Profile uses the profile's nominal_wall_mm.

    Notes:
        Draft from measure.draft; undercut = surface neither half releases. Beta: no flow or cooling; fillets
        are found on labelled meshes and B-reps only.
    """
    import numpy as np

    from cad_for_ai.lib.heightmap import molding as lib
    from cad_for_ai.lib.heightmap import visibility as vis
    from cad_for_ai.lib.printcheck import sls as walls_lib
    from cad_for_ai.lib.printcheck.cluster import LabelNamer, cluster_spots, num, summary_line

    source = ctx.load(model)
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
    below = float(draft.data.get("area_below_mm2") or 0.0)
    data: dict[str, Any] = {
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
    checks = _checks(data, min_wall, max_wall, max_ratio)
    namer = LabelNamer(mesh)
    findings = _draft_findings(draft.data.get("faces"), m, mesh, p, below)
    findings += _findings(mesh, cut, wall, min_wall, corner_ratio * nominal, corners, namer)
    findings += _thick_findings(thick, thick_ratio, nominal, namer)
    parts = [
        f"draft {num(below, 4)} mm2 under {m:g} deg",
        f"undercut {num(cut.area_mm2, 4)} mm2",
        None if wall.min_mm is None or wall.max_mm is None else f"wall {num(wall.min_mm)}-{num(wall.max_mm)} mm",
        f"sharp corners {len(corners)}" if corners else None,
        f"thick zones {len(thick)}" if thick else None,
    ]
    incomplete = wall.min_mm is None or wall.max_mm is None or (wall_basis == "measured" and median is None)
    if incomplete:
        ctx.warn("W_LOW_RESOLUTION", "Molding wall measurements are incomplete. Check the mesh and thin regions.")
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


def _checks(data: dict[str, Any], min_wall: float, max_wall: Any, max_ratio: Any) -> list[Check]:
    out = [
        Check("mold.area_below_draft_mm2", data["area_below_draft_mm2"], 0.0, "<=", unit="mm2", tol=0.0),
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
    if data["wall_min_mm"] is not None:
        out.append(Check("mold.wall_min_mm", data["wall_min_mm"], min_wall, ">=", unit="mm"))
    if data["wall_max_mm"] is not None and max_wall is not None:
        out.append(Check("mold.wall_max_mm", data["wall_max_mm"], float(max_wall), "<=", unit="mm", sev="warn"))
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
