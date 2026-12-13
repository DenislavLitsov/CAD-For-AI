"""Acceptance tests of check.sls (section 8.11 "Resin and powder"): trapped powder, escape holes, clearance between
parts, walls and thick sections. Voxel volumes are compared within the declared bound; walls are measured exactly
on the mesh through each inscribed-sphere centre."""

from __future__ import annotations

import math

import manifold3d as m3d
import pytest

from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.testing import call, fixture_model


def _drilled(r_mm: float) -> MeshModel:
    shell, _ = fixture_model("hollow_sphere")
    drill = MeshModel.from_manifold(
        m3d.Manifold.cylinder(30.0, r_mm, r_mm, 48).translate((0.0, 0.0, -5.0)), feature="drain", role="wall"
    )
    return shell.boolean(drill, "cut", feature="drill")  # type: ignore[attr-defined]


def test_hollow_sphere_traps_powder() -> None:
    """The sealed void of fixture:hollow_sphere (10/8) holds 4/3 pi 8^3 = 2144.66 mm3 of powder: the flood fill from
    outside never reaches it; trapped_powder_volume_mm3 equals it within the declared voxel bound (sls fails)."""
    res = call("check.sls", model="fixture:hollow_sphere")
    bound = res.accuracy["trapped_powder_volume_mm3"]
    assert res.data["trapped_powder_volume_mm3"] == pytest.approx(4.0 / 3.0 * math.pi * 512.0, abs=bound)
    assert res.data["escape_holes"] == 0
    assert res.verdict == "fail" and "SLS_TRAPPED" in [f.code for f in res.findings]


def test_escape_holes_release_it() -> None:
    """A d6 hole through both poles gives two escape holes above min_escape_hole_mm 5: no trapped powder,
    escape_holes 2; d4 holes are below the minimum and the powder stays (SLS_ESCAPE_SMALL)."""
    res = call("check.sls", model=_drilled(3.0))
    assert res.data["trapped_powder_volume_mm3"] == 0.0 and res.data["escape_holes"] == 2
    assert res.verdict == "pass"
    small = call("check.sls", model=_drilled(2.0))
    assert small.data["trapped_powder_volume_mm3"] > 0.0
    assert "SLS_ESCAPE_SMALL" in [f.code for f in small.findings]


def test_parts_too_close_fail_the_clearance() -> None:
    """fixture:two_boxes 0.3 mm apart: the exact min_gap 0.3 is below min_clearance_mm 0.5, so sls.min_clearance_mm
    fails (SLS_CLEARANCE, value 0.3, limit 0.5); 0.6 mm apart passes."""
    bad = call("check.sls", model="fixture:two_boxes:gap_mm=0.3")
    assert bad.data["min_clearance_mm"] == pytest.approx(0.3, abs=1e-9)
    check = [c for c in bad.checks if c.id == "sls.min_clearance_mm"][0]
    assert check.status == "fail" and check.limit == 0.5
    finding = [f for f in bad.findings if f.code == "SLS_CLEARANCE"][0]
    assert finding.value == pytest.approx(0.3, abs=1e-9)
    good = call("check.sls", model="fixture:two_boxes:gap_mm=0.6")
    assert [c for c in good.checks if c.id == "sls.min_clearance_mm"][0].status == "pass"


def test_walls_and_thick_sections() -> None:
    """The hollow sphere's shell is 10 - 8 = 2 thick everywhere: min_wall_mm and thick_section_max_mm are 2.000
    within the voxel accuracy; a 10 mm cube is one 10 mm section (inscribed sphere diameter 10)."""
    shell = call("check.sls", model="fixture:hollow_sphere")
    tol = shell.accuracy["abs_mm"]
    assert shell.data["min_wall_mm"] == pytest.approx(2.0, abs=tol)
    assert shell.data["thick_section_max_mm"] == pytest.approx(2.0, abs=tol)
    cube = call("check.sls", model="fixture:cube")
    assert cube.data["thick_section_max_mm"] == pytest.approx(10.0, abs=cube.accuracy["abs_mm"])
    assert cube.data["min_clearance_mm"] is None
