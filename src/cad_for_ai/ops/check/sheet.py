"""Sheet-metal checks on the actual fold tangencies, free boundaries and holes."""

from __future__ import annotations

from typing import Annotated

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Finding, Result, check_status
from cad_for_ai.core.types import BrepIn, NonNegLength, ProfileRef, Range
from cad_for_ai.lib.rules2d import sheet_rules

_RULES = {
    "min_bend_radius_mm": ("SHEET_BEND_RADIUS", "Increase the inside bend radius."),
    "min_flange_mm": ("SHEET_SHORT_FLANGE", "Lengthen the straight portion next to the bend."),
    "min_hole_to_bend_mm": ("SHEET_HOLE_BEND", "Move the opening away from the bend tangent."),
    "min_hole_to_edge_mm": ("SHEET_HOLE_EDGE", "Leave more stock between the opening and free edge."),
    "min_hole_d_mm": ("SHEET_SMALL_HOLE", "Enlarge the hole or drill it after forming."),
}

for _code, _hint in _RULES.values():
    register_finding(_code, unit="mm", doc=_hint)
register_finding("SHEET_RELIEF", unit="count", doc="a fold ends inside material without an opening")


register_finding("SHEET_THICKNESS", unit="mm", doc="difference between actual sheet thickness and selected profile")
register_finding("SHEET_ALLOWANCE", unit="mm", doc="bend allowance change beyond the supplied per-bend tolerance")


