"""FDM, CNC and sheet costs using supplied or derived quantities."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import (
    BrepIn,
    FlowRate,
    Hours,
    Mass,
    MeshIn,
    Money,
    MoneyPerHour,
    MoneyPerKg,
    MoneyPerMetre,
    NonNegLength,
    PathLength,
    PosLength,
    ProfileRef,
    Ratio,
    SolidIn,
    Speed,
    ToolpathIn,
)

_FDM_QUOTE = Case(
    params={
        "model": "fixture:cube",
        "printer": "printer:fdm_generic_0.4",
        "material": "material:pla",
        "price_money_per_kg": 25,
        "rate_money_per_h": 1,
        "mass_g": 100,
        "time_h": 2,
    },
    expect={"cost_money": (4.5, 1e-9), "mass_g": (100.0, 1e-9), "time_h": (2.0, 1e-9)},
    derivation="100 g at 25 per kg plus 2 h at 1 per h: 0.1 x 25 + 2 x 1 = 4.5",
)


@op(
    "cost.fdm",
    version="1.0.0",
    returns={
        "currency": Metric("str", "configured three-letter currency"),
        "estimated": Metric("bool", "at least one derived quantity"),
        "basis": Metric("table", "quantity and its source", shape="table"),
        "material_money": Metric("money", "filament cost"),
        "machine_money": Metric("money", "printer time cost"),
        "deposited_mm3": Metric("mm3", "volume of printed material used for an estimate"),
        "layers": Metric("count", "sections sampled"),
        "layer_mm": Metric("mm", "printer layer height"),
        "density_g_cm3": Metric("g_cm3", "material density"),
        "flow_mm3_s": Metric("mm3_s", "assumed extrusion flow"),
        "overhead_ratio": Metric("ratio", "time overhead fraction"),
        "cost_money": Metric("money", "material plus machine time", priority=0),
        "mass_g": Metric("g", "printed mass", priority=0),
        "time_h": Metric("h", "print time", priority=0),
    },
    acceptance=[_FDM_QUOTE],
    examples=[
        _FDM_QUOTE.example(),
        Example(
            {
                "model": "fixture:cube",
                "printer": "printer:fdm_generic_0.4",
                "material": "material:pla",
                "price_money_per_kg": 25,
                "rate_money_per_h": 1,
                "flow_mm3_s": 5,
                "overhead_ratio": 0.25,
            },
            expect={
                "layers": (50, 0),
                "deposited_mm3": (512.854936, 1e-5),
                "mass_g": (0.63594012, 1e-6),
                "time_h": (0.03561493, 1e-7),
                "cost_money": (0.05151343, 1e-7),
            },
            note="Eight full layers and 42 layers with two walls and 15% infill. Time includes 25% overhead.",
        ),
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PROFILE_INVALID",
        "E_KERNEL_MISMATCH",
        "E_MODEL_INVALID",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "E_GEOM_OP_FAILED",
        "E_PARAM_CONFLICT",
        "W_ESTIMATE",
    ],
    keywords=[
        "how much does a print cost",
        "filament price",
        "G-code print costs",
        "print time",
        "material cost",
        "3d printing quote",
    ],
    validated_by=[
        "tests/ops/cost/test_manufacturing.py::test_supplied",
        "tests/ops/cost/test_manufacturing.py::test_fdm",
    ],
    accepts=("mesh", "brep", "toolpath"),
)
def fdm(
    ctx: Ctx,
    model: MeshIn,
    printer: ProfileRef,
    material: ProfileRef,
    price_money_per_kg: MoneyPerKg,
    rate_money_per_h: MoneyPerHour,
    mass_g: Mass | None = None,
    time_h: Hours | None = None,
    flow_mm3_s: FlowRate = 5.0,
    overhead_ratio: Ratio = 0.25,
    toolpath: ToolpathIn | None = None,
) -> Result:
    """Cost of an FDM print: filament by mass plus printer time.

    Args:
        model: the part.
        printer: printer profile.
        material: material profile (density_g_cm3).
        price_money_per_kg: filament price.
        rate_money_per_h: machine rate.
        mass_g: printed mass when known (from a slice); else estimated.
        time_h: print time when known (from a slice); else estimated.
        flow_mm3_s: mean deposition rate for estimating time.
        overhead_ratio: additional time divided by extrusion time.
        toolpath: whole print job from slice.run or gcode.read. Explicit mass or time takes precedence.

    Notes:
        A toolpath supplies whole-job G-code extrusion and time estimates for missing inputs. Verify its revision.
        Without a toolpath, missing mass uses horizontal sections, perimeter walls, top and bottom skins and profile infill.
        Missing time uses deposited volume divided by flow, plus overhead. Supports and waste are excluded.
        Derived quantities warn W_ESTIMATE. Prices use the configured currency.
    """
    from cad_for_ai.lib.cost.quantity import fdm_cost

    return fdm_cost(
        ctx,
        model,
        printer,
        material,
        price_money_per_kg,
        rate_money_per_h,
        mass_g,
        time_h,
        flow_mm3_s,
        overhead_ratio,
        toolpath,
    )


_CNC_QUOTE = Case(
    params={
        "model": "fixture:cube",
        "machine": "machine:cnc_3axis_generic",
        "rate_money_per_h": 60,
        "setup_money": 10,
        "time_h": 2,
    },
    expect={"cost_money": (130.0, 1e-9), "time_h": (2.0, 1e-9)},
    derivation="a 2 h job at 60 per h plus 10 setup: 2 x 60 + 10 = 130",
)


@op(
    "cost.cnc",
    version="1.0.0",
    returns={
        "currency": Metric("str", "configured three-letter currency"),
        "estimated": Metric("bool", "at least one derived quantity"),
        "basis": Metric("table", "quantity and its source", shape="table"),
        "setup_money": Metric("money", "fixed setup cost"),
        "machine_money": Metric("money", "cycle time cost"),
        "stock_mm3": Metric("mm3", "assumed stock volume"),
        "stock_extra_mm": Metric("mm", "allowance per side"),
        "removed_mm3": Metric("mm3", "estimated removed volume"),
        "rough_path_mm": Metric("mm", "estimated cutting distance for roughing"),
        "finish_path_mm": Metric("mm", "estimated finishing distance"),
        "feed_mm_s": Metric("mm_s", "mean estimating feed"),
        "cut_width_mm": Metric("mm", "effective engagement width"),
        "cut_depth_mm": Metric("mm", "depth per roughing pass"),
        "finish_step_mm": Metric("mm", "spacing of finishing passes"),
        "cost_money": Metric("money", "setup plus machine time", priority=0),
        "time_h": Metric("h", "machining time", priority=0),
    },
    acceptance=[_CNC_QUOTE],
    examples=[
        _CNC_QUOTE.example(),
        Example(
            {
                "model": "fixture:cube",
                "machine": "machine:cnc_3axis_generic",
                "rate_money_per_h": 60,
                "setup_money": 10,
                "stock_extra_mm": 1,
                "feed_mm_s": 10,
            },
            expect={
                "stock_mm3": (1728, 1e-6),
                "removed_mm3": (728, 1e-6),
                "rough_path_mm": (364, 1e-6),
                "finish_path_mm": (300, 1e-6),
                "cost_money": (11.10666667, 1e-7),
            },
            note="A 12 mm stock cube leaves 728 mm3 to remove. At 10 mm/s the estimated 664 mm path takes 66.4 s.",
        ),
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PROFILE_INVALID",
        "E_KERNEL_MISMATCH",
        "E_MODEL_INVALID",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "E_GEOM_OP_FAILED",
        "E_PARAM_CONFLICT",
        "W_ESTIMATE",
    ],
    keywords=["milling cost", "machine time", "cnc quote", "setup price", "roughing rate"],
    validated_by=[
        "tests/ops/cost/test_manufacturing.py::test_supplied",
        "tests/ops/cost/test_manufacturing.py::test_cnc",
    ],
    accepts=("mesh", "brep"),
)
def cnc(
    ctx: Ctx,
    model: SolidIn,
    machine: ProfileRef,
    rate_money_per_h: MoneyPerHour,
    setup_money: Money,
    time_h: Hours | None = None,
    stock_extra_mm: NonNegLength = 1.0,
    feed_mm_s: Speed | None = None,
    cut_width_mm: PosLength = 2.0,
    cut_depth_mm: PosLength = 1.0,
    finish_step_mm: PosLength = 2.0,
) -> Result:
    """Cost of a CNC job: setup plus machining time.

    Args:
        model: the part.
        machine: machine profile.
        rate_money_per_h: machine rate.
        setup_money: fixed setup cost.
        time_h: machining time when known (from a toolpath); else estimated.
        stock_extra_mm: allowance on each side of the bounding stock.
        feed_mm_s: mean estimating feed. Default one quarter of machine feed.
        cut_width_mm: effective engagement width.
        cut_depth_mm: effective depth per roughing pass.
        finish_step_mm: spacing between assumed finishing paths.

    Notes:
        Estimates roughing from a bounding box plus stock and finishing from surface area. Defaults are illustrative.
        Supply time_h for a measured cycle. No rapid, change, material or labor costs are added.
        Derived quantities warn W_ESTIMATE. Prices use the configured currency.
    """
    from cad_for_ai.lib.cost.quantity import cnc_cost

    return cnc_cost(
        ctx,
        model,
        machine,
        rate_money_per_h,
        setup_money,
        time_h,
        stock_extra_mm,
        feed_mm_s,
        cut_width_mm,
        cut_depth_mm,
        finish_step_mm,
    )


_SHEET_QUOTE = Case(
    params={
        "model": "fixture:box:x_mm=100,y_mm=100,z_mm=1,kernel=brep",
        "sheet": "sheet:steel_1mm",
        "price_money_per_kg": 2,
        "cut_money_per_m": 1,
        "mass_g": 1000,
        "cut_length_m": 1.5,
    },
    expect={"cost_money": (3.5, 1e-9), "mass_g": (1000.0, 1e-9), "cut_length_m": (1.5, 1e-9)},
    derivation="a 1 kg blank at 2 per kg plus 1.5 m of cut at 1 per m: 1 x 2 + 1.5 x 1 = 3.5",
)


@op(
    "cost.sheet",
    version="1.0.0",
    returns={
        "currency": Metric("str", "configured three-letter currency"),
        "estimated": Metric("bool", "at least one derived quantity"),
        "basis": Metric("table", "quantity and its source", shape="table"),
        "material_money": Metric("money", "sheet material cost"),
        "cutting_money": Metric("money", "cut path cost"),
        "blank_area_mm2": Metric("mm2", "net flat area"),
        "thickness_mm": Metric("mm", "sheet thickness"),
        "density_g_cm3": Metric("g_cm3", "material density"),
        "cost_money": Metric("money", "blank material plus cutting", priority=0),
        "mass_g": Metric("g", "blank mass", priority=0),
        "cut_length_m": Metric("m", "cut path length", priority=0),
    },
    acceptance=[_SHEET_QUOTE],
    examples=[
        _SHEET_QUOTE.example(),
        Example(
            {
                "model": "fixture:box:x_mm=100,y_mm=100,z_mm=1,kernel=brep",
                "sheet": "sheet:steel_1mm",
                "price_money_per_kg": 2,
                "cut_money_per_m": 1,
            },
            expect={
                "blank_area_mm2": (10000, 1e-6),
                "cut_length_m": (0.4, 1e-8),
                "mass_g": (78.5, 1e-6),
                "cost_money": (0.557, 1e-8),
            },
            note="A 100 mm square of 1 mm steel weighs 78.5 g and has 400 mm of edges to cut.",
        ),
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PROFILE_INVALID",
        "E_KERNEL_MISMATCH",
        "E_MODEL_INVALID",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "E_GEOM_OP_FAILED",
        "E_PARAM_CONFLICT",
        "W_ESTIMATE",
    ],
    keywords=["sheet metal cost", "laser cutting cost", "blank price", "cut length"],
    validated_by=[
        "tests/ops/cost/test_manufacturing.py::test_supplied",
        "tests/ops/cost/test_manufacturing.py::test_sheet",
    ],
    accepts=("brep",),
    requires=("brep",),
)
def sheet(
    ctx: Ctx,
    model: BrepIn,
    sheet: ProfileRef,
    price_money_per_kg: MoneyPerKg,
    cut_money_per_m: MoneyPerMetre,
    mass_g: Mass | None = None,
    cut_length_m: PathLength | None = None,
) -> Result:
    """Cost of a sheet part: blank material by mass plus cut length.

    Args:
        model: the sheet part.
        sheet: sheet profile (thickness_mm, material).
        price_money_per_kg: sheet price.
        cut_money_per_m: cutting price per metre of cut.
        mass_g: blank mass when known; else from the flat pattern and the sheet's material.
        cut_length_m: cut length when known; else from the flat pattern's outlines.

    Notes:
        Uses sheet.from_solid if needed and sheet.unfold to estimate missing net mass or cut length.
        Only CUT paths are charged. Piercing and purchased stock scrap need separate allowances.
        Derived quantities warn W_ESTIMATE. Prices use the configured currency.
    """
    from cad_for_ai.lib.cost.quantity import sheet_cost

    return sheet_cost(ctx, model, sheet, price_money_per_kg, cut_money_per_m, mass_g, cut_length_m)
