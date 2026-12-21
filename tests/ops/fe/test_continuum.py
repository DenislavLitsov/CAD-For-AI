"""Analytic reference problems and independent checks of exported tetrahedral fields."""

from __future__ import annotations

import importlib.util
import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import acceptance
from cad_for_ai.ops.fe import continuum as _continuum  # noqa: F401
from cad_for_ai.testing import call


def _run(name, **changes):
    op = "fe." + name
    return call(op, **{**acceptance(op)[0].params, **changes})


def test_tet_static(ws):
    answers = []
    for h in (5, 10 / 3, 2.5):
        solution = _run("tet_static", size_mm=h)
        d = solution.data
        assert d["max_disp_mm"] == pytest.approx(2, rel=0.02)
        assert d["strain_energy_nmm"] == pytest.approx(10, rel=0.025)
        assert d["applied_force_n"] == pytest.approx([0, 0, -10], abs=1e-8)
        assert d["reaction_force_n"] == pytest.approx([0, 0, 10], abs=1e-6)
        assert d["balance_error_ratio"] < 1e-7
        assert d["mesh_volume_mm3"] == pytest.approx(10000)
        assert d["safety_factor"] * d["max_von_mises_mpa"] == pytest.approx(45)
        answers.append(d)
    assert answers[0]["elements"] < answers[1]["elements"] < answers[2]["elements"]
    assert abs(answers[-1]["max_disp_mm"] - 2) < abs(answers[0]["max_disp_mm"] - 2)
    with np.load(ws.root / solution.files["field"], allow_pickle=False) as file:
        assert file["cells"].shape == (d["elements"], 10)
        assert file["stress_mpa"].shape == (d["elements"], 4, 6)
        assert file["von_mises_mpa"].max() == pytest.approx(d["max_von_mises_mpa"])
        assert np.all(file["displacement_mm"][file["fixed"]] == 0)
        assert np.linalg.norm(file["displacement_mm"], axis=1).max() == pytest.approx(d["max_disp_mm"])


@pytest.mark.brep
def test_pressure_is_inward_and_matches_total_force():
    args = {"model": "fixture:box:kernel=brep,x_mm=100,y_mm=10,z_mm=10", "size_mm": 4}
    p = _run("tet_static", **args, loads=[{"at": "box.side[+x]", "pressure_mpa": 1}])
    f = _run("tet_static", **args, loads=[{"at": "box.side[+x]", "force_n": [-100, 0, 0]}])
    assert p.data["applied_force_n"] == pytest.approx([-100, 0, 0], abs=1e-7)
    assert p.data["max_disp_mm"] == pytest.approx(f.data["max_disp_mm"], rel=1e-6)
    assert p.data["max_disp_mm"] == pytest.approx(100 * 100 / (2000 * 100), rel=0.03)


def test_modal(ws):
    result = _run("modal", n=3)
    d = result.data
    assert len(d["freqs_hz"]) == 3 and np.all(np.diff(d["freqs_hz"]) >= 0)
    assert d["freqs_hz"][0] == pytest.approx(417.8, rel=0.03)
    assert d["freqs_hz"][1] == pytest.approx(2 * 417.8, rel=0.03)
    assert d["mass_g"] == pytest.approx(39.25)
    assert d["residual_ratio"] < 1e-6
    with np.load(ws.root / result.files["field"], allow_pickle=False) as field:
        assert field["modes"].shape == (3, d["nodes"], 3)
        assert np.all(field["modes"][:, field["fixed"]] == 0)
        assert np.allclose(np.linalg.norm(field["modes"], axis=2).max(axis=1), 1)
    finer = _run("modal", n=1, size_mm=2)
    assert finer.data["freqs_hz"][0] == pytest.approx(d["freqs_hz"][0], rel=0.002)


