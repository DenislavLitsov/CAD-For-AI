"""gcode.stats acceptance: time, travel, retractions, z hops, layers and per-feature figures of known G-code."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.ops.gcode import read as _read  # noqa: F401 - registers gcode.read and the toolpath fixtures
from cad_for_ai.ops.gcode import stats as _stats  # noqa: F401 - registers gcode.stats
from cad_for_ai.testing import call

AREA_175 = math.pi * 1.75**2 / 4.0

KNOWN = """; filament_diameter = 1.75
M83
;LAYER_CHANGE
;HEIGHT:0.2
G1 Z0.2 F600
G1 X10 Y0 F6000
;TYPE:Outer wall
G1 X20 Y0 E0.5 F1200
G1 E-0.8 F2400
G1 Z0.6 F600
G1 X20 Y10 F6000
G1 Z0.2 F600
G1 E0.8 F2400
;TYPE:Inner wall
G1 X10 Y10 E0.5 F1200
;LAYER_CHANGE
;HEIGHT:0.2
G1 Z0.4 F600
;TYPE:Sparse infill
G1 X0 Y10 E0.5 F1200
"""


def _rows(res: object) -> dict[str, list[float]]:
    table = res.data["features"]  # type: ignore[attr-defined]
    return {row[0]: row[1:] for row in table["rows"]}


def test_box_stats_are_exact() -> None:
    """Hand-written G-code: travel 0.2 + 10 + 0.4 + 10 + 0.4 + 0.2 = 21.2 mm; one retraction; one z hop (0.2 ->
    0.6 -> 0.2); 2 layers; each extruding feature 10 mm at 20 mm/s = 0.5 s and 0.5 mm of filament = 0.5 pi
    0.875^2 mm3; time = travel 0.02 + 0.1 + 0.04 + 0.1 + 0.04 + 0.02 + E moves 0.02 + 0.02 + 3 x 0.5 = 1.86 s."""
    tp = call("gcode.read", content=KNOWN).models["out"]
    res = call("gcode.stats", toolpath=tp)
    assert res.data["travel_m"] == pytest.approx(0.0212, abs=1e-12)
    assert res.data["retractions"] == 1 and res.data["z_hops"] == 1 and res.data["layers"] == 2
    assert res.data["time_s"] == pytest.approx(1.86, abs=1e-9)
    rows = _rows(res)
    for name in ("outer_wall", "inner_wall", "sparse_infill"):
        vol, length_m, time_s = rows[name]
        assert vol == pytest.approx(0.5 * AREA_175) and length_m == pytest.approx(0.01) and time_s == pytest.approx(0.5)
    assert rows["travel"][1] == pytest.approx(0.0212)


def test_retractions_and_z_hops() -> None:
    """The pillars fixture retracts once per pillar per layer: 4 x 150 = 600, no hops; firmware retraction (G10)
    counts once per G10."""
    res = call("gcode.stats", toolpath="fixture:gcode_pillars:variant=a")
    assert res.data["retractions"] == 600 and res.data["z_hops"] == 0 and res.data["layers"] == 150
    tp = call("gcode.read", content="M83\nG1 X1 E0.1\nG10\nG1 X5\nG11\nG1 X6 E0.1\nG10\nG11\n").models["out"]
    assert call("gcode.stats", toolpath=tp).data["retractions"] == 2


def test_feature_volumes_add_up() -> None:
    """Per-feature volumes add up to gcode.read's extruded_mm3 (every extrusion row is in one feature)."""
    read = call("gcode.read", content=KNOWN)
    res = call("gcode.stats", toolpath=read.models["out"])
    total = sum(v[0] for v in _rows(res).values())
    assert total == pytest.approx(read.data["extruded_mm3"]) == pytest.approx(1.5 * AREA_175)
