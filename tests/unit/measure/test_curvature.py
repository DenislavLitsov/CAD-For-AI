"""lib/measure/curvature.py: principal curvatures from mean and Gaussian curvature, and the exact B-rep samples."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.lib.measure import curvature as lc
from cad_for_ai.testing import approx, fixture_model


def test_principal_from_mean_gauss() -> None:
    """k1, k2 = H +- sqrt(H^2 - K): a sphere r 10 (H 0.1, K 0.01) gives 0.1, 0.1; a cylinder r 5 (H 0.1, K 0) gives
    0.2, 0; a saddle (H 0, K -0.04) gives +-0.2; rounding that makes H^2 - K negative is clipped to 0. The square
    root amplifies the rounding of H^2 - K = 0 (about 2e-18 here) to sqrt(2e-18) = 1.4e-9, hence abs 1e-8."""
    k1, k2 = lc.principal_from_mean_gauss(np.array([0.1, 0.1, 0.0, 0.1]), np.array([0.01, 0.0, -0.04, 0.0100001]))
    assert k1 == approx([0.1, 0.2, 0.2, 0.1], abs=1e-8) and k2 == approx([0.1, 0.0, -0.2, 0.1], abs=1e-8)


def test_mesh_fits_give_exact_values() -> None:
    """The mesh cylinder fixture: the wall group fits a cylinder r 5 (k1 = 0.2, k2 = 0, exact), the caps fit planes
    (0, 0); samples are area-weighted (their weights sum to the faces' area)."""
    model, exact = fixture_model("cylinder")
    smp = lc.mesh_curvature(model, lc.model_faces(model))
    assert smp.exact
    wall = smp.labels == model.names.ids("cylinder.wall")[0]
    assert smp.k1[wall] == approx(0.2) and smp.k2[wall] == approx(0.0, abs=1e-12)
    assert smp.k1[~wall] == approx(0.0, abs=1e-12)
    assert smp.weight.sum() == approx(exact["area_mm2"], rel=1e-9)


@pytest.mark.brep
def test_brep_torus_points() -> None:
    """B-rep torus R 20, r 5 (fixture, centred on z = 5): at the outer equator (25, 0, 5) k1 = 1/5, k2 = 1/25; at
    the inner one (15, 0, 5) k1 = 1/5, k2 = -1/15 (BRepLProp_SLProps, exact)."""
    model, _ = fixture_model("torus", kernel="brep")
    k1, k2, _, _ = lc.brep_curvature_at(model, lc.model_faces(model), np.array([[25.0, 0, 5], [15.0, 0, 5]]))
    assert k1 == approx([0.2, 0.2], rel=1e-9) and k2 == approx([1 / 25, -1 / 15], rel=1e-9)
