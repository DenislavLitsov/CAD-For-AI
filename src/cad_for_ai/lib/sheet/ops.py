"""Sheet-metal features (sections 2.3 and 8.4) on build123d's reference-shell model: a sheet part is a brep whose
shape is the zero-thickness reference Shell and whose meta.sheet holds the SheetParams; BrepModel.solid() thickens
it. These functions wrap build123d's flange, hem, bend_relief and sheet_shells (OCP and build123d imported inside).

Names (2.6): sheet.base faces <feature>.face and free edges <feature>.edge[<sketch edge key>]; sheet.flange new faces
<feature>.bend[<edge name>] and <feature>.flange[<edge name>], new free edges <feature>.edge[tip], [end_a], [end_b]
(end_a at the start of the flanged edge, end_b at its end); sheet.hem new faces <feature>.hem[<edge name>].
Untouched and modified faces keep their names through build123d's recorded history; stored free-edge names follow
their edges while they stay free.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.part import failures, roles
from cad_for_ai.lib.part.features import edge_key, profile_faces

if TYPE_CHECKING:
    from cad_for_ai.kernel.brep import BrepModel, SheetParams
    from cad_for_ai.kernel.sketch import SketchModel

__all__ = [
    "FROM_SOLID",
    "base",
    "bend_faces",
    "flange",
    "from_solid",
    "hem",
    "metal_volume",
    "require_sheet",
    "sheet_params",
]

FROM_SOLID = "sheet.from_solid"
_POSITIONS = {
    "bend_outside": "BEND_OUTSIDE",
    "material_inside": "MATERIAL_INSIDE",
    "material_outside": "MATERIAL_OUTSIDE",
    "center": "CENTER",
}
_HEMS = {"flat": "FLAT", "open": "OPEN", "teardrop": "TEARDROP", "rolled": "ROLLED"}
HEM_PARAMS = {  # the parameters each hem kind uses (build123d hem rejects the others)
    "flat": ("width_mm",),
    "open": ("width_mm", "opening_mm"),
    "teardrop": ("width_mm", "opening_mm", "radius_mm"),
    "rolled": ("radius_mm",),
}


# --- parameters and checks -------------------------------------------------------------------------------------------


def require_sheet(model: Any, ref: Any, op: str, param: str = "model") -> BrepModel:
    """The model when it is a sheet-metal brep (meta.sheet); else E_KERNEL_MISMATCH whose retry runs
    sheet.from_solid on it."""
    if getattr(model, "kind", None) == "brep" and getattr(model, "sheet", None) is not None:
        return model  # type: ignore[no-any-return]
    what = "a solid B-rep" if getattr(model, "kind", None) == "brep" else f"a {getattr(model, 'kind', '?')} model"
    source = ref if isinstance(ref, str) else None
    raise CadError(
        "E_KERNEL_MISMATCH",
        f"{op} needs a sheet-metal model (a reference shell with meta.sheet); {param} is {what}",
        f"convert a constant-thickness solid first: {FROM_SOLID} model=<it>, then pass its output",
        param=param,
        retry={"op": FROM_SOLID, "with": {"model": source}} if source else {"op": FROM_SOLID},
    )


ASSUMED_KEY = "sheet_assumed"  # meta key: the sheet values a default supplied (sheet.unfold warns about them)


def sheet_params(
    profile: Any,
    *,
    thickness: float | None,
    bend_radius: float | None,
    k_factor: float | None,
    surface: str,
) -> tuple[SheetParams, list[str]]:
    """(SheetParams from explicit values over a sheet profile (thickness_mm, bend_radius_mm, k_factor), the names
    of the values a default supplied): bend radius defaults to the thickness and k_factor to 0.5 without either.
    No thickness at all: E_PARAM_MISSING."""
    from cad_for_ai.kernel.brep import SheetParams

    data = dict(getattr(profile, "data", {}) or {})
    t = thickness if thickness is not None else data.get("thickness_mm")
    if t is None:
        raise CadError(
            "E_PARAM_MISSING",
            "sheet metal needs a thickness: thickness_mm or a sheet profile",
            "pass thickness_mm, or sheet=sheet:<id> (list them: cadforai profile ls sheet)",
            param="thickness_mm",
        )
    r = bend_radius if bend_radius is not None else data.get("bend_radius_mm")
    k = k_factor if k_factor is not None else data.get("k_factor")
    assumed = [name for name, v in (("bend_radius_mm", r), ("k_factor", k)) if v is None]
    params = SheetParams(
        thickness_mm=float(t),
        bend_radius_mm=float(t) if r is None else float(r),
        k_factor=0.5 if k is None else float(k),
        surface=surface,  # type: ignore[arg-type]
    )
    return params, assumed


def assumed_note(assumed: Sequence[str], params: SheetParams) -> str:
    """The W_ESTIMATE text for defaulted sheet values."""
    vals = {"k_factor": f"k_factor {params.k_factor:g}", "bend_radius_mm": f"bend radius {params.bend_radius_mm:g} mm"}
    return (
        f"{' and '.join(vals[a] for a in assumed)} assumed (no value or sheet profile): flat lengths depend on it; "
        "pass k_factor / bend_radius_mm or sheet=sheet:<id>"
    )


def metal_volume(model: BrepModel) -> float:
    """The metal volume of a sheet part: the volume of BrepModel.solid() (the thickened reference shell)."""
    from cad_for_ai.lib.part.features import volume_of

    return volume_of(model.solid())


def _b3d_params(params: SheetParams) -> Any:
    from cad_for_ai.kernel.sheet import b3d_params

    return b3d_params(params)


def _shell(model: BrepModel) -> Any:
    """The build123d Shell of a model's reference shell (its edges know the shell as their parent)."""
    from build123d import Face, Shell
    from OCP.TopAbs import TopAbs_SHELL
    from OCP.TopExp import TopExp_Explorer

    shape = model.shape
    if shape.ShapeType() == TopAbs_SHELL:
        return Shell(shape)
    ex = TopExp_Explorer(shape, TopAbs_SHELL)
    shells = []
    while ex.More():
        shells.append(ex.Current())
        ex.Next()
    if len(shells) == 1:
        return Shell(shells[0])
    return Shell([Face(f) for f in model.faces()])


