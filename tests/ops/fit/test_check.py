"""Diametral fit inspections on exact and faceted cylinders."""

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope, fixture_model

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


@pytest.mark.parametrize("segments", [12, 17, 36, 64, 128, 256, 512])
def test_polygon_envelope(segments: int) -> None:
    # Circumscribed diameter is the diameter through the vertices. The side
    # midpoint is r*cos(pi/n) from the centre, also for an odd number of sides.
    h, d = 10.008, 9.990
    result = call(
        "fit.check",
        hole=f"fixture:tube:id_mm={h},segments={segments}::tube.inner",
        shaft=f"fixture:cylinder:r_mm={d / 2},segments={segments}::cylinder.wall",
        nominal_mm="1 cm",
        basis="surface",
    )
    ratio = math.cos(math.pi / segments)
    assert result.data["hole_surface_mm"] == pytest.approx([h * ratio, h], abs=1e-9)
    assert result.data["shaft_surface_mm"] == pytest.approx([d * ratio, d], abs=1e-9)
    assert result.data["clearance_range_mm"] == pytest.approx([h * ratio - d, h - d * ratio], abs=1e-9)
    assert result.data["hole_ok"] == (h * ratio >= 10)
    assert result.data["shaft_ok"] == (d * ratio >= 9.986)
    assert result.data["clearance_mm"] == pytest.approx(h - d, abs=1e-9)
    assert result.verdict == ("pass" if h * ratio >= 10 and d * ratio >= 9.986 else "fail")


def test_flat_facets_are_reported_separately_from_fitted_diameters() -> None:
    fit = envelope("fit.check", hole=HOLE, shaft=SHAFT, nominal_mm=10)
    assert fit["verdict"] == "pass" and any(w["code"] == "W_ESTIMATE" for w in fit["warn"])
    result = call("fit.check", hole=HOLE, shaft=SHAFT, nominal_mm=10, basis="surface")
    assert result.verdict == "fail" and result.data["clearance_range_mm"][0] < 0
    assert result.data["clearance_mm"] == pytest.approx(fit["data"]["clearance_mm"])


@pytest.mark.parametrize(
    "hole,shaft,expected",
    [
        ("7.5 um", "4.5 um", (True, True)),
        ("7.51 um", "4.5 um", (False, True)),
        ("7.5 um", "4.51 um", (True, False)),
        ("10 um", "10 um", (False, False)),
    ],
)
def test_variation_at_limits(hole: str, shaft: str, expected: tuple) -> None:
    result = call(
        "fit.check",
        hole="fixture:tube:id_mm=10.0075::tube.inner",
        shaft="fixture:cylinder:r_mm=4.99525::cylinder.wall",
        nominal_mm=10,
        hole_variation_mm=hole,
        shaft_variation_mm=shaft,
    )
    data = result.data
    assert (data["hole_ok"], data["shaft_ok"]) == expected
    assert result.verdict == ("pass" if all(expected) else "fail")
    half = (float(hole.split()[0]) + float(shaft.split()[0])) / 1000
    assert data["clearance_range_mm"] == pytest.approx([0.017 - half, 0.017 + half], abs=1e-9)
    assert data["hole_limits_mm"] == pytest.approx([10, 10.015])
    assert data["shaft_limits_mm"] == pytest.approx([9.986, 9.995])


def test_tagged_facets_survive_rigid_placement_and_a_pinned_revision(ws) -> None:
    model, _ = fixture_model("tube", id_mm=10.008, segments=32)
    transform = np.eye(4)
    transform[:3, :3] = np.array([[0.6, 0, 0.8], [0, 1, 0], [-0.8, 0, 0.6]])
    transform[:3, 3] = [57.5, 310, -22]
    moved = model.transform(transform).evolve(tags={"bearing": "tube.inner"})
    ws.save(moved, "sleeve", op="test", result=None)
    ws.save(fixture_model("cube")[0], "sleeve", op="test", result=None)
    result = call("fit.check", hole="sleeve@v1::bearing", shaft=SHAFT, nominal_mm=10, basis="surface")
    assert result.data["hole_surface_mm"] == pytest.approx([10.008 * math.cos(math.pi / 32), 10.008], abs=1e-8)
    assert result.verdict == "fail"


@pytest.mark.parametrize(
    "key,value",
    [("basis", "diameter"), ("shaft_variation_mm", -1), ("hole_variation_mm", 10), ("shaft_variation_mm", 12)],
)
def test_invalid_variation(key: str, value) -> None:
    with pytest.raises(CadError) as error:
        call("fit.check", hole=HOLE, shaft=SHAFT, nominal_mm=10, **{key: value})
    assert error.value.param == key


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
    assert exact.data["hole_surface_mm"] == pytest.approx([10, 10])
    assert exact.data["shaft_surface_mm"] == pytest.approx([9.992, 9.992])


