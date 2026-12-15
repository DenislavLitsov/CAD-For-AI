"""Replay paths against independently known clearances and collision witnesses."""

import math

import pytest

from cad_for_ai.testing import call, envelope


def _at(x=0, y=0, z=0):
    return [[1, 0, 0, x], [0, 1, 0, y], [0, 0, 1, z]]


def _box(*size):
    return envelope("mesh.primitive", shape="box", size_mm=list(size))["models"]["out"]


def _indexer():
    """Carrier coordinates isolate the rack's motion from the rotation of the whole mechanism."""
    locations = {
        "base": _at(z=-15),
        "insert": _at(z=-15),  # Deliberate fixed interference, excluded by automatic pair selection.
        "carrier": _at(z=-10),
        "wheel": _at(z=-5),
        "rack": _at(z=5),
        "shoe": _at(),
        "stop": _at(3, 1.5),
        "guard": _at(z=10),
    }
    made = envelope(
        "asm.create",
        parts=dict.fromkeys(locations, _box(0.25, 0.25, 0.25)),
        placements=locations,
        joints=[
            {"name": "fit", "parent": "base", "child": "insert"},
            {"name": "turn", "parent": "base", "child": "carrier", "kind": "revolute"},
            {"name": "spin", "parent": "carrier", "child": "wheel", "kind": "revolute", "home_deg": 10},
            {"name": "feed", "parent": "carrier", "child": "rack", "kind": "prismatic", "axis": "+x"},
            {"name": "lift", "parent": "rack", "child": "shoe", "kind": "prismatic", "axis": "+y"},
            {"name": "mount", "parent": "carrier", "child": "stop"},
            {"name": "cover", "parent": "rack", "child": "guard"},
        ],
        couplings=[
            {"driver": "turn", "driven": "spin", "ratio": -2, "offset": "10deg"},
            {"driver": "spin", "driven": "feed", "ratio": -0.5, "offset": "5mm"},
        ],
    )
    assert made["ok"] and made["data"] == {"parts": 8, "joints": 7, "dof": 2}
    return made["models"]["out"]


def test_coupled_indexer_path_and_pair_scope():
    # spin = 10 - 2*turn, feed = 5 - spin/2. On this path the shoe follows (s,s) relative
    # to the carrier. Its closest corner to the stop minimizes (2.75-s)^2 + (s-1.75)^2.
    asm = _indexer()
    path = [{}, {"turn": "1.5deg", "lift": "1.5mm"}, {"turn": 4.5, "lift": 4.5}]
    gap = math.sqrt(0.5)
    for frames, pairs, ratio in [
        (path, "auto", 0.625),
        (path[::-1], [["stop", "shoe"], ["shoe", "stop"]], 0.375),
    ]:
        result = call("asm.sweep", asm=asm, path=frames, pairs=pairs, min_gap_mm=0.6, refine=pairs != "auto")
        assert result.verdict == "pass"
        data = result.data
        assert data["min_gap_mm"] == pytest.approx(gap, abs=1e-8)
        assert data["at_path_ratio"] == pytest.approx(ratio, abs=1e-6)
        assert data["at_pose"] == pytest.approx({"turn": 2.25, "lift": 2.25}, abs=1e-6)
        pair = [p.removesuffix("/all") for p in data["pair"]]
        assert pair == (["shoe", "stop"] if pairs == "auto" else ["stop", "shoe"])
        replay = call("asm.interference", asm=asm, pairs=[pair], pose=data["at_pose"])
        assert replay.data["min_gap_mm"] == pytest.approx(gap, abs=1e-8)
        assert replay.data["max_overlap_mm3"] == 0
    all_pairs = call("asm.sweep", asm=asm, path=path, pairs="all")
    assert all_pairs.verdict == "fail"
    assert all_pairs.data["pair"] == ["base/all", "insert/all"]
    assert all_pairs.data["max_overlap_mm3"] == pytest.approx(0.25**3)


