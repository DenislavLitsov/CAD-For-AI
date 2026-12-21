"""Acceptance tests of check.sls (section 8.11 "Resin and powder"): trapped powder, escape holes, clearance between
parts, walls and thick sections. Voxel volumes are compared within the declared bound; walls are measured exactly
on the mesh through each inscribed-sphere centre."""

from __future__ import annotations

import math

import manifold3d as m3d
import pytest

from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.testing import call, fixture_model


def test_section_limit_and_location():
    model = MeshModel.from_manifold(m3d.Manifold.cube((10, 10, 10)).translate((10, -4, 1)), feature="bulk")
    fail = call("check.sls", model=model, max_section_mm=8)
    assert fail.data["section_basis"] == "inscribed_sphere"
    assert fail.data["thick_section_at_mm"] == pytest.approx([15, 1, 6], abs=2 * fail.accuracy["voxel_mm"])
    assert fail.data["section_margin_mm"] == pytest.approx(-2, abs=2 * fail.accuracy["voxel_mm"])
    assert fail.verdict == "fail"
    issue = next(f for f in fail.findings if f.code == "SLS_THICK_SECTION")
    assert issue.at == pytest.approx(fail.data["thick_section_at_mm"])
    assert call("check.sls", model=model, max_section_mm=11).verdict == "pass"


def test_missing_sphere_centres_cannot_establish_section_limit(monkeypatch):
    from cad_for_ai.lib.printcheck import sls

    monkeypatch.setattr(sls, "walls", lambda *a: sls.Walls(0.25, min_mm=1.5, max_mm=4))
    missing = call("check.sls", model="fixture:cube", max_section_mm=8)
    assert missing.verdict == "incomplete" and missing.data["section_basis"] == "ray_percentile"
    assert "section_margin_mm" not in missing.data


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
    check = next(c for c in bad.checks if c.id == "sls.min_clearance_mm")
    assert check.status == "fail" and check.limit == 0.5
    finding = next(f for f in bad.findings if f.code == "SLS_CLEARANCE")
    assert finding.value == pytest.approx(0.3, abs=1e-9)
    good = call("check.sls", model="fixture:two_boxes:gap_mm=0.6")
    assert next(c for c in good.checks if c.id == "sls.min_clearance_mm").status == "pass"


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


def _mesh(solid: m3d.Manifold, feature: str = "part") -> MeshModel:
    return MeshModel.from_manifold(solid, feature=feature, roles_by_normal=True)


@pytest.mark.parametrize("t_mm", [3.0, 4.0])
def test_sealed_thin_void_is_trapped_in_full(t_mm: float) -> None:
    """A 30 x 30 x 12 block with a sealed 20 x 20 x t void, thinner than the 5 mm minimum escape hole: no way out at
    all, so all of it, 400 t mm3 (1200 and 1600), is trapped powder (within the declared voxel bound) and the check
    fails."""
    block = m3d.Manifold.cube((30.0, 30.0, 12.0), center=True) - m3d.Manifold.cube((20.0, 20.0, t_mm), center=True)
    res = call("check.sls", model=_mesh(block))
    bound = res.accuracy["trapped_powder_volume_mm3"]
    assert res.data["trapped_powder_volume_mm3"] == pytest.approx(400.0 * t_mm, abs=bound)
    assert res.verdict == "fail" and "SLS_TRAPPED" in [f.code for f in res.findings]


def test_box_void_keeps_its_edges() -> None:
    """A 20 mm cube with a sealed 16 mm cube void: 16^3 = 4096 mm3 of powder, edges and corners included (within
    the declared voxel bound)."""
    box = m3d.Manifold.cube((20.0, 20.0, 20.0), center=True) - m3d.Manifold.cube((16.0, 16.0, 16.0), center=True)
    res = call("check.sls", model=_mesh(box))
    assert res.data["trapped_powder_volume_mm3"] == pytest.approx(4096.0, abs=res.accuracy["trapped_powder_volume_mm3"])


@pytest.mark.parametrize("ri_mm", [8.5, 9.0])
def test_thin_shell_keeps_small_holes_small(ri_mm: float) -> None:
    """Hollow spheres 10/8.5 and 10/9 (shells 1.5 and 1 mm) with a d4 hole through both poles: the holes are below
    the 5 mm minimum however thin the shell, so the void stays trapped (the inner sphere's volume, 72 segments, plus
    the hole stubs on its side, within the declared bound), escape_holes 0, and both holes are SLS_ESCAPE_SMALL
    (value: the hole's width, 4 +- one voxel; limit 5)."""
    inner = m3d.Manifold.sphere(ri_mm, 72)
    shell = m3d.Manifold.sphere(10.0, 72) - inner - m3d.Manifold.cylinder(30.0, 2.0, 2.0, 48).translate((0, 0, -15))
    res = call("check.sls", model=_mesh(shell, "shell"))
    bound = res.accuracy["trapped_powder_volume_mm3"]
    assert res.data["trapped_powder_volume_mm3"] == pytest.approx(inner.volume(), abs=bound)
    assert res.data["escape_holes"] == 0
    small = [f for f in res.findings if f.code == "SLS_ESCAPE_SMALL"]
    assert len(small) == 2 and all(f.limit == 5.0 for f in small)
    assert all(f.value == pytest.approx(4.0, abs=res.accuracy["voxel_mm"]) for f in small)


def test_walls_are_exact_across() -> None:
    """Walls are measured across, between opposite faces: two 10 mm cubes 0.3 apart have min_wall_mm 10.000 (exact,
    not the gap's neighbourhood); a 20 mm cube carrying a 0.2 mm fin (10 x 10) has min_wall_mm 0.200, thinner than
    a voxel, and fails the 0.8 mm rule with SLS_THIN_WALL."""
    pair = call("check.sls", model="fixture:two_boxes:gap_mm=0.3")
    assert pair.data["min_wall_mm"] == pytest.approx(10.0, abs=pair.accuracy["min_wall_mm"])
    fin = m3d.Manifold.cube((20.0, 20.0, 20.0)) + m3d.Manifold.cube((10.0, 0.2, 10.0)).translate((20.0, 9.9, 0.0))
    res = call("check.sls", model=_mesh(fin, "fin"))
    assert res.accuracy["voxel_mm"] > 0.2
    assert res.data["min_wall_mm"] == pytest.approx(0.2, abs=res.accuracy["min_wall_mm"])
    thin = [f for f in res.findings if f.code == "SLS_THIN_WALL"]
    assert thin and thin[0].value == pytest.approx(0.2, abs=1e-3) and thin[0].limit == 0.8
