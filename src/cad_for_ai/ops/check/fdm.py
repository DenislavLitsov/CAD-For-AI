"""check.fdm: will it print on an FDM printer? Exact layer sections give overhangs, islands, thin regions, sparse
cores in necks, bridges, z and xy gaps between bodies, the first layer and the bed fit."""

from __future__ import annotations

import io
import math
from typing import TYPE_CHECKING, Annotated, Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import BED_FIT_DOC, CadError, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.core.types import EntitySel, MeshIn, PosLength, ProfileRef, Range, Unit

if TYPE_CHECKING:
    from cad_for_ai.lib.printcheck import fdm as lib
    from cad_for_ai.lib.printcheck.cluster import LabelNamer, Place

OverhangDeg = Annotated[float, Unit("deg"), Range(ge=0, le=90)]
ShareRatio = Annotated[float, Unit("ratio"), Range(ge=0, le=1)]
LayerCount = Annotated[int, Range(ge=0)]

register_finding("FDM_ISLAND", unit="mm2", doc="a region that starts in mid-air (under island_share_ratio supported)")
register_finding("FDM_OVERHANG", unit="mm2", doc="projected area of surfaces steeper than overhang_deg")
register_finding("FDM_THIN_1LINE", unit="mm2", doc="a region narrower than one line width: it does not print")
register_finding("FDM_THIN_2LINES", unit="mm2", doc="a region narrower than two line widths: fragile")
register_finding(
    "FDM_SPARSE_CORE", unit="mm2", doc="a neck whose core prints sparse (size: core; value: predicted fill)"
)
register_finding("FDM_BRIDGE", unit="mm", doc="a bridge longer than bridge_max_mm")
register_finding("FDM_Z_GAP", unit="count", doc="fewer empty layers than z_gap_layers between two bodies")
register_finding("FDM_GAP_FUSE", unit="mm", doc="bodies closer in a layer than the printer's pip_radial_mm (they fuse)")
register_finding("FDM_OFF_BED", unit="mm", doc="a body that does not touch the bed (size: its height above it)")
register_finding("FDM_BED_FIT", unit="mm", doc=BED_FIT_DOC)
register_finding("FDM_FIRST_LAYER_GAP", unit="mm", doc="first-layer pieces closer than elephant foot + one line")
register_finding("FDM_BELOW_BED", unit="mm", doc="with place=false, geometry below the bed plane z = 0")
register_finding("FDM_NO_LAYER", unit="mm", doc="a body no layer's mid-plane cuts: nothing prints (size: its height)")

_RETURNS = {
    "layers": Metric("count", "layers of the layer plan", priority=0),
    "bodies": Metric("count", "separate bodies"),
    "bodies_off_bed": Metric("count", "bodies whose lowest point is above the bed"),
    "fits_bed": Metric("bool", "fits the build volume as placed", priority=0),
    "fits_bed_rotated_deg": Metric("deg", "z rotation with the most clearance when it does not fit as placed"),
    "islands": Metric("count", "places where a layer starts in mid-air", priority=0),
    "overhang_mm2": Metric("mm2", "projected xy area steeper than overhang_deg", priority=0),
    "thin_under_1line_mm2": Metric("mm2", "xy area of regions narrower than one line"),
    "thin_under_2lines_mm2": Metric("mm2", "xy area of regions narrower than two lines"),
    "sparse_core_area_mm2": Metric("mm2", "largest sparse core of a flagged neck (0: none)"),
    "predicted_fill_min_ratio": Metric("ratio", "lowest predicted fill of a neck (null: no neck)"),
    "bridge_max_span_mm": Metric("mm", "longest bridge (null: none)"),
    "z_gap_min_layers": Metric("count", "fewest empty layers between counted bodies (null: none)"),
    "xy_gap_min_mm": Metric("mm", "smallest in-layer distance between bodies within 2 mm (null: none)"),
    "first_layer_contact_mm2": Metric("mm2", "area touching the bed"),
    "first_layer_gap_min_mm": Metric("mm", "smallest gap between first-layer pieces (null: one piece)"),
}


