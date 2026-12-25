"""Print layout checks use the actual projected parts and full-precision placement matrices."""

import math

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai import call as envelope
from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.plate import Bed, inspect_plate, plate_bed
from cad_for_ai.lib.prep.plate import build_plate, edit_settings
from cad_for_ai.testing import call, fixture_model

BOX = "fixture:box:x_mm=40,y_mm=10,z_mm=3"


def test_manual_plate():
    result = call(
        "print.plate",
        models={"left": "fixture:cube", "right": "fixture:cube"},
        placements={"left": {"at_mm": [20, 20]}, "right": {"at_mm": [35, 20]}},
    )
    assert result.data["ready"] and result.checks[0].status == "pass"
    assert result.data["min_gap_mm"] == pytest.approx(5)
    assert result.data["min_edge_mm"] == pytest.approx(15)
    assert result.data["issues"]["rows"] == []
    layout = inspect_plate(result.models["out"])
    assert layout.positions["left"]["min_mm"] == pytest.approx([15, 15, 0])
    assert layout.positions["right"]["max_mm"] == pytest.approx([40, 25, 10])
    assert layout.combined().volume_mm3() == pytest.approx(2000)
    # A wider brim must be checked at output even when geometry checks passed at edit time.
    with pytest.raises(CadError, match="apart"):
        inspect_plate(result.models["out"], brim_mm=3).require_ready()
    with pytest.raises(CadError, match="differ"):
        inspect_plate(result.models["out"], bed_mm=[200, 200, 250])


def test_auto_turn_and_face_down():
    down = call("print.plate", models={"bar": BOX}, placements={"bar": {"face": "box.side[+x]"}}, rotate=False)
    assert down.data["min_gap_mm"] is None
    assert down.data["placed"]["rows"][0][3] == pytest.approx([3, 10, 40])
    plate = down.models["out"]
    assert plate.placements["bar"][:3, 0] == pytest.approx([0, 0, -1])
    expected = inspect_plate(plate)
    restored, actual = build_plate({"bar": plate.part_model("bar")}, edit_settings(expected), plate_bed(plate))
    assert np.allclose(restored.placements["bar"], plate.placements["bar"])
    assert actual.min_edge_mm == pytest.approx(expected.min_edge_mm)
    # A 50 x 20 physical plate allows one turn for this long bar.
    rotated = call(
        "print.plate",
        models={"bar": BOX},
        placements={"bar": {"rotate_deg": [0, 0, 90]}},
        bed_mm=[50, 20, 10],
        edge_mm=5,
    )
    assert rotated.data["placed"]["rows"][0][3] == pytest.approx([40, 10, 3])
    assert rotated.data["min_edge_mm"] == pytest.approx(5)
    assert not envelope(
        "print.plate",
        models={"bar": BOX},
        placements={"bar": {"rotate_deg": [0, 0, 90]}},
        bed_mm=[50, 20, 10],
        edge_mm=5,
        rotate=False,
    ).ok


@pytest.mark.brep
def test_face_down_with_the_part_in_front(ws):
    """The face may carry the name of its model, as the viewer gives it; one of another model is refused."""
    for kernel in ("brep", "mesh"):
        ws.save(fixture_model("box", x_mm=40, y_mm=24, z_mm=10, kernel=kernel)[0], kernel, op="test", result=None)
        for face, size in (("side[+x]", [24, 10, 40]), ("side[-y]", [40, 10, 24]), ("top", [40, 24, 10])):
            made = [
                call("print.plate", models={"a": kernel}, placements={"a": {"face": f"{front}box.{face}"}})
                for front in ("", f"{kernel}::", f"{kernel}@v1::")
            ]
            turns = [r.models["out"].placements["a"] for r in made]
            assert np.array_equal(turns[0], turns[1]) and np.array_equal(turns[0], turns[2])
            assert made[1].data["placed"]["rows"][0][3] == pytest.approx(size)
    ws.save(call("asm.create", parts={"foot": "brep", "lid": "mesh"}).models["out"], "rig", op="test", result=None)

    def laid(face: str) -> object:
        made = call("print.plate", models={"a": "rig"}, placements={"a": {"part": "lid", "face": face}})
        return made.data["placed"]["rows"][0][3]

    # the face of a part of an assembly, as every other operation takes it, and as the refusal of its model advises
    with pytest.raises(CadError) as info:
        laid("mesh::box.side[+x]")
    advised = str(info.value.fix).rsplit(" ", 1)[1]
    assert (info.value.code, advised) == ("E_PARAM_CONFLICT", "lid/box.side[+x]")
    assert laid(advised) == laid("rig::lid/box.side[+x]") == laid("box.side[+x]") == [24, 10, 40]
    for other in ("foot/box.top", "rig::foot/box.top"):
        with pytest.raises(CadError, match="foot/box.top is on another part than lid"):
            laid(other)
    with pytest.raises(CadError) as info:
        call("print.plate", models={"a": "brep"}, placements={"a": {"face": "mesh::box.top"}})
    assert (info.value.code, info.value.param) == ("E_PARAM_CONFLICT", "placements")
    assert "mesh@v1" in info.value.msg and "brep@v1" in info.value.msg


