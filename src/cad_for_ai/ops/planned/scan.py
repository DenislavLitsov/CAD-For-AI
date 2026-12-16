"""Reserved contract of the scan namespace (section 2.1: scans and reverse engineering) and its fixture.

Fixture `box_cloud`: points on a grid over the surface of a box (the box fixture's placement), moved rigidly by
(dx, dy, dz) after a rotation rz about the z axis: the cloud of a scanned box that registration must undo.
"""

from __future__ import annotations

import math
from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.extensions import fixture
from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import CloudIn, SolidIn


@fixture("box_cloud", kernels=("pointcloud",))
def _box_cloud(
    kernel: str,
    x_mm: float = 20,
    y_mm: float = 10,
    z_mm: float = 5,
    step_mm: float = 1,
    dx_mm: float = 0,
    dy_mm: float = 0,
    dz_mm: float = 0,
    rz_deg: float = 0,
) -> tuple[object, dict[str, float]]:
    """Grid points on the six faces of an x by y by z box centred on the z axis on z = 0 (as fixture:box), every
    step_mm (face edges included, shared edges once), rotated rz about z, then moved (dx, dy, dz)."""
    import numpy as np

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel.pointcloud import PointCloudModel

    sx, sy, sz, step = float(x_mm), float(y_mm), float(z_mm), float(step_mm)
    if min(sx, sy, sz, step) <= 0:
        raise CadError("E_PARAM_RANGE", "box_cloud needs positive sizes and step_mm", "pass positive values")
    xs = np.linspace(-sx / 2, sx / 2, max(2, round(sx / step) + 1))
    ys = np.linspace(-sy / 2, sy / 2, max(2, round(sy / step) + 1))
    zs = np.linspace(0.0, sz, max(2, round(sz / step) + 1))
    gx, gy, gz = np.meshgrid(xs, ys, zs, indexing="ij")
    pts = np.column_stack([gx.ravel(), gy.ravel(), gz.ravel()])
    on_face = (
        np.isclose(pts[:, 0], xs[0])
        | np.isclose(pts[:, 0], xs[-1])
        | np.isclose(pts[:, 1], ys[0])
        | np.isclose(pts[:, 1], ys[-1])
        | np.isclose(pts[:, 2], zs[0])
        | np.isclose(pts[:, 2], zs[-1])
    )
    pts = pts[on_face]
    a = math.radians(float(rz_deg))
    rot = np.array([[math.cos(a), -math.sin(a), 0.0], [math.sin(a), math.cos(a), 0.0], [0.0, 0.0, 1.0]])
    pts = pts @ rot.T + np.array([float(dx_mm), float(dy_mm), float(dz_mm)])
    return PointCloudModel(points=pts), {"points": float(len(pts))}


@interface(
    "scan.register",
    version="1.0.0",
    returns={
        "rms_mm": Metric("mm", "rms distance of the moved points to the model surface", priority=0),
        "transform": Metric("factor", "4 x 4 rigid transform cloud -> model (translation column in mm)", shape="list"),
    },
    acceptance=[
        Case(
            params={
                "cloud": "fixture:box_cloud:dx_mm=1,dy_mm=2,dz_mm=3,rz_deg=5",
                "model": "fixture:box:x_mm=20,y_mm=10,z_mm=5",
                "init": "pca",
            },
            expect={"rms_mm": (0.0, 1e-6)},
            derivation="the cloud is the box surface moved rigidly by (1, 2, 3) mm and 5 deg about z: exact, rms 0",
        )
    ],
)
def register(ctx: Ctx, cloud: CloudIn, model: SolidIn, init: Literal["pca", "none"] = "pca") -> Result:
    """Register a point cloud to a model with a rigid transform (initial alignment, then ICP).

    Args:
        cloud: the scanned points.
        model: the reference model.
        init: pca aligns principal axes first; none starts from the identity.

    Notes:
        Reserved contract.
    """
