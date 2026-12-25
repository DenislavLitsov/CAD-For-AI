"""What print.pip_hinge and print.pip_swivel say about the gaps they really leave: enough empty layers for the printer
they are made for, and the distance between the parts as printed when a stop is close to the printed pose."""

from __future__ import annotations

import math
from typing import Any

import pytest

from cad_for_ai.testing import approx, call, envelope, profile

ABA = [{"length_mm": 8, "part": p} for p in "aba"]
JOINTS = {
    "print.pip_hinge": ({"origin_mm": [0, 0, 4.4], "knuckles": ABA}, "radial_gap_mm", ("j.pin", "j.pocket")),
    "print.pip_swivel": ({"at_mm": [0, 0, 0]}, "ring_gap_mm", ("j.pin", "j.cavity")),
}


def _printer(layer_mm: float) -> dict[str, Any]:
    """The generic printer with another layer height, and so with fits that were made for 0.2 mm layers."""
    return {"inherits": "fdm_generic_0.4", "layer_mm": layer_mm, "first_layer_mm": layer_mm}


def _codes(env: dict[str, Any]) -> list[str]:
    return [w["code"] for w in env.get("warn", [])]


def _layers(model: Any, between: tuple[str, str], printer: str) -> int:
    return call("check.fdm", model=model, between=list(between), printer=printer).data["z_gap_min_layers"]


@pytest.mark.parametrize("op", sorted(JOINTS))
@pytest.mark.parametrize(
    ("layer", "gap"), [(0.12, 0.35), (0.2, 0.35), (0.24, 0.35), (0.25, 0.36), (0.28, 0.4), (0.3, 0.43)]
)
def test_the_gap_leaves_two_layers_of_the_printer_empty(ws: Any, op: str, layer: float, gap: float) -> None:
    """Over a 45 deg pin the gap is sqrt(2) times as high as it is wide. 0.35 mm gives 0.495 mm, less than two layers of
    0.25 mm, so the gap grows to 2 x 0.25 / sqrt(2) = 0.354, rounded up to 0.36. The requirement names the printer, and
    check.intent counts the layers of that one, also when nobody passes it."""
    params, key, between = JOINTS[op]
    with profile("printer", "layers", _printer(layer)) as printer:
        env = envelope(op, **params, printer=printer, feature="j", save_as="j")
        assert _codes(env) == [] and env["data"][key] == approx(gap)
        made = call(op, **params, printer=printer, feature="j")
        (need,) = [i for i in made.models["out"].intents if i.kind == "z_gap_layers"]
        assert dict(need.params) == {"min_layers": 2, "printer": printer}
        assert _layers(made.models["out"], between, printer) >= 2
        checked = call("check.intent", model=env["models"]["out"], kinds=["z_gap_layers"])
        assert checked.verdict == "pass", checked.summary


@pytest.mark.parametrize("op", sorted(JOINTS))
def test_a_gap_given_in_the_call_stays_and_warns(ws: Any, op: str) -> None:
    """The caller's 0.35 mm with 0.28 mm layers: one layer stays empty, so the pin fuses. The warning names the gap that
    works, and the requirement fails. With that gap both are fine."""
    params, key, between = JOINTS[op]
    with profile("printer", "coarse", _printer(0.28)) as printer:
        env = envelope(op, **params, printer=printer, fit_radial_mm=0.35, feature="j", save_as="j")
        assert _codes(env) == ["W_PRINT_PIP_FUSE"] and env["data"][key] == 0.35
        text = env["warn"][0]["msg"]
        assert "fit_radial_mm" in text and "0.28 mm" in text and "0.4" in text
        assert _layers(env["models"]["out"], between, printer) == 1
        failed = call("check.intent", model=env["models"]["out"], kinds=["z_gap_layers"])
        assert failed.verdict == "fail" and failed.data["intents"]["rows"][0][3] == 1
        env = envelope(op, **params, printer=printer, fit_radial_mm=0.4, feature="j", save_as="j")
        assert _codes(env) == []
        assert call("check.intent", model=env["models"]["out"], kinds=["z_gap_layers"]).verdict == "pass"


