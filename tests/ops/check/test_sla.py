"""Acceptance tests of check.sla (section 8.11 "Resin and powder"): trapped resin in a hollow sphere, drain holes,
suction cups, islands and walls. Voxel results are compared with polygon-exact volumes within the op's declared
accuracy (accuracy.trapped_volume_mm3 = voxel surface x voxel/2)."""

from __future__ import annotations

import math

import manifold3d as m3d
import pytest

from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.testing import call, fixture_model


def test_peel_budget_locates_a_raised_flange():
    base = m3d.Manifold.cube((4, 4, 2))
    top = m3d.Manifold.cube((10, 8, 2)).translate((-3, -2, 2))
    model = MeshModel.from_manifold((base + top).translate((0, 0, 9)), feature="step")
    trial = call("check.sla", model=model, max_peel_area_mm2="0.7cm2")
    data = trial.data
    assert data["layers"] == 80 and data["peel_layer"] == 41
    assert data["peel_z_mm"] == pytest.approx(11.025)
    assert data["peel_area_max_mm2"] == pytest.approx(80)
    assert data["peel_margin_mm2"] == pytest.approx(-10)
    assert trial.verdict == "fail" and any(f.code == "SLA_PEEL_AREA" for f in trial.findings)
    assert call("check.sla", model=model, max_peel_area_mm2=81).verdict == "pass"


def _void_mm3() -> float:
    """The polygon-exact void of fixture:hollow_sphere: the UV sphere r 10 minus the shell (both 72 segments)."""
    _, shell = fixture_model("hollow_sphere")
    _, ball = fixture_model("sphere", r_mm=10)
    return ball["volume_mm3"] - shell["volume_mm3"]


def _drilled(r_mm: float) -> MeshModel:
    shell, _ = fixture_model("hollow_sphere")
    drill = MeshModel.from_manifold(
        m3d.Manifold.cylinder(30.0, r_mm, r_mm, 48).translate((0.0, 0.0, -5.0)), feature="drain", role="wall"
    )
    return shell.boolean(drill, "cut", feature="drill")  # type: ignore[attr-defined]


def test_hollow_sphere_traps_its_void() -> None:
    """fixture:hollow_sphere (10/8) has a sealed void of 4/3 pi 8^3 = 2144.66 mm3 (2137.86 for its 72-segment
    polygon): trapped_volume_mm3 equals it within the declared voxel bound, the check fails, and the finding names
    the inner face."""
    res = call("check.sla", model="fixture:hollow_sphere")
    bound = res.accuracy["trapped_volume_mm3"]
    assert res.data["trapped_volume_mm3"] == pytest.approx(_void_mm3(), abs=bound)
    assert res.data["trapped_volume_mm3"] == pytest.approx(4.0 / 3.0 * math.pi * 512.0, abs=bound)
    assert res.data["drain_holes"] == 0
    assert res.verdict == "fail"
    trapped = [f for f in res.findings if f.code == "SLA_TRAPPED"]
    assert trapped and trapped[0].ref == "hollow_sphere.inner"


def test_two_drain_holes_drain_it() -> None:
    """Drilling a d6 hole along z through both poles (two holes, each above the 3.5 mm minimum) drains the void:
    trapped 0, drain_holes 2; the top hole vents, so the void is no cup, and the check passes."""
    res = call("check.sla", model=_drilled(3.0))
    assert res.data["trapped_volume_mm3"] == 0.0
    assert res.data["drain_holes"] == 2
    assert res.data["cups"] == 0
    assert res.verdict == "pass"


def test_drain_holes_below_the_minimum_trap() -> None:
    """d2 holes are below min_drain_hole_mm 3.5: they are plugged, the void counts as trapped and both holes are
    reported as SLA_DRAIN_SMALL."""
    res = call("check.sla", model=_drilled(1.0))
    assert res.data["trapped_volume_mm3"] > 0.9 * _void_mm3()
    assert res.data["drain_holes"] == 0
    assert len([f for f in res.findings if f.code == "SLA_DRAIN_SMALL"]) == 2


def _cup(open_down: bool) -> MeshModel:
    outer = m3d.Manifold.cube((20.0, 20.0, 15.0)).translate((-10.0, -10.0, 0.0))
    z0 = -1.0 if open_down else 3.0
    inner = m3d.Manifold.cube((16.0, 16.0, 13.0)).translate((-8.0, -8.0, z0))
    return MeshModel.from_manifold(outer - inner, feature="cup", roles_by_normal=True)


def test_upside_down_cup_is_a_cup() -> None:
    """A 20 x 20 x 15 box with a 16 x 16 cavity open at the bottom (z 0..12) is a cavity open downward: 1 cup of
    16 x 16 x 12 = 3072 mm3 (+- the voxel surface), a warning. The same box open at the top is no cup; its walls
    are 2.000 thick."""
    down = call("check.sla", model=_cup(open_down=True))
    assert down.data["cups"] == 1
    assert down.data["cup_volume_mm3"] == pytest.approx(3072, rel=0.05)
    cup = next(f for f in down.findings if f.code == "SLA_CUP")
    assert cup.size == pytest.approx(3072.0, rel=0.05)
    assert down.verdict == "warn"
    up = call("check.sla", model=_cup(open_down=False))
    assert up.data["cups"] == 0
    assert up.data["min_wall_mm"] == pytest.approx(2.0, abs=up.accuracy["abs_mm"])


