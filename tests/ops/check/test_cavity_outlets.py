"""One opening on each of two hollow parts cannot provide two outlets per part."""

from __future__ import annotations

import manifold3d as md
import pytest

from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.testing import call


@pytest.mark.parametrize("op,minimum", [("check.sla", 3.5), ("check.sls", 5.0)])
def test_explicit_outlet_requirement_and_diameter_loss(op, minimum):
    model = MeshModel.from_manifold(_chamber(2), feature="case")
    passed = call(op, model=model, required_openings=2)
    assert passed.verdict == "pass" and passed.data["cavities_below_target"] == 0
    fail = call(op, model=model, required_openings=3)
    assert fail.verdict == "fail"
    assert fail.data["opening_target"] == 3 and fail.data["cavities_below_target"] == 1
    issue = next(f for f in fail.findings if f.code.endswith("_COUNT"))
    assert (issue.sev, issue.value, issue.limit) == ("fail", 2, 3)
    # With loss the effective diameter exceeds the actual 6 mm opening
    # by 1 mm, safely outside the grid uncertainty.
    closed = call(op, model=model, required_openings=1, opening_loss_mm=7 - minimum)
    assert closed.data["hole_limit_mm"] == pytest.approx(7)
    assert closed.verdict == "fail" and closed.data["cavities_below_target"] == 1
    assert closed.data["min_holes_per_cavity"] == 0
    assert closed.accuracy["voxel_mm"] == passed.accuracy["voxel_mm"]


def _chamber(openings: int):
    outer = md.Manifold.cube((16, 16, 16), center=True)
    inner = md.Manifold.cube((12, 12, 12), center=True)
    shell = outer - inner
    if not openings:
        return shell
    # From the centre upwards only, or all the way through both walls.
    bore = md.Manifold.cylinder(30, 3, 3, 48)
    return shell - bore.translate((0, 0, -15 if openings == 2 else 0))


@pytest.mark.parametrize("process,purpose", [("sla", "drain"), ("sls", "escape")])
@pytest.mark.parametrize("counts,expected", [((1, 1), "warn"), ((1, 2), "warn"), ((2, 2), "pass"), ((0, 2), "fail")])
def test_holes_are_checked_on_each_chamber(process, purpose, counts, expected):
    left, right = counts
    part = _chamber(left).translate((-11, 0, 8)) + _chamber(right).translate((11, 0, 8))
    out = call("check." + process, model=MeshModel.from_manifold(part, feature="case"))
    assert out.verdict == expected
    assert out.data["cavities"] == 2
    assert out.data[purpose + "_holes"] == sum(counts)
    assert out.data["min_holes_per_cavity"] == min(counts)
    check = next(c for c in out.checks if c.id == f"{process}.{purpose}_holes")
    assert check.value == min(counts) and check.limit == 2
    assert check.status == ("pass" if min(counts) == 2 else "warn")
    table = out.data["cavity_details"]
    rows = [dict(zip(table["cols"], row, strict=True)) for row in table["rows"]]
    assert len(rows) == 2
    for i, row in enumerate(sorted(rows, key=lambda r: r["center_mm"][0])):
        assert row["center_mm"] == pytest.approx([-11 + 22 * i, 0, 8], abs=out.accuracy["voxel_mm"])
        assert row["trapped"] is (counts[i] == 0)
        assert row["usable_holes"] == counts[i]
        assert len(row["openings_mm"]) == counts[i]
        assert all(w >= out.data["hole_limit_mm"] for w in row["openings_mm"])
        if not counts[i]:
            assert row["widest_exit_mm"] is None
            metric = "trapped_volume_mm3" if process == "sla" else "trapped_powder_volume_mm3"
            assert row["volume_mm3"] == pytest.approx(12**3, abs=out.accuracy[metric])
    issues = [f for f in out.findings if f.code == f"{process}_{purpose}_count".upper()]
    assert len(issues) == counts.count(1)
    for problem in issues:
        assert problem.sev == "warn" and problem.value == 1 and problem.limit == 2
        assert problem.ref and problem.at
        assert counts[0 if problem.at[0] < 0 else 1] == 1


@pytest.mark.parametrize("op", ["check.sla", "check.sls"])
def test_solid_has_no_per_cavity_denominator(op):
    report = call(op, model="fixture:cube")
    assert report.data["cavities"] == 0
    assert report.data["min_holes_per_cavity"] is None
    assert report.data["cavity_details"]["rows"] == []
    assert not any(check.id.endswith("_holes") for check in report.checks)
