"""Unit tests of lib/meshops/smooth.py: Taubin positions, pinning and edge refinement."""

from __future__ import annotations

import numpy as np

from cad_for_ai.lib.meshops import smooth as sm
from cad_for_ai.testing import approx, fixture_model


def _grid(n: int, z: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    xs, ys = np.meshgrid(np.arange(n + 1, dtype=float), np.arange(n + 1, dtype=float), indexing="ij")
    v = np.column_stack([xs.ravel(), ys.ravel(), np.full(xs.size, z)])
    idx = np.arange((n + 1) ** 2).reshape(n + 1, n + 1)
    t = [
        tri
        for i in range(n)
        for j in range(n)
        for tri in ((idx[i, j], idx[i + 1, j], idx[i + 1, j + 1]), (idx[i, j], idx[i + 1, j + 1], idx[i, j + 1]))
    ]
    return v, np.array(t)


def test_taubin_keeps_a_plane_and_pinned_vertices() -> None:
    """A planar grid stays planar (every Laplacian lies in the plane), and pinned vertices never move; the factors are
    Taubin's lambda 0.5 and mu -0.53 (|mu| > lambda: no shrinking of low frequencies)."""
    v, t = _grid(6, z=2.0)
    pinned = np.zeros(len(v), dtype=bool)
    pinned[:7] = True
    out = sm.taubin_positions(v, t, 5, pinned)
    assert out[:, 2] == approx(np.full(len(v), 2.0), abs=1e-12)
    assert np.array_equal(out[:7], v[:7])
    assert (sm.LAMBDA, sm.MU) == (0.5, -0.53) and -sm.MU > sm.LAMBDA


def test_taubin_damps_noise() -> None:
    """A planar grid with its interior vertices raised by +-0.1 alternately (highest frequency): 10 passes with the
    boundary pinned bring the noise down by more than half."""
    v, t = _grid(10)
    n = 11
    i, j = np.divmod(np.arange(len(v)), n)
    interior = (i > 0) & (i < 10) & (j > 0) & (j < 10)
    v[interior, 2] = 0.1 * np.where((i[interior] + j[interior]) % 2 == 0, 1.0, -1.0)
    out = sm.taubin_positions(v, t, 10, ~interior)
    assert np.abs(out[interior, 2]).max() < 0.05


def test_refine_to_edge_bounds_every_edge() -> None:
    """refine_to_edge(cube, 2 mm) leaves no edge longer than 2 mm, keeps V = 1000 and the six face names."""
    cube, _ = fixture_model("cube")
    out, longest = sm.refine_to_edge(cube, 2.0)
    v, t, _ = out.arrays()
    e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]).astype(np.int64)
    lengths = np.linalg.norm(v[e[:, 0]] - v[e[:, 1]], axis=1)
    assert lengths.max() <= 2.0 + 1e-9 and longest == approx(float(lengths.max()))
    assert out.volume_mm3() == approx(1000.0) and sorted(out.names.names()) == sorted(cube.names.names())