def test_only_gaps_that_decide_are_warned_about(ws: Any) -> None:
    """Over the hinge's pins the 45 deg facets leave 0.35 x 1.41 = 0.495 mm whatever fit_bridge_mm says: two layers, so
    a small one is no reason to warn. The sides of the knuckles decide when there is a stop: a body that is higher than
    they are follows their round tops then. A face gap of 0.25 mm leaves one layer under it (0.354 mm), the 0.29 mm of
    the warning leave two. Without a stop the body stays clear of the whole turn, and any face gap leaves two."""
    import manifold3d as m3d

    from cad_for_ai.kernel.mesh import MeshModel

    params, _, between = JOINTS["print.pip_hinge"]
    env = envelope("print.pip_hinge", **params, fit_bridge_mm=0.3, feature="j", save_as="low")
    assert _codes(env) == [] and _layers(env["models"]["out"], between, "printer:fdm_generic_0.4") == 2
    for stop, face, layers in (({"stop_deg": 30}, 0.25, 1), ({"stop_deg": 30}, 0.29, 2), ({}, 0.25, 2), ({}, 0.2, 2)):
        env = envelope("print.pip_hinge", **params, **stop, fit_face_mm=face, feature="j")
        assert _codes(env) == (["W_PRINT_PIP_FUSE"] if layers < 2 else [])
        if layers < 2:
            text = env["warn"][0]["msg"]
            assert "fit_face_mm >= 0.29" in text and "higher than the knuckles" in text
        m = _solids(call("print.pip_hinge", **params, **stop, fit_face_mm=face, feature="j2"))
        high = m3d.Manifold.cube((24, 25, 12)) - m["cut_a"] + m["add_a"]
        flat = m3d.Manifold.cube((24, 25, 4)).translate((0, -25, 0)) - m["cut_b"] + m["add_b"]
        plate = MeshModel.from_manifold(high + flat, feature="plate")
        assert call("check.fdm", model=plate).data["z_gap_min_layers"] == layers


def test_a_face_gap_of_the_profile_grows_only_for_a_stop() -> None:
    """A profile tuned to a 0.25 mm face gap. It decides over two layers of 0.2 mm only when a hinge has a stop: then it
    grows to 0.29 mm and the summary says so. A free hinge, a swivel and a hinged box keep what the profile says."""
    with profile("printer", "tuned", {"inherits": "fdm_generic_0.4", "fit": {"pip_face_mm": 0.25}}) as printer:
        params, _, _ = JOINTS["print.pip_hinge"]
        free = envelope("print.pip_hinge", **params, printer=printer, feature="j")
        assert free["data"]["face_gap_mm"] == 0.25 and "layers" not in free["summary"]
        held = envelope("print.pip_hinge", **params, printer=printer, stop_deg=30, feature="j")
        assert held["data"]["face_gap_mm"] == 0.29 and _codes(held) == _codes(free) == []
        assert "radial gap 0.35 mm, face gap 0.29 mm (for 2 layers of 0.2 mm)" in held["summary"]
        slot = _swivel_parts(printer=printer, scale=1.2)[0]
        assert slot.data["min_gap_mm"] == approx(0.35) and "layers" not in slot.summary
        assert call("gen.hinge_box", inner_mm=[50, 30, 20], printer=printer).data["rim_gap_mm"] == approx(0.25)
    with profile("printer", "coarse", _printer(0.28)) as printer:
        both = envelope("print.pip_hinge", **{**params, "origin_mm": [0, 0, 14.4]}, printer=printer, stop_deg=-30)
        assert "radial gap 0.4 mm (for 2 layers of 0.28 mm), face gap 0.45 mm" in both["summary"]
        assert "part a tops z" in both["summary"] and len(both["summary"]) <= 160


def test_the_summary_names_a_wider_gap_over_the_tongue() -> None:
    """0.35 mm over the tongue are less than two layers of 0.2 mm, so the swivel gets 0.4 mm there."""
    with profile("printer", "roof", {"inherits": "fdm_generic_0.4", "fit": {"pip_bridge_mm": 0.35}}) as printer:
        env = envelope("print.pip_swivel", at_mm=[0, 0, 0], fit_radial_mm=0.7, scale=1.4, printer=printer)
    assert "gap 0.7 mm, 0.4 mm over the tongue (for 2 layers of 0.2 mm)" in env["summary"]
    assert env["data"]["min_gap_mm"] == 0.4 and "W_PRINT_PIP_FUSE" not in _codes(env)


