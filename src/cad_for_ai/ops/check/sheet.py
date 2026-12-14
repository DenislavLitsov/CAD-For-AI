"""Sheet-metal checks on the actual fold tangencies, free boundaries and holes."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.core.types import BrepIn, ProfileRef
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


@op(
    "check.sheet",
    version="1.0.0",
    returns={
        "thickness_mm": Metric("mm", "sheet thickness", priority=0),
        "bends": Metric("count", "cylindrical bend faces", priority=0),
        "min_bend_radius_mm": Metric("mm", "smallest inside radius", priority=0),
        "min_flange_mm": Metric("mm", "shortest straight leg from a bend tangent"),
        "min_hole_to_bend_mm": Metric("mm", "opening to bend tangent"),
        "min_hole_to_edge_mm": Metric("mm", "opening to outer free edge"),
        "min_hole_d_mm": Metric("mm", "smallest circular hole"),
        "missing_reliefs": Metric("count", "fold ends in material without relief"),
    },
    accepts=("brep",),
    requires=("brep",),
    stability="beta",
    errors=("E_KERNEL_MISMATCH", "E_PROFILE_INVALID", "E_GEOM_OP_FAILED"),
    findings=tuple(code for code, hint in _RULES.values()) + ("SHEET_RELIEF",),
    keywords=("bend radius", "flange", "hole distance", "sheet metal", "bend relief", "fabrication"),
    validated_by=("tests/ops/check/test_sheet.py::test_bracket", "tests/ops/check/test_sheet.py::test_hole_to_bend"),
    examples=[Example({"model": "fixture:part_sheet_l"}, expect={"bends": (1, 0), "min_bend_radius_mm": (2, 1e-6)})],
)
def sheet(ctx: Ctx, model: BrepIn, sheet: ProfileRef | None = None) -> Result:
    """Check sheet bends, straight legs, hole spacing and unrelieved fold ends.

    Args:
        model: reference sheet from sheet.base, sheet.flange or sheet.from_solid.
        sheet: sheet profile with shop limits. Defaults use model thickness and measured radii.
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
        if profile.kind != "sheet" or any(float(profile.get(k, 0)) < 0 for k in (*_RULES, "bend_radius_mm")):
            raise CadError(
                "E_PROFILE_INVALID",
                "invalid sheet limits",
                "use a sheet profile with nonnegative dimensions",
                param="sheet",
            )
        limits = dict(profile.data)
    t = part.sheet.thickness_mm
    try:
        bends, observations, missing = sheet_rules.inspect(part, limits)
    except (CadError, MemoryError):
        raise
    except Exception as exc:
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"checking sheet metal failed ({type(exc).__name__})",
            "use a developable sheet with planar walls and cylindrical bends",
            param="model",
        ) from exc
    data = {"thickness_mm": t, "bends": bends, "missing_reliefs": len(missing)}
    checks = [Check("sheet.missing_reliefs", len(missing), 0, "<=")]
    findings = [
        Finding("SHEET_RELIEF", "fail", at=at, ref=ref, size=1, hint="Add relief where the bend ends inside the blank.")
        for at, ref in missing
    ]
    if sheet:
        checks.append(
            Check(
                "sheet.thickness_mm",
                round(t, 8),
                round(limits["thickness_mm"], 8),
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
        if value < limit:
            findings.append(
                Finding(
                    code,
                    "fail",
                    at=worst.at,
                    ref=worst.ref,
                    size=limit - value,
                    value=value,
                    limit=limit,
                    unit="mm",
                    hint=hint,
                )
            )
    failed = sum(c.value < c.limit if c.cmp == ">=" else c.value != c.limit for c in checks)
    return Result(
        data=data,
        checks=checks,
        findings=findings,
        method="exact_brep",
        accuracy={"abs_mm": 1e-6},
        summary=f"{t:g} mm sheet, bends {bends}, missing reliefs {len(missing)}, failed limits {failed}",
    )
