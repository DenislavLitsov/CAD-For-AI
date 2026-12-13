"""measure.clearance: the smallest gap and the interference volume between two entities, parts or models."""

from __future__ import annotations

from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import EntitySel, Pose, PosLength
from cad_for_ai.lib.measure.deviation import Operand, Prims
from cad_for_ai.lib.measure.deviation import clearance as clearance_of

_TESTS = "tests/ops/measure/test_clearance.py::"


@op(
    "measure.clearance",
    version="1.0.0",
    returns={
        "min_gap_mm": Metric("mm", "smallest distance (0 when the solids overlap; search_mm when farther)", priority=0),
        "interference_mm3": Metric("mm3", "volume shared by the two solids", priority=0),
        "point_a_mm": Metric("mm", "closest point on a (inside the overlap when they interfere)", "vec3"),
        "point_b_mm": Metric("mm", "closest point on b", "vec3"),
        "ref_a": Metric("ref", "entity of a at point_a_mm"),
        "ref_b": Metric("ref", "entity of b at point_b_mm"),
    },
    accepts=("mesh", "brep", "asm"),
    cost="fast",
    stability="stable",
    errors=("E_REF_NOT_FOUND", "E_PARAM_TYPE", "E_KERNEL_MISMATCH"),
    keywords=("gap", "interference", "collision", "overlap", "distance", "fit", "contact", "assembly"),
    validated_by=(
        _TESTS + "test_one_mm_overlap_is_100_mm3",
        _TESTS + "test_cubes_half_a_mm_apart",
        _TESTS + "test_brep_exact_gap_and_names",
        _TESTS + "test_bodies_of_one_model",
        _TESTS + "test_assembly_parts_at_two_poses",
        _TESTS + "test_faces_and_points",
        _TESTS + "test_search_limit",
    ),
    examples=[
        Example(
            {"a": "fixture:two_boxes::body(min=x)", "b": "fixture:two_boxes::body(max=x)"},
            expect={"min_gap_mm": (0.5, 1e-6), "interference_mm3": (0.0, 1e-6)},
            note="the two 10 mm cubes of the fixture stand 0.5 mm apart",
        )
    ],
)
def clearance(ctx: Ctx, a: EntitySel, b: EntitySel, search_mm: PosLength = 5.0, pose: Pose = {}) -> Result:  # noqa: B006
    """Smallest gap and interference volume between two entities, parts or models.

    Args:
        a: first target: a model, "model::selector" (faces, edges, bodies, points) or "asm::part/all".
        b: second target, same forms.
        search_mm: gaps larger than this are reported as search_mm (no points).
        pose: joint values for assembly targets, e.g. {"hinge": "90deg"}.

    Notes:
        Two B-reps are measured exactly (BRepExtrema, a common-volume boolean); anything else on meshes
        (Manifold.min_gap, exact closest pairs, Manifold intersection; B-reps tessellated at tess_tol_mm).
        Assembly parts are placed at the pose. min_gap_mm is 0 when the solids interfere.
    """
    sel_a = ctx.entities(a, pose=pose or None)
    sel_b = ctx.entities(b, pose=pose or None)
    exact = _is_brep(sel_a) and _is_brep(sel_b)
    op_a = _operand(ctx, sel_a, pose, exact, "a")
    op_b = _operand(ctx, sel_b, pose, exact, "b")
    got = clearance_of(op_a, op_b, float(search_mm))
    data: dict[str, Any] = {
        "min_gap_mm": got.min_gap_mm,
        "interference_mm3": got.interference_mm3,
        "point_a_mm": None if got.point_a is None else [float(x) for x in got.point_a],
        "point_b_mm": None if got.point_b is None else [float(x) for x in got.point_b],
        "ref_a": got.ref_a,
        "ref_b": got.ref_b,
    }
    tess = max(op_a.tess_tol_mm, op_b.tess_tol_mm)
    if got.interference_mm3 > 0:
        summary = f"interference {got.interference_mm3:.3f} mm3 between {got.ref_a or 'a'} and {got.ref_b or 'b'}"
    elif got.point_a is None:
        summary = f"min gap >= {float(search_mm):g} mm (search_mm)"
    else:
        summary = f"min gap {got.min_gap_mm:.3f} mm between {got.ref_a or 'a'} and {got.ref_b or 'b'}"
    method = "exact_brep" if got.exact else ("tess" if tess > 0 else "exact_mesh")
    accuracy = {"abs_mm": max(tess, 1e-6)}
    return Result(data=data, summary=summary[:160], method=method, accuracy=accuracy)


