"""Reserved contracts of the cost namespace (section 2.1: cost estimates). Money is in settings.currency."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import (
    BrepIn,
    Hours,
    Mass,
    MeshIn,
    Money,
    MoneyPerHour,
    MoneyPerKg,
    MoneyPerMetre,
    PathLength,
    ProfileRef,
    SolidIn,
)


@interface(
    "cost.fdm",
    version="1.0.0",
    returns={
        "cost_money": Metric("money", "material plus machine time", priority=0),
        "mass_g": Metric("g", "printed mass", priority=0),
        "time_h": Metric("h", "print time", priority=0),
    },
    acceptance=[
        Case(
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
    ],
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

    Notes:
        An estimated mass or time warns W_ESTIMATE, and method and accuracy say how it was estimated. Reserved
        contract.
    """


@interface(
    "cost.cnc",
    version="1.0.0",
    returns={
        "cost_money": Metric("money", "setup plus machine time", priority=0),
        "time_h": Metric("h", "machining time", priority=0),
    },
    acceptance=[
        Case(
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
    ],
)
def cnc(
    ctx: Ctx,
    model: SolidIn,
    machine: ProfileRef,
    rate_money_per_h: MoneyPerHour,
    setup_money: Money,
    time_h: Hours | None = None,
) -> Result:
    """Cost of a CNC job: setup plus machining time.

    Args:
        model: the part.
        machine: machine profile.
        rate_money_per_h: machine rate.
        setup_money: fixed setup cost.
        time_h: machining time when known (from a toolpath); else estimated.

    Notes:
        An estimated time warns W_ESTIMATE, and method and accuracy say how it was estimated. Reserved contract.
    """


@interface(
    "cost.sheet",
    version="1.0.0",
    returns={
        "cost_money": Metric("money", "blank material plus cutting", priority=0),
        "mass_g": Metric("g", "blank mass", priority=0),
        "cut_length_m": Metric("m", "cut path length", priority=0),
    },
    acceptance=[
        Case(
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
    ],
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
        A mass or cut length the provider derives itself warns W_ESTIMATE when it is an estimate, and method and
        accuracy say how it was found. Reserved contract.
    """
