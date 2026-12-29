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


def test_calibrated_kerf_controls_web_and_stock():
    a = {"type": "polyline", "pts": [[0, 0], [4, 0], [4, 6], [0, 6]], "closed": True}
    b = {"type": "polyline", "pts": [[5.2, 0], [9.2, 0], [9.2, 6], [5.2, 6]], "closed": True}
    params = {"target": flat(a, b), "kerf_range_mm": [0.15, 0.3], "edge_margin_mm": 1}
    trial = call("check.laser", **params, stock_mm=[11.5, 8.3], min_remaining_web_mm=0.9)
    assert trial.verdict == "pass"
    assert trial.data["web_range_mm"] == pytest.approx([0.9, 1.05])
    assert trial.data["remaining_web_mm"] == pytest.approx(1.0)
    assert trial.data["required_stock_mm"] == pytest.approx([11.5, 8.3])
    assert trial.data["stock_margin_mm"] == pytest.approx([0, 0])
    bad = call("check.laser", **params, stock_mm=[11.4, 8.3], min_remaining_web_mm=1)
    assert bad.verdict == "fail"
    assert {f.code for f in bad.findings} == {"LASER_STOCK_MARGIN", "LASER_WEB_MARGIN"}
    assert len({c.id for c in bad.checks}) == len(bad.checks)
    assert call("check.laser", target=SQUARE, min_remaining_web_mm=1).verdict == "incomplete"


@pytest.mark.parametrize(
    "kwargs",
    [{"kerf_range_mm": [0.3, 0.6]}, {"kerf_range_mm": [-1, 2]}, {"kerf_range_mm": [0.3, 0.1]}, {"stock_mm": [0, 10]}],
)
def test_invalid_kerf_or_blank(kwargs):
    with pytest.raises(CadError) as fault:
        call("check.laser", target=SQUARE, **kwargs)
    assert fault.value.code == "E_PARAM_RANGE"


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


def test_a_round_foil() -> None:
    """A foil d 20, 0.05 mm thick, as a mesh: its default plane is half way through, and the cut path is its rim."""
    foil = call("mesh.primitive", shape="cylinder", r_mm=10, h_mm=0.05, center=False).models["out"]
    report = call("check.laser", target=foil)
    assert report.verdict == "pass" and report.data["pierces"] == 1
    assert report.data["cut_length_mm"] == pytest.approx(20 * math.pi, rel=1e-3)


@pytest.mark.brep
@pytest.mark.parametrize("kernel", ["brep", "mesh"])
def test_a_plate_with_a_pocket_of_half_its_depth(kernel: str) -> None:
    """The default plane is the middle of the plate, which is the floor of this pocket. The cut path is the plate's
    outline, one contour of 200 mm, without lines that lie on each other."""
    from build123d import Box, Pos

    from cad_for_ai.kernel.brep import BrepModel

    plate = BrepModel.from_shape(Box(60, 40, 3) - Pos(5, -3, 0.75) * Box(20, 14, 1.5), feature="plate")
    report = call("check.laser", target=plate if kernel == "brep" else plate.tessellate(0.01, 2.0))
    assert report.verdict == "pass" and report.findings == []
    assert report.data["duplicate_segments"] == 0 and report.data["pierces"] == 1
    assert report.data["cut_length_mm"] == pytest.approx(200)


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
    assert report.data["remaining_web_mm"] == pytest.approx(0.2, abs=0.001)
    assert report.verdict == "fail"


@pytest.mark.parametrize("gap", [0.1999, 0.2, 0.2001, 0.8])
def test_web_left_after_two_adjacent_cuts(gap):
    a = {"type": "polyline", "pts": [[0, 0], [4, 0], [4, 6], [0, 6]], "closed": True}
    b = {"type": "polyline", "pts": [[4 + gap, 0], [8 + gap, 0], [8 + gap, 6], [4 + gap, 6]], "closed": True}
    with profile("cut2d", "web_only", {"kerf_mm": 0.2}) as cut:
        result = call("check.laser", target=flat(a, b), cut2d=cut)
    assert result.data["min_web_mm"] == pytest.approx(gap, abs=1e-8)
    assert result.data["remaining_web_mm"] == pytest.approx(gap - 0.2, abs=1e-8)
    assert result.verdict == ("pass" if gap > 0.2 else "fail")
    consumed = [f for f in result.findings if f.code == "LASER_WEB_CONSUMED"]
    assert bool(consumed) == (gap <= 0.2)
    if consumed:
        assert consumed[0].at is not None
        assert consumed[0].value == pytest.approx(gap - 0.2, abs=1e-8)