# --- operands --------------------------------------------------------------------------------------------------------


def _is_brep(sel: Any) -> bool:
    if sel.kind == "point":
        return True
    model = sel.model
    if sel.kind == "part" and model is not None and model.kind == "asm":
        return all(model.part_model(n).kind == "brep" for n in _part_names(model, sel.ids))
    return model is not None and model.kind == "brep"


def _part_names(asm: Any, ids: tuple[int, ...]) -> list[str]:
    names = sorted(asm.parts)
    return [names[i] for i in ids if 0 <= i < len(names)]


def _operand(ctx: Ctx, sel: Any, pose: dict[str, Any], exact: bool, param: str) -> Operand:
    """An Operand from a Selection, placed by its frame (assembly parts at the pose)."""
    if sel.kind == "point":
        at = np.asarray(sel.geometry["at_mm"], dtype=np.float64).reshape(1, 3)
        shape = _vertex_shape(at[0]) if exact else None
        return Operand(kind="points", prims=Prims(points=at), shape=shape)
    if sel.kind in ("plane", "axis"):
        raise CadError(
            "E_PARAM_TYPE",
            f"{param} selects a {sel.kind}; clearance needs solids, faces, edges or points",
            "select bodies, faces, edges or vertices",
            param=param,
        )
    if sel.kind == "part":
        return _parts_operand(ctx, sel, pose, exact)
    model = sel.model
    frame = None if sel.frame is None else np.asarray(sel.frame, dtype=np.float64)
    prefix = f"{sel.qual}/" if sel.qual else ""
    if model.kind not in ("mesh", "brep"):
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"{param}: clearance measures meshes, B-reps and assembly parts, not a {model.kind} model",
            "pass solids or their entities",
            param=param,
        )
    return _model_operand(ctx, model, sel.kind, sel.ids, frame, prefix, exact)


def _parts_operand(ctx: Ctx, sel: Any, pose: dict[str, Any], exact: bool) -> Operand:
    asm = sel.model
    placements = asm.pose(pose or {})
    parts = []
    for name in _part_names(asm, sel.ids):
        frame = np.asarray(placements[name], dtype=np.float64)
        part = asm.part_model(name)
        parts.append(_model_operand(ctx, part, "body", None, frame, f"{name}/", exact))
    if len(parts) == 1:
        return parts[0]
    return _merge(parts)


def _merge(parts: list[Operand]) -> Operand:
    """Several part operands as one (names of the first part are used for labels of every part)."""
    tris = np.concatenate([p.prims.tris for p in parts]) if parts else np.zeros((0, 3, 3))
    shapes = [p.shape for p in parts if p.shape is not None]
    shape = None
    if len(shapes) == len(parts) and shapes:
        from OCP.BRep import BRep_Builder
        from OCP.TopoDS import TopoDS_Compound

        builder = BRep_Builder()
        shape = TopoDS_Compound()
        builder.MakeCompound(shape)
        for s in shapes:
            builder.Add(shape, s)
    merged = Operand(
        kind="solid",
        prims=Prims(tris=tris, tri_labels=np.zeros(len(tris), dtype=np.uint32)),
        manifolds=[m for p in parts for m in p.manifolds],
        shape=shape,
        tess_tol_mm=max(p.tess_tol_mm for p in parts),
    )
    merged.brep = None
    return merged


