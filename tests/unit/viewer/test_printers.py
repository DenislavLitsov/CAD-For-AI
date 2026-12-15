"""Only closed numeric printer profiles can cross from the project into a slicer job."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from cad_for_ai.core.workspace import PROFILES_DIR
from cad_for_ai.viewer import printers
from cad_for_ai.viewer.jobs import ViewerError
from cad_for_ai.viewer.print_profiles import slice_profiles, validate_profile
from cad_for_ai.viewer.project import Project

MINI = {"id": "bed_mini", "nozzle_mm": 0.6, "bed_mm": [180, 170, 165]}


def test_named_machine_is_local_and_isolated(ws):
    import copy

    before = copy.deepcopy(slice_profiles())
    machine = printers.save(ws, MINI)
    assert printers.catalog(ws.root)["printers"] == before["printers"] + [machine]
    assert printers.catalog(None) == before and slice_profiles() == before
    assert machine["presets"]["standard"]["layer_mm"] == 0.3
    opts = {"printer": machine["id"], "printer_hash": machine["printer_hash"]}
    approved = printers.selected(ws.root, opts)
    for slicer in ("orca", "prusa"):
        config = validate_profile(slicer, opts, machine=approved)
        assert [config[key] for key in ["width_mm", "depth_mm", "height_mm"]] == [180, 170, 165]
        assert config["nozzle_mm"] == 0.6
        with pytest.raises(ValueError):
            validate_profile(slicer, opts, machine={**approved, "post_process": "blocked"})
    assert approved["inherits"] is None
    with pytest.raises(ViewerError):
        printers.selected(ws.root, {"printer": machine["id"]})
    with pytest.raises(ViewerError):
        printers.selected(ws.root, {**opts, "printer_hash": "0" * 64})
    with pytest.raises(ValueError):
        printers.selected(None, opts)
    p = Project(ws.root)
    try:
        # The app must recheck the reviewed profile before resolving a model or starting any slicer.
        path = ws.root / PROFILES_DIR / "printer/bed_mini.json"
        path.write_text(json.dumps({**approved, "start_gcode": "unexpected"}), encoding="utf-8")
        assert printers.catalog(ws.root) == before
        with (
            pytest.raises(ViewerError, match="printer profile changed"),
            p.download("slice", {"model": "part", "v": 1, "expected": "a" * 64, "slicer": "orca", "profile": opts}),
        ):
            pytest.fail("stale profile reached the worker")
    finally:
        p.close()


@pytest.mark.parametrize(
    "extra",
    [
        {"id": "../../printer"},
        {"id": "bed_A Name"},
        {"id": "bed_b/other"},
        {"id": "bed_."},
        {"id": "fdm_generic_0.4"},
        {"id": "bed_1"},
        {"nozzle_mm": -1},
        {"nozzle_mm": 0.7},
        {"overrides": {}},
        {"args": ["--script"]},
        {"inherits": "some_preset"},
        {"machine_start_gcode": "unexpected"},
        {"bed_mm": [320, 200]},
        {"bed_mm": [10, 20, False]},
        {"bed_mm": [None, 10, 10]},
        {"bed_mm": [1, 1, 1e15]},
        {"bed_mm": [0, 1, 1]},
        {"bed_mm": [10, 20, float("nan")]},
    ],
)
def test_bad_machine_never_creates_any_profile(ws, extra):
    with pytest.raises(ValueError):
        printers.save(ws, {**MINI, **extra})
    assert not (ws.root / PROFILES_DIR).exists()


def test_preserve_existing_machine_and_concurrent_writes(ws):
    def save(nozzle):
        try:
            return printers.save(ws, {**MINI, "nozzle_mm": nozzle})
        except ViewerError as exc:
            assert exc.status == 409
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.map(save, [0.4, 0.6])
    assert bool(a) != bool(b)
    expected = a or b
    assert printers.catalog(ws.root)["printers"][-1] == expected
    path = ws.root / PROFILES_DIR / "printer/bed_mini.json"
    assert list(path.parent.iterdir()) == [path]
    assert save(0.6) is None
    assert json.loads(path.read_bytes())["nozzle_mm"] == expected["nozzle_mm"]


def test_redirected_machine_directories_are_not_used(ws, tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    try:
        (ws.root / PROFILES_DIR).symlink_to(other, target_is_directory=True)
    except OSError:
        pytest.skip("directory links unavailable")
    with pytest.raises(ValueError, match="redirect"):
        printers.save(ws, MINI)
    assert list(other.iterdir()) == []
    assert printers.catalog(ws.root) == slice_profiles()
