"""Acceptance tests of sketch.from_image (ARCHITECTURE.md 8.3): tracing synthetic images with marching squares."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call, envelope


def _png(path: Path, img: np.ndarray) -> str:
    from PIL import Image

    Image.fromarray(img.astype(np.uint8), mode="L").save(path)
    return path.as_posix()


@pytest.fixture
def rect_png(tmp_path: Path) -> str:
    """A 220 x 120 px white image with a black 200 x 100 px rectangle 10 px from each border."""
    img = np.full((120, 220), 255, dtype=np.uint8)
    img[10:110, 10:210] = 0
    return _png(tmp_path / "rect.png", img)


def test_black_rect(rect_png: str) -> None:
    """At 0.5 mm/px the rectangle traces to one 100 x 50 mm loop of 200 x 100 px minus 4 corner cuts of 0.125 px2:
    (20000 - 0.5) x 0.25 = 4999.875 mm2 (marching squares at the 0.5 level runs half a pixel outside the ink's
    pixel centres, and cuts each corner diagonally)."""
    res = call("sketch.from_image", path=rect_png, mm_per_px=0.5)
    assert res.data["loops"] == 1 and res.data["holes"] == 0
    assert res.data["area_mm2"] == approx(4999.875, rel=1e-12)
    assert res.data["width_mm"] == approx(100.0, rel=1e-12) and res.data["height_mm"] == approx(50.0, rel=1e-12)
    lo, hi = res.models["out"].bbox()
    assert lo[:2] == approx((5.0, 5.0)) and hi[:2] == approx((105.0, 55.0))  # bottom-left corner at (0, 0), y up


@pytest.mark.parametrize("scale", ["0.5 mm/px", "0.05 cm/px", "500 um/px", "0.0005 m/px"])
def test_pixel_calibration_units(rect_png: str, scale: str) -> None:
    data = call("sketch.from_image", path=rect_png, mm_per_px=scale).data
    assert data["width_mm"] == pytest.approx(100.0)
    assert data["height_mm"] == pytest.approx(50.0)
    assert data["area_mm2"] == pytest.approx(4999.875)


def test_pixel_calibration_rejects_plain_lengths(rect_png: str) -> None:
    with pytest.raises(CadError) as fault:
        call("sketch.from_image", path=rect_png, mm_per_px="0.5 mm")
    assert fault.value.code == "E_UNIT_DIMENSION"
    data = call("sketch.from_image", path=rect_png, mm_per_px="0.01 in/px").data
    assert data["width_mm"] == pytest.approx(50.8)


def test_invert_frame(rect_png: str) -> None:
    """invert=true traces the white frame: the image outline (padded with ink-free paper, 220 x 120 px minus the 4
    corner cuts) with the rectangle as a hole: (26399.5 - 19999.5) x 0.25 = 1600 mm2, 2 loops, 1 hole."""
    res = call("sketch.from_image", path=rect_png, mm_per_px=0.5, invert=True)
    assert res.data["loops"] == 2 and res.data["holes"] == 1
    assert res.data["area_mm2"] == approx(1600.0, rel=1e-12)
    assert res.data["width_mm"] == approx(110.0, rel=1e-12)


def test_envelope_is_json(tmp_path: Path) -> None:
    """A black ring (outer r 100 px, hole r 40 px) on a 400 x 300 px image at 0.1 mm/px: the traced extent is not
    a whole number of mm, and the envelope still parses as JSON with plain float sizes (numpy scalars once printed
    as np.float64(...)); the ring is 1 outer loop and 1 hole of about pi (10^2 - 4^2) = 263.9 mm2 (marching squares
    on a pixel disc: within 1 %)."""
    yy, xx = np.mgrid[0:300, 0:400]
    rr = np.hypot(xx - 200.0, yy - 150.0)
    img = np.where((rr <= 100) & (rr > 40), 0, 255)
    path = _png(tmp_path / "ring.png", img)
    data = envelope("sketch.from_image", path=path, mm_per_px=0.1)["data"]  # json.loads of what the CLI prints
    assert data["loops"] == 2 and data["holes"] == 1
    assert data["area_mm2"] == approx(math.pi * (100 - 16), rel=0.01)
    res = call("sketch.from_image", path=path, mm_per_px=0.1)
    assert type(res.data["width_mm"]) is float and type(res.data["height_mm"]) is float
    assert res.data["width_mm"] != round(res.data["width_mm"])


def test_min_area(tmp_path: Path) -> None:
    """A 2 x 2 px speck (area (4 - 0.5) x 0.25 = 0.875 mm2) is dropped below min_area_mm2 1 and kept at 0.5; an
    image without ink gives E_GEOM_EMPTY (negative control)."""
    img = np.full((40, 40), 255, dtype=np.uint8)
    img[5:25, 5:25] = 0
    img[30:32, 30:32] = 0
    path = _png(tmp_path / "speck.png", img)
    assert call("sketch.from_image", path=path, mm_per_px=0.5).data["loops"] == 1
    kept = call("sketch.from_image", path=path, mm_per_px=0.5, min_area_mm2=0.5)
    assert kept.data["loops"] == 2
    assert kept.data["area_mm2"] == approx((400 - 0.5) * 0.25 + 0.875, rel=1e-12)
    blank = _png(tmp_path / "blank.png", np.full((10, 10), 255, dtype=np.uint8))
    with pytest.raises(CadError) as err:
        call("sketch.from_image", path=blank, mm_per_px=0.5)
    assert err.value.code == "E_GEOM_EMPTY"