@op(
    "check.fdm",
    version="1.0.0",
    returns=_RETURNS,
    accepts=("mesh", "brep"),
    cost="slow",
    stability="stable",
    findings=(
        "FDM_ISLAND",
        "FDM_OVERHANG",
        "FDM_THIN_1LINE",
        "FDM_THIN_2LINES",
        "FDM_SPARSE_CORE",
        "FDM_BRIDGE",
        "FDM_Z_GAP",
        "FDM_GAP_FUSE",
        "FDM_OFF_BED",
        "FDM_BED_FIT",
        "FDM_FIRST_LAYER_GAP",
        "FDM_BELOW_BED",
        "FDM_NO_LAYER",
    ),
    keywords=(
        "3d printing",
        "printability",
        "overhang",
        "overhang map",
        "support",
        "islands",
        "thin walls",
        "bridges",
        "infill",
        "hollow neck",
        "print in place",
        "bed size",
    ),
    validated_by=(
        "tests/ops/check/test_fdm.py::test_roof_bridge_span",
        "tests/ops/check/test_fdm.py::test_bar_bed_fit_rotation",
        "tests/ops/check/test_fdm.py::test_thin_walls_by_line_count",
        "tests/ops/check/test_fdm.py::test_inverted_frustum_overhang",
        "tests/ops/check/test_fdm.py::test_sphere_overhang_is_the_projected_cap",
        "tests/ops/check/test_fdm.py::test_chamfer_45_raises_no_overhang",
        "tests/ops/check/test_fdm.py::test_t_bar_has_one_island_at_the_bar_underside",
        "tests/ops/check/test_fdm.py::test_neck_sparse_core_predicted_fill",
        "tests/ops/check/test_fdm.py::test_z_gap_counts_empty_mid_planes",
        "tests/ops/check/test_fdm.py::test_xy_gap_against_pip_radial",
        "tests/ops/check/test_fdm.py::test_what_ends_below_the_middle_of_a_layer_is_not_judged",
        "tests/ops/check/test_lengths_at_the_limit.py::test_a_gap_of_exactly_the_least_is_wide_enough",
    ),
    examples=[
        Example({"model": "fixture:t_bar"}, expect={"islands": (1, 0)}),
        Example({"model": "fixture:chamfer_block:angle_deg=45,segments=24"}, expect={"overhang_mm2": (0.0, 0.01)}),
        Example({"model": "fixture:neck"}, expect={"predicted_fill_min_ratio": (0.597, 0.01)}),
    ],
)
def fdm(
    ctx: Ctx,
    model: MeshIn,
    printer: ProfileRef = "printer:fdm_generic_0.4",
    layer_plan: str = "profile",
    overhang_deg: OverhangDeg = 45,
    z_gap_layers: LayerCount = 2,
    between: list[EntitySel] | None = None,
    bridge_max_mm: PosLength | None = None,
    island_share_ratio: ShareRatio = 0.03,
    place: bool = True,
    overhang_file: bool = False,
) -> Result:
    """Will it print on FDM? Overhangs, islands, thin walls, necks, gaps, bed fit.

    Args:
        model: the part (a B-rep keeps its names).
        printer: FDM printer profile.
        layer_plan: "profile" or "gcode:<toolpath ref>".
        overhang_deg: overhang limit from vertical.
        z_gap_layers: fewest empty layers between bodies.
        between: gap-check targets (default every body pair).
        bridge_max_mm: longest bridge (default printer's).
        island_share_ratio: least supported share of a region.
        place: drop it onto the bed (z = 0) first.
        overhang_file: save projected overhang triangles by layer in files.overhang (CSV).
    """
    from cad_for_ai.lib.printcheck import fdm as lib
    from cad_for_ai.lib.printcheck.cluster import LabelNamer, cluster_spots, summary_line
    from cad_for_ai.lib.printcheck.sls import process_profile, round_up

    source = ctx.load(model)
    mesh = ctx.load(source, "mesh")
    printer, prof = process_profile(
        ctx,
        printer,
        "fdm",
        "printer:fdm_generic_0.4",
        "check.fdm",
        fix="use check.sla or check.sls for resin and powder printers, or pass an fdm printer profile",
    )
    rules = _rules(prof, overhang_deg, z_gap_layers, bridge_max_mm, island_share_ratio)
    plan = _plan(ctx, prof, layer_plan)
    targets = _between(ctx, mesh, between) if between else None

    def tick(frac: float, note: str) -> None:
        ctx.progress(frac, note)

    rep = lib.analyse_fdm(mesh, plan, rules, place=place, between=targets, tick=tick, capture_overhang=overhang_file)
    namer = LabelNamer(mesh)
    islands = cluster_spots(rep.spots["island"])
    data = dict(rep.metrics)
    data["islands"] = len(islands)
    data = {key: data.get(key) for key in _RETURNS}
    findings = _findings(rep, islands, rules, namer)
    checks = _checks(data, rules, rep.resolution_mm)
    method = "tess" if getattr(source, "kind", "mesh") == "brep" else "exact_mesh"
    accuracy = {
        "abs_mm": 1e-3,
        "abs_mm2": 0.01,
        "overhang_mm2": round_up(max(0.01, rep.overhang_bound_mm2)),
        "abs_ratio": 0.005,
        "abs_deg": 0.3,
        "fits_bed_rotated_deg": 1.0,
        "bridge_max_span_mm": round_up(rep.resolution_mm),
    }
    parts = _parts(data)
    if unprinted := len(rep.spots["no_layer"]):
        parts.insert(0, f"{unprinted} {'body prints' if unprinted == 1 else 'bodies print'} nothing")
    summary = summary_line(checks, findings, accuracy, parts)
    files = {}
    raw = {}
    if overhang_file:
        import numpy as np

        triangles = lib.overhang_triangles(rep)
        buf = io.BytesIO()
        np.savetxt(
            buf,
            triangles,
            fmt="%.17g",
            delimiter=",",
            comments="",
            header="layer,z_mm,ax_mm,ay_mm,bx_mm,by_mm,cx_mm,cy_mm",
        )
        files["overhang"] = ctx.artifact("overhang", buf.getvalue(), ext="csv")
        raw["overhang"] = triangles
    return Result(
        data=data,
        checks=checks,
        findings=findings,
        method=method,
        accuracy=accuracy,
        summary=summary,
        files=files,
        raw=raw,
    )


