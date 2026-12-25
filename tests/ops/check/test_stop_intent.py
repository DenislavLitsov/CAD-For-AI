"""The stop requirement on assemblies with known stop angles, measured by the real asm.sweep.

A lid 40 x 20 x 4 mm lies on a base 40 x 20 x 10 mm and turns about the base's upper left edge. A wall stands to the
left of it, `wall_mm` away from the axis. The lid's upper left corner is 4 mm from the axis, straight above it at rest:
it reaches the wall after asin(wall_mm / 4), and with 4 mm the whole side of the lid lands on the wall at 90 deg."""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.model import Intent
from cad_for_ai.testing import call, envelope


def _box(lo: tuple[float, float, float], hi: tuple[float, float, float]) -> m3d.Manifold:
    return m3d.Manifold.cube(tuple(b - a for a, b in zip(lo, hi))).translate(lo)


def _placed(turn_deg: tuple[float, float, float], move: tuple[float, float, float]) -> np.ndarray:
    a, b, c = (math.radians(d) for d in turn_deg)
    rx = np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]])
    ry = np.array([[math.cos(b), 0, math.sin(b)], [0, 1, 0], [-math.sin(b), 0, math.cos(b)]])
    rz = np.array([[math.cos(c), -math.sin(c), 0], [math.sin(c), math.cos(c), 0], [0, 0, 1]])
    out = np.eye(4)
    out[:3, :3], out[:3, 3] = rz @ ry @ rx, move
    return out


def _lid_on_base(
    ws: Any,
    *,
    side: int = 1,
    wall_mm: float | None = 4.0,
    peg: bool = False,
    lift_mm: float = 0.0,
    limits: tuple[float, float] | None = (0.0, 110.0),
    frame: np.ndarray | None = None,
    **stop: Any,
) -> str:
    """The saved assembly with its stop requirement. side -1 turns the axis round, so that the lid opens to negative
    angles; `peg` puts a hook over the lid that it meets after a few degrees; lift_mm moves the lid up at rest."""
    base = _box((0, 0, 0), (40, 20, 10))
    if wall_mm is not None:
        base += _box((-wall_mm - 6, 0, 0), (0, 20, 5)) + _box((-wall_mm - 6, 0, 0), (-wall_mm, 20, 40))
    if peg:  # a hook 6 mm over the closed lid at x = 30: the lid's top meets its lower edge
        base += _box((28, 20, 0), (30, 26, 24)) + _box((28, 10, 20), (30, 26, 24)) + _box((28, 19, 0), (30, 21, 8))
    lid = _box((0, 0, 10 + lift_mm), (40, 19, 14 + lift_mm))
    models = {"base": base, "lid": lid}
    parts = {k: MeshModel.from_manifold(m, feature=k) for k, m in models.items()}
    m = np.eye(4) if frame is None else frame
    lo, hi = limits if limits else (0.0, 0.0)
    joint = Joint(
        "hinge",
        "revolute",
        "base",
        "lid",
        tuple(m[:3, :3] @ np.array([0.0, 0.0, 10.0]) + m[:3, 3]),
        tuple(m[:3, :3] @ np.array([0.0, -float(side), 0.0])),
        None if limits is None else tuple(sorted((side * lo, side * hi))),
    )
    refs = {k: PartRef(p.version_hash(), str(ws.save(p, k, op="test", result=None))) for k, p in parts.items()}
    params = {"joint": "hinge", **stop}
    asm = AsmModel(
        parts=refs,
        placements={k: m for k in refs},
        joints=(joint,),
        intents=(Intent("lid_stop", "stop", ("lid", "base"), params),),
    )
    return str(ws.save(asm, "box", op="test", result=None))


def _row(result: Any) -> dict[str, Any]:
    table = result.data["intents"]
    (row,) = [dict(zip(table["cols"], r)) for r in table["rows"]]
    return row


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("wall_mm", [4.0, 3.0, 1.5])
def test_a_lid_that_rests_on_its_base_stops_at_the_wall(ws: Any, side: int, wall_mm: float) -> None:
    """The lid touches the base from the start and keeps touching it along the axis. What stops it is the wall, and the
    reply shows that angle. The joint's range may end at the stop, before it or behind it."""
    angle = side * math.degrees(math.asin(wall_mm / 4))
    turned = _placed((20, -35, 70), (130, -45, 60))
    for limits, frame in (((0, 110), None), ((0, abs(angle)), turned), ((0, 20), None), (None, turned)):
        model = _lid_on_base(ws, side=side, wall_mm=wall_mm, limits=limits, frame=frame, at_deg=angle)
        result = call("check.intent", model=model)
        row = _row(result)
        assert row["status"] == "pass" and result.verdict == "pass", (limits, row)
        assert row["value"] == pytest.approx(angle, abs=0.02) and row["limit"] == pytest.approx(angle)
        assert row["op"] == "asm.sweep"