def _edges_on(shell: Any, model: BrepModel, edge_ids: Sequence[int], param: str) -> list[Any]:
    """build123d Edges of `shell` for model edge ids: free straight edges only (E_PARAM_TYPE otherwise)."""
    topo = model._topo()
    edges = model.edges()
    out = []
    for i in edge_ids:
        name = model.edge_name(i) or f"edge:{i}"
        if len(topo.edge_faces[i]) != 1:
            raise CadError(
                "E_PARAM_TYPE",
                f"{name} is not a free edge of the sheet (it joins two faces)",
                "pick free (boundary) edges such as base.edge[e1] or fl.edge[tip]",
                param=param,
            )
        if model.edge_props(i).type != "line":
            raise CadError(
                "E_PARAM_TYPE", f"{name} is not straight", "flanges and hems go on straight free edges", param=param
            )
        match = [e for e in shell.edges() if e.wrapped.IsSame(edges[i])]
        if not match:
            raise CadError("E_REF_NOT_FOUND", f"{name} is not on the sheet", "select edges of the sheet", param=param)
        out.append(match[0])
    return out


def _kernel(what: str, fix: str, param: str | None = None) -> Any:
    return failures.kernel_errors(what, fix, param=param)


# --- base ------------------------------------------------------------------------------------------------------------


