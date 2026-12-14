"""lib/measure/draft.py: directions from tokens and vectors, draft angles and bucket edges."""

from __future__ import annotations

import math

import numpy as np

from cad_for_ai.lib.measure import draft as ld
from cad_for_ai.testing import approx, fixture_model


def test_as_direction() -> None:
    """Tokens and vectors become unit vectors; zero, non-finite and malformed values give None."""
    assert ld.as_direction("+z") == approx([0, 0, 1]) and ld.as_direction("-x") == approx([-1, 0, 0])
    assert ld.as_direction([0, 3, 4]) == approx([0, 0.6, 0.8])
    for bad in ([0, 0, 0], [1, 2], [float("nan"), 0, 1], "up", None):
        assert ld.as_direction(bad) is None


def test_draft_deg() -> None:
    """draft = asin(n . pull): a normal along the pull 90, against it -90, perpendicular 0, tilted up 1 deg 1."""
    tilt = [math.cos(math.radians(1.0)), 0.0, math.sin(math.radians(1.0))]
    got = ld.draft_deg(np.array([[0, 0, 1.0], [0, 0, -1.0], [1.0, 0, 0], tilt]), np.array([0, 0, 2.0]))
    assert got == approx([90.0, -90.0, 0.0, 1.0], abs=1e-12)


def test_bucket_edges() -> None:
    """The edges -90 -45 -10 -m 0 m 10 45 90; m equal to an edge is not repeated; m outside (0, 90) is dropped."""
    assert ld.bucket_edges(1.0) == [-90, -45, -10, -1, 0, 1, 10, 45, 90]
    assert ld.bucket_edges(10.0) == [-90, -45, -10, 0, 10, 45, 90]
    assert ld.bucket_edges(0.0) == [-90, -45, -10, 0, 10, 45, 90]


def test_mesh_draft_of_planar_groups() -> None:
    """The mesh box: six planar groups, so every face is exact with a constant draft (the sides 0, the top 90, the
    bottom -90) and the triangle areas sum to the area 2 (200 + 300 + 600) = 2200."""
    model, exact = fixture_model("box")
    got = ld.mesh_draft(model, np.array([0.0, 0.0, 1.0]), 1.0)
    assert got.exact and got.tri_area().sum() == approx(exact["area_mm2"])
    ranges = sorted((round(f.lo, 12), round(f.hi, 12)) for f in got.faces)
    assert ranges == [(-1.0, -1.0), (0.0, 0.0), (0.0, 0.0), (0.0, 0.0), (0.0, 0.0), (1.0, 1.0)]


def test_fraction_below_is_the_closed_form() -> None:
    """For a linear function with corner values 0, 1, 2 on a triangle, the part below t = 0.5 is (0.5)^2 / (2 x 1) =
    0.125 and below t = 1.5 is 1 - (0.5)^2 / (2 x 1) = 0.875 (similar triangles); constant triangles are below t only
    when strictly smaller (or, at most t, when equal)."""
    fv = np.array([[0.0, 1.0, 2.0], [0.0, 1.0, 2.0], [3.0, 3.0, 3.0]])
    assert ld.fraction_below(fv, 0.5) == approx([0.125, 0.125, 0.0])
    assert ld.fraction_below(fv, 1.5) == approx([0.875, 0.875, 0.0])
    assert ld.fraction_below(fv, 3.0) == approx([1.0, 1.0, 0.0])
    assert ld.fraction_below(fv, 3.0, strict=False) == approx([1.0, 1.0, 1.0])