@pytest.mark.parametrize("side", [1, -1])
def test_a_stop_at_another_angle_fails_and_shows_it(ws: Any, side: int) -> None:
    """The wall is met at asin(3/4) = 48.59 deg. Asked for 40 deg, nothing has stopped the lid a little behind it. Asked
    for 60 deg, or for 48 deg within 0.5, the row shows the angle that was found and the summary says which is which."""
    found = side * math.degrees(math.asin(3 / 4))
    for asked, tol in ((60.0, 0.5), (48.0, 0.5)):
        result = call("check.intent", model=_lid_on_base(ws, side=side, wall_mm=3, at_deg=side * asked, tol_deg=tol))
        row = _row(result)
        assert row["status"] == "fail" and result.verdict == "fail"
        assert row["value"] == pytest.approx(found, abs=0.02) and row["limit"] == side * asked
        (check,) = result.checks
        assert check.margin == pytest.approx(-abs(found - side * asked), abs=0.02) and check.tol == tol
        for word in ("lid", "base", f"{found:.2f}", f"{side * asked:g} deg"):
            assert word in check.why and word in result.summary, (word, result.summary)
    assert call(
        "check.intent", model=_lid_on_base(ws, side=side, wall_mm=3, at_deg=side * 48, tol_deg=0.6)
    ).verdict == ("pass")
    early = call("check.intent", model=_lid_on_base(ws, side=side, wall_mm=3, at_deg=side * 40))
    assert _row(early)["status"] == "fail" and _row(early)["value"] is None
    assert "nothing stops hinge" in early.summary and "up to 41 deg" in early.summary.replace("-", "")


@pytest.mark.parametrize("side", [1, -1])
def test_what_blocks_the_lid_before_the_stop_fails_it(ws: Any, side: int) -> None:
    """A hook hangs 6 mm over the lid at x = 28..30. The lid's top is 4 mm above the axis, the hook's lower edge 10 mm:
    at x = 30 they meet at atan(10/30) - asin(4/sqrt(30^2 + 10^2)) = 11.17 deg. The wall at 90 deg is right all the
    same, and it does not matter to which side the lid opens."""
    met = side * (math.degrees(math.atan2(10, 30)) - math.degrees(math.asin(4 / math.hypot(30, 10))))
    for limits in ((0, 90), (0, 110)):
        result = call("check.intent", model=_lid_on_base(ws, side=side, peg=True, limits=limits, at_deg=side * 90))
        row = _row(result)
        assert row["status"] == "fail" and row["value"] == pytest.approx(met, abs=0.02), row
        assert "before" in result.checks[0].why


@pytest.mark.parametrize("side", [1, -1])
def test_parts_that_overlap_at_rest_are_stuck(ws: Any, side: int) -> None:
    """The lid is modelled 0.5 mm inside the base: 40 x 19 x 0.5 = 380 mm3 are shared before it turns. No stop angle is
    right then, not even that of the closed lid itself."""
    for at in (90.0, 0.0):
        result = call("check.intent", model=_lid_on_base(ws, side=side, lift_mm=-0.5, limits=(0, 90), at_deg=side * at))
        assert _row(result)["status"] == "fail" and result.verdict == "fail"
        assert "380 mm3" in result.summary and "overlap" in result.summary


def test_a_lid_without_a_wall_is_not_stopped(ws: Any) -> None:
    """Nothing is found, and the reply says so in words instead of an empty value alone. What it states about its
    accuracy belongs to the angle: how exactly the sweep knows the gap on the way has nothing to do with it."""
    env = envelope("check.intent", model=_lid_on_base(ws, wall_mm=None, lift_mm=0.3, at_deg=90))
    assert env["verdict"] == "fail" and env["data"]["intents"]["rows"][0][3] is None
    assert "nothing stops hinge up to 91 deg" in env["summary"]
    assert env["accuracy"] == {"abs_deg": 0.01}


