"""Acceptance tests of print.pip_swivel (section 8.6)."""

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
COS = math.cos(math.pi / N)


def _turn(m: manifold3d.Manifold, deg: float, x: float = 0.0, y: float = 0.0) -> manifold3d.Manifold:
    return m.translate((-x, -y, 0.0)).rotate((0.0, 0.0, deg)).translate((x, y, 0.0))


def _sizes(scale: float) -> dict[str, float]:
    """The documented sizes for the generic printer (line 0.4, layer 0.2, fits 0.35 / 0.45 / 0.6): neck r = 2.5 s,
    head 1.6 r, head height 0.4 r, flat top 0.4 r, tongue 1.5 r wide and 0.8 r high; the slot reaches 0.6 over the
    tongue; the seat rises max(0.8 r, 4 x 0.2 + 0.4) over it; the ring's wall round the head's cavity (head + 0.35 /
    cos(pi/64), polygon-exact) is max(4 x 0.4, 0.6 r); the tongue ends 1.6 r past the ring's clearance (ring + 0.35 /
    cos(pi/64))."""
    r = 2.5 * scale
    head, top = 1.6 * r, 0.4 * r
    slot_top = 0.8 * r + 0.6
    neck_top = slot_top + max(0.8 * r, 1.2)
    head_top = neck_top + (head - r) + 0.4 * r
    ring = head + 0.35 / COS + max(1.6, 0.6 * r)
    return {
        "r": r,
        "head": head,
        "top": top,
        "neck_top": neck_top,
        "head_top": head_top,
        "pin_top": head_top + head - top,
        "tongue_w": 1.5 * r,
        "tongue_h": 0.8 * r,
        "tongue_len": ring + 0.35 / COS + 1.6 * r,
        "ring": ring,
    }


def test_radial_gap_at_aligned_turns() -> None:
    """The pin and the ring's cavity are revolutions with 64 segments, the cavity the pin's outline grown by
    fit_radial in the cos(pi/64)-scaled metric (polygon-exact): at turns that are multiples of 360/64 deg (within the
    +-30 deg swing) the kernel's min_gap between the ring and the turned pin + tongue is exactly fit_radial (the
    tongue's slot is fit_face wider, its ceiling fit_bridge higher); with fit_radial_mm 0.3 it is 0.3."""
    res = call("print.pip_swivel", at_mm=[5, 3, 0])
    a, b = res.models["add_a"].manifold, res.models["add_b"].manifold
    assert res.data["ring_gap_mm"] == 0.35 and res.data["neck_r_mm"] == approx(2.5)
    assert len(a.decompose()) == 1 and len(b.decompose()) == 1
    for k in range(-5, 6):
        assert a.min_gap(_turn(b, 5.625 * k, 5.0, 3.0), 2.0) == approx(0.35, abs=1e-9)
    tight = call("print.pip_swivel", at_mm=[0, 0, 0], fit_radial_mm=0.3)
    assert tight.models["add_a"].manifold.min_gap(_turn(tight.models["add_b"].manifold, 11.25), 2.0) == approx(
        0.3, abs=1e-9
    )


