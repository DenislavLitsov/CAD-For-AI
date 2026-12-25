"""Acceptance tests of print.pip_hinge (section 8.6)."""

from __future__ import annotations

import math
from typing import Any

import manifold3d
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.carry import resolves
from cad_for_ai.testing import approx, call, envelope

N = 64
ABA = [
    {"start_mm": 0, "length_mm": 8, "part": "a"},
    {"start_mm": 8, "length_mm": 8, "part": "b"},
    {"start_mm": 16, "length_mm": 8, "part": "a"},
]
AXIS_PT = np.array([0.0, 0.0, 4.0])


def _turn(m: manifold3d.Manifold, deg: float, axis: Any = (1.0, 0.0, 0.0)) -> manifold3d.Manifold:
    """m turned deg about the hinge axis (through AXIS_PT along axis), right-hand rule."""
    u = np.asarray(axis, dtype=float) / np.linalg.norm(axis)
    a = math.radians(deg)
    k = np.array([[0, -u[2], u[1]], [u[2], 0, -u[0]], [-u[1], u[0], 0]])
    r = np.eye(3) + math.sin(a) * k + (1 - math.cos(a)) * (k @ k)
    m4 = np.zeros((3, 4))
    m4[:, :3] = r
    m4[:, 3] = AXIS_PT - r @ AXIS_PT
    return m.transform(m4)


def _hinge(**over: Any) -> Any:
    params = {"origin_mm": [0, 0, 4], "knuckles": ABA, **over}
    return call("print.pip_hinge", **params)


def test_radial_gap_at_13_angles() -> None:
    """The pins are 64-gon pyramids with 45 deg facets in 64-gon pockets grown by fit_radial square to the facets:
    at turns that are multiples of 360/64 deg the facets are parallel, so the kernel's min_gap between the a part
    and the turned b part is exactly fit_radial (the face gaps of 0.45 are wider): checked at 13 angles -180 + 28.125 k.
    With fit_radial_mm 0.25 it is 0.25. Between aligned poses the gap is a little smaller (at most
    r (1 - cos(pi/64)) / sqrt(2) = 0.0017 less)."""
    res = _hinge()
    a, b = res.models["add_a"].manifold, res.models["add_b"].manifold
    assert res.data["radial_gap_mm"] == 0.35 and res.data["face_gap_mm"] == approx(0.45)
    for k in range(13):
        assert a.min_gap(_turn(b, -180.0 + 28.125 * k), 2.0) == approx(0.35, abs=1e-9)
    mid = a.min_gap(_turn(b, 180.0 / N), 2.0)
    assert 0.35 - 2.0 * (1 - math.cos(math.pi / N)) / math.sqrt(2) - 1e-9 <= mid < 0.35
    tight = _hinge(fit_radial_mm=0.25)
    a, b = tight.models["add_a"].manifold, tight.models["add_b"].manifold
    for k in (0, 3, 7, 12):
        assert a.min_gap(_turn(b, -180.0 + 28.125 * k), 2.0) == approx(0.25, abs=1e-9)


def _first_contact(part_a: manifold3d.Manifold, part_b: manifold3d.Manifold, stop: float) -> float:
    """The first turn (towards stop) at which b touches a: 1 deg scan, then bisection to 0.001 deg."""
    sign = 1.0 if stop > 0 else -1.0

    def touch(deg: float) -> bool:
        return part_a.min_gap(_turn(part_b, sign * deg), 0.5) < 1e-7

    lo = 0.0
    for step in range(1, 181):
        if touch(float(step)):
            hi = float(step)
            break
        lo = float(step)
    else:
        raise AssertionError("no contact within 180 deg")
    while hi - lo > 1e-3:
        mid = (lo + hi) / 2.0
        lo, hi = (lo, mid) if touch(mid) else (mid, hi)
    return sign * hi


