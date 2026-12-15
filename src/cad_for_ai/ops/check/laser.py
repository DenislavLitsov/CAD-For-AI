"""Laser-cut contour review and planning estimates."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_finding
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.core.types import FlatIn, PlaneSpec, PosLength, ProfileRef, SolidIn
from cad_for_ai.lib.rules2d import laser_rules as lib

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


@op(
    "check.laser",
    version="1.1.0",
    aliases=("check.cut2d",),
    returns={
        "open_contours": Metric("count", "unclosed paths", priority=0),
        "duplicate_segments": Metric("count", "repeated straight segments after curve sampling", priority=0),
        "intersections": Metric("count", "self-crossings and touching paths"),
        "min_feature_mm": Metric("mm", "narrowest complete outline across flats"),
        "min_web_mm": Metric("mm", "minimum separation of distinct paths"),
        "min_hole_d_mm": Metric("mm", "smallest opening across flats"),
        "kerf_mm": Metric("mm", "profile cut width"),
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
    stability="beta",
    errors=("E_GEOM_EMPTY", "E_PROFILE_INVALID", "E_PARAM_CONFLICT", "W_ESTIMATE"),
    findings=(*[code for code, hint in _RULES.values()], "LASER_BED_FIT", "LASER_THICKNESS"),
    keywords=("laser cutting", "kerf", "plasma", "waterjet", "DXF", "closed contours", "pierces", "2D cutting"),
    validated_by=(
        "tests/ops/check/test_laser.py::test_square",
        "tests/ops/check/test_laser.py::test_open",
        "tests/ops/check/test_laser.py::test_section",
        "tests/ops/check/test_laser.py::test_cut_bed_checks_actual_arc_extrema",
        "tests/ops/check/test_laser.py::test_unknown_stock_cannot_pass_a_thickness_limit",
    ),
    examples=[
        Example(
            {"target": "fixture:box:x_mm=50,y_mm=50,z_mm=3"}, expect={"kerf_mm": (0.2, 0), "cut_length_mm": (200, 1e-6)}
        )
    ],
)
def laser(
    ctx: Ctx,
    target: FlatIn | SolidIn,
    cut2d: ProfileRef = "cut2d:co2_60w_generic",
    material: ProfileRef | None = None,
    thickness_mm: PosLength | None = None,
    plane: PlaneSpec | None = None,
) -> Result:
    """Check laser-cut contours, web spacing, kerf and estimated cutting time.

    Args:
        target: sketch, flat (CUT, SECTION or VISIBLE) or solid.
        cut2d: process profile.
        material: explicit stock profile to verify.
        thickness_mm: stock thickness for profile checks.
        plane: solid section, default midway across the thinnest bounding dimension.

    Notes:
        Bed limits use path centre lines. Allow for kerf, clamps and the stock edge separately.
    """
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
    drawing = lib.drawing(ctx, ctx.load(target), plane)
    data, spots = lib.analyze(drawing)
    footprint, over_at = lib.footprint(drawing, profile.get("bed_mm"))
    data.update(cut2d=cut2d, **footprint)
    kerf = float(profile["kerf_mm"])
    speed = profile.get("speed_mm_s")
    pierce_s = profile.get("pierce_s")
    if kerf < 0 or (speed is not None and speed <= 0) or (pierce_s is not None and pierce_s < 0):
        raise CadError(
            "E_PROFILE_INVALID",
            "invalid kerf, speed or pierce time",
            "use positive speed and nonnegative kerf and pierce time",
            param="cut2d",
        )
    data.update(kerf_mm=kerf, est_time_s=None)
    if speed and pierce_s is not None:
        data["est_time_s"] = data["cut_length_mm"] / speed + data["pierces"] * pierce_s
    checks = []
    findings = []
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
    if maximum is not None and maximum <= 0:
        raise CadError(
            "E_PROFILE_INVALID",
            "Invalid maximum stock thickness.",
            "Choose a positive max_thickness_mm.",
            param="cut2d",
        )
    data.update(stock_thickness_mm=thickness, max_thickness_mm=maximum)
    missing = maximum is not None and thickness is None
    if missing:
        ctx.warn("W_ESTIMATE", "Stock thickness is unknown. Pass thickness_mm to check the profile limit.")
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
        limit = max(kerf, float(profile.get(key, 0))) if length else 0
        at = spots[key][0] if spots[key] else None
        bad = value < limit - 1e-8 if length else value > 0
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
    return Result(
        data=data,
        checks=checks,
        findings=findings,
        verdict="incomplete" if missing else None,
        method="estimate",
        accuracy={"abs_mm": 2 * lib.SAGITTA},
        summary=f"{data['cut_length_mm']:.6g} mm cut, {data['pierces']} pierces, {data['open_contours']} open, {data['duplicate_segments']} duplicates, {len(findings)} issues",
    )
