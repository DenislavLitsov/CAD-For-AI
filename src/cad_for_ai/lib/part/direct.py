"""Direct edits and surface construction using the kernel's offset, fill and blending algorithms."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.part import failures, features, roles

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.brep import BrepModel


def move_face(ctx: Ctx, base: BrepModel, face_id: int, distance: float) -> BrepModel:
    """Intersect the moved support plane with adjacent surfaces, retaining the construction history."""
    from OCP.BRepOffset import BRepOffset_MakeOffset
    from OCP.GeomAbs import GeomAbs_Intersection

    p = base.face_props(face_id)
    if p.type != "plane" or p.normal is None:
        raise CadError("E_PARAM_TYPE", "the selected face is curved", "choose a single planar face", param="face")
    if not features.solid_count(base):
        raise CadError("E_PARAM_TYPE", "the model is open", "move a face of a solid or use part.thicken", param="model")
    if distance == 0:
        return base
    if abs(distance) < 1e-6:
        raise CadError(
            "E_PARAM_RANGE", "move is below kernel tolerance", "use at least 0.000001 mm", param="distance_mm"
        )
    fix = "reduce the move to avoid crossing another face or collapsing a wall"
    with failures.kernel_errors("moving the face", fix, param="distance_mm"):
        face = base.faces()[face_id]
        mk = BRepOffset_MakeOffset()
        mk.Initialize(base.shape, 0.0, 1e-7, Join=GeomAbs_Intersection)
        mk.SetOffsetOnFace(face, distance)
        mk.MakeOffsetShape()
        if not mk.IsDone() or mk.Shape().IsNull():
            raise CadError("E_GEOM_OP_FAILED", "the face move left no usable shape", fix, param="distance_mm")
        result = failures.check_result(mk.Shape(), "the face move", fix)
        history = features.rebuilt_history(mk, [base.shape], result)
        out = base.derive(result, history, feature=ctx.feature, ctx=ctx)
        # Some kernel offsets silently discard a disappearing face or an entire thin body.
        images = list(mk.Generated(face)) + list(mk.Modified(face))
        moved = [out.face_props(i) for i, f in enumerate(out.faces()) if any(f.IsSame(g) for g in images)]
        if (
            features.solid_count(out) != features.solid_count(base)
            or not moved
            or any(
                q.type != "plane"
                or q.normal is None
                or sum(a * b for a, b in zip(q.normal, p.normal)) < 0.999999
                or not math.isclose(
                    sum((x - y) * n for x, y, n in zip(q.centroid_mm, p.centroid_mm, p.normal)), distance, abs_tol=1e-6
                )
                for q in moved
            )
        ):
            raise CadError(
                "E_GEOM_OP_FAILED",
                "the selected face did not survive at the requested offset",
                fix,
                param="distance_mm",
            )
        return out


def _wire(sel: Any) -> Any:
    """Build the entire loop even if a B-rep selection lists its edges in storage order."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeWire

    if sel.model is None or sel.model.kind != "brep":
        return features.path_wire(sel)
    if sel.kind != "edge" or not sel.ids:
        raise CadError("E_PARAM_TYPE", "the boundary needs edges", "use edges(...) or sketch::all", param="boundary")
    edges = sel.model.edges()
    maker = BRepBuilderAPI_MakeWire()
    maker.Add(features._shape_list([edges[i] for i in sel.ids]))
    if not maker.IsDone() or len(features._edges_of(maker.Wire())) != len(sel.ids):
        raise CadError("E_GEOM_OP_FAILED", "the edges are disconnected", "select one connected loop", param="boundary")
    return maker.Wire()


def fill(ctx: Ctx, boundary: str, base: BrepModel | None) -> tuple[BrepModel, float]:
    """Planar regions stay exact. A nonplanar loop uses a position-constrained filling surface."""
    import build123d as bd
    from build123d.topology.history import ShapeHistory
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_Sewing

    from cad_for_ai.kernel.brep import BrepModel

    if base is None:
        sel = ctx.entities(boundary)
    else:
        sel = features.selected(ctx, "edges(all)" if boundary == "all" else boundary, base, "edge", "boundary")
        if any(len(base._topo().edge_faces[i]) != 1 for i in sel.ids):
            raise CadError(
                "E_PARAM_TYPE",
                "the selected edges are already joined",
                "select only free edges of an open shell",
                param="boundary",
            )
    fix = "select one closed, non-crossing boundary of sketch entities or free edges"
    with failures.kernel_errors("filling the boundary", fix, param="boundary"):
        wire = _wire(sel)
        if not bd.Wire(wire).is_closed:
            raise CadError("E_GEOM_OP_FAILED", "the boundary is open", fix, param="boundary")
        planar = BRepBuilderAPI_MakeFace(wire, True)
        patch = planar.Face() if planar.IsDone() else bd.Face.make_surface(bd.Wire(wire)).wrapped
        patch = failures.check_result(patch, "the patch", fix, solid=False)
        area = features.area_of(patch)
        if not area > 0:
            raise CadError("E_GEOM_OP_FAILED", "the loop encloses no area", fix, param="boundary")
        if base is None:
            return BrepModel.from_shape(patch, feature=ctx.feature, roles=roles.constant("patch")), area
        sewing = BRepBuilderAPI_Sewing(1e-5)
        sewing.Add(base.shape)
        sewing.Add(patch)
        sewing.Perform()
        sewn = failures.check_result(sewing.SewedShape(), "sewing the patch", fix, solid=False)
        if features._free_edge_count(sewn) > features._free_edge_count(base.shape) - len(sel.ids):
            raise CadError("E_GEOM_OP_FAILED", "the patch did not sew to the full loop", fix, param="boundary")
        solid = features._solids_of_closed_shells(sewn)
        result = failures.check_result(solid, "closing the shell", fix) if solid is not None else sewn
        history = ShapeHistory(before=[base.shape])
        for old in base.faces():
            if sewing.IsModified(old):
                history.wrapped.AddModified(old, sewing.Modified(old))
        return base.derive(result, history, feature=ctx.feature, roles=roles.constant("patch"), ctx=ctx), area