def test_stop_lands_at_stop_deg() -> None:
    """With stop_deg 30, part a = (a block round the hinge - cut_a) + add_a and part b = add_b: b's knuckle turns
    freely and its leading face lands flat on a's body exactly at 30 deg (first contact 30 +- 0.1 deg; before it the
    gap stays open, beyond it they overlap). The same with stop_deg -20 on the other side. The joint's range ends at
    the stop and is free the other way."""
    block = manifold3d.Manifold.cube((24.0, 30.0, 12.0)).translate((0.0, -15.0, 0.0))
    for stop in (30.0, -20.0):
        res = _hinge(stop_deg=stop)
        limits = (-180.0, stop) if stop > 0 else (stop, 180.0)
        assert (res.data["range_min_deg"], res.data["range_max_deg"]) == limits
        part_a = (block - res.models["cut_a"].manifold) + res.models["add_a"].manifold
        part_b = res.models["add_b"].manifold
        assert len(part_a.decompose()) == 1 and (part_a ^ part_b).volume() == 0.0
        assert _first_contact(part_a, part_b, stop) == approx(stop, abs=0.1)
        assert part_a.min_gap(_turn(part_b, stop * 0.5), 0.5) > 0.1
        assert (part_a ^ _turn(part_b, stop + math.copysign(0.5, stop))).volume() > 0.0


def _pyramid(base_r: float, s_face: float, direction: int) -> manifold3d.Manifold:
    """An analytic pin: a 64-gon pyramid of base circumradius base_r on the plane x = s_face, 45 deg facets (height
    base_r cos(pi/64)), apex along +x (direction 1) or -x, on the axis y = 0, z = 4."""
    h = base_r * math.cos(math.pi / N)
    cone = manifold3d.Manifold.cylinder(h, base_r, 0.0, N)
    if direction < 0:
        cone = cone.mirror((0.0, 0.0, 1.0))
    # local (x across = +y, y up = +z, s along = +x)
    m4 = np.array([[0.0, 0.0, 1.0, s_face], [1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 4.0]])
    return cone.transform(m4)


def test_zone_holds_the_pins() -> None:
    """The zone contains each pin (the analytic pyramids on the a faces at 7.775 and 16.225 after the 0.45 face
    gaps: difference volume 0) and each pin's root, 2 mm of the a knuckle round it (a d4 cylinder); it stays in the
    pocket's air gap (no overlap with part b)."""
    res = _hinge()
    zone = res.models["zone"].manifold
    pins = [_pyramid(2.0, 7.775, +1), _pyramid(2.0, 16.225, -1)]
    root_left = manifold3d.Manifold.cylinder(2.0, 2.0, 2.0, N).rotate((0.0, 90.0, 0.0)).translate((5.775, 0.0, 4.0))
    root_right = manifold3d.Manifold.cylinder(2.0, 2.0, 2.0, N).rotate((0.0, 90.0, 0.0)).translate((16.225, 0.0, 4.0))
    for solid in (*pins, root_left, root_right):
        assert (solid - zone).volume() == approx(0.0, abs=1e-9)
    assert (zone ^ res.models["add_b"].manifold).volume() == approx(0.0, abs=1e-9)
    assert zone.volume() > sum(p.volume() for p in pins)


def _flat_down(m: manifold3d.Manifold, sign: float) -> int:
    """Triangles off the bed whose normal is within 45 deg of straight down (sign -1, a part's surface) or straight
    up (sign +1, a cut's surface: the body's ceiling over the cut)."""
    mm = m.to_mesh64()
    v = np.asarray(mm.vert_properties)[:, :3]
    t = np.asarray(mm.tri_verts)
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    n = np.cross(b - a, c - a)
    ln = np.linalg.norm(n, axis=1)
    n = n / np.maximum(ln, 1e-300)[:, None]
    z = np.stack([a[:, 2], b[:, 2], c[:, 2]], axis=1)
    off_bed = z.max(axis=1) > 1e-6 if sign < 0 else z.min(axis=1) > 1e-6
    flat = sign * n[:, 2] > math.sqrt(0.5) + 1e-9
    return int((flat & off_bed & (ln > 1e-12)).sum())


