"""Unit tests of lib/fe/recover.py: von Mises, ball averages, accuracy bands, stiffness."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.lib.fe.grid import FeGrid, build_mesh, exposed_quads, model_grid
from cad_for_ai.lib.fe.loads import label_quads, surface_index
from cad_for_ai.lib.fe.recover import (
    BANDS,
    ball_average,
    ball_offsets,
    band_for,
    group_hotspots,
    hotspots,
    patch_stresses,
    sharp_concave,
    stiffness,
    von_mises,
)
from cad_for_ai.testing import fixture_model


def test_von_mises_of_simple_states() -> None:
    """Uniaxial s -> s; pure shear t -> sqrt(3) t; hydrostatic p -> 0."""
    assert von_mises(np.array([5.0, 0, 0, 0, 0, 0])) == pytest.approx(5.0)
    assert von_mises(np.array([0, 0, 0, 0, 0, 2.0])) == pytest.approx(2 * math.sqrt(3))
    assert von_mises(np.array([3.0, 3.0, 3.0, 0, 0, 0])) == pytest.approx(0.0)


def test_ball_offsets_count_the_voxel_centres_inside() -> None:
    """Radius 2: 1 + 6 + 12 + 8 + 6 = 33 centres; radius 1: 7; radius 3: 123."""
    assert len(ball_offsets(2.0)) == 33
    assert len(ball_offsets(1.0)) == 7
    assert len(ball_offsets(3.0)) == 123


def test_ball_average_of_a_linear_field_on_a_full_block() -> None:
    """Inside a block a linear field averages to its centre value (symmetric ball); a constant stays constant."""
    fem = build_mesh(FeGrid(origin_mm=np.zeros(3), voxel_mm=1.0, occ=np.ones((9, 9, 9), dtype=bool)))
    c = fem.elem_centers()
    lin = (2 * c[:, 0] - c[:, 2])[:, None]
    avg = ball_average(fem, lin, 2.0)
    inner = np.all((c > 2) & (c < 7), axis=1)
    assert avg[inner, 0] == pytest.approx(lin[inner, 0])
    assert ball_average(fem, np.ones((fem.n_el, 2)), 2.0) == pytest.approx(np.ones((fem.n_el, 2)))


def test_bands() -> None:
    """The Kt bands: >= 8 voxels per radius 15 %, >= 4 25 %, below 50 %; a measured radius within 2 % of a band edge
    counts for it (7.9 -> 15 %, 3.93 -> 25 %, 3.9 -> 50 %)."""
    assert BANDS[0] == (8.0, 0.15)
    got = [band_for(x) for x in (math.inf, 8.0, 7.9, 5.0, 4.0, 3.93, 3.9)]
    assert got == [0.15, 0.15, 0.15, 0.25, 0.25, 0.25, 0.5]


def test_stiffness_is_force_over_the_deflection_along_it() -> None:
    """Two nodes each pulled with 0.5 N in x moving 0.01 mm: |F|^2 / (f . u) = 1 / 0.01 = 100 N/mm; a self-
    balanced load has none."""
    f = np.array([0.5, 0, 0, 0.5, 0, 0])
    u = np.array([0.01, 0.2, 0, 0.01, -0.2, 0])
    assert stiffness(f, u) == pytest.approx(100.0)
    assert stiffness(np.array([1.0, 0, 0, -1.0, 0, 0]), np.array([0.1, 0, 0, -0.1, 0, 0])) is None


def test_hotspots_are_local_maxima_and_equal_ones_group() -> None:
    """Nodes on a line with utilisation peaks 1.0 at x = 0 and x = 20 and 0.5 at x = 10 (spacing 3 mm): three local
    maxima, highest first; the two equal peaks form one group, the lower one its own; points on the flanks of a peak
    are never hotspots."""
    x = np.arange(0.0, 21.0, 1.0)
    xyz = np.column_stack([x, np.zeros_like(x), np.zeros_like(x)])
    util = np.maximum.reduce([1.0 - 0.1 * np.abs(x), 1.0 - 0.1 * np.abs(x - 20), 0.5 - 0.1 * np.abs(x - 10)])
    zero = np.zeros_like(x)
    spots = hotspots(xyz, util, util * 50, zero + 50, zero.astype(bool), spacing_mm=3.0)
    assert [s.at_mm[0] for s in spots] == [0.0, 20.0, 10.0]
    groups = group_hotspots(spots)
    assert [len(g) for g in groups] == [2, 1]


def test_patch_stresses_keep_constant_and_linear_fields() -> None:
    """Surface patches average the nodal tensors of a face's nodes within rho: a constant field stays constant
    everywhere, and on a flat face a field linear along the face keeps its value at nodes whose patch is symmetric
    (away from the face's rim)."""
    mesh, _ = fixture_model("box", x_mm=20, y_mm=10, z_mm=6)
    fem = build_mesh(model_grid(mesh, 1.0))
    quads = exposed_quads(fem)
    labels = label_quads(quads, surface_index(mesh, 0.5), 1.5)
    const = np.tile([1.0, -2.0, 3.0, 0.5, 0.0, -0.25], (fem.n_nodes, 1))
    sig, szz = patch_stresses(fem, quads, labels, const, 1.0)
    assert sig == pytest.approx(const) and szz == pytest.approx(const[:, 2])
    lin = np.zeros((fem.n_nodes, 6))
    lin[:, 0] = fem.node_xyz[:, 0]  # sigma_xx = x: positive on the +x half
    sig, _ = patch_stresses(fem, quads, labels, lin, 1.0)
    x, y, z = fem.node_xyz.T
    inner_top = (np.abs(z - z.max()) < 1e-9) & (np.abs(x) < 9.5) & (np.abs(y) < 4.5) & (x > 0)
    assert sig[inner_top, 0] == pytest.approx(x[inner_top])


def test_sharp_concave_finds_inner_corners_only() -> None:
    """An L of two boxes: the inner corner edge is sharp and concave; an outer (convex) box edge is not, and neither
    is a hole of radius 10 voxels (normals of samples a voxel apart turn by 1/10 rad)."""
    import manifold3d as m3d

    from cad_for_ai.kernel.mesh import MeshModel

    base = MeshModel.from_manifold(m3d.Manifold.cube((40, 10, 5)), feature="base", roles_by_normal=True)
    post = MeshModel.from_manifold(m3d.Manifold.cube((5, 10, 30)), feature="post", roles_by_normal=True)
    ell = base.boolean(post, "union", feature="u", expect_bodies=1)
    index = surface_index(ell, 0.25)
    assert sharp_concave(index, np.array([5.0, 5.0, 5.0]), 1.5, 0.5)
    assert not sharp_concave(index, np.array([40.0, 5.0, 5.0]), 1.5, 0.5)
    tube, _ = fixture_model("tube", od_mm=40, id_mm=20, h_mm=10)
    assert not sharp_concave(surface_index(tube, 0.5), np.array([10.0, 0.0, 5.0]), 2.5, 1.0)
