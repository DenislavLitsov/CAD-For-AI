"""Acceptance tests of view.ascii (section 8.16): full and stepped solids, letters in finding order, sketch and flat
outlines, an assembly at two poses, sections, B-rep input, the 64 x 32 character and 300-token limits, and errors.

Expected values are exact: fixture:box is x -5..5, y -10..10, z 0..30; a top face covers every cell it lies over
and shows at the near end of the ramp ('@'); a face at height h of a ramp 0..H shows SHADES[floor(h / H x 9)].
"""

from __future__ import annotations

import json

import manifold3d as m3d
import pytest

from cad_for_ai.core.errors import CadError, register_finding
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.render import estimate_tokens
from cad_for_ai.core.result import Finding, Result
from cad_for_ai.core.types import MeshIn
from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef
from cad_for_ai.kernel.flat import FlatModel
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.kernel.surface import SurfaceModel
from cad_for_ai.lib.view.ascii import SHADES
from cad_for_ai.testing import call, envelope

register_finding("VIEWTEST_SPOT", unit="mm", doc="a spot found by the view.ascii acceptance test op")
register_finding("VIEWTEST_SPOT_OF_A_LONG_NAMED", unit="mm", doc="a finding code as long as the longest real ones")


@op(
    "x.viewtest.spots",
    version="0.1.0",
    returns={"spots": Metric("count", "spots found")},
    cacheable=False,
    findings=("VIEWTEST_SPOT",),
)
def spots(model: MeshIn) -> Result:
    """Three findings at known places of a model (test op).

    Args:
        model: any solid.
    """
    found = [
        Finding("VIEWTEST_SPOT", "warn", at=(4.0, 9.0, 30.0), size=1.0, ref="box.top"),
        Finding("VIEWTEST_SPOT", "fail", at=(-4.0, -9.0, 30.0), size=0.5),
        Finding("VIEWTEST_SPOT", "warn", at=(4.0, -9.0, 30.0), size=3.0),
    ]
    return Result(data={"spots": 3}, findings=found)


@op(
    "x.viewtest.unplaced",
    version="0.1.0",
    returns={"spots": Metric("count", "spots found")},
    cacheable=False,
    findings=("VIEWTEST_SPOT",),
)
def unplaced(model: MeshIn) -> Result:
    """Three findings, the first (a fail) without a position (test op).

    Args:
        model: any solid.
    """
    found = [
        Finding("VIEWTEST_SPOT", "fail", size=9.0),
        Finding("VIEWTEST_SPOT", "warn", at=(4.0, 9.0, 30.0), size=1.0),
        Finding("VIEWTEST_SPOT", "warn", at=(-4.0, -9.0, 30.0), size=0.5),
    ]
    return Result(data={"spots": 3}, findings=found)


@op(
    "x.viewtest.longcodes",
    version="0.1.0",
    returns={"spots": Metric("count", "spots found")},
    cacheable=False,
    findings=("VIEWTEST_SPOT_OF_A_LONG_NAMED",),
)
def longcodes(model: MeshIn) -> Result:
    """Five findings with 29-character codes and long refs, 10 mm apart (test op).

    Args:
        model: any solid.
    """
    found = [
        Finding(
            "VIEWTEST_SPOT_OF_A_LONG_NAMED",
            "warn",
            at=(-20.0 + 10 * i, 5.0, 10.0),
            size=5.0 - i,
            ref=f"bracket::hole.wall[{i}]",
        )
        for i in range(5)
    ]
    return Result(data={"spots": 5}, findings=found)


def _cells(text: str) -> list[str]:
    return [line.split("|")[1] for line in text.splitlines() if line.count("|") == 2]


