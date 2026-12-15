"""Distance from the fitted cylinder axis to every point on a labelled mesh wall."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.model import FaceProps


def diameter_span(model: MeshModel, face: FaceProps, check_cancel: Callable[[], None]) -> tuple[float, float]:
    """Twice the minimum and maximum radial distance on a faceted wall, in its own coordinate system.

    The radial projection of a triangle is the closed 2D triangle perpendicular to the fitted axis.
    Its farthest point is a vertex. The nearest point is on an edge, unless the projection contains
    the axis. Rigid assembly placements do not change these distances.
    """
    import numpy as np

    if face.axis is None or face.axis_point_mm is None:
        raise ValueError("A cylindrical wall needs a fitted axis.")
    axis = np.asarray(face.axis, dtype=np.float64)
    axis /= np.linalg.norm(axis)
    helper = np.zeros(3)
    helper[np.argmin(np.abs(axis))] = 1
    u = np.cross(axis, helper)
    u /= np.linalg.norm(u)
    basis = np.column_stack((u, np.cross(axis, u)))
    origin = np.asarray(face.axis_point_mm, dtype=np.float64)
    vertices, triangles, _ = model.arrays()
    ids = model.label_groups()[face.id]
    low, high = math.inf, 0.0
    for start in range(0, len(ids), 32768):
        check_cancel()
        projected = (vertices[triangles[ids[start : start + 32768]]] - origin) @ basis
        end = np.roll(projected, -1, axis=1)
        edge = end - projected
        lengths = np.einsum("...i,...i->...", edge, edge)
        numerator = -np.einsum("...i,...i->...", projected, edge)
        t = np.divide(numerator, lengths, out=np.zeros_like(numerator), where=lengths > 0)
        nearest = projected + t.clip(0, 1)[..., None] * edge
        low = min(low, float(np.min(np.einsum("...i,...i->...", nearest, nearest))))
        high = max(high, float(np.max(np.einsum("...i,...i->...", projected, projected))))
        # Strict signs exclude collinear projected sides of an ordinary extruded polygon.
        # A point on an edge was already included in the segment distances above.
        turns = projected[:, :, 0] * end[:, :, 1] - projected[:, :, 1] * end[:, :, 0]
        if np.any(np.all(turns > 0, axis=1) | np.all(turns < 0, axis=1)):
            low = 0.0
    return 2 * math.sqrt(low), 2 * math.sqrt(high)