def base(sketch: SketchModel, params: SheetParams, *, feature: str) -> BrepModel:
    """A flat sheet from the closed profiles of a sketch: faces <feature>.face, free edges
    <feature>.edge[<sketch edge key>]."""
    from build123d import Shell

    from cad_for_ai.kernel.brep import BrepModel

    faces = profile_faces(sketch)
    with _kernel("building the sheet face", "close the outline"):
        shell = Shell(faces) if len(faces) > 1 else Shell([faces[0]])
    model = BrepModel.from_shape(shell.wrapped, feature=feature, roles=roles.constant("face"), sheet=params)
    names = model.names.copy()
    for i, e in enumerate(model.edges()):
        if len(model._topo().edge_faces[i]) == 1:
            names.add_edge(f"{feature}.edge[{edge_key(sketch, e)}]", [i])
    out = model.evolve(names=names)
    _thicken_or_fail(out)
    return out


def _thicken_or_fail(model: BrepModel) -> None:
    """Every sheet result must thicken into a valid solid (BrepModel.solid(); E_GEOM_OP_FAILED otherwise)."""
    from OCP.BRepCheck import BRepCheck_Analyzer

    solid = model.solid()
    if failures.count_solids(solid) == 0 or not BRepCheck_Analyzer(solid).IsValid():
        raise CadError(
            "E_GEOM_OP_FAILED",
            "the sheet does not thicken into a valid solid",
            "check bend radii (not below zero), flange lengths and overlapping walls",
        )


# --- flange and hem --------------------------------------------------------------------------------------------------


def _new_faces(hist: Any, model: BrepModel, result: Any) -> list[Any]:
    """Faces of `result` that descend from no face of the model (the operation's new material)."""
    from cad_for_ai.kernel.brep import _Topo

    trace = hist.trace([model.shape]) if hist is not None else None
    out = []
    for f in _Topo(result).faces:
        if trace is None or not (trace.is_untouched(f) or trace.is_modified(f)):
            out.append(f)
    return out


def _face_type(face: Any) -> str:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane

    t = BRepAdaptor_Surface(face, True).GetType()
    return "cyl" if t == GeomAbs_Cylinder else ("plane" if t == GeomAbs_Plane else "other")


def _distance(a: Any, b: Any) -> float:
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    d = BRepExtrema_DistShapeShape(a, b)
    return float(d.Value()) if d.IsDone() else math.inf


def _adjacent(result: Any, a: Any, b: Any) -> bool:
    from cad_for_ai.kernel.brep import _Topo

    topo = _Topo(result)
    ia, ib = topo.face_id(a), topo.face_id(b)
    return any(ia in fids and ib in fids for fids in topo.edge_faces)


def _flange_roles(
    result: Any, new: Sequence[Any], sources: Sequence[tuple[str, Any]], bend_role: str, wall_role: str
) -> tuple[roles.RoleTable, dict[str, list[Any]]]:
    """Roles of a flange's (or hem's) new faces: cylinders bend_role[<edge>], others wall_role[<edge>], the edge
    being the flanged source edge nearest the bend (walls take the key of the bend they touch). Returns the table
    and, per source edge name, its new wall faces."""
    bends = [f for f in new if _face_type(f) == "cyl"]
    others = [f for f in new if _face_type(f) != "cyl"]
    key_of: dict[int, str] = {}
    table = roles.RoleTable()
    walls: dict[str, list[Any]] = {name: [] for name, _e in sources}
    for k, f in enumerate(bends):
        name = min(sources, key=lambda s: _distance(f, s[1]))[0]
        key_of[k] = name
        table.add(f, bend_role, name)
    for f in others:
        touching = [key_of[k] for k, b in enumerate(bends) if _adjacent(result, f, b)]
        name = touching[0] if touching else min(sources, key=lambda s: _distance(f, s[1]))[0]
        table.add(f, wall_role, name)
        walls[name].append(f)
    return table, walls


