"""Independently compare impression volume and release motion."""

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope

BLOCK = "fixture:box:x_mm=20,y_mm=20,z_mm=10"
BALL = "fixture:sphere:r_mm=10"


@pytest.mark.parametrize("pull,area,height", [("+z", 400, 5), ("-z", 400, -5), ("-x", 200, 0), ("+y", 200, 0)])
def test_two_halves(pull, area, height):
    r = call("mold.split", model=BLOCK, pull=pull, margin_mm=4, release_samples=8)
    d = r.data
    assert d["area_mm2"] == pytest.approx(area)
    assert d["parting_mm"] == pytest.approx(height)
    assert d["peak_overlap_mm3"] == pytest.approx(0, abs=1e-8) and d["pieces"] == 2
    assert len(d["opening"]["rows"]) == 8
    core, cavity = [r.models[k] for k in ("core", "cavity")]
    assert core.volume_mm3() + cavity.volume_mm3() == pytest.approx(28 * 28 * 18 - 4000)
    assert d["impression_mm3"] == pytest.approx(4000)
    assert (core.manifold ^ cavity.manifold).volume() == pytest.approx(0, abs=1e-7)
    for m in r.models.values():
        assert envelope("check.solid", model=m)["verdict"] == "pass"


def test_locked():
    ball = envelope("mold.split", model=BALL)
    assert ball["verdict"] == "pass" and ball["data"]["parting_mm"] == pytest.approx(10)
    r = envelope("mold.split", model=BALL, parting_mm=5, release_samples=16)
    assert r["ok"] and r["verdict"] == "fail" and r["data"]["peak_overlap_mm3"] > 100
    assert set(r["models"]) == {"core", "cavity"}


def test_diagonal_and_taper():
    r = call("mold.split", model=BLOCK, pull=[2, 2, 2])
    assert np.linalg.norm(r.data["pull"]) == pytest.approx(1)
    assert r.data["parting_mm"] == pytest.approx(5 / math.sqrt(3), abs=1e-6)
    assert r.data["peak_overlap_mm3"] > 0
    assert r.data["impression_mm3"] == pytest.approx(4000)
    cone = call("mold.split", model="fixture:cone")
    assert cone.data["parting_mm"] == pytest.approx(0, abs=1e-7)


@pytest.mark.parametrize("bad", [{"release_samples": 0}, {"parting_mm": 50}, {"margin_mm": -1}, {"pull": [0, 0, 0]}])
def test_bad_tool(bad):
    with pytest.raises(CadError) as err:
        call("mold.split", model=BLOCK, **bad)
    assert err.value.code != "E_INTERNAL"
