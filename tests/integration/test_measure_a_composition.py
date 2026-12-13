"""Integration (run after the merge): the measurement basics on models other packages build, through their
documented signatures (ARCHITECTURE.md 8.2 io.read/io.write, 8.3 sketch.circle, 8.4 part.extrude, 8.7 asm.create,
asm.interference, asm.bom), and the measurements agree with those packages' own numbers."""

from __future__ import annotations

import math

import manifold3d
import pytest

import cad_for_ai
from cad_for_ai.core.result import Envelope

pytestmark = pytest.mark.integration


def _ok(env: Envelope) -> Envelope:
    assert env.ok, env.error
    return env


def _save_box(name: str, size: tuple[float, float, float], at: tuple[float, float, float]) -> str:
    """A named mesh box with min corner `at`, saved in the test workspace; returns its name."""
    from cad_for_ai.kernel.mesh import MeshModel

    solid = manifold3d.Manifold.cube(size).translate(at)
    cad_for_ai.save(MeshModel.from_manifold(solid, feature=name, roles_by_normal=True), name)
    return name


def test_asm_create_arm_distance_matches_interference(ws: object) -> None:
    """asm.create: base (fixed), arm x 0..40, y -2..2, z 0..4 on a revolute hinge about z through the origin, target
    x 41..51, y -5..5, z 0..10 fixed. At 0 deg the gap is 41 - 40 = 1 mm, and asm.interference reports the same
    min_gap_mm for the pair; at 90 deg the arm spans x -2..2, y 0..40 and the gap is 41 - 2 = 39 mm."""
    from cad_for_ai.api import call

    parts = {
        "base": _save_box("base", (10, 10, 4), (-5, -5, -4)),
        "arm": _save_box("arm", (40, 4, 4), (0, -2, 0)),
        "target": _save_box("target", (10, 10, 10), (41, -5, 0)),
    }
    joints = [
        {
            "name": "hinge",
            "kind": "revolute",
            "parent": "base",
            "child": "arm",
            "origin_mm": [0, 0, 0],
            "axis": [0, 0, 1],
            "range_deg": [0, 180],
        },
        {"name": "fix", "kind": "fixed", "parent": "base", "child": "target", "origin_mm": [0, 0, 0]},
    ]
    rig = _ok(call("asm.create", parts=parts, joints=joints)).models["out"]
    at0 = _ok(call("measure.distance", a=f"{rig}::arm/all", b=f"{rig}::target/all", pose={"hinge": 0}))
    assert at0.unwrap().data["distance_mm"] == pytest.approx(1.0, abs=1e-9)
    gap = _ok(call("asm.interference", asm=rig, pose={"hinge": 0}, pairs=[["arm", "target"]]))
    assert gap.unwrap().data["min_gap_mm"] == pytest.approx(1.0, abs=1e-6)
    at90 = _ok(call("measure.distance", a=f"{rig}::arm/all", b=f"{rig}::target/all", pose={"hinge": "90deg"}))
    assert at90.unwrap().data["distance_mm"] == pytest.approx(39.0, abs=1e-9)


def test_asm_create_materials_mass_matches_bom(ws: object) -> None:
    """Two 10 mm cubes (x 0..10 at 1 g/cm3, x 10..20 at 3 g/cm3) placed by asm.create with per-part materials:
    measure.mass gives 4.000 g, com x (1 x 5 + 3 x 15) / 4 = 12.5 and Iyy about the com 800/12 + 1 x 7.5^2 +
    3 x 2.5^2 = 141.667 g mm2; asm.bom's total_mass_g is the same 4.000 g."""
    from cad_for_ai.api import call
    from cad_for_ai.testing import profile

    a = _save_box("cube_a", (10, 10, 10), (0, 0, 0))
    b = _save_box("cube_b", (10, 10, 10), (0, 0, 0))
    shift = [[1, 0, 0, 10], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
    with (
        profile("material", "it_d1", {"density_g_cm3": 1.0}) as d1,
        profile("material", "it_d3", {"density_g_cm3": 3.0}) as d3,
    ):
        env = call("asm.create", parts={"a": a, "b": b}, placements={"b": shift}, materials={"a": d1, "b": d3})
        pair = _ok(env).models["out"]
        mass = _ok(call("measure.mass", model=pair)).unwrap().data
        bom = _ok(call("asm.bom", asm=pair)).unwrap().data
    assert mass["mass_g"] == pytest.approx(4.0, rel=1e-9)
    assert mass["com_mm"] == pytest.approx([12.5, 5.0, 5.0], rel=1e-9)
    assert mass["inertia_com_g_mm2"][1][1] == pytest.approx(800 / 12 + 56.25 + 18.75, rel=1e-9)
    assert bom["total_mass_g"] == pytest.approx(mass["mass_g"], rel=1e-6)


@pytest.mark.brep
def test_sketch_circle_extruded_exactly(ws: object) -> None:
    """sketch.circle r 10: its length is 2 pi r = 62.832 and its area pi r^2 = 314.159 (exact arcs); part.extrude
    by 20 gives a cylinder of pi r^2 h = 6283.185 mm3 (exact B-rep), 7.791 g of PLA at 1.24 g/cm3."""
    from cad_for_ai.api import call

    sk = _ok(call("sketch.circle", r_mm=10)).models["out"]
    length = _ok(call("measure.length", entity=f"{sk}::all")).unwrap()
    assert length.data["length_mm"] == pytest.approx(20 * math.pi, rel=1e-9)
    area = _ok(call("measure.area", target=sk)).unwrap()
    assert area.data["area_mm2"] == pytest.approx(100 * math.pi, rel=1e-9)
    cyl = _ok(call("part.extrude", profile=sk, distance_mm=20)).models["out"]
    vol = _ok(call("measure.volume", model=cyl)).unwrap()
    assert vol.method == "exact_brep" and vol.data["volume_mm3"] == pytest.approx(2000 * math.pi, rel=1e-9)
    mass = _ok(call("measure.mass", model=cyl, material="material:pla")).unwrap()
    assert mass.data["mass_g"] == pytest.approx(2000 * math.pi * 1.24 / 1000, rel=1e-9)


@pytest.mark.brep
def test_section_flat_round_trips_through_dxf(ws: object) -> None:
    """measure.section of fixture:bracket at z = 4 (2318.027 mm2, 1 hole) is a flat model; io.write exports it as
    DXF with its exact arcs and io.read reads it back: measure.summary gives the same area within 1e-6."""
    from cad_for_ai.api import call

    sec = _ok(call("measure.section", model="fixture:bracket", plane="plane:z=4"))
    data = sec.unwrap().data
    assert data["area_mm2"] == pytest.approx(2318.027, abs=1e-3) and data["holes"] == 1
    flat = sec.models["section"]
    _ok(call("io.write", model=flat, path="section.dxf"))
    back = _ok(call("io.read", path="section.dxf")).models["out"]
    again = _ok(call("measure.summary", model=back)).unwrap()
    assert again.data["area_mm2"] == pytest.approx(data["area_mm2"], rel=1e-6)