def thicken(ctx: Ctx, base: BrepModel, thickness: float, both: bool) -> BrepModel:
    """Join two half-depth offsets at the input surface for symmetric thickness."""
    import build123d as bd
    from build123d.topology.history import ShapeHistory

    fix = "use one open face or a connected open shell and reduce the thickness at tight bends"
    shape = bd.Compound.cast(base.shape)
    faces, shells = shape.faces(), shape.shells()
    if features.solid_count(base) or not features._free_edge_count(base.shape):
        raise CadError("E_PARAM_TYPE", "thicken needs an open surface", fix, param="model")
    if len(faces) == 1:
        surface = faces[0]
    elif len(shells) == 1 and len(shells[0].faces()) == len(faces):
        surface = shells[0]
    else:
        raise CadError(
            "E_PARAM_TYPE", "loose faces or several shells", "sew the faces with part.heal first", param="model"
        )
    with failures.kernel_errors("thickening the surface", fix, param="thickness_mm"):
        depth = thickness / 2 if both else thickness
        body = bd.Solid.thicken(surface, depth)
        if both:
            ctx.check_cancel()
            body = body.fuse(bd.Solid.thicken(surface, -depth)).clean()
        result = failures.check_result(body, "the thickened surface", fix)
        if failures.count_solids(result) != 1 or features._free_edge_count(result):
            raise CadError(
                "E_GEOM_OP_FAILED", "the offsets did not close into a single solid", fix, param="thickness_mm"
            )
        hist = ShapeHistory(before=[base.shape])
        return base.derive(result, hist, feature=ctx.feature, roles=roles.constant("wall"), ctx=ctx)


def variable_fillet(ctx: Ctx, base: BrepModel, ids: list[int], radii: list[float]) -> BrepModel:
    """OCCT walks one tangent contour from the seed edge and interpolates its radius law."""
    from build123d.topology.history import ShapeHistory
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
    from OCP.collections import Array1_gp_Pnt2d
    from OCP.gp import gp_Pnt2d

    if not 2 <= len(radii) <= 256 or any(r <= 0 or not math.isfinite(r) for r in radii):
        raise CadError("E_PARAM_RANGE", "invalid radius stations", "provide 2 to 256 positive radii", param="radii_mm")
    selected, skipped = features.blend_edges(base, ids)
    if skipped:
        raise CadError("E_PARAM_TYPE", "a seam or free edge was selected", "choose one tangent chain", param="edge")
    edges = base.edges()
    fix = "use smaller radii with a smoother variation or round before cutting adjacent features"
    with failures.kernel_errors("variable fillet", fix, param="radii_mm"):
        mk = BRepFilletAPI_MakeFillet(base.shape)
        seed = edges[selected[0]]
        if min(radii) == max(radii):
            mk.Add(radii[0], seed)
        elif len(radii) == 2:
            mk.Add(radii[0], radii[-1], seed)
        else:
            law = Array1_gp_Pnt2d(1, len(radii))
            for i, r in enumerate(radii):
                law.SetValue(i + 1, gp_Pnt2d(i / (len(radii) - 1), r))
            mk.Add(law, seed)
        if mk.NbContours() != 1 or any(mk.Contour(edges[i]) != 1 for i in selected):
            raise CadError("E_PARAM_TYPE", "edges span multiple contours", "choose one tangent chain", param="edge")
        if mk.Closed(1) and radii[0] != radii[-1]:
            raise CadError(
                "E_PARAM_RANGE",
                "a closed contour needs matching end radii",
                "repeat the first value at the end",
                param="radii_mm",
            )
        mk.Build()
        if not mk.IsDone() or mk.Shape().IsNull():
            raise CadError("E_GEOM_OP_FAILED", "the blend could not be built", fix, param="radii_mm")
        result = failures.check_result(mk.Shape(), "the blend", fix)
        hist = ShapeHistory.from_algorithm(mk, [base.shape], result)
        return base.derive(result, hist, feature=ctx.feature, roles=roles.from_generated("blend"), ctx=ctx)
