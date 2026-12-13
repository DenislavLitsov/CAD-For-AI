"""Reserved contracts of the opt namespace (section 2.1: topology and parameter optimisation)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ProfileRef, Ratio, SolidIn


@interface(
    "opt.topology",
    version="1.0.0",
    produces="mesh",
    returns={
        "volume_ratio": Metric("ratio", "volume of the result over the design space", priority=0),
        "compliance_j": Metric("j", "compliance (work of the loads) of the result"),
    },
    acceptance=[
        Case(
            params={
                "model": "fixture:box:x_mm=100,y_mm=20,z_mm=10",
                "fixtures": ["faces(min=x)"],
                "loads": [{"faces": "faces(max=x)", "force_n": [0, 0, -100]}],
                "volume_ratio": 0.4,
                "material": "material:steel_generic",
            },
            expect={"volume_ratio": (0.4, 0.01)},
            derivation="a cantilever block optimised at volume ratio 0.4 meets the volume constraint: 0.4 +- 1 %",
        )
    ],
)
def topology(
    ctx: Ctx,
    model: SolidIn,
    fixtures: list[str],
    loads: list[dict],
    volume_ratio: Ratio,
    material: ProfileRef,
) -> Result:
    """Topology optimisation of a design space under loads at a target volume ratio.

    Args:
        model: the design space.
        fixtures: faces held fixed (selectors).
        loads: loads as {"faces": selector, "force_n": [x, y, z]}.
        volume_ratio: target volume over the design space volume.
        material: material profile (e_mpa, poisson_ratio).

    Notes:
        Produces the optimised mesh. Reserved contract.
    """


@interface(
    "opt.parameters",
    version="1.0.0",
    returns={
        "best": Metric("factor", "best value of each variable", shape="map", priority=0),
        "value": Metric("factor", "objective at the best point", priority=0),
        "evaluations": Metric("count", "pipeline runs"),
    },
    acceptance=[
        Case(
            params={
                "pipeline": "opt_quadratic.cadforai.json",
                "vars": {"x": [0, 10]},
                "objective": "steps.f.data.value",
                "method": "nelder_mead",
            },
            expect={"best.x": (3.0, 0.01 / 3)},  # |x - 3| <= 0.01
            derivation="minimise (x - 3)^2 over [0, 10]: the analytic minimum is x = 3 (+- 0.01)",
        )
    ],
)
def parameters(
    ctx: Ctx,
    pipeline: str,
    vars: dict,
    objective: str,
    method: Literal["nelder_mead", "cobyla"] = "nelder_mead",
) -> Result:
    """Minimise an objective of a pipeline over its variables.

    Args:
        pipeline: the pipeline file whose vars are optimised.
        vars: variable -> [low, high] bounds.
        objective: expression over the run (steps.<id>.data.<metric>, vars.<x>) to minimise.
        method: nelder_mead or cobyla.

    Notes:
        Reserved contract.
    """
