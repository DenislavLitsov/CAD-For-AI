"""Run public recipes as users do, each in a fresh workspace with a new Python process."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration
EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def run(tmp_path: Path, slug: str, *args: str):
    process = subprocess.run(
        [sys.executable, str(EXAMPLES / slug / "example.py"), *args],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        encoding="utf-8",
        timeout=600,
    )
    assert process.returncode == 0, (process.stdout, process.stderr)
    report = json.loads(process.stdout)
    assert report["ok"] and report["recipe"] == slug
    for name in report["files"]:
        path = (tmp_path / name).resolve()
        assert path.is_relative_to(tmp_path) and path.stat().st_size > 0
    return report["data"]


def test_design_search(tmp_path):
    result = run(tmp_path, "design_search")
    assert result["best_mm"] == pytest.approx(0.8, abs=0.001)
    assert result["measured_mm"] >= 0.8 - 1e-8
    assert [r[2] for r in result["sweep"]["rows"]] == pytest.approx([64, 128, 192])


def test_asset_gltf(tmp_path):
    result = run(tmp_path, "asset_gltf")
    assert result["watertight"] and result["holes_filled"] == 1
    assert result["tris_after"] < result["tris_before"]
    assert result["hausdorff_mm"] <= 0.08
    assert (tmp_path / "asset.glb").read_bytes()[:4] == b"glTF"


def test_resin_prep(tmp_path):
    result = run(tmp_path, "resin_prep")
    assert result["before"]["resin_mm3"] > 2000 and result["before"]["powder_mm3"] > 2000
    assert result["after"]["drain_holes"] == 2
    assert result["after"]["resin_mm3"] == result["after"]["powder_mm3"] == 0


def test_enclosure_print(tmp_path):
    result = run(tmp_path, "enclosure_print")
    assert result["fdm_verdict"] == "pass" and result["volume_mm3"] == pytest.approx(3576)
    assert result["sliced"] is False


def test_pip_hinge(tmp_path):
    result = run(tmp_path, "pip_hinge")
    assert result["verdict"] == "pass"
    assert result["min_gap_mm"] == pytest.approx(0.34847, abs=0.0001)
    assert result["replay_gap_mm"] == pytest.approx(result["min_gap_mm"], abs=1e-5)
    assert 0 <= result["at_pose"]["hinge"] <= 110


def test_solid_neck(tmp_path):
    result = run(tmp_path, "solid_neck")
    assert result["zone_count"] == 1 and result["predicted_fill_min_ratio"] == pytest.approx(0.5966, abs=0.001)
    assert result["coupon_solid_n_per_mm"] > result["coupon_hollow_n_per_mm"] > 0
    assert result["slices"] is None


def test_compare_slices(tmp_path):
    result = run(tmp_path, "compare_slices")
    assert result["verdict"] == "fail"
    assert result["travel_delta_m"] == pytest.approx(0.148032, abs=1e-6)
    assert result["solid_fill_short_layers"] == 2 and result["layers_compared"] == 30


def test_figurine_sdf(tmp_path):
    result = run(tmp_path, "figurine_sdf")
    assert result["dof"] == 1 and result["min_gap_mm"] > 0
    assert {name: rot for name, _, rot in result["transforms"]["rows"]}["head"] == pytest.approx([0, 0, 40])


def test_sketch_from_image(tmp_path):
    result = run(tmp_path, "sketch_from_image")
    assert result["holes"] == 1 and result["volume_mm3"] == pytest.approx(2160)
    assert result["size_mm"] == pytest.approx([40, 20, 3])


def test_regression_case(tmp_path):
    result = run(tmp_path, "regression_case")
    assert result["before"] == "fail" and result["after"] == "pass"
    case = json.loads((tmp_path / result["file"]).read_text(encoding="utf-8"))["cases"][0]
    assert case["op"] == "measure.thickness" and case["with"]["model"] == "review_coupon"


def test_plugin_belt(tmp_path):
    result = run(tmp_path, "plugin_belt")
    assert result["length_mm"] == pytest.approx(295.248615, abs=0.001)
    assert result["provider"].startswith("x.drives.worm@") and result["ratio"] == 30
    assert result["rule_verdict"] == "pass"


@pytest.mark.slicer
@pytest.mark.parametrize("slug", ["enclosure_print", "solid_neck"])
def test_slicing(tmp_path, slug):
    from cad_for_ai.core.registry import requirement_missing

    if missing := requirement_missing("tool:orca"):
        pytest.skip(str(missing))
    result = run(tmp_path, slug, "--slice")
    if slug == "enclosure_print":
        assert result["sliced"] and result["layers"] > 0 and result["filament_g"] > 0
    else:
        plain, filled = result["slices"]["none"], result["slices"]["intents"]
        assert plain["layers"] == filled["layers"] == 30
        assert plain["fill_min_ratio"] < filled["fill_min_ratio"] and filled["fill_min_ratio"] >= 0.9