def test_actual_footprints():
    # A small pin in the centre of a ring has overlapping bounding boxes but no material overlap.
    ring = m3d.Manifold.cylinder(4, 20, quality=96, center=True) - m3d.Manifold.cylinder(8, 12, quality=96, center=True)
    pin = m3d.Manifold.cylinder(4, 5, quality=96, center=True)
    models = {k: MeshModel.from_manifold(m, feature=k) for k, m in (("ring", ring), ("pin", pin))}
    parts = {k: {"at_mm": [110, 110]} for k in models}
    res = call("print.plate", models=models, placements=parts)
    assert res.data["ready"]
    assert res.data["min_gap_mm"] == pytest.approx(7 * math.cos(math.pi / 96), abs=1e-5)
    parts["pin"]["at_mm"] = [120, 110]
    conflict = call("print.plate", models=models, placements=parts)
    assert conflict.data["ready"] is False
    assert conflict.data["issues"]["rows"][0][0] == "overlap"
    assert conflict.data["issues"]["rows"][0][3] > 0


@pytest.mark.parametrize(("sep", "code"), [(5, "overlap"), (10, "touch"), (14.99, "gap"), (15, None)])
def test_collisions(sep, code):
    result = envelope(
        "print.plate",
        models={"a": "fixture:cube", "b": "fixture:cube"},
        placements={"a": {"at_mm": [20, 20]}, "b": {"at_mm": [20 + sep, 20]}},
    )
    assert result.ok
    assert result.verdict == ("fail" if code else "pass")
    assert result.data["min_gap_mm"] == pytest.approx(max(0, sep - 10))
    if code:
        assert result.data["issues"]["rows"][0][:2] == [code, ["a", "b"]]
        with pytest.raises(CadError):
            inspect_plate(result.model()).combined()


def test_bounds_and_actual_height():
    r = call(
        "print.plate",
        models={"a": "fixture:cube", "b": BOX},
        bed_mm=[100, 90, 35],
        placements={"a": {"at_mm": [4, 50]}, "b": {"rotate_deg": [0, 90, 0], "at_mm": [97, 40]}},
    )
    assert {row[0] for row in r.data["issues"]["rows"]} == {"outside", "height", "edge"}
    assert r.data["min_edge_mm"] == pytest.approx(-1)
    assert not r.data["ready"]


def test_assembly_parts_use_local_geometry():
    rig = call(
        "asm.create",
        parts={"shaft": BOX, "stop": "fixture:cube"},
        placements={"shaft": [[1, 0, 0, 13], [0, 0, -1, 22], [0, 1, 0, 9], [0, 0, 0, 1]]},
    ).models["out"]
    original = rig.version_hash()
    res = call(
        "print.plate", models={"s": rig, "copy": rig}, placements={"s": {"part": "shaft"}, "copy": {"part": "shaft"}}
    )
    assert res.data["ready"]
    assert all(r[3] == pytest.approx([40, 10, 3]) for r in res.data["placed"]["rows"])
    assert rig.version_hash() == original and rig.placements["shaft"][0, 3] == 13
    assert not envelope("print.plate", models={"s": rig}).ok


def test_contact_rechecked_on_saved_layout():
    plate = call("print.plate", models={"item": "fixture:cube"}).models["out"]
    m = plate.placements["item"].copy()
    m[2, 3] += 1
    assert inspect_plate(plate.evolve(placements={"item": m})).issues[0]["kind"] == "contact"
    m[0, 0] = 0.1
    with pytest.raises(CadError, match="rigid"):
        inspect_plate(plate.evolve(placements={"item": m}))


@pytest.mark.parametrize(
    "options",
    [
        {"models": {}},
        {"models": {"bad/name": BOX}},
        {"placements": {"other": {}}},
        {"placements": {"a": {"at_mm": [0, 0]}}},
        {"placements": {"a": {"part": "x"}}},
        {"placements": {"a": {"rotate_deg": [1, 2]}}},
        {"placements": {"a": {"ignored": True}}},
        {"placements": {"a": {"rotate_deg": [False, 0, 0]}}},
        {"placements": {"a": {"face": "box.top", "rotate_deg": [1, 0, 0]}}},
        {"bed_mm": [100, 120]},
        {"edge_mm": 110},
        {"gap_mm": -5},
        {"bed_mm": [45, 15, 10]},
    ],
)
def test_bad_inputs(options):
    result = envelope("print.plate", **{"models": {"a": BOX, "b": BOX}, **options})
    assert not result.ok and result.error.code.startswith("E_PARAM_"), result


def test_transformed_arrays_round_trip():
    for angles in ([30, 40, -23], [12, 90, -172], [-45, -90, 26], [90, 15, 15]):
        original = call("print.plate", models={"a": BOX}, placements={"a": {"at_mm": [25, 30], "rotate_deg": angles}})
        plate = original.models["out"]
        r1 = inspect_plate(plate)
        copy, r2 = build_plate({"a": plate.part_model("a")}, edit_settings(r1), Bed.create([220, 220, 250], 5, 2.5))
        assert np.allclose(plate.placements["a"], copy.placements["a"], atol=1e-8, rtol=0)
        assert r1.min_edge_mm == pytest.approx(r2.min_edge_mm, abs=1e-7)
