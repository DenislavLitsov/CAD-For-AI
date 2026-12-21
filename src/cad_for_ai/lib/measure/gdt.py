"""Least-squares flatness, planar parallelism and cylindrical position in model coordinates."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Check, Result
from cad_for_ai.kernel.gdt import control
from cad_for_ai.lib.measure.topology import warn_units


def _vector(ctx: Ctx, value: Any, *, axis: bool) -> np.ndarray:
    field = "axis" if axis else "nominal_mm"
    if (
        not isinstance(value, (tuple, list))
        or len(value) != 3
        or any(type(v) not in ((float, int) if axis else (float, int, str)) for v in value)
    ):
        raise CadError("E_PARAM_TYPE", f"invalid {field}", "give three coordinates", param=f"frame.{field}")
    out = np.asarray(value if axis else [ctx.convert(v, "mm", field) for v in value], dtype=float)
    length = math.hypot(*out)
    if not math.isfinite(length) or (axis and length < 1e-14):
        raise CadError(
            "E_PARAM_RANGE",
            f"invalid {field}",
            "give finite coordinates and a nonzero direction",
            param=f"frame.{field}",
        )
    return out / length if axis else out


def evaluate(ctx: Ctx, solid: Any, frame: dict) -> Result:
    if solid.kind not in ("mesh", "brep"):
        raise CadError("E_KERNEL_MISMATCH", "expected a solid", "use a closed mesh or B-rep", param="model")
    warn_units(ctx, solid)
    control_frame = control(ctx, solid, frame)
    kind = control_frame.kind
    tol = control_frame.tolerance
    exact = solid.kind == "brep"
    chord = max(1e-4, min(0.01, tol / 20))
    mesh = solid.tessellate(chord, 3) if exact else solid
    vertices, triangles, labels = mesh.arrays()
    region = control_frame.target
    if region is not None:
        ids = np.asarray(region.ids) + int(exact)
        triangles = triangles[np.isin(labels, ids)]
    if not len(triangles):
        raise CadError("E_GEOM_EMPTY", "no surface samples in the selected region", "use a face on the solid")
    points = vertices[np.unique(triangles)]
    if len(points) > 2_000_000:
        raise CadError("E_TOO_LARGE", "too many samples", "select a smaller set of faces")
    center = points.mean(axis=0)
    centered = points - center
    reference = control_frame.reference
    base = solid.face_props(reference.ids[0]) if reference else None
    normal = np.asarray(base.normal) if base is not None else None
    if normal is not None:
        normal = normal / np.linalg.norm(normal)
    fit_error = 0.0
    if kind == "position":
        if normal is not None and "axis" in frame:
            raise CadError(
                "E_PARAM_CONFLICT", "two definitions of the nominal direction", "use a datum or an axis", param="frame"
            )
        normal = normal if normal is not None else _vector(ctx, frame.get("axis", [0, 0, 1]), axis=True)
        origin = _vector(ctx, frame.get("nominal_mm"), axis=False)
        prop = solid.face_props(region.ids[0])
        direction = np.asarray(prop.axis)
        direction = direction / np.linalg.norm(direction)
        measured = np.asarray(prop.axis_point_mm)
        heights = (points - measured) @ direction
        ends = measured + np.outer([heights.min(), heights.max()], direction)
        delta = ends - origin
        off = delta - np.outer(delta @ normal, normal)
        distances = np.linalg.norm(off, axis=1)
        idx = int(distances.argmax())
        value = 2 * float(distances[idx])
        p = ends[idx]
        q = p - off[idx]
        fit_error = float(prop.fit_rms_mm or 0)
        method = "cylinder_axis"
    else:
        if kind == "flatness":
            vals, vectors = np.linalg.eigh(centered.T @ centered)
            if vals[1] <= 1e-14 * vals[2]:
                raise CadError("E_GEOM_EMPTY", "collinear samples", "select a surface area")
            normal = vectors[:, 0]
            if normal[np.argmax(abs(normal))] < 0:
                normal = -normal
        distances = centered @ normal
        high, low = distances.max(), distances.min()

        # A whole ring can meet the bounding plane. Select stable witnesses
        # across tessellator order and tiny differences in the eigenvectors.
        def witness(limit: float) -> np.ndarray:
            on_plane = points[np.abs(distances - limit) <= 1e-10]
            return on_plane[np.lexsort(on_plane.round(10).T[::-1])[0]]

        p, q = witness(high), witness(low)
        value = float(high - low)
        method = "least_squares_plane" if kind == "flatness" else "datum_plane"
    # Vertices cover the exact extrema of the input triangle facets in a fixed direction.
    # A tessellated B-rep can deviate at either end of the band.
    accuracy = (2 * chord if exact else 0) + max(1e-9, 2 * fit_error)
    data = {
        "value_mm": value,
        "ok": value <= tol,
        "tol_mm": tol,
        "margin_mm": tol - value,
        "samples": len(points),
        "direction": normal.tolist(),
        "point_a_mm": p.tolist(),
        "point_b_mm": q.tolist(),
        "basis": method,
    }
    return Result(
        data=data,
        method="tess" if exact else "sampled",
        accuracy={"abs_mm": accuracy},
        checks=[Check("gdt.value_mm", value, tol, "<=", "mm", why=f"{kind} on {control_frame.ref}")],
        summary=f"{kind} {value:.6g} mm, limit {tol:.6g} mm, margin {tol - value:.6g} mm",
    )
