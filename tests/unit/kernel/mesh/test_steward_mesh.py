"""Mesh kernel issue fixed by the core steward: MeshModel.hull keeps extra points however few (impl-mesh/hull-points)."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.kernel import guards
from cad_for_ai.testing import fixture_model


def test_hull_keeps_a_single_extra_point() -> None:
    """The cube (-5..5, -5..5, 0..10) and the point (0, 0, 20): hull = cube + pyramid of base 10 x 10 and height 10
    = 1000 + 100 x 10 / 3 = 1333.333 mm3 (manifold3d's hull of one point alone is empty)."""
    cube, _ = fixture_model("cube")
    with guards.collect_warnings():
        one = cube.hull(feature="h", points_mm=np.array([[0.0, 0.0, 20.0]]))
        none = cube.hull(feature="h")
    assert one.volume_mm3() == pytest.approx(1000 + 1000 / 3, rel=1e-9)
    assert none.volume_mm3() == pytest.approx(1000.0, rel=1e-9)