def _parts(data: dict[str, Any]) -> list[str]:
    from cad_for_ai.lib.printcheck.cluster import num

    parts = [
        f"islands {data['islands']}",
        f"overhang {num(data['overhang_mm2'], 4)} mm2",
        f"thin {num(data['thin_under_1line_mm2'])}/{num(data['thin_under_2lines_mm2'])} mm2 (1/2 lines)",
    ]
    if data["predicted_fill_min_ratio"] is not None:
        parts.append(f"neck fill {num(data['predicted_fill_min_ratio'])}")
    if data["z_gap_min_layers"] is not None:
        parts.append(f"z gap {data['z_gap_min_layers']} layers")
    if data["xy_gap_min_mm"] is not None:
        parts.append(f"xy gap {num(data['xy_gap_min_mm'])} mm")
    if not data["fits_bed"]:
        parts.append("does not fit the bed")
    return parts


def _rules(
    prof: Any, overhang_deg: float, z_gap_layers: int, bridge_max_mm: float | None, share: float
) -> lib.FdmRules:
    from cad_for_ai.lib.printcheck import fdm as lib

    data = prof.data
    infill = data.get("infill") or {}
    bed = prof["bed_mm"]
    return lib.FdmRules(
        line_outer_mm=float(prof["line_width_mm.outer"]),
        line_inner_mm=float(prof["line_width_mm.inner"]),
        walls=int(prof["walls"]),
        top_layers=int(data.get("top_layers", 0) or 0),
        bottom_layers=int(data.get("bottom_layers", 0) or 0),
        density_ratio=float(prof["infill.density_ratio"]),
        solid_below_mm2=float(infill.get("solid_below_mm2", 0.0) or 0.0),
        overhang_deg=float(overhang_deg),
        island_share_ratio=float(share),
        z_gap_layers=int(z_gap_layers),
        bridge_max_mm=float(bridge_max_mm if bridge_max_mm is not None else data.get("bridge_max_mm", 10.0)),
        pip_radial_mm=float(prof["fit.pip_radial_mm"]),
        elephant_foot_mm=float(data.get("elephant_foot_mm", 0.0) or 0.0),
        bed_mm=(float(bed[0]), float(bed[1]), float(bed[2]) if len(bed) > 2 else math.inf),
    )