@pytest.mark.parametrize(
    ("printer", "gap"),
    [("sls_generic_pa12", 0.5), ("mjf_generic_pa12", 0.5), ("dmls_generic", 0.5), ("sla_generic_msla", 0.3)],
)
def test_powder_and_resin_have_no_layers_to_count_and_nothing_to_bridge(printer: str, gap: float) -> None:
    """Powder and resin fill the gap and hold what prints over it. A swivel of scale 1.6 warns for strands of plastic
    only, and a tight gap that the caller asks for is not compared with layers. What stays is the gap that the printer
    keeps open: a stop close to the printed pose warns, with the smallest angle that keeps it."""
    ref = f"printer:{printer}"
    assert _codes(envelope("print.pip_swivel", at_mm=[0, 0, 0], scale=1.6, printer=ref)) == []
    assert _codes(envelope("print.pip_swivel", at_mm=[0, 0, 0], scale=1.6)) == ["W_PRINT_PIP_BRIDGE"]
    assert _codes(envelope("print.pip_swivel", at_mm=[0, 0, 0], fit_radial_mm=0.03, printer=ref)) == []
    small = envelope("print.pip_swivel", at_mm=[0, 0, 0], stop_deg=2, printer=ref)
    assert _codes(small) == ["W_PRINT_PIP_FUSE"] and f"keeps {gap:g} mm" in small["warn"][0]["msg"]


def test_a_requirement_for_a_printer_that_is_gone_is_not_judged(ws: Any) -> None:
    """The model was made for a printer whose profile is not there any more. Another printer's layers prove nothing, so
    the requirement is unchecked and says which profile is missing."""
    params, _, _ = JOINTS["print.pip_hinge"]
    with profile("printer", "borrowed", _printer(0.28)) as printer:
        env = envelope("print.pip_hinge", **params, printer=printer, feature="j", save_as="j")
    result = call("check.intent", model=env["models"]["out"], kinds=["z_gap_layers"])
    assert result.verdict == "incomplete" and "printer:borrowed" in result.summary


def test_a_requirement_without_a_printer_is_read_as_before(ws: Any) -> None:
    """Models saved by older versions carry only min_layers: the default printer's 0.2 mm layers count."""
    import cad_for_ai as cad

    params, _, _ = JOINTS["print.pip_hinge"]
    out = call("print.pip_hinge", **params, feature="j").models["out"]
    old = [type(i)(i.id, i.kind, i.targets, {"min_layers": 2}, i.why) for i in out.intents if i.kind == "z_gap_layers"]
    ref = cad.save(out.evolve(intents=tuple(old)), "old")
    assert call("check.intent", model=ref).verdict == "pass"


# --- stops near the printed pose, thin leaves and the free side of the hinge ------------------------------------------


def _solids(result: Any) -> dict[str, Any]:
    """The solids of a result; a repeated call hands over the names of saved models."""
    import cad_for_ai as cad

    return {k: (cad.load(m) if isinstance(m, str) else m).manifold for k, m in result.models.items()}


def _leaf(side: int, leaf_mm: float = 4.0) -> Any:
    """A leaf of a hinge on the y axis, on +x or -x."""
    import manifold3d as m3d

    return m3d.Manifold.cube((30, 24, leaf_mm)).translate((0 if side > 0 else -30, 0, 0))


def _hinge_parts(
    h_mm: float, stop: float | None, leaf_mm: float, pin_r_mm: float = 2.0, feature: str = "j", **fits: Any
) -> tuple[Any, ...]:
    """(result, part a, part b) of a hinge on the y axis with a leaf on each side: w = z x y = -x, so part a lies on -x
    for a positive stop."""
    params = {} if stop is None else {"stop_deg": stop}
    res = call(
        "print.pip_hinge",
        origin_mm=[0, 0, h_mm],
        axis="+y",
        knuckles=ABA,
        pin_r_mm=pin_r_mm,
        feature=feature,
        **params,
        **fits,
    )
    m = _solids(res)
    left, right = _leaf(-1, leaf_mm), _leaf(1, leaf_mm)
    a, b = (left, right) if (stop or 1) > 0 else (right, left)
    return res, (a - m["cut_a"]) + m["add_a"], (b - m["cut_b"]) + m["add_b"]


def _turned(m: Any, deg: float, h_mm: float) -> Any:
    """m turned about the y axis through z = h_mm by the right-hand rule."""
    return m.translate((0, 0, -h_mm)).rotate((0, deg, 0)).translate((0, 0, h_mm))