def flange(
    model: BrepModel,
    edge_ids: Sequence[int],
    *,
    length: float,
    angle_deg: float,
    radius: float | None,
    position: str,
    relief: str,
    feature: str,
    ctx: Any = None,
) -> tuple[BrepModel, int]:
    """Flange free straight edges: a bend of `radius` (default: the sheet's) and a wall whose outside length,
    measured from the outer virtual sharp, is `length`; position places the bend (bend_outside: past the edge;
    material_inside / material_outside: the inner / outer mould line on the edge; center). relief rect or round
    cuts build123d bend reliefs where a bend ends inside the sheet. Returns (model, bends added)."""
    import build123d as bd

    params = model.sheet
    assert params is not None
    shell = _shell(model)
    edges = _edges_on(shell, model, edge_ids, "edge")
    sources = [(model.edge_name(i) or f"edge:{i}", model.edges()[i]) for i in edge_ids]
    sp = _b3d_params(params)
    fix = "shorten the flange, change angle_deg or bend_radius_mm, or flange fewer edges (walls must not meet)"
    r = params.bend_radius_mm if radius is None else float(radius)
    try:
        with _kernel(f"a {length:g} mm flange", fix, "length_mm"):
            result = bd.flange(
                edges,
                length=float(length),
                angle=float(angle_deg),
                radius=None if radius is None else float(radius),
                position=getattr(bd.BendPosition, _POSITIONS[position]),
                length_from=bd.LengthFrom.OUTER_SHARP,
                sheet_parameters=sp,
            )
    except CadError as exc:
        raise _flange_error(exc, float(length), float(angle_deg), r, params.thickness_mm) from exc
    hist = getattr(result, "_history", None)
    new = _new_faces(hist, model, result.wrapped)
    bend_count = sum(1 for f in new if _face_type(f) == "cyl")
    if relief != "none" and bend_count:
        result, hist = _relieve(result, hist, new, relief, sp)
        new = _new_faces(hist, model, result.wrapped)
    table, walls = _flange_roles(result.wrapped, new, sources, "bend", "flange")
    out = model.derive(result.wrapped, hist, feature=feature, roles=table, ctx=ctx)
    out = _name_flange_edges(out, walls, sources, feature)
    _thicken_or_fail(out)
    return out, bend_count


def _round_up(v: float) -> float:
    return math.ceil(v * 1000.0 - 1e-9) / 1000.0


def _flange_error(exc: CadError, length: float, angle_deg: float, r: float, t: float) -> CadError:
    """A specific fix and retry for build123d's "length must exceed the <s> from the virtual sharp" (the wall must
    be longer than the outer setback (r + t) tan(angle / 2)); other failures unchanged."""
    import re

    found = re.search(r"length must exceed the ([0-9.eE+-]+)", exc.msg)
    if not found:
        return exc
    try:
        setback = float(found.group(1))
    except ValueError:
        setback = (r + t) * math.tan(math.radians(abs(angle_deg)) / 2.0)
    retry = _round_up(setback + t)
    return CadError(
        "E_PARAM_RANGE",
        f"length_mm {length:g} is shorter than the {setback:.4g} mm outer setback of the bend ((r + t) tan(angle/2)):"
        " the flange has no wall",
        f"pass length_mm > {setback:.4g} (the outside length from the virtual sharp), e.g. {retry:g}",
        param="length_mm",
        retry={"length_mm": retry},
    )


def _hem_error(exc: CadError, kind: str, width: float | None, opening: float, r: float, t: float) -> CadError:
    """Specific fixes and retries for build123d's hem width rules: flat and open hems need width > their bend
    (opening / 2, at least 0.001) + t; a teardrop needs width >= 2 (r + t)."""
    if "width must be greater or equal than twice the bend width" in exc.msg:
        need = 2.0 * (r + t)
        retry = _round_up(1.1 * need)
        why = f"a teardrop hem needs width_mm >= 2 (r + t) = {need:.4g}"
    elif "width must be greater than the bend width" in exc.msg:
        need = max(0.5 * opening, 0.001) + t
        retry = _round_up(2.0 * need)
        why = f"a {kind} hem needs width_mm > its bend (opening / 2) + thickness = {need:.4g}"
    else:
        return exc
    return CadError(
        "E_PARAM_RANGE",
        f"width_mm {width:g} is too narrow: {why}",
        f"pass width_mm >= {retry:g}",
        param="width_mm",
        retry={"width_mm": retry},
    )


