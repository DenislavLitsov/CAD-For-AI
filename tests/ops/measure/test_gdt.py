"""Evaluate the same frame vocabulary used on the drawing."""

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope


def test_flatness():
    frame = {"type": "flatness", "target": "box.top", "tol_mm": 0.01}
    face = envelope("measure.gdt", model="fixture:box", frame=frame)
    assert face["verdict"] == "pass" and face["data"]["value_mm"] == 0 and face["data"]["ok"]
    whole = envelope("measure.gdt", model="fixture:torus:major_mm=20,minor_mm=0.025", frame={**frame, "target": "all"})
    assert whole["ok"] and not whole["data"]["ok"] and whole["verdict"] == "fail"
    assert whole["data"]["value_mm"] == pytest.approx(0.05, rel=1e-3)
    assert whole["data"]["margin_mm"] == pytest.approx(-0.04)


def test_datum_band():
    base = {"kind": "parallelism", "value_mm": "10 um", "datums": ["box.bottom"]}
    good = call("measure.gdt", model="fixture:box", frame={**base, "ref": "box.top"})
    bad = call("measure.gdt", model="fixture:box", frame={**base, "ref": "box.side[+x]"})
    assert good.data["ok"] and good.data["tol_mm"] == pytest.approx(0.01)
    assert not bad.data["ok"] and bad.data["value_mm"] == pytest.approx(30)


@pytest.mark.brep
def test_cylinder_position():
    base = {"type": "position", "target": "hole.wall[0]", "nominal_mm": [15, 0, 0], "tol_mm": 0.1}
    good = call("measure.gdt", model="fixture:bracket", frame={**base, "datum": "plate.end"})
    assert good.data["ok"] and good.data["value_mm"] == pytest.approx(0, abs=1e-8)
    bad = call("measure.gdt", model="fixture:bracket", frame={**base, "nominal_mm": [15.03, 0.04, 0], "tol_mm": 0.08})
    assert not bad.data["ok"] and bad.data["value_mm"] == pytest.approx(2 * 0.05)
    tilted = call("measure.gdt", model="fixture:bracket", frame={**base, "axis": [0.01, 0, 1]})
    assert tilted.data["value_mm"] == pytest.approx(2 * 8 * 0.01 / 1.0001**0.5)


@pytest.mark.parametrize(
    "change",
    [
        {"type": "parallelism"},
        {"type": "position"},
        {"target": "edges()"},
        {"datum": "box.bottom"},
        {"tol_mm": -1},
        {"value_mm": 2},
        {"type": "unsupported"},
        {"modifier": "MMC"},
        {"type": "parallelism", "datum": "box.top"},
    ],
)
def test_bad_controls(change):
    with pytest.raises(CadError) as err:
        call(
            "measure.gdt", model="fixture:box", frame={"type": "flatness", "target": "box.top", "tol_mm": 0.1, **change}
        )
    assert err.value.code != "E_INTERNAL"