def _met(a: Any, b: Any, h_mm: float, to: float) -> float | None:
    """The first turn towards `to` at which b overlaps a: 0.5 deg steps, then halving."""

    def hit(deg: float) -> bool:
        return (a ^ _turned(b, math.copysign(deg, to), h_mm)).volume() > 1e-6

    steps = [k * 0.5 for k in range(1, int(abs(to) * 2) + 1)]
    late = next((d for d in steps if hit(d)), None)
    if late is None:
        return None
    early = late - 0.5
    while late - early > 1e-3:
        mid = (early + late) / 2
        early, late = (early, mid) if hit(mid) else (mid, late)
    return math.copysign(late, to)


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize(("h_mm", "pin_r_mm"), [(4.0, 2.0), (9.0, 3.0)])
def test_a_small_stop_reports_the_gap_that_is_really_there(h_mm: float, pin_r_mm: float, side: int) -> None:
    """The nearer the stop is to the printed pose, the nearer the stop face stands to the knuckle: at 5 deg 0.15 mm for
    a 3.8 mm knuckle, 0.17 mm for one of 4.8 mm. The reply gives the gap that the two solids have, and the warning the
    smallest stop that keeps 0.35 mm. That one works, and 0.3 deg less does not."""
    for stop in (3, 5, 10):
        res, a, b = _hinge_parts(h_mm, side * stop, h_mm, pin_r_mm)
        env = envelope(
            "print.pip_hinge",
            origin_mm=[0, 0, h_mm],
            knuckles=ABA,
            pin_r_mm=pin_r_mm,
            stop_deg=side * stop,
            feature="j",
        )
        assert res.data["min_gap_mm"] == approx(a.min_gap(b, 2.0), abs=1e-3) and res.data["min_gap_mm"] < 0.35
        assert _codes(env) == ["W_PRINT_PIP_FUSE"]
    text = env["warn"][0]["msg"]
    least = float(text.split("stop_deg ")[1].split()[1])
    assert text.count(f"{res.data['min_gap_mm']:.3g} mm") == 1 and (least > 0) is (side > 0)
    for stop, wide in ((least, True), (least - side * 0.3, False)):
        res, a, b = _hinge_parts(h_mm, stop, h_mm, pin_r_mm)
        assert (res.data["min_gap_mm"] >= 0.349) is wide and res.data["min_gap_mm"] == approx(a.min_gap(b, 2), abs=1e-3)


@pytest.mark.parametrize(
    ("layer", "fits", "stop", "keeps"),
    [
        (0.28, {}, 15, None),  # 0.363 mm: less than the 0.40 mm that this printer gets round the pin
        (0.2, {"fit_radial_mm": 0.5, "fit_face_mm": 0.5}, 15, None),  # 0.395 mm
        (0.28, {}, 10, 0.35),
        (0.2, {"fit_radial_mm": 0.5, "fit_face_mm": 0.5}, 10, 0.35),
        (0.2, {"fit_radial_mm": 0.3, "fit_face_mm": 0.3}, 10, 0.3),
    ],
)
def test_a_small_stop_is_compared_with_the_gap_that_the_printer_keeps_open(
    layer: float, fits: dict[str, float], stop: float, keeps: float | None
) -> None:
    """The printer fuses what is closer than its fit.pip_radial_mm, the limit of check.fdm. A gap round the pin that is
    wider than that, for thick layers or because the caller wants it, is no reason to warn about the stop face. A
    tighter one that the caller wants is good enough for the stop face too."""
    with profile("printer", "layers", _printer(layer)) as printer:
        params = {"origin_mm": [0, 0, 4.6], "knuckles": ABA, "printer": printer, "feature": "j", **fits}
        env = envelope("print.pip_hinge", **params, stop_deg=stop)
        if keeps is None:
            assert _codes(env) == [] and 0.35 < env["data"]["min_gap_mm"] < 0.4
            return
        assert _codes(env) == ["W_PRINT_PIP_FUSE"] and f"keeps {keeps:g} mm" in env["warn"][0]["msg"]
        least = float(env["warn"][0]["msg"].split("stop_deg >= ")[1].split()[0])
        better = envelope("print.pip_hinge", **params, stop_deg=least)
        assert _codes(better) == [] and better["data"]["min_gap_mm"] == approx(keeps, abs=0.003)