def test_thermal(ws):
    result = _run("thermal")
    d = result.data
    assert d["heat_flow_w"] == pytest.approx(16.7, abs=1e-8)
    assert d["residual_ratio"] < 1e-8
    with np.load(ws.root / result.files["field"]) as field:
        assert np.allclose(field["temperature_degc"], 50 - field["points_mm"][:, 0])
    for key, value in (("w", 10), ("w_per_mm2", 0.1)):
        heated = _run("thermal", temps={"box.side[-x]": "293.15 K"}, flux=[{"at": "box.side[+x]", key: value}]).data
        assert heated["max_temp_degc"] == pytest.approx(20 + 10 * 100 / (0.167 * 100))
        assert heated["reaction_heat_w"] == pytest.approx(-10)
        assert heated["heat_flow_w"] == pytest.approx(10)
    uniform = _run("thermal", temps={"box.top": 25})
    assert uniform.data["heat_flow_w"] == pytest.approx(0, abs=1e-8)


def test_buckling(ws):
    result = _run("buckling", n=2)
    d = result.data
    reference = math.pi**2 * 210000 * (math.pi * 20**4 / 64) / (2 * 500) ** 2
    assert d["critical_load_n"] == pytest.approx(reference, rel=0.05)
    assert d["load_factors"][0] == pytest.approx(d["load_factors"][1], rel=0.01)
    assert d["residual_ratio"] < 1e-5
    with np.load(ws.root / result.files["field"]) as field:
        assert field["modes"].shape == (2, d["nodes"], 3)
        assert np.allclose(field["modes"][:, field["fixed"]], 0)
    scaled = _run("buckling", loads=[{"at": "cylinder.top", "force_n": [0, 0, -100]}]).data
    assert scaled["critical_load_n"] == pytest.approx(d["critical_load_n"], rel=1e-5)
    assert scaled["load_factors"][0] == pytest.approx(d["load_factors"][0] / 100, rel=1e-5)


def test_tensile_column_does_not_get_a_buckling_rating():
    with pytest.raises(CadError, match="compressive"):
        _run(
            "buckling",
            model="fixture:box:x_mm=40,y_mm=10,z_mm=10",
            fixtures=["box.side[-x]"],
            loads=[{"at": "box.side[+x]", "force_n": [10, 0, 0]}],
        )


def test_positions():
    result = _run("positions")
    rows = result.data["rows"]["rows"]
    assert len(rows) == 4 and result.data["part_name"] == "beam"
    assert [r[0] for r in rows] == pytest.approx([0, 30, 60, 90])
    assert [r[1] for r in rows] == pytest.approx([2] * 4, rel=0.03)
    assert result.data["min_safety_factor"] == pytest.approx(min(r[2] for r in rows))
    worst = next(row for row in rows if row[0] == result.data["at_deg"])
    assert worst[2] == pytest.approx(result.data["min_safety_factor"])


@pytest.mark.skipif(importlib.util.find_spec("netgen") is None, reason="install the tetra extra")
def test_non_prismatic_boundary():
    result = _run(
        "tet_static",
        model="fixture:neck",
        fixtures=["faces(min=z)"],
        loads=[{"at": "faces(max=z)", "force_n": [0, 0, -10]}],
        size_mm=2.5,
    )
    assert result.data["mesh_method"] == "netgen"
    assert result.data["reaction_force_n"] == pytest.approx([0, 0, 10], abs=1e-6)
    assert result.data["volume_error_ratio"] < 0.015


@pytest.mark.parametrize(
    ("name", "changes"),
    [
        ("tet_static", {"fixtures": []}),
        ("tet_static", {"loads": []}),
        ("tet_static", {"loads": [{"at": "box.side[-x]", "force_n": [0, 0, 10]}]}),
        ("tet_static", {"size_mm": 0.001}),
        ("thermal", {"temps": {}}),
        ("thermal", {"temps": {"box.top": 20, "box.side[+x]": 10}}),
        ("thermal", {"flux": [{"at": "box.top", "w": 10, "w_per_mm2": 1}]}),
        ("modal", {"n": 0}),
        ("buckling", {"n": 30}),
        ("positions", {"steps": 1}),
        ("positions", {"joint": "missing"}),
        ("positions", {"fixtures": ["base/box.side[+x]"]}),
    ],
)
def test_input_errors(name, changes):
    with pytest.raises(CadError) as err:
        _run(name, **changes)
    assert (
        err.value.code in {"E_PARAM_RANGE", "E_TOO_LARGE", "E_PARAM_MISSING", "E_PARAM_TYPE", "E_PARAM_CONFLICT"}
        and err.value.fix
    )
