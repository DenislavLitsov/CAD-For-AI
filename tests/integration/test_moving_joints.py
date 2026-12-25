"""The joints that print in place, made the way the guide describes and judged by the toolkit's own checks: build the
joint, make each part as (body - cut) + add, assemble the parts with the returned joint, then run check.intent on the
requirements the joint carries and check.fdm on what comes off the bed (section 8.6)."""

from __future__ import annotations

import math
from typing import Any

import pytest

import cad_for_ai as cad
from cad_for_ai.testing import profile

pytestmark = [pytest.mark.integration]

GENERIC = "printer:fdm_generic_0.4"
MOTION = ["clearance", "z_gap_layers", "stop"]


def _ok(op: str, /, **params: Any) -> Any:
    env = cad.call(op, **params)
    assert env.ok, (op, env.error)
    return env


def _body(name: str, turn_deg: float = 0.0, **primitive: Any) -> str:
    """A body for one side of a joint, standing on the bed: corner `at_mm` of a box or the foot of a cylinder's axis."""
    at = primitive.pop("at_mm")
    made = _ok("mesh.primitive", center=False, save_as=name, **primitive)
    moved = _ok("model.transform", model=made.models["out"], translate_mm=at, save_as=name)
    if turn_deg:
        moved = _ok("model.transform", model=moved.models["out"], rotate_deg=[0, 0, turn_deg], save_as=name)
    return moved.models["out"]


def _built(joint: Any, bodies: dict[str, str]) -> tuple[str, str]:
    """(assembly, both parts as they print) of a joint built into its two bodies."""
    parts = {}
    for p, body in bodies.items():
        cut = _ok("mesh.boolean", a=body, b=joint.models[f"cut_{p}"], op="cut", save_as=f"part_{p}")
        whole = _ok("mesh.boolean", a=cut.models["out"], b=joint.models[f"add_{p}"], op="union", save_as=f"part_{p}")
        assert whole.data["bodies"] == 1
        parts[p] = whole.models["out"]
    asm = _ok("asm.create", parts=parts, joints=[joint.data["joint"]], save_as="moving")
    plate = _ok("mesh.boolean", a=parts["a"], b=parts["b"], op="union", save_as="plate")
    assert plate.data["bodies"] == 2
    return asm.models["out"], plate.models["out"]


def _statuses(env: Any) -> dict[str, tuple[str, Any]]:
    table = env.data["intents"]
    rows = [dict(zip(table["cols"], r)) for r in table["rows"]]
    return {r["intent"].partition("_")[2]: (r["status"], r["value"]) for r in rows}


def _judged(joint: Any, bodies: dict[str, str], printer: str) -> dict[str, tuple[str, Any]]:
    """Both checks of a good joint: nothing fails, and only the solid zones still need a toolpath."""
    asm, plate = _built(joint, bodies)
    moving = _ok("check.intent", model=joint.models["out"], asm=asm, kinds=MOTION)
    assert moving.verdict == "pass", moving.summary
    everything = _ok("check.intent", model=joint.models["out"], asm=asm)
    found = _statuses(everything)
    assert {k for k, (status, _) in found.items() if status != "pass"} == {"solid_zone"}
    assert found["solid_zone"][0] == "unchecked" and everything.verdict == "incomplete"
    printed = _ok("check.fdm", model=plate, printer=printer)
    assert printed.verdict != "fail", (printed.summary, [f for f in printed.findings if f.sev == "fail"])
    return found


def _hinge(printer: str = GENERIC, **params: Any) -> Any:
    length = params.pop("length_mm", 8)
    knuckles = [{"length_mm": length, "part": p} for p in "aba"]
    return _ok("print.pip_hinge", knuckles=knuckles, printer=printer, feature="j", save_as="j", **params)


def _leaves(side: int, length: float, height: float, turn_deg: float = 0.0) -> dict[str, str]:
    """Two leaves beside the axis. Part a lies on the side that the hinge folds towards."""
    a, b = (0, -25) if side > 0 else (-25, 0)
    size = [3 * length, 25, height]
    return {p: _body(p, turn_deg, shape="box", size_mm=size, at_mm=[0, y, 0]) for p, y in (("a", a), ("b", b))}


