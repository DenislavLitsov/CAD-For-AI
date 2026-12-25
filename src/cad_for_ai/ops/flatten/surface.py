"""Exact developable surfaces and triangular patch parameterization."""

from __future__ import annotations

import io
import math
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import FaceSel, PosLength, SolidIn

_FLAT_PCT = 1e-4  # length change below this is rounding: the surface is developable


@op(
    "flatten.surface",
    version="1.0.0",
    produces="flat",
    returns={
        "mapping": Metric("str", "development type"),
        "source_area_mm2": Metric("mm2", "area before unwrapping"),
        "area_mm2": Metric("mm2", "area of the flat pattern", priority=0),
        "max_strain_pct": Metric("pct", "largest length change of the flattening"),
    },
    acceptance=[
        Case(
            params={"model": "fixture:cylinder:r_mm=10,h_mm=20,kernel=brep", "faces": "cylinder.wall"},
            expect={"area_mm2": (1256.6370614359173, 1e-6), "max_strain_pct": (0.0, 1e-6)},
            derivation="a cylinder wall r10 h20 is developable: a 2 pi 10 x 20 rectangle, strain 0",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_KERNEL_MISMATCH",
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "W_ESTIMATE",
    ],
    keywords=["flatten", "unwrap", "developable surface", "cylinder", "cone", "flat pattern", "cut template", "strain"],
    validated_by=["tests/ops/flatten/test_surface.py::test_cylinder", "tests/ops/flatten/test_surface.py::test_patch"],
    accepts=("mesh", "brep"),
)
def surface(
    ctx: Ctx,
    model: SolidIn,
    faces: FaceSel,
    tol_mm: PosLength = 0.01,
) -> Result:
    """Flatten faces into a 2D pattern with the strain it needs.

    Args:
        model: the part.
        faces: the faces to flatten (developable faces flatten without strain).
        tol_mm: tessellation tolerance for other B-rep patches.

    Notes:
        OUTLINE contains the boundary. Simple planes, cylinders and cones use exact developments.
        Other connected open patches use a least-squares conformal map. Check max_strain_pct on triangle edges.
        An inverted or overlapping pattern fails. Use sheet.unfold for a sheet neutral fibre.
    """
    return flatten(ctx, ctx.load(model), faces, tol_mm)


def _flat(items: list, meta: dict) -> Any:
    from cad_for_ai.kernel.flat import FlatModel

    return FlatModel(layers={"OUTLINE": [{"id": f"e{i}", **record} for i, record in enumerate(items)]}, meta=meta)


def _line(a, b):
    return {"type": "line", "p0": a, "p1": b}


def _plane(raw: Any) -> list | None:
    from build123d import Face, GeomType, Plane

    face = Face(raw)
    local = Plane(origin=face.center(), z_dir=face.normal_at()).to_local_coords(face)
    items = []
    for edge in local.edges():
        p = list(tuple(edge.position_at(0))[:2])
        q = list(tuple(edge.position_at(1))[:2])
        if edge.geom_type == GeomType.LINE:
            items.append(_line(p, q))
        elif edge.geom_type == GeomType.CIRCLE:
            center = list(tuple(edge.arc_center)[:2])
            radius = float(edge.radius)
            if edge.is_closed:
                items.append({"type": "circle", "c": center, "r": radius})
            else:

                def polar(v, center=center):
                    return math.degrees(math.atan2(v[1] - center[1], v[0] - center[0])) % 360

                start, mid, end = polar(p), polar(tuple(edge.position_at(0.5))), polar(q)
                if (mid - start) % 360 > (end - start) % 360:
                    start, end = end, start
                items.append({"type": "arc", "c": center, "r": radius, "a0_deg": start, "a1_deg": end})
        else:
            return None
    return items


def _analytic(solid: Any, idx: int) -> tuple[str, list] | None:
    from OCP.BRepAdaptor import BRepAdaptor_Surface

    prop = solid.face_props(idx)
    face = solid.faces()[idx]
    if prop.type == "plane":
        entities = _plane(face)
        return ("plane", entities) if entities else None
    if prop.type not in ("cyl", "cone"):
        return None
    surface = BRepAdaptor_Surface(face, True)
    angular = surface.LastUParameter() - surface.FirstUParameter()
    v0, v1 = surface.FirstVParameter(), surface.LastVParameter()
    if prop.type == "cyl":
        w = prop.radius_mm * angular
        h = v1 - v0
        if not math.isclose(w * h, prop.area_mm2, rel_tol=1e-8):
            return None
        return "cylinder", [{"type": "polyline", "pts": [[0, 0], [w, 0], [w, h], [0, h]], "closed": True}]
    cone = surface.Cone()
    slope = math.sin(cone.SemiAngle())
    if abs(slope) < 1e-10:
        return None
    inner, outer = sorted(abs(cone.RefRadius() + v * slope) / abs(slope) for v in (v0, v1))
    angle = angular * abs(slope)
    if not math.isclose(angle * (outer**2 - inner**2) / 2, prop.area_mm2, rel_tol=1e-8):
        return None
    cos, sin = math.cos(angle), math.sin(angle)
    if inner < 1e-8:
        inner = 0
    items = [_line([inner, 0], [outer, 0]), _line([outer * cos, outer * sin], [inner * cos, inner * sin])]
    for radius in (outer, inner):
        if radius > 0:
            items.append({"type": "arc", "c": [0, 0], "r": radius, "a0_deg": 0, "a1_deg": math.degrees(angle)})
    return "cone", items


def flatten(ctx: Ctx, solid: Any, faces: str, tolerance: float) -> Result:
    import numpy as np

    from cad_for_ai.kernel.parameterize import parameterize

    if solid.kind not in ("mesh", "brep"):
        raise CadError("E_KERNEL_MISMATCH", "flattening needs a solid", "choose a B-rep or triangle mesh")
    sel = ctx.entities(faces, solid)
    if sel.kind != "face" or (sel.model is not solid and sel.model.version_hash() != solid.version_hash()):
        raise CadError(
            "E_PARAM_TYPE", "flattening needs faces of this revision", "choose faces on this part", param="faces"
        )
    if not sel.ids:
        raise CadError("E_REF_NOT_FOUND", "empty face selection", "check model.faces", param="faces")
    meta = {"source": "flatten.surface", "source_hash": solid.version_hash(), "faces": list(sel.names)}
    is_brep = solid.kind == "brep"
    if is_brep and len(sel.ids) == 1:
        result = _analytic(solid, sel.ids[0])
        if result is not None:
            method, entities = result
            area = solid.face_props(sel.ids[0]).area_mm2
            return Result(
                models={"out": _flat(entities, meta)},
                data={"area_mm2": area, "source_area_mm2": area, "max_strain_pct": 0.0, "mapping": method},
                method="exact_brep",
                accuracy={"abs_mm": 1e-7},
            )
    if is_brep:
        from cad_for_ai.kernel.brep import _triangulate

        if tolerance < 1e-4 or solid.size_mm() / tolerance > 1e6:
            raise CadError("E_TOO_LARGE", "tessellation too fine", "increase tol_mm", param="tol_mm")
        points, triangles, labels = _triangulate(solid.shape, tolerance, 5.0)
    else:
        points, triangles, labels = solid.arrays()
    ids = triangles[np.isin(labels, sel.ids)]
    tube = len(sel.ids) == 1 and solid.face_props(sel.ids[0]).type in ("cyl", "cone")
    p, faces2, uv, rings, area, strain = parameterize(points, ids, tube=tube)
    a, b, c = p[faces2].transpose(1, 0, 2)
    source = float(np.linalg.norm(np.cross(b - a, c - a), axis=1).sum() / 2)
    outlines = [{"type": "polyline", "pts": ring.tolist(), "closed": True} for ring in rings]
    buffer = io.BytesIO()
    np.savez_compressed(buffer, points_mm=p, triangles=faces2, pattern_mm=uv)
    stretched = strain > _FLAT_PCT
    if stretched:
        ctx.warn("W_ESTIMATE", "the surface needs distortion. Review max_strain_pct before cutting.")
    return Result(
        models={"out": _flat(outlines, meta)},
        data={"area_mm2": area, "source_area_mm2": source, "max_strain_pct": strain, "mapping": "triangle_patch"},
        files={"mapping": ctx.artifact("mapping", buffer.getvalue(), "npz")},
        method="tess" if is_brep else "sampled",
        accuracy={"abs_mm": tolerance} if is_brep else {},
        checks=[
            Check(
                "flatten.max_strain_pct",
                strain,
                _FLAT_PCT,
                unit="pct",
                sev="warn",
                tol=0.0,
                why="flat stock bends into the shape without being stretched",
            )
        ],
        summary=f"{'WARN' if stretched else 'PASS'} pattern of {area:.6g} mm2, max strain {strain:.3g} pct",
    )