def _model_operand(
    ctx: Ctx, model: Any, kind: str, ids: tuple[int, ...] | None, frame: np.ndarray | None, prefix: str, exact: bool
) -> Operand:
    if exact and model.kind == "brep":
        return _brep_operand(model, kind, ids, frame, prefix)
    mesh, tess = _mesh_of(ctx, model)
    brep_labels = model.kind == "brep"
    verts, tris, labels = mesh.arrays()
    verts = verts if frame is None else verts @ frame[:3, :3].T + frame[:3, 3]
    t = np.asarray(tris, dtype=np.int64)
    if kind == "body":
        manifolds, keep = _mesh_bodies(model, mesh, ids, brep_labels, labels)
        if frame is not None:
            manifolds = [m.transform(np.ascontiguousarray(frame[:3, :])) for m in manifolds]
        prims = Prims(tris=verts[t[keep]], tri_labels=labels[keep])
        return Operand(
            kind="solid", prims=prims, names=mesh.names, manifolds=manifolds, prefix=prefix, tess_tol_mm=tess
        )
    if kind == "face":
        wanted = np.asarray(ids, dtype=np.int64) + (1 if brep_labels else 0)
        keep = np.isin(labels.astype(np.int64), wanted)
        prims = Prims(tris=verts[t[keep]], tri_labels=labels[keep])
        return Operand(kind="faces", prims=prims, names=mesh.names, prefix=prefix, tess_tol_mm=tess)
    if kind == "edge":
        segs = _edge_segments(model, ids)
        if frame is not None:
            segs = segs @ frame[:3, :3].T + frame[:3, 3]
        return Operand(kind="edges", prims=Prims(segs=segs), names=mesh.names, prefix=prefix, tess_tol_mm=tess)
    if kind == "vertex":
        pts = _vertex_points(model, ids)
        if frame is not None:
            pts = pts @ frame[:3, :3].T + frame[:3, 3]
        return Operand(kind="points", prims=Prims(points=pts), prefix=prefix, tess_tol_mm=tess)
    raise CadError("E_PARAM_TYPE", f"clearance cannot use a {kind} selection", "select bodies, faces, edges or points")


def _mesh_of(ctx: Ctx, model: Any) -> tuple[Any, float]:
    if model.kind == "mesh":
        return model, 0.0
    from cad_for_ai.kernel import convert

    mesh = convert.to_mesh(
        model,
        tol_mm=float(ctx.settings.tess_tol_mm),
        angle_deg=float(ctx.settings.tess_angle_deg),
        max_tris=int(ctx.settings.max_tris),
        ctx=ctx,
    )
    tess = mesh.provenance.tess if mesh.provenance is not None else None
    return mesh, float(tess["tol_mm"]) if tess and "tol_mm" in tess else float(ctx.settings.tess_tol_mm)


def _mesh_bodies(
    model: Any, mesh: Any, ids: tuple[int, ...] | None, brep_labels: bool, labels: np.ndarray
) -> tuple[list[Any], np.ndarray]:
    """(manifolds of the selected bodies, triangle mask) of a mesh or a tessellated B-rep (None = all bodies)."""
    bodies = mesh.body_manifolds()
    if ids is None or (not brep_labels and sorted(ids) == list(range(len(bodies)))):
        return list(bodies), np.ones(len(labels), dtype=bool)
    if brep_labels:
        wanted = _solid_face_labels(model, ids)
        keep = np.isin(labels.astype(np.int64), sorted(wanted))
        chosen = [b for b in bodies if _labels_of(b) & wanted]
        return chosen, keep
    chosen = [bodies[i] for i in ids if 0 <= i < len(bodies)]
    want = set()
    for b in chosen:
        want |= _labels_of(b)
    keep = np.isin(labels.astype(np.int64), sorted(want))
    return chosen, keep


def _labels_of(manifold: Any) -> set[int]:
    return {int(x) for x in np.unique(np.asarray(manifold.to_mesh64().face_id))}