@pytest.mark.parametrize(("layer", "stop", "warns"), [(0.28, 3.4, False), (0.28, 3.0, True)])
def test_a_small_swing_is_compared_with_the_gap_that_the_printer_keeps_open(
    layer: float, stop: float, warns: bool
) -> None:
    """With 0.28 mm layers the swivel has 0.40 mm round its pin. Its bodies stand 0.37 mm apart for 3.4 deg, which
    0.35 mm printers keep open, and 0.33 mm for 3 deg."""
    with profile("printer", "layers", _printer(layer)) as printer:
        env = envelope("print.pip_swivel", at_mm=[0, 0, 0], stop_deg=stop, printer=printer, feature="j")
    assert _codes(env) == (["W_PRINT_PIP_FUSE"] if warns else [])
    assert (env["data"]["min_gap_mm"] < 0.349) is warns and env["data"]["min_gap_mm"] < 0.4


def test_a_wider_face_gap_makes_a_small_stop_possible() -> None:
    """With 1.2 mm between the knuckles' sides the stop face stands farther out: 8 deg keep 0.35 mm, with the 0.45 mm of
    the profile they leave 0.23 mm. No warning then, and the bodies agree."""
    wide, a, b = _hinge_parts(6, 8, 6, pin_r_mm=2.6, fit_face_mm=1.2)
    assert wide.data["min_gap_mm"] == approx(0.35) and a.min_gap(b, 2) == approx(0.35, abs=1e-6)
    env = envelope(
        "print.pip_hinge", origin_mm=[0, 0, 6], knuckles=ABA, pin_r_mm=2.6, fit_face_mm=1.2, stop_deg=8, feature="j"
    )
    assert _codes(env) == []
    plain = call("print.pip_hinge", origin_mm=[0, 0, 4], knuckles=ABA)
    assert plain.data["min_gap_mm"] == approx(0.35) and "stop_z_mm" not in plain.data


@pytest.mark.parametrize(
    ("h_mm", "stop", "pin_r_mm"), [(4.0, 30, 2.0), (4.0, 45, 2.0), (6.0, -30, 2.0), (9.0, 20, 3.0), (4.0, 70, 2.0)]
)
def test_the_reply_tells_how_high_part_a_has_to_be(h_mm: float, stop: float, pin_r_mm: float) -> None:
    """Part b lands on part a's body between two heights. A leaf that ends 0.1 mm under the lower one lets part b pass,
    one that ends 0.1 mm over it stops it at the right angle."""
    low, high = _hinge_parts(h_mm, stop, h_mm, pin_r_mm)[0].data["stop_z_mm"]
    assert 0 < low < high
    for leaf, stops in ((low - 0.1, False), (low + 0.1, True)):
        _, a, b = _hinge_parts(h_mm, stop, leaf, pin_r_mm)
        met = _met(a, b, h_mm, math.copysign(abs(stop) + 2, stop))
        assert (met is not None) is stops, (leaf, met)
        if stops:
            assert met == approx(stop, abs=0.05)


def _joined(res: Any, a: Any, b: Any) -> Any:
    """The assembly of the two parts with the joint of the reply."""
    from cad_for_ai.kernel.mesh import MeshModel

    parts = {"a": MeshModel.from_manifold(a, feature="a"), "b": MeshModel.from_manifold(b, feature="b")}
    return call("asm.create", parts=parts, joints=[res.data["joint"]]).models["out"]


@pytest.mark.parametrize(
    ("h_mm", "stop", "pin_r_mm"), [(4.0, 30, 2.0), (4.0, 45, 2.0), (10.0, -60, 2.0), (4.0, 60, 2.0), (12.0, 30, 3.0)]
)
def test_a_thin_leaf_fails_its_requirement_with_the_height_it_needs(
    ws: Any, h_mm: float, stop: float, pin_r_mm: float
) -> None:
    """Leaves that end 0.4 mm too low: part b passes over part a. check.intent says that nothing stops the hinge and how
    high part a has to be, seen from the axis: its top less than 1.56 mm below it for an axis at 4 mm and 30 deg, more
    than 1.30 mm above it for 60 deg."""
    low = _hinge_parts(h_mm, stop, h_mm, pin_r_mm)[0].data["stop_z_mm"][0]
    res, a, b = _hinge_parts(h_mm, stop, low - 0.4, pin_r_mm)
    env = envelope("check.intent", model=res.models["out"], asm=_joined(res, a, b), kinds=["stop"])
    bound = f"< {h_mm - low:.4f} mm below" if low < h_mm else f"> {low - h_mm:.4f} mm above"
    (whole,) = env["data"]["reasons"].values()
    said, _, number = whole.partition(" must be ")
    assert said == f"no stop up to {stop + math.copysign(1, stop):g} deg: part a's top"
    assert number.split()[:6:2] == [bound[0], "mm", "the"] and number.split()[3] == bound.split()[3]
    assert number.endswith(" the axis, on the side b folds to")
    assert float(number.split()[1]) == approx(float(bound.split()[1]), abs=0.01)
    assert env["verdict"] == "fail" and f"({whole})" in env["summary"].replace("j_stop: ", "")


