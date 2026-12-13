"""Unit tests of lib/sketch/image.py: grey conversion and marching-squares tracing."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from cad_for_ai.lib.sketch.image import grey_image, trace_image
from cad_for_ai.testing import approx


def test_grey_with_alpha(tmp_path: Path) -> None:
    """RGBA pixels are composited over white: opaque black is 0, a fully transparent pixel is white (1); RGB uses
    luminance (pure green 0.7154)."""
    from PIL import Image

    rgba = np.zeros((2, 2, 4), dtype=np.uint8)
    rgba[0, 0] = [0, 0, 0, 255]
    rgba[0, 1] = [0, 0, 0, 0]
    rgba[1, 0] = [0, 255, 0, 255]
    rgba[1, 1] = [255, 255, 255, 255]
    path = tmp_path / "a.png"
    Image.fromarray(rgba, mode="RGBA").save(path)
    g = grey_image(path)
    assert g[0, 0] == approx(0.0) and g[0, 1] == approx(1.0) and g[1, 0] == approx(0.7154, abs=1e-9)


def test_trace_square_and_threshold() -> None:
    """A 10 x 10 px square of grey 0.3 traces at threshold 0.5 (area (100 - 0.5) px2 x 1 mm/px with the corner cuts
    of a square at 0.5 between 0.3 and 1: each cut is the triangle 0.5 x (5/7) x (5/7) / 2... measured here as the
    polygon area of the contour) and vanishes at threshold 0.2 (it is lighter than that)."""
    img = np.ones((20, 20))
    img[5:15, 5:15] = 0.3
    tr = trace_image(img, 1.0, 0.5, simplify_mm=0.0, min_area_mm2=0.0)
    assert len(tr.loops) == 1
    # with grey 0.3 against 1.0 the 0.5 level lies 2/7 of the way from the ink centre to the paper centre
    s = 10 + 2 * (2 / 7) - 1  # side between the two iso-lines: 9 px between outer pixel centres + 2 x 2/7
    x, y = tr.loops[0][:, 0], tr.loops[0][:, 1]
    area = 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y)))
    corner = 0.5 * (2 / 7) ** 2
    assert area == approx(s * s - 4 * corner, rel=1e-12)
    assert trace_image(img, 1.0, 0.2, min_area_mm2=0.0).loops == []