def test_the_hinge_of_the_guide_passes_its_own_checks(ws: Any) -> None:
    """Generic printer, 8 mm knuckles, axis at 4 mm: once turning freely, once with a stop at 30 deg."""
    assert _judged(_hinge(origin_mm=[0, 0, 4]), _leaves(1, 8, 4), GENERIC).keys() == {
        "clearance",
        "z_gap_layers",
        "solid_zone",
    }
    found = _judged(_hinge(origin_mm=[0, 0, 4], stop_deg=30), _leaves(1, 8, 4), GENERIC)
    assert found["stop"][1] == pytest.approx(30, abs=0.05)


def test_a_hinge_in_a_higher_body_passes_its_own_checks(ws: Any) -> None:
    """The axis at 4.1 mm, part a's body 12 mm high: the knuckles end at 7.9006 mm, just over the middle of a layer."""
    made = _hinge(origin_mm=[0, 0, 4.1])
    bodies = _leaves(1, 8, 4)
    bodies["a"] = _body("tall", shape="box", size_mm=[24, 25, 12], at_mm=[0, 0, 0])
    _judged(made, bodies, GENERIC)


def test_the_bodies_can_end_the_free_side_earlier(ws: Any) -> None:
    """Part b folds back until its 4 mm leaf stands upright against the side of the 12 mm body: at -90 deg, not at the
    -180 deg of the joint. A sweep over the joint names the angles where they overlap, and with the range that is left
    nothing does."""
    made = _hinge(origin_mm=[0, 0, 4], stop_deg=30)
    bodies = _leaves(1, 8, 4)
    bodies["a"] = _body("tall", shape="box", size_mm=[24, 25, 12], at_mm=[0, 0, 0])
    asm, _ = _built(made, bodies)
    name = made.data["joint"]["name"]
    swept = _ok("asm.sweep", asm=asm, joint=name)
    assert swept.verdict == "fail" and swept.data["interference_range_deg"] == pytest.approx([-180, -90], abs=0.1)
    assert "between -180 and -90 deg" in swept.summary
    card = _ok("report.card", model=made.models["out"], asm=asm).data["groups"]
    rows = [dict(zip(card["cols"], r)) for r in card["rows"]]
    (motion,) = [r for r in rows if r["op"] == "asm.sweep"]
    assert motion["verdict"] == "fail" and "between -180 and -90 deg" in motion["summary"]
    parts = {part: f"part_{part}" for part in bodies}
    left = {**made.data["joint"], "range_deg": [-89, 30]}
    narrow = _ok("asm.create", parts=parts, joints=[left], save_as="narrow").models["out"]
    assert _ok("asm.sweep", asm=narrow, joint=name).data["max_overlap_mm3"] == 0
    assert _ok("check.intent", model=made.models["out"], asm=narrow, kinds=MOTION).verdict == "pass"


@pytest.mark.parametrize("side", [1, -1])
def test_a_larger_hinge_with_coarse_layers_passes_its_own_checks(ws: Any, side: int) -> None:
    """The axis along +y, 6.3 mm high, 3 mm pins, 11 mm knuckles, a stop at 40 deg to either side, 0.28 mm layers."""
    with profile("printer", "coarse", {"inherits": "fdm_generic_0.4", "layer_mm": 0.28, "first_layer_mm": 0.28}) as p:
        made = _hinge(p, origin_mm=[0, 0, 6.3], axis="+y", pin_r_mm=3, length_mm=11, stop_deg=side * 40)
        found = _judged(made, _leaves(side, 11, 6, turn_deg=90), p)
    assert found["stop"][1] == pytest.approx(side * 40, abs=0.05)


def _swivel(printer: str = GENERIC, **params: Any) -> Any:
    return _ok("print.pip_swivel", printer=printer, feature="j", save_as="j", **params)


