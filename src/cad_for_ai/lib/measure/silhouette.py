"""Silhouettes: the outline of a solid seen along a view direction (Manifold.project after turning the view
direction to -z), as 2D loops in the view's (u, v) frame. Views follow ISO first-angle projection: top looks down
-z with +x right and +y up in the image, front looks along +y with +x right and +z up."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

# view -> (u axis, v axis): image right and image up; the viewer looks along -(u x v)
VIEWS: dict[str, tuple[tuple[float, float, float], tuple[float, float, float]]] = {
    "top": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),  # looks along -z
    "bottom": ((1.0, 0.0, 0.0), (0.0, -1.0, 0.0)),  # looks along +z
    "front": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),  # looks along +y
    "back": ((-1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),  # looks along -y
    "right": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),  # looks along -x
    "left": ((0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),  # looks along +x
}


def view_frame(view: str) -> np.ndarray:
    """Rows u, v, w (w = u x v points at the viewer): the rotation that turns the view direction onto -z."""
    u, v = (np.asarray(a, dtype=np.float64) for a in VIEWS[view])
    return np.vstack([u, v, np.cross(u, v)])


@dataclass
class Silhouette:
    loops: list[np.ndarray]  # closed (k, 2) loops in (u, v); outer loops counter-clockwise, holes clockwise
    area_mm2: float
    width_mm: float
    height_mm: float
    frame: np.ndarray  # rows u, v, w


def silhouette(manifold: Any, view: str) -> Silhouette:
    """The exact outline of a (mesh) solid seen along a view: the projection of the turned manifold."""
    frame = view_frame(view)
    m4 = np.zeros((3, 4))
    m4[:, :3] = frame
    projected = manifold.transform(np.ascontiguousarray(m4)).project()
    return _from_section(projected, frame)


def simplified(section_loops: list[np.ndarray], tol_mm: float) -> list[np.ndarray]:
    """The loops simplified by CrossSection.simplify (vertices within tol_mm of their neighbours' chord dropped);
    the loops themselves when tol_mm is 0."""
    if tol_mm <= 0 or not section_loops:
        return section_loops
    import manifold3d

    cs = manifold3d.CrossSection.even_odd([np.ascontiguousarray(p, dtype=np.float64) for p in section_loops])
    return [np.asarray(p, dtype=np.float64) for p in cs.simplify(float(tol_mm)).to_polygons() if len(p) >= 3]


def _from_section(cs: Any, frame: np.ndarray) -> Silhouette:
    loops = [np.asarray(p, dtype=np.float64) for p in cs.to_polygons() if len(p) >= 3]
    if loops:
        pts = np.concatenate(loops)
        lo, hi = pts.min(axis=0), pts.max(axis=0)
        width, height = float(hi[0] - lo[0]), float(hi[1] - lo[1])
    else:
        width = height = 0.0
    loops.sort(key=lambda p: (-abs(_signed_area(p)), tuple(np.round(p.min(axis=0), 9))))
    return Silhouette(loops=loops, area_mm2=float(cs.area()), width_mm=width, height_mm=height, frame=frame)


def _signed_area(p: np.ndarray) -> float:
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def save_named(ctx: Any, model_param: Any, produced: Any, suffix: str) -> Any:
    """Save the sketch an op made from a solid as "<input name>-<suffix>" (part1 -> part1-silhouette,
    fixture:box -> box-silhouette; save_as when given), so the input's name keeps meaning the solid. Without this the
    core's default naming would make the sketch the next version of the input's name, because the op has a `model`
    parameter (core issue fix-sketch/FS4). Returns the model for Result.models (the core keeps the saved version)."""
    from cad_for_ai.core.ctx import default_name

    if getattr(ctx, "save_as", None):
        return produced  # the core saves it under save_as
    ctx.save(produced, "out", name=default_name(ctx.op, ctx.feature, None, model_param, suffix))
    return produced
