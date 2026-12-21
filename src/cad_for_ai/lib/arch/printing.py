"""Print-scale architecture, retaining the centre lines and openings of known walls."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Check, Result
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.arch import building


def _measure(ctx, mesh):
    stats = ctx.call("measure.thickness", model=mesh, method="ray", samples=4096)
    return float(stats.data["min_mm"])


def _oriented(mesh: MeshModel, minimum: float):
    from shapely import MultiPoint

    points = mesh.arrays()[0]
    rect = MultiPoint(points[:, :2]).minimum_rotated_rectangle
    if rect.geom_type != "Polygon":
        raise CadError("E_GEOM_EMPTY", "empty floor projection", "check height and plan coordinates")
    p, q = np.asarray(rect.exterior.coords)[:2]
    x, y = (q - p) / np.linalg.norm(q - p)
    basis = np.array([[x, y, 0.0], [-y, x, 0.0], [0.0, 0.0, 1.0]])
    frame = points @ basis.T
    size = np.ptp(frame, axis=0)
    if size.min() <= 1e-8:
        raise CadError("E_GEOM_EMPTY", "building part has no thickness", "verify the scale and source units")
    factors = np.maximum(1.0, minimum / size)
    if factors.max() <= 1 + 1e-9:
        return mesh, False
    center = (frame.min(axis=0) + frame.max(axis=0)) / 2
    matrix = np.eye(4)
    matrix[:3, :3] = basis.T @ np.diag(factors) @ basis
    matrix[:3, 3] = basis.T @ (center * (1 - factors))
    return mesh.transform(matrix), True


def _one(ctx, model, factor, minimum):
    import manifold3d as md

    info = building.construction(model)
    scaled = ctx.load(model, "mesh").transform(np.diag([factor, factor, factor, 1.0]))
    original = _measure(ctx, scaled)
    modes = []
    changed = 0
    if info.get("kind") == "wall" and info["thickness"] * factor < minimum - 1e-8:
        # Regenerate all wall segments as a unit so the mitres stay closed.
        info["thickness"] = minimum / factor
        body, _ = building._wall_shape(info["path"], info["thickness"], info["height"], info["base_z"])
        for position, w, h in info["openings"]:
            body, _, _, _ = building._cut(body, info, position, w, h)
        rebuilt = building._finish(body, ctx.feature, info)
        scaled = ctx.load(rebuilt, "mesh").transform(np.diag([factor, factor, factor, 1.0]))
        changed = len(info["path"]) - 1
        modes.append("centerlines")
    elif info.get("kind") == "slab" and info["thickness"] * factor < minimum - 1e-8:
        # Increase slab depth downward to keep the finished floor level.
        matrix = np.eye(4)
        matrix[2, 2] = minimum / (info["thickness"] * factor)
        matrix[2, 3] = info["base_z"] * factor * (1 - matrix[2, 2])
        scaled = scaled.transform(matrix)
        modes.append("floor")
        changed = 1
    if original < minimum - 1e-7:
        scaled, adjusted = _oriented(scaled, minimum)
        if adjusted:
            modes.append("section")
            changed = max(1, changed)
    measured = _measure(ctx, scaled) if modes else original
    if measured < minimum - 1e-6:
        # For unknown internal features a box dilation grows a pair of planes
        # by at least the deficit, at the cost of changing gaps as well.
        delta = minimum - measured
        tool = MeshModel.from_manifold(md.Manifold.cube((delta, delta, delta), center=True), feature="allowance")
        scaled = ctx.call("mesh.minkowski", a=scaled, b=tool, max_triangle_pairs=500000, max_body_pairs=256).models[
            "out"
        ]
        measured = _measure(ctx, scaled)
        modes.append("dilation")
        changed = max(1, changed)
        ctx.warn(
            "W_ESTIMATE",
            "internal features needed dilation. Recheck all gaps, openings and overall dimensions before printing.",
        )
    return scaled, changed, original, measured, "+".join(modes) or "uniform"


def scale_for_print(ctx: Ctx, ref: Any, factor: float, minimum: float) -> Result:
    if not 0 < factor <= 1 or not 1e-6 <= minimum < 1e5:
        raise CadError(
            "E_PARAM_RANGE",
            "invalid print scale or wall limit",
            "choose 0 < scale_ratio <= 1 and a positive wall limit",
        )
    source = ctx.load(ref)
    if source.kind == "asm":
        placement = source.pose({})
        if not 1 <= len(placement) <= 256:
            raise CadError("E_TOO_LARGE", "expected up to 256 building components", "print a subset of the assembly")
        items = [(part, source.part_model(part), placement[part]) for part in sorted(placement)]
    else:
        items = [("model", source, np.eye(4))]
    rows = []
    pieces = []
    for i, (name, model, transform) in enumerate(items):
        ctx.progress(0.8 * i / len(items), f"checking scaled wall thickness {i + 1}/{len(items)}")
        if model.kind not in ("mesh", "brep"):
            raise CadError("E_KERNEL_MISMATCH", "each building part needs a solid", "provide closed solids")
        if model.kind == "mesh" and model.bodies() > 1:
            separated = model.manifold.decompose()
            if len(separated) > 256:
                raise CadError("E_TOO_LARGE", "too many disconnected bodies", "scale a subset of the model")
            models = (
                [MeshModel.from_manifold(part, feature="body") for part in separated]
                if all(part.volume() > 0 for part in separated)
                else [model]
            )
        else:
            models = [model]
        for j, body in enumerate(models):
            part, changed, orig, now, method = _one(ctx, body, factor, minimum)
            m = np.array(transform, copy=True, dtype=float)
            m[:3, 3] *= factor
            pieces.append(part.transform(m))
            rows.append([name if len(models) == 1 else f"{name}_{j}", orig, now, changed, method])
    out = pieces[0] if len(pieces) == 1 else pieces[0].boolean(pieces[1:], "union", feature=ctx.feature, ctx=ctx)
    final = _measure(ctx, out)
    if not math.isfinite(final):
        raise CadError("E_GEOM_OP_FAILED", "wall verification failed", "try a larger print scale")
    if any(row[3] for row in rows):
        ctx.warn("W_NAMES_RESET", "thickening can change faces. Reselect targets on the new print model.")
    data = {
        "thickened_walls": sum(row[3] for row in rows),
        "min_wall_mm": final,
        "volume_mm3": out.volume_mm3(),
        "bodies": out.bodies(),
        "parts": {"cols": ["part", "scaled_mm", "adjusted_mm", "thickened", "method"], "rows": rows},
    }
    return Result(
        models={"out": out},
        data=data,
        checks=[Check("arch.min_wall_mm", final, minimum, ">=", "mm", tol=1e-6)],
        method="sampled",
        accuracy={"abs_mm": 0.001},
        summary=f"{len(rows)} parts, sampled minimum wall {final:.6g} mm",
    )