def test_bodies_meet_at_the_stop() -> None:
    """Part a = (a 40 x 40 x 14 block - cut_a) + add_a, part b = (a 40 x 40 x 10 block - cut_b) + add_b: one body
    each, apart by fit_radial (b's face keeps 0.35 from the ring's 64-gon, the same phase); the wedges leave stop_deg
    on each side, so turned about the axis b's wedge face lands flat on a's at exactly +-stop_deg (first contact
    30 +- 0.1 deg by default, 40 +- 0.1 with stop_deg 40); beyond the stop they overlap. The tongue still has room at
    the stop (its slot runs a margin further)."""
    for stop in (None, 40.0):
        res = call("print.pip_swivel", at_mm=[0, 0, 0], **({} if stop is None else {"stop_deg": stop}))
        s = res.data["stop_deg"]
        assert s == (30.0 if stop is None else stop)
        block_a = manifold3d.Manifold.cube((40.0, 40.0, 14.0)).translate((-20.0, -20.0, 0.0))
        block_b = manifold3d.Manifold.cube((40.0, 40.0, 10.0)).translate((-20.0, -20.0, 0.0))
        pa = (block_a - res.models["cut_a"].manifold) + res.models["add_a"].manifold
        pb = (block_b - res.models["cut_b"].manifold) + res.models["add_b"].manifold
        assert len(pa.decompose()) == 1 and len(pb.decompose()) == 1
        assert pa.min_gap(pb, 2.0) == approx(0.35, abs=1e-9)
        for sign in (1.0, -1.0):
            assert pa.min_gap(_turn(pb, sign * (s - 0.1)), 1.0) > 0.0
            assert pa.min_gap(_turn(pb, sign * s), 1.0) < 1e-6
            assert (pa ^ _turn(pb, sign * (s + 0.1))).volume() > 0.0
        tongue_room = res.models["add_a"].manifold.min_gap(_turn(res.models["add_b"].manifold, s), 1.0)
        assert tongue_room > 0.3


@pytest.mark.parametrize("scale", [1.0, 2.0, 3.0])
def test_zone_holds_pin_and_tongue(scale: float) -> None:
    """At scales 1, 2 and 3 the zone contains the pin and the tongue (difference volume 0) and stays off the ring
    (no overlap with add_a): it grows them 0.15 mm, inside every fit. The pin and the tongue are rebuilt
    independently from the documented sizes (_sizes): the pin as the revolved outline (64 segments), the tongue as a
    bar tongue_len x 1.5 r x 0.8 r along heading 30 deg."""
    res = call("print.pip_swivel", at_mm=[0, 0, 0], heading_deg=30, scale=scale)
    zone = res.models["zone"].manifold
    sz = _sizes(scale)
    r, head, top = sz["r"], sz["head"], sz["top"]
    outline = [
        (0.0, 0.0),
        (r, 0.0),
        (r, sz["neck_top"]),
        (head, sz["neck_top"] + head - r),
        (head, sz["head_top"]),
        (top, sz["pin_top"]),
        (0.0, sz["pin_top"]),
    ]
    pin = manifold3d.Manifold.revolve(manifold3d.CrossSection([outline]), N)
    tongue = (
        manifold3d.Manifold.cube((sz["tongue_len"], sz["tongue_w"], sz["tongue_h"]))
        .translate((0.0, -sz["tongue_w"] / 2.0, 0.0))
        .rotate((0.0, 0.0, 30.0))
    )
    add_b = res.models["add_b"].manifold
    assert (add_b - (pin + tongue)).volume() == approx(0.0, abs=1e-6) and (add_b ^ (pin + tongue)).volume() == approx(
        add_b.volume(), rel=1e-9
    )
    for solid in (pin, tongue):
        assert (solid - zone).volume() == approx(0.0, abs=1e-9)
    assert (zone ^ res.models["add_a"].manifold).volume() == approx(0.0, abs=1e-9)
    assert res.data["ring_r_mm"] == approx(sz["ring"])


