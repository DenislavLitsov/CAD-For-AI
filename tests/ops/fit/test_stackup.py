"""Independent arithmetic checks of toleranced dimensions, including measurements on saved models."""

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call


def chain(*tolerances: float) -> list:
    return [{"nominal_mm": 10 * i, "plus_mm": t, "minus_mm": t} for i, t in enumerate(tolerances, 1)]


@pytest.mark.parametrize(
    ("values", "worst", "rss"), [((0.1, 0.1, 0.1), 0.3, 0.17320508), ((0.1, 0.2, 0.1), 0.4, 0.24494897)]
)
def test_worst_and_rss(values: tuple, worst: float, rss: float) -> None:
    for method, half in (("worst", worst), ("rss", rss)):
        data = call("fit.stackup", chain=chain(*values), method=method).data
        assert data["nominal_mm"] == 60
        assert data["min_mm"] == pytest.approx(60 - half, abs=1e-7)
        assert data["max_mm"] == pytest.approx(60 + half, abs=1e-7)
        assert data["range_mm"] == pytest.approx(2 * half)
        assert sum(row[1] for row in data["contributions"]["rows"]) == pytest.approx(100)


def test_asymmetric_and_signed() -> None:
    links = [
        {"name": "hole", "nominal_mm": "1 in", "plus_mm": "200 um"},
        {"name": "plug", "nominal_mm": 25, "minus_mm": 0.1, "dir": -1},
    ]
    data = call("fit.stackup", chain=links, method="worst").data
    assert data["nominal_mm"] == pytest.approx(0.4)
    assert data["min_mm"] == pytest.approx(0.4)
    assert data["max_mm"] == pytest.approx(0.7)
    assert data["contributions"]["rows"][0][1] == pytest.approx(200 / 3)
    rss = call("fit.stackup", chain=links).data
    assert rss["min_mm"] == pytest.approx(0.55 - math.hypot(0.1, 0.05))
    assert rss["contributions"]["rows"] == [["hole", pytest.approx(80)], ["plug", pytest.approx(20)]]


def test_simulation() -> None:
    links = chain(0.1, 0.2, 0.1)
    data = call("fit.stackup", chain=links, method="mc", seed=0).data
    assert data["std_mm"] == pytest.approx(math.sqrt(0.06) / 3, rel=0.01)
    assert data["p00135_mm"] == data["min_mm"] < 60 < data["p99865_mm"] == data["max_mm"]
    assert call("fit.stackup", chain=links, method="mc", seed=0).data == data
    assert call("fit.stackup", chain=links, method="mc", seed=1).data != data
    uniform = call("fit.stackup", chain=[{**chain(0.1)[0], "dist": "uniform"}], method="mc").data
    assert uniform["std_mm"] == pytest.approx(0.1 / math.sqrt(3), rel=0.01)
    assert 9.9 <= uniform["min_mm"] < uniform["max_mm"] <= 10.1


def test_intents() -> None:
    model = "fixture:cylinder"
    for name, targets, tol in (("dia", ["cylinder.wall"], 0.1), ("span", ["point(0,0,0)", "point(0,0,20)"], 0.2)):
        model = call(
            "model.intent",
            model=model,
            kind="dimension",
            id=name,
            targets=targets,
            params={"nominal_mm": 99, "plus_mm": tol, "minus_mm": tol},
        ).models["out"]
    data = call("fit.stackup", model=model, intents=["dia", "span"]).data
    assert data["nominal_mm"] == pytest.approx(30)
    assert data["max_mm"] == pytest.approx(30.22361)
    with pytest.raises(CadError) as err:
        call("fit.stackup", model=model, intents=["missing"])
    assert err.value.code == "E_REF_NOT_FOUND" and tuple(err.value.allowed) == ("dia", "span")


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"chain": [{}]},
        {"intents": ["dia"]},
        {"chain": chain(0.1), "intents": ["dia"]},
        {"chain": [{"nominal_mm": 1, "dir": 0}]},
        {"chain": [{"nominal_mm": 1, "tol_mm": 2}]},
        {"chain": [{"nominal_mm": 1, "plus_mm": -1}]},
        {"chain": chain(0.1), "sigma": 0},
        {"chain": chain(0.1), "samples": 2_000_001},
        {"chain": chain(0.1), "seed": -1},
        {"chain": [{"nominal_mm": True}]},
        {"chain": [{"nominal_mm": 2, "dist": "other"}]},
    ],
)
def test_bad_chain(params: dict) -> None:
    with pytest.raises(CadError) as err:
        call("fit.stackup", **params)
    assert err.value.code.startswith("E_PARAM")