def _plan(ctx: Ctx, prof: Any, layer_plan: str) -> Any:
    from cad_for_ai.kernel.layers import LayerPlan

    text = str(layer_plan).strip()
    if text == "profile":
        return LayerPlan.from_profile(prof)
    if text.startswith("gcode:"):
        tp = ctx.load(text[len("gcode:") :], "toolpath")
        try:
            return LayerPlan.from_toolpath(tp)
        except ValueError as exc:
            raise CadError(
                "E_PARAM_RANGE", f"layer_plan: {exc}", "pass a toolpath with extrusion moves", param="layer_plan"
            ) from exc
    raise CadError(
        "E_PARAM_RANGE",
        f"layer_plan must be 'profile' or 'gcode:<toolpath ref>', not {layer_plan!r}",
        "pass layer_plan=profile",
        param="layer_plan",
        retry={"layer_plan": "profile"},
    )


def _between(ctx: Ctx, mesh: Any, between: list[str]) -> list[set[int]]:
    """Each `between` target as the set of bodies it selects (faces select the bodies that carry them)."""
    from cad_for_ai.lib.printcheck import fdm as lib

    labels = lib.body_labels(mesh)
    out: list[set[int]] = []
    for target in between:
        sel = ctx.entities(target, mesh)
        if sel.kind == "body":
            out.append({int(i) for i in sel.ids})
        elif sel.kind == "face":
            ids = {int(i) for i in sel.ids}
            out.append({b for b, labs in enumerate(labels) if labs & ids})
        else:
            raise CadError(
                "E_PARAM_TYPE",
                f"between target {target!r} selects {sel.kind}s; use faces or bodies",
                "pass face names, tags or bodies(...) selectors",
                param="between",
            )
    return out


