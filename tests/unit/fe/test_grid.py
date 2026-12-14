"""Unit tests of lib/fe/grid.py: occupancy from exact sections, bodies, layer-interface splitting, exposed faces,
thinnest wall and the default voxel size."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.lib.fe.grid import (
    FeGrid,
    body_gaps,
    body_voxels,
    build_mesh,
    default_voxel_mm,
    estimate_dofs,
    exposed_quads,
    min_wall_mm,
    model_grid,
    voxel_for_dofs,
    voxel_wall_ratio,
    wall_rays,
)
from cad_for_ai.testing import fixture_model


def test_box_occupancy_is_exact_on_an_aligned_grid() -> None:
    """A 20 x 10 x 6 box on 1 mm voxels: the grid starts at the box corner, 1200 solid voxels = V / v^3."""
    mesh, exact = fixture_model("box", x_mm=20, y_mm=10, z_mm=6)
    grid = model_grid(mesh, 1.0)
    assert grid.occ.shape == (20, 10, 6)
    assert int(grid.occ.sum()) == int(exact["volume_mm3"])


def test_nodes_of_a_block_and_its_exposed_faces() -> None:
    """A 4 x 3 x 2 block: (5 x 4 x 3) = 60 nodes and 2 (12 + 8 + 6) = 52 exposed voxel faces (area / v^2)."""
    fem = build_mesh(FeGrid(origin_mm=np.zeros(3), voxel_mm=1.0, occ=np.ones((4, 3, 2), dtype=bool)))
    assert fem.n_nodes == 60 and fem.n_comp == 1
    q = exposed_quads(fem)
    assert len(q.elem) == 52
    assert np.abs(np.linalg.norm(q.normal, axis=1) - 1).max() == 0


def test_bodies_touching_at_an_edge_share_no_nodes() -> None:
    """Two voxels touching only along an edge are two bodies with 8 nodes each (an edge transmits nothing)."""
    occ = np.zeros((2, 2, 1), dtype=bool)
    occ[0, 0, 0] = occ[1, 1, 0] = True
    fem = build_mesh(FeGrid(origin_mm=np.zeros(3), voxel_mm=1.0, occ=occ))
    assert fem.n_comp == 2 and fem.n_nodes == 16


def test_layer_interfaces_bond_only_where_columns_overlap() -> None:
    """Two print layers (one slice each) on 3 x 3 columns. Lower layer: columns (0,0), (0,1), (0,2), (1,2), (2,2);
    upper layer: (1,1) and (1,2); the only bonded column (solid on both sides) is (1,2), so everything is one body.
    The interface point P = (1, 1) is a corner of the lower voxels (0,0) and (0,1) and of the upper voxel (1,1), but
    none of its four columns is bonded: it is split in two (one extra node), while the points around the bonded
    column stay shared. Without split_layers P is one node."""
    occ = np.zeros((3, 3, 2), dtype=bool)
    for i, j in ((0, 0), (0, 1), (0, 2), (1, 2), (2, 2)):
        occ[i, j, 0] = True
    for i, j in ((1, 1), (1, 2)):
        occ[i, j, 1] = True
    grid = FeGrid(origin_mm=np.zeros(3), voxel_mm=1.0, occ=occ, z_layer=np.array([0, 1]))
    plain = build_mesh(grid)
    split = build_mesh(grid, split_layers=True)
    assert plain.n_comp == split.n_comp == 1
    assert split.n_nodes == plain.n_nodes + 1 and split.interfaces == 1
    p_copies = np.flatnonzero(np.all(np.abs(split.node_xyz - [1.0, 1.0, 1.0]) < 1e-12, axis=1))
    assert len(p_copies) == 2


def test_thinnest_wall_by_rays() -> None:
    """A tube od 20, id 16: the wall is 2 mm (rays from the faceted walls see 2 mm within the facet sagitta);
    a 40 x 30 x 4 box: 4 mm."""
    tube, _ = fixture_model("tube", od_mm=20, id_mm=16, h_mm=20)
    assert min_wall_mm(tube) == pytest.approx(2.0, abs=0.05)
    box, _ = fixture_model("box", x_mm=40, y_mm=30, z_mm=4)
    assert min_wall_mm(box) == pytest.approx(4.0, rel=1e-6)


def test_default_voxel_is_a_sixth_of_the_wall_within_the_dof_cap() -> None:
    """The 4 mm plate (V 4800, A 2 (1200 + 160 + 120) = 2960): 4/6 mm exactly when the estimate fits. A cap of 20000
    DOFs needs v >= 1.06 (3 (V/v^3 + 0.75 A/v^2 + 1) <= 18000 at v 1.07, not at 1.05), snapped coarser to a whole
    number of voxels through the wall: 4 / floor(4 / 1.06) = 4/3. A 0.5 mm gap between bodies sets v <= 0.25,
    snapped finer to the wall: 4 / 16."""
    box, _ = fixture_model("box", x_mm=40, y_mm=30, z_mm=4)
    v, wall, why = default_voxel_mm(box, 1_500_000)
    assert wall == pytest.approx(4.0) and v == pytest.approx(4.0 / 6.0, rel=1e-9) and why == "wall"
    v2, _, why2 = default_voxel_mm(box, 20_000)
    assert why2 == "dofs" and v2 == pytest.approx(4.0 / 3.0, rel=1e-9)
    assert estimate_dofs(4800.0, 2960.0, v2) <= 0.9 * 20_000 < estimate_dofs(4800.0, 2960.0, 1.05)
    v3, _, why3 = default_voxel_mm(box, 1_500_000, gap_mm=0.5)
    assert why3 == "gap" and v3 == pytest.approx(0.25, rel=1e-9)


def test_voxel_for_dofs_is_the_finest_that_fits() -> None:
    """voxel_for_dofs inverts estimate_dofs: the result fits the target and 1 % finer does not; a measured over
    estimated DOF ratio of 2 coarsens it."""
    v = voxel_for_dofs(4800.0, 2960.0, 18_000)
    assert estimate_dofs(4800.0, 2960.0, v) <= 18_000 < estimate_dofs(4800.0, 2960.0, 0.99 * v)
    assert voxel_for_dofs(4800.0, 2960.0, 18_000, scale=2.0) > v


def test_voxelised_thickness_of_the_thinnest_wall() -> None:
    """A 100 x 10 x 10 bar at voxel 3.0: centres at 1.5, 4.5, 7.5 mm lie inside, 10.5 does not, so the 10 mm walls
    voxelise 9 mm thick (ratio 0.9 within the v / 16 sampling); at 2.5 they are exact (ratio 1)."""
    bar, _ = fixture_model("box", x_mm=100, y_mm=10, z_mm=10)
    rays = wall_rays(bar)
    wall = rays.min_wall_mm(10.0)
    assert wall == pytest.approx(10.0, rel=1e-6)
    assert voxel_wall_ratio(model_grid(bar, 3.0), rays, wall) == pytest.approx(0.9, abs=3.0 / 16 / 10)
    assert voxel_wall_ratio(model_grid(bar, 2.5), rays, wall) == pytest.approx(1.0, abs=1e-9)


def test_body_voxels_keep_each_body_apart() -> None:
    """fixture:two_boxes (cubes 0.5 mm apart) at voxel 0.25: every solid voxel belongs to exactly one body, 1000 / v^3
    = 64000 voxels each, and the gap between them is 0.5 mm."""
    two, _ = fixture_model("two_boxes")
    bodies = two.decompose()
    grid = model_grid(two, 0.25)
    owner = body_voxels(bodies, grid)
    assert (owner[grid.occ] >= 0).all() and (owner[~grid.occ] == -1).all()
    assert np.bincount(owner[grid.occ]).tolist() == [64000, 64000]
    assert body_gaps(bodies, 1.0) == [(0, 1, pytest.approx(0.5))]


def test_shell_core_split() -> None:
    """A 100 x 10 x 10 bar on 0.5 mm voxels with 0.87 mm walls and 0.8 mm top/bottom: voxel centres 0.25, 0.75 mm
    deep are shell, 1.25 mm core, so the core is 196 x 16 x 16 voxels."""
    from cad_for_ai.lib.fe.grid import shell_core

    core = shell_core(np.ones((200, 20, 20), dtype=bool), 0.5, 0.87, 0.8)
    assert int(core.sum()) == 196 * 16 * 16
    assert not core[:, :2].any() and not core[:, :, -2:].any() and core[100, 2, 2]
