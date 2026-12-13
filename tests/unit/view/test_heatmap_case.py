"""The reserved contract view.heatmap (ops/view/planned.py): its acceptance case runs as written. The contract kit
passes case params unchanged, so the case names no stored result; its metric is a step that the provider runs on
the model (measure.thickness with method=sphere, the local thickness that is uniform over a tube's wall)."""

from __future__ import annotations

import json
from typing import Annotated

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Metric, acceptance, op
from cad_for_ai.core.registry import active
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Range, ResultRef, SolidIn
from cad_for_ai.testing import approx, call, stub_op


@op(
    "x.casecheck.provider",
    version="0.1.0",
    returns={
        "text": Metric("str", "the picture"),
        "value_min": Metric("factor", "smallest value shown"),
        "value_max": Metric("factor", "largest value shown"),
    },
    cacheable=False,
)
def heat(
    ctx: Ctx,
    model: SolidIn,
    metric: ResultRef | dict,
    view: str = "top",
    width: Annotated[int, Range(ge=8, le=56)] = 48,
) -> Result:
    """A stand-in provider of the reserved contract: runs the metric step on model (test op).

    Args:
        model: the solid.
        metric: r:ID, or a step {"op", "with"}.
        view: the view.
        width: columns.
    """
    assert isinstance(metric, dict), "the case passes a step"
    res = ctx.call(metric["op"], model=model, **dict(metric.get("with") or {}))
    return Result(data={"text": "", "value_min": res.data["min_mm"], "value_max": res.data["max_mm"]})


def test_case_runs_as_written() -> None:
    """The case holds no result id; its params coerce for a provider with the interface's signature; its step
    reaches measure.thickness with method=sphere on fixture:tube:kernel=brep; with the thickness of the tube's wall,
    (20 - 16) / 2 = 2 mm everywhere (stubbed: measure.thickness belongs to WP-measure-b), the provider meets
    value_min = value_max = 2 within the case tolerance."""
    assert active().get("view.heatmap").stability == "planned"  # imports the interface's module
    (case,) = acceptance("view.heatmap")
    assert "r:" not in json.dumps(case.params)
    with stub_op("measure.thickness", returns={"min_mm": 2.0, "max_mm": 2.0}) as calls:
        res = call("x.casecheck.provider", **case.params)
    assert len(calls) == 1
    assert calls[0]["model"] == "fixture:tube:kernel=brep" and calls[0]["method"] == "sphere"
    for path, (value, rel) in case.expect.items():
        assert res.data[path] == approx(value, rel=rel)