def _findings(rep: lib.FdmReport, islands: list[Place], rules: lib.FdmRules, namer: LabelNamer) -> list[Finding]:
    from cad_for_ai.kernel.guards import below
    from cad_for_ai.lib.printcheck.cluster import Spot, cluster_spots, findings_from

    out: list[Finding] = []
    out += findings_from(
        islands,
        "FDM_ISLAND",
        "fail",
        namer=namer,
        hint="starts in mid-air: add support or a 45 deg chamfer",
    )
    out += findings_from(
        cluster_spots(rep.spots["below_bed"]),
        "FDM_BELOW_BED",
        "fail",
        namer=namer,
        hint="below the bed: move it up or pass place=true",
    )
    out += findings_from(
        cluster_spots(rep.spots["off_bed"]),
        "FDM_OFF_BED",
        "fail",
        namer=namer,
        size=lambda p: p.size_max,
        hint="the body floats above the bed: lower it or join it to the part",
    )
    out += findings_from(
        cluster_spots(rep.spots["no_layer"]),
        "FDM_NO_LAYER",
        "fail",
        namer=namer,
        size=lambda p: p.size_max,
        hint="no layer's mid-plane cuts it: nothing prints; make it at least one layer thick",
    )
    turn = rep.metrics.get("fits_bed_rotated_deg")
    out += findings_from(
        cluster_spots(rep.spots["bed"]),
        "FDM_BED_FIT",
        "fail",
        namer=None,
        size=lambda p: p.size_max,
        hint=(
            "larger than the build volume: rotate, scale or split it"
            if turn is None
            else f"does not fit as placed: turn it {turn:g} deg about z"
        ),
        fix=None if turn is None else (lambda p, ref: {"op": "model.transform", "with": {"rotate_deg": [0, 0, turn]}}),
        z_mm=False,
    )
    gaps = [g for g in rep.gaps if g["layers"] < rules.z_gap_layers]
    out += _gap_findings(gaps, rules, namer)
    fuse = [s for s in rep.spots["xy_gap"] if below(s.size, rules.pip_radial_mm)]
    out += findings_from(
        cluster_spots([Spot(s.x, s.y, s.z, rules.pip_radial_mm - s.size, value=s.size) for s in fuse]),
        "FDM_GAP_FUSE",
        "fail",
        namer=namer,
        unit="mm",
        size=lambda p: p.size_max,
        value=lambda p: min(s.value for s in p.spots if s.value is not None),
        limit=rules.pip_radial_mm,
        hint=f"bodies closer than {rules.pip_radial_mm:g} mm fuse: widen the gap",
    )
    out += findings_from(
        cluster_spots(rep.spots["thin_1line"]),
        "FDM_THIN_1LINE",
        "fail",
        namer=namer,
        size=lambda p: p.size_max,
        hint=f"narrower than one {rules.line_inner_mm:g} mm line: thicken it",
    )
    flagged = rep.spots["sparse_core"]
    out += findings_from(
        cluster_spots(flagged),
        "FDM_SPARSE_CORE",
        "warn",
        namer=namer,
        unit="ratio",
        size=lambda p: p.size_max,
        value=lambda p: min(s.value for s in p.spots if s.value is not None),
        limit=rules.min_fill_ratio,
        hint="hollow neck: add a solid_zone intent (print.zones) or more walls",
        fix=lambda p, ref: _zone_fix(p, ref, rules),
    )
    out += findings_from(
        cluster_spots(rep.spots["overhang"]),
        "FDM_OVERHANG",
        "warn",
        namer=namer,
        hint=f"steeper than {rules.overhang_deg:g} deg: chamfer it or add support",
    )
    out += findings_from(
        cluster_spots(rep.spots["thin_2lines"]),
        "FDM_THIN_2LINES",
        "warn",
        namer=namer,
        size=lambda p: p.size_max,
        hint=f"narrower than two {rules.line_inner_mm:g} mm lines: fragile",
    )
    long = [s for s in rep.spots["bridge"] if below(rules.bridge_max_mm, s.size, rep.resolution_mm)]
    out += findings_from(
        cluster_spots(long),
        "FDM_BRIDGE",
        "warn",
        namer=namer,
        unit="mm",
        size=lambda p: p.size_max,
        value=lambda p: p.size_max,
        limit=rules.bridge_max_mm,
        hint=f"bridge over {rules.bridge_max_mm:g} mm: add a pillar or support",
    )
    limit = rules.elephant_foot_mm + rules.line_outer_mm
    close = [s for s in rep.spots["first_layer_gap"] if below(s.size, limit)]
    out += findings_from(
        cluster_spots([Spot(s.x, s.y, s.z, limit - s.size, value=s.size) for s in close]),
        "FDM_FIRST_LAYER_GAP",
        "warn",
        namer=namer,
        unit="mm",
        size=lambda p: p.size_max,
        value=lambda p: min(s.value for s in p.spots if s.value is not None),
        limit=limit,
        hint="first-layer pieces this close merge (elephant foot): widen the gap",
    )
    return out