@pytest.mark.parametrize("feature", ["pip_hinge1", "front_left_cabinet_door"])
def test_the_summary_of_all_requirements_holds_the_whole_height(ws: Any, feature: str) -> None:
    """The name that the operation gives, and a long one: after the counts of all four requirements there is room for
    the reason. The requirement that could not be judged has one as well."""
    import cad_for_ai as cad

    res, a, b = _hinge_parts(4, 45, 2, feature=feature)
    ref = cad.save(res.models["out"], "hinge")
    asm = cad.save(_joined(res, a, b), "moving")
    env = envelope("check.intent", model=ref, asm=asm)
    assert env["summary"].startswith("FAIL 4 intents: 2 pass, 1 fail, 1 unchecked ") and len(env["summary"]) <= 160
    said = "no stop up to 46 deg: part a's top must be < 0.14 mm below the axis, on the side b folds to"
    assert env["data"]["reasons"][f"{feature}_stop"] == said
    assert (f"{said})" if feature == "pip_hinge1" else said.rpartition(" b ")[0] + " ...") in env["summary"]
    assert set(env["data"]["reasons"]) == {f"{feature}_stop", f"{feature}_solid_zone"}
    assert "toolpath" in env["data"]["reasons"][f"{feature}_solid_zone"]


@pytest.mark.parametrize("stop", [30, -30])
def test_a_part_a_on_the_wrong_side_is_told_where_it_belongs(ws: Any, stop: float) -> None:
    """The bodies are swapped, as after a wrong sign of stop_deg. Part a is as high as the axis, so its height is no
    fault: the reason says as well on which side it has to be that high."""
    res = _hinge_parts(4, stop, 4)[0]
    m = _solids(res)
    right, left = (_leaf(side) for side in (1, -1))
    a, b = (right, left) if stop > 0 else (left, right)  # part a belongs on -x for a positive stop
    asm = _joined(res, (a - m["cut_a"]) + m["add_a"], (b - m["cut_b"]) + m["add_b"])
    env = envelope("check.intent", model=res.models["out"], asm=asm, kinds=["stop"])
    assert env["verdict"] == "fail" and "on the side b folds to" in env["summary"]


@pytest.mark.parametrize(("h_mm", "stop"), [(4.0, 30), (4.37, 32), (5.13, -41)])
def test_the_height_that_a_requirement_names_is_right_and_stays_so(ws: Any, h_mm: float, stop: float) -> None:
    """A leaf 0.06 mm higher than the text and the summary say stops part b, one that is 0.02 mm lower does not. The
    height counts from the axis, so the text is still right when the hinge has been moved up by 10 mm."""
    res, _, _ = _hinge_parts(h_mm, stop, h_mm)
    moved = call("model.transform", model=res.models["out"], translate_mm=[0, 0, 10]).models["out"]
    (why, other) = [i.why for out in (res.models["out"], moved) for i in out.intents if i.kind == "stop"]
    top = h_mm - float(why.split(" < ")[1].split(" mm below the axis")[0])
    assert why == other and f"part a tops z {top:.2f} mm" in res.summary
    for leaf, stops in ((top + 0.06, True), (top - 0.02, False)):
        _, a, b = _hinge_parts(h_mm, stop, leaf)
        assert (_met(a, b, h_mm, math.copysign(abs(stop) + 2, stop)) is not None) is stops


