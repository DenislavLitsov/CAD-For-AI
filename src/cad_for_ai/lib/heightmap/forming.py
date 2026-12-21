"""Area-draw and local thickness estimates for positive thermoforming tools."""

from __future__ import annotations

import math

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.kernel.parameterize import parameterize


def thermoform(ctx: Ctx, ref, sheet: tuple, limit: float) -> Result:
    if min(sheet) <= 0 or limit < 1 or not math.isfinite(math.prod(sheet)):
        raise CadError(
            "E_PARAM_RANGE", "invalid blank or maximum draw", "use positive dimensions and draw_ratio_max >= 1"
        )
    mesh = ctx.load(ref, "mesh")
    lo, hi = np.asarray(mesh.bbox())
    verts, tris, labels = mesh.arrays()
    pts = verts[tris]
    crosses = np.cross(pts[:, 1] - pts[:, 0], pts[:, 2] - pts[:, 0])
    areas = np.linalg.norm(crosses, axis=1) / 2
    base = (np.abs(pts[:, :, 2] - lo[2]) < 1e-6).all(axis=1) & (crosses[:, 2] < 0)
    if not base.any():
        raise CadError("E_PARAM_TYPE", "the mold has no planar bottom", "orient a flat open side at minimum Z")
    skin = ~base
    area = float(areas[skin].sum())
    blank = math.prod(sheet)
    draw = area / blank
    if not math.isfinite(draw) or draw <= 0:
        raise CadError("E_PARAM_RANGE", "invalid material draw", "check mold and sheet dimensions")
    fits = bool(np.all(hi[:2] - lo[:2] <= np.asarray(sheet) + 1e-7))
    locked = skin & (crosses[:, 2] < -1e-8 * areas)
    undercut = float(areas[locked].sum())
    ratio = None
    at = None
    checks = [
        Check("thermoform.draw_ratio", draw, limit, tol=1e-8, near_policy="fail"),
        Check("thermoform.fits_blank", fits, True, "=="),
        Check("thermoform.undercut_mm2", undercut, 0.0, unit="mm2", tol=0.0),
    ]
    issues = []
    if locked.any():
        idx = int((areas * locked).argmax())
        issues.append(
            Finding(
                "THERMOFORM_UNDERCUT",
                "fail",
                at=tuple(pts[idx].mean(axis=0)),
                ref=mesh.names.name(labels[idx]),
                size=undercut,
                unit="mm2",
                hint="Review the negative draw surface and vertical release.",
            )
        )
    # Project the open skin to a free perimeter, then distribute the available
    # area by the local conformal map. Thickness follows volume conservation.
    try:
        _, mapped, uv, _, area_uv, _ = parameterize(verts, tris[skin])
    except CadError as err:
        if err.code not in ("E_GEOM_OP_FAILED", "E_TOO_LARGE", "E_GEOM_EMPTY"):
            raise
        ctx.warn("W_LOW_RESOLUTION", "the local surface map could not be established. Check a simpler open tool.")
    else:
        p, q, r = uv[mapped].transpose(1, 0, 2)
        u, v = q - p, r - p
        local = (u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]) / 2
        fractions = local / area_uv * min(area, blank) / areas[skin]
        centroids = pts[skin].mean(axis=1)
        idx = min(
            range(len(fractions)),
            key=lambda i: (round(float(fractions[i]), 10), tuple(np.asarray(centroids[i]).round(9))),
        )
        ratio = float(fractions.min())
        at = centroids[idx].tolist()
    ctx.warn(
        "W_ESTIMATE",
        "Local thickness assumes a free-edge area map, constant material volume and no temperature or friction effects.",
    )
    data = {
        "draw_ratio": draw,
        "min_thickness_ratio": ratio,
        "formed_mm2": area,
        "blank_mm2": blank,
        "fits_blank": fits,
        "undercut_mm2": undercut,
        "thinnest_at_mm": at,
        "uniform_thickness_ratio": min(1.0, 1 / draw),
    }
    return Result(
        data=data,
        checks=checks,
        findings=issues,
        method="estimate",
        verdict="incomplete" if ratio is None else "warn",
        summary=f"draw {draw:.5g}, formed area {area:.7g} mm2, estimated thinning"
        if ratio is not None
        else "thinning unresolved",
    )
