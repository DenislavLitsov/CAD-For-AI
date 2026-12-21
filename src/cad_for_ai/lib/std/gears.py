"""Involute spur gears with radial root extensions and straight-sided racks."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError

FLANK_TOL_MM = 1e-6


def _check(valid: bool, param: str, msg: str) -> None:
    if not valid:
        raise CadError("E_PARAM_RANGE", f"invalid {param}", msg, param=param)


def _large() -> CadError:
    return CadError("E_TOO_LARGE", "gear profile exceeds the construction limit", "reduce teeth or module_mm")


def _xy(radius: float, angle: float) -> tuple[float, float]:
    return radius * math.cos(angle), radius * math.sin(angle)


@dataclass(frozen=True)
class Gear:
    module: float
    teeth: int
    pressure: float
    pitch: float
    thickness: float
    dedendum: float
    addendum: float
    base: float
    root: float
    tip: float
    base_half: float

    @classmethod
    def make(cls, m: float, z: int, angle: float, x: float, backlash: float, bore: float, rack: bool) -> Gear:
        _check(z >= (1 if rack else 3), "teeth", "use at least one rack tooth or three spur teeth")
        if z > 100000 or m * z > 1e6:
            raise _large()
        _check(0 < angle < 90, "pressure_deg", "use a pressure angle between 0 and 90 degrees")
        _check(-1 < x < 1.25, "profile_shift", "retain positive addendum and dedendum, -1 < x < 1.25")
        a = math.radians(angle)
        pitch = math.pi * m
        thickness = pitch / 2 + 2 * m * x * math.tan(a) - backlash
        _check(
            0 < thickness < pitch,
            "backlash_mm",
            "reduce backlash or adjust profile_shift for positive tooth width and gap",
        )
        add, ded = m * (1 + x), m * (1.25 - x)
        rp = m * z / 2
        gear = cls(
            m,
            z,
            a,
            pitch,
            thickness,
            ded,
            add,
            rp * math.cos(a),
            rp - ded,
            rp + add,
            thickness / (2 * rp) + math.tan(a) - a,
        )
        if rack:
            if bore:
                raise CadError(
                    "E_PARAM_CONFLICT", "a rack has no hub", "omit bore_mm", param="bore_mm", retry={"bore_mm": 0}
                )
            tip_half, root_half = gear.rack_widths()
            _check(
                0 < tip_half < root_half < pitch / 2,
                "pressure_deg",
                "reduce rack pressure angle or backlash to keep tips and gaps",
            )
        else:
            _check(gear.root > 0, "teeth", "increase the tooth count or profile shift to leave a root circle")
            _check(bore < 2 * gear.root, "bore_mm", f"use a bore smaller than the {2 * gear.root:g} mm root diameter")
            lo, hi = gear.range()
            _check(
                gear.half_angle(hi) > 0,
                "backlash_mm",
                "avoid pointed teeth by reducing backlash, shift or pressure angle",
            )
            _check(
                gear.half_angle(lo) < math.pi / z,
                "profile_shift",
                "reduce the shift or change pressure angle to keep tooth gaps",
            )
        return gear

    def rack_widths(self) -> tuple[float, float]:
        """Half thickness at the tip and root lines."""
        slope = math.tan(self.pressure)
        return self.thickness / 2 - self.addendum * slope, self.thickness / 2 + self.dedendum * slope

    def rack(self) -> list[tuple[float, float]]:
        half_tip, half_root = self.rack_widths()
        length = self.pitch * self.teeth
        y = -self.dedendum
        pts = [(0, y - self.module), (length, y - self.module), (length, y)]
        for i in reversed(range(self.teeth)):
            x = self.pitch * (i + 0.5)
            pts.extend(
                [(x + half_root, y), (x + half_tip, self.addendum), (x - half_tip, self.addendum), (x - half_root, y)]
            )
        pts.append((0, y))
        return pts

    def range(self) -> tuple[float, float]:
        """Limits on the roll parameter t=tan(alpha), truncated at the base circle."""
        return math.sqrt(max(0, (self.root / self.base) ** 2 - 1)), math.sqrt((self.tip / self.base) ** 2 - 1)

    def half_angle(self, t: float) -> float:
        return self.base_half - (t - math.atan(t))

    def flank(self, t: float, axis: float, side: int) -> tuple[float, float]:
        return _xy(self.base * math.hypot(1, t), axis + side * self.half_angle(t))

    def mesh_outline(self, tol: float, point_limit: int, flank_tol: float = FLANK_TOL_MM) -> list[tuple[float, float]]:
        """CCW teeth. The norm of the second derivative in t equals radius, bounded by tip."""
        lo, hi = self.range()
        start, end = self.half_angle(lo), self.half_angle(hi)
        pitch = math.tau / self.teeth
        length_bound = (hi - lo) * math.sqrt(self.tip / (8 * min(flank_tol, tol)))
        if not math.isfinite(length_bound) or length_bound > point_limit:
            raise _large()
        n = max(1, math.ceil(length_bound))
        tip_n = math.ceil(2 * end * math.sqrt(self.tip / (8 * tol)))
        gap_n = math.ceil((pitch - 2 * start) * math.sqrt(self.root / (8 * tol)))
        # Keep the arcs nondegenerate even at a very coarse tessellation setting.
        gap_n = max(gap_n, 2)
        per_tooth = 2 * n + tip_n + gap_n + (2 if self.root < self.base else 0)
        if self.teeth * per_tooth > point_limit:
            raise _large()
        pts = []
        for i in range(self.teeth):
            a = pitch * i
            if self.root < self.base:
                pts.append(_xy(self.root, a - start))
            pts.extend(self.flank(lo + (hi - lo) * j / n, a, -1) for j in range(n + 1))
            pts.extend(_xy(self.tip, a - end + 2 * end * j / tip_n) for j in range(1, tip_n))
            pts.extend(self.flank(lo + (hi - lo) * j / n, a, 1) for j in reversed(range(n + 1)))
            if self.root < self.base:
                pts.append(_xy(self.root, a + start))
            pts.extend(_xy(self.root, a + start + (pitch - 2 * start) * j / gap_n) for j in range(1, gap_n))
        return pts

    def brep_flank(self, axis: float, side: int) -> Any:
        """Cubic Hermite segments. The fourth derivative has norm rb*sqrt(9+t*t).
        The error bound on an interval h is max(norm(f''''))*h**4/384.
        """
        import build123d as bd
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
        from OCP.collections import Array1_double, Array1_gp_Pnt, Array1_int
        from OCP.Geom import Geom_BSplineCurve
        from OCP.gp import gp_Pnt

        lo, hi = self.range()
        n = max(1, math.ceil((hi - lo) * (self.base * math.hypot(3, hi) / (384 * FLANK_TOL_MM)) ** 0.25))
        if side > 0:
            lo, hi = hi, lo
        step = (hi - lo) / n
        pts = Array1_gp_Pnt(1, 3 * n + 1)
        knots = Array1_double(1, n + 1)
        mult = Array1_int(1, n + 1)
        for j in range(n + 1):
            t = lo + j * step
            x, y = self.flank(t, axis, side)
            dx, dy = _xy(self.base * t * step / 3, axis + side * (self.base_half - t))
            if j:
                pts.SetValue(3 * j, gp_Pnt(x - dx, y - dy, 0))
            pts.SetValue(3 * j + 1, gp_Pnt(x, y, 0))
            if j < n:
                pts.SetValue(3 * j + 2, gp_Pnt(x + dx, y + dy, 0))
            knots.SetValue(j + 1, float(j))
            mult.SetValue(j + 1, 4 if j in (0, n) else 3)
        curve = Geom_BSplineCurve(pts, knots, mult, 3)
        return bd.Edge(BRepBuilderAPI_MakeEdge(curve).Edge())

    def brep_outline(self) -> Any:
        import build123d as bd

        lo, hi = self.range()
        start, end = self.half_angle(lo), self.half_angle(hi)
        pitch = math.tau / self.teeth
        edges = []

        def arc(r: float, a: float, b: float) -> Any:
            return bd.Edge.make_three_point_arc(*[_xy(r, t) for t in (a, (a + b) / 2, b)])

        for i in range(self.teeth):
            a = pitch * i
            if self.root < self.base:
                edges.append(bd.Edge.make_line(_xy(self.root, a - start), _xy(self.base, a - start)))
            edges.extend([self.brep_flank(a, -1), arc(self.tip, a - end, a + end), self.brep_flank(a, 1)])
            if self.root < self.base:
                edges.append(bd.Edge.make_line(_xy(self.base, a + start), _xy(self.root, a + start)))
            edges.append(arc(self.root, a + start, a + pitch - start))
        return bd.Wire(edges)


def solid(
    ctx: Ctx, g: Gear, width: float, bore: float, rack: bool, kernel: str, flank_tol: float = FLANK_TOL_MM
) -> tuple[Any, float]:
    if kernel == "brep":
        ctx.require("brep")
        import build123d as bd

        from cad_for_ai.kernel.brep import BrepModel, face_props

        if g.teeth > 512:
            raise _large()
        wire = bd.Wire.make_polygon(g.rack()) if rack else g.brep_outline()
        holes = [bd.Wire.make_circle(bore / 2)] if bore else []
        part = bd.Solid.extrude(bd.Face(wire, holes), (0, 0, width))
        if not part.is_valid:
            raise CadError("E_GEOM_OP_FAILED", "invalid gear profile", "try the mesh kernel", retry={"kernel": "mesh"})

        def role(i: int, face: Any, origin: Any) -> tuple[str, None]:
            p = face_props(face)
            if p.normal is not None and abs(p.normal[2]) > 0.999:
                return ("top" if p.normal[2] > 0 else "bottom"), None
            if bore and p.type == "cyl" and math.isclose(p.radius_mm or 0, bore / 2):
                return "bore", None
            return "profile", None

        return BrepModel.from_shape(part, feature=ctx.feature, roles=role), FLANK_TOL_MM

    import manifold3d as md

    from cad_for_ai.kernel.mesh import MeshModel

    tol = float(ctx.settings.tess_tol_mm)
    if bore:
        # A chord across the root arc cuts inside the nominal root circle.
        # Leave space for the bore even if the configured tolerance is larger
        # than the entire rim. Reject unresolved gaps before creating islands.
        rim = g.root - bore / 2
        _check(rim > max(1e-7, 64 * math.ulp(g.root)), "bore_mm", "leave a resolvable rim inside the root circle")
        tol = min(tol, rim / 4)
    limit = int(ctx.settings.max_tris) // 4
    if 4 * g.teeth + 4 > limit:
        raise _large()
    pts = g.rack() if rack else g.mesh_outline(tol, limit, flank_tol)
    outline = md.CrossSection([pts])
    if bore:
        n = max(32, 4 * math.ceil(math.pi * math.sqrt(bore / (16 * tol))))
        if len(pts) + n > limit:
            raise _large()
        outline -= md.CrossSection.circle(bore / 2, n)
        if outline.num_contour() != 2:
            raise CadError(
                "E_GEOM_OP_FAILED", "Gear bore broke through the root.", "Use a smaller bore_mm.", param="bore_mm"
            )
    part = md.Manifold.extrude(outline, width)
    return MeshModel.from_manifold(part, feature=ctx.feature, role="profile", roles_by_normal=True), tol
