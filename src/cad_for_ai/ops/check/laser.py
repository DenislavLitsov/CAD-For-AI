"""Laser-cut contour review and planning estimates."""

from __future__ import annotations

import math

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.core.types import FlatIn, LengthRange, NonNegLength, PlaneSpec, PosLength, ProfileRef, SolidIn

_RULES = {
    "open_contours": ("LASER_OPEN", "Close the path at the loose endpoint."),
    "duplicate_segments": ("LASER_DUPLICATE", "Remove repeated segments, including reversed copies."),
    "intersections": ("LASER_CROSSING", "Separate touching or crossing contours."),
    "min_feature_mm": ("LASER_SMALL_FEATURE", "Widen this outline or select a finer process."),
    "min_web_mm": ("LASER_THIN_WEB", "Increase spacing between contours."),
    "min_hole_d_mm": ("LASER_SMALL_HOLE", "Enlarge the opening or finish it separately."),
}

for _key, (_code, _hint) in _RULES.items():
    register_finding(_code, unit="mm" if _key.endswith("_mm") else "count", doc=_hint)
register_finding("LASER_BED_FIT", unit="mm", doc="cut path extents exceed the selected cutting bed")
register_finding("LASER_THICKNESS", unit="mm", doc="stock exceeds the selected process thickness limit")
register_finding("LASER_WEB_CONSUMED", unit="count", doc="the kerf consumes the entire web between paths")
register_finding("LASER_WEB_MARGIN", unit="mm", doc="the material left between paths is below the requested minimum")
register_finding("LASER_STOCK_MARGIN", unit="mm", doc="the cut envelope with kerf and edge margin exceeds the blank")