@op(
    "check.sheet",
    version="1.3.0",
    returns={
        "thickness_mm": Metric("mm", "sheet thickness", priority=0),
        "bends": Metric("count", "cylindrical bend faces", priority=0),
        "min_bend_radius_mm": Metric("mm", "smallest inside radius", priority=0),
        "min_flange_mm": Metric("mm", "shortest straight leg from a bend tangent"),
        "min_hole_to_bend_mm": Metric("mm", "opening to bend tangent"),
        "min_hole_to_edge_mm": Metric("mm", "opening to outer free edge"),
        "min_hole_d_mm": Metric("mm", "smallest circular hole"),
        "missing_reliefs": Metric("count", "fold ends in material without relief"),
        "sheet": Metric("ref", "shop profile used, null for geometric defaults"),
        "model_k_factor": Metric("factor", "neutral axis fraction used by the model"),
        "profile_k_factor": Metric("factor", "selected shop neutral axis fraction, null when absent"),
        "shop_k_factor": Metric("factor", "effective reference K-factor for comparing bend allowances"),
        "max_allowance_change_mm": Metric("mm", "largest absolute per-bend change at the reference K-factor"),
        "bend_allowances": Metric(
            "table", "reference, angle, radius, model and shop lengths and signed difference", "table", 2
        ),
        "tightest_rule": Metric("str", "dimensional rule with the least remaining margin, null without features"),
        "tightest_margin_mm": Metric("mm", "lowest actual minus limit across the dimensional feature rows"),
        "measurements": Metric("table", "per-feature measurements, limits, signed margins and locations", "table", 2),
    },
    accepts=("brep",),
    requires=("brep",),
    stability="stable",
    errors=("E_KERNEL_MISMATCH", "E_PROFILE_INVALID", "E_GEOM_OP_FAILED", "E_PARAM_MISSING", "E_PARAM_RANGE"),
    findings=tuple(code for code, hint in _RULES.values()) + ("SHEET_RELIEF", "SHEET_THICKNESS", "SHEET_ALLOWANCE"),
    keywords=("bend radius", "flange", "hole distance", "sheet metal", "bend relief", "fabrication"),
    validated_by=(
        "tests/ops/check/test_sheet.py::test_bracket",
        "tests/ops/check/test_sheet.py::test_hole_to_bend",
        "tests/ops/check/test_sheet.py::test_all_violating_openings_are_located",
        "tests/ops/check/test_sheet.py::test_split_circle_and_slot_are_distinguished",
        "tests/ops/check/test_sheet.py::test_invalid_neutral_axis_is_not_accepted",
        "tests/ops/check/test_sheet.py::test_shop_allowance_matches_two_flat_patterns",
    ),
    examples=[
        Example({"model": "fixture:part_sheet_l"}, expect={"bends": (1, 0), "min_bend_radius_mm": (2, 1e-6)}),
        Example(
            {"model": "fixture:part_sheet_l", "shop_k_factor": 0.325, "allowance_tolerance_mm": 0.3},
            expect={"max_allowance_change_mm": (0.54977871, 1e-6), "bend_allowances[0].angle_deg": (90, 1e-6)},
            note="A 90 degree bend in 2 mm material exceeds the requested allowance tolerance.",
        ),
    ],
)
def sheet(
    ctx: Ctx,
    model: BrepIn,
    sheet: ProfileRef | None = None,
    shop_k_factor: Annotated[float, Range(ge=0, le=1)] | None = None,
    allowance_tolerance_mm: NonNegLength | None = None,
) -> Result:
    """Check sheet bends, straight legs, hole spacing and unrelieved fold ends.

    Args:
        model: reference sheet from sheet.base, sheet.flange or sheet.from_solid.
        sheet: sheet profile with shop limits. Defaults use model thickness and measured radii.
        shop_k_factor: optional measured neutral axis fraction. Overrides the profile value for comparison only.
        allowance_tolerance_mm: maximum absolute length change allowed per bend. Requires a shop or profile K-factor.

    Notes:
        Tightest margin covers measured feature minimums. Check thickness and reliefs separately.
        Compare bend_allowances at the actual model thickness. These per-bend changes do not
        sum to a general blank dimension. Unfold the model for the true layout.
    """
    part = ctx.load(model, "brep")
    if part.sheet is None:
        raise CadError(
            "E_KERNEL_MISMATCH",
            "check.sheet requires a sheet-metal reference shell",
            "convert a constant-thickness solid with sheet.from_solid first",
            param="model",
            retry={"op": "sheet.from_solid", "with": {"model": model}}
            if isinstance(model, str)
            else {"op": "sheet.from_solid"},
        )
    limits = {}
    if sheet:
        profile = ctx.profile(sheet)
        if (
            profile.kind != "sheet"
            or profile["thickness_mm"] <= 0
            or not 0 <= profile.get("k_factor", 0.5) <= 1
            or any(
                float(profile.get(k, 0)) < 0 for k in (*_RULES, "bend_radius_mm", "relief_width_mm", "relief_depth_mm")
            )
        ):
            raise CadError(
                "E_PROFILE_INVALID",
                "invalid sheet limits",
                "Use positive thickness, nonnegative rule dimensions and a k_factor between zero and one.",
                param="sheet",
            )
        limits = dict(profile.data)
    t = part.sheet.thickness_mm
    target_k = shop_k_factor if shop_k_factor is not None else limits.get("k_factor")
    if allowance_tolerance_mm is not None and target_k is None:
        raise CadError(
            "E_PARAM_MISSING",
            "No shop K-factor.",
            "Pass shop_k_factor or a sheet profile with k_factor.",
            param="shop_k_factor",
        )
    try:
        folds, observations, missing = sheet_rules.inspect(part, limits)
    except (CadError, MemoryError):
        raise
    except Exception as exc:
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"checking sheet metal failed ({type(exc).__name__})",
            "use a developable sheet with planar walls and cylindrical bends",
            param="model",
        ) from exc
    bends = len(folds)
    data = {"thickness_mm": t, "bends": bends, "missing_reliefs": len(missing), "sheet": sheet}
    data.update(model_k_factor=part.sheet.k_factor, profile_k_factor=limits.get("k_factor"))
    rows = []
    data["measurements"] = {"cols": ["metric", "value_mm", "limit_mm", "margin_mm", "ref", "at_mm"], "rows": rows}
    checks = [Check("sheet.missing_reliefs", len(missing), 0, "<=")]
    findings = [
        Finding("SHEET_RELIEF", "fail", at=at, ref=ref, size=1, hint="Add relief where the bend ends inside the blank.")
        for at, ref in missing
    ]
    if target_k is not None:
        from cad_for_ai.lib.sheet.flatten import allowance

        changes = []
        for bend in folds:
            model_ba = allowance(bend.angle_deg, bend.radius_mm, t, part.sheet.k_factor)
            shop_ba = allowance(bend.angle_deg, bend.radius_mm, t, target_k)
            delta = shop_ba - model_ba
            changes.append([bend.ref, bend.angle_deg, bend.radius_mm, model_ba, shop_ba, delta])
            if allowance_tolerance_mm is not None and abs(delta) > allowance_tolerance_mm:
                findings.append(
                    Finding(
                        "SHEET_ALLOWANCE",
                        "fail",
                        ref=bend.ref,
                        at=bend.at,
                        size=abs(delta) - allowance_tolerance_mm,
                        value=abs(delta),
                        limit=allowance_tolerance_mm,
                        unit="mm",
                        hint="Compare the shop K-factor and the unfolded length at this bend.",
                    )
                )
        greatest = max((abs(row[-1]) for row in changes), default=0.0)
        data.update(
            shop_k_factor=target_k,
            max_allowance_change_mm=greatest,
            bend_allowances={
                "cols": ["ref", "angle_deg", "radius_mm", "model_mm", "shop_mm", "change_mm"],
                "rows": changes,
            },
        )
        if allowance_tolerance_mm is not None:
            checks.append(Check("sheet.max_allowance_change_mm", greatest, allowance_tolerance_mm, "<=", "mm", tol=0))
    if sheet:
        actual, target = round(t, 8), round(limits["thickness_mm"], 8)
        if actual != target:
            findings.append(
                Finding(
                    "SHEET_THICKNESS",
                    "fail",
                    value=actual,
                    limit=target,
                    unit="mm",
                    size=abs(actual - target),
                    hint="Check stock thickness against the material selected for the part.",
                )
            )
        checks.append(
            Check(
                "sheet.thickness_mm",
                actual,
                target,
                "==",
                unit="mm",
                tol=0,
                why="match the sheet profile thickness",
            )
        )
    for name, (code, hint) in _RULES.items():
        subset = [v for v in observations if v.metric == name]
        data[name] = min((v.value for v in subset), default=None)
        if not subset:
            continue
        worst = min(subset, key=lambda v: v.value - v.limit)
        value, limit = round(worst.value, 7), round(worst.limit, 7)
        checks.append(
            Check("sheet." + name, value, limit, ">=", unit="mm", tol=0, ref=worst.ref, at=worst.at, why=hint)
        )
        for item in sorted(subset, key=lambda obs: (obs.value - obs.limit, obs.at)):
            value, limit = round(item.value, 7), round(item.limit, 7)
            rows.append([name, item.value, item.limit, round(value - limit, 7), item.ref, list(item.at)])
            if value >= limit:
                continue
            findings.append(
                Finding(
                    code,
                    "fail",
                    at=item.at,
                    ref=item.ref,
                    size=limit - value,
                    value=value,
                    limit=limit,
                    unit="mm",
                    hint=hint,
                )
            )
    tightest = min(rows, key=lambda row: row[3], default=None)
    data.update(tightest_rule=tightest[0] if tightest else None, tightest_margin_mm=tightest[3] if tightest else None)
    failed = sum(check_status(c)[0] == "fail" for c in checks)
    return Result(
        data=data,
        checks=checks,
        findings=findings,
        method="exact_brep",
        accuracy={"abs_mm": 1e-6},
        summary=f"{t:g} mm sheet, bends {bends}, missing reliefs {len(missing)}, failed limits {failed}",
    )