def _solid_face_labels(model: Any, ids: tuple[int, ...]) -> set[int]:
    """Tessellation labels (face id + 1) of the faces of the selected solids of a B-rep."""
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    from cad_for_ai.kernel.brep import _imap

    smap = _imap(model.solid(), TopAbs_SOLID)
    topo = model._topo()
    out: set[int] = set()
    for i in ids:
        if not 0 <= i < smap.Extent():
            continue
        ex = TopExp_Explorer(smap.FindKey(i + 1), TopAbs_FACE)
        while ex.More():
            fid = topo.face_id(ex.Current())
            if fid >= 0:
                out.add(fid + 1)
            ex.Next()
    return out


def _edge_segments(model: Any, ids: tuple[int, ...]) -> np.ndarray:
    polys = model.edge_names()
    if model.kind == "brep":
        names = model.edge_name_list()
        chosen = [polys[names[i]] for i in ids if names[i] in polys]
    else:
        items = sorted(polys.items())
        chosen = [items[i][1] for i in ids if 0 <= i < len(items)]
    segs = [np.stack([p[:-1], p[1:]], axis=1) for p in chosen if len(p) > 1]
    return np.concatenate(segs) if segs else np.zeros((0, 2, 3))


def _vertex_points(model: Any, ids: tuple[int, ...]) -> np.ndarray:
    if model.kind == "brep":
        return np.array([model.vertex_point(i) for i in ids], dtype=np.float64).reshape(-1, 3)
    verts = model.arrays()[0]
    return np.asarray(verts, dtype=np.float64)[list(ids)].reshape(-1, 3)


# --- exact B-rep operands --------------------------------------------------------------------------------------------


def _trsf(frame: np.ndarray) -> Any:
    from OCP.gp import gp_Trsf

    t = gp_Trsf()
    m = np.asarray(frame, dtype=np.float64)
    t.SetValues(*[float(x) for x in m[0, :4]], *[float(x) for x in m[1, :4]], *[float(x) for x in m[2, :4]])
    return t


def _brep_operand(model: Any, kind: str, ids: tuple[int, ...] | None, frame: np.ndarray | None, prefix: str) -> Operand:
    from OCP.BRep import BRep_Builder
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS_Compound

    from cad_for_ai.kernel.brep import _imap

    if kind == "body":
        solid = model.solid()
        smap = _imap(solid, TopAbs_SOLID)
        if ids is None or sorted(ids) == list(range(smap.Extent())):
            subs = [solid]
        else:
            subs = [smap.FindKey(i + 1) for i in ids if 0 <= i < smap.Extent()]
        op_kind = "solid"
    elif kind == "face":
        faces = model.faces()
        subs = [faces[i] for i in ids or ()]
        op_kind = "faces"
    elif kind == "edge":
        edges = model.edges()
        subs = [edges[i] for i in ids or ()]
        op_kind = "edges"
    elif kind == "vertex":
        verts = model.vertices()
        subs = [verts[i] for i in ids or ()]
        op_kind = "points"
    else:
        raise CadError("E_PARAM_TYPE", f"clearance cannot use a {kind} selection", "select bodies, faces or edges")
    if len(subs) == 1:
        shape = subs[0]
    else:
        builder = BRep_Builder()
        shape = TopoDS_Compound()
        builder.MakeCompound(shape)
        for s in subs:
            builder.Add(shape, s)
    if frame is not None and not np.allclose(frame, np.eye(4)):
        shape = shape.Moved(TopLoc_Location(_trsf(frame)))
    return Operand(kind=op_kind, prims=Prims(), shape=shape, brep=model, prefix=prefix, frame=frame)


def _vertex_shape(at: np.ndarray) -> Any:
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.gp import gp_Pnt

    return BRepBuilderAPI_MakeVertex(gp_Pnt(float(at[0]), float(at[1]), float(at[2]))).Vertex()
