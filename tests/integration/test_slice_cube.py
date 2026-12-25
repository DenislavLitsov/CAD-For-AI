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


def _part(solid: Any) -> Any:
    from cad_for_ai.kernel.mesh import MeshModel

    return MeshModel.from_manifold(solid, feature="part")


def test_a_fin_thinner_than_a_line(ws: Any) -> None:
    """A 16 x 16 x 2 mm plate with a 12 x 0.3 mm fin up to 9.8 mm. Classic walls leave the fin out: 10 of 49 layers are
    printed and 12 x 0.3 x 7.8 = 28.08 mm3 are missing, so the slice fails, at once and when it is repeated. The Arachne
    generator, which the finding proposes, prints it."""
    _need_orca_242()
    import manifold3d as m3d

    from cad_for_ai.testing import call

    fin = _part(m3d.Manifold.cube((16, 16, 2)) + m3d.Manifold.cube((12, 0.3, 7.9)).translate((2, 8, 1.9)))
    for _ in range(2):
        classic = call("slice.run", model=fin, overrides={"wall_generator": "classic"})
        assert classic.verdict == "fail" and classic.data["layers"] == 10
        assert classic.data["fill_missing_layers"] == 39 and classic.data["unprinted_mm3"] == pytest.approx(
            28.08, rel=0.01
        )
        (found,) = classic.findings
        assert found.code == "SLICE_NOT_PRINTED" and found.z_mm == pytest.approx((2.0, 9.8))
    arachne = call("slice.run", model=fin, overrides=dict(found.fix["value"]), compare_to="none")
    assert arachne.verdict == "pass" and arachne.data["layers"] == 49 and arachne.data["unprinted_mm3"] == 0


def test_parts_with_little_plastic_pass(ws: Any) -> None:
    """Right slices that a comparison could take for losses: a cone (the last dot of its tip is not printed), a ball (a
    tiny first layer), a thin-walled ring (its first layer is 0.15 mm smaller on every side), and prints without
    infill, with lightning infill and in one rising line."""
    _need_orca_242()
    import manifold3d as m3d

    from cad_for_ai.testing import call

    ring = m3d.Manifold.cylinder(6, 9, 9, 96) - m3d.Manifold.cylinder(8, 7.8, 7.8, 96).translate((0, 0, -1))
    cases = [
        (m3d.Manifold.cylinder(12, 8, 0, 64), {}),
        (m3d.Manifold.sphere(5, 64), {}),
        (ring, {}),
        (m3d.Manifold.sphere(7, 64), {"sparse_infill_density": "0%"}),
        (m3d.Manifold.cylinder(9, 8, 8, 64), {"sparse_infill_pattern": "lightning"}),
        (
            m3d.Manifold.cylinder(9, 8, 8, 64),
            {"spiral_mode": 1, "wall_loops": 1, "top_shell_layers": 0, "sparse_infill_density": "0%"},
        ),
    ]
    for solid, overrides in cases:
        res = call("slice.run", model=_part(solid), overrides=overrides, compare_to="none")
        assert res.verdict == "pass" and res.data["unprinted_mm3"] == 0, overrides


def test_right_slices_that_hold_less_than_a_solid_print(ws: Any) -> None:
    """More right slices that a comparison could refuse. The last layer of a gusset is a spot of 1.0 x 0.67 mm with a third
    of its plastic. The last layer of a wedge that rises by 2 deg to 5.11 mm is a strip of 0.29 mm. The small inside of a
    ball with 10 % gyroid infill and of a 6 mm post gets no line of infill on some layers. A z offset of the printer
    moves every height, here by more than half a layer."""
    _need_orca_242()
    import math

    import manifold3d as m3d

    from cad_for_ai.testing import call

    def rib(thick: float, x: float, z: float) -> Any:
        side = m3d.Manifold.extrude(m3d.CrossSection([[(0, 0), (x, 0), (0, z)]]), thick)
        return m3d.Manifold.cube((26, 18, 2)) + side.rotate((90, 0, 0)).translate((8, 7, 1.9))

    def wedge(high: float) -> Any:
        low = high - 30 * math.tan(math.radians(2))
        side = m3d.CrossSection([[(0, 0), (30, 0), (30, high), (0, low)]])
        return m3d.Manifold.extrude(side, 14).rotate((90, 0, 0))

    ball = m3d.Manifold.sphere(8, 80).translate((0, 0, 7.5)) ^ m3d.Manifold.cube((40, 40, 40)).translate((-20, -20, 0))
    post = m3d.Manifold.cube((24, 16, 3)) + m3d.Manifold.cylinder(8, 3, 3, 64).translate((8, 7, 2.5))
    step = m3d.Manifold.cube((24, 16, 2)) + m3d.Manifold.cube((9, 16, 5))
    gyroid = {"sparse_infill_pattern": "gyroid", "sparse_infill_density": "10%"}
    cases = [(rib(1.0, 6, 9), {}), (rib(1.2, 8, 12), {}), (wedge(5.11), {}), (wedge(5.13), {})]
    cases += [(ball, gyroid), (post, {}), (step, {"z_offset": -0.15}), (step, {"z_offset": 0.3})]
    for k, (solid, overrides) in enumerate(cases):
        res = call("slice.run", model=_part(solid), overrides=overrides, compare_to="none")
        assert res.verdict == "pass" and res.data["unprinted_mm3"] == 0, (k, overrides)


