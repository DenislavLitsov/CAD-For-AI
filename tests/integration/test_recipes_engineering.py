"""Run the public examples in clean folders and check their conclusions, including expected failures."""

import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

pytestmark = pytest.mark.integration
EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def run(root: Path, recipe: str, *args: str) -> dict:
    process = subprocess.run(
        [sys.executable, str(EXAMPLES / recipe / "example.py"), *args],
        cwd=root,
        text=True,
        capture_output=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )
    assert process.returncode == 0, (recipe, process.stderr, process.stdout)
    result = json.loads(process.stdout)
    assert result["ok"] and result["recipe"] == recipe
    for name in result["files"]:
        path = (root / name).resolve()
        assert path.is_relative_to(root) and path.stat().st_size > 0
    return result["data"]


def test_inspect_step_or_stl(tmp_path):
    data = run(tmp_path, "inspect_step")
    assert data["valid"] and data["size_mm"] == [80, 20, 5]
    assert data["sampled_wall_min_mm"] == pytest.approx(5, abs=1e-4)
    assert data["features"]["holes"] == 4
    expected = (80 * 20 - 4 * math.pi * 2.5**2) * 5 * 0.0027
    assert data["mass_g"] == pytest.approx(expected, rel=0.001)


@pytest.mark.brep
def test_bracket_cnc(tmp_path):
    data = run(tmp_path, "bracket_cnc")
    assert data["holes"] == 2
    assert [v["view"] for v in data["views"]] == ["front", "top", "right"]
    assert data["inaccessible_area_mm2"] == pytest.approx(0, abs=1e-4)
    assert "VISIBLE_top" in (tmp_path / "bracket.dxf").read_text(encoding="utf-8")
    measured = run(tmp_path, "inspect_step", "bracket.step", "--material", "material:al6061")
    assert measured["valid"]
    assert measured["mass_g"] == pytest.approx(data["volume_mm3"] * 0.0027, rel=1e-5)


def test_cnc_pocket(tmp_path):
    data = run(tmp_path, "cnc_pocket")
    assert data["before"]["verdict"] == "fail"
    assert {"CNC_DEEP_POCKET", "CNC_INNER_RADIUS"} <= set(data["before"]["findings"])
    assert data["after"]["verdict"] == "pass"
    assert data["after"]["max_depth_width_ratio"] == 3
    assert data["after"]["min_inner_radius_mm"] > data["after"]["tool_r_mm"]


@pytest.mark.brep
def test_sheet_bracket(tmp_path):
    data = run(tmp_path, "sheet_bracket_dxf")
    assert data["bends"] == 1 and data["sheet_verdict"] == "pass"
    assert data["area_mm2"] == pytest.approx(10 * (42 + 1.5 * math.pi))
    text = (tmp_path / "blank.dxf").read_text(encoding="utf-8")
    assert "BEND_" in text and "CUT" in text


def test_laser_box(tmp_path):
    data = run(tmp_path, "laser_box")
    assert data["panels"] == 6 and data["laser_verdict"] == "pass"
    assert data["nominal_cut_length_mm"] == 1400 and data["kerf_mm"] == 0.2
    assert data["area_change_mm2"] == pytest.approx(140 + 0.06 * math.pi, abs=0.001)
    assert "CUT" in (tmp_path / "box_paths.dxf").read_text(encoding="utf-8")


@pytest.mark.brep
def test_molding_review(tmp_path):
    data = run(tmp_path, "molding_review")
    assert data["+z"]["undercut_area_mm2"] == pytest.approx(math.pi * 6 * 3, abs=0.05)
    assert data["+y"]["undercut_area_mm2"] == 0
    assert "MOLD_DRAFT" in data["+y"]["findings"]


@pytest.mark.brep
def test_gearbox_motion(tmp_path):
    d = run(tmp_path, "gearbox_motion")
    assert d["spacing_mm"] == 27 and d["ratio"] == -0.5
    assert d["end_deg"] == pytest.approx({"base": 0, "pinion": 20, "wheel": -5})
    assert d["max_overlap_mm3"] == 0
    assert d["min_gap_mm"] == pytest.approx(d["replayed_gap_mm"], abs=1e-6)
    assert d["min_gap_mm"] > 0.05 and d["verdict"] in ("pass", "warn")
    assert 0.05 <= d["min_gap_lower_mm"] <= d["min_gap_mm"]
    assert d["unresolved_intervals"] == 0
    assert d["max_step_deg"] <= 0.5 + 1e-12


def test_bolt_fit(tmp_path):
    d = run(tmp_path, "bolt_fit")
    assert d["bearing_od_mm"] == 22
    assert d["fit"]["clearance_min_mm"] == 0.007 and d["fit"]["clearance_max_mm"] == 0.041
    assert d["bolt"]["preload_n"] == pytest.approx(10000 / (0.2 * 6))
    assert d["bolt"]["preload_range_n"] == pytest.approx([10000 / (0.25 * 6), 10000 / (0.12 * 6)])
    assert d["bolt"]["proof_margin_n"] > 0 > d["bolt"]["min_proof_margin_n"]
    assert d["bolt_verdict"] == "fail"


def test_stackup(tmp_path):
    d = run(tmp_path, "stackup")
    assert d["worst"]["min_mm"] == pytest.approx(1.85)
    assert d["rss"]["max_mm"] == pytest.approx(2 + math.hypot(0.1, 0.2) / 2)
    assert d["mc"]["min_mm"] == pytest.approx(d["rss"]["min_mm"], abs=0.005)


def test_std_parts(tmp_path):
    d = run(tmp_path, "std_parts")
    assert d["protrusion_mm"] == 4 and d["clearance_hole_mm"] == 4.5
    assert d["gear_bore_mm"] == 8 and d["nominal_rim_mm"] == 4.75
    stl = (tmp_path / "gear.stl").read_bytes()
    assert len(stl) == 84 + 50 * int.from_bytes(stl[80:84], "little")


def test_scan_deviation(tmp_path):
    d = run(tmp_path, "scan_deviation")
    assert d["points"] == 289 and not d["within_0_2_mm"]
    assert d["b_to_a_max_mm"] == pytest.approx(0.3)
    assert d["mean_mm"] == pytest.approx((25 * 0.3 + 264 * 0.05) / 289)
    (signed_map,) = (tmp_path / ".cadforai/out").glob("*signed_map.npz")
    with np.load(signed_map) as signed:
        assert signed["points_mm"].shape == (289, 3)
        assert np.sum(signed["deviation_mm"] > 0.2) == 25
