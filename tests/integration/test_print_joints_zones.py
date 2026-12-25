"""Integration (after the merge): print-in-place joints and zones with the real check.fdm, measure.clearance and
check.intent (section 8.6)."""

from __future__ import annotations

from typing import Any

import pytest

pytestmark = [pytest.mark.integration]

ABA = [
    {"start_mm": 0, "length_mm": 8, "part": "a"},
    {"start_mm": 8, "length_mm": 8, "part": "b"},
    {"start_mm": 16, "length_mm": 8, "part": "a"},
]


def test_auto_zone_from_the_real_check_fdm() -> None:
    """print.zones source=auto on fixture:neck (5.6 mm 64-gon neck, z 4..10; the generic printer's 2 walls and 15 %
    infill predict a fill of 0.597 < 0.9): the real check.fdm flags the neck, and the one solid zone runs along its
    axis (+z, vertical: no infill angle) and contains the neck."""
    import manifold3d

    from cad_for_ai.testing import approx, call

    res = call("print.zones", model="fixture:neck", source="auto")
    (row,) = res.data["zones"]["rows"]
    assert row[1] == "solid" and row[2] is None
    zone = res.models[f"zone_{row[0]}"]
    assert zone.meta["zone"]["direction"] == [0.0, 0.0, 1.0]
    neck = manifold3d.Manifold.cylinder(6.0, 2.8, 2.8, 64).translate((0.0, 0.0, 4.0))
    assert (neck - zone.manifold).volume() == approx(0.0, abs=1e-3)


def test_hinge_intents_hold_under_check_intent(ws: Any) -> None:
    """The hinge's joint model (models.out) with its intents: check.intent compiles hinge1_clearance to
    measure.clearance (pins to pockets 0.35 >= 0.3462: pass) and hinge1_z_gap_layers to check.fdm between pin and
    pocket (2 empty layers over the pins: pass); the solid zone waits for a slice (unchecked)."""
    import cad_for_ai as cad
    from cad_for_ai.testing import call

    hinge = call("print.pip_hinge", origin_mm=[0, 0, 4], knuckles=ABA, feature="hinge1")
    ref = cad.save(hinge.models["out"], "hinge1")
    res = call("check.intent", model=ref)
    status = {r[0]: r[2] for r in res.data["intents"]["rows"]}
    assert status["hinge1_clearance"] == "pass" and status["hinge1_z_gap_layers"] == "pass"
    assert status["hinge1_solid_zone"] == "unchecked"


def test_hinge_zone_intents_make_slicer_zones(ws: Any) -> None:
    """print.zones source=intents on the hinge's joint model turns hinge1_solid_zone (the pins) into one modifier zone
    along the axis (+x: infill angle 0) that slice.run can pass on."""
    import cad_for_ai as cad
    from cad_for_ai.testing import call

    hinge = call("print.pip_hinge", origin_mm=[0, 0, 4], knuckles=ABA, feature="hinge1")
    ref = cad.save(hinge.models["out"], "hinge1")
    res = call("print.zones", model=ref)
    (row,) = res.data["zones"]["rows"]
    assert row[0] == "hinge1_solid_zone" and row[2] == 0.0


def test_fdm_check_of_a_printed_hinge_plate(ws: Any) -> None:
    """A hinge printed between two flat leaves (part = (leaf - cut) + add): one plate of two bodies; the real check.fdm
    finds no gap that fuses (xy gaps >= the printer's pip_radial_mm 0.35) and no z gap under 2 layers, and nothing else
    fails: the toolkit's own hinge at its default size is fit to print."""
    import manifold3d

    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.testing import call

    hinge = call("print.pip_hinge", origin_mm=[0, 0, 4], knuckles=ABA, feature="hinge1")
    leaf_a = manifold3d.Manifold.cube((24.0, 20.0, 2.0)).translate((0.0, 0.0, 0.0))
    leaf_b = manifold3d.Manifold.cube((24.0, 20.0, 2.0)).translate((0.0, -20.0, 0.0))
    part_a = (leaf_a - hinge.models["cut_a"].manifold) + hinge.models["add_a"].manifold
    part_b = (leaf_b - hinge.models["cut_b"].manifold) + hinge.models["add_b"].manifold
    plate = MeshModel.from_manifold(part_a + part_b, feature="plate")
    assert plate.bodies() == 2
    res = call("check.fdm", model=plate)
    codes = {f.code for f in res.findings}
    assert "FDM_GAP_FUSE" not in codes and "FDM_Z_GAP" not in codes
    assert res.verdict == "warn" and not [f.code for f in res.findings if f.sev == "fail"]
    status = {c.id: c.status for c in res.checks}
    assert status["fdm.xy_gap_min_mm"] == status["fdm.z_gap_min_layers"] == status["fdm.thin_under_1line_mm2"] == "pass"
