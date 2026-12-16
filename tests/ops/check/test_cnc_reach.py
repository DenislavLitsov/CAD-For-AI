"""Compare measured holes with actual cutter profiles and partial feature reports."""

from __future__ import annotations

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.heightmap.cnc import Tool, drill_reach
from cad_for_ai.testing import call, profile


@pytest.mark.parametrize(
    "flute,verdict,status",
    [(4, "fail", "short"), (5, "pass", "fits"), (8, "pass", "fits"), (None, "incomplete", "unknown_length")],
)
def test_drill_length_against_four_real_holes(flute, verdict, status):
    props = {"type": "drill", "d_mm": 5}
    if flute is not None:
        props["flute_length_mm"] = flute
    with profile("tool", "plate_drill", props) as tool:
        result = call(
            "check.cnc", model="fixture:plate_holes", tools=["tool:endmill_3", tool], require_drill_reach=True
        )
    assert result.verdict == verdict and result.summary.startswith(verdict.upper())
    data = result.data
    rows = data["drill_reach"]["rows"]
    assert len(rows) == 4 and {row[0] for row in rows} == {f"hole.wall[{i}]" for i in range(4)}
    for entry in rows:
        assert entry[1:] == [5, 5, tool, flute, None if flute is None else flute - 5, status]
    assert data["short_drills"] == (4 if status == "short" else 0)
    assert data["unknown_reach"] == (4 if status == "unknown_length" else 0)
    failed = [f for f in result.findings if f.code == "CNC_DRILL_REACH"]
    assert len(failed) == data["short_drills"]
    for item in failed:
        assert item.sev == "fail" and item.at is not None and item.value == 5 and item.limit == 4


def test_standard_diameter_does_not_imply_a_drill_is_in_the_inventory():
    opts = {"model": "fixture:plate_holes", "tools": ["tool:endmill_3"]}
    review = call("check.cnc", **opts)
    assert review.data["nonstandard_drills"] == 0
    assert review.data["unlisted_drills"] == 4 and review.verdict == "pass"
    required = call("check.cnc", require_drill_reach=True, **opts)
    assert required.verdict == "fail"
    assert len([f for f in required.findings if f.code == "CNC_DRILL_UNLISTED"]) == 4
    with profile("tool", "short_5", {"type": "drill", "d_mm": 5, "flute_length_mm": 3}) as tool:
        report = call("check.cnc", model="fixture:plate_holes", tools=[tool, "tool:endmill_3"])
    assert report.verdict == "warn" and report.data["short_drills"] == 4


def test_reach_uses_longest_fitting_drill_and_preserves_partial_information():
    table = {
        "cols": ["ref", "d_mm", "depth_mm"],
        "rows": [["a", 5, 7], ["b", 5, 30], ["c", 5, None], ["d", None, 2], ["e", 6, 4]],
    }
    tools = [Tool("short", "drill", 5.01, 6), Tool("unknown", "drill", 5, None), Tool("long", "drill", 5, 8)]
    for listed in (tools, tools[::-1]):
        first, second, third, fourth, last = drill_reach(table, listed)["rows"]
        assert first[3:] == ["long", 8, 1, "fits"]
        assert second[-1] == "unknown_length" and third[-1] == "unknown_depth"
        assert fourth[-1] == "unknown_diameter" and last[-1] == "unlisted"
    assert drill_reach(table, tools[:1])["rows"][0][-1] == "short"


@pytest.mark.parametrize(
    "bad", [{"d_mm": -1}, {"d_mm": 0}, {"flute_length_mm": -1}, {"flute_length_mm": 3, "length_mm": 2}]
)
def test_invalid_tool_is_rejected_before_visibility_sampling(bad):
    with profile("tool", "broken", {"type": "endmill", "d_mm": 3, **bad}) as tool, pytest.raises(CadError) as fault:
        call("check.cnc", model="fixture:cube", tools=[tool])
    assert fault.value.code == "E_PROFILE_INVALID"


@pytest.mark.parametrize("bad", [{"min_wall_mm": 0}, {"min_inner_radius_mm": -1}, {"max_depth_width_ratio": 0}])
def test_invalid_machine_does_not_silently_substitute_default_limits(bad):
    with (
        profile("machine", "broken", {"inherits": "cnc_3axis_generic", **bad}) as machine,
        pytest.raises(CadError) as fault,
    ):
        call("check.cnc", model="fixture:cube", machine=machine)
    assert fault.value.code == "E_PROFILE_INVALID"
