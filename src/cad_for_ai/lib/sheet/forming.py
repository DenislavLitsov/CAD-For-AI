"""Operations on real sheet geometry with a developed-area check for bends."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result
from cad_for_ai.kernel.brep import BrepModel
from cad_for_ai.kernel.sheet import allowance, b3d_params
from cad_for_ai.kernel.trace import note_found
from cad_for_ai.lib.part import features, roles
from cad_for_ai.lib.sheet import flatten, ops


def _check_model(ctx: Ctx, ref: Any) -> BrepModel:
    base = ops.require_sheet(ctx.load(ref, "brep"), ref, ctx.op)
    assumed = base.meta.get(ops.ASSUMED_KEY)
    if assumed:
        ctx.warn("W_ESTIMATE", ops.assumed_note(assumed, base.sheet), assumed=assumed)
    return base


def jog(
    ctx: Ctx, ref: Any, edge: str, offset: float, angle: float, bend_radius: float | None, position: float
) -> Result:
    import build123d as bd

    base = _check_model(ctx, ref)
    sel = features.selected(ctx, edge, base, "edge", "edge", one=True)
    sheet = base.sheet
    assert sheet is not None
    if not 0 < angle < 180 or not 0 < position < 1:
        raise CadError(
            "E_PARAM_RANGE", "invalid jog angle or position", "use 0 < angle_deg < 180 and 0 < position_ratio < 1"
        )
    if len(base.faces()) != 1 or base.face_props(0).type != "plane":
        raise CadError(
            "E_PARAM_TYPE",
            "jog requires a single flat sheet face",
            "make the jog before the other bends",
            param="model",
        )
    shell = ops._shell(base)
    rim = ops._edges_on(shell, base, sel.ids, "edge")[0]
    t = sheet.thickness_mm
    r = bend_radius or sheet.bend_radius_mm
    theta = math.radians(angle)
    # The input gives the outside height. The kernel uses the separation
    # of like reference surfaces, which is one thickness less.
    rise = abs(offset) - t
    minimum = (2 * r + t) * (1 - math.cos(theta))
    if rise <= minimum + 1e-6:
        raise CadError(
            "E_PARAM_RANGE",
            "the two bends would overlap",
            f"choose abs(offset_mm) > {minimum + t:.8g} mm",
            param="offset_mm",
        )
    run = (rise - minimum) / math.sin(theta)
    used = run + 2 * allowance(angle, r, t, sheet.k_factor)
    face = shell.faces()[0]
    normal = np.asarray(tuple(face.normal_at()))
    direction = np.cross(np.asarray(tuple(rim.tangent_at(0))), normal)
    center = np.asarray(tuple(rim.center()))
    if direction @ (center - np.asarray(tuple(face.center()))) < 0:
        direction = -direction
    corners = np.array([base.vertex_point(i) for i in range(len(base.vertices()))])
    stations = (corners - center) @ direction
    span = float(-min(stations))
    if max(stations) > 1e-6 or span <= used + 1e-5:
        raise CadError(
            "E_PARAM_RANGE",
            "edge is inset or the blank is too short for both bends",
            "pick an outside edge, decrease the offset or enlarge the blank",
            param="edge",
        )
    near = center - direction * (span - position * (span - used))
    fix = "move the fold away from cutouts or change the angle, radius and offset"
    with ops._kernel("forming the jog", fix, "edge"):
        # Split the existing face at the first tangency. Selecting the shared
        # edge through the stationary half tells the kernel which side to carry.
        pieces = face.split(bd.Plane(origin=tuple(near), z_dir=tuple(direction)), keep=bd.Keep.BOTH)
        if not all(isinstance(part, bd.Face) for part in pieces):
            raise CadError("E_GEOM_OP_FAILED", "jog needs one uninterrupted fold line", fix, param="edge")
        split = bd.Shell(list(pieces))
        stay = min(split.faces(), key=lambda f: float(np.asarray(tuple(f.center())) @ direction))
        lines = [
            e
            for e in stay.edges()
            if all(abs(float((np.asarray(tuple(v)) - near) @ direction)) < 1e-6 for v in e.vertices())
            and e.geom_type == bd.GeomType.LINE
        ]
        if len(lines) != 1:
            raise CadError("E_GEOM_OP_FAILED", "the fold crosses an opening", fix, param="edge")
        result = bd.jog(
            lines[0], offset=math.copysign(rise, offset), angle=angle, radius=r, sheet_parameters=b3d_params(sheet)
        )

        def role(i, raw, origin):
            if ops._face_type(raw) == "cyl":
                return "bend", None
            nz = float(np.asarray(tuple(bd.Face(raw).normal_at())) @ normal)
            if nz < 1 - 1e-8:
                return "web", None
            delta = np.asarray(tuple(bd.Face(raw).center())) - center
            return ("step" if abs(float(delta @ normal)) > rise / 2 else "base"), None

        out = BrepModel.from_shape(result, feature=ctx.feature, roles=role, sheet=sheet)
        names = out.names.copy()
        for idx in names.ids(f"{ctx.feature}.base"):
            if base.names.name(0):
                names.add(base.names.name(0), [idx])
        out = out.evolve(names=names, meta={**base.meta, **out.meta})
        ops._thicken_or_fail(out)
        _, flat = flatten.unfold(out)
    bends = flat["bends"]["rows"]
    if (
        len(bends) != 2
        or bends[0][-1] == bends[1][-1]
        or not math.isclose(flat["area_mm2"], face.area, rel_tol=1e-7, abs_tol=1e-6)
    ):
        raise CadError("E_GEOM_OP_FAILED", "jog failed the unfolded-area or bend-direction check", fix)
    data = {
        "bends": len(bends),
        "flat_length_mm": span,
        "run_mm": run,
        "rise_mm": math.copysign(rise, offset),
        "flat_area_mm2": flat["area_mm2"],
        "volume_mm3": ops.metal_volume(out),
    }
    return Result(models={"out": out}, data=data, method="exact_brep", accuracy=dict(features.ACCURACY))


def miter(ctx: Ctx, ref: Any, vertices: str, angle: float, end: str) -> Result:
    import build123d as bd

    base = _check_model(ctx, ref)
    if not -90 < angle < 90 or angle == 0:
        raise CadError(
            "E_PARAM_RANGE",
            "invalid miter angle",
            "use a nonzero angle strictly between -90 and 90 degrees",
            param="angle_deg",
        )
    shell = ops._shell(base)
    edges = features.free_edges_named(base, vertices)
    if edges is None:
        sel = ctx.entities(vertices, base)
        if sel.model is not base and sel.model.version_hash() != base.version_hash():
            raise CadError(
                "E_PARAM_CONFLICT", "corner belongs to a different sheet", "pick corners from the selected sheet"
            )
        if sel.kind == "edge":
            edges = list(sel.ids)
        elif sel.kind == "vertex":
            if end != "first":
                raise CadError("E_PARAM_CONFLICT", "end applies to rim edges", "omit end for vertex selections")
            ids = set(sel.ids)
        else:
            raise CadError(
                "E_PARAM_TYPE",
                "miter needs a rim or a corner",
                "select free flange tip edges or their vertices",
                param="vertices",
            )
    if edges is not None:
        ids = set()
        for e in ops._edges_on(shell, base, edges, "vertices"):
            corners = sorted(
                (base.vertex_id(v.wrapped) for v in e.vertices()),
                key=lambda i: tuple(round(p, 8) for p in base.vertex_point(i)),
            )
            ids.update(corners if end == "both" else [corners[0 if end == "first" else -1]])
    selected = [v for v in shell.vertices() if base.vertex_id(v.wrapped) in ids]
    if not selected or len(selected) > 100:
        raise CadError("E_PARAM_RANGE", "invalid number of corners", "choose 1 to 100 flange corners", param="vertices")
    source = {fid for vid in ids for fid in base.vertex_faces(vid)}
    if len(source) != 1 or base.face_props(next(iter(source))).type != "plane":
        raise CadError(
            "E_PARAM_TYPE",
            "corners must belong to one planar flange",
            "choose free corners of one flange",
            param="vertices",
        )
    fid = next(iter(source))
    old_area = base.face_props(fid).area_mm2
    fix = "choose the free rim at the end of one flange and an angle that leaves enough material"
    with ops._kernel("mitering the flange", fix, "vertices"):
        changed = bd.miter(selected, angle=angle)
        out = base.derive(
            changed, getattr(changed, "_history", None), feature=ctx.feature, roles=roles.constant("miter"), ctx=ctx
        )
        ops._thicken_or_fail(out)
        area = old_area + features.area_of(out.shape) - features.area_of(base.shape)
    if area <= 0 or (old_area - area) * angle <= 0:
        raise CadError("E_GEOM_OP_FAILED", "miter has no usable remaining flange", fix)
    # The operation changes a single plane. Restore that flange name and the
    # new free rim so subsequent bends can use the same selectors.
    original = base.face_props(fid)
    matches = [
        p
        for p in (out.face_props(i) for i in range(len(out.faces())))
        if p.type == "plane"
        and np.dot(p.normal, original.normal) > 1 - 1e-8
        and math.isclose(area, p.area_mm2, rel_tol=1e-7)
        and abs(np.dot(np.subtract(p.centroid_mm, original.centroid_mm), p.normal)) < 1e-6
    ]
    if len(matches) == 1:
        names = out.names.copy()
        if original.name:
            names.add(original.name, [matches[0].id])
        for i in range(len(out.edges())):
            if out.edge_faces(i) == [matches[0].id] and out.edge_props(i).type == "line":
                before = base.edge_props(edges[0]) if edges else None
                if before and abs(np.dot(before.dir, out.edge_props(i).dir)) > 1 - 1e-8:
                    names.add_edge(base.edge_name(edges[0]), [i])
        out = out.evolve(names=names)
        note_found(out, base, [(fid, matches[0].id)])
    return Result(
        models={"out": out},
        data={
            "flange_area_mm2": area,
            "corners": len(ids),
            "removed_mm2": old_area - area,
            "volume_mm3": ops.metal_volume(out),
        },
        method="exact_brep",
        accuracy=dict(features.ACCURACY),
    )


def _louver(w: float, length: float, t: float, r: float, depth: float) -> tuple[Any, Any, float]:
    """A slotted tongue bent about X. Conserve length along its middle surface."""
    import build123d as bd
    from scipy.optimize import brentq

    neutral = r + t / 2
    limit = min(math.pi / 2, length / neutral)

    def height(a):
        return neutral * (1 - math.cos(a)) + (length - neutral * a) * math.sin(a)

    if depth >= height(limit) - 1e-6:
        raise CadError(
            "E_PARAM_RANGE",
            "tongue is too short for this rise",
            "increase length_mm or reduce depth_mm",
            param="depth_mm",
        )
    theta = brentq(lambda a: height(a) - depth, 0, limit)
    run = length - theta * neutral
    relief = min(0.02 * t, 0.01 * w)
    x = -w / 2 + relief

    def arc(radius, a):
        return (x, -length / 2 + radius * math.sin(a), r - radius * math.cos(a))

    def tip(radius):
        X, y, z = arc(radius, theta)
        return (X, y + run * math.cos(theta), z + run * math.sin(theta))

    line = bd.Edge.make_line
    arc3 = bd.Edge.make_three_point_arc
    edges = [
        arc3(arc(r, 0), arc(r, theta / 2), arc(r, theta)),
        line(arc(r, theta), tip(r)),
        line(tip(r), tip(r + t)),
        line(tip(r + t), arc(r + t, theta)),
        arc3(arc(r + t, theta), arc(r + t, theta / 2), arc(r + t, 0)),
        line(arc(r + t, 0), arc(r, 0)),
    ]
    tab = bd.Solid.extrude(bd.Face(bd.Wire(edges)), (w - 2 * relief, 0, 0))
    slot = bd.Pos(0, 0, -t / 2) * bd.Box(w, length, t + 0.01)
    if tip(r + t)[1] >= length / 2 - 1e-6 and tip(r + t)[2] <= 0:
        raise CadError(
            "E_PARAM_RANGE", "louver tip would touch the surrounding sheet", "increase depth_mm or length_mm"
        )
    return slot, tab, 2 * relief * t * length


def _tool(kind: str, w: float, length: float, t: float, r: float, depth: float) -> tuple[Any, Any, float]:
    import build123d as bd

    if kind == "louver":
        return _louver(w, length, t, r, depth)
    if depth >= min(w, length) / 2:
        raise CadError(
            "E_PARAM_RANGE",
            "the forming depth is too large for this footprint",
            "use less than half the smaller span",
            param="depth_mm",
        )
    if kind == "dimple":
        radius = ((w / 2) ** 2 + depth**2) / (2 * depth)
        sphere = bd.Pos(0, 0, depth - radius) * bd.Sphere(radius)
        cap = sphere & (bd.Pos(0, 0, depth) * bd.Box(w + 1, w + 1, 2 * depth))
    else:
        cap = bd.loft([bd.Rectangle(w, length), bd.Pos(0, 0, depth) * bd.Rectangle(0.6 * w, 0.6 * length)], ruled=True)
    # Translate the *same* cap to the underside. Volume is conserved and
    # thickness is constant along the original normal, including on the ramp.
    return bd.Pos(0, 0, -t) * cap, cap, 0.0


def form_tool(
    ctx: Ctx, ref: Any, face: str, kind: str, locations: list, depth: float, width: float, length: float | None
) -> Result:
    import build123d as bd

    from cad_for_ai.lib.part.frame import inside_face, place_points

    base = _check_model(ctx, ref)
    fid = features.selected(ctx, face, base, "face", "face", one=True).ids[0]
    frame = features.hole_frame(base, fid)
    length = width if length is None else length
    if kind == "dimple" and width != length:
        raise CadError(
            "E_PARAM_CONFLICT", "a dimple has a circular footprint", "omit length_mm or set it equal to width_mm"
        )
    if not locations or len(locations) > 100:
        raise CadError("E_PARAM_RANGE", "invalid number of tool centres", "provide 1 to 100 positions", param="at_mm")
    if min(depth, width, length) < 1e-4 or max(depth, width, length) > 100000:
        raise CadError(
            "E_PARAM_RANGE", "tool dimensions outside the supported range", "use sizes between 0.0001 and 100000 mm"
        )
    sheet = base.sheet
    assert sheet is not None
    t = sheet.thickness_mm
    points = place_points(frame, locations)
    normal = np.asarray(frame.normal)
    xp = np.asarray(frame.x_dir) - normal * (normal @ frame.x_dir)
    xp /= np.linalg.norm(xp)
    yp = np.cross(normal, xp)
    for i, point in enumerate(points):
        if not inside_face(base.faces()[fid], point):
            raise CadError(
                "E_PARAM_RANGE", f"centre {i} is outside the face", "place tools entirely on the face", param="at_mm"
            )
        for other in points[:i]:
            delta = point - other
            if (
                np.linalg.norm(delta) <= width + 1e-6
                if kind == "dimple"
                else abs(delta @ xp) <= width + 1e-6 and abs(delta @ yp) <= length + 1e-6
            ):
                raise CadError(
                    "E_PARAM_CONFLICT", "overlapping forming positions", "leave clearance between tools", param="at_mm"
                )
    fix = "move the tool clear of edges, openings and other walls, or decrease depth_mm"
    with ops._kernel("forming the panel", fix, "at_mm"):
        stock = bd.Shape.cast(base.solid())
        before = stock.volume
        cutter, raised, loss = _tool(kind, width, length, t, sheet.bend_radius_mm, depth)
        result = stock
        for i, point in enumerate(points):
            ctx.progress(i / len(points), f"forming feature {i + 1}/{len(points)}")
            # Find the physical skin of a shell described at its inside,
            # outside, or mid-surface. Never assume a world-axis offset.
            matches = []
            for physical in stock.faces():
                if physical.geom_type != bd.GeomType.PLANE or np.dot(tuple(physical.normal_at()), normal) < 1 - 1e-7:
                    continue
                shift = (np.asarray(tuple(physical.center())) - point) @ normal
                if -1e-6 <= shift <= t + 1e-6 and inside_face(physical.wrapped, point + shift * normal):
                    matches.append((physical, point + shift * normal))
            if len(matches) != 1:
                raise CadError("E_GEOM_OP_FAILED", "could not locate one physical tool face", fix, param="face")
            skin, at = matches[0]
            local = bd.Plane(origin=tuple(at), x_dir=tuple(xp), z_dir=tuple(normal))
            footprint = local * (bd.Circle(width / 2) if kind == "dimple" else bd.Rectangle(width, length))
            covered = footprint & skin
            if (
                not math.isclose(covered.area, footprint.area, rel_tol=1e-7)
                or min(e.distance_to(footprint) for e in skin.edges()) < 1e-6
            ):
                raise CadError("E_PARAM_RANGE", "a forming tool crosses the face boundary", fix, param="at_mm")
            if kind == "louver":
                result = (result - local * cutter) + local * raised
            else:
                result = (result + local * raised) - local * cutter
            if not result.is_valid or len(result.solids()) != len(stock.solids()):
                raise CadError("E_GEOM_OP_FAILED", "forming disconnected the metal or joined other walls", fix)
            if not math.isclose(result.volume, before - (i + 1) * loss, rel_tol=1e-7, abs_tol=1e-6):
                raise CadError("E_GEOM_OP_FAILED", "the forming tool would cut unintended material", fix)
        out = BrepModel.from_shape(result, feature=ctx.feature, roles=roles.constant(kind))
        volume = features.volume_of(out.shape)
    ctx.warn(
        "W_ESTIMATE",
        "Idealized formed solid. Retain the source sheet for unfolding. Check tool clearances, strain and springback separately.",
    )
    return Result(
        models={"out": out},
        data={
            "features": len(points),
            "volume_mm3": volume,
            "blank_volume_mm3": before,
            "relief_mm3": len(points) * loss,
        },
        method="exact_brep",
        accuracy=dict(features.ACCURACY),
        verdict="warn",
    )