def test_no_flat_downward_face_over_air() -> None:
    """At the printed pose no downward face over an air gap is flatter than 45 deg: none of the parts' faces
    (add_a + add_b, off the bed) has a normal within 45 deg of straight down, and no face of cut_a or cut_b (the
    bodies' ceilings over the cut air) one within 45 deg of straight up; with and without a 30 deg stop. Negative
    control: a 60 deg stop leaves its stop face 30 deg from the bed (W_PRINT_PIP_OVERHANG) and the check finds it."""
    for stop in (None, 30.0):
        res = _hinge(stop_deg=stop)
        out = res.models["out"].manifold
        assert _flat_down(out, -1.0) == 0
        assert _flat_down(res.models["cut_a"].manifold, +1.0) == 0
        assert _flat_down(res.models["cut_b"].manifold, +1.0) == 0
    steep = envelope("print.pip_hinge", origin_mm=[0, 0, 4], knuckles=ABA, stop_deg=60)
    assert steep["warn"][0]["code"] == "W_PRINT_PIP_OVERHANG"
    res = _hinge(stop_deg=60)
    assert _flat_down(res.models["cut_a"].manifold, +1.0) > 0


def test_intents_and_model_names(ws: Any) -> None:
    """feature hinge1 with a stop: the joint model out carries hinge1_clearance, hinge1_z_gap_layers, hinge1_stop
    and hinge1_solid_zone (every target resolves on it), add_a the solid zone; the models save as hinge1 (out),
    hinge1-add_a, hinge1-cut_a, hinge1-add_b, hinge1-cut_b and hinge1-zone; the joint is revolute a -> b about the
    axis with range -180..30 deg (nothing holds it on the other side); no intent is lost."""
    env = envelope("print.pip_hinge", origin_mm=[0, 0, 4], knuckles=ABA, stop_deg=30, feature="hinge1")
    assert env["models"] == {
        "out": "hinge1@v1",
        "add_a": "hinge1-add_a@v1",
        "cut_a": "hinge1-cut_a@v1",
        "add_b": "hinge1-add_b@v1",
        "cut_b": "hinge1-cut_b@v1",
        "zone": "hinge1-zone@v1",
    }
    assert "warn" not in env
    res = _hinge(stop_deg=30, feature="hinge1")
    out = res.models["out"]
    ids = [i.id for i in out.intents]
    assert ids == ["hinge1_clearance", "hinge1_z_gap_layers", "hinge1_stop", "hinge1_solid_zone"]
    assert all(resolves(out, t) for i in out.intents for t in i.targets)
    by_id = {i.id: i for i in out.intents}
    # the designed 0.35 less the facets' loss between aligned poses (2 (1 - cos(pi/64)) / sqrt(2) = 0.0017) and the
    # 0.002 measuring band, rounded down: 0.3462
    assert by_id["hinge1_clearance"].params == {"min_gap_mm": 0.3462, "joint": "hinge1", "range_deg": [-180.0, 30.0]}
    assert by_id["hinge1_z_gap_layers"].params == {"min_layers": 2, "printer": "printer:fdm_generic_0.4"}
    assert by_id["hinge1_stop"].params["at_deg"] == 30.0
    assert by_id["hinge1_solid_zone"].params["direction"] == [1.0, 0.0, 0.0]
    assert [i.id for i in res.models["add_a"].intents] == ["hinge1_solid_zone"]
    assert out.bodies() == 3 and res.data["knuckles"] == 3
    assert res.data["joint"] == {
        "name": "hinge1",
        "kind": "revolute",
        "parent": "a",
        "child": "b",
        "origin_mm": [0.0, 0.0, 4.0],
        "axis": [1.0, 0.0, 0.0],
        "range_deg": [-180.0, 30.0],
        "home_deg": 0.0,
    }