@pytest.mark.parametrize(("lift_mm", "marker"), [(0.0, " (low resolution)"), (0.3, "")])
def test_a_long_reason_is_cut_between_words_and_kept_whole(ws: Any, lift_mm: float, marker: str) -> None:
    """The summary has room for 160 characters, the marker of a warning included: a lid that keeps touching its base
    has one, because a thin stop could hide between two poses. A longer reason ends after a whole word, so that no
    number is halved, and stands in full among the reasons. Its text is what the requirement was given."""
    told = (
        "the lid has to stand upright by itself, "
        + "with 12.345 mm of room behind it, " * 3
        + "or it falls on the hand"
    )
    asm = _hinged(_box((0, 0, 0), (40, 20, 10 - lift_mm)), _box((0, 0, 10), (40, 19, 14)), 10)
    (need,) = asm.intents
    whole = f"nothing stops hinge up to 91 deg: {told}"
    for name in ("lid_stop", "lid_stop_1", "lid_stop_12", "lid_stop_123", "lid_stop_1234"):  # the cut moves on
        env = envelope("check.intent", model=asm.evolve(intents=(replace(need, id=name, why=told),)))
        assert env["data"]["reasons"] == {name: whole} and env["summary"].endswith(marker)
        shown = env["summary"].removesuffix(marker)
        assert 140 < len(env["summary"]) <= 160 and shown.endswith(" ...")
        assert f"FAIL 1 intents: 0 pass, 1 fail ({name}: {whole})".startswith(shown.removesuffix("..."))


@pytest.mark.parametrize("side", [1, -1])
def test_the_closed_position_can_be_the_stop(ws: Any, side: int) -> None:
    """at_deg 0, the home position at one end of the range: the base keeps the lid from turning on to the other side. A
    lid that hangs 1 mm over the base turns on by asin(1/40) = 1.43 deg. In the middle of a range nobody can tell which
    side is meant."""
    good = call("check.intent", model=_lid_on_base(ws, side=side, at_deg=0))
    assert _row(good)["status"] == "pass" and _row(good)["value"] == pytest.approx(0, abs=0.02)
    loose = call("check.intent", model=_lid_on_base(ws, side=side, lift_mm=1, at_deg=0, tol_deg=1))
    assert _row(loose)["status"] == "fail"
    assert _row(loose)["value"] == pytest.approx(-side * math.degrees(math.asin(1 / 40)), abs=0.02)
    for limits in ((-10, 110), None):
        unsure = call("check.intent", model=_lid_on_base(ws, side=side, limits=limits, at_deg=0))
        assert _row(unsure)["status"] == "unchecked" and unsure.verdict == "incomplete"
        assert "side" in unsure.summary


def test_a_stop_is_an_angle(ws: Any) -> None:
    """A slide has no angle to stop at. The requirement cannot be judged, and the reply says why."""
    parts = {"rail": MeshModel.from_manifold(_box((0, 0, 0), (60, 10, 2)), feature="rail")}
    parts["car"] = MeshModel.from_manifold(_box((0, 0, 2), (10, 10, 7)), feature="car")
    asm = AsmModel(
        parts={k: PartRef(p.version_hash(), k) for k, p in parts.items()},
        joints=(Joint("slide", "prismatic", "rail", "car", (0, 0, 0), (1, 0, 0), (0, 50)),),
        intents=(Intent("end", "stop", ("rail", "car"), {"joint": "slide", "at_deg": 40}),),
    ).with_parts(parts)
    result = call("check.intent", model=asm)
    assert _row(result)["status"] == "unchecked" and result.verdict == "incomplete"
    assert "slide moves in mm" in result.summary


def _hinged(base: Any, lid: Any, axis_z: float, at_deg: float = 90.0) -> AsmModel:
    """Two parts, manifolds or models, that turn about the line x = 0, z = axis_z, the lid upwards; with the stop."""
    parts = {
        name: solid if isinstance(solid, MeshModel) else MeshModel.from_manifold(solid, feature=name)
        for name, solid in (("base", base), ("lid", lid))
    }
    return AsmModel(
        parts={k: PartRef(p.version_hash(), k) for k, p in parts.items()},
        joints=(Joint("hinge", "revolute", "base", "lid", (0, 0, axis_z), (0, -1, 0), (0, 110)),),
        intents=(Intent("lid_stop", "stop", ("lid", "base"), {"joint": "hinge", "at_deg": at_deg}),),
    ).with_parts(parts)


def _from_file(ws: Any, solid: m3d.Manifold, name: str) -> Any:
    """The solid as an STL file gives it back: its numbers have 32 bits."""
    ref = ws.save(MeshModel.from_manifold(solid, feature=name), name, op="test", result=None)
    call("io.write", model=str(ref), path=f"{name}.stl")
    return call("io.read", path=f"{name}.stl", units="mm").models["out"]


def _base_with_wall(top: float) -> m3d.Manifold:
    return _box((0, 0, 0), (40, 20, top)) + _box((-10, 0, 0), (0, 20, 5)) + _box((-10, 0, 0), (-4, 20, top + 30))


