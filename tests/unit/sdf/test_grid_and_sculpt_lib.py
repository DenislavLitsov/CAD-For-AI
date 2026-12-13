"""Unit tests of lib/sdf/grid.py and lib/sdf/sculpt.py: sample placement, blocks, the size guard, part parsing,
the mirrored field and per-part labels."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.sdf import primitives as pr
from cad_for_ai.lib.sdf import sculpt as sc
from cad_for_ai.lib.sdf.grid import Grid, evaluate
from cad_for_ai.testing import approx


def test_grid_samples_sit_on_half_voxels() -> None:
    """Grid over 0..10 at voxel 1 with 3 voxels margin: samples at (k + 1/2) mm from -2.5 to 13.5 (17 per axis), so
    z = 0 lies half-way between two sample layers; origin is the first cell's corner (-3)."""
    g = Grid((0, 0, 0), (10, 10, 10), 1.0)
    assert g.shape == (17, 17, 17)
    assert g.axes[2][0] == approx(-2.5) and g.axes[2][-1] == approx(13.5)
    assert np.min(np.abs(g.axes[2])) == approx(0.5)
    assert g.origin == approx(np.full(3, -3.0))


def test_symmetric_grid_and_blocks() -> None:
    """symmetric_y makes the y samples mirror images (y_j = -y_(n-1-j)); block() covers a box, clips to `within` and is
    None outside the grid; a grid above MAX_CELLS is E_TOO_LARGE with a larger voxel in the fix (negative control)."""
    g = Grid((0, 1, 0), (10, 7, 2), 0.5, symmetric_y=True)
    assert g.axes[1] == approx(-g.axes[1][::-1])
    blk = g.block(np.array([2.0, 2.0, 0.0]), np.array([4.0, 3.0, 1.0]))
    x = g.axes[0][blk[0]]
    assert x.min() <= 2.0 + 0.5 and x.max() >= 4.0 - 0.5
    inner = g.block(np.array([-100.0, -100.0, -100.0]), np.array([100.0, 100.0, 100.0]), within=blk)
    assert inner == blk
    assert g.block(np.array([50.0, 50.0, 50.0]), np.array([60.0, 60.0, 60.0])) is None
    with pytest.raises(CadError) as info:
        Grid((0, 0, 0), (1000, 1000, 1000), 0.1)
    assert info.value.code == "E_TOO_LARGE" and info.value.param == "voxel_mm"


def test_evaluate_group_matches_the_minimum_near_the_parts() -> None:
    """A tube-like group of two capsules evaluated on blocks: within pad of the parts the values equal the minimum of
    the parts' exact distances."""
    parts = [pr.Capsule((0, 0, 0), (5, 0, 0), 1.0), pr.Capsule((5, 0, 0), (5, 5, 0), 1.0)]
    g = Grid((-1, -1, -1), (6, 6, 1), 0.25)
    vals = evaluate(pr.Group(parts), g, g.full(), pad=0.75)
    x, y, z = np.meshgrid(*g.axes, indexing="ij")
    exact = np.minimum(parts[0].sdf(x, y, z), parts[1].sdf(x, y, z))
    near = exact <= 0.5
    assert vals[near] == approx(exact[near].astype(np.float32), abs=1e-5)


def test_parse_parts_defaults_and_errors() -> None:
    """A part without id or op is p0 with op add and blend 0; negative controls: a duplicate id and a bad op are
    parameter errors; a program that only cuts is E_PARAM_MISSING; a tube without r_mm or radii_mm is E_PARAM_MISSING."""
    steps = sc.parse_parts([{"shape": "sphere", "center_mm": [0, 0, 0], "r_mm": 1}])
    assert (steps[0].id, steps[0].op, steps[0].blend) == ("p0", "add", 0.0)
    ball = {"id": "a", "shape": "sphere", "center_mm": [0, 0, 0], "r_mm": 1}
    for parts, code in (
        ([ball, ball], "E_PARAM_TYPE"),
        ([{**ball, "op": "union"}], "E_PARAM_RANGE"),
        ([{**ball, "op": "cut"}], "E_PARAM_MISSING"),
        ([{"shape": "tube", "points_mm": [[0, 0, 0], [1, 0, 0]]}], "E_PARAM_MISSING"),
    ):
        with pytest.raises(CadError) as info:
            sc.parse_parts(parts)
        assert info.value.code == code and info.value.param == "parts"


def test_mirrored_field_is_exactly_symmetric_and_one_sided_parts_appear_twice() -> None:
    """With mirror_y the field equals its mirror image bit for bit (every part acts with its mirror); a sphere r 1 at
    y = +3 has the exact distance |p - c| - 1 to the nearer of (0, 3, 0) and (0, -3, 0) near both copies."""
    steps = sc.parse_parts([{"id": "s", "shape": "sphere", "center_mm": [0, 3, 0], "r_mm": 1}])
    grid, f = sc.field(steps, 0.2, mirror_y=True)
    assert np.array_equal(f, f[:, ::-1, :])
    x, y, z = np.meshgrid(*grid.axes, indexing="ij")
    exact = np.minimum(np.sqrt(x**2 + (y - 3) ** 2 + z**2), np.sqrt(x**2 + (y + 3) ** 2 + z**2)) - 1.0
    near = np.abs(exact) < 0.5
    assert f[near] == approx(exact[near].astype(np.float32), abs=1e-5)
    _, plain = sc.field(steps, 0.2)
    assert plain.min() < 0 and not np.array_equal(plain, plain[:, ::-1, :])


def test_label_parts_names_the_nearest_part() -> None:
    """Two spheres: points on each are labelled with that part (names <feature>.part[<id>]); with mirror_y a point
    on the mirror copy of b takes b's label."""
    steps = sc.parse_parts(
        [
            {"id": "a", "shape": "sphere", "center_mm": [0, 0, 0], "r_mm": 2},
            {"id": "b", "shape": "sphere", "center_mm": [6, 3, 0], "r_mm": 1},
        ]
    )
    cen = np.array([[2.0, 0.0, 0.0], [6.0, 4.0, 0.0], [6.0, -4.0, 0.0]])
    labels, names = sc.label_parts(steps, "fig")(cen, np.zeros_like(cen))
    assert [names.name(int(k)) for k in labels[:2]] == ["fig.part[a]", "fig.part[b]"]
    labels_m, names_m = sc.label_parts(steps, "fig", mirror_y=True)(cen, np.zeros_like(cen))
    assert names_m.name(int(labels_m[2])) == "fig.part[b]"
