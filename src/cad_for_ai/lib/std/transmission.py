"""Parametric transmission geometry with explicit idealizations for lands, flanks and roots."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.std.fasteners import positive
from cad_for_ai.lib.std.gears import Gear
from cad_for_ai.lib.std.tables import size_row

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx


def _check(teeth: int, width: float) -> None:
    if teeth < 6:
        raise CadError("E_PARAM_RANGE", "too few teeth for this profile", "use at least six teeth", param="teeth")
    if teeth > 2048 or width > 1e6:
        raise CadError("E_TOO_LARGE", "transmission exceeds the construction limit", "reduce the tooth count or width")


def _bore(diameter: float, root: float, tol: float) -> None:
    if diameter and root - diameter / 2 <= max(tol, 1e-6):
        raise CadError(
            "E_PARAM_RANGE",
            "bore would break into the tooth roots",
            f"choose a bore below {max(0, 2 * (root - tol)):g} mm or omit the bore",
            param="bore_mm",
        )


def _solid(ctx: Ctx, shape: Any, bore: float, height: float, role: str = "profile") -> Any:
    import manifold3d as md

    from cad_for_ai.kernel.mesh import MeshModel

    out = MeshModel.from_manifold(shape, feature=ctx.feature, role=role, roles_by_normal=True)
    if bore:
        # Machine the hub after the sweep so a cylindrical bore stays cylindrical.
        n = max(64, 4 * math.ceil(math.pi * math.sqrt(bore / (16 * ctx.settings.tess_tol_mm))))
        if n > 100_000:
            raise CadError("E_TOO_LARGE", "bore exceeds tessellation budget", "increase the mesh tolerance")
        radius = bore / (2 * math.cos(math.pi / n))
        tool = md.Manifold.cylinder(height + 2, radius, radius, n).translate((0, 0, -1))
        cutter = MeshModel.from_manifold(tool, feature=ctx.feature, role="bore")
        out = out.boolean(cutter, "cut", feature=ctx.feature, ctx=ctx)
    if out.bodies() != 1 or out.volume_mm3() <= 0:
        raise CadError("E_GEOM_OP_FAILED", "the drive part is disconnected", "check the pitch, bore and width")
    if out.tris() > ctx.settings.max_tris:
        raise CadError("E_TOO_LARGE", "drive part exceeds max_tris", "reduce teeth or raise the tessellation tolerance")
    return out


def _ruled_mesh(
    ctx: Ctx,
    pts: Any,
    teeth: int,
    root: float,
    height: float,
    *,
    bore: float = 0,
    scale: float = 1,
    twist: float = 0,
    steps: int = 1,
) -> Any:
    """Triangulate tooth caps from interior anchors, with corresponding rings down the face.

    Clipping ears from successive points on an involute gives slivers at
    oblique end faces. Each tooth instead fans from a point well inside the
    root circle. Radial root extensions do not pass through those anchors.
    """
    import manifold3d as md
    import numpy as np

    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable

    xy = np.asarray(pts)
    n = len(xy)
    if 2 * n * (steps + 1) + 4 * teeth > ctx.settings.max_tris:
        raise CadError("E_TOO_LARGE", "gear exceeds max_tris", "use fewer teeth, a shorter face or a coarser mesh")
    rings = []
    for k in range(steps + 1):
        frac = k / steps
        c, s = math.cos(twist * frac), math.sin(twist * frac)
        section = (xy @ np.array([[c, s], [-s, c]])) * (1 + frac * (scale - 1))
        rings.append(np.column_stack([section, np.full(n, height * frac)]))
    vertices = np.vstack(rings)
    indices = np.arange(n * steps).reshape(-1, n)
    a, b = indices.ravel(), np.roll(indices, -1, axis=1).ravel()
    triangles = [np.column_stack([a, b, b + n]), np.column_stack([a, b + n, a + n])]
    middle = xy + np.roll(xy, -1, axis=0)
    which = np.floor(np.arctan2(middle[:, 1], middle[:, 0]) * teeth / math.tau + 0.5 + 1e-10).astype(int) % teeth
    transitions = np.flatnonzero(which != np.roll(which, 1))
    count = max(64, 4 * math.ceil(math.pi * math.sqrt(bore / (16 * ctx.settings.tess_tol_mm)))) if bore else 0
    if count > 100_000 or 2 * n * (steps + 1) + 4 * (teeth + count) > ctx.settings.max_tris:
        raise CadError("E_TOO_LARGE", "bored gear exceeds max_tris", "use a coarser mesh")
    inner = bore / (2 * math.cos(math.pi / count)) if count else 0.0
    required = inner / math.cos(math.pi / teeth)
    if required >= root * scale:
        raise CadError(
            "E_PARAM_RANGE", "bore leaves too little material between the teeth", "reduce bore_mm", param="bore_mm"
        )
    bore_rings = []
    labels = [np.ones(2 * n * steps, dtype=int)]
    for end in (0, 1):
        angle = np.arange(teeth) * math.tau / teeth + end * twist
        edge = root * (scale if end else 1)
        radius = max(0.63 * edge, 0.5 * (edge + required))
        hub = np.column_stack([radius * np.cos(angle), radius * np.sin(angle), np.full(teeth, height * end)])
        offset = len(vertices)
        if count:
            theta = -np.arange(count) * math.tau / count
            hole = np.column_stack([inner * np.cos(theta), inner * np.sin(theta), np.full(count, height * end)])
            vertices = np.vstack([vertices, hub, hole])
            disk = md.triangulate([np.ascontiguousarray(hub[:, :2]), np.ascontiguousarray(hole[:, :2])]) + offset
            bore_rings.append(offset + teeth + np.arange(count))
        else:
            vertices = np.vstack([vertices, hub, [0, 0, height * end]])
            disk = np.column_stack(
                [np.full(teeth, offset + teeth), offset + np.arange(teeth), offset + np.roll(np.arange(teeth), -1)]
            )
        i = np.arange(n) + end * n * steps
        anchors = which + offset
        caps = np.vstack(
            [
                np.column_stack([anchors, i, np.roll(i, -1)]),
                np.column_stack([anchors[transitions - 1], i[transitions], anchors[transitions]]),
                disk,
            ]
        )
        triangles.append(caps if end else caps[:, ::-1])
        labels.append(np.full(len(caps), 2 + end))
    if count:
        low, high = bore_rings
        triangles.extend(
            [
                np.column_stack([low, np.roll(low, -1), np.roll(high, -1)]),
                np.column_stack([low, np.roll(high, -1), high]),
            ]
        )
        labels.append(np.full(2 * count, 4))
    names = NameTable({i: f"{ctx.feature}.{role}" for i, role in enumerate(("profile", "bottom", "top", "bore"), 1)})
    out = MeshModel.from_arrays(vertices, np.vstack(triangles), np.concatenate(labels), names, feature=ctx.feature)
    if out.bodies() != 1:
        raise CadError("E_GEOM_OP_FAILED", "disconnected gear", "check the pitch and face dimensions")
    return out


@dataclass(frozen=True)
class _Bevel(Gear):
    """Virtual spur section on the back cone. Map the flank's angle onto the pitch cone."""

    cosine: float

    def half_angle(self, t: float) -> float:
        return super().half_angle(t) / self.cosine


