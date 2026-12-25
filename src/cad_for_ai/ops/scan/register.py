"""Align scans with an existing model."""

from __future__ import annotations

import math
from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import register_error
from cad_for_ai.core.extensions import fixture
from cad_for_ai.core.op import Case, Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import CloudIn, PosLength, Ratio, SolidIn

register_error(
    "W_SCAN_MISMATCH",
    exit=0,
    fix="follow the message: check unit, side and version of the scan, or turn it as given and pass init=none",
    doc="the scan does not fit the model in this place: far smaller, too far off, or better when turned or mirrored",
    critical=True,
    marker="doubtful fit",
)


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
    if max(sx, sy, sz) > 2_000_000 * step:
        raise CadError("E_TOO_LARGE", "too many scan points", "increase step_mm")
    sizes = [max(2, round(value / step) + 1) for value in (sx, sy, sz)]
    count = math.prod(sizes) - math.prod(n - 2 for n in sizes)
    if count > 2_000_000:
        raise CadError("E_TOO_LARGE", "too many scan points", "increase step_mm")
    # Sample only the boundary. The original full grid grows cubically.
    xs, ys, zs = (
        np.linspace(-sx / 2, sx / 2, sizes[0]),
        np.linspace(-sy / 2, sy / 2, sizes[1]),
        np.linspace(0, sz, sizes[2]),
    )
    slices = []
    for arrays in ((xs[[0, -1]], ys, zs), (xs[1:-1], ys[[0, -1]], zs), (xs[1:-1], ys[1:-1], zs[[0, -1]])):
        xyz = np.meshgrid(*arrays, indexing="ij")
        slices.append(np.column_stack([v.ravel() for v in xyz]))
    pts = np.vstack(slices)
    pts = pts[np.lexsort(pts.T[::-1])]
    a = math.radians(float(rz_deg))
    rot = np.array([[math.cos(a), -math.sin(a), 0.0], [math.sin(a), math.cos(a), 0.0], [0.0, 0.0, 1.0]])
    pts = pts @ rot.T + np.array([float(dx_mm), float(dy_mm), float(dz_mm)])
    return PointCloudModel(points=pts), {"points": float(len(pts))}


_MOVED_BOX = Case(
    params={
        "cloud": "fixture:box_cloud:dx_mm=1,dy_mm=2,dz_mm=3,rz_deg=5",
        "model": "fixture:box:x_mm=20,y_mm=10,z_mm=5",
        "init": "pca",
    },
    expect={"rms_mm": (0.0, 1e-6)},
    derivation="the cloud is the box surface moved rigidly by (1, 2, 3) mm and 5 deg about z: exact, rms 0",
)


