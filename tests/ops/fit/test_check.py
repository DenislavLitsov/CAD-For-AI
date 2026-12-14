"""Diametral fit inspections on exact and faceted cylinders."""

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope

HOLE = "fixture:tube:id_mm=10::tube.inner"
SHAFT = "fixture:cylinder:r_mm=4.996::cylinder.wall"


def test_conforming() -> None:
    result = call("fit.check", hole=HOLE, shaft=SHAFT, nominal_mm=10)
    assert result.verdict == "pass"
    assert result.data["hole_ok"] and result.data["shaft_ok"]
    assert result.data["clearance_mm"] == pytest.approx(0.008)
    failed = call("fit.check", hole=HOLE, shaft="fixture:cylinder::cylinder.wall", nominal_mm=10)
    assert failed.verdict == "fail"
    assert failed.data["hole_ok"] and not failed.data["shaft_ok"]


@pytest.mark.brep
def test_exact() -> None:
    pytest.importorskip("build123d")
    exact = call(
        "fit.check",
        hole="fixture:tube:id_mm=10,kernel=brep::tube.inner",
        shaft="fixture:cylinder:r_mm=4.996,kernel=brep::cylinder.wall",
        nominal_mm=10,
    )
    assert exact.verdict == "pass" and exact.method == "exact_brep"


def test_inference() -> None:
    data = envelope("fit.check", hole=HOLE, shaft=SHAFT)
    assert data["data"]["nominal_mm"] == 10
    assert "W_ESTIMATE" in str(data)


@pytest.mark.parametrize(
    ("hole", "shaft", "fit", "param"),
    [
        (SHAFT, HOLE, "H7/g6", "hole"),
        (HOLE, "fixture:cube::cube.top", "H7/g6", "shaft"),
        (HOLE, SHAFT, "bad", "fit"),
        (HOLE, SHAFT, "H7/G6", "fit"),
    ],
)
def test_error(hole: str, shaft: str, fit: str, param: str) -> None:
    with pytest.raises(CadError) as err:
        call("fit.check", hole=hole, shaft=shaft, fit=fit)
    assert err.value.param == param
