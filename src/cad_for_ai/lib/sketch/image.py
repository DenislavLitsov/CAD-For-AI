"""Raster images to closed outlines (section 8.3, sketch.from_image).

The image is read with scikit-image (imageio and pillow are its dependencies), converted to grey in [0, 1] (alpha
composited over white, RGB by luminance), and ink is every pixel darker than `threshold` (lighter with
invert=True). The grey image is padded by one pixel of paper, so ink touching the border still gives closed
outlines, and `skimage.measure.find_contours` traces the iso-line at the threshold (marching squares: a straight
edge lies halfway between pixel centres, a square corner is cut by 0.125 px2). Outlines are simplified with
`approximate_polygon` at simplify_mm / mm_per_px pixels, scaled to mm with the image's bottom-left corner at (0, 0)
and +y up (image rows run downwards), and loops smaller than min_area_mm2 are dropped. Nesting (even-odd) is left to
the caller.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from cad_for_ai.core.errors import CadError

__all__ = ["Trace", "grey_image", "trace_image"]


@dataclass(frozen=True)
class Trace:
    """Closed loops in mm (first point not repeated) and the image size in pixels."""

    loops: list[np.ndarray]
    width_px: int
    height_px: int


def grey_image(path: Path) -> np.ndarray:
    """The image as float grey levels in [0, 1] (0 black), alpha composited over white."""
    from skimage import io

    try:
        img = io.imread(str(path))
    except FileNotFoundError as exc:
        raise CadError("E_MODEL_LOAD", f"no image file {path.name}", "check the path", param="path") from exc
    except Exception as exc:
        raise CadError(
            "E_MODEL_LOAD", f"cannot read {path.name} as an image: {exc}", "pass a PNG, JPEG, BMP or TIFF", param="path"
        ) from exc
    arr = np.asarray(img)
    if arr.dtype == bool:
        arr = arr.astype(float)
    elif np.issubdtype(arr.dtype, np.integer):
        arr = arr.astype(float) / float(np.iinfo(arr.dtype).max)
    else:
        arr = np.clip(arr.astype(float), 0.0, 1.0)
    if arr.ndim == 3 and arr.shape[2] in (2, 4):
        alpha = arr[..., -1:]
        arr = arr[..., :-1] * alpha + (1.0 - alpha)
    if arr.ndim == 3 and arr.shape[2] == 3:
        arr = arr @ np.array([0.2125, 0.7154, 0.0721])
    elif arr.ndim == 3 and arr.shape[2] == 1:
        arr = arr[..., 0]
    if arr.ndim != 2 or arr.shape[0] < 1 or arr.shape[1] < 1:
        raise CadError("E_MODEL_LOAD", f"{path.name}: unsupported image shape {arr.shape}", "pass a 2D image")
    return arr


def trace_image(
    grey: np.ndarray,
    mm_per_px: float,
    threshold: float = 0.5,
    invert: bool = False,
    simplify_mm: float = 0.1,
    min_area_mm2: float = 1.0,
) -> Trace:
    """Closed outlines (mm) of the ink in a grey image."""
    from skimage import measure

    g = np.asarray(grey, dtype=float)
    level = float(threshold)
    if invert:
        g = 1.0 - g
        level = 1.0 - level
    h, w = g.shape
    padded = np.pad(g, 1, mode="constant", constant_values=1.0)
    contours = measure.find_contours(padded, level)
    tol_px = simplify_mm / mm_per_px if simplify_mm > 0 else 0.0
    loops: list[np.ndarray] = []
    for c in contours:
        if len(c) < 4:
            continue
        if not np.allclose(c[0], c[-1]):
            continue  # cannot happen on a padded image; kept as a guard
        if tol_px > 0:
            c = measure.approximate_polygon(c, tolerance=tol_px)
        pts = c[:-1] if np.allclose(c[0], c[-1]) else c
        if len(pts) < 3:
            continue
        xy = np.column_stack([(pts[:, 1] - 0.5) * mm_per_px, (h - pts[:, 0] + 0.5) * mm_per_px])
        x, y = xy[:, 0], xy[:, 1]
        area = 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y)))
        if area < min_area_mm2 or not math.isfinite(area):
            continue
        loops.append(xy + 0.0)
    return Trace(loops=loops, width_px=w, height_px=h)