def test_bad_inputs() -> None:
    """Negative controls, each with its repaired call passing: a vertical axis (E_PARAM_RANGE on axis); an axis too
    low for the knuckles (retry raises origin_mm z to the knuckle radius); overlapping knuckles; only a knuckles; b
    knuckles too short for their pockets; a stop beyond 90 deg; an unknown knuckle key (E_PARAM_UNKNOWN); a b knuckle
    held from one side only warns W_PRINT_PIP_LOOSE."""
    with pytest.raises(CadError) as info:
        _hinge(axis="+z")
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "axis"
    with pytest.raises(CadError) as info:
        call("print.pip_hinge", origin_mm=[0, 0, 2], knuckles=ABA)
    assert info.value.param == "origin_mm" and info.value.retry["origin_mm"][2] == approx(3.801, abs=1e-3)
    assert call("print.pip_hinge", origin_mm=info.value.retry["origin_mm"], knuckles=ABA).data["knuckles"] == 3
    overlap = [dict(ABA[0], length_mm=10), ABA[1], ABA[2]]
    with pytest.raises(CadError) as info:
        _hinge(knuckles=overlap)
    assert info.value.code == "E_PARAM_RANGE" and "overlap" in info.value.msg
    with pytest.raises(CadError) as info:
        _hinge(knuckles=[ABA[0], dict(ABA[2])])
    assert info.value.code == "E_PARAM_RANGE"
    short = [ABA[0], dict(ABA[1], length_mm=4), dict(ABA[2], start_mm=12)]
    with pytest.raises(CadError) as info:
        _hinge(knuckles=short)
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "knuckles"
    with pytest.raises(CadError) as info:
        _hinge(stop_deg=120)
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "stop_deg"
    with pytest.raises(CadError) as info:
        _hinge(knuckles=[dict(ABA[0], width_mm=3), ABA[1], ABA[2]])
    assert info.value.code == "E_PARAM_UNKNOWN"
    loose = envelope("print.pip_hinge", origin_mm=[0, 0, 4], knuckles=ABA[:2])
    assert loose["ok"] and loose["warn"][0]["code"] == "W_PRINT_PIP_LOOSE"


def test_pins_must_reach_their_b_knuckle() -> None:
    """A pin holds its b knuckle only as far as it reaches into it across the face gap: pin_r cos(pi/64) - gap must
    be at least max(2.5 nozzle widths, fit_radial) = 1.0 for the generic printer. Knuckles a 0..8, b 15..23, a
    30..38 leave 7 mm gaps (the 2 mm pins reach 1.998 - 7 < 0: b is not held): E_PARAM_RANGE on knuckles whose retry
    lengthens b to 8.45 .. 29.55 (the 0.45 face fit each side); the retry builds, its pins reach 1.998 - 0.45 = 1.548
    and the parts keep exactly 0.35 apart. A 1.5 mm face fit on touching knuckles leaves 1.998 - 1.5 = 0.498:
    E_PARAM_RANGE on pin_r_mm with the retry ceil((1.5 + 1) / cos(pi/64), 0.01) = 2.51, which builds once the axis is
    raised to its knuckle radius. Knuckles without start_mm follow each other: a b a of 8 mm is the 0 .. 24 hinge."""
    far = [
        {"start_mm": 0, "length_mm": 8, "part": "a"},
        {"start_mm": 15, "length_mm": 8, "part": "b"},
        {"start_mm": 30, "length_mm": 8, "part": "a"},
    ]
    with pytest.raises(CadError) as info:
        _hinge(knuckles=far)
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "knuckles"
    assert info.value.retry == {
        "knuckles": [
            {"start_mm": 0.0, "length_mm": 8.0, "part": "a"},
            {"start_mm": 8.45, "length_mm": approx(21.1), "part": "b"},
            {"start_mm": 30.0, "length_mm": 8.0, "part": "a"},
        ]
    }
    fixed = _hinge(**info.value.retry)
    a, b = fixed.models["add_a"].manifold, fixed.models["add_b"].manifold
    assert a.min_gap(b, 2.0) == approx(0.35, abs=1e-9) and fixed.data["face_gap_mm"] == approx(0.45)
    with pytest.raises(CadError) as info:
        _hinge(fit_face_mm=1.5)
    assert info.value.param == "pin_r_mm" and info.value.retry == {"pin_r_mm": 2.51}
    raised = call("print.pip_hinge", origin_mm=[0, 0, 5], knuckles=ABA, fit_face_mm=1.5, pin_r_mm=2.51)
    assert raised.data["face_gap_mm"] == approx(1.5)
    following = [{"length_mm": 8, "part": p} for p in "aba"]
    same = _hinge(knuckles=following)
    assert same.models["add_b"].manifold.volume() == approx(_hinge().models["add_b"].manifold.volume(), rel=1e-12)
