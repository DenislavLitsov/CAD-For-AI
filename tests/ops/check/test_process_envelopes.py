"""Known clearances and process limits on translated, rotated and over-height solids."""

from __future__ import annotations

import math

import manifold3d as m3d
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.printcheck.sls import body_clearance
from cad_for_ai.testing import call, fixture_model, profile

PRINTERS = [("sla", "sla_generic_msla"), ("sls", "sls_generic_pa12")]


@pytest.mark.parametrize(("process", "base"), PRINTERS)
def test_print_size_and_rotation(process, base):
    part = fixture_model("box", x_mm=16, y_mm=12, z_mm=10)[0].translate((180, -340, 5))
    op = "check." + process
    with profile("printer", "print_room", {"inherits": base, "bed_mm": [14, 20, 10]}) as ref:
        result = call(op, model=part, printer=ref)
        assert result.verdict == "fail"
        assert result.data["printer"] == ref and result.data["size_mm"] == [16, 12, 10]
        assert result.data["bed_mm"] == [14, 20, 10]
        assert not result.data["fits_bed"] and result.data["bed_excess_mm"] == 2
        assert result.data["fits_bed_rotated_deg"] == 90
        issue = next(item for item in result.findings if item.code == process.upper() + "_BED_FIT")
        assert issue.size == 2 and issue.value == 16 and issue.limit == 14
        assert issue.fix["op"] == "model.transform"
        placed = call("model.transform", model=part, **issue.fix["with"]).models["out"]
        accepted = call(op, model=placed, printer=ref)
        assert accepted.data["fits_bed"] and accepted.data["fits_bed_rotated_deg"] == 0
        assert accepted.data["bed_excess_mm"] == 0
        assert all(row.code != issue.code for row in accepted.findings)


@pytest.mark.parametrize(("process", "base"), PRINTERS)
@pytest.mark.parametrize("height", [9.9999, 10, 10.0001])
def test_height_limit_cannot_be_fixed_by_turning_about_z(process, base, height):
    with profile("printer", "height_room", {"inherits": base, "bed_mm": [10, 10, 10]}) as ref:
        result = call("check." + process, model=f"fixture:box:x_mm=10,y_mm=10,z_mm={height}", printer=ref)
    assert result.data["fits_bed"] is (height <= 10)
    assert result.data["bed_excess_mm"] == pytest.approx(max(height - 10, 0), abs=1e-10)
    if height > 10:
        assert result.verdict == "fail" and result.data["fits_bed_rotated_deg"] is None
        issue = next(item for item in result.findings if item.code.endswith("_BED_FIT"))
        assert issue.fix is None and issue.at[2] == pytest.approx(height)
    else:
        assert result.verdict == "pass"


@pytest.mark.parametrize(("process", "base"), PRINTERS)
@pytest.mark.parametrize("bad", [{"bed_mm": [0, 10, 10]}, {"min_wall_mm": -1}])
def test_invalid_build_profile_fails_before_grid_allocation(process, base, bad):
    with pytest.raises(CadError) as fault, profile("printer", "invalid_room", {"inherits": base, **bad}) as ref:
        call("check." + process, model="fixture:cube", printer=ref)
    assert fault.value.code == "E_PROFILE_INVALID"


@pytest.mark.parametrize(
    ("gap", "sinters"), [(10, True), (12, True), (14.998, True), (14.9995, False), (15, False), (15.001, False)]
)
def test_sls_clearance_is_not_clipped_to_a_fixed_query_radius(gap, sinters):
    with profile("printer", "wide_gap", {"inherits": "sls_generic_pa12", "min_clearance_mm": 15}) as ref:
        outcome = call("check.sls", model=f"fixture:two_boxes:gap_mm={gap}", printer=ref)
    assert outcome.data["min_clearance_mm"] == pytest.approx(gap, abs=1e-9)
    close = [item for item in outcome.findings if item.code == "SLS_CLEARANCE"]
    assert bool(close) == sinters  # a gap that misses the limit by up to 0.001 mm meets it
    assert (outcome.verdict == "fail") == sinters
    if close:
        assert close[0].value == pytest.approx(gap) and close[0].limit == 15


@pytest.mark.parametrize("op", ["check.sla", "check.sls", "check.cnc", "check.molding"])
def test_missing_wall_measurement_cannot_claim_a_pass(op, monkeypatch):
    from cad_for_ai.lib.printcheck import sls

    monkeypatch.setattr(sls, "walls", lambda grid, model: sls.Walls(grid.voxel_mm))
    if op == "check.molding":
        # A known draft failure takes precedence over unavailable wall data.
        bad = call(op, model="fixture:cube:size_mm=3")
        assert bad.verdict == "fail" and bad.data["area_below_draft_mm2"] > 0
        with profile("molding", "no_draft", {"inherits": "generic_abs", "min_draft_deg": 0}) as selected:
            result = call(op, model="fixture:cube:size_mm=3", molding=selected, min_draft_deg=0)
    else:
        result = call(op, model="fixture:cube:size_mm=3")
    assert result.verdict == "incomplete" and result.summary.startswith("INCOMPLETE")
    key = {"check.cnc": "thin_wall_min_mm", "check.molding": "wall_min_mm"}.get(op, "min_wall_mm")
    assert result.data[key] is None


def test_minimum_body_distance_handles_diagonal_and_nested_bounds():
    # The closest corners of the first two boxes are separated by a 12-16-20 triangle.
    first = m3d.Manifold.cube((2, 2, 2))
    solid = first + first.translate((14, 18, 0)) + first.translate((60, 1, 1))
    part = MeshModel.from_manifold(solid, feature="separate")
    for radius in (0.25, 10, 22):
        gap, locations = body_clearance(part, search_mm=radius)
        assert gap == pytest.approx(math.hypot(12, 16)) and len(locations) == int(radius > 20)
    # A cube inside a hollow body has overlapping bounding boxes but no material in common.
    shell = m3d.Manifold.cube((50, 50, 50), center=True) - m3d.Manifold.cube((40, 40, 40), center=True)
    part = MeshModel.from_manifold(shell + m3d.Manifold.cube((4, 4, 4), center=True), feature="nested")
    gap, locations = body_clearance(part, search_mm=20)
    assert gap == pytest.approx(18) and len(locations) == 1


def test_clearance_checks_every_close_pair():
    first = m3d.Manifold.cube((1, 1, 1))
    part = MeshModel.from_manifold(first + first.translate((2, 0, 0)) + first.translate((5, 0, 0)), feature="row")
    minimum, locations = body_clearance(part, search_mm=3)
    assert minimum == 1 and sorted(item.size for item in locations) == [1, 2]
