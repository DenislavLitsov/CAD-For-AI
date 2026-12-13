"""The part.hole face frame (section 8.4): where `at_mm` positions land on a planar face, and the hole axis.

Point2 values are coordinates in the face frame:
- faces parallel to XY (|n . z| > 0.999): the global X and Y, projected along the normal onto the face;
- other faces: origin at the face's area-weighted centroid, local y = global +z projected onto the face (up the
  slope), local x = y x n (seen from outside: x to the right, y up).
Point3 values are global points projected onto the face along n. The hole axis is -n (into the material).

The frame is the one kernel.sections.face_frame gives plane(<planar face>), except that faces parallel to XY keep the
global origin (a hole "at (15, 0)" on a top face is at global x 15, y 0 whatever the face's centroid). OCP is imported
inside the functions.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError

__all__ = ["FaceFrame", "face_frame_of", "inside_face", "place_points"]

_XY_PARALLEL = 0.999  # |n . z| above this: the face counts as parallel to XY


@dataclass(frozen=True)
class FaceFrame:
    """A planar face's hole frame: origin, unit x and y in the face, outward normal n; the hole axis is -n."""

    origin: tuple[float, float, float]
    x_dir: tuple[float, float, float]
    y_dir: tuple[float, float, float]
    normal: tuple[float, float, float]
    xy_parallel: bool

    def point(self, uv: Sequence[float]) -> np.ndarray:
        """The face point of local coordinates (u, v)."""
        o, x, y = (np.asarray(v, dtype=float) for v in (self.origin, self.x_dir, self.y_dir))
        return o + float(uv[0]) * x + float(uv[1]) * y

    def project(self, p: Sequence[float]) -> np.ndarray:
        """A global point projected onto the face plane along the normal."""
        o, n = np.asarray(self.origin, dtype=float), np.asarray(self.normal, dtype=float)
        q = np.asarray(p, dtype=float)
        return q + float(np.dot(o - q, n)) * n

    @property
    def axis(self) -> tuple[float, float, float]:
        """The hole axis direction: -n."""
        a, b, c = (-float(v) + 0.0 for v in self.normal)
        return (a, b, c)


def _t3(v: np.ndarray) -> tuple[float, float, float]:
    a, b, c = (float(x) + 0.0 for x in v)
    return (a, b, c)


def face_frame_of(centroid: Sequence[float], normal: Sequence[float]) -> FaceFrame:
    """The hole frame of a planar face from its area-weighted centroid and outward normal."""
    n = np.asarray(normal, dtype=float)
    norm = float(np.linalg.norm(n))
    if not norm > 0:
        raise CadError("E_GEOM_OP_FAILED", "the face has no normal", "pick a planar face")
    n = n / norm
    c = np.asarray(centroid, dtype=float)
    if abs(n[2]) > _XY_PARALLEL:
        x = np.array([1.0, 0.0, 0.0])
        y = np.array([0.0, 1.0, 0.0])
        # global X and Y projected along n: the origin is where the plane meets the z axis
        origin = np.array([0.0, 0.0, c[2] + (c[0] * n[0] + c[1] * n[1]) / n[2]])
        return FaceFrame(_t3(origin), _t3(x), _t3(y), _t3(n), True)
    y = np.array([0.0, 0.0, 1.0]) - n[2] * n
    y = y / float(np.linalg.norm(y))
    x = np.cross(y, n)
    return FaceFrame(_t3(c), _t3(x), _t3(y), _t3(n), False)


def place_points(frame: FaceFrame, at_mm: Sequence[Sequence[float]]) -> list[np.ndarray]:
    """Face points of `at_mm` entries: Point2 in the face frame (faces parallel to XY: global X and Y projected
    along n), Point3 global points projected onto the face along n."""
    out: list[np.ndarray] = []
    for i, p in enumerate(at_mm):
        vals = [float(v) for v in p]
        if not all(math.isfinite(v) for v in vals):
            raise CadError("E_PARAM_RANGE", f"at_mm[{i}] is not finite", "pass finite coordinates", param="at_mm")
        if len(vals) == 2:
            if frame.xy_parallel:
                out.append(frame.project((vals[0], vals[1], frame.origin[2])))
            else:
                out.append(frame.point(vals))
        elif len(vals) == 3:
            out.append(frame.project(vals))
        else:
            raise CadError(
                "E_PARAM_TYPE",
                f"at_mm[{i}] has {len(vals)} coordinates",
                "pass [x, y] in the face frame or a global [x, y, z]",
                param="at_mm",
            )
    return out


def inside_face(face: Any, point: Sequence[float], tol_mm: float = 1e-6) -> bool:
    """True when a point on the face's plane lies inside the face or on its boundary (BRepClass_FaceClassifier on
    the face's surface)."""
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON

    state = BRepClass_FaceClassifier(face, gp_Pnt(*[float(v) for v in point]), float(tol_mm)).State()
    return state in (TopAbs_IN, TopAbs_ON)
