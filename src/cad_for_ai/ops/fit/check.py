"""Measure cylindrical faces and compare them against ISO size limits."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import NonNegLength, OneFace, PosLength
from cad_for_ai.lib.fits.iso286 import band, limits
from cad_for_ai.lib.fits.surface import diameter_span


@dataclass(frozen=True)
class _Wall:
    diameter: float
    residual: float
    mesh: bool
    span: tuple[float, float]


def _measure(ctx: Ctx, selector: str, role: str) -> _Wall:
    try:
        item = ctx.entities(selector, one=True)
    except CadError as err:
        err.param = role
        raise
    if item.kind != "face" or len(item.ids) != 1:
        raise CadError("E_PARAM_TYPE", f"{role} must be a single face", "select one cylindrical wall", param=role)
    source = getattr(item.model.provenance, "units_source", None) or item.model.meta.get("units_source")
    if source == "assumed" and not any(w["code"] == "W_UNITS_ASSUMED" for w in ctx.warnings):
        ctx.warn("W_UNITS_ASSUMED", f"Imported {role} units were assumed to be mm.", units="mm")
    props = item.model.face_props(item.ids[0])
    if props.type != "cyl" or props.radius_mm is None or props.convex != (role == "shaft"):
        wall = "inside" if role == "hole" else "outside"
        raise CadError(
            "E_PARAM_TYPE", f"expected a cylindrical {role}", "select the " + wall + " cylinder wall", param=role
        )
    diameter = 2 * props.radius_mm
    mesh = item.model.kind == "mesh"
    span = diameter_span(item.model, props, ctx.check_cancel) if mesh else (diameter, diameter)
    return _Wall(diameter, max(1e-9, 2 * float(props.fit_rms_mm or 0)), mesh, span)


@op(
    "fit.check",
    version="1.2.0",
    returns={
        "hole_d_mm": Metric("mm", "measured hole diameter"),
        "shaft_d_mm": Metric("mm", "measured shaft diameter"),
        "nominal_mm": Metric("mm", "basic size used for ISO limits"),
        "hole_ok": Metric("bool", "hole within its limits", priority=0),
        "shaft_ok": Metric("bool", "shaft within its limits", priority=0),
        "clearance_mm": Metric("mm", "diametral gap, negative for interference", priority=0),
        "basis": Metric("enum", "fitted diameters or wall surface ranges used for checks"),
        "hole_limits_mm": Metric("mm", "permitted hole diameter limits", "vec2"),
        "shaft_limits_mm": Metric("mm", "permitted shaft diameter limits", "vec2"),
        "hole_surface_mm": Metric("mm", "twice minimum and maximum radius on the selected inside wall", "vec2"),
        "shaft_surface_mm": Metric("mm", "twice minimum and maximum radius on the selected outside wall", "vec2"),
        "hole_range_mm": Metric("mm", "hole range checked, including supplied variation", "vec2"),
        "shaft_range_mm": Metric("mm", "shaft range checked, including supplied variation", "vec2"),
        "clearance_range_mm": Metric("mm", "conservative diametral difference for the checked ranges", "vec2", 0),
        "hole_margin_mm": Metric("mm", "least signed distance of the hole range from either diameter limit"),
        "shaft_margin_mm": Metric("mm", "least signed distance of the shaft range from either diameter limit"),
        "axis_offset_mm": Metric("mm", "supplied upper bound on parallel-axis offset"),
        "radial_gap_range_mm": Metric("mm", "signed radial gap bounds including the offset allowance", "vec2"),
        "radial_margin_mm": Metric("mm", "lower radial bound minus requested clearance, null without a requirement"),
    },
    stability="beta",
    errors=("E_PARAM_RANGE", "E_PARAM_TYPE", "W_ESTIMATE"),
    keywords=(
        "hole tolerance",
        "shaft size",
        "bore fit",
        "diameter tolerance",
        "ISO 286",
        "facet",
        "manufacturing variation",
        "axis offset",
        "radial clearance",
        "eccentricity",
    ),
    validated_by=(
        "tests/ops/fit/test_check.py::test_conforming",
        "tests/ops/fit/test_check.py::test_polygon_envelope",
        "tests/ops/fit/test_check.py::test_variation_at_limits",
        "tests/ops/fit/test_check.py::test_radial_clearance_consumes_the_full_axis_offset",
        "tests/ops/fit/test_check.py::test_radial_allowance_does_not_double_count_diameter_variation",
        "tests/integration/test_imported_features.py::test_imported_fit_lower_bound_matches_nearest_brep_points",
    ),
    examples=[
        Example(
            {
                "hole": "fixture:tube:id_mm=10::tube.inner",
                "shaft": "fixture:cylinder:r_mm=4.996::cylinder.wall",
                "nominal_mm": 10,
            },
            expect={"clearance_mm": (0.008, 1e-6)},
        ),
        Example(
            {
                "hole": "fixture:tube:id_mm=10.008,segments=256::tube.inner",
                "shaft": "fixture:cylinder:r_mm=4.995,segments=256::cylinder.wall",
                "nominal_mm": 10,
                "basis": "surface",
                "hole_variation_mm": 0.003,
                "shaft_variation_mm": 0.002,
            },
            expect={"clearance_mm": (0.018, 1e-7), "clearance_range_mm[0]": (0.0122464, 1e-6)},
            note="apply independent diameter variation to the faceted wall range",
        ),
        Example(
            {
                "hole": "fixture:tube:id_mm=10.008::tube.inner",
                "shaft": "fixture:cylinder:r_mm=4.995::cylinder.wall",
                "nominal_mm": 10,
                "axis_offset_mm": 0.006,
                "min_radial_gap_mm": 0.004,
            },
            expect={
                "clearance_mm": (0.018, 1e-8),
                "radial_gap_range_mm[0]": (0.003, 1e-8),
                "radial_margin_mm": (-0.001, 1e-8),
            },
            note="Both fitted diameters meet their limits, but the offset leaves less than the required radial gap.",
        ),
    ],
)
def check(
    ctx: Ctx,
    hole: OneFace,
    shaft: OneFace,
    fit: str = "H7/g6",
    nominal_mm: PosLength | None = None,
    basis: Literal["fit", "surface"] = "fit",
    hole_variation_mm: NonNegLength = 0.0,
    shaft_variation_mm: NonNegLength = 0.0,
    axis_offset_mm: NonNegLength = 0.0,
    min_radial_gap_mm: NonNegLength | None = None,
) -> Result:
    """Check two cylindrical diameters against an ISO 286 fit.

    Args:
        hole: inside wall selector.
        shaft: outside wall selector.
        fit: hole/shaft tolerance classes.
        nominal_mm: drawing size. Defaults to hole rounded to the nearest whole mm above 0.
        basis: fit uses fitted diameters. Surface checks twice the radial extrema on each selected wall.
        hole_variation_mm: symmetric change in hole diameter, each way.
        shaft_variation_mm: symmetric change in shaft diameter, each way.
        axis_offset_mm: maximum radial separation of parallel axes. A supplied allowance, not measured placement.
        min_radial_gap_mm: optionally require this much clearance after size variation and offset.

    Notes:
        Use nominal_mm from the drawing. clearance_mm always describes the fitted cylinders.
        Check actual placement separately. With no radial requirement only the size checks determine the verdict.
    """
    if fit.count("/") != 1:
        raise CadError("E_PARAM_RANGE", "expected a hole/shaft pair", "use fit=H7/g6", param="fit")
    bore, pin = _measure(ctx, hole, "hole"), _measure(ctx, shaft, "shaft")
    h, s = bore.diameter, pin.diameter
    if nominal_mm is None:
        nominal_mm = float(max(1, round(h)))
        ctx.warn("W_ESTIMATE", f"Assuming nominal_mm={nominal_mm:g} from hole. Set nominal_mm from the drawing.")
    try:
        pair = limits(band(ctx, nominal_mm), nominal_mm, *fit.split("/"))
    except CadError as err:
        if err.param in ("hole", "shaft"):
            raise CadError(err.code, err.msg, err.fix, param="fit") from err
        raise
    checks = []
    data = {"hole_d_mm": h, "shaft_d_mm": s, "nominal_mm": nominal_mm, "clearance_mm": h - s, "basis": basis}
    for key, wall, variation in (("hole", bore, hole_variation_mm), ("shaft", pin, shaft_variation_mm)):
        lo, hi = pair[key + "_min_mm"], pair[key + "_max_mm"]
        start, end = wall.span if basis == "surface" else (wall.diameter, wall.diameter)
        if variation >= start:
            raise CadError(
                "E_PARAM_RANGE",
                f"The {key} variation permits a nonpositive diameter.",
                "Use a diameter half-width smaller than the minimum diameter.",
                param=key + "_variation_mm",
            )
        lower, upper = start - variation, end + variation
        ok = lo - 1e-9 <= lower and upper <= hi + 1e-9
        data[key + "_limits_mm"] = [lo, hi]
        data[key + "_surface_mm"] = list(wall.span)
        data[key + "_range_mm"] = [lower, upper]
        data[key + "_ok"] = ok
        data[key + "_margin_mm"] = min(lower - lo, hi - upper)
        checks.append(Check("fit." + key + "_ok", ok, True, "==", why=f"{lo:.10g} to {hi:.10g} mm"))
        if (
            basis == "fit"
            and ok
            and wall.mesh
            and (wall.span[0] - variation < lo - 1e-9 or wall.span[1] + variation > hi + 1e-9)
        ):
            ctx.warn("W_ESTIMATE", f"The fitted {key} passes but its facets cross a size limit. Check basis=surface.")
        elif wall.residual > 1e-9 and min(abs(lower - lo), abs(upper - hi)) <= wall.residual:
            ctx.warn("W_ESTIMATE", f"{key} mesh fit error overlaps an ISO limit. Check the original B-rep.")
    h0, h1 = data["hole_range_mm"]
    s0, s1 = data["shaft_range_mm"]
    data["clearance_range_mm"] = [h0 - s1, h1 - s0]
    # Diameter uncertainties affect both opposite faces. A centre offset
    # consumes its full radial amount on the narrow side.
    near, far = (h0 - s1) / 2 - axis_offset_mm, (h1 - s0) / 2 + axis_offset_mm
    data["axis_offset_mm"] = axis_offset_mm
    data["radial_gap_range_mm"] = [near, far]
    data["radial_margin_mm"] = None
    if min_radial_gap_mm is not None:
        margin = near - min_radial_gap_mm
        # A boundary constructed from two nearly equal diameters can differ
        # from a stated nominal gap by a few floating-point steps.
        if abs(margin) < 1e-12:
            margin = 0.0
            near = min_radial_gap_mm
            data["radial_gap_range_mm"] = [near, max(far, near)]
        data["radial_margin_mm"] = margin
        checks.append(
            Check(
                "fit.radial_margin_mm",
                margin,
                0,
                ">=",
                unit="mm",
                near_policy="fail",
                tol=(bore.residual + pin.residual) / 2,
                why="minimum radial gap after size variation and axis offset",
            )
        )
    detail = (
        f"{basis} range {h0 - s1:.7g} to {h1 - s0:.7g} mm"
        if basis == "surface" or hole_variation_mm or shaft_variation_mm
        else f"fitted gap {h - s:.7g} mm"
    )
    if min_radial_gap_mm is not None or axis_offset_mm:
        detail += f", radial min {near:.7g} mm"
    return Result(
        data=data,
        checks=checks,
        method="estimate" if bore.mesh or pin.mesh else "exact_brep",
        accuracy={"abs_mm": bore.residual + pin.residual},
        summary=f"{nominal_mm:g} {fit.strip()} {detail}, hole {'ok' if data['hole_ok'] else 'outside'}, shaft {'ok' if data['shaft_ok'] else 'outside'}"[
            :160
        ],
    )