def _relieve(result: Any, hist: Any, new: Sequence[Any], relief: str, sp: Any) -> tuple[Any, Any]:
    """bend_relief on the new bends (ends inside the sheet only); the history is chained."""
    import build123d as bd

    cyl = [bd.Face(f) for f in new if _face_type(f) == "cyl"]
    shell = bd.Shell(result.wrapped)
    bends = [f for f in shell.faces() if any(f.wrapped.IsSame(c.wrapped) for c in cyl)]
    kind = bd.ReliefType.SQUARE if relief == "rect" else bd.ReliefType.ROUND
    with _kernel("the bend relief", "use relief=none, or a longer edge", "relief"):
        relieved = bd.bend_relief(bends, kind, sheet_parameters=sp)
    rh = getattr(relieved, "_history", None)
    if hist is not None and rh is not None:
        hist = hist.merge(rh)
    elif rh is not None:
        hist = rh
    return relieved, hist


def _name_flange_edges(
    model: BrepModel, walls: dict[str, list[Any]], sources: Sequence[tuple[str, Any]], feature: str
) -> BrepModel:
    """Store <feature>.edge[tip], [end_a], [end_b] on the free edges of each new wall: the tip is the free edge
    farthest from the bend, end_a / end_b the side edges at the start / end of the flanged edge."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve

    topo = model._topo()
    names = model.names.copy()
    source_shape = dict(sources)
    for src_name, faces in walls.items():
        e = source_shape[src_name]
        ad = BRepAdaptor_Curve(e)
        p0 = ad.Value(ad.FirstParameter())
        p1 = ad.Value(ad.LastParameter())
        a = np.array([p0.X(), p0.Y(), p0.Z()])
        b = np.array([p1.X(), p1.Y(), p1.Z()])
        along = (b - a) / max(float(np.linalg.norm(b - a)), 1e-12)
        for f in faces:
            fid = topo.face_id(f)
            if fid < 0:
                continue
            free = [i for i, fids in enumerate(topo.edge_faces) if fids == [fid] and names.edge_name(i) is None]
            if not free:
                continue
            mids = {i: np.asarray(model.edge_props(i).midpoint_mm, dtype=float) for i in free}
            dist = {i: _distance_to_line(mids[i], a, along) for i in free}
            tip = max(free, key=lambda i: dist[i])
            names.add_edge(f"{feature}.edge[tip]", [tip])
            sides = [i for i in free if i != tip and model.edge_props(i).type == "line"]
            if len(sides) >= 2:
                sides.sort(key=lambda i: float((mids[i] - a) @ along))
                names.add_edge(f"{feature}.edge[end_a]", [sides[0]])
                names.add_edge(f"{feature}.edge[end_b]", [sides[-1]])
    return model.evolve(names=names)


def _distance_to_line(p: np.ndarray, a: np.ndarray, d: np.ndarray) -> float:
    v = p - a
    return float(np.linalg.norm(v - float(v @ d) * d))


def hem(
    model: BrepModel,
    edge_ids: Sequence[int],
    *,
    kind: str,
    width: float | None,
    opening: float | None,
    radius: float | None,
    feature: str,
    ctx: Any = None,
) -> tuple[BrepModel, int]:
    """Hem free straight edges (build123d hem: flat, open, teardrop or rolled); new faces <feature>.hem[<edge
    name>]. Returns (model, bends added)."""
    import build123d as bd

    params = model.sheet
    assert params is not None
    shell = _shell(model)
    edges = _edges_on(shell, model, edge_ids, "edge")
    sources = [(model.edge_name(i) or f"edge:{i}", model.edges()[i]) for i in edge_ids]
    uses = HEM_PARAMS[kind]
    given = {"width_mm": width, "opening_mm": opening, "radius_mm": radius}
    for name, value in given.items():
        if value is not None and name not in uses and not (name == "opening_mm" and value == 0):
            raise CadError(
                "E_PARAM_CONFLICT",
                f"kind={kind} does not use {name}",
                f"drop {name}; a {kind} hem takes {', '.join(uses)}",
                param=name,
                allowed=list(uses),
            )
    kw: dict[str, Any] = {}
    if kind in ("flat", "open", "teardrop"):
        if width is None:
            raise CadError("E_PARAM_MISSING", f"a {kind} hem needs width_mm", "pass width_mm", param="width_mm")
        kw["width"] = float(width)
    if kind == "open":
        if not opening:
            raise CadError("E_PARAM_MISSING", "an open hem needs opening_mm > 0", "pass opening_mm", param="opening_mm")
        kw["opening"] = float(opening)
    elif kind == "teardrop" and opening is not None:
        kw["opening"] = float(opening)
    if kind in ("teardrop", "rolled") and radius is not None:
        kw["radius"] = float(radius)
    sp = _b3d_params(params)
    r = params.bend_radius_mm if radius is None else float(radius)
    try:
        with _kernel(f"a {kind} hem", "check width_mm against the bend (width > radius + thickness)", "width_mm"):
            result = bd.hem(edges, getattr(bd.HemType, _HEMS[kind]), sheet_parameters=sp, **kw)
    except CadError as exc:
        raise _hem_error(exc, kind, width, float(opening or 0.0), r, params.thickness_mm) from exc
    hist = getattr(result, "_history", None)
    new = _new_faces(hist, model, result.wrapped)
    bends = sum(1 for f in new if _face_type(f) == "cyl")
    table, _walls = _flange_roles(result.wrapped, new, sources, "hem", "hem")
    out = model.derive(result.wrapped, hist, feature=feature, roles=table, ctx=ctx)
    _thicken_or_fail(out)
    return out, bends


def bend_faces(model: BrepModel) -> list[int]:
    """Face ids of the bends (cylindrical faces) of a sheet's reference shell."""
    return [i for i in range(len(model.faces())) if model.face_props(i).type == "cyl"]