@op(
    "check.laser",
    version="1.3.0",
    aliases=("check.cut2d",),
    returns={
        "open_contours": Metric("count", "unclosed paths", priority=0),
        "duplicate_segments": Metric("count", "repeated straight segments after curve sampling", priority=0),
        "intersections": Metric("count", "self-crossings and touching paths"),
        "min_feature_mm": Metric("mm", "narrowest complete outline across flats"),
        "min_web_mm": Metric("mm", "minimum separation of distinct paths"),
        "remaining_web_mm": Metric("mm", "signed web left after one full kerf, null without a measured gap"),
        "min_hole_d_mm": Metric("mm", "smallest opening across flats"),
        "kerf_mm": Metric("mm", "profile cut width"),
        "kerf_range_mm": Metric("mm", "low and high cut width used for checks", "vec2"),
        "web_range_mm": Metric("mm", "remaining web at widest and narrowest cut, null without a gap", "vec2"),
        "worst_web_mm": Metric("mm", "least remaining material at maximum kerf, null without a gap"),
        "required_stock_mm": Metric("mm", "current XY extents including maximum kerf and both edge margins", "vec2"),
        "stock_margin_mm": Metric("mm", "stock width and height less required XY dimensions", "vec2"),
        "fits_stock": Metric("bool", "selected blank can contain the padded cut in this orientation"),
        "cut_length_mm": Metric("mm", "total path length, duplicates included", priority=0),
        "pierces": Metric("count", "one per joined path"),
        "cut2d": Metric("ref", "effective cutting profile"),
        "size_mm": Metric("mm", "cut path X and Y extents in the drawing plane", "vec2"),
        "bed_mm": Metric("mm", "available cutting bed dimensions, null without a profile limit", "vec2"),
        "fits_bed": Metric("bool", "current orientation fits the given cutting bed, null without a bed"),
        "fits_bed_rotated_deg": Metric("deg", "in-plane turn suggested in one-degree steps, null if none found"),
        "bed_excess_mm": Metric("mm", "maximum bed overshoot at the current orientation"),
        "stock_thickness_mm": Metric("mm", "explicit or measured thickness, null when unknown"),
        "max_thickness_mm": Metric("mm", "maximum profile thickness, null when unspecified"),
        "est_time_s": Metric("s", "travel along paths plus pierces, excluding repositioning"),
    },
    accepts=("flat", "sketch", "brep", "mesh"),
    stability="stable",
    errors=(
        "E_GEOM_EMPTY",
        "E_GEOM_OP_FAILED",
        "E_MODEL_INVALID",
        "E_PROFILE_INVALID",
        "E_PARAM_CONFLICT",
        "E_PARAM_RANGE",
        "W_ESTIMATE",
    ),
    findings=(
        *[code for code, hint in _RULES.values()],
        "LASER_BED_FIT",
        "LASER_THICKNESS",
        "LASER_WEB_CONSUMED",
        "LASER_WEB_MARGIN",
        "LASER_STOCK_MARGIN",
    ),
    keywords=("laser cutting", "kerf", "plasma", "waterjet", "DXF", "closed contours", "pierces", "2D cutting"),
    validated_by=(
        "tests/ops/check/test_laser.py::test_square",
        "tests/ops/check/test_laser.py::test_open",
        "tests/ops/check/test_laser.py::test_section",
        "tests/ops/check/test_laser.py::test_cut_bed_checks_actual_arc_extrema",
        "tests/ops/check/test_laser.py::test_unknown_stock_cannot_pass_a_thickness_limit",
        "tests/ops/check/test_laser.py::test_web_left_after_two_adjacent_cuts",
        "tests/ops/check/test_laser.py::test_negative_laser_profile_limits_do_not_pass",
        "tests/ops/check/test_laser.py::test_calibrated_kerf_controls_web_and_stock",
    ),
    examples=[
        Example(
            {"target": "fixture:box:x_mm=50,y_mm=50,z_mm=3"}, expect={"kerf_mm": (0.2, 0), "cut_length_mm": (200, 1e-6)}
        ),
        Example(
            {
                "target": "fixture:box:x_mm=50,y_mm=50,z_mm=3",
                "kerf_range_mm": [0.15, 0.25],
                "stock_mm": [54, 55],
                "edge_margin_mm": 2,
            },
            expect={
                "required_stock_mm[0]": (54.25, 1e-6),
                "stock_margin_mm[0]": (-0.25, 1e-6),
                "fits_stock": (False, 0),
            },
            note="At maximum cut width the blank falls short by 0.25 mm along X.",
        ),
        Example(
            {
                "target": "fixture:tube:od_mm=20,id_mm=10,h_mm=2",
                "kerf_range_mm": [0.15, 0.25],
                "min_remaining_web_mm": 4.9,
            },
            expect={"worst_web_mm": (4.75, 0.02)},
            note="A 5 mm nominal web between concentric contours falls below a 4.9 mm requirement.",
        ),
    ],
)
def laser(
    ctx: Ctx,
    target: FlatIn | SolidIn,
    cut2d: ProfileRef = "cut2d:co2_60w_generic",
    material: ProfileRef | None = None,
    thickness_mm: PosLength | None = None,
    plane: PlaneSpec | None = None,
    kerf_range_mm: LengthRange | None = None,
    min_remaining_web_mm: PosLength | None = None,
    stock_mm: LengthRange | None = None,
    edge_margin_mm: NonNegLength = 0,
) -> Result:
    """Check laser-cut contours, web spacing, kerf and estimated cutting time.

    Args:
        target: sketch, flat (CUT, SECTION or VISIBLE) or solid.
        cut2d: process profile.
        material: explicit stock profile to verify.
        thickness_mm: stock thickness for profile checks.
        plane: solid section, default midway across the thinnest bounding dimension.
        kerf_range_mm: measured low and high cut width enclosing the profile kerf.
        min_remaining_web_mm: required material between distinct paths after the widest cut.
        stock_mm: optional blank width and height in the current drawing axes.
        edge_margin_mm: extra material outside the cut on each edge of the blank.

    Notes:
        Bed limits use path centre lines. Stock size adds one maximum kerf and two margins per axis.
        Web assumes symmetric material removal without further path compensation. Check clamps separately.
    """
    from cad_for_ai.lib.rules2d import laser_rules as lib

    profile = ctx.profile(cut2d)
    if profile.kind != "cut2d":
        raise CadError("E_PROFILE_INVALID", "expected a cut2d profile", "use cut2d:co2_60w_generic", param="cut2d")
    if material and "material" not in ctx.defaulted:
        if ctx.profile(material).kind != "material":
            raise CadError(
                "E_PROFILE_INVALID", "expected a material profile", "choose the stock material", param="material"
            )
        stock = profile.get("material")
        if stock and stock != material:
            raise CadError(
                "E_PARAM_CONFLICT",
                f"{cut2d} expects {stock}",
                "select a cut2d profile for the chosen material",
                param="cut2d",
            )
    for key in (
        "kerf_mm",
        "min_feature_mm",
        "min_hole_d_mm",
        "min_web_mm",
        "speed_mm_s",
        "pierce_s",
        "thickness_mm",
        "max_thickness_mm",
    ):
        value = profile.get(key)
        if value is None:
            continue
        positive = key in ("thickness_mm", "max_thickness_mm", "speed_mm_s")
        if type(value) not in (float, int) or not math.isfinite(value) or value < 0 or (positive and value == 0):
            raise CadError(
                "E_PROFILE_INVALID",
                f"Invalid {key} in {cut2d}.",
                "Use positive stock dimensions and speed, and nonnegative path limits, kerf and pierce time.",
                param="cut2d",
            )
    drawing = lib.drawing(ctx, ctx.load(target), plane)
    data, spots = lib.analyze(drawing)
    footprint, over_at = lib.footprint(drawing, profile.get("bed_mm"))
    data.update(cut2d=cut2d, **footprint)
    kerf = float(profile["kerf_mm"])
    low, high = kerf_range_mm or (kerf, kerf)
    if not 0 <= low <= kerf <= high:
        raise CadError(
            "E_PARAM_RANGE",
            "The kerf interval must include the profile cut width.",
            f"Use 0 <= low <= {kerf:g} <= high in mm.",
            param="kerf_range_mm",
        )
    if stock_mm is not None and min(stock_mm) <= 0:
        raise CadError(
            "E_PARAM_RANGE", "Invalid stock dimensions.", "Supply positive width and height.", param="stock_mm"
        )
    speed = profile.get("speed_mm_s")
    pierce_s = profile.get("pierce_s")
    # Each centre line removes half a kerf on the facing edge. Never turn
    # a missing web measurement into a zero stock thickness.
    gap = data["min_web_mm"]
    remaining = None if gap is None else round(gap - kerf, 8)
    data.update(kerf_mm=kerf, est_time_s=None, remaining_web_mm=remaining)
    worst = None if gap is None else round(gap - high, 8)
    needed = [round(x + high + 2 * edge_margin_mm, 8) for x in data["size_mm"]]
    if not all(math.isfinite(x) for x in needed):
        raise CadError("E_PARAM_RANGE", "Blank dimensions exceed the numeric range.", "Check kerf and margin units.")
    data.update(
        kerf_range_mm=[low, high],
        web_range_mm=None if gap is None else [worst, round(gap - low, 8)],
        worst_web_mm=worst,
        required_stock_mm=needed,
    )
    if speed and pierce_s is not None:
        data["est_time_s"] = data["cut_length_mm"] / speed + data["pierces"] * pierce_s
    checks = []
    findings = []
    if stock_mm is not None:
        margins = [round(x - y, 8) for x, y in zip(stock_mm, needed)]
        fits = min(margins) >= 0
        data.update(stock_margin_mm=margins, fits_stock=fits)
        checks.append(Check("laser.fits_stock", fits, True, "=="))
        if not fits:
            axis = margins.index(min(margins))
            findings.append(
                Finding(
                    "LASER_STOCK_MARGIN",
                    "fail",
                    value=needed[axis],
                    limit=stock_mm[axis],
                    size=-margins[axis],
                    unit="mm",
                    hint="Review the blank, edge margins and largest measured kerf.",
                )
            )
    if data["fits_bed"] is not None:
        checks.append(
            Check("laser.fits_bed", data["fits_bed"], True, "==", why="cut path extents at the supplied orientation")
        )
    if over_at is not None:
        angle = data["fits_bed_rotated_deg"]
        findings.append(
            Finding(
                "LASER_BED_FIT",
                "fail",
                at=over_at,
                size=data["bed_excess_mm"],
                value=data["bed_excess_mm"],
                limit=0,
                unit="mm",
                hint=f"Rotate the drawing {angle:g} degrees in its plane and recheck."
                if angle is not None
                else "Use a larger cutting bed or split the cut paths.",
            )
        )
    thickness = thickness_mm if thickness_mm is not None else drawing.thickness
    maximum = profile.get("max_thickness_mm")
    data.update(stock_thickness_mm=thickness, max_thickness_mm=maximum)
    missing = maximum is not None and thickness is None
    if missing:
        ctx.warn("W_ESTIMATE", "Stock thickness is unknown. Pass thickness_mm to check the profile limit.")
    if min_remaining_web_mm is not None and worst is None:
        missing = True
        ctx.warn("W_ESTIMATE", "A web check needs at least two distinct measured paths.")
    if thickness is not None:
        if maximum is not None:
            checks.append(Check("laser.thickness_mm", thickness, maximum, "<=", unit="mm", tol=0))
            if thickness > maximum:
                findings.append(
                    Finding(
                        "LASER_THICKNESS",
                        "fail",
                        size=thickness - maximum,
                        value=thickness,
                        limit=maximum,
                        unit="mm",
                        hint="Verify the stock thickness and the process limit.",
                    )
                )
        if profile.get("thickness_mm") is not None and abs(thickness - profile["thickness_mm"]) > 1e-6:
            ctx.warn("W_ESTIMATE", f"{cut2d} assumes {profile['thickness_mm']:g} mm, stock is {thickness:g} mm.")
    for key, (code, hint) in _RULES.items():
        value = data[key]
        if value is None:
            continue
        length = key.endswith("_mm")
        limit = max(high, float(profile.get(key, 0))) if length else 0
        at = spots[key][0] if spots[key] else None
        if length:
            value, limit = round(value, 8), round(limit, 8)
        bad = value < limit if length else value > 0
        checks.append(
            Check(
                "laser." + key,
                value,
                limit,
                ">=" if length else "<=",
                unit="mm" if length else "",
                tol=0,
                at=at,
                why=hint,
            )
        )
        if bad:
            findings.append(
                Finding(
                    code,
                    "fail",
                    at=at,
                    count=1 if length else value,
                    size=limit - value if length else value,
                    value=value,
                    limit=limit,
                    unit="mm" if length else "count",
                    hint=hint,
                )
            )
    if worst is not None and (high > 0 or min_remaining_web_mm is not None):
        at = spots["min_web_mm"][0] if spots["min_web_mm"] else None
        checks.append(
            Check(
                "laser.worst_web_mm" if kerf_range_mm or min_remaining_web_mm is not None else "laser.remaining_web_mm",
                worst,
                min_remaining_web_mm or 0,
                ">=" if min_remaining_web_mm is not None else ">",
                unit="mm",
                tol=0,
                at=at,
                why="Two opposing cuts must leave material between them.",
            )
        )
        if min_remaining_web_mm is not None and 0 < worst < min_remaining_web_mm:
            findings.append(
                Finding(
                    "LASER_WEB_MARGIN",
                    "fail",
                    at=at,
                    size=min_remaining_web_mm - worst,
                    value=worst,
                    limit=min_remaining_web_mm,
                    unit="mm",
                    hint="Leave more web at the widest cut or recalibrate the process.",
                )
            )
        if worst <= 0:
            findings.append(
                Finding(
                    "LASER_WEB_CONSUMED",
                    "fail",
                    at=at,
                    size=1,
                    value=worst,
                    limit=0,
                    unit="mm",
                    hint="The estimated kerf leaves no web. Increase spacing and check compensation.",
                )
            )
    return Result(
        data=data,
        checks=checks,
        findings=findings,
        verdict="incomplete" if missing else None,
        method="estimate",
        accuracy={"abs_mm": 2 * lib.SAGITTA},
        summary=f"{data['cut_length_mm']:.6g} mm cut, {data['pierces']} pierces, {data['open_contours']} open, {data['duplicate_segments']} duplicates, {len(findings)} issues",
    )