def test_parts_read_from_a_file_may_rest_on_each_other(ws: Any) -> None:
    """STL files store 32-bit numbers: a face at 10.1 mm comes back 4e-7 mm higher, so the lid that lies on it shares a
    little volume with the base. That is contact, not a stuck lid. Pressed 0.01 mm into the base it is stuck."""
    back = _from_file(ws, _base_with_wall(10.1), "base")
    for deeper, status in ((0.0, "pass"), (0.01, "fail")):
        lid = _box((0, 0, 10.1 - deeper), (40, 19, 14.1 - deeper))
        assert (back.manifold ^ lid).volume() > 0
        assert _row(call("check.intent", model=_hinged(back, lid, 10.1)))["status"] == status


@pytest.mark.parametrize("top", [10.1, 10.2, 33.4])
def test_parts_read_from_a_file_may_stand_a_hair_apart(ws: Any, top: float) -> None:
    """10.2 mm comes back 2e-7 mm lower, and the edge about which the lid turns lies that far beside the axis. Such a
    gap rules out nothing between two poses and does not end the search in an error. It is contact as well."""
    base, lid = (
        _from_file(ws, _base_with_wall(top), "base"),
        _from_file(ws, _box((0, 0, top), (40, 19, top + 4)), "lid"),
    )
    exact = _box((0, 0, top), (40, 19, top + 4))
    for other in (lid, exact):
        row = _row(call("check.intent", model=_hinged(base, other, top)))
        assert row["status"] == "pass" and row["value"] == pytest.approx(90, abs=0.02), row


def test_a_lid_may_rest_on_two_faces_that_share_a_film() -> None:
    """The lid lies on its base and against a cheek at its side, both 0.00005 mm too high. The two films hang together
    in an L that is as wide as the faces, so its width says nothing. Its depth as the lid is closed tells that it is
    contact. A cheek that reaches 0.01 mm into the lid holds it."""
    film = 0.00005
    lid = _box((0, 0, 10), (40, 19, 14))
    for cheek, status in ((film, "pass"), (0.01, "fail")):
        base = _base_with_wall(10) + _box((0, 0, 10 - 1), (40, 19, 10 + film)) + _box((0, -6, 0), (40, cheek, 16))
        (shared,) = (base ^ lid).decompose()
        assert min(b - a for a, b in zip(shared.bounding_box()[:3], shared.bounding_box()[3:])) > 1
        result = call("check.intent", model=_hinged(base, lid, 10))
        assert _row(result)["status"] == status, result.summary


def _door_and_tab(length: float, thick: float, tab: float, met: float) -> tuple[m3d.Manifold, m3d.Manifold]:
    """A door that rests on its base and turns up about its lower edge, a wall that stops it at 90 deg, and a tab in its
    way: the door's upper side reaches the far lower edge of the tab after `met` deg."""
    x, a = 0.8 * length, math.radians(met)
    z = 10 + x * math.tan(a) + thick / math.cos(a)
    base = _box((0, 0, 0), (length, 60, 10)) + _box((-20, 0, 0), (0, 60, 5)) + _box((-20, 0, 0), (-thick, 60, 70))
    post = _box((x - 12, 61, 0), (x, 70, z + tab)) + _box((x - 12, 59, 0), (x, 70, 5))
    return base + post + _box((x - 12, 40, z), (x, 70, z + tab)), _box((0, 0, 10), (length, 60, 10 + thick))


@pytest.mark.parametrize(
    ("length", "thick", "tab", "angles"),
    [
        (600, 1.0, 1.0, (2.5, 5.5, 8.5, 12.0)),
        (800, 2.0, 2.0, (3.0, 5.5, 9.0)),
        (1000, 0.6, 0.6, (1.058, 1.806, 2.554)),  # these lie between the poses of a look every 3 mm
    ],
)
def test_a_thin_tab_in_the_way_of_a_large_door_is_found(
    length: float, thick: float, tab: float, angles: tuple[float, ...]
) -> None:
    """The door touches its base along the axis all the time, so no gap tells that something stands between two poses.
    At the tab a 600 mm door moves 5 mm in 0.6 deg, and door and tab together are 2 mm thick, those of the last door
    1.2 mm: everything thicker than 1 mm is found."""
    for met in angles:
        row = _row(call("check.intent", model=_hinged(*_door_and_tab(length, thick, tab, met), 10)))
        assert row["status"] == "fail" and row["value"] == pytest.approx(met, abs=0.02), (met, row)