# --- from a solid ----------------------------------------------------------------------------------------------------


def from_solid(
    model: BrepModel,
    *,
    surface: str,
    k_factor: float,
    feature: str,
    ctx: Any = None,
) -> tuple[BrepModel, float, int]:
    """The sheet model of a constant-thickness solid: build123d sheet_shells gives its two sheet surfaces and the
    thickness; the inside surface is the one with the smaller bend radii (the outside the larger). The chosen
    surface, as sheet_shells orients it or reversed (whichever faces the material for its surface kind), must
    thicken back into the solid (volume and common volume within 1e-4 relative), else E_GEOM_OP_FAILED. Faces keep
    the solid's names. Returns (sheet model, thickness, bends)."""
    from cad_for_ai.kernel.brep import BrepModel, SheetParams, _Topo
    from cad_for_ai.kernel.names import NameTable
    from cad_for_ai.kernel.sheet import sheet_shells
    from cad_for_ai.lib.part.features import volume_of

    solid = model.solid()
    a, b, t = sheet_shells(solid)
    candidates = [_shell_info(a), _shell_info(b)]
    candidates.sort(key=lambda c: (c["min_r"], c["area"]))
    ref = candidates[0] if surface == "inside" else candidates[1]
    bends = ref["bends"]
    r_in = candidates[0]["min_r"] if bends else float(t)
    params = SheetParams(
        thickness_mm=float(t),
        bend_radius_mm=float(r_in if math.isfinite(r_in) else t),
        k_factor=float(k_factor),
        surface=surface,  # type: ignore[arg-type]
    )
    src = model._topo()
    table = NameTable()
    for j, f in enumerate(_Topo(ref["shape"]).faces):
        i = src.face_id(f)
        table.add((model.names.name(i) if i >= 0 else None) or f"{feature}.face", [j])
    v_solid = volume_of(solid)
    tol = 1e-4 * max(v_solid, 1.0)
    v_thick = 0.0
    for shape in (ref["shape"], ref["shape"].Reversed()):
        # sheet_shells orients both surfaces alike; SheetParams thickens a surface toward its material side
        sheet = BrepModel(shape=shape, names=table, sheet=params, meta=dict(model.meta))
        thick = sheet.solid()
        v_thick = volume_of(thick)
        if abs(v_thick - v_solid) <= tol and abs(_common_volume(solid, thick) - v_solid) <= tol:
            return sheet, float(t), bends
    raise CadError(
        "E_GEOM_OP_FAILED",
        f"the solid is not a constant-thickness sheet: {t:g} mm sheet surfaces thicken to {v_thick:.3f} mm3 "
        f"of its {v_solid:.3f} mm3",
        "pass a solid of constant thickness (an extruded or thickened profile with concentric bends)",
        param="model",
    )