def bevel(ctx: Ctx, m: float, z: int, mate: int, shaft: float, width: float, bore: float) -> tuple[Any, dict[str, Any]]:

    _check(z, width)
    if mate < 6 or not 0 < shaft < 180:
        raise CadError(
            "E_PARAM_RANGE",
            "invalid mating gear geometry",
            "use at least six mating teeth and 0 < shaft_angle_deg < 180",
        )
    angle = math.radians(shaft)
    delta = math.atan2(math.sin(angle), mate / z + math.cos(angle))
    if not 0 < delta < math.pi / 2 or not 0 < angle - delta < math.pi / 2:
        raise CadError(
            "E_PARAM_RANGE",
            "a cone reaches or exceeds 90 degrees",
            "use two external bevel gears below 90 degrees",
            param="shaft_angle_deg",
        )
    rp = m * z / 2
    distance = rp / math.sin(delta)
    ratio = 1 - width / distance
    if ratio <= 1e-4:
        raise CadError(
            "E_PARAM_RANGE",
            "the bevel face reaches the cone apex",
            f"reduce width_mm below the cone distance {distance:g} mm",
            param="width_mm",
        )
    cos = math.cos(delta)
    virtual = rp / cos
    pressure = math.radians(20)
    g = _Bevel(
        m,
        z,
        pressure,
        math.pi * m,
        math.pi * m / 2,
        1.25 * m,
        m,
        virtual * math.cos(pressure),
        virtual - 1.25 * m,
        virtual + m,
        math.pi * cos / (2 * z) + math.tan(pressure) - pressure,
        cos,
    )
    start, end = g.range()
    if g.half_angle(end) <= 0 or g.half_angle(start) >= math.pi / z:
        raise CadError("E_PARAM_RANGE", "tooth tips or roots intersect", "increase the tooth count", param="teeth")
    tol = min(float(ctx.settings.tess_tol_mm), m / 300)
    _bore(bore, g.root * cos * ratio, tol)
    pts = g.mesh_outline(tol, ctx.settings.max_tris // 4, tol / 2)
    # Straight generators converge on the pitch apex. The back and front
    # are flat trims, so their axial separation is width projected on Z.
    axial = width * cos
    out = _ruled_mesh(ctx, [(x * cos, y * cos) for x, y in pts], z, g.root * cos, axial, scale=ratio, bore=bore)
    return out, {
        "pitch_d_mm": 2 * rp,
        "pitch_angle_deg": math.degrees(delta),
        "mate_angle_deg": shaft - math.degrees(delta),
        "cone_distance_mm": distance,
        "small_pitch_d_mm": 2 * rp * ratio,
        "axial_width_mm": axial,
        "tip_d_mm": 2 * g.tip * cos,
        "root_d_mm": 2 * g.root * cos,
        "volume_mm3": out.volume_mm3(),
    }


def helical(
    ctx: Ctx, m: float, z: int, helix: float, width: float, pressure: float, kernel: str, bore: float
) -> tuple[Any, dict[str, Any]]:
    _check(z, width)
    if abs(helix) >= 90 or not 0 < pressure < 90:
        raise CadError(
            "E_PARAM_RANGE",
            "angles outside the external helical gear domain",
            "use -90 < helix_deg < 90 and 0 < pressure_deg < 90",
        )
    beta = math.radians(helix)
    mt = m / math.cos(beta)
    at = math.degrees(math.atan(math.tan(math.radians(pressure)) / math.cos(beta)))
    rp = mt * z / 2
    # Tooth spacing and pressure are transverse. Tooth heights use the normal module.
    if rp > 500_000 or m < 1e-4 or 0 < abs(helix) < 1e-9:
        raise CadError(
            "E_PARAM_RANGE",
            "the gear would exceed numerical resolution",
            "use a practical module and helix angle, or zero for a spur gear",
        )
    alpha = math.radians(at)
    g = Gear(
        mt,
        z,
        alpha,
        math.pi * mt,
        math.pi * mt / 2,
        1.25 * m,
        m,
        rp * math.cos(alpha),
        rp - 1.25 * m,
        rp + m,
        math.pi / (2 * z) + math.tan(alpha) - alpha,
    )
    start, end = g.range()
    if g.half_angle(end) <= 0 or g.half_angle(start) >= math.pi / z:
        raise CadError(
            "E_PARAM_RANGE",
            "helical tooth tips or roots intersect",
            "adjust pressure_deg or helix_deg, or increase the tooth count",
            param="pressure_deg",
        )
    tol = min(float(ctx.settings.tess_tol_mm), m / 300)
    _bore(bore, g.root, tol)
    angle = width * math.tan(beta) / rp
    twist = math.degrees(angle)
    if kernel == "brep":
        out = _twisted_brep(ctx, g, width, bore, twist)
        volume = float(out.b3d().volume)
    else:
        slices = max(1, math.ceil(abs(angle) * max(math.sqrt(g.tip / (2 * tol)), z * 8 / math.tau)))
        limit = int(ctx.settings.max_tris) // (2 * slices + 2)
        pts = g.mesh_outline(tol, limit, tol / 2)
        out = _ruled_mesh(ctx, pts, z, g.root, width, twist=angle, steps=slices, bore=bore)
        volume = out.volume_mm3()
    return out, {
        "pitch_d_mm": 2 * rp,
        "lead_mm": math.tau * rp / math.tan(beta) if beta else None,
        "transverse_module_mm": mt,
        "transverse_pressure_deg": at,
        "tip_d_mm": 2 * g.tip,
        "root_d_mm": 2 * g.root,
        "twist_deg": twist,
        "volume_mm3": volume,
    }


def _twisted_brep(ctx: Ctx, g: Gear, width: float, bore: float, twist: float) -> Any:
    ctx.require("brep")
    import build123d as bd

    from cad_for_ai.kernel.brep import BrepModel, face_props

    if g.teeth > 256 or abs(twist) > 720:
        raise CadError("E_TOO_LARGE", "too many teeth or turns for the B-rep sweep", "use kernel=mesh")
    try:
        face = bd.Face(g.brep_outline())
        body = (
            bd.Solid.extrude_linear_with_rotation(face, (0, 0, 0), (0, 0, width), twist)
            if abs(twist) > 1e-10
            else bd.Solid.extrude(face, (0, 0, width))
        )
        if bore:
            tool = bd.Solid.make_cylinder(bore / 2, width + 2).translate((0, 0, -1))
            body = body.cut(tool)
        if not body.is_valid or len(body.solids()) != 1:
            raise ValueError("the swept gear is invalid")
    except (ValueError, RuntimeError, TypeError) as exc:
        raise CadError(
            "E_GEOM_OP_FAILED", "the helical profile could not be swept", "try the mesh kernel or a shorter face"
        ) from exc

    def role(_i: int, face: Any, _origin: Any) -> tuple[str, None]:
        p = face_props(face)
        if p.normal is not None and abs(p.normal[2]) > 0.999999:
            return ("top" if p.normal[2] > 0 else "bottom"), None
        if bore and p.type == "cyl" and math.isclose(p.radius_mm or 0, bore / 2):
            return "bore", None
        return "profile", None

    return BrepModel.from_shape(body, feature=ctx.feature, roles=role)


def _toothed(ctx: Ctx, profile: list[tuple[float, float]], teeth: int, tip: float, width: float, bore: float) -> Any:
    """Rotate a single symmetrical groove and connect adjacent tips along the land."""
    import manifold3d as md

    angle = math.atan2(profile[-1][1], profile[-1][0])
    pitch = math.tau / teeth
    if angle >= pitch / 2:
        raise CadError(
            "E_GEOM_OP_FAILED", "the groove overlaps the next tooth", "increase the tooth count or check the profile"
        )
    n = max(2, math.ceil((pitch - 2 * angle) * math.sqrt(tip / (8 * ctx.settings.tess_tol_mm))))
    if 4 * (2 * len(profile) + n) * teeth > ctx.settings.max_tris:
        raise CadError("E_TOO_LARGE", "drive profile exceeds max_tris", "reduce the number of teeth")
    groove = [(x, -y) for x, y in profile[:0:-1]] + profile
    groove.extend(
        (tip * math.cos(a), tip * math.sin(a)) for a in (angle + (pitch - 2 * angle) * j / n for j in range(1, n))
    )
    pts = []
    for i in range(teeth):
        c, s = math.cos(i * pitch), math.sin(i * pitch)
        pts.extend((x * c - y * s, x * s + y * c) for x, y in groove)
    part = md.CrossSection([pts]).extrude(width)
    return _solid(ctx, part, bore, width, "teeth")


def pulley(ctx: Ctx, designation: str, z: int, width: float, bore: float) -> tuple[Any, dict[str, Any]]:
    _check(z, width)
    key = designation.replace(" ", "").upper()
    key = {"GT2": "2GT", "2MR": "2GT", "GT2-2M": "2GT", "3MR": "3GT", "GT2-3M": "3GT"}.get(key, key)
    row = size_row(ctx, "timing_pulleys", key, param="profile")
    pitch, offset, depth = (positive(row, k) for k in ("pitch_mm", "pitch_offset_mm", "depth_mm"))
    tip = pitch * z / math.tau - offset
    root = tip - depth
    if z < 10 or root <= 0:
        raise CadError("E_PARAM_RANGE", "not enough room for the grooves", "use at least 10 teeth", param="teeth")
    _bore(bore, root, ctx.settings.tess_tol_mm)
    # A smooth, round-bottom design envelope. The catalogue sets the pitch,
    # depth and land radius. A supplier cutter is needed for production flanks.
    groove = []
    for i in range(25):
        t = i / 24
        a = 0.36 * math.tau * t / z
        r = root + depth * math.sin(math.pi * t / 2) ** 2
        groove.append((r * math.cos(a), r * math.sin(a)))
    out = _toothed(ctx, groove, z, tip, width, bore)
    return out, {
        "pitch_d_mm": z * pitch / math.pi,
        "pitch_mm": pitch,
        "outside_d_mm": 2 * tip,
        "root_d_mm": 2 * root,
        "volume_mm3": out.volume_mm3(),
        "profile_name": key,
        "source": str(row["source"]),
    }


def sprocket(ctx: Ctx, chain: str, z: int, bore: float, width: float | None) -> tuple[Any, dict[str, Any]]:
    _check(z, width or 1)
    key = chain.strip().upper().removesuffix("-1")
    row = size_row(ctx, "roller_chain_b", key, param="chain")
    pitch, roller, inner = (positive(row, k) for k in ("pitch_mm", "roller_d_mm", "inner_width_mm"))
    face = 0.9 * inner if width is None else width
    if face >= inner:
        raise CadError(
            "E_PARAM_RANGE", "the tooth is too wide for the chain", f"choose width_mm below {inner:g}", param="width_mm"
        )
    rp = pitch / (2 * math.sin(math.pi / z))
    seat = 0.505 * roller
    flank = 0.12 * roller * (z + 2)
    start = math.radians(130 - 90 / z) / 2
    rise = (0.5 * (pitch - roller) + 0.625 * pitch - 0.5 * roller + 0.8 * pitch / z) / 2
    tip = rp * math.cos(math.pi / z) + rise
    _bore(bore, rp - seat, ctx.settings.tess_tol_mm)
    groove = []
    for i in range(21):
        a = start * i / 20
        groove.append((rp - seat * math.cos(a), seat * math.sin(a)))
    # The flank arc and the roller seat share a normal at the junction.
    x, y = groove[-1]
    cx, cy = x + flank * math.cos(start), y - flank * math.sin(start)

    def point(a: float) -> tuple[float, float]:
        return cx - flank * math.cos(a), cy + flank * math.sin(a)

    left, right = start, math.pi / 2
    if math.hypot(*point(right)) < tip:
        right = math.pi
    for _ in range(56):
        mid = (left + right) / 2
        if math.hypot(*point(mid)) < tip:
            left = mid
        else:
            right = mid
    groove.extend(point(start + (right - start) * k / 16) for k in range(1, 17))
    out = _toothed(ctx, groove, z, tip, face, bore)
    return out, {
        "pitch_d_mm": 2 * rp,
        "pitch_mm": pitch,
        "roller_d_mm": roller,
        "seat_r_mm": seat,
        "width_mm": face,
        "outside_d_mm": 2 * tip,
        "root_d_mm": 2 * (rp - seat),
        "volume_mm3": out.volume_mm3(),
        "source": str(row["source"]),
    }
