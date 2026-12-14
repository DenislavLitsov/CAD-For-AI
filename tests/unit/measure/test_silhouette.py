"""lib/measure/silhouette.py: view frames (ISO first angle), projections and simplification."""

from __future__ import annotations

import manifold3d as m3d
import numpy as np

from cad_for_ai.lib.measure import silhouette as ls
from cad_for_ai.testing import approx


def test_view_frames_are_right_handed() -> None:
    """Every frame is a proper rotation whose third row (toward the viewer) is minus the view direction: top looks
    along -z, front along +y, right along -x."""
    looks = {
        "top": (0, 0, -1),
        "bottom": (0, 0, 1),
        "front": (0, 1, 0),
        "back": (0, -1, 0),
        "right": (-1, 0, 0),
        "left": (1, 0, 0),
    }
    for view, look in looks.items():
        f = ls.view_frame(view)
        assert np.linalg.det(f) == approx(1.0) and f @ f.T == approx(np.eye(3))
        assert f[2] == approx(-np.asarray(look, dtype=float))


def test_projection_of_a_box_with_a_hole() -> None:
    """A 30 x 20 x 10 box with a 10 x 6 rectangular through hole along z: from the top 30 x 20 with two loops, area
    600 - 60 = 540, outer loop counter-clockwise first; from the front (along +y) 30 x 10, one loop, 300."""
    solid = m3d.Manifold.cube((30, 20, 10)) - m3d.Manifold.cube((10, 6, 20)).translate((10, 7, -5))
    top = ls.silhouette(solid, "top")
    assert (top.width_mm, top.height_mm, top.area_mm2, len(top.loops)) == (approx(30), approx(20), approx(540), 2)
    assert ls._signed_area(top.loops[0]) == approx(600.0) and ls._signed_area(top.loops[1]) == approx(-60.0)
    front = ls.silhouette(solid, "front")
    assert (front.width_mm, front.height_mm, front.area_mm2, len(front.loops)) == (
        approx(30),
        approx(10),
        approx(300),
        1,
    )


def test_simplified_drops_near_collinear_vertices() -> None:
    """A square with a vertex 0.01 off one side's midpoint: simplify 0.05 drops it (4 vertices left), 0 keeps 5."""
    loop = np.array([[0, 0], [5, -0.01], [10, 0], [10, 10], [0, 10.0]])
    assert len(ls.simplified([loop], 0.05)[0]) == 4
    assert len(ls.simplified([loop], 0.0)[0]) == 5
