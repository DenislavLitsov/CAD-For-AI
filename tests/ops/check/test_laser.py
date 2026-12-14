"""Closed, incomplete and repeated cut paths. Sections of real solids use the same analysis."""

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.flat import FlatModel
from cad_for_ai.testing import call, profile

SQUARE = "fixture:part_rect:w_mm=50,h_mm=50"
SHEET = "fixture:box:x_mm=50,y_mm=50,z_mm=3"


def flat(*paths: dict) -> FlatModel:
    return FlatModel(
        layers={
            "CUT": [{"id": f"e{i}", **path} for i, path in enumerate(paths)],
            "BEND_UP": [{"id": "e0", "type": "line", "p0": [0, 0], "p1": [1, 1]}],
        }
    )


def test_square() -> None:
    result = call("check.laser", target=SQUARE)
    assert result.verdict == "pass"
    data = result.data
    assert data["kerf_mm"] == 0.2 and data["open_contours"] == data["duplicate_segments"] == 0
    assert data["pierces"] == 1 and data["cut_length_mm"] == 200
    assert data["est_time_s"] == pytest.approx(20.3)
    assert data["min_feature_mm"] == 50 and data["min_web_mm"] is data["min_hole_d_mm"] is None
    assert call("check.cut2d", target=SQUARE).data == data
    assert call("check.rules", model=SQUARE, pack="laser.basic").verdict == "pass"


def test_open() -> None:
    shape = flat({"type": "polyline", "pts": [[0, 0], [20, 0], [20, 20], [0, 20], [0, 0.1]]})
    report = call("check.laser", target=shape)
    assert report.verdict == "fail"
    assert report.data["open_contours"] == 1
    assert report.findings[0].code == "LASER_OPEN"
    assert report.findings[0].at in ((0.0, 0.0, 0.0), (0.0, 0.1, 0.0)) or report.findings[0].at == pytest.approx(
        (0, 0.1, 0)
    )
    assert call("check.rules", model=shape, pack="laser.basic").data["failed"] == 1


def test_repeated_or_crossing_path() -> None:
    shape = flat(
        {"type": "polyline", "pts": [[0, 0], [5, 0], [5, 5], [0, 5]], "closed": True},
        {"type": "line", "p0": [5, 0], "p1": [0, 0]},
    )
    data = call("check.laser", target=shape).data
    assert data["duplicate_segments"] == 1 and data["cut_length_mm"] == 25
    assert data["open_contours"] == 0
    bow = flat({"type": "polyline", "pts": [[0, 0], [5, 0], [0, 5], [5, 5]], "closed": True})
    assert call("check.laser", target=bow).data["intersections"] == 1


def test_section() -> None:
    report = call("check.laser", target=SHEET)
    assert report.verdict == "pass" and report.data["cut_length_mm"] == 200
    side = call("check.laser", target=SHEET, plane="plane:x=0")
    assert side.data["cut_length_mm"] == 106
    vertical = call("check.laser", target="fixture:box:x_mm=3,y_mm=100,z_mm=50")
    assert vertical.data["cut_length_mm"] == 300
    with pytest.raises(CadError) as err:
        call("check.laser", target=SHEET, plane="plane:z=10")
    assert err.value.code == "E_GEOM_EMPTY"


@pytest.mark.brep
def test_true_arcs_and_bends() -> None:
    data = call("check.laser", target="fixture:tube:kernel=brep", plane="plane:z=10").data
    assert data["cut_length_mm"] == pytest.approx(36 * math.pi, abs=1e-5)
    assert data["min_hole_d_mm"] == pytest.approx(16, abs=0.002)
    unfolded = call("sheet.unfold", model="fixture:part_sheet_l").models["out"]
    result = call("check.laser", target=unfolded)
    assert result.data["pierces"] == 1 and result.data["open_contours"] == 0
    assert result.data["cut_length_mm"] == pytest.approx(2 * (10 + 46.71239), abs=1e-4)


def test_web_and_holes() -> None:
    target = flat(
        {"type": "polyline", "pts": [[0, 0], [20, 0], [20, 20], [0, 20]], "closed": True},
        {"type": "circle", "c": [1, 8], "r": 0.25},
        {"type": "circle", "c": [7, 8], "r": 2},
    )
    report = call("check.laser", target=target)
    assert report.verdict == "fail" and report.data["pierces"] == 3
    assert report.data["min_hole_d_mm"] == pytest.approx(0.5)
    assert report.data["min_web_mm"] == pytest.approx(0.75, abs=0.0011)
    assert report.data["cut_length_mm"] == pytest.approx(80 + 4.5 * math.pi)
    assert {"LASER_THIN_WEB", "LASER_SMALL_HOLE"} <= {f.code for f in report.findings}


def test_narrow_neck() -> None:
    points = [[0, 0], [5, 0], [5, 2], [9, 2], [9, 0], [14, 0], [14, 5], [9, 5], [9, 2.4], [5, 2.4], [5, 5], [0, 5]]
    target = flat({"type": "polyline", "pts": points, "closed": True})
    report = call("check.laser", target=target)
    assert report.data["min_web_mm"] == pytest.approx(0.4, abs=0.001)
    assert report.verdict == "fail"


def test_caliper_width() -> None:
    # The shortest altitude of a 3-4-5 triangle is 12 / 5, along an oblique direction.
    triangle = flat({"type": "polyline", "pts": [[0, 0], [3, 0], [0, 4]], "closed": True})
    assert call("check.laser", target=triangle).data["min_feature_mm"] == pytest.approx(2.4)
    # A sampled circle has width across opposite edges, even on a dense path.
    count = 2048
    points = [[5 * math.cos(i * math.tau / count), 5 * math.sin(i * math.tau / count)] for i in range(count)]
    polygon = flat({"type": "polyline", "pts": points, "closed": True})
    expected = 10 * math.cos(math.pi / count)
    assert call("check.laser", target=polygon).data["min_feature_mm"] == pytest.approx(expected, abs=2e-7)


def test_profile() -> None:
    acrylic = "cut2d:co2_60w_acrylic_3mm"
    result = call("check.laser", target=SHEET, cut2d=acrylic)
    assert result.data["kerf_mm"] == 0.15 and result.data["est_time_s"] == pytest.approx(200 / 15 + 0.3)
    with pytest.raises(CadError) as err:
        call("check.laser", target=SHEET, cut2d=acrylic, material="material:pla")
    assert err.value.code == "E_PARAM_CONFLICT"
    for stock in ("plywood_3mm", "mdf_3mm", "cardboard_2mm"):
        assert call("check.laser", target=SQUARE, cut2d=f"cut2d:co2_60w_{stock}").data["kerf_mm"] > 0
    with profile("cut2d", "tiny", {"kerf_mm": 0.1, "max_thickness_mm": 2}) as cut:
        result = call("check.laser", target=SHEET, cut2d=cut)
        assert result.verdict == "fail" and result.data["est_time_s"] is None
    with profile("cut2d", "bad", {"kerf_mm": 0.1, "speed_mm_s": 0}) as cut, pytest.raises(CadError) as err:
        call("check.laser", target=SQUARE, cut2d=cut)
    assert err.value.code == "E_PROFILE_INVALID"