def test_a_swivel_between_narrow_bodies_says_why_it_does_not_stop(ws: Any) -> None:
    """Part b is an arm that lies in front of the ring only, so it never meets part a. Both stop requirements fail, each
    has its reason in the reply, and the summary of all five requirements holds one of them whole."""
    import manifold3d as m3d

    import cad_for_ai as cad

    res = call("print.pip_swivel", at_mm=[0, 0, 0])
    m = _solids(res)
    block = m3d.Manifold.cylinder(14, 20, 20, 96)
    arm = m3d.Manifold.cube((30, 6, 2)).translate((8, -3, 0))
    a, b = (block - m["cut_a"]) + m["add_a"], (arm - m["cut_b"]) + m["add_b"]
    ref, asm = cad.save(res.models["out"], "swivel"), cad.save(_joined(res, a, b), "moving")
    env = envelope("check.intent", model=ref, asm=asm)
    said = "both bodies must stand beside the ring (r 5.95 mm) to meet"
    assert env["verdict"] == "fail" and env["data"]["failed"] == 2
    assert env["summary"].endswith(f"{said})") and len(env["summary"]) <= 160
    reasons = env["data"]["reasons"]
    assert reasons.pop("pip_swivel1_solid_zone").startswith("a solid_zone needs the printed toolpath")
    assert reasons == {
        "pip_swivel1_stop": f"no stop up to 31 deg: {said}",
        "pip_swivel1_stop_minus": f"no stop up to -31 deg: {said}",
    }


@pytest.mark.parametrize("side", [1, -1])
def test_a_stop_holds_on_one_side_only(side: int) -> None:
    """With 3 mm leaves the hinge stops at 30 deg and folds the other way until the leaves lie on each other at about
    -180 deg. The range, the joint and the summary say so, and at -90 deg the parts are free."""
    res, a, b = _hinge_parts(4, side * 30, 3)
    assert _met(a, b, 4, side * 40) == approx(side * 30, abs=0.05)
    assert _met(a, b, 4, -side * 175) is None and a.min_gap(_turned(b, -side * 90, 4), 2) > 0.3
    limits = [-180, 30] if side > 0 else [-30, 180]
    assert [res.data["range_min_deg"], res.data["range_max_deg"]] == limits == res.data["joint"]["range_deg"]
    assert f"stop {side * 30} deg if part a tops z 2.44 mm, free the other way" in res.summary
    (need,) = [i for i in res.models["out"].intents if i.kind == "clearance"]
    assert list(need.params["range_deg"]) == limits


# --- the swivel's bodies at rest and its ring over the slot -----------------------------------------------------------


def _swivel_parts(**params: Any) -> tuple[Any, Any, Any]:
    """(result, part a, part b) of a swivel between two round blocks."""
    import manifold3d as m3d

    res = call("print.pip_swivel", **{"at_mm": [0, 0, 0], "feature": "j", **params})
    m = _solids(res)
    x, y, _ = res.data["joint"]["origin_mm"]
    r, high = 5 * res.data["ring_r_mm"], res.data["ring_h_mm"] + 2
    block = m3d.Manifold.cylinder(high, r, r, 96).translate((x, y, 0))
    return res, (block - m["cut_a"]) + m["add_a"], (block - m["cut_b"]) + m["add_b"]


@pytest.mark.parametrize("params", [{}, {"scale": 1.4, "heading_deg": 35, "at_mm": [10, 5, 0]}])
def test_a_small_swing_reports_the_gap_of_the_bodies(params: dict[str, Any]) -> None:
    """The stop faces of the two bodies meet after stop_deg, so with a small stop they stand close as printed: 0.22 mm
    at 2 deg for scale 1. The warning names the smallest stop that keeps the 0.35 mm of the ring."""
    res, a, b = _swivel_parts(stop_deg=2, **params)
    assert res.data["min_gap_mm"] == approx(a.min_gap(b, 2), abs=1e-3) and res.data["min_gap_mm"] < 0.35
    env = envelope("print.pip_swivel", **{"at_mm": [0, 0, 0], **params}, stop_deg=2, feature="j")
    assert _codes(env) == ["W_PRINT_PIP_FUSE"]
    least = float(env["warn"][0]["msg"].split("stop_deg >= ")[1].split()[0])
    for stop, wide in ((least, True), (least - 0.3, False)):
        res, a, b = _swivel_parts(stop_deg=stop, **params)
        assert (res.data["min_gap_mm"] >= 0.349) is wide and res.data["min_gap_mm"] == approx(a.min_gap(b, 2), abs=1e-3)
    assert call("print.pip_swivel", at_mm=[0, 0, 0]).data["min_gap_mm"] == approx(0.35)