@pytest.mark.parametrize(
    ("length", "thick", "lift", "met"), [(600, 1, 0, 86.3), (600, 1, 0, 87.2), (200, 1, 0.5, 87.22)]
)
def test_a_wire_just_before_the_stop_is_found(length: float, thick: float, lift: float, met: float) -> None:
    """The first look behind the wall at 90 deg lies up to 5 deg behind the last free one. A wire of 1 mm in between
    stands in the way as well, also of a door that hangs 0.5 mm over its base and touches nothing until then."""
    a, up = math.radians(met), 0.8 * length
    x, z = up * math.cos(a) - thick * math.sin(a), up * math.sin(a) + thick * math.cos(a)  # on the door's upper side
    base = (
        _box((0, 0, 0), (length, 60, 10 - lift)) + _box((-20, 0, 0), (0, 60, 5)) + _box((-20, 0, 0), (-thick, 60, 70))
    )
    wire = _box((x - 1, 20, 10 + z - 3), (x, 40, 10 + z))
    door = _box((0, 0, 10), (length, 60, 10 + thick))
    assert _row(call("check.intent", model=_hinged(base, door, 10)))["value"] == pytest.approx(90, abs=0.02)
    row = _row(call("check.intent", model=_hinged(base + wire, door, 10)))
    assert row["status"] == "fail" and row["value"] == pytest.approx(met, abs=0.15) and row["value"] <= met


def test_a_door_on_a_pin_with_a_running_fit_is_judged() -> None:
    """A 300 mm door on a 4 mm pin, in a bore that is 0.02 mm wider all round. The gap stays that small however far the
    door turns, which is no reason to look at 20,000 poses and give up."""
    pin = m3d.Manifold.cylinder(24, 2, 2, 24).translate((0, 0, -2))
    post = _box((-6, 270, -4), (-1.5, 300, 20)) + _box((-6, -6, -4), (6, 300, -1))
    leaf = m3d.Manifold.cylinder(20, 4, 4, 24) + _box((0, -1.5, 0), (300, 1.5, 20))
    leaf -= m3d.Manifold.cylinder(24, 2.02, 2.02, 24).translate((0, 0, -2))
    parts = {k: MeshModel.from_manifold(m, feature=k) for k, m in (("frame", pin + post), ("leaf", leaf))}
    asm = AsmModel(
        parts={k: PartRef(p.version_hash(), k) for k, p in parts.items()},
        joints=(Joint("swing", "revolute", "frame", "leaf", (0, 0, 0), (0, 0, 1), None),),
        intents=(Intent("open", "stop", ("leaf", "frame"), {"joint": "swing", "at_deg": 90}),),
    ).with_parts(parts)
    row = _row(call("check.intent", model=asm))
    assert row["status"] == "pass" and row["value"] == pytest.approx(90, abs=0.02), row


def test_a_stop_on_each_side_is_judged_on_its_side(ws: Any) -> None:
    """An arm between two posts stops at +25 and at -40 deg. Each requirement is measured from the middle to its own
    side, also one that was stored alone for a joint with both sides in its range. The reversed pair fails."""
    arm = _box((-1, -2, 0), (30, 2, 5))
    posts = m3d.Manifold()
    for angle in (25.0, -40.0):  # the arm's side, 2 mm from its middle, lands on the flat face of a post
        sign = math.copysign(1.0, angle)
        post = _box((15, 2, -5), (25, 12, 10)) if sign > 0 else _box((15, -12, -5), (25, -2, 10))
        posts += post.rotate((0, 0, angle))
    parts = {
        "frame": MeshModel.from_manifold(posts, feature="frame"),
        "arm": MeshModel.from_manifold(arm, feature="arm"),
    }

    def rig(*stops: float) -> AsmModel:
        intents = [
            Intent(f"s{i}", "stop", ("arm", "frame"), {"joint": "swing", "at_deg": a}) for i, a in enumerate(stops)
        ]
        return AsmModel(
            parts={k: PartRef(p.version_hash(), k) for k, p in parts.items()},
            joints=(Joint("swing", "revolute", "frame", "arm", (0, 0, 0), (0, 0, 1), (-40, 25)),),
            intents=tuple(intents),
        ).with_parts(parts)

    both = call("check.intent", model=rig(25, -40))
    values = {r[0]: r[3] for r in both.data["intents"]["rows"]}
    assert both.verdict == "pass" and values == {"s0": pytest.approx(25, abs=0.02), "s1": pytest.approx(-40, abs=0.02)}
    assert call("check.intent", model=rig(25)).verdict == "pass"
    assert call("check.intent", model=rig(-40)).verdict == "pass"
    assert call("check.intent", model=rig(40, -25)).data["failed"] == 2