def test_floating_sphere_is_an_island() -> None:
    """A sphere r 3 hanging 2 mm above a block's level (a separate body whose bottom pole starts in mid-air) is a
    local minimum: 1 island. The same sphere resting on the build plate is none."""
    block = MeshModel.from_manifold(m3d.Manifold.cube((10.0, 10.0, 5.0)), feature="block", roles_by_normal=True)
    ball = MeshModel.from_manifold(m3d.Manifold.sphere(3.0, 48).translate((20.0, 5.0, 5.0)), feature="ball")
    res = call("check.sla", model=block.boolean(ball, "union", feature="pair"))
    assert res.data["islands"] == 1
    assert [f.ref for f in res.findings if f.code == "SLA_ISLAND"] == ["ball.surface"]
    alone = call("check.sla", model=MeshModel.from_manifold(m3d.Manifold.sphere(3.0, 48), feature="ball"))
    assert alone.data["islands"] == 0


def test_peel_area_and_walls() -> None:
    """A 20 x 10 x 5 box: every layer is 200 mm2, so peel_area_max_mm2 = 200; its thinnest wall is 5 (the height)."""
    res = call("check.sla", model="fixture:box:x_mm=20,y_mm=10,z_mm=5")
    assert res.data["peel_area_max_mm2"] == pytest.approx(200.0, abs=1e-6)
    assert res.data["min_wall_mm"] == pytest.approx(5.0, abs=res.accuracy["abs_mm"])
    assert res.method == "voxel"


def test_default_printer_falls_back_to_resin() -> None:
    """The configured default printer (printer:fdm_generic_0.4) is not a resin printer: check.sla uses its own
    default printer:sla_generic_msla and says so (W_CHECK_DEFAULT_PRINTER), also for the default printer of the recipe
    it is a step of; an fdm printer passed by another name is an error naming the parameter."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.execute import pipeline_defaults
    from cad_for_ai.testing import envelope, profile

    env = envelope("check.sla", model="fixture:cube")
    assert any(w["code"] == "W_CHECK_DEFAULT_PRINTER" for w in env.get("warn", []))
    with pipeline_defaults({"printer": "printer:fdm_generic_0.6"}):
        env = envelope("check.sla", model="fixture:cube")
    assert any("printer:fdm_generic_0.6" in w["msg"] for w in env.get("warn", []) if "PRINTER" in w["code"]), env
    with profile("printer", "other_fdm", {"inherits": "fdm_generic_0.4"}) as other, pytest.raises(CadError) as info:
        call("check.sla", model="fixture:cube", printer=other)
    assert info.value.param == "printer" and info.value.retry == {"printer": "printer:sla_generic_msla"}


def test_small_cavity_counts_its_holes() -> None:
    """A hollow sphere 6/4.5 with a d4 hole through both poles: a cavity smaller than three minimum holes still has
    its holes counted: both are above the 3.5 mm minimum (4 +- one voxel), so drain_holes 2, nothing trapped, the
    drain-hole check passes."""
    shell = m3d.Manifold.sphere(6.0, 72) - m3d.Manifold.sphere(4.5, 72)
    shell = shell - m3d.Manifold.cylinder(30.0, 2.0, 2.0, 48).translate((0.0, 0.0, -15.0))
    res = call("check.sla", model=MeshModel.from_manifold(shell, feature="shell"))
    assert res.data["drain_holes"] == 2 and res.data["trapped_volume_mm3"] == 0.0
    assert next(c for c in res.checks if c.id == "sla.drain_holes").status == "pass"


def test_thin_shell_small_holes_trap_resin() -> None:
    """A hollow sphere 10/9 (1 mm shell) with a d3 hole through both poles: the holes are below the 3.5 mm minimum
    however thin the shell, so the void (the inner 72-segment sphere's volume, within the declared bound) is
    trapped, drain_holes 0 and both holes are SLA_DRAIN_SMALL."""
    inner = m3d.Manifold.sphere(9.0, 72)
    shell = m3d.Manifold.sphere(10.0, 72) - inner - m3d.Manifold.cylinder(30.0, 1.5, 1.5, 48).translate((0, 0, -15))
    res = call("check.sla", model=MeshModel.from_manifold(shell, feature="shell"))
    assert res.data["trapped_volume_mm3"] == pytest.approx(inner.volume(), abs=res.accuracy["trapped_volume_mm3"])
    assert res.data["drain_holes"] == 0
    assert len([f for f in res.findings if f.code == "SLA_DRAIN_SMALL"]) == 2