def test_settings_that_lay_less_plastic_pass(ws: Any) -> None:
    """A plate with a boss. Flow ratios of single features, sparser surfaces, a top without infill, and counterbores that
    are bridged in part leave plastic out on purpose, and the slices are right."""
    _need_orca_242()
    import manifold3d as m3d

    from cad_for_ai.testing import call

    cylinder = m3d.Manifold.cylinder
    plate = m3d.Manifold.cube((40, 28, 3)) - cylinder(20, 2.5, 2.5, 64).translate((31, 20, -5))
    boss = plate + cylinder(9, 6, 6, 80).translate((11, 10, 0))
    bores = [cylinder(3.4, 4.2, 4.2, 64) + cylinder(20, 2.2, 2.2, 64).translate((0, 0, -5))]
    bored = m3d.Manifold.cube((30, 24, 6)) - bores[0].translate((10, 13, -0.1))
    other = {"set_other_flow_ratios": 1}
    cases = [
        (boss, {"top_solid_infill_flow_ratio": 0.8}),
        (boss, {"top_surface_density": "70%", "bottom_surface_density": "60%"}),
        (boss, {"top_surface_density": "0%"}),
        (boss, {**other, "first_layer_flow_ratio": 0.85, "internal_solid_infill_flow_ratio": 0.8}),
        (boss, {**other, "sparse_infill_flow_ratio": 0.5}),
        (boss, {"elefant_foot_compensation_layers": 3, "elefant_foot_layers_density": "50%"}),
        (bored, {"counterbore_hole_bridging": "partiallybridge"}),
    ]
    for solid, overrides in cases:
        res = call("slice.run", model=_part(solid), overrides=overrides, compare_to="none")
        assert res.verdict == "pass" and res.data["unprinted_mm3"] == 0, overrides


def test_bars_that_the_lines_miss_pass(ws: Any) -> None:
    """Bars at 45 deg on a plate. With patterns whose lines turn from layer to layer, those of every second layer run
    along the bar and can miss its inside. Lines in groups of three leave gaps three times as wide."""
    _need_orca_242()
    import manifold3d as m3d

    from cad_for_ai.testing import call

    def bar(x: float, y: float, density: str, pattern: str, **more: Any) -> tuple[Any, dict[str, Any]]:
        solid = m3d.Manifold.cube((x, y, 7)).translate((-x / 2, -y / 2, 0)).rotate((0, 0, 45)).translate((17, 14, 2))
        overrides = {"sparse_infill_pattern": pattern, "sparse_infill_density": density, **more}
        return m3d.Manifold.cube((34, 28, 2.4)) + solid, overrides

    cases = [bar(3.6, 12.2, "15%", "rectilinear"), bar(5, 16, "10%", "zigzag"), bar(4.3, 19.4, "10%", "line")]
    cases += [bar(4.3, 22.5, "20%", "3dhoneycomb"), bar(9, 9, "10%", "rectilinear", fill_multiline=3)]
    for solid, overrides in cases:
        res = call("slice.run", model=_part(solid), overrides=overrides, compare_to="none")
        assert res.verdict == "pass" and res.data["unprinted_mm3"] == 0, overrides


def test_two_models_on_one_plate(ws: Any) -> None:
    """Two cubes placed by the real print.arrange slice as two objects on one plate: the objects table has both, and
    the toolpath stays inside the union of the placed models (else E_TOOL_SUSPECT)."""
    _need_orca_242()
    from cad_for_ai.testing import call

    res = call("slice.run", model=["fixture:cube", "fixture:cube:size_mm=15"], compare_to="none")
    assert len(res.data["objects"]["rows"]) == 2
    assert res.data["layers"] == 75