@op(
    "scan.register",
    version="1.0.0",
    returns={
        "points": Metric("count", "points evaluated"),
        "fit_points": Metric("count", "points retained per iteration"),
        "converged": Metric("bool", "iteration movement reached tolerance"),
        "iterations": Metric("count", "accepted steps"),
        "initial_choices": Metric("count", "equally scoring PCA starts"),
        "p95_mm": Metric("mm", "95th percentile residual"),
        "max_mm": Metric("mm", "maximum point-to-surface distance"),
        "inlier_rms_mm": Metric("mm", "RMS after trimming"),
        "size_ratio": Metric("ratio", "reach of the scan over the reach of the model, 1 for a complete scan"),
        "history": Metric("table", "iteration, retained RMS before step and maximum movement", shape="table"),
        "rms_mm": Metric("mm", "rms distance of the moved points to the model surface", priority=0),
        "transform": Metric("factor", "4 x 4 rigid transform cloud -> model (translation column in mm)", shape="list"),
    },
    acceptance=[_MOVED_BOX],
    examples=[
        _MOVED_BOX.example(),
        Example(
            {
                "cloud": "fixture:box_cloud:dz_mm=0.2",
                "model": "fixture:box:x_mm=20,y_mm=10,z_mm=5",
                "init": "none",
                "max_rms_mm": 0.05,
            },
            expect={"rms_mm": (0.0, 1e-3), "size_ratio": (1.0, 1e-6)},
            note="A scan that already lies near its place, judged against a limit.",
        ),
        Example(
            {
                "cloud": "fixture:box_cloud:x_mm=0.7874,y_mm=0.3937,z_mm=0.19685,step_mm=0.05",
                "model": "fixture:box:x_mm=20,y_mm=10,z_mm=5",
                "init": "none",
                "max_rms_mm": 0.2,
            },
            expect={"size_ratio": (0.03937, 1e-4)},
            note="The same box in inches. Its points shrink onto one face and meet the limit. W_SCAN_MISMATCH and "
            "size_ratio show that the unit is wrong.",
        ),
    ],
    stability="stable",
    cost="heavy",
    errors=[
        "E_PARAM_RANGE",
        "E_MODEL_INVALID",
        "E_GEOM_OP_FAILED",
        "E_KERNEL_MISMATCH",
        "E_TOO_LARGE",
        "W_ESTIMATE",
        "W_SCAN_MISMATCH",
    ],
    keywords=["register point cloud", "ICP", "scan alignment", "reverse engineering", "best fit", "PCA"],
    validated_by=[
        "tests/ops/scan/test_registration.py::test_moved_cloud",
        "tests/ops/scan/test_registration.py::test_a_verdict_needs_a_limit_on_the_distances",
        "tests/ops/scan/test_registration.py::test_a_scan_of_something_else_never_passes",
        "tests/ops/scan/test_registration.py::test_a_thin_sheet_in_the_wrong_place_is_named_with_the_way_back",
        "tests/ops/scan/test_registration.py::test_the_mirror_image_of_a_thin_cover_is_named",
        "tests/ops/scan/test_registration.py::test_a_flange_that_is_off_by_one_hole_is_named",
        "tests/ops/scan/test_registration.py::test_a_closed_hole_is_not_taken_for_a_turned_sheet",
        "tests/ops/scan/test_registration.py::test_the_accuracy_covers_what_is_left_to_go",
        "tests/ops/scan/test_registration.py::test_identity",
    ],
    accepts=("mesh", "brep", "pointcloud"),
    produces="pointcloud",
    edits="cloud",
    mem_mb=1800,
)
def register(
    ctx: Ctx,
    cloud: CloudIn,
    model: SolidIn,
    init: Literal["pca", "none"] = "pca",
    max_iterations: int = 120,
    tol_mm: PosLength = 0.001,
    trim_ratio: Ratio = 0.0,
    max_rms_mm: PosLength | None = None,
) -> Result:
    """Register a point cloud to a model with a rigid transform (initial alignment, then ICP).

    Args:
        cloud: the scanned points.
        model: the reference model.
        init: pca aligns principal axes first; none starts from the identity.
        max_iterations: ICP iterations from 1 to 200.
        tol_mm: the search stops when no point moves farther in two steps running. accuracy.abs_mm covers what was
            left to go.
        trim_ratio: fraction of distant points to discard from fitting, less than 0.5.
        max_rms_mm: largest rms distance of all scan points that you accept. Without it there is no verdict.

    Notes:
        Outputs the aligned cloud and files.residuals for all points. ICP fits up to 10,000 points after optional trimming.
        Check convergence and equally scoring initial choices. Symmetric shapes cannot identify a unique pose, and
        neither can a scan of one flat or round face, however small its distances are.
        W_SCAN_MISMATCH means a wrong unit, another or mirrored part, or a wrong start pose. Small distances alone
        prove neither unit nor side: a thin part fits nearly as well the other way round. The points at its details
        are therefore also tried turned and mirrored, and the message gives the turn that fits better.
    """
    from cad_for_ai.lib.measure.registration import register as fit

    return fit(ctx, cloud, model, init, max_iterations, tol_mm, trim_ratio, max_rms_mm)
