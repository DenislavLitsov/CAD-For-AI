"""Unit tests of lib/sdf/lattice.py: TPMS values and gradients, and the area-per-cell constants behind the thin-wall
solid_ratio estimate."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.sdf import lattice as lt
from cad_for_ai.testing import approx


@pytest.mark.parametrize("kind", lt.KINDS)
def test_gradient_matches_central_differences(kind: str) -> None:
    """|grad g| from the analytic derivatives equals the central-difference gradient (h = 1e-6 mm) at 50 points."""
    rng = np.random.default_rng(3)
    p = rng.uniform(-7, 7, size=(50, 3))
    a, h = 9.0, 1e-6
    _, grad = lt.tpms(kind, p[:, 0], p[:, 1], p[:, 2], a)
    num = np.zeros_like(p)
    for k in range(3):
        e = np.zeros(3)
        e[k] = h
        gp = lt.tpms(kind, *(p + e).T, a)[0]
        gm = lt.tpms(kind, *(p - e).T, a)[0]
        num[:, k] = (gp - gm) / (2 * h)
    assert grad == approx(np.linalg.norm(num, axis=1), rel=1e-6, abs=1e-9)


def test_known_values() -> None:
    """At the origin the gyroid is 0, Schwarz P is cos 0 x 3 = 3 and the diamond is 0; at (a/2, a/2, a/2) Schwarz P is
    -3; an unknown kind is E_PARAM_RANGE (negative control)."""
    assert lt.tpms("gyroid", 0.0, 0.0, 0.0, 10.0)[0] == approx(0.0, abs=1e-15)
    assert lt.tpms("schwarz_p", 0.0, 0.0, 0.0, 10.0)[0] == approx(3.0)
    assert lt.tpms("schwarz_p", 5.0, 5.0, 5.0, 10.0)[0] == approx(-3.0)
    assert lt.tpms("diamond", 0.0, 0.0, 0.0, 10.0)[0] == approx(0.0, abs=1e-15)
    with pytest.raises(CadError) as info:
        lt.tpms("lidinoid", 0.0, 0.0, 0.0, 10.0)
    assert info.value.code == "E_PARAM_RANGE"


@pytest.mark.parametrize("kind", lt.KINDS)
def test_area_per_cell_constants(kind: str) -> None:
    """The surface area of g = 0 in one periodic cell of side a, measured by marching cubes on a 96^3 periodic grid,
    matches AREA_PER_CELL x a^2 (gyroid 3.0915, Schwarz P 2.3451, diamond 3.8377) within 1 %."""
    from skimage.measure import marching_cubes, mesh_surface_area

    a, n = 1.0, 96
    c = (np.arange(n + 1) / n) * a
    x, y, z = np.meshgrid(c, c, c, indexing="ij")
    g, _ = lt.tpms(kind, x, y, z, a)
    verts, faces, _, _ = marching_cubes(g, level=0.0, spacing=(a / n,) * 3)
    area = mesh_surface_area(verts, faces)
    assert area == approx(lt.AREA_PER_CELL[kind] * a * a, rel=0.01)
    assert math.isfinite(area)
