"""Acceptance tests of print.arrange (section 8.6)."""

from __future__ import annotations

import itertools
from typing import Any

import manifold3d
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.model import Intent
from cad_for_ai.testing import approx, call, envelope, profile

BLOCK = "fixture:box:x_mm=50,y_mm=50,z_mm=10"


def _rows(res: object) -> list[dict]:
    table = res.data["placed"]  # type: ignore[attr-defined]
    return [dict(zip(table["cols"], row)) for row in table["rows"]]


def _placed_parts(res: object) -> list[manifold3d.Manifold]:
    """Every part of every plate assembly, moved by its placement."""
    out = []
    for role, asm in res.models.items():  # type: ignore[attr-defined]
        assert role.startswith("plate")
        for name in asm.parts:
            m4 = np.asarray(asm.placements[name])[:3, :]
            out.append(asm.part_model(name).manifold.transform(m4))
    return out


def test_four_blocks_one_plate() -> None:
    """Four 50 x 50 x 10 blocks on the generic 220 x 220 bed with gap 5 fit one shelf (4 x 50 + 3 x 5 = 215 <= 220 -
    2 x 2.5, the bed less half a gap at each edge):
    plates 1, utilisation_ratio = 4 x 2500 / 220^2 = 0.2066, every pair of placed blocks at least 5 mm apart (kernel
    min_gap), all on the bed (x, y within 0..220, lowest points at z = 0)."""
    res = call("print.arrange", models=[BLOCK] * 4, gap_mm=5)
    assert res.data["plates"] == 1
    assert res.data["utilisation_ratio"] == approx(4 * 2500 / 220**2, rel=1e-9)
    assert round(res.data["utilisation_ratio"], 4) == 0.2066
    parts = _placed_parts(res)
    assert len(parts) == 4
    for a, b in itertools.combinations(parts, 2):
        assert a.min_gap(b, 10.0) >= 5.0 - 1e-9
    for p in parts:
        x0, y0, z0, x1, y1, _ = p.bounding_box()
        assert x0 >= -1e-9 and y0 >= -1e-9 and x1 <= 220 + 1e-9 and y1 <= 220 + 1e-9 and z0 == approx(0.0, abs=1e-12)
    rows = _rows(res)
    assert [r["model"] for r in rows] == ["box", "box_2", "box_3", "box_4"] and {r["plate"] for r in rows} == {1}


def test_second_plate_and_turns() -> None:
    """Three 150 x 100 blocks: two shelves of 100 + 5 + 100 = 205 fill the first plate, the third opens plate 2
    (utilisation 3 x 15000 / (2 x 220^2)); a 30 x 200 bar goes in turned 90 deg (the lower shelf) and its footprint
    then spans 200 along x; with rotate=false it stays at 0 deg."""
    big = "fixture:box:x_mm=150,y_mm=100,z_mm=10"
    res = call("print.arrange", models=[big] * 3)
    assert res.data["plates"] == 2 and sorted(res.models) == ["plate1", "plate2"]
    assert [r["plate"] for r in _rows(res)] == [1, 1, 2]
    assert res.data["utilisation_ratio"] == approx(3 * 15000 / (2 * 220**2))
    turned = call("print.arrange", models=["fixture:box:x_mm=30,y_mm=200,z_mm=10"])
    assert _rows(turned)[0]["rotation_deg"] == 90.0
    (part,) = _placed_parts(turned)
    x0, y0, _, x1, y1, _ = part.bounding_box()
    assert (x1 - x0, y1 - y0) == (approx(200.0), approx(30.0))
    fixed = call("print.arrange", models=["fixture:box:x_mm=30,y_mm=200,z_mm=10"], rotate=False)
    assert _rows(fixed)[0]["rotation_deg"] == 0.0


