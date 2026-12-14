"""Integration (after the merge, live OrcaSlicer 2.4.2): slice.run end to end with the real gcode.read, gcode.fill
and gcode.compare (section 8.12). Skipped without OrcaSlicer 2.4.2."""

from __future__ import annotations

from typing import Any

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.slicer]


def _need_orca_242() -> None:
    from cad_for_ai.core.registry import requirement_missing
    from cad_for_ai.testing import call

    try:
        missing = requirement_missing("tool:orca")
    except Exception as exc:  # noqa: BLE001 - the adapter is not registered in this tree
        missing = str(exc)
    if missing:
        pytest.skip(f"OrcaSlicer not available: {missing}")
    version = call("slice.detect", slicer="orca").data["slicers"]["rows"][0][2]
    if version != "2.4.2":
        pytest.skip(f"OrcaSlicer {version} is installed; these expectations were measured with 2.4.2")


def test_cube_layers_volume_and_determinism(ws: Any) -> None:
    """A 20 mm cube at 0.2 mm layers: 20 / 0.2 = 100 layers; at 100 % infill the extruded volume is within 5 % of
    the cube's 20^3 = 8000 mm3; runs=2 hashes the same normalised G-code (deterministic)."""
    _need_orca_242()
    from cad_for_ai.testing import call

    res = call(
        "slice.run",
        model="fixture:cube:size_mm=20",
        overrides={"sparse_infill_density": "100%"},
        runs=2,
        compare_to="none",
    )
    assert res.data["layers"] == 100
    assert res.data["filament_mm3"] == pytest.approx(8000.0, rel=0.05)
    assert res.data["deterministic"] is True
    assert res.data["slicer_version"] == "2.4.2"
    assert abs(res.data["placement_offset_mm"][0]) < 0.1 and abs(res.data["placement_offset_mm"][1]) < 0.1


def test_second_slice_of_a_moved_model_compares(ws: Any) -> None:
    """The second slice of the cube, moved 20 mm on the plate, is compared with the first by the real
    gcode.compare: compared_to names the first result, its gcode.* checks are folded in and its key changes join
    the summary."""
    _need_orca_242()
    from cad_for_ai.testing import envelope

    first = envelope("slice.run", model="fixture:cube:size_mm=20")
    second = envelope("slice.run", model="fixture:cube:size_mm=20", at_mm=[90, 90])
    assert first["ok"] and second["ok"]
    assert second["data"]["compared_to"] == first["id"]
    assert any(str(row[0]).startswith("gcode.") for row in (second.get("checks") or {}).get("rows", []))
    assert "vs last:" in second["summary"]


def test_small_solid_parts_pass_the_fill_guard(ws: Any) -> None:
    """Correct slices of small solid parts pass the fill guard: a 5.6 mm round neck (r 2.8, 10 mm tall) and the
    3 mm ribs of a comb at 100 % infill read about 0.957 and 0.954 of their sections (OrcaSlicer 2.4.2: bead edges
    lose about 0.06 mm of width along every outline), above their predictions 0.98 x (1 - 0.1125 P / A) = 0.901
    (P / A = 2 / 2.8) and 0.884 (P / A = 78 / 90)."""
    _need_orca_242()
    import manifold3d as m3d

    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.testing import call

    full = {"sparse_infill_density": "100%"}
    neck = call("slice.run", model="fixture:cylinder:r_mm=2.8,h_mm=10", overrides=full, compare_to="none")
    assert neck.data["layers"] == 50
    base = m3d.Manifold.cube((30, 14, 1.2))
    ribs = [m3d.Manifold.cube((3, 10, 6)).translate((3 + 10 * k, 2, 0)) for k in range(3)]
    comb = MeshModel.from_manifold(m3d.Manifold.batch_boolean([base, *ribs], m3d.OpType.Add), feature="comb")
    assert call("slice.run", model=comb, overrides=full, compare_to="none").data["layers"] == 30


def test_sharp_tip_registers_within_accuracy(ws: Any) -> None:
    """An exactly placed wedge with a 15 mm base and a 20 deg tip: OrcaSlicer stops the wall short of the tip, which
    moved the walls' bounding-box centre 0.41 mm; the registration ignores the tip side (its inset, 0.21 / sin 10
    deg = 1.21 mm, exceeds one line width) and reads the placement within 0.1 mm (the declared accuracy)."""
    _need_orca_242()
    import math

    import manifold3d as m3d

    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.testing import call

    tip = 7.5 / math.tan(math.radians(10))
    wedge = MeshModel.from_manifold(
        m3d.Manifold.extrude(m3d.CrossSection([[(0, -7.5), (tip, 0), (0, 7.5)]]), 4), feature="wedge"
    )
    res = call("slice.run", model=wedge, compare_to="none")
    assert abs(res.data["placement_offset_mm"][0]) < 0.1 and abs(res.data["placement_offset_mm"][1]) < 0.1


def test_raft_under_the_model(ws: Any) -> None:
    """A 6-layer raft lifts the cube's layers by about 1.8 mm: the toolpath's top lies that much above the model's,
    which is the raft's height, not a moved part (no E_TOOL_SUSPECT), and the fill guard maps the object layers to
    the model's from the first one up; the 6 raft layers add to the 100 of the 20 mm cube."""
    _need_orca_242()
    from cad_for_ai.testing import call

    res = call("slice.run", model="fixture:cube:size_mm=20", overrides={"raft_layers": 6}, compare_to="none")
    assert res.data["layers"] == 106
    assert abs(res.data["placement_offset_mm"][0]) < 0.1 and abs(res.data["placement_offset_mm"][1]) < 0.1


def test_two_models_on_one_plate(ws: Any) -> None:
    """Two cubes placed by the real print.arrange slice as two objects on one plate: the objects table has both, and
    the toolpath stays inside the union of the placed models (else E_TOOL_SUSPECT)."""
    _need_orca_242()
    from cad_for_ai.testing import call

    res = call("slice.run", model=["fixture:cube", "fixture:cube:size_mm=15"], compare_to="none")
    assert len(res.data["objects"]["rows"]) == 2
    assert res.data["layers"] == 75
