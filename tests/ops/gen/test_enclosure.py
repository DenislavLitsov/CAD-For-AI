"""Acceptance tests of gen.enclosure (section 8.6). part.* and std.hole_spec are stubbed (other packages' ops);
the real composition, and check.intent on it, is checked in tests/integration/test_print_generators.py."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result
from cad_for_ai.lib.gen import enclosure as lib
from cad_for_ai.testing import approx, call, fixture_model, stub_op

pytestmark = pytest.mark.brep  # gen.enclosure requires build123d (it composes B-rep ops)

PART_OPS = ("part.primitive", "part.shell", "part.fillet", "part.extrude", "part.hole")


class _Recorder:
    """Stubs of the part ops: each records its call and answers a stand-in model (fixture:cube) with volume 1000
    (part.hole: volume_removed_mm3 10 per hole)."""

    def __init__(self) -> None:
        self.cube, _ = fixture_model("cube")
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def fn(self, name: str) -> Any:
        def answer(**p: Any) -> Result:
            self.calls.append((name, p))
            if name == "part.hole":
                n = len(p["at_mm"])
                return Result(data={"holes": n, "volume_removed_mm3": 10.0 * n}, models={"out": self.cube})
            return Result(data={"volume_mm3": 1000.0}, models={"out": self.cube})

        return answer

    def of(self, name: str) -> list[dict[str, Any]]:
        return [p for n, p in self.calls if n == name]


def _run(rec: _Recorder, **params: Any) -> Any:
    tap = {"tap_drill_mm": 2.5, "diameter_mm": 3.4}
    with (
        stub_op("part.primitive", fn=rec.fn("part.primitive")),
        stub_op("part.shell", fn=rec.fn("part.shell")),
        stub_op("part.fillet", fn=rec.fn("part.fillet")),
        stub_op("part.extrude", fn=rec.fn("part.extrude")),
        stub_op("part.hole", fn=rec.fn("part.hole")),
        stub_op("std.hole_spec", returns=tap) as spec,
    ):
        res = call("gen.enclosure", feature="box1", **params)
    return res, spec


def _rect(entity: dict[str, Any]) -> tuple[float, ...]:
    pts = np.asarray(entity["pts"], dtype=float)
    return (*pts.min(axis=0), *pts.max(axis=0))


@pytest.mark.parametrize("lid", ["snap", "slide"])
def test_variation_can_lose_contact_or_block_seating(lid):
    kwargs = {"inner_mm": [50, 30, 20], "lid": lid, "clearance_mm": 0.2}
    clear = _run(_Recorder(), **kwargs, gap_variation_mm=0.1)[0]
    assert clear.verdict == "pass"
    assert clear.data["lid_gap_range_mm"] == approx([0.1, 0.3])
    assert clear.data["min_engagement_mm"] == approx((0.5 if lid == "snap" else 1.0) - 0.3)
    blocked = _run(_Recorder(), **kwargs, gap_variation_mm=0.2)[0]
    assert blocked.verdict == "fail" and blocked.data["min_lid_gap_mm"] == 0
    lost = _run(_Recorder(), **(kwargs | {"clearance_mm": 0.4 if lid == "snap" else 0.9}), gap_variation_mm=0.1)[0]
    assert lost.verdict == "fail" and lost.data["min_engagement_mm"] == 0
    with pytest.raises(CadError) as err:
        _run(_Recorder(), **kwargs, lift_mm=10)
    assert err.value.param == "lift_mm"


def test_screw_enclosure_calls() -> None:
    """Inner 50 x 30 x 20, wall 2, screw lid M3 (tap drill 2.5 from std.hole_spec): base box 54 x 34 x 22 shelled
    2 mm with the top open, its four vertical edges rounded r2; four square corner posts of side 2.5 + 2 x 2 = 6.5
    filling the cavity's corners (x and y 2..8.5 and the mirrored ones) extruded 20 from the floor, each tapped 18
    deep from z 22 at its centre (5.25, 5.25) ...; lid 54 x 34 x 2 rounded, a lip of four straight pieces 4 mm up from
    its inner face (z 2) starting 6.5 + 0.2 from the inner walls, clearance holes over the posts drilled from the
    outer face (z 0); outer 54 x 34 x 24; the assembly turns the lid over onto the rim (x, y, z) -> (x, 34 - y,
    24 - z) and carries box1_clearance (lip to shell faces, 0.198) and box1_min_wall (the 2 mm walls less 0.025)."""
    rec = _Recorder()
    res, spec = _run(rec, inner_mm=[50, 30, 20])
    assert [(s["size"], s["kind"]) for s in spec] == [("M3", "tap"), ("M3", "clearance")]
    (prim_base, prim_lid) = rec.of("part.primitive")
    assert prim_base["size_mm"] == (54.0, 34.0, 22.0) and prim_lid["size_mm"] == (54.0, 34.0, 2.0)
    (shell,) = rec.of("part.shell")
    assert shell["open_faces"] == "box1_base.top" and shell["thickness_mm"] == 2.0
    fillets = rec.of("part.fillet")
    assert len(fillets) == 2 and fillets[0]["edges"].count("^") == 4 and fillets[0]["radius_mm"] == 2.0
    posts, lip = rec.of("part.extrude")
    squares = sorted(_rect(e) for e in posts["profile"].entities)
    assert squares == [
        approx((2.0, 2.0, 8.5, 8.5)),
        approx((2.0, 25.5, 8.5, 32.0)),
        approx((45.5, 2.0, 52.0, 8.5)),
        approx((45.5, 25.5, 52.0, 32.0)),
    ]
    assert posts["distance_mm"] == 20.0 and posts["op"] == "union"
    assert lip["distance_mm"] == 4.0 and len(lip["profile"].entities) == 4
    assert min(_rect(e)[0] for e in lip["profile"].entities) == approx(2.2)  # the short pieces at x = w + c
    assert sorted(_rect(e)[0] for e in lip["profile"].entities)[2] == approx(2.0 + 6.5 + 0.2)
    holes = rec.of("part.hole")
    assert len(holes) == 5 and all(h["kind"] == "tapped" and h["depth_mm"] == 18.0 for h in holes[:4])
    assert holes[0]["at_mm"] == [(5.25, 5.25, 22.0)]
    assert holes[4]["kind"] == "simple" and holes[4]["face"] == "box1_lid.bottom" and len(holes[4]["at_mm"]) == 4
    assert res.data["outer_mm"] == [54.0, 34.0, 24.0] and res.data["lid_gap_mm"] == 0.2
    asm = res.models["out"]
    place = np.asarray(asm.placements["lid"])
    assert sorted(asm.parts) == ["base", "lid"]
    assert place == approx(np.array([[1, 0, 0, 0], [0, -1, 0, 34], [0, 0, -1, 24], [0, 0, 0, 1]], dtype=float))
    ids = {i.id: i for i in asm.intents}
    assert ids["box1_clearance"].targets == ("lid/faces(of=box1_lip)", "base/faces(of=box1_shell)")
    # the designed 0.2 less the 0.002 measuring band, so the fresh assembly passes check.intent
    assert ids["box1_clearance"].params == {"min_gap_mm": 0.198} and ids["box1_min_wall"].params == {"min_mm": 1.975}


def test_snap_and_slide_calls() -> None:
    """snap: no posts or holes; the base gets two grooves (r 0.5 + 0.2, cut along x) centred 2 + 0.5 + 0.2 = 2.7
    below the rim (z 22 - 2.7 = 19.3), so their tops lie a wall (2) below it; the lid a closed lip ring 4 high and two
    beads (r 0.5) at the same depth (z 2 + 2.7 = 4.7 in the lid's print frame); outer 54 x 34 x 24; the thinnest
    wall is 2 - 0.5 behind the grooves (intent 1.475). slide: grooves 1 mm deep in the long walls under a 1 mm rim
    and the +x wall cut down (two cuts), only the two -x vertical edges rounded, a plain lid 51.8 x 31.6 x 2 placed
    at (2.2, 1.2, 22); outer 54 x 34 x (20 + 2.5 x 2 + 0.2) = 25.2; thinnest wall 1 (intent 0.975); no
    std.hole_spec call."""
    rec = _Recorder()
    res, spec = _run(rec, inner_mm=[50, 30, 20], lid="snap")
    assert spec == [] and rec.of("part.hole") == []
    cuts = [e for e in rec.of("part.extrude") if e["op"] == "cut"]
    assert len(cuts) == 2 and all(c["profile"].entities[0]["r"] == approx(0.7) for c in cuts)
    assert all(c["profile"].entities[0]["c"][1] == approx(19.3) for c in cuts)
    lid_parts = [e for e in rec.of("part.extrude") if e["op"] == "union"]
    assert len(lid_parts) == 3 and lid_parts[0]["distance_mm"] == 4.0
    assert all(b["profile"].entities[0]["c"][1] == approx(4.7) for b in lid_parts[1:])
    assert res.data["outer_mm"] == [54.0, 34.0, 24.0]
    assert {i.id: i for i in res.models["out"].intents}["box1_min_wall"].params == {"min_mm": 1.475}
    rec = _Recorder()
    res, spec = _run(rec, inner_mm=[50, 30, 20], lid="slide")
    assert spec == [] and len(rec.of("part.extrude")) == 2
    (fillet,) = rec.of("part.fillet")
    assert fillet["edges"].count("^") == 2 and "side[+x]" not in fillet["edges"]
    assert rec.of("part.primitive")[0]["size_mm"] == (54.0, 34.0, approx(25.2))
    assert rec.of("part.primitive")[1]["size_mm"] == (51.8, 31.6, 2.0)
    assert np.asarray(res.models["out"].placements["lid"])[:3, 3] == approx(np.array([2.2, 1.2, 22.0]))
    assert res.data["outer_mm"] == [54.0, 34.0, approx(25.2)]
    assert {i.id: i for i in res.models["out"].intents}["box1_min_wall"].params == {"min_mm": 0.975}


def test_intermediates_save_as_tmp(ws: Any) -> None:
    """The nested part ops save under <feature>_tmp_<step> names; nothing but the outputs (box1, box1-base,
    box1-lid) takes the output's names."""
    rec = _Recorder()
    _run(rec, inner_mm=[50, 30, 20], lid="snap")
    names = set(ws.names())
    outputs = {"box1", "box1-base", "box1-lid"}
    assert outputs <= names
    assert all(n.startswith("box1_tmp_") for n in names - outputs) and len(names - outputs) >= 8
    for name in names:
        assert bool(ws.names()[name][-1].get("intermediate")) == (name not in outputs)


def test_plans_and_errors() -> None:
    """Negative controls: an inner space too small for four M3 posts and a lip, an unknown lid kind, a corner radius
    larger than the wall (the corners would be r - (r - w) sqrt 2 thick: retry corner_r_mm = wall), a wall too thin
    for the snap grooves and a fastener without a tap drill (std.hole_spec stubbed to answer none) are
    E_PARAM_RANGE; the plans of the repaired sizes work."""
    with pytest.raises(CadError) as info:
        lib.plan((15.0, 15.0, 10.0), 2.0, "screw", 0.2, tap_drill=2.5)
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "inner_mm"
    with pytest.raises(CadError):
        lib.plan((50.0, 30.0, 20.0), 2.0, "hinged", 0.2)
    with pytest.raises(CadError) as info:
        lib.plan((50.0, 30.0, 20.0), 2.0, "snap", 0.2, corner_r=5.0)
    assert info.value.param == "corner_r_mm" and info.value.retry == {"corner_r_mm": 2.0}
    with pytest.raises(CadError) as info:
        lib.plan((50.0, 30.0, 20.0), 1.0, "snap", 0.2)
    assert info.value.param == "wall_mm" and info.value.retry == {"wall_mm": 1.3}
    with stub_op("std.hole_spec", returns={"diameter_mm": 3.4}), pytest.raises(CadError) as info:
        call("gen.enclosure", inner_mm=[50, 30, 20])
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "fastener"
    ok = lib.plan((30.0, 30.0, 10.0), 2.0, "screw", 0.2, tap_drill=2.5, corner_r=2.0)
    assert ok.outer == (34.0, 34.0, 14.0) and len(ok.posts) == 4 and ok.min_wall_mm == 1.975


@pytest.mark.parametrize(
    ("lid", "inner", "wall", "gap", "field"),
    [
        ("snap", [30, 20, 12], 2, 0.5, "clearance_mm"),
        ("snap", [30, 20, 12], 2, 0.7, "clearance_mm"),
        ("slide", [30, 20, 12], 2, 1.0, "clearance_mm"),
        ("slide", [30, 20, 12], 2, 1.2, "clearance_mm"),
        ("slide", [30, 20, 0.25], 2, 0.6, "clearance_mm"),
        ("screw", [30, 30, 0.25], 2, 0.2, "inner_mm"),
        ("screw", [30, 30, 4], 0.2, 0.1, "wall_mm"),
    ],
)
def test_lid_engagement_and_drill_point_limits(lid, inner, wall, gap, field):
    rec = _Recorder()
    options = {"inner_mm": inner, "lid": lid, "wall_mm": wall, "clearance_mm": gap, "corner_r_mm": min(wall, 1)}
    with pytest.raises(CadError) as fault:
        _run(rec, **options)
    assert not rec.calls
    assert fault.value.code == "E_PARAM_RANGE" and fault.value.param == field
    repaired, _ = _run(rec, **(options | fault.value.retry))
    data = repaired.data
    if lid == "screw":
        assert data["tap_depth_mm"] >= 1 and data["lid_engagement_mm"] is None
    else:
        assert data["lid_engagement_mm"] > 0 and data["tap_depth_mm"] is None


def test_large_tap_keeps_the_whole_conical_point_above_the_floor():
    import math

    p = lib.plan((60, 60, 8), 2, "screw", 0.2, tap_drill=8.5, clearance_drill=11)
    assert 1 < p.tap_depth < 6
    assert p.tap_depth + 4.25 / math.tan(math.radians(59)) == pytest.approx(8)