def test_parts_keep_half_a_gap_from_the_bed_edges() -> None:
    """Shelves fill the bed less gap_mm / 2 on every side: 40 boxes 10 + i by 20 + i mm (gap 5) all lie at least 2.5
    mm inside the 220 x 220 bed and at least 5 mm from each other; a 218 x 50 plate fits the bed but not inside the
    margin, so it gets a plate of its own, centred (x 1 .. 219)."""
    boxes = [f"fixture:box:x_mm={10 + i},y_mm={20 + i},z_mm=5" for i in range(40)]
    res = call("print.arrange", models=boxes, gap_mm=5)
    by_plate: dict[str, list[manifold3d.Manifold]] = {}
    for role, asm in res.models.items():
        for name in asm.parts:
            m4 = np.asarray(asm.placements[name])[:3, :]
            by_plate.setdefault(role, []).append(asm.part_model(name).manifold.transform(m4))
    for parts in by_plate.values():
        for p in parts:
            x0, y0, _, x1, y1, _ = p.bounding_box()
            assert min(x0, y0) >= 2.5 - 1e-9 and max(x1, y1) <= 217.5 + 1e-9
        for a, b in itertools.combinations(parts, 2):
            assert a.min_gap(b, 6.0) >= 5.0 - 1e-9
    wide = call("print.arrange", models=["fixture:box:x_mm=218,y_mm=50,z_mm=5", "fixture:cube"], gap_mm=5)
    rows = _rows(wide)
    assert wide.data["plates"] == 2 and rows[0]["plate"] != rows[1]["plate"]
    assert (rows[0]["x_mm"], rows[0]["y_mm"]) == (approx(110.0), approx(110.0))


def test_turned_part_is_aligned() -> None:
    """A 60 x 20 x 10 block turned 30 deg about z is first turned back by -30 deg (its minimum-area rectangle), so it
    takes 60 x 20 on the plate, centred on the bed (110, 110)."""
    block = manifold3d.Manifold.cube((60.0, 20.0, 10.0), center=True).rotate((0.0, 0.0, 30.0))
    model = MeshModel.from_manifold(block, feature="block", roles_by_normal=True)
    res = call("print.arrange", models=[model])
    row = _rows(res)[0]
    assert row["rotation_deg"] == approx(-30.0, abs=1e-9) and (row["x_mm"], row["y_mm"]) == (
        approx(110.0),
        approx(110.0),
    )
    (part,) = _placed_parts(res)
    x0, y0, _, x1, y1, _ = part.bounding_box()
    assert (x1 - x0, y1 - y0) == (approx(60.0), approx(20.0))


def test_plate_assemblies_and_intents() -> None:
    """Each plate is an assembly of the placed parts (placements put the lowest point on z = 0); a part's intent is
    lifted with a part-qualified target (part/target), so it still resolves without a loss warning."""
    cube = MeshModel.from_manifold(manifold3d.Manifold.cube((10.0, 10.0, 10.0)), feature="cube", roles_by_normal=True)
    tagged = cube.evolve(intents=(Intent("top_wall", "min_wall", ("cube.top",), {"min_mm": 1.0}),))
    env = envelope("print.arrange", models=[tagged, "fixture:cube"], detail="normal")
    assert env["ok"] and "intent lost" not in env["summary"]
    assert not any(w["code"] == "W_INTENT_LOST" for w in env.get("warn", []))
    res = call("print.arrange", models=[tagged, "fixture:cube"])
    asm = res.models["plate1"]
    assert asm.kind == "asm" and sorted(asm.parts) == ["cube", "part1"]
    (lifted,) = asm.intents
    assert lifted.targets == ("part1/cube.top",)
    for name in asm.parts:
        lo, _ = asm.part_model(name).transform(asm.placements[name]).bbox()
        assert lo[2] == approx(0.0, abs=1e-12)


def test_too_large_part() -> None:
    """Negative controls: a 300 x 300 plate does not fit the 220 bed (E_PARAM_RANGE on models); a 30 x 240 bar on a
    250 x 220 bed fits only turned: with rotate=false the retry is rotate=true. The repaired call passes."""
    with pytest.raises(CadError) as info:
        call("print.arrange", models=["fixture:box:x_mm=300,y_mm=300,z_mm=5"])
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "models"
    with profile("printer", "wide", {"inherits": "fdm_generic_0.4", "bed_mm": [250, 220, 250]}) as printer:
        with pytest.raises(CadError) as info:
            call("print.arrange", models=["fixture:box:x_mm=30,y_mm=240,z_mm=5"], printer=printer, rotate=False)
        assert info.value.retry == {"rotate": True} and "only turned 90 deg" in info.value.msg
        ok = call("print.arrange", models=["fixture:box:x_mm=30,y_mm=240,z_mm=5"], printer=printer)
        assert _rows(ok)[0]["rotation_deg"] == 90.0