@pytest.mark.parametrize(
    ("fits", "bridge_mm", "stop", "decides"),
    [
        ({}, 0.6, 30, 0.35),  # the pin in its ring
        ({"fit_radial_mm": 0.8, "fit_face_mm": 1.0}, 0.6, 30, 0.6),  # over the tongue
        ({"fit_face_mm": 0.2}, 0.6, 30, 0.35),  # beside the tongue there is more room than that
        ({"fit_radial_mm": 0.9, "fit_face_mm": 0.05}, 1.4, 5, 0.627),  # a corner of the slot beside the tongue
        ({"fit_radial_mm": 0.9, "fit_face_mm": 0.05}, 1.4, 2, 0.331),  # the two bodies, 9.49 x sin(2 deg)
    ],
)
def test_the_smallest_gap_with_given_fits_is_that_of_the_solids(
    fits: dict[str, float], bridge_mm: float, stop: float, decides: float
) -> None:
    """Which gap of the swivel is the smallest changes with the fits. The slot is wider than the face fit, because it
    is swept farther than the tongue turns, and over the tongue there is the bridge fit of the profile."""
    with profile("printer", "roof", {"inherits": "fdm_generic_0.4", "fit": {"pip_bridge_mm": bridge_mm}}) as printer:
        res, a, b = _swivel_parts(stop_deg=stop, scale=1.4, heading_deg=20, printer=printer, **fits)
    real = a.min_gap(b, 3.0)
    assert res.data["min_gap_mm"] == approx(real, abs=1.5e-3) and real == approx(decides, abs=2e-3)


def _free_span(ring: Any, tongue_top_mm: float, layer_mm: float = 0.2) -> float:
    """Twice the distance of the farthest point of the first ring layer over the slot from the material under it, cut
    at the middles of the printed layers."""
    import numpy as np
    import shapely

    def region(cs: Any) -> Any:
        out = shapely.Polygon()
        for ring_points in cs.to_polygons():
            out = out.symmetric_difference(shapely.Polygon(np.asarray(ring_points)).buffer(0))
        return out

    mids = [(k + 0.5) * layer_mm for k in range(200)]
    areas = [region(ring.slice(z)) for z in mids]
    over = next(k for k, z in enumerate(mids) if z > tongue_top_mm and areas[k].area > areas[k - 1].area + 1)
    air = areas[over].difference(areas[over - 1])
    edge = shapely.get_coordinates(shapely.segmentize(air.boundary, 0.01))
    return 2 * float(shapely.distance(areas[over - 1], shapely.points(edge)).max())


@pytest.mark.parametrize(
    ("params", "warns"),
    [
        ({}, False),
        ({"stop_deg": 10}, False),
        ({"scale": 0.8, "heading_deg": 50}, False),
        ({"stop_deg": 60}, True),
        ({"stop_deg": 90}, True),
        ({"scale": 2}, True),
        ({"scale": 3, "stop_deg": 60, "heading_deg": -20}, True),
    ],
)
def test_the_reply_tells_how_far_the_ring_hangs_free(params: dict[str, Any], warns: bool) -> None:
    """Over the tongue's slot the ring's first layers print in the air. The reply gives their free span, 12 mm by
    default and 17.6 mm with a 90 deg stop. The gap over the tongue takes the sag of 1.22 times the 10 mm that the
    printer bridges; beyond that a warning names a stop or a scale that stays within it."""
    env = envelope("print.pip_swivel", at_mm=[0, 0, 0], feature="j", **params)
    res = call("print.pip_swivel", at_mm=[0, 0, 0], feature="j", **params)
    span = env["data"]["ring_span_mm"]
    tongue_top = 0.8 * 2.5 * params.get("scale", 1)
    assert span == approx(_free_span(_solids(res)["add_a"], tongue_top), rel=0.003)  # the ring has 64 sides
    assert (span > 10 * math.sqrt(1.5)) is warns
    assert _codes(env) == (["W_PRINT_PIP_BRIDGE"] if warns else [])
    assert f"spans {span:.3g} mm" in env["summary"]
    if not warns:
        return
    text = env["warn"][0]["msg"]
    assert f"{span:.3g} mm" in text and "10 mm" in text
    ways = [key for key in ("stop_deg", "scale") if f"{key} <= " in text]
    assert ways or (params.get("scale") == 3 and "a smaller stop_deg and a smaller scale" in text)
    for key in ways:
        better = {**params, key: float(text.split(f"{key} <= ")[1].split()[0])}
        assert _codes(envelope("print.pip_swivel", at_mm=[0, 0, 0], feature="j", **better)) == []


def test_a_printer_that_bridges_farther_does_not_warn() -> None:
    with profile("printer", "bridges", {"inherits": "fdm_generic_0.4", "bridge_max_mm": 25}) as printer:
        assert "warn" not in envelope("print.pip_swivel", at_mm=[0, 0, 0], scale=2, printer=printer)
