"""Reserved contracts of the design namespace (section 7.4): typed signatures with an analytic acceptance case,
implemented by plugins (cadforai plugin new x.<you> --implements design.optimize)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.result import Result

_CANTILEVER = (
    '{"cadforai": 1, "name": "cantilever", "vars": {"h_mm": 10}, "steps": {"beam": {"op": "calc.beam", "with": '
    '{"case": "cantilever_end", "length_mm": 100, "load_n": 10, "e_mpa": 2000, "i_mm4": "=vars.h_mm ** 4 / 12", '
    '"c_mm": "=vars.h_mm / 2"}}}}'
)


@interface(
    "design.optimize",
    version="1.0.0",
    returns={
        "best": Metric("factor", "the vars at the optimum, var -> value", shape="map"),
        "value": Metric("factor", "the objective at the optimum"),
        "evaluations": Metric("table", "every run: <vars> objective feasible", shape="table"),
    },
    acceptance=[
        Case(
            params={
                "pipeline": _CANTILEVER,
                "vars": {"h_mm": [1.0, 20.0]},
                "objective": "vars.h_mm ** 2",
                "constraints": ["beam.max_deflection_mm <= 2"],
                "max_evals": 50,
            },
            expect={"best.h_mm": (10.0, 1e-3)},
            derivation="square section mass ~ h^2; F L^3 / (3 E h^4/12) = 2 with L100, E2000, F10 -> h^4 = 1e4, h 10",
        )
    ],
)
def optimize(
    ctx: Ctx,
    pipeline: str,
    vars: dict,
    objective: str,
    constraints: list[str] = [],  # noqa: B006 - the documented signature; never mutated
    max_evals: int = 50,
) -> Result:
    """Minimise an objective over several pipeline vars subject to constraints.

    Args:
        pipeline: a *.cadforai.json|yaml file of the workspace, or the pipeline as JSON text.
        vars: var -> [low, high] bounds of the design vars.
        objective: an expression over one run to minimise, e.g. "mass.mass_g" or "vars.h_mm ** 2".
        constraints: expressions that must hold, e.g. "beam.max_deflection_mm <= 2".
        max_evals: the most pipeline runs.
    """
    raise NotImplementedError("design.optimize is a reserved contract; calls give E_NOT_IMPLEMENTED")