@pytest.mark.parametrize(
    "offset,expected", [(0, "pass"), (0.004, "pass"), (0.005, "warn"), (0.006, "fail"), (0.010, "fail")]
)
def test_radial_clearance_consumes_the_full_axis_offset(offset, expected):
    case = {
        "hole": "fixture:tube:id_mm=10.008::tube.inner",
        "shaft": "fixture:cylinder:r_mm=4.995::cylinder.wall",
        "nominal_mm": 10,
        "axis_offset_mm": offset,
    }
    sizes = call("fit.check", **case)
    assert sizes.verdict == "pass" and sizes.data["radial_margin_mm"] is None
    result = call("fit.check", **case, min_radial_gap_mm="4 um")
    assert result.verdict == expected
    assert all(result.data[k + "_ok"] for k in ("hole", "shaft"))
    assert result.data["hole_margin_mm"] == pytest.approx(0.007)
    assert result.data["shaft_margin_mm"] == pytest.approx(0.004)
    assert result.data["clearance_mm"] == pytest.approx(0.018)
    assert result.data["clearance_range_mm"] == pytest.approx([0.018, 0.018])
    assert result.data["radial_gap_range_mm"] == pytest.approx([0.009 - offset, 0.009 + offset])
    assert result.data["radial_margin_mm"] == pytest.approx(0.005 - offset, abs=1e-10)
    assert result.checks[-1].id == "fit.radial_margin_mm"


def test_radial_allowance_does_not_double_count_diameter_variation():
    result = call(
        "fit.check",
        hole="fixture:tube:id_mm=10.008,segments=256::tube.inner",
        shaft="fixture:cylinder:r_mm=4.995,segments=256::cylinder.wall",
        nominal_mm=10,
        hole_variation_mm="3 um",
        shaft_variation_mm="2 um",
        axis_offset_mm="4 um",
        basis="surface",
        min_radial_gap_mm="2 um",
    )
    ratio = math.cos(math.pi / 256)
    low = (10.008 * ratio - 0.003 - 9.990 - 0.002) / 2 - 0.004
    high = (10.008 + 0.003 - 9.990 * ratio + 0.002) / 2 + 0.004
    assert result.data["radial_gap_range_mm"] == pytest.approx([low, high], abs=1e-9)
    assert result.data["radial_margin_mm"] == pytest.approx(low - 0.002, abs=1e-9)
    assert result.verdict == "pass"


def test_inference() -> None:
    data = envelope("fit.check", hole=HOLE, shaft=SHAFT)
    assert data["data"]["nominal_mm"] == 10
    assert "W_ESTIMATE" in str(data)


def test_gauge_readings_use_the_complete_envelope():
    params = {
        "nominal_mm": "1 cm",
        "basis": "measured",
        "hole_readings_mm": ["1.0004cm", 10.010, 10.010],
        "shaft_readings_mm": [9.993, 9.989],
        "hole_variation_mm": "1um",
        "shaft_variation_mm": "1um",
        "axis_offset_mm": "2um",
    }
    result = call("fit.check", **params, min_radial_gap_mm="3um")
    data = result.data
    assert result.verdict == "fail" and data["shaft_ok"] and data["hole_ok"]
    assert data["hole_readings"] == 3 and data["shaft_readings"] == 2
    assert data["hole_d_mm"] == pytest.approx(10.007)
    assert data["hole_range_mm"] == pytest.approx([10.003, 10.011])
    assert data["shaft_range_mm"] == pytest.approx([9.988, 9.994])
    assert data["radial_gap_range_mm"] == pytest.approx([0.0025, 0.0135])
    assert data["radial_margin_mm"] == pytest.approx(-0.0005)
    assert data["radial_margin_um"] == pytest.approx(-0.5)
    assert call("fit.check", **params, min_radial_gap_mm="2um").verdict == "pass"
    # A single outlier defeats an otherwise acceptable set, even when the average passes.
    params["hole_readings_mm"] = [10.008, 10.008, 10.016]
    outside = call("fit.check", **params)
    assert outside.verdict == "fail" and outside.data["hole_margin_mm"] == pytest.approx(-0.002)


@pytest.mark.parametrize(
    "changes",
    [
        {"hole": HOLE},
        {"basis": "surface"},
        {"shaft_readings_mm": []},
        {"hole_readings_mm": [0]},
        {"nominal_mm": None},
        {"hole_readings_mm": ["10deg"]},
        {"shaft_variation_mm": 11},
    ],
)
def test_invalid_or_mixed_diameter_evidence(changes):
    params = {"nominal_mm": 10, "basis": "measured", "hole_readings_mm": [10.003], "shaft_readings_mm": [9.993]}
    with pytest.raises(CadError) as err:
        call("fit.check", **(params | changes))
    assert err.value.code in {"E_PARAM_MISSING", "E_PARAM_CONFLICT", "E_PARAM_RANGE", "E_UNIT_DIMENSION"}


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