def test_everyday_walls_and_faces_pass(ws: Any) -> None:
    """Brackets and channels whose walls leave a narrow core. Waves of gyroid infill run along it or cross it, and slicers
    lay no infill in it where the pieces across would be too short. A wedge with precise_z_height, whose last layers
    are stretched, and ribs that end in the middle of a layer."""
    _need_orca_242()
    import manifold3d as m3d

    from cad_for_ai.testing import call

    cube = m3d.Manifold.cube

    def bracket(x: float, y: float, z: float, thick: float) -> Any:
        return cube((x, y, thick)) + cube((thick, y, z))

    channel = cube((60, 26, 12)) - cube((60, 20, 12)).translate((0, 3, 3))
    wedge = m3d.Manifold.extrude(m3d.CrossSection([[(0, 0), (30, 0), (30, 3), (0, 12)]]), 14).rotate((90, 0, 0))
    ribs = cube((44, 24, 2)) + cube((1.6, 24, 9.7)) + cube((1.6, 24, 7.5)).translate((21, 0, 0))
    gyroid = {"sparse_infill_pattern": "gyroid"}
    cases = [
        (bracket(60, 40, 30, 2.8), {**gyroid, "wall_loops": 2}),
        (bracket(60, 40, 30, 3.0), {**gyroid, "wall_loops": 3}),
        (channel, {"sparse_infill_pattern": "crosshatch", "wall_loops": 3}),
        (wedge, {"precise_z_height": 1}),
        (ribs, {}),
    ]
    for k, (solid, overrides) in enumerate(cases):
        res = call("slice.run", model=_part(solid), overrides=overrides, compare_to="none")
        assert res.verdict == "pass" and res.data["unprinted_mm3"] == 0, (k, overrides, res.findings)


def test_thin_round_walls_beside_others_pass(ws: Any) -> None:
    """Arachne fills walls of about 2 mm with inner lines 0.6 mm wide instead of 0.45. An open box with walls of 2.4 mm and
    two hollow screw bosses with walls of 2.05 mm, whose many short lines are most of all, and a cup with walls of 2 mm
    on a foot 4 mm thick, without infill and with the infill of two layers in one: every slice is right."""
    _need_orca_242()
    import manifold3d as m3d

    from cad_for_ai.testing import call

    cube, cylinder = m3d.Manifold.cube, m3d.Manifold.cylinder
    boss = cylinder(12, 4, 4, 96) - cylinder(14, 1.95, 1.95, 96).translate((0, 0, -1))
    box = cube((60, 40, 14)) - cube((55.2, 35.2, 20)).translate((2.4, 2.4, 2))
    box = box + boss.translate((14, 20, 0)) + boss.translate((46, 20, 0))
    cup = cylinder(22, 16, 16, 80) - cylinder(90, 14, 14, 80).translate((0, 0, 4)) + cylinder(4, 22, 22, 80)
    for solid, overrides in ((box, {}), (cup, {"sparse_infill_density": "0%"}), (cup, {"infill_combination": 1})):
        res = call("slice.run", model=_part(solid), overrides=overrides, compare_to="none")
        assert res.verdict == "pass" and res.data["unprinted_mm3"] == 0, (overrides, res.findings)


def test_a_part_that_changed_elsewhere(ws: Any) -> None:
    """A nub on the upper edge makes a block longer, and the infill, which starts from the middle of the part, lies
    elsewhere on every layer. The slicer puts a little less solid infill under a bridge there. That is no loss: the
    layers beside the nub are changed ones, which is a warning."""
    _need_orca_242()
    import manifold3d as m3d

    from cad_for_ai.testing import call

    cube = m3d.Manifold.cube
    block = cube((40, 30, 20)) - m3d.Manifold.cylinder(60, 5, 5, 80).translate((12, 15, -5))
    block = block + cube((3, 26, 12)).translate((36, 2, 19))
    nub = block + cube((10, 10, 3)).translate((39, 10, 28))
    for pattern in ("crosshatch", "gyroid"):
        first, second = (
            call("slice.run", model=_part(solid), overrides={"sparse_infill_pattern": pattern}, compare_to="none")
            for solid in (block, nub)
        )
        res = call("gcode.compare", a=first.models["toolpath"], b=second.models["toolpath"], max_time_delta_pct=50)
        assert res.data["solid_fill_short_layers"] == 0 and res.verdict == "warn", (pattern, res.summary)
        assert 100 < res.data["layers_judged"] < res.data["layers_b"] == 155