SAVED = {"leg": (20.0, 20.0, 30.0), "leg_2": (40.0, 10.0, 8.0), "cube_2": (3.0, 4.0, 5.0)}


def _save(ws: Any, name: str, *size: float) -> float:
    """A saved box model `name`; its volume."""
    ws.save(MeshModel.from_manifold(manifold3d.Manifold.cube(size), feature="box"), name, op="test", result=None)
    return size[0] * size[1] * size[2]


@pytest.mark.parametrize(
    ("models", "names"),
    [
        (["leg", "leg", "leg_2"], ["leg", "leg_3", "leg_2"]),  # the model leg_2 keeps its name
        (["leg_2", "leg", "leg"], ["leg_2", "leg", "leg_3"]),
        (["leg@v1", "leg_2@v1", "leg@v1", "leg_2@v1"], ["leg", "leg_2", "leg_3", "leg_2_2"]),
        (["leg", "leg", "leg"], ["leg", "leg_2", "leg_3"]),
        (["fixture:cube", "fixture:cube", "cube_2", "leg"], ["cube", "cube_3", "cube_2", "leg"]),
    ],
)
def test_every_model_is_on_a_plate(ws: Any, models: list[str], names: list[str]) -> None:
    """A repeated name is counted up to a free one, so no part replaces another of the same name: the saved plates hold
    one part per model and the summed volume of the models (leg 12000 mm3, leg_2 3200, cube 1000, cube_2 60), and the
    rows name exactly the parts of the assemblies."""
    volume = {name: _save(ws, name, *size) for name, size in SAVED.items()}
    want = sum(volume.get(m.split("@")[0], 1000.0) for m in models)
    res = call("print.arrange", models=models)
    assert [r["model"] for r in _rows(res)] == names
    assert sorted(n for asm in res.models.values() for n in asm.parts) == sorted(names)
    assert sum(p.volume() for p in _placed_parts(res)) == approx(want)


def test_given_names_win_over_made_up_ones() -> None:
    """A model without a name becomes part<k>, unless another model of the call is called so."""
    from cad_for_ai.ops.print.arrange import _part_names

    bare = MeshModel.from_manifold(manifold3d.Manifold.cube((10.0, 10.0, 10.0)), feature="cube")
    assert _part_names([bare, "part1", bare, "part3@v2", "part1"]) == [
        "part1_2",
        "part1",
        "part3_2",
        "part3",
        "part1_3",
    ]
    assert _part_names([bare, bare, "box"]) == ["part1", "part2", "box"]


