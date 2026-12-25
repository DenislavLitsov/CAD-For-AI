"""Linear tolerance analysis for explicit links or measured dimension intents."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef
from cad_for_ai.lib.fits.stackup import evaluate, measured_chain, parse_chain


@op(
    "fit.stackup",
    version="1.0.0",
    returns={
        "nominal_mm": Metric("mm", "signed nominal sum", priority=0),
        "min_mm": Metric("mm", "lower limit for this method", priority=0),
        "max_mm": Metric("mm", "upper limit for this method", priority=0),
        "range_mm": Metric("mm", "upper minus lower"),
        "std_mm": Metric("mm", "standard deviation, empirical for mc"),
        "contributions": Metric("table", "link name and pct of variance or worst-case width", "table"),
        "p00135_mm": Metric("mm", "mc 0.135th percentile"),
        "p99865_mm": Metric("mm", "mc 99.865th percentile"),
    },
    stability="stable",
    exclusive=(("chain", "intents"),),
    errors=("E_PARAM_MISSING", "E_PARAM_RANGE", "E_PARAM_CONFLICT", "E_REF_NOT_FOUND"),
    keywords=("tolerance chain", "RSS", "root sum of squares", "Monte Carlo", "stack-up", "worst case", "dimension"),
    validated_by=(
        "tests/ops/fit/test_stackup.py::test_worst_and_rss",
        "tests/ops/fit/test_stackup.py::test_simulation",
        "tests/ops/fit/test_stackup.py::test_intents",
    ),
    examples=[
        Example(
            {
                "chain": [
                    {"nominal_mm": 10, "plus_mm": 0.1, "minus_mm": 0.1},
                    {"nominal_mm": 20, "plus_mm": 0.2, "minus_mm": 0.2},
                ]
            },
            expect={"nominal_mm": (30, 0), "max_mm": (30.2236068, 1e-6)},
        ),
        Example(
            {"chain": [{"nominal_mm": 10, "plus_mm": 0.1, "minus_mm": 0.1}], "method": "mc"},
            expect={"std_mm": (1 / 30, 0.001)},
        ),
    ],
)
def stackup(
    ctx: Ctx,
    chain: list[dict] = [],  # noqa: B006 - immutable in this operation
    model: ModelRef | None = None,
    intents: list[str] = [],  # noqa: B006 - immutable in this operation
    method: Literal["worst", "rss", "mc"] = "rss",
    samples: int = 100000,
    seed: int = 0,
    sigma: float = 3,
) -> Result:
    """Stack independent toleranced dimensions or measure dimension intents.

    Args:
        chain: links with nominal_mm, plus_mm, minus_mm (magnitudes), name, dir (+1 or -1), dist (normal or uniform).
        model: revision to remeasure for intents.
        intents: dimension ids instead of chain.
        method: worst case, RSS or Monte Carlo (0.135 to 99.865 percentiles).
        samples: mc draws, 1000 to 2000000.
        seed: nonnegative mc seed.
        sigma: normal half-width in standard deviations and RSS multiplier. Means use tolerance midpoints.
    """
    if not chain and not intents:
        raise CadError("E_PARAM_MISSING", "no dimensions", "supply chain or model with intents", param="chain")
    if intents and model is None:
        raise CadError(
            "E_PARAM_MISSING", "intents need a model", "pass the model carrying the dimensions", param="model"
        )
    if chain and model is not None:
        raise CadError(
            "E_PARAM_CONFLICT", "model cannot be used with chain", "remove model or use intents", param="model"
        )
    if not 0 < sigma <= 100:
        raise CadError("E_PARAM_RANGE", "invalid sigma", "use 0 < sigma <= 100", param="sigma")
    if not 1000 <= samples <= 2_000_000:
        raise CadError("E_PARAM_RANGE", "invalid sample count", "use 1000 to 2000000", param="samples")
    if seed < 0:
        raise CadError("E_PARAM_RANGE", "negative seed", "use seed=0 or higher", param="seed")
    rows, note = measured_chain(ctx, model, intents) if model is not None else (chain, None)
    data = evaluate(ctx, parse_chain(ctx, rows), method, samples, seed, sigma)
    return Result(
        data=data,
        summary=f"{method} stack {data['nominal_mm']:.7g} mm, {data['min_mm']:.7g} to {data['max_mm']:.7g} mm",
        method="sampled" if method == "mc" else "analytic",
        note=note,
    )
