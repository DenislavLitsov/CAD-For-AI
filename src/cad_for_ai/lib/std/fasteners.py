"""Nominal metric fasteners and radial bearing envelopes in the two solid kernels."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.resources import list_data
from cad_for_ai.core.result import Result
from cad_for_ai.lib.std import tables, threads

STEEL_G_MM3 = 7.85 / 1000
_BUILTINS = {
    "screw": {"iso4762": "socket", "iso4017": "hex", "iso10642": "countersunk", "iso7380": "button"},
    "washer": {"iso7089": "plain", "iso7090": "chamfer"},
    "nut": {"iso4032": "regular", "iso4035": "thin"},
}


def steel_mass(model: Any) -> float:
    if model.kind == "mesh":
        return model.volume_mm3() * STEEL_G_MM3
    import build123d as bd

    return bd.Solid(model.shape).volume * STEEL_G_MM3


def _kind(raw: Any) -> str | None:
    if not isinstance(raw, (dict, list)):
        return None
    if isinstance(raw, dict) and isinstance(raw.get("kind"), str):
        return raw["kind"]
    if isinstance(raw, dict) and isinstance(raw.get("cols"), list):
        keys = {c for c in raw["cols"] if isinstance(c, str)}
    else:
        rows = raw.get("rows", raw) if isinstance(raw, dict) else raw
        first = next(iter(rows.values() if isinstance(rows, dict) else rows), {})
        keys = set(first) if isinstance(first, dict) else set()
    for kind, fields in [
        ("screw", {"head_d_mm", "head_h_mm", "drive_s_mm"}),
        ("nut", {"s_mm", "m_mm", "e_mm"}),
        ("washer", {"d1_mm", "d2_mm", "h_mm"}),
    ]:
        if fields <= keys:
            return kind
    return None


def standard_row(ctx: Ctx, family: str, standard: str, size: str) -> tuple[str, dict[str, Any]]:
    """Allow a new data-only standard by its kind or recognized column names."""
    name = tables.table_name(standard)
    known = _BUILTINS[family]
    try:
        raw = ctx.table(name)
    except CadError as err:
        if err.code != "E_REF_NOT_FOUND":
            raise
        raw = None
    if name not in known and _kind(raw) != family:
        choices = [k.upper() for k in known]
        for candidate in list_data("std"):
            if candidate in known:
                continue
            try:
                if _kind(ctx.table(candidate)) == family:
                    choices.append(candidate)
            except CadError:
                continue  # An unrelated invalid override must not mask the unknown standard.
        raise CadError(
            "E_PARAM_RANGE",
            f"unknown {family} standard {standard!r}",
            "choose a listed standard or supply a compatible table",
            param="standard",
            allowed=choices,
        )
    options = raw if isinstance(raw, dict) else {}
    row = tables.size_row(ctx, name, size)
    if family == "screw":
        style = options.get("head", known.get(name, "socket"))
        if style not in ("socket", "button", "countersunk", "hex"):
            raise CadError("E_SCHEMA_INVALID", "unknown screw head", "use socket, button, countersunk or hex")
    else:
        style = known.get(name, "plain")
        if family == "washer" and options.get("chamfer") is True:
            style = "chamfer"
    return style, row


def positive(row: dict[str, Any], key: str, default: float | None = None) -> float:
    x = row.get(key, default)
    if type(x) not in (int, float) or not 0 < x < math.inf:
        raise CadError("E_SCHEMA_INVALID", f"missing or invalid {key}", "supply a positive dimension in the table")
    return float(x)


def _check(valid: bool, message: str) -> None:
    if not valid:
        raise CadError("E_SCHEMA_INVALID", message, "check the standard table or its local override")


def _hex(s: float) -> list[tuple[float, float]]:
    r = s / math.sqrt(3)
    return [(r * math.cos(j * math.pi / 3), r * math.sin(j * math.pi / 3)) for j in range(6)]


@dataclass
class Form:
    """Profile operations share dimensions and placement across both kernels."""

    feature: str
    brep: bool
    n: int
    tol: float

    @classmethod
    def for_size(cls, ctx: Ctx, kernel: str, radius: float) -> Form:
        if kernel == "brep":
            ctx.require("brep")
            return cls(ctx.feature, True, 0, 0.0001)
        tol = float(ctx.settings.tess_tol_mm)
        # Multiple of 4 for the full X and Y diameters. Use half the tolerance for the
        # circular section, reserving the other half for the button head's curved meridian.
        count = math.pi * math.sqrt(radius / tol)
        if not math.isfinite(count) or count * 8 > ctx.settings.max_tris:
            raise CadError("E_TOO_LARGE", "round profile exceeds max_tris", "use a coarser tess_tol_mm")
        n = max(64, 4 * math.ceil(count / 4))
        return cls(ctx.feature, False, n, tol)

    def revolve(self, profile: list[tuple[float, float]], *, dome: bool = False) -> Any:
        if self.brep:
            import build123d as bd

            pts = [(r, 0, z) for r, z in profile]
            if dome:
                # The outside of a button head is a circular arc from the rim to the top flat.
                wire = bd.Wire(
                    [
                        bd.Edge.make_line(pts[0], pts[1]),
                        bd.Edge.make_three_point_arc(*pts[1:4]),
                        bd.Edge.make_line(pts[3], pts[4]),
                        bd.Edge.make_line(pts[4], pts[0]),
                    ]
                )
            else:
                wire = bd.Wire.make_polygon(pts)
            return bd.Solid.revolve(bd.Face(wire), 360, bd.Axis.Z)
        import manifold3d as md

        return md.Manifold.revolve(md.CrossSection([profile]), self.n)

    def hexagon(self, s: float, z: float, height: float) -> Any:
        if self.brep:
            import build123d as bd

            wire = bd.Wire.make_polygon([(x, y, z) for x, y in _hex(s)])
            return bd.Solid.extrude(bd.Face(wire), (0, 0, height))
        import manifold3d as md

        return md.Manifold.extrude(md.CrossSection([_hex(s)]), height).translate((0, 0, z))

    def cylinder(self, radius: float, z: float, height: float) -> Any:
        if self.brep:
            import build123d as bd

            return bd.Solid.make_cylinder(radius, height, bd.Plane(origin=(0, 0, z)))
        import manifold3d as md

        return md.Manifold.cylinder(height, radius, quality=self.n).translate((0, 0, z))

    def union(self, a: Any, b: Any, *, keep_boundary: bool = False) -> Any:
        if not keep_boundary:
            return a.fuse(b) if self.brep else a + b
        if self.brep:
            # The usual cleanup unifies coaxial faces, losing the precise
            # boundary between cosmetic thread and plain shank. Use the raw
            # fuse for this operation without changing process-wide flags.
            import build123d as bd
            from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse

            fuse = BRepAlgoAPI_Fuse(a.wrapped, b.wrapped)
            if fuse.IsDone() and not fuse.Shape().IsNull():
                solids = bd.Compound(fuse.Shape()).solids()
                if len(solids) == 1:
                    return solids[0]
            raise CadError(
                "E_GEOM_OP_FAILED",
                "The fastener joint did not form one solid.",
                "Try kernel=mesh.",
                retry={"kernel": "mesh"},
            )
        # Distinguish the regions before joining. The mesh kernel can then
        # retain their common ring even though the sides have equal radii.
        from cad_for_ai.kernel.mesh import MeshModel

        one = MeshModel.from_manifold(a, feature="thread")
        two = MeshModel.from_manifold(b, feature="shank")
        return one.boolean(two, "union", feature="shaft", expect_bodies=1).manifold

    def subtract(self, a: Any, b: Any) -> Any:
        return a.cut(b) if self.brep else a - b

    def result(self, model: Any, data: dict, summary: str) -> Result:
        return Result(
            data=data,
            models={"out": model},
            summary=summary[:155],
            method="exact_brep" if self.brep else "tess",
            accuracy={"abs_mm": self.tol},
        )

    def finish(self, solid: Any, *, bore: float = 0, shoulder: float = 0, thread_end: float = 0) -> Any:
        """Assign names by axial position for screws and radial position for rings."""
        if self.brep:
            from cad_for_ai.kernel.brep import BrepModel, face_props

            def role(i: int, face: Any, origin: Any) -> tuple[str, None]:
                p = face_props(face)
                z = p.centroid_mm[2]
                if bore:
                    if p.type == "plane" and p.normal and abs(p.normal[2]) > 0.999:
                        return "face", None
                    if p.type == "cyl" and math.isclose(p.radius_mm or 0, bore):
                        return "bore", None
                    return "outer", None
                if z >= shoulder - 1e-7:
                    return "head", None
                if z > thread_end + 1e-7 or z < 1e-7:
                    return "shank", None
                return "thread", None

            if not solid.is_valid or len(solid.solids()) != 1:
                raise CadError("E_GEOM_OP_FAILED", "invalid fastener shape", "try a mesh", retry={"kernel": "mesh"})
            return BrepModel.from_shape(solid, feature=self.feature, roles=role)

        import numpy as np

        from cad_for_ai.kernel.mesh import MeshModel
        from cad_for_ai.kernel.names import NameTable

        mesh = MeshModel.from_manifold(solid, feature=self.feature)
        pts, tris, _ = mesh.arrays()
        z = pts[tris, 2]
        if bore:
            roles = ["outer", "bore", "face"]
            inside = np.max(np.linalg.norm(pts[tris, :2], axis=2), axis=1) < bore + 1e-6
            labels = np.where(np.ptp(z, axis=1) < 1e-7, 3, np.where(inside, 2, 1))
        else:
            roles = ["head", "shank", "thread"]
            center = z.mean(axis=1)
            labels = np.where(
                center >= shoulder - 1e-7, 1, np.where((center > thread_end + 1e-7) | (center < 1e-7), 2, 3)
            )
        names = NameTable({k: f"{self.feature}.{v}" for k, v in enumerate(roles, 1)})
        return MeshModel.from_arrays(pts, tris, labels, names, feature=self.feature)


def ring(
    ctx: Ctx,
    kernel: str,
    inner: float,
    outer: float,
    height: float,
    *,
    chamfer: bool = False,
    nut_s: float | None = None,
) -> tuple[Form, Any]:
    _check(inner < outer and (nut_s is None or inner < nut_s), "the bore leaves no wall")
    r, R = inner / 2, outer / 2
    form = Form.for_size(ctx, kernel, R)
    if nut_s is not None:
        solid = form.subtract(form.hexagon(nut_s, 0, height), form.cylinder(r, -1, height + 2))
    else:
        c = min(height / 3, (R - r) / 2)
        corner = [(R, height - c), (R - c, height)] if chamfer else [(R, height)]
        solid = form.revolve([(r, 0), (R, 0), *corner, (r, height)])
    return form, form.finish(solid, bore=r)


def _button(form: Form, r: float, z: float, h: float, top: float) -> Any:
    # Sphere through (r,0) and (top,h), centred on the Z axis.
    center = (top * top + h * h - r * r) / (2 * h)
    _check(center <= 0 and top < r, "invalid button profile")
    rho = math.hypot(center, r)
    start, stop = math.atan2(-center, r), math.atan2(h - center, top)
    steps = 2 if form.brep else max(2, math.ceil((stop - start) * math.sqrt(rho / (4 * form.tol))))
    curve = [
        (rho * math.cos(a), z + center + rho * math.sin(a))
        for a in (start + (stop - start) * i / steps for i in range(1, steps))
    ]
    return form.revolve([(0, z), (r, z), *curve, (top, z + h), (0, z + h)], dome=True)


def screw(
    ctx: Ctx, standard: str, size: str, length: float, modelled: bool, kernel: str, *, hand: str = "right"
) -> Result:
    style, row = standard_row(ctx, "screw", standard, size)
    profile = threads.metric(ctx, size, False, 0)
    d, p = profile.d, profile.pitch
    s, h = positive(row, "drive_s_mm"), positive(row, "head_h_mm")
    dk = 2 * s / math.sqrt(3) if style == "hex" else positive(row, "head_d_mm")
    _check(dk > d and (s > d if style == "hex" else s * 2 / math.sqrt(3) < dk), "head or drive width out of range")
    z = length - h if style == "countersunk" else length
    if z <= 1e-6:
        raise CadError(
            "E_PARAM_RANGE", "no room for the shank", "increase length_mm beyond the head height", param="length_mm"
        )
    t = min(positive(row, "thread_length_mm", z), z)
    form = Form.for_size(ctx, kernel, dk / 2)
    if style == "hex":
        head = form.hexagon(s, z, h)
    else:
        depth = positive(row, "socket_depth_mm", h / 2)
        _check(depth < h, "socket deeper than head")
        if style == "button":
            top = positive(row, "top_d_mm") / 2
            _check(top > s / math.sqrt(3), "socket breaks through the button")
            head = _button(form, dk / 2, z, h, top)
        else:
            rim = d / 2 if style == "countersunk" else dk / 2
            head = form.revolve([(0, z), (rim, z), (dk / 2, z + h), (0, z + h)])
        head = form.subtract(head, form.hexagon(s, z + h - depth, depth + 1))
    if modelled:
        if form.brep:
            import build123d as bd

            shaft = bd.Solid(threads.brep_thread(profile, t, ctx.feature, left_hand=hand == "left").shape)
        else:
            rod, bound = threads.mesh_thread(
                profile, t, ctx.feature, form.tol, int(ctx.settings.max_tris), left_hand=hand == "left"
            )
            shaft = rod.manifold
            form.tol = max(form.tol, bound)
    else:
        shaft = form.cylinder(d / 2, 0, t)
    split = z > t and not modelled
    if z > t:
        shaft = form.union(shaft, form.cylinder(d / 2, t, z - t), keep_boundary=split)
    solid = form.union(shaft, head, keep_boundary=split and form.brep)
    model = form.finish(solid, shoulder=z, thread_end=t)
    if not form.brep and model.tris() > ctx.settings.max_tris:
        raise CadError("E_TOO_LARGE", "Final screw exceeds max_tris", "use a shorter thread or a coarser tess_tol_mm")
    if not modelled:
        name = f"{ctx.feature}.thread"
        record = {
            "spec": f"M{d:g}x{p:g}",
            "d_mm": d,
            "pitch_mm": p,
            "length_mm": t,
            "side": "external",
            "face": name,
            "hand": hand,
        }
        model = model.evolve(tags={"thread_1": name}, meta={**model.meta, "threads": {"thread_1": record}})
    # ISO 898-1 nominal tensile stress diameter = mean of pitch and external minor diameters.
    basic = profile.dimensions()
    area = math.pi * ((basic["d2_mm"] + basic["d3_mm"]) / 4) ** 2
    data = {
        "d_mm": d,
        "pitch_mm": p,
        "head_d_mm": dk,
        "head_h_mm": h,
        "thread_length_mm": t,
        "hand": hand,
        "lead_mm": p if hand == "right" else -p,
        "plain_length_mm": z - t,
        "overall_length_mm": z + h,
        "drive_s_mm": s,
        "stress_area_mm2": area,
        "mass_g": steel_mass(model),
    }
    label = "modelled" if modelled else "cosmetic"
    return form.result(
        model, data, f"{standard} {size} x {length:g} mm, {label} thread {t:g} mm, steel {data['mass_g']:.3g} g"
    )
