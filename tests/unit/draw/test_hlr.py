"""Unit tests of lib/draw/hlr.py: view frames, entity extents, layout and B-rep edge conversion."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.lib.draw.hlr import VIEWS, bbox_of, entity_bbox, entity_length, layout, move_entity, view_frame
from cad_for_ai.testing import approx


def test_view_frames() -> None:
    """Section 2.5 rule 7: front looks along +y with x right and z up; top along -z with x right, y up; right along
    -x with y right; every frame is orthonormal and right-handed (right x up = -forward)."""
    f, r, u = view_frame("front")
    assert tuple(f) == (0, 1, 0) and tuple(r) == approx((1, 0, 0)) and tuple(u) == (0, 0, 1)
    f, r, u = view_frame("top")
    assert tuple(f) == (0, 0, -1) and tuple(r) == approx((1, 0, 0)) and tuple(u) == approx((0, 1, 0))
    f, r, u = view_frame("right")
    assert tuple(r) == approx((0, 1, 0))
    for v in VIEWS:
        f, r, u = view_frame(v)
        assert np.cross(r, u) == approx(-f, abs=1e-12) and float(f @ u) == approx(0.0, abs=1e-12)


def test_entity_extents_and_lengths() -> None:
    """A quarter arc r 2 from 0 to 90 deg spans (0..2, 0..2), length pi; a half arc from 45 deg crosses the top
    (y max = r); a closed square polyline 1 x 1 has length 4."""
    arc = {"type": "arc", "c": [0, 0], "r": 2, "a0_deg": 0, "a1_deg": 90}
    assert entity_bbox(arc) == approx((0.0, 0.0, 2.0, 2.0), abs=1e-12)
    assert entity_length(arc) == approx(math.pi)
    half = {"type": "arc", "c": [0, 0], "r": 2, "a0_deg": 45, "a1_deg": 225}
    assert entity_bbox(half)[3] == approx(2.0) and entity_bbox(half)[0] == approx(-2.0)
    sq = {"type": "polyline", "pts": [[0, 0], [1, 0], [1, 1], [0, 1]], "closed": True}
    assert entity_length(sq) == approx(4.0)
    assert bbox_of([arc, sq]) == approx((0.0, 0.0, 2.0, 2.0), abs=1e-12)
    moved = move_entity(arc, 2.0, 1.0, -1.0)
    assert moved["c"] == [1.0, -1.0] and moved["r"] == 4.0


def test_layout_first_angle() -> None:
    """Boxes (x0, y0, x1, y1): front (-5, 0, 5, 30), top (-5, -10, 5, 10), right (-10, 0, 10, 30), iso
    (0, 0, 8, 8): top below the front (dy so its top is at -gap), right left of it (its right at -5 - gap), iso right
    of everything and top-aligned at 30; without a front view the views go left to right."""
    boxes = {
        "front": (-5.0, 0.0, 5.0, 30.0),
        "top": (-5.0, -10.0, 5.0, 10.0),
        "right": (-10.0, 0.0, 10.0, 30.0),
        "iso": (0.0, 0.0, 8.0, 8.0),
    }
    off = layout(boxes, 10.0)
    assert off["front"] == (0.0, 0.0)
    assert off["top"] == (0.0, -20.0)  # top's max y 10 + dy = -10
    assert off["right"] == (-25.0, 0.0)  # right's max x 10 + dx = -15
    assert off["iso"] == (15.0, 22.0)  # x after the front's right edge 5 + 10, top at 30
    row = layout({"top": (0.0, 0.0, 4.0, 2.0), "iso": (0.0, 0.0, 1.0, 1.0)}, 1.0)
    assert row == {"top": (0.0, 0.0), "iso": (5.0, 0.0)}


@pytest.mark.brep
def test_brep_edges_of_a_cylinder() -> None:
    """A cylinder r 5 h 10 seen from the top is one visible circle of r 5; from the front, a 10 x 10 outline of
    lines (its silhouettes) and nothing hidden."""
    from build123d import Align, Cylinder

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.lib.draw.hlr import brep_view_edges

    model = BrepModel.from_shape(Cylinder(5, 10, align=(Align.CENTER, Align.CENTER, Align.MIN)), feature="c")
    vis, hid, hlen = brep_view_edges(model, "top")
    circles = [e for e in vis if e["type"] == "circle"]
    assert len(circles) == 1 and circles[0]["r"] == approx(5.0) and hid == [] and hlen == 0
    vis, hid, _ = brep_view_edges(model, "front")
    assert bbox_of(vis) == approx((-5.0, 0.0, 5.0, 10.0), abs=1e-9)
