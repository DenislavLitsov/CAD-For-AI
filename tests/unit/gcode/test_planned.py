"""ops/gcode/planned.py: the reserved contract gcode.thermal_history (signature, metrics, an analytic case that
validates, E_NOT_IMPLEMENTED with the scaffold command) and the closed form behind its case."""

from __future__ import annotations

import inspect

import pytest

from cad_for_ai.core.op import acceptance
from cad_for_ai.ops.gcode import planned as _planned  # noqa: F401 - registers gcode.thermal_history
from cad_for_ai.ops.gcode import stats as _stats  # noqa: F401 - registers gcode.stats
from cad_for_ai.plugins import contract
from cad_for_ai.testing import call, fixture_model

NAME = "gcode.thermal_history"


def test_contract_is_declared_and_passes_the_kit() -> None:
    """gcode.thermal_history(toolpath: ToolpathIn, voxel_mm: PosLength = 0.5) -> layer_time_min_s layer_time_max_s
    reheat_count is planned, passes the kit's spec and schema areas and has one analytic case."""
    spec = contract.spec_of(NAME)
    assert spec.stability == "planned" and spec.module == "cad_for_ai.ops.gcode.planned"
    params = inspect.signature(spec.func).parameters
    assert list(params) == ["toolpath", "voxel_mm"] and params["voxel_mm"].default == 0.5
    assert set(spec.returns) == {"layer_time_min_s", "layer_time_max_s", "reheat_count"}
    problems = contract.check_spec(spec) + contract.check_schema(spec)
    assert [p.line() for p in problems if p.sev == "fail"] == []
    cases = acceptance(NAME)
    assert len(cases) == 1 and cases[0].expect["layer_time_min_s"][0] == pytest.approx(4.0)


def test_calling_gives_e_not_implemented() -> None:
    """The case's params validate and the call ends in E_NOT_IMPLEMENTED with the scaffold command."""
    from cad_for_ai.core.execute import execute

    env = execute(NAME, dict(acceptance(NAME)[0].params))
    assert env.error is not None and env.error.code == "E_NOT_IMPLEMENTED"
    assert str(env.error.fix).startswith(f"cadforai plugin new x.<you> --implements {NAME}")


def test_case_input_is_the_closed_form() -> None:
    """The case's toolpath (fixture:gcode_square_loop:side_mm=20,feed_mm_s=20) prints one 80 mm loop per layer at
    20 mm/s: 4 x 20 / 20 = 4.0 s of outer wall per layer (gcode.stats' feed-rate time, 5 layers: 20 s)."""
    tp, exact = fixture_model("gcode_square_loop", side_mm=20, feed_mm_s=20)
    assert exact["loop_time_s"] == pytest.approx(4.0)
    rows = {r[0]: r for r in call("gcode.stats", toolpath=tp).data["features"]["rows"]}
    assert rows["outer_wall"][3] == pytest.approx(5 * 4.0) and rows["outer_wall"][2] == pytest.approx(5 * 0.08)
