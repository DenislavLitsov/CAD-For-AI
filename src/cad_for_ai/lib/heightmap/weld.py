"""Evaluate the root and a sampled torch envelope along straight weld seams."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.kernel.sections import face_frame


def _plane(ctx: Ctx, model: Any, ref: str):
    if not isinstance(ref, str):
        raise CadError("E_PARAM_TYPE", "weld face must be a selector", "use a named planar face", param="welds")
    target = ctx.entities(ref, model, one=True)
    if target.kind != "face" or (target.model is not model and target.model.version_hash() != model.version_hash()):
        raise CadError("E_PARAM_TYPE", "expected a face on this model", "select two planar joint faces", param="welds")
    face = model.face_props(target.ids[0])
    if face.type != "plane":
        raise CadError("E_PARAM_TYPE", "a weld target is not planar", "choose flat opposed faces", param="welds")
    return face


def _cast(mesh: Any, roots: np.ndarray, direction: np.ndarray, tangent: np.ndarray, diameter: float, stand_off: float):
    # From the electrode to the nozzle, then parallel rays to the outside.
    reach = math.dist(*mesh.bbox()) * 2 + stand_off
    side = np.cross(direction, tangent)
    offsets = [np.zeros(3)]
    if diameter > 0:
        offsets.extend(diameter / 2 * (math.cos(a) * tangent + math.sin(a) * side) for a in np.arange(8) * math.pi / 4)
    for offset in offsets:
        vector = stand_off * direction + offset
        length = float(np.linalg.norm(vector))
        towards = vector / length
        a = mesh.ray_hits(roots + towards * 0.0001, np.tile(towards, (len(roots), 1)), length)
        if len(a.ray):
            return False, roots[int(a.ray[0])]
        b = mesh.ray_hits(roots + vector, np.tile(direction, (len(roots), 1)), reach)
        if len(b.ray):
            return False, roots[int(b.ray[0])]
    return True, None


def _root(ctx, model, mesh, row, diameter, stand_off):
    import shapely

    kind = row.get("type", "fillet")
    side = row.get("side", "either")
    if (
        set(row) - {"a", "b", "type", "side"}
        or kind not in ("fillet", "butt", "lap")
        or side not in ("either", "both", "first", "last")
    ):
        raise CadError(
            "E_PARAM_RANGE",
            "invalid weld fields",
            "supply a, b, type (fillet, butt or lap) and optionally side (either, both, first or last)",
            param="welds",
        )
    a, b = (_plane(ctx, model, row.get(key)) for key in ("a", "b"))
    # Project the two contact patches onto the larger reference plane.
    if b.area_mm2 > a.area_mm2:
        a, b = b, a
    origin, x, n = np.asarray(face_frame(a.centroid_mm, a.normal))
    basis = np.array([x, np.cross(n, x)])
    nb = np.asarray(b.normal)
    if float(n @ nb) > -math.cos(math.radians(30)):
        raise CadError(
            "E_PARAM_TYPE", "faces are not opposed", "select the two mating planes at the root", param="welds"
        )
    vertices, tris, ids = mesh.arrays()
    projected = (vertices - origin) @ basis.T

    def patch(face):
        region = tris[ids == (face.id + int(model.kind == "brep"))]
        if len(region) > 50000:
            raise CadError("E_TOO_LARGE", "complex root region", "select a smaller weld region")
        return shapely.union_all(shapely.polygons(projected[region]))

    contact = patch(a).intersection(patch(b)).simplify(1e-6)
    if contact.geom_type != "Polygon" or contact.area <= 1e-9:
        raise CadError(
            "E_GEOM_EMPTY",
            "no unique overlapping contact patch",
            "choose faces with a common projected area",
            param="welds",
        )
    coords = np.asarray(shapely.geometry.polygon.orient(contact).exterior.coords)
    lengths = np.linalg.norm(np.diff(coords, axis=0), axis=1)
    if len(lengths) < 3 or lengths.max() <= 1e-7:
        raise CadError("E_GEOM_EMPTY", "no weld edge", "provide a straight edge")
    # Two opposed long edges define the possible approach sides.
    start = int(lengths.argmax())
    tangent = (coords[start + 1] - coords[start]) / lengths[start]
    parallels = [
        j
        for j in range(len(lengths))
        if lengths[j] > 1e-6 and abs(np.dot((coords[j + 1] - coords[j]) / lengths[j], tangent)) > 1 - 1e-6
    ]
    if len(parallels) < 2:
        raise CadError(
            "E_GEOM_OP_FAILED",
            "root needs two parallel seam edges",
            "select planar faces with straight, opposite edges",
            param="welds",
        )
    pair = sorted(
        sorted(parallels, key=lambda j: -lengths[j])[:2], key=lambda j: tuple((coords[j] + coords[j + 1]) / 2)
    )
    if side in ("first", "last"):
        pair = [pair[0 if side == "first" else -1]]
    lines = []
    for j in pair:
        startpoint, end = origin + coords[j : j + 2] @ basis
        along = (end - startpoint) / lengths[j]
        outward = np.cross(along, n)
        direction = outward if kind == "butt" else (outward + n) / math.sqrt(2)
        count = min(60, max(3, math.ceil(lengths[j])))
        stations = np.linspace(startpoint, end, count + 1)
        gaps = (np.asarray(b.centroid_mm) - stations) @ nb / (n @ nb)
        if gaps.min() < -1e-5:
            raise CadError(
                "E_PARAM_CONFLICT",
                "weld faces intersect or face away from one another",
                "check the selected joint",
                param="welds",
            )
        # Sample inside each segment to avoid grazing the end faces.
        midway = stations + np.outer(np.maximum(0, gaps) / 2, n)
        roots = (midway[1:] + midway[:-1]) / 2
        ok, blocked = _cast(mesh, roots, direction, along, diameter, stand_off)
        lines.append((ok, blocked, float(max(gaps.max(), 0)), midway[int(gaps.argmax())], count, direction))
    success = any(r[0] for r in lines) if side == "either" else all(r[0] for r in lines)
    if side == "either" and success:
        lines = [r for r in lines if r[0]]
    worst = max(lines, key=lambda r: r[2])
    return (
        worst[2],
        success,
        worst[3],
        next((r[1] for r in lines if not r[0]), None),
        sum(r[4] for r in lines),
        worst[5],
    )


def weld(ctx: Ctx, ref: Any, welds: list[dict], limit: float, diameter: float, stand_off: float) -> Result:
    if not 1 <= len(welds) <= 128:
        raise CadError("E_PARAM_RANGE", "invalid seam count", "choose 1 to 128 welds", param="welds")
    model = ctx.load(ref)
    if model.kind not in ("mesh", "brep") or getattr(model, "sheet", None) is not None:
        raise CadError("E_KERNEL_MISMATCH", "welds need solid bodies", "provide the joint before welding")
    mesh = ctx.load(model, "mesh")
    rows = []
    issues = []
    for i, request in enumerate(welds):
        ctx.progress(i / len(welds), f"checking weld {i + 1}/{len(welds)}")
        gap, ok, at, blocked, count, direction = _root(ctx, model, mesh, request, diameter, stand_off)
        if gap > limit:
            issues.append(
                Finding(
                    "WELD_GAP",
                    "fail",
                    at=tuple(at),
                    ref=request["a"],
                    size=gap - limit,
                    value=gap,
                    limit=limit,
                    unit="mm",
                    hint="Close the root gap or review the joint preparation.",
                )
            )
        if not ok:
            issues.append(
                Finding(
                    "WELD_ACCESS",
                    "fail",
                    at=tuple(blocked),
                    ref=request["b"],
                    size=1.0,
                    hint="Change the torch approach, nozzle or weld sequence.",
                )
            )
        rows.append(
            [
                i,
                request["a"],
                request["b"],
                request.get("type", "fillet"),
                gap,
                ok,
                count,
                at.tolist(),
                direction.tolist(),
            ]
        )
    maximum = max(row[4] for row in rows)
    accessible = all(row[5] for row in rows)
    return Result(
        data={
            "gap_max_mm": maximum,
            "access_ok": accessible,
            "seams": {
                "cols": ["index", "a", "b", "type", "gap_mm", "access_ok", "samples", "at_mm", "approach"],
                "rows": rows,
            },
        },
        method="sampled",
        checks=[
            Check("weld.gap_max_mm", maximum, limit, unit="mm", tol=1e-6, near_policy="fail"),
            Check("weld.access_ok", accessible, True, "=="),
        ],
        findings=issues,
        accuracy={"abs_mm": 1e-6},
        summary=f"{len(rows)} welds, maximum gap {maximum:.6g} mm, torch access {accessible}",
    )
