"""PNG renders (view.render, section 8.16) with pyvista off screen (the [render] extra, imported inside functions).

A scene holds triangles (solids, surfaces, posed assembly parts), polylines (sketch and flat entities), points
(point clouds) and lettered marks (findings A..E in finding order). Every view uses a parallel projection looking at
the centre of the scene's bounding box: iso from (+1, -1, +1), top from +z, bottom from -z, front from -y, back from
+y, left from -x, right from +x (the frames of view.ascii), with +z up (+y up for top, -y up for bottom).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

__all__ = ["CAMERAS", "VIEWS", "Scene", "flat_lines", "png_size", "render_png", "sketch_lines", "step_for"]

CAMERAS: Mapping[str, tuple[tuple[float, float, float], tuple[float, float, float]]] = {
    "iso": ((1.0, -1.0, 1.0), (0.0, 0.0, 1.0)),
    "top": ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
    "bottom": ((0.0, 0.0, -1.0), (0.0, -1.0, 0.0)),
    "front": ((0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),
    "back": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    "left": ((-1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    "right": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
}
VIEWS: tuple[str, ...] = tuple(CAMERAS)
MODEL_COLOR = "#c8ccd2"
LINE_COLOR = "#1f2a36"
MARK_COLOR = "#d62728"
BACKGROUND = "white"


@dataclass
class Scene:
    """What a render shows, in model coordinates (mm)."""

    verts: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))
    tris: np.ndarray = field(default_factory=lambda: np.zeros((0, 3), dtype=np.int64))
    lines: list[np.ndarray] = field(default_factory=list)
    points: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))
    marks: list[tuple[str, tuple[float, float, float]]] = field(default_factory=list)

    def add_triangles(self, verts: np.ndarray, tris: np.ndarray) -> None:
        """Append a triangle mesh (indices are offset)."""
        v = np.asarray(verts, dtype=float).reshape(-1, 3)
        t = np.asarray(tris, dtype=np.int64).reshape(-1, 3)
        self.tris = np.vstack([self.tris, t + len(self.verts)]) if len(t) else self.tris
        self.verts = np.vstack([self.verts, v]) if len(v) else self.verts

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        """(min, max) corners over everything in the scene; a unit box at the origin when it is empty."""
        parts = [p for p in (self.verts, self.points, *self.lines) if len(p)]
        parts += [np.asarray([m[1] for m in self.marks], dtype=float)] if self.marks else []
        if not parts:
            return np.zeros(3), np.ones(3)
        pts = np.vstack([np.asarray(p, dtype=float).reshape(-1, 3) for p in parts])
        return pts.min(axis=0), pts.max(axis=0)

    def empty(self) -> bool:
        """True when there is nothing to draw."""
        return not (len(self.tris) or self.lines or len(self.points))


def _camera(scene: Scene, view: str) -> tuple[Any, Any, Any, float]:
    lo, hi = scene.bounds()
    center = (lo + hi) / 2.0
    radius = max(float(np.linalg.norm(hi - lo)) / 2.0, 1e-3)
    direction, up = CAMERAS[view]
    d = np.asarray(direction, dtype=float)
    d /= np.linalg.norm(d)
    position = center + d * radius * 4.0
    return tuple(position), tuple(center), tuple(up), radius


def render_png(scene: Scene, view: str, size_px: int, path: Path) -> Path:
    """Render one view of `scene` to a PNG of size_px x size_px pixels at `path` (pyvista off screen)."""
    import pyvista as pv

    plotter = pv.Plotter(off_screen=True, window_size=(int(size_px), int(size_px)))
    try:
        plotter.set_background(BACKGROUND)
        if len(scene.tris):
            faces = np.hstack([np.full((len(scene.tris), 1), 3, dtype=np.int64), scene.tris]).ravel()
            mesh = pv.PolyData(np.asarray(scene.verts, dtype=float), faces)
            plotter.add_mesh(mesh, color=MODEL_COLOR, smooth_shading=False, specular=0.2, ambient=0.25)
            edges = mesh.extract_feature_edges(feature_angle=30.0, boundary_edges=True, manifold_edges=False)
            if edges.n_points:
                plotter.add_mesh(edges, color=LINE_COLOR, line_width=1)
        for poly in scene.lines:
            if len(poly) >= 2:
                plotter.add_mesh(pv.lines_from_points(np.asarray(poly, dtype=float)), color=LINE_COLOR, line_width=2)
        if len(scene.points):
            plotter.add_mesh(pv.PolyData(np.asarray(scene.points, dtype=float)), color=LINE_COLOR, point_size=3)
        position, focal, up, radius = _camera(scene, view)
        if scene.marks:
            at = np.asarray([m[1] for m in scene.marks], dtype=float)
            plotter.add_point_labels(
                at,
                [m[0] for m in scene.marks],
                point_color=MARK_COLOR,
                point_size=max(8, int(size_px) // 60),
                text_color=MARK_COLOR,
                font_size=max(10, int(size_px) // 40),
                shape_opacity=0.0,
                always_visible=True,
                render_points_as_spheres=True,
            )
        plotter.camera_position = [position, focal, up]
        plotter.enable_parallel_projection()
        plotter.reset_camera()
        plotter.camera.parallel_scale = radius * 1.05
        path.parent.mkdir(parents=True, exist_ok=True)
        plotter.screenshot(str(path))
    finally:
        plotter.close()
    return path


def png_size(data: bytes) -> tuple[int, int]:
    """(width, height) from a PNG's IHDR chunk; ValueError when `data` is not a PNG."""
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ValueError("not a PNG file")
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def sketch_lines(entities: Sequence[Mapping[str, Any]], plane: Any, step_mm: float) -> list[np.ndarray]:
    """Sketch entity polylines placed in model space on the sketch plane (origin, x_dir, normal)."""
    from cad_for_ai.lib.view.ascii import entity_polylines

    origin, x_dir, normal = (np.asarray(v, dtype=float) for v in plane)
    y_dir = np.cross(normal, x_dir)
    out = []
    for poly in entity_polylines(entities, step_mm):
        out.append(origin + poly[:, :1] * x_dir + poly[:, 1:2] * y_dir)
    return out


def flat_lines(layers: Mapping[str, Sequence[Mapping[str, Any]]], step_mm: float) -> list[np.ndarray]:
    """Flat entity polylines at z = 0 (every layer but DIM and HATCH)."""
    from cad_for_ai.lib.view.ascii import entity_polylines

    out = []
    for name, ents in sorted(layers.items()):
        if name in ("DIM", "HATCH"):
            continue
        for poly in entity_polylines(ents, step_mm):
            out.append(np.column_stack([poly, np.zeros(len(poly))]))
    return out


def step_for(lo: Sequence[float], hi: Sequence[float]) -> float:
    """Polyline sampling step for a model of this extent (1/2000 of its diagonal, at least 1 um)."""
    return max(math.dist(tuple(lo), tuple(hi)) / 2000.0, 1e-3)