def _cell_of(data: dict, x: float, y: float) -> tuple[int, int]:
    """(row, column) of a top-view point, from the header's left and top edges."""
    lines = data["text"].splitlines()
    head = " ".join(lines[:3])
    x0 = float(head.split("x ", 1)[1].split("..", 1)[0])
    y0 = float(head.split("y ", 1)[1].split("..", 1)[0])
    return int((y0 - y) // data["row_mm"]), int((x - x0) // data["col_mm"])


def _box_mesh(lo: tuple[float, float, float], hi: tuple[float, float, float], feature: str) -> MeshModel:
    size = tuple(h - low for low, h in zip(lo, hi))
    return MeshModel.from_manifold(m3d.Manifold.cube(size).translate(lo), feature=feature, roles_by_normal=True)


def test_box_top_view_is_full() -> None:
    """fixture:box from the top: the top face (z 30) covers every cell at the near end '@'; the ramp is z 0..30;
    the grid spans x -5..5 and y 10..-10 exactly (cell edges on pitch multiples); 1 col = 1 mm and 1 row = 2 mm
    (the 0.5 mm pitch would need 20 rows of 29 bytes, more than the text budget)."""
    data = call("view.ascii", model="fixture:box", view="top", width=40).data
    cells = _cells(data["text"])
    assert cells and all(set(row) == {"@"} for row in cells)
    assert data["depth_range_mm"] == [0.0, 30.0]
    assert (data["col_mm"], data["row_mm"]) == (1.0, 2.0)
    assert len(cells[0]) * data["col_mm"] == pytest.approx(10.0)
    assert len(cells) * data["row_mm"] == pytest.approx(20.0)
    assert data["text"].splitlines()[0].startswith("top: x -5..5 mm")


def test_section_shades_the_cut() -> None:
    """Cut at z 12, looking down at the part below: the cut face is at 12 of the ramp 0..30, so every cell shows
    SHADES[floor(12 / 30 x 9)] = SHADES[3] = '='; the header names the cut."""
    data = call("view.ascii", model="fixture:box", view="top", section_mm=12).data
    assert {c for row in _cells(data["text"]) for c in row} == {SHADES[3]}
    assert "cut z <= 12 mm" in data["text"]


def test_front_view_of_the_box() -> None:
    """From the front (u = +x, v = +z, w = -y) the y = -10 face is the near end: every cell '@'; the ramp along
    y runs from 10 (far) to -10 (near)."""
    data = call("view.ascii", model="fixture:box", view="front").data
    assert all(set(row) == {"@"} for row in _cells(data["text"]))
    assert data["depth_range_mm"] == [10.0, -10.0]


def test_letters_follow_finding_order() -> None:
    """The stored findings are sorted fail first, then by size: (-4, -9) fail, (4, -9) size 3, (4, 9) size 1, so
    A, B and C sit at those cells, and the marks table lists them in that order with their positions."""
    found = envelope("x.viewtest.spots", model="fixture:box")
    data = call("view.ascii", model="fixture:box", mark=found["id"]).data
    rows = data["marks"]["rows"]
    assert [r[0] for r in rows] == ["A", "B", "C"]
    assert [r[1] for r in rows] == [[-4.0, -9.0, 30.0], [4.0, -9.0, 30.0], [4.0, 9.0, 30.0]]
    assert rows[2][3] == "box.top"
    cells = _cells(data["text"])
    for letter, (x, y, _z) in zip("ABC", (r[1] for r in rows)):
        r, c = _cell_of(data, x, y)
        assert cells[r][c] == letter
    assert "A VIEWTEST_SPOT" in data["text"]


def test_letters_keep_the_finding_places() -> None:
    """Letters follow the finding order of mark even when a finding has no position: the first finding (the fail,
    no position) is A and is not drawn; the warnings at (4, 9) (size 1) and (-4, -9) (size 0.5) are B and C."""
    found = envelope("x.viewtest.unplaced", model="fixture:box")
    assert "at" not in found["findings"]["top"][0]
    data = call("view.ascii", model="fixture:box", mark=found["id"]).data
    rows = data["marks"]["rows"]
    assert [r[0] for r in rows] == ["B", "C"]
    assert [r[1] for r in rows] == [[4.0, 9.0, 30.0], [-4.0, -9.0, 30.0]]
    cells = _cells(data["text"])
    assert "A" not in "".join(cells)
    for letter, (x, y, _z) in zip("BC", (r[1] for r in rows)):
        r, c = _cell_of(data, x, y)
        assert cells[r][c] == letter


def test_empty_picture_warns() -> None:
    """A section below the model (fixture:box spans z 0..30; cut z <= -5) leaves nothing to draw: every cell is
    empty and W_VIEW_EMPTY says so."""
    env = envelope("view.ascii", model="fixture:box", section_mm=-5)
    assert env["ok"]
    assert {c for row in _cells(env["data"]["text"]) for c in row} == {" "}
    assert [w["code"] for w in env.get("warn", [])] == ["W_VIEW_EMPTY"]


def test_sketch_renders_its_outline() -> None:
    """A 40 x 20 rectangle of four lines: every border cell is '#', every interior cell is empty; the ramp of a
    2D model is [0, 0]."""
    sketch = SketchModel(
        entities=[
            {"id": "e0", "type": "line", "p0": [0, 0], "p1": [40, 0]},
            {"id": "e1", "type": "line", "p0": [40, 0], "p1": [40, 20]},
            {"id": "e2", "type": "line", "p0": [40, 20], "p1": [0, 20]},
            {"id": "e3", "type": "line", "p0": [0, 20], "p1": [0, 0]},
        ]
    )
    data = call("view.ascii", model=sketch).data
    rows = _cells(data["text"])
    assert set(rows[0]) == {"#"} and set(rows[-1]) == {"#"}
    assert all(r[0] == "#" and r[-1] == "#" and set(r[1:-1]) == {" "} for r in rows[1:-1])
    assert data["depth_range_mm"] == [0.0, 0.0]
    assert data["text"].startswith("sketch:")


def test_flat_renders_cut_and_bend_lines() -> None:
    """A flat pattern: a 60 x 30 CUT rectangle and a BEND_UP line at x = 30: the border is '#', the bend
    column ':' inside it."""
    flat = FlatModel(
        layers={
            "CUT": [{"id": "e0", "type": "polyline", "pts": [[0, 0], [60, 0], [60, 30], [0, 30]], "closed": True}],
            "BEND_UP": [{"id": "e0", "type": "line", "p0": [30, 0], "p1": [30, 30]}],
        }
    )
    data = call("view.ascii", model=flat).data
    rows = _cells(data["text"])
    col = int(30 // data["col_mm"])
    assert all(r[col] == ":" for r in rows[1:-1])
    assert set(rows[0]) == {"#"}
    assert "bend or hidden ':'" in data["text"]


def _hinged() -> AsmModel:
    """base x 0..20, y 0..20, z 0..2; arm x 0..2, y 0..20, z 2..22, hinged about +y through (0, 0, 2)."""
    base = _box_mesh((0, 0, 0), (20, 20, 2), "base")
    arm = _box_mesh((0, 0, 2), (2, 20, 22), "arm")
    asm = AsmModel(
        parts={"base": PartRef(base.version_hash(), "base@v1"), "arm": PartRef(arm.version_hash(), "arm@v1")},
        joints=(Joint("hinge", "revolute", "base", "arm", (0.0, 0.0, 2.0), (0.0, 1.0, 0.0), (-90.0, 90.0)),),
    )
    return asm.with_parts({"base": base, "arm": arm})


def test_assembly_renders_at_a_pose() -> None:
    """At hinge 0 the arm stands up to z 22, so the top-view ramp is z 0..22 and the arm's top (x 0..2) is '@'
    while the base top (z 2) is SHADES[floor(2 / 22 x 9)] = '.'. At hinge -90 deg (x' = x cos t + z sin t about
    the hinge) the arm lies on x -20..0 at z 2..4: the ramp is z 0..4 and the picture spans x -20..20."""
    asm = _hinged()
    up = call("view.ascii", model=asm, pose={"hinge": 0}).data
    assert up["depth_range_mm"] == [0.0, 22.0]
    rows = _cells(up["text"])
    assert rows[0][0] == "@" and set(rows[0][-3:]) == {SHADES[0]}
    down = call("view.ascii", model=asm, pose={"hinge": "-90deg"}).data
    assert down["depth_range_mm"] == pytest.approx([0.0, 4.0])
    assert down["text"].splitlines()[0].startswith("top: x -20..20 mm")
    rows = _cells(down["text"])
    assert rows[0][0] == "@" and rows[0][-1] == SHADES[4]  # arm top z 4 (near); base top z 2: floor(2 / 4 x 9) = 4


def test_open_surface_and_section() -> None:
    """An open surface (one 10 x 10 square at z 5 and one at z 0): from the top the upper square is '@'; cut at
    z 2 the lower one shows at the far end '.' (open surfaces are clipped, not capped)."""
    import numpy as np

    verts = np.array(
        [[0, 0, 5], [10, 0, 5], [10, 10, 5], [0, 10, 5], [0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]], dtype=float
    )
    tris = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]], dtype=np.uint32)
    surface = SurfaceModel(verts=verts, tris=tris)
    assert {c for row in _cells(call("view.ascii", model=surface).data["text"]) for c in row} == {"@"}
    cut = call("view.ascii", model=surface, section_mm=2).data
    assert {c for row in _cells(cut["text"]) for c in row} == {SHADES[0]}