@pytest.mark.parametrize("margin, verdict", [(0.0001, "incomplete"), (-0.0001, "fail")])
def test_clearance_close_to_the_required_gap(margin, verdict):
    asm = _indexer()
    # The true gap is inside the stated accuracy band on either side of the limit.
    # Measured violations fail. A small positive margin without a proof cannot pass.
    gap = math.sqrt(0.5)
    result = call(
        "asm.sweep",
        asm=asm,
        path=[{}, {"turn": 4.5, "lift": 4.5}],
        pairs=[["shoe", "stop"]],
        min_gap_mm=gap - margin,
    )
    assert result.verdict == verdict
    assert result.data["min_gap_mm"] == pytest.approx(gap, abs=1e-8)
    assert result.accuracy["abs_mm"] > abs(margin)


def test_refinement_converges_within_the_reported_gap_uncertainty():
    params = {"asm": _indexer(), "path": [{}, {"turn": 4.5, "lift": 4.5}], "pairs": [["shoe", "stop"]]}
    coarse = call("asm.sweep", **params, refine=False)
    refined = call("asm.sweep", **params, refine=True)
    exact = math.sqrt(0.5)
    assert coarse.data["min_gap_mm"] > refined.data["min_gap_mm"]
    assert coarse.accuracy["abs_mm"] > refined.accuracy["abs_mm"]
    assert abs(coarse.data["min_gap_mm"] - exact) <= coarse.accuracy["abs_mm"]
    assert refined.data["min_gap_mm"] == pytest.approx(exact, abs=1e-8)


def _slide(width, stop_x):
    slider = _box(width, 0.25, 0.25)
    return envelope(
        "asm.create",
        parts={"bed": _box(4, 2, 1), "slider": slider, "stop": slider},
        placements={"bed": _at(1, 0, -0.5), "slider": _at(z=0.125), "stop": _at(stop_x, 0, 0.125)},
        joints=[{"name": "move", "parent": "bed", "child": "slider", "kind": "prismatic", "axis": "+x"}],
    )["models"]["out"]


@pytest.mark.parametrize("refine", [True, False])
def test_short_overlap_during_persistent_contact(refine):
    # A probe at 40/128 first touches the stop. At 41/128 the two thin blocks coincide.
    # A trace of the overall minimum gap alone would stay at zero throughout the motion.
    width = 1 / 128
    asm = _slide(width, 41 / 128)
    params = {"asm": asm, "joint": "move", "range_mm": [0, 2], "refine": refine}
    bed = envelope("asm.sweep", **params, pairs=[["slider", "bed"]])
    assert bed["verdict"] == "incomplete" and bed["data"]["max_overlap_mm3"] == 0
    assert "W_LOW_RESOLUTION" in {warning["code"] for warning in bed["warn"]}
    sweep = call("asm.sweep", **params)
    assert sweep.verdict == "fail"
    assert sweep.data["pair"] == ["slider/all", "stop/all"]
    assert sweep.data["at_pose"] == {"move": 41 / 128}
    volume = width * 0.25**2
    assert sweep.data["max_overlap_mm3"] == pytest.approx(volume)
    actual = call("asm.interference", asm=asm, pose=sweep.data["at_pose"])
    assert actual.data["max_overlap_mm3"] == pytest.approx(volume)


def test_sub_resolution_violation_cannot_be_reported_as_clear():
    # Three samples over 1.6 micrometres miss a 40 nm wide collision window.
    asm = _slide(0.00002, 0.0004)
    pair = [["slider", "stop"]]
    witness = call("asm.interference", asm=asm, pose={"move": 0.0004}, pairs=pair)
    assert witness.data["max_overlap_mm3"] == pytest.approx(0.00002 * 0.25**2)
    result = call("asm.sweep", asm=asm, joint="move", range_mm=[0, 0.0016], pairs=pair, refine=False)
    assert result.data["min_gap_mm"] > 0 and result.data["max_overlap_mm3"] == 0
    assert result.verdict == "incomplete"
    assert result.accuracy["abs_mm"] >= result.data["min_gap_mm"]