def _shell_info(shell: Any) -> dict[str, Any]:
    from cad_for_ai.kernel.brep import _face_props, _Topo, unwrap_shape

    shape = unwrap_shape(shell)
    faces = _Topo(shape).faces
    radii = []
    area = 0.0
    for i, f in enumerate(faces):
        p = _face_props(f, i, None)
        area += p.area_mm2
        if p.type == "cyl" and p.radius_mm is not None:
            radii.append(float(p.radius_mm))
    return {"shape": shape, "bends": len(radii), "min_r": min(radii) if radii else math.inf, "area": area}


def _common_volume(a: Any, b: Any) -> float:
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common

    from cad_for_ai.lib.part.features import volume_of

    op = BRepAlgoAPI_Common(a, b)
    op.Build()
    return volume_of(op.Shape()) if op.IsDone() else 0.0


# --- fixtures of this package ----------------------------------------------------------------------------------------


def l_bracket(t: float, r: float, k: float, a: float, b: float, w: float) -> BrepModel:
    """A sheet L bracket: sheet.base of an a x w face (inside surface), flanged 90 deg on its +x edge with the outer
    mould line on the edge and an outside length b, so its outside legs are a and b (base face edges
    base.edge[e0..e3] = s e n w, flange fl)."""
    from cad_for_ai.kernel.brep import SheetParams
    from cad_for_ai.lib.part.features import rect_sketch

    params = SheetParams(thickness_mm=t, bend_radius_mm=r, k_factor=k, surface="inside")
    sk = rect_sketch(a, w, ((0.5 * a, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)))
    plate = base(sk, params, feature="base")
    ids = [i for i, n in enumerate(plate.edge_name_list()) if n == "base.edge[e]"]
    out, _n = flange(
        plate, ids, length=b, angle_deg=90.0, radius=r, position="material_outside", relief="none", feature="fl"
    )
    return out


def solid_l(t: float, r: float, a: float, b: float, w: float) -> Any:
    """A constant-thickness L solid (TopoDS): outside legs a (along x) and b (along z), width w along y, inside
    bend radius r and outside radius r + t."""
    import build123d as bd

    al = (bd.Align.MIN, bd.Align.MIN, bd.Align.MIN)
    shape = bd.Box(a, w, b, align=al) - bd.Pos(t, 0, t) * bd.Box(a, w, b, align=al)
    outer = [
        e
        for e in shape.edges()
        if e.geom_type == bd.GeomType.LINE and abs(e.center().X) < 1e-9 and abs(e.center().Z) < 1e-9
    ]
    shape = bd.fillet(outer, r + t)
    inner = [
        e
        for e in shape.edges()
        if e.geom_type == bd.GeomType.LINE and abs(e.center().X - t) < 1e-9 and abs(e.center().Z - t) < 1e-9
    ]
    shape = bd.fillet(inner, r)
    return shape.wrapped


