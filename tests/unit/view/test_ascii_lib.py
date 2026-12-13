"""Unit tests of lib/view/ascii.py: pitches, coverage, shading, view frames, row labels, thin features, outlines,
marks and the text budget.

Geometry is built with manifold3d boxes, so every expectation is exact: a cell is material when at least half of its
4 x 4 samples (at the centres of its 0.25-cell fine cells) are covered; a feature thinner than that (a run of at most
one cell of covered or edge-marked fine cells touching no material cell) makes the cell at its middle material; the
shade of a surface at w is SHADES[floor((w - far) / (near - far) x 9)] (clamped to the last level).
"""

from __future__ import annotations

import json

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.lib.view import ascii as av


def _box(lo: tuple[float, float, float], hi: tuple[float, float, float]) -> m3d.Manifold:
    size = tuple(h - low for low, h in zip(lo, hi))
    return m3d.Manifold.cube(size).translate(lo)


def _tris(solid: m3d.Manifold) -> np.ndarray:
    mesh = solid.to_mesh64()
    verts = np.asarray(mesh.vert_properties)[:, :3]
    return verts[np.asarray(mesh.tri_verts, dtype=np.int64)]


def _cells(text: str) -> list[str]:
    """The cell rows of a rendered picture (between the "|" borders)."""
    return [line.split("|")[1] for line in text.splitlines() if line.count("|") == 2]


def _step_block() -> np.ndarray:
    """A (x 0..10, z 0..10) and B (x 10..20, z 0..5), both y 0..10."""
    return _tris(_box((0, 0, 0), (10, 10, 10)) + _box((10, 0, 0), (20, 10, 5)))


@pytest.mark.parametrize(
    ("x", "expected"),
    [(0.21, 0.25), (1.67, 2.0), (3.0, 5.0), (7.0, 10.0), (1.0, 1.0), (0.001, 0.001), (26.0, 50.0), (0.0, 1.0)],
)
def test_nice_step(x: float, expected: float) -> None:
    """The smallest of 1, 2, 2.5, 5 x 10^k at or above x (non-positive x -> 1)."""
    assert av.nice_step(x) == pytest.approx(expected)


def test_number_format_drops_trailing_zeros() -> None:
    """num(x, step) writes the decimals of the step and strips trailing zeros and a negative zero."""
    assert av.num(-5.0, 0.25) == "-5"
    assert av.num(2.5, 0.5) == "2.5"
    assert av.num(28.75, 1.25) == "28.75"
    assert av.num(-0.0001, 1.0) == "0"


def test_box_top_is_full_and_ramp_is_the_box_height() -> None:
    """A 20 x 10 x 7 box from the top: the top face covers every cell, at the near end of the ramp ('@'); the ramp is
    the box's z extent 0..7; cell edges lie on pitch multiples, so the grid spans exactly 20 x 10 mm."""
    view = av.render_solid(_tris(_box((-10, -5, 0), (10, 5, 7))), "top", width=40)
    cells = _cells(view.text)
    assert cells and all(set(row) == {"@"} for row in cells)
    assert view.depth_range_mm == (0.0, 7.0)
    assert view.cols * view.col_mm == pytest.approx(20.0)
    assert view.rows * view.row_mm == pytest.approx(10.0)
    assert view.row_mm >= view.col_mm


def test_step_block_shades_by_height() -> None:
    """Top view of the step block: over A (z 10, the near end) '@'; over B (z 5): floor(5 / 10 x 9) = 4 -> '+'.
    Pitches divide 10 mm, so every cell lies over one box only."""
    view = av.render_solid(_step_block(), "top", width=20)
    assert 10.0 / view.col_mm == pytest.approx(round(10.0 / view.col_mm))
    half = round(10.0 / view.col_mm)
    for row in _cells(view.text):
        assert row[:half] == "@" * half
        assert row[half:] == "+" * (view.cols - half)


def test_view_frames() -> None:
    """front (u = +x, v = +z): above z 5 only A (x 0..10) is material, on the left; back (u = -x): on the right;
    right (u = +y, w = +x): B's face at x 20 is the near end '@' below z 5, A's face at x 10 above it is
    floor(10 / 20 x 9) = 4 -> '+'."""
    tris = _step_block()
    front = _cells(av.render_solid(tris, "front", width=20).text)
    back = _cells(av.render_solid(tris, "back", width=20).text)
    top_row_front, top_row_back = front[0], back[0]
    half = len(top_row_front) // 2
    assert set(top_row_front[:half]) == {"@"} and set(top_row_front[half:]) == {" "}
    assert set(top_row_back[:half]) == {" "} and set(top_row_back[half:]) == {"@"}
    right = av.render_solid(tris, "right", width=20)
    rows = _cells(right.text)
    assert set(rows[0]) == {"+"} and set(rows[-1]) == {"@"}
    assert right.depth_range_mm == (0.0, 20.0)


