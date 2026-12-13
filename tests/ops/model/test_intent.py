"""Acceptance tests of model.intent (sections 4.10.1 and 8.15) on core fixtures."""

from __future__ import annotations

from typing import Any

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope, stub_op

_TARGETS = ["faces(of=box_a)", "faces(of=box_b)"]


def _model(ws: Any, ref: Any) -> Any:
    return ws.load(ref) if isinstance(ref, str) else ref


def test_clearance_intent_on_two_boxes(ws: Any) -> None:
    """A clearance intent between the two boxes of fixture:two_boxes gets id clearance_1, keeps its targets,
    params, why and near_policy, and is stored with the saved version."""
    res = call(
        "model.intent",
        model="fixture:two_boxes",
        kind="clearance",
        targets=_TARGETS,
        params={"min_gap_mm": 0.3},
        why="the boxes must not fuse",
        near_policy="fail",
    )
    assert res.data == {"intent_id": "clearance_1", "intents": 1}
    model = _model(ws, res.models["out"])
    (intent,) = model.intents
    assert intent.kind == "clearance" and intent.targets == tuple(_TARGETS)
    assert dict(intent.params) == {"min_gap_mm": 0.3}
    assert intent.why == "the boxes must not fuse" and intent.near_policy == "fail" and intent.source == "agent"


def test_unit_strings_and_default_ids(ws: Any) -> None:
    """Unit strings convert to the kind's units (350 um = 0.35 mm, 2 kN = 2000 N per component); default ids count
    per kind: clearance_1, clearance_2, load_1."""
    first = call(
        "model.intent", model="fixture:two_boxes", kind="clearance", targets=_TARGETS, params={"min_gap_mm": "350 um"}
    )
    second = call(
        "model.intent", model=first.models["out"], kind="clearance", targets=_TARGETS, params={"min_gap_mm": 0.2}
    )
    third = call(
        "model.intent",
        model=second.models["out"],
        kind="load",
        targets=["box_b.side[+x]"],
        params={"force_n": [0, 0, "-2 kN"]},
    )
    assert [first.data["intent_id"], second.data["intent_id"], third.data["intent_id"]] == [
        "clearance_1",
        "clearance_2",
        "load_1",
    ]
    model = _model(ws, third.models["out"])
    by_id = {i.id: i for i in model.intents}
    assert by_id["clearance_1"].params["min_gap_mm"] == pytest.approx(0.35)
    assert list(by_id["load_1"].params["force_n"]) == [0, 0, pytest.approx(-2000.0)]
    assert third.data["intents"] == 3


def test_errors(ws: Any) -> None:
    """Negative controls: an unknown kind (did_you_mean clearance), a wrong number of targets, an unknown param, a
    target that selects nothing, and an id already on the model."""
    cases = [
        ({"kind": "clearence", "targets": _TARGETS}, "E_PARAM_RANGE"),
        ({"kind": "clearance", "targets": _TARGETS[:1]}, "E_PARAM_RANGE"),
        ({"kind": "clearance", "targets": _TARGETS, "params": {"gap_mm": 1}}, "E_PARAM_RANGE"),
        ({"kind": "min_wall", "targets": ["faces(type=cyl)"], "params": {"min_mm": 1}}, "E_REF_NOT_FOUND"),
    ]
    for kwargs, code in cases:
        with pytest.raises(CadError) as info:
            call("model.intent", model="fixture:two_boxes", **kwargs)
        assert info.value.code == code, kwargs
        if kwargs["kind"] == "clearence":
            assert "clearance" in info.value.did_you_mean
    gap = {"min_gap_mm": 0.3}
    res = call("model.intent", model="fixture:two_boxes", kind="clearance", targets=_TARGETS, params=gap, id="gap")
    with pytest.raises(CadError) as info:
        call("model.intent", model=res.models["out"], kind="clearance", targets=_TARGETS, params=gap, id="gap")
    assert info.value.code == "E_PARAM_CONFLICT" and info.value.retry == {"id": "gap_2"}


def test_intent_survives_a_later_op(ws: Any) -> None:
    """A later op on the model (model.tag here) carries the intent to its output (kernel.carry); the lineage of the
    output names model.intent, an intent emitter."""
    res = call(
        "model.intent", model="fixture:two_boxes", kind="clearance", targets=_TARGETS, params={"min_gap_mm": 0.3}
    )
    tagged = call("model.tag", model=res.models["out"], name="left", select="faces(of=box_a)")
    model = _model(ws, tagged.models["out"])
    assert [i.id for i in model.intents] == ["clearance_1"]
    assert "model.intent" in model.provenance.lineage


def test_required_params(ws: Any) -> None:
    """A kind's required params are E_PARAM_MISSING at creation (an intent without them could never be checked and
    is carried for good): min_wall needs min_mm, load needs force_n or pressure_mpa. A dimension without nominal_mm
    stores the value measured now (section 4.10.1): the gap between box_a.side[-x] (x = -10.25) and box_b.side[+x]
    (x = 10.25) of two_boxes is 20.5 mm, so check.intent later compares 20.5 within [20.5, 20.5] and passes. Unit
    strings in params are echoed in data.converted (0.04 in = 1.016 mm)."""
    for kind, targets, missing in (
        ("min_wall", ["faces(of=box_a)"], "min_mm"),
        ("load", ["box_b.side[+x]"], "force_n or pressure_mpa"),
    ):
        with pytest.raises(CadError) as info:
            call("model.intent", model="fixture:two_boxes", kind=kind, targets=targets)
        assert info.value.code == "E_PARAM_MISSING" and info.value.param == "params", kind
        assert missing in info.value.msg and missing.split(" ")[0] in (info.value.allowed or ()), kind
    span = ["box_a.side[-x]", "box_b.side[+x]"]
    with stub_op("measure.distance", returns={"distance_mm": 20.5}) as dist:
        env = envelope("model.intent", model="fixture:two_boxes", kind="dimension", targets=span)
        assert dist[0]["a"] == "fixture:two_boxes::box_a.side[-x]" and env["data"]["nominal_mm"] == 20.5
        ref = env["models"]["out"]
        (intent,) = ws.load(ref).intents
        assert intent.params["nominal_mm"] == 20.5
        check = call("check.intent", model=ref)
    assert check.verdict == "pass" and check.data["passed"] == 1
    wall = call(
        "model.intent",
        model="fixture:two_boxes",
        kind="min_wall",
        targets=["faces(of=box_a)"],
        params={"min_mm": "0.04 in"},
    )
    assert wall.data["converted"] == ["params.min_mm: 0.04 in -> 1.016"]