def _gap_findings(gaps: list[dict[str, Any]], rules: lib.FdmRules, namer: LabelNamer) -> list[Finding]:
    from cad_for_ai.lib.printcheck.cluster import Spot, cluster_spots, findings_from

    spots = [
        Spot(
            g["at"][0],
            g["at"][1],
            g["at"][2],
            float(rules.z_gap_layers - g["layers"]),
            value=float(g["layers"]),
            data={"need_mm": g["need_mm"], "gap_mm": g["gap_mm"]},
        )
        for g in gaps
    ]
    layers = int(rules.z_gap_layers)

    def fix(place: Place, ref: str | None) -> dict[str, Any] | None:
        needs = [s.data["need_mm"] for s in place.spots if s.data.get("need_mm") is not None]
        if not needs:
            return None
        return {"param": "gap_mm", "value": math.ceil(max(needs) * 100.0 + 1e-6) / 100.0}

    def hint(place: Place) -> str:
        f = fix(place, None)
        if f is None:
            return f"fewer than {layers} empty layers between the bodies: widen the gap"
        return f"raise the gap to {f['value']:.2f} mm ({layers} layers)"

    return findings_from(
        cluster_spots(spots),
        "FDM_Z_GAP",
        "fail",
        namer=namer,
        unit="count",
        size=lambda p: p.size_max,
        value=lambda p: min(s.value for s in p.spots if s.value is not None),
        limit=float(layers),
        hint=hint,
        fix=fix,
    )


def _zone_fix(place: Place, ref: str | None, rules: lib.FdmRules) -> dict[str, Any] | None:
    from cad_for_ai.lib.printcheck.sparse import neck_direction

    if not ref:
        return None
    direction = neck_direction(place.spots)
    return {
        "op": "model.intent",
        "with": {
            "kind": "solid_zone",
            "targets": [ref],
            "params": {
                "direction": [round(c, 6) for c in direction],
                "reach_mm": float(rules.reach_mm),
                "min_fill_ratio": float(rules.min_fill_ratio),
            },
        },
    }


def _checks(data: dict[str, Any], rules: lib.FdmRules, span_accuracy: float) -> list[Check]:
    from cad_for_ai.lib.printcheck.cluster import length_check

    out = [
        Check("fdm.islands", data["islands"], 0, "<=", why="layers that start in mid-air need support"),
        Check("fdm.bodies_off_bed", data["bodies_off_bed"], 0, "<="),
        Check("fdm.fits_bed", data["fits_bed"], True, "=="),
    ]
    if data["z_gap_min_layers"] is not None:
        out.append(Check("fdm.z_gap_min_layers", data["z_gap_min_layers"], rules.z_gap_layers, ">="))
    if data["xy_gap_min_mm"] is not None:
        out.append(length_check("fdm.xy_gap_min_mm", data["xy_gap_min_mm"], rules.pip_radial_mm))
    # zero-limit areas: specks are dropped before summing, so any residue is real (tol 0, no near band at 0)
    out.append(Check("fdm.thin_under_1line_mm2", data["thin_under_1line_mm2"], 0.0, "<=", unit="mm2", tol=0.0))
    out.append(Check("fdm.overhang_mm2", data["overhang_mm2"], 0.0, "<=", unit="mm2", sev="warn", tol=0.0))
    out.append(
        Check("fdm.thin_under_2lines_mm2", data["thin_under_2lines_mm2"], 0.0, "<=", unit="mm2", sev="warn", tol=0.0)
    )
    if data["predicted_fill_min_ratio"] is not None:
        out.append(
            Check(
                "fdm.predicted_fill_min_ratio",
                data["predicted_fill_min_ratio"],
                rules.min_fill_ratio,
                ">=",
                unit="ratio",
                sev="warn",
                why="necks with sparse cores are weak",
            )
        )
    if data["bridge_max_span_mm"] is not None:
        span = data["bridge_max_span_mm"]
        out.append(
            length_check("fdm.bridge_max_span_mm", span, rules.bridge_max_mm, "<=", accuracy=span_accuracy, sev="warn")
        )
    if data["first_layer_gap_min_mm"] is not None:
        limit = rules.elephant_foot_mm + rules.line_outer_mm
        out.append(length_check("fdm.first_layer_gap_min_mm", data["first_layer_gap_min_mm"], limit, sev="warn"))
    return out