@pytest.mark.brep
def test_brep_bracket_shows_its_hole() -> None:
    """fixture:bracket (60 x 40 x 8 plate, d10 through hole at x 15): from the top the cell over the hole's centre
    is empty and the plate's middle-left is '@' (B-rep tessellated for the view)."""
    data = call("view.ascii", model="fixture:bracket").data
    cells = _cells(data["text"])
    r, c = _cell_of(data, 15.0, 0.0)
    assert cells[r][c] == " "
    r, c = _cell_of(data, -15.0, 0.0)
    assert cells[r][c] == "@"


@pytest.mark.parametrize(
    "params",
    [
        {"model": "fixture:box"},
        {"model": "fixture:sphere", "view": "front", "width": 56},
        {"model": "fixture:plate_holes", "width": 56},
        {"model": "fixture:torus", "view": "right", "width": 8},
        {"model": "fixture:box:x_mm=300,y_mm=7,z_mm=2", "width": 56},
        {"model": "fixture:box:x_mm=2,y_mm=300,z_mm=2", "width": 56},
    ],
)
def test_envelope_within_budget(params: dict) -> None:
    """The rendered envelope stays within 300 tokens (section 9) and the text within 64 x 32 characters, also with
    three lettered findings."""
    for extra in ({}, {"mark": envelope("x.viewtest.spots", model="fixture:box")["id"]}):
        env = envelope("view.ascii", **params, **extra)
        assert env["ok"], env
        assert estimate_tokens(json.dumps(env, separators=(",", ":"))) <= 300
        lines = env["data"]["text"].splitlines()
        assert len(lines) <= 32 and max(len(line) for line in lines) <= 64


