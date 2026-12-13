"""The pure helpers of lib/view/render.py (no pyvista needed): scene assembly and bounds, PNG header reading, sketch
and flat polylines placed in model space, and the polyline sampling step."""

from __future__ import annotations

import math
import struct
import zlib

import numpy as np
import pytest

from cad_for_ai.lib.view import render as rv


def test_scene_offsets_indices_and_bounds() -> None:
    """Two triangles added in two calls: the second's indices are offset by the 3 vertices of the first; the bounds
    span every vertex, line point and mark; an empty scene is a unit box at the origin and draws nothing."""
    scene = rv.Scene()
    assert scene.empty()
    lo, hi = scene.bounds()
    assert lo.tolist() == [0, 0, 0] and hi.tolist() == [1, 1, 1]
    scene.add_triangles(np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]]), np.array([[0, 1, 2]]))
    scene.add_triangles(np.array([[0, 0, 5], [2, 0, 5], [0, 3, 5]]), np.array([[0, 1, 2]]))
    assert scene.tris.tolist() == [[0, 1, 2], [3, 4, 5]]
    scene.lines.append(np.array([[-4.0, 0.0, 0.0], [0.0, 0.0, 0.0]]))
    scene.marks.append(("A", (0.0, 7.0, 1.0)))
    lo, hi = scene.bounds()
    assert lo.tolist() == [-4, 0, 0] and hi.tolist() == [2, 7, 5]
    assert not scene.empty()


def _png(width: int, height: int) -> bytes:
    """A minimal valid PNG header + IHDR (8-bit greyscale) of the given size."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    chunk = struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr))
    return b"\x89PNG\r\n\x1a\n" + chunk


def test_png_size_reads_the_header() -> None:
    """(width, height) from IHDR; anything else is a ValueError."""
    assert rv.png_size(_png(640, 480)) == (640, 480)
    with pytest.raises(ValueError):
        rv.png_size(b"GIF89a" + b"\0" * 30)


def test_sketch_lines_on_a_raised_plane() -> None:
    """A line (0, 0)-(10, 0) and a closed polyline on the plane z = 5 with x_dir +x and normal +z (so y_dir =
    normal x x_dir = +y) land at z = 5; a construction line is left out; the square closes back to its start."""
    entities = [
        {"type": "line", "p0": [0, 0], "p1": [10, 0]},
        {"type": "line", "p0": [0, 0], "p1": [0, 9], "construction": True},
        {"type": "polyline", "pts": [[0, 0], [2, 0], [2, 2], [0, 2]], "closed": True},
    ]
    plane = ((0.0, 0.0, 5.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    lines = rv.sketch_lines(entities, plane, 0.1)
    assert len(lines) == 2
    assert lines[0].tolist() == [[0, 0, 5], [10, 0, 5]]
    assert lines[1].shape == (5, 3) and lines[1][0].tolist() == lines[1][-1].tolist() == [0, 0, 5]
    assert lines[1][2].tolist() == [2, 2, 5]


def test_flat_lines_skip_dimensions_and_hatch() -> None:
    """CUT and BEND entities become polylines at z = 0; DIM and HATCH layers are not drawn; a circle r 5 sampled at
    0.1 mm closes on itself with every point at distance 5 from its centre."""
    layers = {
        "CUT": [{"type": "circle", "c": [1, 2], "r": 5}],
        "BEND": [{"type": "line", "p0": [0, 0], "p1": [4, 0]}],
        "DIM": [{"type": "line", "p0": [0, 0], "p1": [9, 9]}],
        "HATCH": [{"type": "line", "p0": [0, 0], "p1": [8, 8]}],
    }
    lines = rv.flat_lines(layers, 0.1)
    assert len(lines) == 2  # BEND then CUT (layers sorted by name)
    assert lines[0].tolist() == [[0, 0, 0], [4, 0, 0]]
    circle = lines[1]
    assert np.all(circle[:, 2] == 0)
    assert np.allclose(np.hypot(circle[:, 0] - 1, circle[:, 1] - 2), 5.0)
    assert np.allclose(circle[0], circle[-1])


def test_step_for() -> None:
    """1/2000 of the bounding-box diagonal: (0..30, 0..40, 0) -> 50 / 2000 = 0.025 mm; at least 0.001 mm."""
    assert rv.step_for((0, 0, 0), (30, 40, 0)) == pytest.approx(0.025)
    assert rv.step_for((0, 0, 0), (0.1, 0, 0)) == pytest.approx(1e-3)
    assert math.isclose(rv.step_for((1, 1, 1), (1, 1, 1)), 1e-3)
