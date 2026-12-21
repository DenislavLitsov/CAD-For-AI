"""Integration (after the merge, no slicer needed): the recorded narrow_solid_dropout slice (tests/data/slicers/
orca242_comb_dropout.gcode, the comb with the internal solid infill of z 3.0 and 3.2 mm removed) is caught by
slice.run's fill guard through the real gcode.read and gcode.fill, and by the real gcode.compare against the good
recorded slice. The slicer is a stand-in (tests/data/slicers/fake_slicer.py) that writes the recorded G-code."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.integration
DATA = Path(__file__).resolve().parents[1] / "data" / "slicers"


@pytest.fixture
def fake(ws: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    root = Path(ws.root)
    root.mkdir(parents=True, exist_ok=True)
    conf = {"exe": Path(sys.executable).as_posix(), "args": [(DATA / "fake_slicer.py").as_posix()]}
    (root / "cadforai.json").write_text(json.dumps({"cadforai": 1, "tools": {"orca": conf}}), encoding="utf-8")

    def configure(**scenario: Any) -> None:
        path = tmp_path / "scenario.json"
        path.write_text(json.dumps(scenario), encoding="utf-8")
        monkeypatch.setenv("FAKE_SLICER_SCENARIO", str(path))

    return configure


def _comb() -> Any:
    """The recorded comb (tests/data/slicers/README.md): 30 x 14 x 1.2 base, three 3 x 10 x 6 ribs; slice.run
    places its footprint centre at (110, 110), as recorded."""
    import manifold3d as m3d

    from cad_for_ai.kernel.mesh import MeshModel

    base = m3d.Manifold.cube((30, 14, 1.2))
    ribs = [m3d.Manifold.cube((3, 10, 6)).translate((3 + 10 * k, 2, 0)) for k in range(3)]
    return MeshModel.from_manifold(m3d.Manifold.batch_boolean([base, *ribs], m3d.OpType.Add), feature="comb")


def test_fill_guard_catches_the_dropout(fake: Any, ws: Any) -> None:
    """The good recorded slice passes the guard; the dropout raises E_SLICE_FILL_GUARD at z 3 and 3.2 mm (the ribs
    are 3 mm wide, so no narrow-region reason; no section change near z 3, so no shell reason)."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.testing import call

    comb = _comb()
    fake(gcode=str(DATA / "orca242_comb.gcode"))
    good = call("slice.run", model=comb, compare_to="none")
    assert good.data["layers"] == 30
    fake(gcode=str(DATA / "orca242_comb_dropout.gcode"))
    with pytest.raises(CadError) as info:
        call("slice.run", model=comb, compare_to="none")
    assert info.value.code == "E_SLICE_FILL_GUARD" and "z 3 mm" in info.value.msg


def test_slice_reports_actual_coverage_and_kept_bytes(fake: Any, ws: Any) -> None:
    import csv
    import hashlib

    from cad_for_ai.testing import call

    fake(gcode=str(DATA / "orca242_comb.gcode"))
    model = _comb()
    trial = call("slice.run", model=model, compare_to="none", min_fill_layers=1)
    assert trial.verdict == "pass"
    path = ws.root / trial.files["gcode"]
    assert trial.data["gcode_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    with (ws.root / trial.files["per_layer"]).open(encoding="ascii", newline="") as stream:
        rows = list(csv.DictReader(stream))
    compared = [row for row in rows if row["judged"] == "1"]
    plain = [row for row in compared if not row["reason"]]
    assert trial.data["fill_layers_total"] == len(rows) == 30
    assert trial.data["fill_layers_excluded"] == len(rows) - len(compared)
    assert trial.data["fill_layers_compared"] == len(compared)
    assert trial.data["fill_layers_in_minimum"] == len(plain) > 0
    assert trial.data["fill_missing_layers"] == 0
    assert trial.data["fill_min_ratio"] == pytest.approx(min(float(row["ratio"]) for row in plain), abs=1e-6)


def test_comparison_catches_the_dropout(ws: Any) -> None:
    """gcode.compare of the good recorded slice (a) and the dropout (b) counts at least the 2 layers that lost
    solid infill and fails its check."""
    from cad_for_ai.testing import call, envelope

    a = call("gcode.read", path=str(DATA / "orca242_comb.gcode"))
    b = call("gcode.read", path=str(DATA / "orca242_comb_dropout.gcode"))
    env = envelope("gcode.compare", a=a.models["out"], b=b.models["out"])
    assert env["data"]["solid_fill_short_layers"] >= 2 and env["verdict"] == "fail"