def _rounds(joint: Any) -> dict[str, str]:
    """Two round blocks about the axis; the swivel cuts each of them back to its own side."""
    x, y, _ = joint.data["joint"]["origin_mm"]
    high = {"a": joint.data["ring_h_mm"] + 2, "b": joint.data["ring_h_mm"] - 3}
    r = 5 * joint.data["ring_r_mm"]
    return {p: _body(p, shape="cylinder", r_mm=r, h_mm=h, segments=96, at_mm=[x, y, 0]) for p, h in high.items()}


def test_the_swivel_of_the_guide_passes_its_own_checks(ws: Any) -> None:
    """Generic printer, scale 1: it stops at 30 deg on each side."""
    made = _swivel(at_mm=[0, 0, 0])
    found = _judged(made, _rounds(made), GENERIC)
    assert found["stop"][1] == pytest.approx(30, abs=0.05) and found["stop_minus"][1] == pytest.approx(-30, abs=0.05)


def test_a_larger_swivel_with_fine_layers_passes_its_own_checks(ws: Any) -> None:
    """Scale 1.3, turned by 35 deg, off the origin, a stop at 20 deg, 0.12 mm layers."""
    with profile("printer", "fine", {"inherits": "fdm_generic_0.4", "layer_mm": 0.12, "first_layer_mm": 0.2}) as p:
        made = _swivel(p, at_mm=[10, 5, 0], heading_deg=35, scale=1.3, stop_deg=20)
        found = _judged(made, _rounds(made), p)
    assert found["stop"][1] == pytest.approx(20, abs=0.05) and found["stop_minus"][1] == pytest.approx(-20, abs=0.05)


@pytest.mark.parametrize("side", [1, -1])
def test_a_hinge_that_is_stuck_fails_its_stop(ws: Any, side: int) -> None:
    """Part a without its cut overlaps the knuckle where it prints: 110 mm3 for 4 mm leaves. The hinge cannot move at
    all, whichever side the stop is on."""
    made = _hinge(origin_mm=[0, 0, 4], stop_deg=side * 30)
    leaves = _leaves(side, 8, 4)
    uncut = _ok("mesh.boolean", a=leaves["a"], b=made.models["add_a"], op="union", save_as="part_a").models["out"]
    cut = _ok("mesh.boolean", a=leaves["b"], b=made.models["cut_b"], op="cut", save_as="part_b").models["out"]
    b = _ok("mesh.boolean", a=cut, b=made.models["add_b"], op="union", save_as="part_b").models["out"]
    asm = _ok("asm.create", parts={"a": uncut, "b": b}, joints=[made.data["joint"]], save_as="moving").models["out"]
    shared = _ok("asm.interference", asm=asm).data["max_overlap_mm3"]
    assert shared > 100
    checked = _ok("check.intent", model=made.models["out"], asm=asm, kinds=["stop"])
    assert checked.verdict == "fail" and "at home" in checked.summary
    assert f"{shared:.4g} mm3" in checked.summary


def test_the_hinged_box_passes_its_own_checks(ws: Any) -> None:
    """gen.hinge_box writes the requirements of its hinge: those that need both trays are on the printed model, the
    pins' clearance also on the assembly."""
    for inner, wall in (([50, 30, 20], 2.0), ([36, 24, 15], 1.6)):
        made = _ok("gen.hinge_box", inner_mm=inner, wall_mm=wall, save_as="case")
        assert _ok("check.intent", model=made.models["out"], kinds=MOTION).verdict == "pass"
        assert _ok("check.intent", model=made.models["assembly"], kinds=MOTION).verdict == "pass"
        printed = _ok("check.fdm", model=made.models["out"])
        assert printed.verdict != "fail", (printed.summary, [f for f in printed.findings if f.sev == "fail"])
        turned = _ok("asm.sweep", asm=made.models["assembly"], joint=made.data["joint"])
        assert turned.data["max_overlap_mm3"] == 0
        assert math.isclose(turned.data["min_gap_mm"], made.data["pin_gap_mm"], abs_tol=0.005)
