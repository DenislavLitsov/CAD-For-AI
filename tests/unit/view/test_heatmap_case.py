"""The original heatmap case executes against a real measured B-rep."""

import json

import pytest

from cad_for_ai.core.op import acceptance
from cad_for_ai.core.registry import active
from cad_for_ai.testing import call


@pytest.mark.brep
def test_case_runs_as_written():
    assert active().get("view.heatmap").stability == "stable"
    (case,) = acceptance("view.heatmap")
    assert "r:" not in json.dumps(case.params)
    result = call("view.heatmap", **case.params)
    assert result.data["samples"] > 0
    assert result.data["sample_max"] == pytest.approx(20)
    for name, (expected, relative) in case.expect.items():
        assert result.data[name] == pytest.approx(expected, rel=relative)