@pytest.mark.parametrize("key", ["thickness_mm", "min_hole_d_mm", "min_feature_mm", "min_web_mm", "pierce_s"])
def test_negative_laser_profile_limits_do_not_pass(key):
    with profile("cut2d", "invalid", {"kerf_mm": 0.1, key: -1}) as cut, pytest.raises(CadError) as fault:
        call("check.laser", target=SQUARE, cut2d=cut)
    assert fault.value.code == "E_PROFILE_INVALID"
    assert key in fault.value.msg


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


def test_cut_bed_checks_actual_arc_extrema():
    profile_data = {"kerf_mm": 0.1, "bed_mm": [20, 20]}
    with profile("cut2d", "tiny_bed", profile_data) as selected:
        circle = flat({"type": "circle", "c": [-31.0, 27.0], "r": 10})
        result = call("check.laser", target=circle, cut2d=selected)
        assert result.verdict == "pass" and result.data["size_mm"] == pytest.approx([20, 20])
        assert result.data["fits_bed"] and result.data["fits_bed_rotated_deg"] == 0
        # A polygon through the sampled vertices can understate the size. The
        # exact circle does not fit, at any turn, even for this small excess.
        bigger = flat({"type": "circle", "c": [-31.0, 27.0], "r": 10.00005})
        out = call("check.laser", target=bigger, cut2d=selected)
        assert out.verdict == "fail" and out.data["bed_excess_mm"] == pytest.approx(0.0001)
        assert out.data["fits_bed_rotated_deg"] is None
        assert [f.code for f in out.findings] == ["LASER_BED_FIT"]
        # Arc across angle zero, closed by a chord, without construction lines.
        shape = flat(
            {"type": "arc", "c": [7, 12], "r": 10, "a0_deg": 300, "a1_deg": 60},
            {"type": "line", "p0": [12, 12 - 5 * math.sqrt(3)], "p1": [12, 12 + 5 * math.sqrt(3)]},
            {"type": "line", "p0": [0, 0], "p1": [300, 400], "construction": True},
        )
        result = call("check.laser", target=shape, cut2d=selected)
        assert result.data["size_mm"] == pytest.approx([5, 10 * math.sqrt(3)])
        assert result.data["open_contours"] == 0 and result.data["fits_bed"]


def test_cut_bed_suggests_a_turn_but_keeps_current_verdict():
    with profile("cut2d", "rotate_bed", {"kerf_mm": 0.1, "bed_mm": [24, 45]}) as selected:
        result = call("check.laser", target="fixture:part_rect:w_mm=40,h_mm=20", cut2d=selected)
        assert not result.data["fits_bed"] and result.data["fits_bed_rotated_deg"] == 90
        assert result.data["bed_excess_mm"] == 16 and result.verdict == "fail"
        turned = call("check.laser", target="fixture:part_rect:w_mm=20,h_mm=40", cut2d=selected)
        assert turned.verdict == "pass"
    with pytest.raises(CadError) as fault, profile("cut2d", "bad_bed", {"kerf_mm": 0.1, "bed_mm": [0, 10]}) as selected:
        call("check.laser", target=SQUARE, cut2d=selected)
    assert fault.value.code == "E_PROFILE_INVALID"


def test_unknown_stock_cannot_pass_a_thickness_limit():
    with profile("cut2d", "thin_stock", {"kerf_mm": 0.1, "max_thickness_mm": 2}) as cut:
        missing = call("check.laser", target=SQUARE, cut2d=cut)
        assert missing.verdict == "incomplete" and missing.data["stock_thickness_mm"] is None
        assert missing.data["fits_bed"] is None and missing.data["bed_mm"] is None
        for thickness in (1.9999, 2, 2.0001):
            report = call("check.laser", target=SQUARE, cut2d=cut, thickness_mm=thickness)
            assert report.data["stock_thickness_mm"] == thickness
            assert report.data["max_thickness_mm"] == 2
            assert report.verdict == ("fail" if thickness > 2 else "pass")
            assert bool([f for f in report.findings if f.code == "LASER_THICKNESS"]) == (thickness > 2)
