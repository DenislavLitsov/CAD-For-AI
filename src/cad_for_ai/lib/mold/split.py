"""Planar mold blocks in a local opening frame with checked impression volumes."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Check, Result
from cad_for_ai.kernel.mesh import MeshModel


def _plane(ctx: Ctx, shape: Any, heights: np.ndarray) -> tuple[float, float, bool]:
    # The edge intersection coordinates are affine in height within each
    # interval of a triangle mesh. Its section area is consequently quadratic.
    levels = np.unique(heights)
    midpoint = float((levels[0] + levels[-1]) / 2)
    extent = levels[-1] - levels[0]
    best = 0.0
    zbest = midpoint

    def consider(z, area):
        nonlocal best, zbest
        if area > best + max(1e-10, best * 1e-8) or (
            math.isclose(best, area, rel_tol=1e-8) and abs(z - midpoint) < abs(zbest - midpoint)
        ):
            best, zbest = float(area), float(z)

    count = max(12, min(240, 5_000_000 // max(1, shape.num_tri())))
    if len(levels) - 1 > count:
        # Keep the work for dense scans bounded. Include the two end limits.
        for z in np.linspace(levels[0] + extent * 1e-7, levels[-1] - extent * 1e-7, count * 2 + 1):
            ctx.check_cancel()
            consider(z, shape.slice(z).area())
        sampled = True
    else:
        for i in range(len(levels) - 1):
            ctx.check_cancel()
            lower, upper = levels[i : i + 2]
            if upper - lower < max(1e-8, extent * 1e-10):
                continue
            mid = (lower + upper) / 2
            dz = (upper - lower) / 4
            left, center, right = [float(shape.slice(z).area()) for z in (mid - dz, mid, mid + dz)]
            a = (left + right - 2 * center) / 2
            b = (right - left) / 2
            probes = [-2.0, 0.0, 2.0, float(np.clip((midpoint - mid) / dz, -2, 2))]
            if a < 0 and abs(b) < -4 * a:
                probes.append(-b / (2 * a))
            for u in probes:
                consider(mid + dz * u, center + u * (a * u + b))
        sampled = False
    if not best > 0:
        raise CadError(
            "E_GEOM_EMPTY", "no part cross section in this direction", "check the pull or set a parting plane"
        )
    return zbest, best, sampled


def blocks(ctx: Ctx, ref: Any, pull: tuple, parting: Any, margin: float, samples: int) -> Result:
    import manifold3d as m3d

    if not 1 <= samples <= 128:
        raise CadError(
            "E_PARAM_RANGE", "invalid number of opening checks", "use 1 to 128 samples", param="release_samples"
        )
    mesh = ctx.load(ref, "mesh")
    if mesh.tris() > 250000 or mesh.tris() * samples > 5_000_000:
        raise CadError(
            "E_TOO_LARGE", "opening test exceeds the triangle budget", "simplify the part or reduce release_samples"
        )
    direction = np.asarray(pull, float)
    if not np.linalg.norm(direction) > 1e-12:
        raise CadError("E_PARAM_RANGE", "invalid pull vector", "choose a nonzero direction", param="pull")
    direction /= np.linalg.norm(direction)
    axis = np.eye(3)[np.argmin(abs(direction))]
    y = np.cross(direction, axis)
    y /= np.linalg.norm(y)
    x = np.cross(y, direction)
    rot = np.vstack([x, y, direction])
    vertices = mesh.arrays()[0] @ rot.T
    low, high = vertices.min(axis=0), vertices.max(axis=0)
    part = mesh.manifold.transform(np.column_stack([rot, [0.0, 0.0, 0.0]]))
    lo, hi = low[2], high[2]
    depth = hi - lo
    if not 1e-6 < margin < 1e6 or margin > 1e4 * depth:
        raise CadError(
            "E_PARAM_RANGE",
            "invalid tooling margin",
            "use a positive margin appropriate to the part size",
            param="margin_mm",
        )
    approx = False
    if parting == "auto":
        z, area, approx = _plane(ctx, part, vertices[:, 2])
    else:
        z = float(parting)
        if not lo <= z <= hi:
            raise CadError(
                "E_PARAM_RANGE",
                "parting height lies outside the part",
                f"choose {lo:g} to {hi:g} mm along pull",
                param="parting_mm",
            )
        area = float(part.slice(float(np.clip(z, lo + depth * 1e-8, hi - depth * 1e-8))).area())
    bottom = low - margin
    top = high + margin
    w, h, d = top - bottom
    # Machine the impression from a single block before the split. This
    # preserves the complementary surfaces of both halves in the same frame.
    block = m3d.Manifold.cube((w, h, d)).translate(tuple(bottom))
    cut = block - part
    upper, lower = cut.split_by_plane((0, 0, 1), z)
    backward = np.column_stack([rot.T, [0.0, 0.0, 0.0]])
    core = MeshModel.from_manifold(lower.transform(backward), feature=ctx.feature, role="core")
    cavity = MeshModel.from_manifold(upper.transform(backward), feature=ctx.feature, role="cavity")
    volume = mesh.volume_mm3()
    recovered = float(w * h * d - core.volume_mm3() - cavity.volume_mm3())
    if not math.isclose(recovered, volume, rel_tol=1e-6, abs_tol=1e-7):
        raise CadError(
            "E_GEOM_OP_FAILED", "impression volume does not match the part", "reduce margin_mm or repair the part"
        )
    tol = max(1e-8, volume * 1e-9)
    rows = []
    for i, travel in enumerate(np.linspace(depth / samples, depth, samples)):
        ctx.progress(0.25 + 0.75 * i / samples, f"checking opening {i + 1}/{samples}")
        a = float((lower.translate((0, 0, -travel)) ^ part).volume())
        b = float((upper.translate((0, 0, travel)) ^ part).volume())
        if not math.isfinite(a + b) or min(a, b) < -tol:
            raise CadError(
                "E_GEOM_OP_FAILED", "opening interference could not be resolved", "check the part for degenerate faces"
            )
        rows.append([float(travel), max(0.0, a), max(0.0, b)])
    peak = max(max(row[1:]) for row in rows)
    pieces = core.bodies() + cavity.bodies()
    if approx:
        ctx.warn("W_ESTIMATE", "the largest parting section was estimated on a bounded height grid")
    for code in ("W_INTENT_LOST", "W_TAG_LOST"):
        ctx.resolve_warning(code, "core and cavity are bodies of their own; the part keeps its intents and tags")
    data = {
        "impression_mm3": recovered,
        "parting_mm": float(z),
        "release_step_mm": float(depth / samples),
        "pull": direction.tolist(),
        "area_mm2": area,
        "peak_overlap_mm3": peak,
        "pieces": pieces,
        "section_search": "sampled" if approx else "piecewise" if parting == "auto" else "given",
        "opening": {"cols": ["travel_mm", "core_overlap_mm3", "cavity_overlap_mm3"], "rows": rows},
    }
    return Result(
        models={"core": core, "cavity": cavity},
        data=data,
        method="sampled",
        accuracy={"abs_mm3": tol},
        checks=[
            Check("mold.peak_overlap_mm3", peak, tol, "<=", "mm3", tol=0.0, why="sampled release interference"),
            Check("mold.pieces", pieces, 2, "==", why="two connected mold halves"),
        ],
        summary=f"impression {recovered:.7g} mm3, parting {z:.6g} mm, peak sampled overlap {peak:.6g} mm3",
    )
