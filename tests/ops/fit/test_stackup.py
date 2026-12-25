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


@pytest.mark.brep
def test_a_chain_of_requirements_stored_with_the_name_of_their_part(ws) -> None:
    """The targets are measured on the part that has them, not on the version that was called so when they were stored."""
    from cad_for_ai.kernel.model import Intent
    from cad_for_ai.testing import fixture_model

    old, _ = fixture_model("box", x_mm=40, y_mm=24, z_mm=10, kernel="brep")
    ws.save(old, "bar", op="test", result=None)
    ends = ("bar@v1::box.side[-x]", "bar@v1::box.side[+x]")
    longer = fixture_model("box", x_mm=44, y_mm=24, z_mm=10, kernel="brep")[0].evolve(
        intents=(Intent("length", "dimension", ends, {"plus_mm": 0.1, "minus_mm": 0.1}),)
    )
    ws.save(longer, "beam", op="test", result=None, parent=ws.resolve("bar").hash)
    res = call("fit.stackup", model="beam", intents=["length"])
    assert res.data["nominal_mm"] == pytest.approx(44) and "with faces of" not in res.summary


@pytest.mark.brep
def test_a_dimension_to_another_part_is_measured_to_that_part(ws) -> None:
    """Older versions also stored a face of another part as the second target: from the top of the base at z = 10 to the
    top of the lid at z = 14.5. Read as a face of the base it would be 0."""
    from cad_for_ai.kernel.model import Intent
    from cad_for_ai.testing import fixture_model

    for name, z in (("base", 10), ("lid", 4)):
        ws.save(fixture_model("box", x_mm=40, y_mm=24, z_mm=z, kernel="brep")[0], name, op="test", result=None)
    call("model.transform", model="lid", translate_mm=[0, 0, 10.5], save_as="lid")
    span = Intent("span", "dimension", ("box.top", "lid::box.top"), {"plus_mm": 0.2, "minus_mm": 0.2})
    ws.save(ws.load("base").evolve(intents=(span,)), "old", op="test", result=None)
    res = call("fit.stackup", model="old", intents=["span"])
    assert [res.data[key] for key in ("nominal_mm", "min_mm", "max_mm")] == pytest.approx([4.5, 4.3, 4.7])
    assert res.summary == "rss stack 4.5 mm, 4.3 to 4.7 mm; with faces of lid: span"


@pytest.mark.brep
def test_a_dimension_of_another_part_is_measured_on_that_part(ws) -> None:
    """Both targets on the lid, which is 2 mm thick, stored with a base of 10 mm: the chain has the thickness of the lid, and
    the reply says whose it is."""
    from cad_for_ai.kernel.model import Intent
    from cad_for_ai.testing import fixture_model

    for name, z in (("base", 10), ("lid", 2)):
        ws.save(fixture_model("box", x_mm=40, y_mm=24, z_mm=z, kernel="brep")[0], name, op="test", result=None)
    tol = {"plus_mm": 0.1, "minus_mm": 0.1}
    old = ws.load("base").evolve(
        intents=(
            Intent("lid_high", "dimension", ("lid::box.top", "lid::box.bottom"), tol),
            Intent("high", "dimension", ("base::box.top", "base::box.bottom"), tol),
        )
    )
    ws.save(old, "old", op="test", result=None, parent=ws.resolve("base").hash)
    res = call("fit.stackup", model="old", intents=["lid_high", "high"], method="worst")
    assert res.data["nominal_mm"] == pytest.approx(12)
    assert res.summary.endswith("; with faces of lid: lid_high")
    # many of them leave the numbers of the chain in the summary
    many = [Intent(f"lid_high_{k}", "dimension", ("lid::box.top", "lid::box.bottom"), tol) for k in range(16)]
    ws.save(old.evolve(intents=many), "old", op="test", result=None)
    res = call("fit.stackup", model="old", intents=[i.id for i in many], method="worst")
    said = "worst stack 32 mm, 30.4 to 33.6 mm; with faces of lid: lid_high_0, lid_high_1 and 14 more"
    assert res.summary == said