def test_intents_names_and_scale(ws: Any) -> None:
    """feature sw1: models out (pin + ring, two bodies, the intents), add_a, cut_a, add_b (the solid zone), cut_b
    and zone save as sw1, sw1-add_a ... sw1-zone; the intents sw1_clearance (range +-30 deg; the designed 0.35 less
    the head's facet loss between aligned poses 4 (1 - cos(pi/64)) = 0.0048 and the 0.002 band, rounded down:
    0.3431), sw1_z_gap_layers, a stop for each side (sw1_stop at +30, sw1_stop_minus at -30 deg) and sw1_solid_zone
    (along the heading, reach 1.6 r = 4) resolve on out; the joint turns b about +z. scale 0.85 makes the neck 2.125
    and the ring 1.6 x 2.125 + 0.35 / cos(pi/64) + 1.6."""
    env = envelope("print.pip_swivel", at_mm=[0, 0, 0], feature="sw1")
    assert env["models"]["out"] == "sw1@v1" and env["models"]["zone"] == "sw1-zone@v1"
    assert sorted(env["models"]) == ["add_a", "add_b", "cut_a", "cut_b", "out", "zone"]
    res = call("print.pip_swivel", at_mm=[0, 0, 0], heading_deg=90, feature="sw1")
    out = res.models["out"]
    assert [i.id for i in out.intents] == [
        "sw1_clearance",
        "sw1_z_gap_layers",
        "sw1_stop",
        "sw1_stop_minus",
        "sw1_solid_zone",
    ]
    assert all(resolves(out, t) for i in out.intents for t in i.targets)
    by_id = {i.id: i for i in out.intents}
    assert by_id["sw1_clearance"].params["range_deg"] == [-30.0, 30.0]
    assert by_id["sw1_clearance"].params["min_gap_mm"] == 0.3431
    assert [by_id[k].params["at_deg"] for k in ("sw1_stop", "sw1_stop_minus")] == [30.0, -30.0]
    assert by_id["sw1_solid_zone"].params["direction"] == [0.0, 1.0, 0.0]
    assert by_id["sw1_solid_zone"].params["reach_mm"] == approx(4.0)
    assert out.bodies() == 2 and res.data["joint"]["axis"] == [0.0, 0.0, 1.0]
    small = call("print.pip_swivel", at_mm=[0, 0, 0], scale=0.85)
    assert small.data["neck_r_mm"] == approx(2.125) and small.data["ring_r_mm"] == approx(3.4 + 0.35 / COS + 1.6)
    assert small.data["ring_gap_mm"] == 0.35


def test_small_scale_is_refused() -> None:
    """The head must overlap its seat by two line widths (0.8) beyond fit_radial (0.35): (1.6 - 1) x 2.5 s cos(pi/64)
    >= 1.15, so scale >= 0.7676; scale 0.5 and 0.3 are E_PARAM_RANGE with the retry scale 0.77, which builds a ring
    of one body whose wall round the head's cavity is 4 lines (section at the head's middle: inner circumradius
    1.6 x 1.925 + 0.35 / cos(pi/64), outer that + 1.6)."""
    for bad in (0.5, 0.3):
        with pytest.raises(CadError) as info:
            call("print.pip_swivel", at_mm=[0, 0, 0], scale=bad)
        assert info.value.code == "E_PARAM_RANGE" and info.value.param == "scale"
        assert info.value.retry == {"scale": 0.77}
    res = call("print.pip_swivel", at_mm=[0, 0, 0], scale=0.77)
    ring = res.models["add_a"].manifold
    assert len(ring.decompose()) == 1
    sz = _sizes(0.77)
    z = sz["head_top"] - 0.2 * sz["r"]
    radii = sorted(float(np.linalg.norm(np.asarray(p), axis=1).max()) for p in ring.slice(z).to_polygons())
    assert radii == [approx(sz["head"] + 0.35 / COS), approx(sz["ring"])]
    assert sz["ring"] - (sz["head"] + 0.35 / COS) == approx(1.6)


def test_bad_inputs() -> None:
    """Negative controls: stop_deg 0 or beyond 90 and scale 0 are E_PARAM_RANGE; the repaired calls build."""
    for bad in ({"stop_deg": 0}, {"stop_deg": 95}, {"scale": 0.0}):
        with pytest.raises(CadError) as info:
            call("print.pip_swivel", at_mm=[0, 0, 0], **bad)
        assert info.value.code == "E_PARAM_RANGE"
    assert call("print.pip_swivel", at_mm=[0, 0, 0], stop_deg=90).data["stop_deg"] == 90.0
