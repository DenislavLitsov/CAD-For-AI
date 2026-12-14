"""ISO limits in millimetres and deviation pairs in micrometres."""

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, table


@pytest.mark.parametrize(
    ("d", "limits"),
    [
        (25, (25, 25.021, 24.980, 24.993, 0.007, 0.041)),
        (20, (20, 20.021, 19.980, 19.993, 0.007, 0.041)),
        (10, (10, 10.015, 9.986, 9.995, 0.005, 0.029)),
    ],
)
def test_limits(d: float, limits: tuple) -> None:
    data = call("fit.iso286", nominal_mm=d).data
    for key, value in zip(
        ("hole_min_mm", "hole_max_mm", "shaft_min_mm", "shaft_max_mm", "clearance_min_mm", "clearance_max_mm"), limits
    ):
        assert data[key] == pytest.approx(value, abs=1e-10)
    assert data["kind"] == "clearance"
    if d == 25:
        assert data["hole_dev_um"] == [0, 21]
        assert data["shaft_dev_um"] == [-20, -7]


@pytest.mark.parametrize(
    ("d", "hole", "dev"),
    [
        (20, "K7", [-15, 6]),
        (20, "K8", [-23, 10]),
        (20, "M8", [-29, 4]),
        (60, "M6", [-24, -5]),
        (300, "M6", [-41, -9]),
        (20, "N8", [-36, -3]),
        (20, "N9", [-52, 0]),
        (20, "P7", [-35, -14]),
        (20, "P8", [-55, -22]),
        (40, "U6", [-71, -55]),
        (500, "ZC7", [-2640, -2577]),
        (3, "P6", [-12, -6]),
        (3, "K8", [-14, 0]),
        (12, "J7", [-8, 10]),
        (25, "JS7", [-10.5, 10.5]),
        (25, "K3", [-4.5, -0.5]),
    ],
)
def test_delta(d: int, hole: str, dev: list) -> None:
    data = call("fit.iso286", nominal_mm=d, hole=hole, shaft="h6").data
    assert data["hole_dev_um"] == dev
    if d == 20 and hole == "K7":
        assert data["kind"] == "transition"


def test_interference_and_size_bands() -> None:
    data = call("fit.iso286", nominal_mm=50, shaft="p6").data
    assert data["kind"] == "interference"
    assert data["clearance_min_mm"] == -0.042 and data["clearance_max_mm"] == -0.001
    assert call("fit.iso286", nominal_mm=50.001, shaft="p6").data["shaft_dev_um"] == [32, 51]
    assert call("fit.iso286", nominal_mm=18.0001, shaft="ef7").data["shaft_dev_um"] == [-49, -28]
    assert call("fit.iso286", nominal_mm=40.1, shaft="u6").data["shaft_dev_um"] == [70, 86]
    assert call("fit.iso286", nominal_mm=16, shaft="j7").data["shaft_dev_um"] == [-6, 12]
    assert call("fit.iso286", nominal_mm=0.5, shaft="k6").data["shaft_dev_um"] == [0, 6]
    assert call("fit.iso286", nominal_mm=20, shaft="k8").data["shaft_dev_um"] == [0, 33]
    assert call("fit.iso286", nominal_mm=500, hole="H18").data["hole_dev_um"] == [0, 9700]


@pytest.mark.parametrize(
    ("d", "hole", "shaft"),
    [
        (0, "H7", "g6"),
        (500.001, "H7", "g6"),
        (5, "g6", "H7"),
        (5, "H7", "G6"),
        (6, "H19", "g6"),
        (20, "H7", "t6"),
        (2, "H7", "v7"),
        (1, "A7", "h6"),
        (5, "J5", "g6"),
        (6, "H7", "j8"),
        (8, "K9", "k6"),
        (15, "Js7", "h6"),
        (1, "N10", "g6"),
        (15, "Q6", "h6"),
    ],
)
def test_invalid(d: float, hole: str, shaft: str) -> None:
    with pytest.raises(CadError) as err:
        call("fit.iso286", nominal_mm=d, hole=hole, shaft=shaft)
    assert err.value.code == "E_PARAM_RANGE"


def test_bad_override() -> None:
    with table("iso286", {"30": {"it7_um": "21"}}), pytest.raises(CadError) as err:
        call("fit.iso286", nominal_mm=25)
    assert err.value.code == "E_SCHEMA_INVALID"