def test_long_codes_keep_the_budget() -> None:
    """Five findings with 29-character codes and 21-character refs on a 60 x 40 x 10 box: the envelope stays within
    300 tokens, the pitch at the model's scale (<= 10 mm), and the marks that do not fit are left out, named in the
    legend, instead of shrinking the picture to nothing."""
    found = envelope("x.viewtest.longcodes", model="fixture:box:x_mm=60,y_mm=40,z_mm=10")
    env = envelope("view.ascii", model="fixture:box:x_mm=60,y_mm=40,z_mm=10", mark=found["id"])
    assert env["ok"], env
    assert estimate_tokens(json.dumps(env, separators=(",", ":"))) <= 300
    data = env["data"]
    assert data["col_mm"] <= 10.0 and data["row_mm"] <= 20.0
    kept = len(data["marks"]["rows"])
    assert 1 <= kept < 5 and f"(+{5 - kept} more not lettered)" in data["text"]


def test_errors() -> None:
    """pose on a solid and section_mm on a sketch are E_PARAM_RANGE; an unknown mark is E_REF_NOT_FOUND on the
    parameter mark; a width outside 8..56 is E_PARAM_RANGE."""
    with pytest.raises(CadError) as info:
        call("view.ascii", model="fixture:box", pose={"hinge": 10})
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "pose"
    sketch = SketchModel(entities=[{"id": "e0", "type": "circle", "c": [0, 0], "r": 5}])
    with pytest.raises(CadError) as info:
        call("view.ascii", model=sketch, section_mm=1)
    assert info.value.code == "E_PARAM_RANGE"
    with pytest.raises(CadError) as info:
        call("view.ascii", model="fixture:box", mark="r:0123abcd")
    assert info.value.code == "E_REF_NOT_FOUND" and info.value.param == "mark"
    with pytest.raises(CadError) as info:
        call("view.ascii", model="fixture:box", width=80)
    assert info.value.code == "E_PARAM_RANGE"