def l_flat_length(t: float, r: float, k: float, a: float, b: float) -> float:
    """Flat length of a 90 deg L with outside legs a and b: a + b - BD, BD = 2 (r + t) - pi/2 (r + K t)."""
    return a + b - (2.0 * (r + t) - 0.5 * math.pi * (r + k * t))


def _register_fixtures() -> None:
    from cad_for_ai.kernel.fixtures import fixture

    @fixture("part_sheet_l", kernels=("brep",))
    def _part_sheet_l(
        kernel: str,
        t_mm: float = 2,
        r_mm: float = 2,
        k: float = 0.5,
        a_mm: float = 20,
        b_mm: float = 30,
        w_mm: float = 10,
    ) -> tuple[Any, dict[str, float]]:
        """A sheet-metal L bracket (reference shell, inside surface) with outside legs a and b, thickness t, inside
        radius r, K-factor k, width w: flat length a + b - BD, BD = 2 (r + t) - pi/2 (r + K t); metal volume
        (a + b - 2 (r + t)) t w + pi/4 ((r + t)^2 - r^2) w; 1 bend."""
        t, r, a, b, w = (float(v) for v in (t_mm, r_mm, a_mm, b_mm, w_mm))
        model = l_bracket(t, r, float(k), a, b, w)
        volume = (a + b - 2.0 * (r + t)) * t * w + 0.25 * math.pi * ((r + t) ** 2 - r**2) * w
        return model, {
            "flat_length_mm": l_flat_length(t, r, float(k), a, b),
            "volume_mm3": volume,
            "bends": 1.0,
        }

    @fixture("part_sheet_flat", kernels=("brep",))
    def _part_sheet_flat(
        kernel: str, w_mm: float = 70, h_mm: float = 10, t_mm: float = 1, r_mm: float = 1, k: float = 0.5
    ) -> tuple[Any, dict[str, float]]:
        """A flat sheet w x h (sheet.base of part_rect, feature base: base.face, base.edge[s|e|n|w]), thickness t,
        bend radius r, K-factor k: area w h, metal volume w h t."""
        from cad_for_ai.kernel.brep import SheetParams
        from cad_for_ai.lib.part.features import rect_sketch

        w, h, t = float(w_mm), float(h_mm), float(t_mm)
        params = SheetParams(thickness_mm=t, bend_radius_mm=float(r_mm), k_factor=float(k), surface="inside")
        return base(rect_sketch(w, h), params, feature="base"), {"area_mm2": w * h, "volume_mm3": w * h * t}

    @fixture("part_solid_l", kernels=("brep",))
    def _part_solid_l(
        kernel: str, t_mm: float = 2, r_mm: float = 2, a_mm: float = 20, b_mm: float = 30, w_mm: float = 10
    ) -> tuple[Any, dict[str, float]]:
        """A plain constant-thickness L solid (outside legs a and b, thickness t, inside radius r, width w), the
        input sheet.from_solid turns into a sheet: thickness t, 1 bend, the volume of part_sheet_l."""
        from cad_for_ai.kernel.brep import BrepModel

        t, r, a, b, w = (float(v) for v in (t_mm, r_mm, a_mm, b_mm, w_mm))
        shape = solid_l(t, r, a, b, w)
        model = BrepModel.from_shape(shape, feature="lprofile", roles=None)
        volume = (a + b - 2.0 * (r + t)) * t * w + 0.25 * math.pi * ((r + t) ** 2 - r**2) * w
        return model, {"volume_mm3": volume, "thickness_mm": t, "bends": 1.0}


_register_fixtures()