def test_bottom_and_left_frames_are_mirrored() -> None:
    """A box at x 0..10 and a tall post at x 0..2, y 0..2 (z 0..20): from the left (u = -y) the post stands on the
    right of the picture; from the bottom (v = -y) the post's footprint lies in the top rows."""
    tris = _tris(_box((0, 0, 0), (10, 10, 4)) + _box((0, 0, 4), (2, 2, 20)))
    left = _cells(av.render_solid(tris, "left", width=20).text)
    assert left[0].rstrip() and left[0].strip() == left[0].rstrip()[-len(left[0].strip()) :]
    assert left[0][: len(left[0]) // 2].strip() == ""
    bottom = av.render_solid(tris, "bottom", width=20)
    rows = _cells(bottom.text)
    assert bottom.depth_range_mm == (20.0, 0.0)
    assert set(rows[0]) == {"@"} and set(rows[-1]) == {"@"}


def test_bottom_view_labels_are_world_coordinates() -> None:
    """A block x 0..20, y 0..10, z 4..8 on a foot x 0..4, y 0..4, z 0..4, seen from below (u = +x, v = -y, w = -z):
    the header reads y 0..10 from the top row down, so row j is labelled y = (j + 0.5) x row_mm; the foot (z 0, the
    near end) is '@' exactly in the rows with y < 4 and the columns with x < 4; the block's underside at z 4 is
    SHADES[floor((-4 - (-8)) / 8 x 9)] = SHADES[4] = '+'."""
    tris = _tris(_box((0, 0, 4), (20, 10, 8)) + _box((0, 0, 0), (4, 4, 4)))
    view = av.render_solid(tris, "bottom", width=40)
    lines = view.text.splitlines()
    assert "y 0..10 mm" in " ".join(lines[:2])
    labels = [float(line.split("|")[0]) for line in lines if line.count("|") == 2]
    assert labels == pytest.approx([(j + 0.5) * view.row_mm for j in range(view.rows)])
    foot_cols = round(4 / view.col_mm)
    for y, row in zip(labels, _cells(view.text)):
        expected = "@" * foot_cols + "+" * (view.cols - foot_cols) if y < 4 else "+" * view.cols
        assert row == expected, (y, row)


def test_edges_are_drawn_alike_on_both_sides() -> None:
    """Boxes x -10.25..10.25 and x -10.3..10.3 (y -3..3, z 0..10) from the front with 1 mm columns: the cells x
    -11..-10 and 10..11 are covered 25 % / 30 % (one sample column of four: x -10.125 and 10.125), so both stay empty
    and the 20 cells between are full: a symmetric part gives a symmetric picture, its edges within half a cell."""
    for half in (10.25, 10.3):
        view = av.render_solid(_tris(_box((-half, -3, 0), (half, 3, 10))), "front", width=40)
        assert view.col_mm == pytest.approx(1.0)
        assert view.text.splitlines()[0].startswith("front: x -11..11 mm")
        assert all(row == " " + "@" * 20 + " " for row in _cells(view.text))


def test_thin_wall_inside_one_sample_column() -> None:
    """An L of two 0.2 mm walls (x 0..0.2 along y 0..20 and y 0..0.2 along x 0..20, z 0..10) from the top with 1 mm
    columns and 2 mm rows: each wall's faces fall in one fine column (row) of its cells, a quarter of the samples,
    so coverage alone would draw nothing; as thin features both walls are drawn one cell wide: column 0 and the bottom
    row are '@' (the walls' top, z 10, is the near end) and every other cell is empty."""
    walls = _box((0, 0, 0), (0.2, 20, 10)) + _box((0, 0, 0), (20, 0.2, 10))
    view = av.render_solid(_tris(walls), "top", width=24)
    assert (view.col_mm, view.row_mm) == (1.0, 2.0)
    rows = _cells(view.text)
    assert rows[-1] == "@" * view.cols
    assert all(row == "@" + " " * (view.cols - 1) for row in rows[:-1])
    assert view.filled == view.cols + view.rows - 1


def test_edge_on_surface_is_drawn() -> None:
    """A horizontal 10 x 10 square (an open surface at z 5) seen from the front has no projected area: its edges
    mark one fine row, a thin feature, so the picture is one row of '@' cells over x 0..10."""
    sq = np.array([[[0, 0, 5], [10, 0, 5], [10, 10, 5]], [[0, 0, 5], [10, 10, 5], [0, 10, 5]]], dtype=float)
    view = av.render_solid(sq, "front", width=20)
    rows = _cells(view.text)
    assert len(rows) == 1 and set(rows[0]) == {"@"}
    assert view.cols * view.col_mm == pytest.approx(10.0)


def test_through_hole_is_empty() -> None:
    """A 20 x 20 x 2 plate with a 6 x 6 square through hole at the centre: from the top the cells around the
    origin are empty, the corners are material."""
    tris = _tris(_box((-10, -10, 0), (10, 10, 2)) - _box((-3, -3, -1), (3, 3, 3)))
    view = av.render_solid(tris, "top", width=20)
    grid_rows = _cells(view.text)
    col0 = int(np.floor((0.0 - (-10.0)) / view.col_mm))
    row0 = int(np.floor((10.0 - 0.0) / view.row_mm))
    assert grid_rows[row0][col0] == " "
    assert grid_rows[0][0] == "@" and grid_rows[-1][-1] == "@"


def test_thin_wall_stays_visible() -> None:
    """A 0.4 mm wall (x 20..20.4) between two 1 mm posts at x 0 and x 39: cells are 1 mm wide, the wall covers
    40 % of its column, and its two vertical faces mark two sample columns of four (half the samples) -> material."""
    solid = _box((0, 0, 0), (1, 20, 5)) + _box((39, 0, 0), (40, 20, 5)) + _box((20, 0, 0), (20.4, 20, 5))
    view = av.render_solid(_tris(solid), "top", width=48)
    assert view.col_mm == pytest.approx(1.0)
    col = int(np.floor(20.2 / view.col_mm))
    assert all(row[col] == "@" for row in _cells(view.text))


def test_open_surface_clip() -> None:
    """Two separate horizontal squares (z 0 and z 10, open surfaces): from the top the upper one is '@'; with the
    samples nearer than w = 5 dropped, the lower one shows at the far end '.'."""
    sq = np.array([[[0, 0, 0], [10, 0, 0], [10, 10, 0]], [[0, 0, 0], [10, 10, 0], [0, 10, 0]]], dtype=float)
    tris = np.concatenate([sq, sq + [0, 0, 10]])
    assert set("".join(_cells(av.render_solid(tris, "top", width=10).text))) == {"@"}
    clipped = av.render_solid(tris, "top", width=10, clip_w=5.0)
    assert set("".join(_cells(clipped.text))) == {"."}


def test_outline_draws_the_border_only() -> None:
    """A 40 x 20 rectangle: every border cell is '#', every interior cell is empty."""
    rect = np.array([[0, 0], [40, 0], [40, 20], [0, 20], [0, 0]], dtype=float)
    view = av.render_outlines([("SKETCH", [rect])], width=40)
    rows = _cells(view.text)
    assert set(rows[0]) == {"#"} and set(rows[-1]) == {"#"}
    for row in rows[1:-1]:
        assert row[0] == "#" and row[-1] == "#" and set(row[1:-1]) == {" "}


def test_entity_polylines() -> None:
    """Lines, arcs, circles and polylines become polylines; construction entities, points and text do not; a
    circle r 5 has its points at distance 5 from the centre."""
    ents = [
        {"id": "e0", "type": "line", "p0": [0, 0], "p1": [10, 0]},
        {"id": "e1", "type": "arc", "c": [0, 0], "r": 3, "a0_deg": 0, "a1_deg": 90},
        {"id": "e2", "type": "circle", "c": [1, 1], "r": 5},
        {"id": "e3", "type": "polyline", "pts": [[0, 0], [1, 1], [2, 0]], "closed": True},
        {"id": "e4", "type": "line", "p0": [0, 0], "p1": [1, 1], "construction": True},
        {"id": "e5", "type": "point", "p": [3, 3]},
    ]
    polys = av.entity_polylines(ents, 0.1)
    assert len(polys) == 4
    circle = polys[2]
    assert np.allclose(np.hypot(circle[:, 0] - 1, circle[:, 1] - 1), 5.0)
    assert np.allclose(polys[3][0], polys[3][-1])


def test_marks_letters_and_table() -> None:
    """Letters follow the mark order; a second mark in an occupied cell keeps the first letter; a mark one cell
    outside is clamped to the border; a mark far outside is listed but not drawn; at most five marks; the text
    legend names letter and code (the table also has position and ref)."""
    marks = [
        av.Mark((5.0, 5.0, 10.0), "DEMO_A", "box.top"),
        av.Mark((5.2, 4.8, 10.0), "DEMO_B"),
        av.Mark((10.4, 5.0, 10.0), "DEMO_C"),
        av.Mark((500.0, 5.0, 10.0), "DEMO_D"),
        av.Mark((1.0, 1.0, 10.0), "DEMO_E"),
        av.Mark((2.0, 2.0, 10.0), "DEMO_F"),
    ]
    view = av.render_solid(_tris(_box((0, 0, 0), (10, 10, 10))), "top", width=10, marks=marks)
    text = "".join(_cells(view.text))
    assert [row[0] for row in view.marks] == ["A", "B", "C", "D", "E"]
    assert view.marks[0][1:] == [[5.0, 5.0, 10.0], "DEMO_A", "box.top"]
    assert text.count("A") == 1 and "B" not in text and text.count("C") == 1
    assert "D" not in text and text.count("E") == 1
    assert "A DEMO_A" in view.text and "F DEMO_F" not in view.text


def test_marks_carry_their_letters() -> None:
    """A mark with its own letter (the op letters findings by their place in the result) is drawn and listed with
    it: marks lettered B and D (A and C had no position) on a 10 x 10 box."""
    marks = [av.Mark((2.0, 2.0, 10.0), "DEMO_B", letter="B"), av.Mark((8.0, 8.0, 10.0), "DEMO_D", letter="D")]
    view = av.render_solid(_tris(_box((0, 0, 0), (10, 10, 10))), "top", width=10, marks=marks)
    text = "".join(_cells(view.text))
    assert [row[0] for row in view.marks] == ["B", "D"]
    assert text.count("B") == 1 and text.count("D") == 1 and "A" not in text
    assert "B DEMO_B" in view.text


@pytest.mark.parametrize(
    ("code", "ref"), [("SOLID_BREP_SELF_INTERSECTION", "bracket::hole.wall[0]"), ("X" * 36, "y" * 36)]
)
def test_long_marks_keep_a_picture(code: str, ref: str) -> None:
    """Five marks with long codes and refs on a 60 x 40 box: the picture keeps at least MIN_PICTURE_BYTES of the
    budget, so the pitch stays at the model's scale (<= 10 mm, at least 6 x 4 cells) and the text plus table stay
    within the budget; the marks that do not fit are left out and the legend says how many."""
    marks = [av.Mark((i * 10.0 - 20.0, 5.0, 10.0), code, ref) for i in range(5)]
    view = av.render_solid(_tris(_box((-30, -20, 0), (30, 20, 10))), "top", width=48, marks=marks)
    assert view.col_mm <= 10.0 and view.cols >= 6 and view.rows >= 4
    table = sum(len(json.dumps(row)) + 1 for row in view.marks)
    assert av.json_bytes(view.text) + table <= av.TEXT_BUDGET_BYTES
    kept = len(view.marks)
    assert 1 <= kept < 5 and f"(+{5 - kept} more not lettered)" in view.text


@pytest.mark.parametrize(
    "size",
    [(10, 10, 10), (1, 100, 5), (100, 1, 5), (300, 7, 2), (50, 50, 50), (0.5, 0.5, 0.5), (2000, 900, 40)],
)
def test_text_limits(size: tuple[float, float, float]) -> None:
    """Every picture keeps lines <= 64 characters, <= 32 lines and the JSON-escaped text plus marks table within
    the byte budget, whatever the proportions (with five marks and long refs)."""
    marks = [av.Mark((0.0, 0.0, 0.0), f"DEMO_CODE_{i}", f"feature_{i}.face[{i}]") for i in range(5)]
    view = av.render_solid(_tris(_box((0, 0, 0), size)), "top", width=56, marks=marks)
    lines = view.text.splitlines()
    assert len(lines) <= av.MAX_LINES
    assert max(len(line) for line in lines) <= av.MAX_LINE
    table = sum(len(json.dumps(row)) + 1 for row in view.marks)
    assert av.json_bytes(view.text) + table <= av.TEXT_BUDGET_BYTES
    assert view.text.isascii()