def test_a_lost_part_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Should two parts of a plate ever get one name again, the call fails instead of saving a plate without one."""
    from cad_for_ai.ops.print import arrange as op

    monkeypatch.setattr(op, "_part_names", lambda models: ["leg"] * len(models))
    with pytest.raises(CadError) as info:
        call("print.arrange", models=["fixture:cube", "fixture:cube:size_mm=20"], gap_mm=3)
    assert info.value.code == "E_INTERNAL" and "1 of 2 models" in info.value.msg


def _gusset(a: float, b: float, cut: float) -> manifold3d.Manifold:
    """A triangular shelf bracket with legs a along x and b along y, its inner corner cut by `cut`, 6 mm thick."""
    outline = manifold3d.CrossSection([[(cut, 0.0), (a, 0.0), (0.0, b), (0.0, cut)]])
    return manifold3d.Manifold.extrude(outline, 6.0)


@pytest.mark.parametrize("rotate", [True, False])
@pytest.mark.parametrize(("a", "b", "cut"), [(200.0, 150.0, 5.0), (170.0, 170.0, 8.0), (160.0, 160.0, 6.0)])
def test_part_that_fits_as_given_is_placed(a: float, b: float, cut: float, rotate: bool) -> None:
    """The smallest rectangle of a bracket with a cut inner corner lies along its slanted side, which is longer than the
    220 mm bed (250, 240, 226 mm). Along its legs the bracket is a x b and fits: it is placed that way with the cube
    beside it, also when it comes turned by 8 deg."""
    part = MeshModel.from_manifold(_gusset(a, b, cut), feature="gusset")
    assert envelope("print.place", model=part)["verdict"] == "pass"
    tilted = MeshModel.from_manifold(_gusset(a, b, cut).rotate((0, 0, 8)), feature="gusset")
    for model, turn in ((part, 0.0), (tilted, -8.0)):
        res = call("print.arrange", models=[model, "fixture:cube"], rotate=rotate)
        row, cube = _rows(res)
        assert (row["rotation_deg"], row["plate"], cube["plate"]) == (approx(turn, abs=1e-6), 1, 1)
        x0, y0, z0, x1, y1, _ = _placed_parts(res)[0].bounding_box()
        assert (x1 - x0, y1 - y0, z0) == (approx(a), approx(b), approx(0.0, abs=1e-9))
        assert min(x0, y0) >= 2.5 - 1e-9 and max(x1, y1) <= 217.5 + 1e-9


def test_a_part_leaves_room_for_others_when_it_can() -> None:
    """Along its slanted side a 180 x 125 bracket is 219.2 mm long: it fits the 220 mm bed but not its margin of 2.5 mm,
    so it would need a plate of its own. Along its legs it shares the plate with a cube."""
    part = MeshModel.from_manifold(_gusset(180.0, 125.0, 5.0), feature="gusset")
    res = call("print.arrange", models=[part, "fixture:cube"])
    assert res.data["plates"] == 1 and _rows(res)[0]["rotation_deg"] == 0.0
    parts = _placed_parts(res)
    assert parts[0].min_gap(parts[1], 6.0) >= 5.0 - 1e-9
    for p in parts:
        x0, y0, _, x1, y1, _ = p.bounding_box()
        assert min(x0, y0) >= 2.5 - 1e-9 and max(x1, y1) <= 217.5 + 1e-9


def test_part_that_fits_only_at_an_angle_is_turned() -> None:
    """A 300 x 40 bar on a 250 x 250 bed fits from 42 deg on (300 cos 42 + 40 sin 42 = 249.7). At 44 deg, 243.6 x 237.2,
    it also keeps half of the 5 mm gap to the edges, so it is placed at that turn and the block gets another plate. With
    a 20 mm gap no turn keeps 10 mm to the edges: the first one that fits the bed. rotate=false tries no such turn and
    says how to allow it."""
    bar = "fixture:box:x_mm=300,y_mm=40,z_mm=5"
    with profile("printer", "bed250", {"inherits": "fdm_generic_0.4", "bed_mm": [250, 250, 250]}) as printer:
        res = call("print.arrange", models=[bar, BLOCK], printer=printer, gap_mm=5)
        rows = _rows(res)
        assert rows[0]["rotation_deg"] == 44.0 and {r["plate"] for r in rows} == {1, 2}
        (placed,) = [p for p in _placed_parts(res) if p.volume() > 50000]
        x0, y0, _, x1, y1, _ = placed.bounding_box()
        assert min(x0, y0) >= 2.5 and max(x1, y1) <= 247.5
        assert _rows(call("print.arrange", models=[bar], printer=printer, gap_mm=20))[0]["rotation_deg"] == 42.0
        with pytest.raises(CadError) as info:
            call("print.arrange", models=[bar], printer=printer, rotate=False)
        assert info.value.param == "rotate" and info.value.retry == {"rotate": True}
        assert "only turned 44 deg" in info.value.msg


def test_random_plates_that_fit_are_placed() -> None:
    """60 random convex plates of 150 .. 214 x 120 .. 214 mm, which all fit the 220 mm bed as given: each one is placed
    and lies inside the bed."""
    rng = np.random.default_rng(3)
    for _ in range(60):
        hull = manifold3d.CrossSection.hull_points(rng.uniform(0, 1, (int(rng.integers(3, 7)), 2)))
        b = hull.bounds()
        size = (float(rng.uniform(150, 214)), float(rng.uniform(120, 214)))
        outline = hull.translate((-b[0], -b[1])).scale((size[0] / (b[2] - b[0]), size[1] / (b[3] - b[1])))
        plate = MeshModel.from_manifold(manifold3d.Manifold.extrude(outline, 4.0), feature="plate")
        x0, y0, _, x1, y1, _ = _placed_parts(call("print.arrange", models=[plate]))[0].bounding_box()
        assert min(x0, y0) >= -1e-6 and max(x1, y1) <= 220.0 + 1e-6
