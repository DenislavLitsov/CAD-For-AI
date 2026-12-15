"""Right-handed compression springs with circular sections in radial planes."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError


@dataclass(frozen=True)
class Spring:
    wire: float
    mean: float
    length: float
    active: float
    ends: str
    pitch: float
    total: float
    solid: float

    @classmethod
    def make(cls, d: float, D: float, L: float, n: float, ends: str) -> Spring:
        if n <= 0:
            raise CadError("E_PARAM_RANGE", "no active turns", "use active_coils > 0", param="active_coils")
        if D <= d:
            raise CadError("E_PARAM_RANGE", "wire crosses the axis", "use mean_d_mm > wire_d_mm", param="mean_d_mm")
        total = n + (0 if ends == "open" else 2)
        solid = d * (total + (0 if ends == "closed_ground" else 1))
        if L <= solid:
            raise CadError(
                "E_PARAM_RANGE",
                "the turns touch or overlap",
                f"use free_length_mm > {solid:g} mm",
                param="free_length_mm",
            )
        if total > 5000 or max(L, D) > 1e6:
            raise CadError("E_TOO_LARGE", "spring exceeds construction limits", "reduce the turn count or dimensions")
        pitch = d + (L - solid) / n
        return cls(d, D, L, n, ends, pitch, total, solid)

    def spans(self) -> list[tuple[float, float, float]]:
        """(turns, start Z, end Z). Leave a microscopic gap so the end does not touch the next coil."""
        r = self.wire / 2
        if self.ends == "open":
            return [(self.active, r, self.length - r)]
        gap = min(self.wire / 1000, 0.001, (self.length - self.solid) / 4)
        start = 0.0 if self.ends == "closed_ground" else r
        shoulder = start + self.wire + gap
        return [
            (1, start, shoulder),
            (self.active, shoulder, self.length - shoulder),
            (1, self.length - shoulder, self.length - start),
        ]

    def mesh(self, ctx: Ctx) -> Any:
        import numpy as np

        from cad_for_ai.kernel.mesh import MeshModel

        r, R = self.wire / 2, self.mean / 2
        tol = ctx.settings.tess_tol_mm
        n = max(32, 4 * math.ceil(math.pi * math.sqrt((R + r) / tol) / 4))
        m = max(16, 4 * math.ceil(math.pi * math.sqrt(r / tol) / 4))
        if 2 * m * (self.total * n + 4) > ctx.settings.max_tris:
            raise CadError("E_TOO_LARGE", "spring exceeds max_tris", "use fewer turns or a coarser tess_tol_mm")
        rings = []
        phase = 0.0
        arc = math.tau * np.arange(m) / m
        radii = R + r * np.cos(arc)
        for turns, start, end in self.spans():
            count = math.ceil(n * turns)
            t = np.linspace(phase, phase + turns, count + 1)[:, None] * math.tau
            z = np.linspace(start, end, count + 1)[:, None] + r * np.sin(arc)
            rings.append(np.stack((radii * np.cos(t), radii * np.sin(t), z), axis=2)[1 if rings else 0 :])
            phase += turns

        verts = np.vstack(rings).reshape(-1, 3)
        idx = np.arange(len(verts) - m).reshape(-1, m)
        a, b = idx.ravel(), np.roll(idx, -1, axis=1).ravel()
        # Two end fans about their own wire centre. The lateral triangles follow
        # the screw motion first, then the radial cross-section counterclockwise.
        cap = len(verts)
        verts = np.vstack([verts, verts[:m].mean(axis=0), verts[-m:].mean(axis=0)])
        triangles = np.vstack(
            [
                np.column_stack([a, a + m, b]),
                np.column_stack([b, a + m, b + m]),
                np.column_stack([a[:m], b[:m], np.full(m, cap)]),
                np.column_stack([a[-m:] + m, np.full(m, cap + 1), b[-m:] + m]),
            ]
        )
        model = MeshModel.from_arrays(verts, triangles, feature=ctx.feature)
        solid = model.manifold
        if self.ends == "closed_ground":
            solid = solid.trim_by_plane((0, 0, 1), 0).trim_by_plane((0, 0, -1), -self.length)
        if solid.num_tri() > ctx.settings.max_tris:
            raise CadError("E_TOO_LARGE", "Final spring exceeds max_tris", "use fewer turns or a coarser tess_tol_mm")
        return MeshModel.from_manifold(solid, feature=ctx.feature, role="wire", roles_by_normal=True)

    def brep(self, ctx: Ctx) -> Any:
        ctx.require("brep")
        result = self._sweep(ctx, 1)
        if self.ends != "closed_ground":
            return result
        # A trimmed periodic surface can retain its uncut bounding box in
        # OCCT. Rebuild with separate arcs if the ground planes are missed.
        for sections in (8, 16):
            low, high = result.bbox()
            if abs(low[2]) <= 1e-4 and abs(high[2] - self.length) <= 1e-4:
                return result
            ctx.check_cancel()
            result = self._sweep(ctx, sections)
        low, high = result.bbox()
        if abs(low[2]) > 1e-4 or abs(high[2] - self.length) > 1e-4:
            raise CadError(
                "E_GEOM_OP_FAILED",
                "Ground spring bounds disagree with the end planes.",
                "Use kernel=mesh to verify the free length.",
                retry={"kernel": "mesh"},
            )
        return result

    def _sweep(self, ctx: Ctx, sections: int) -> Any:
        import build123d as bd
        from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipeShell
        from OCP.TopoDS import TopoDS

        from cad_for_ai.kernel.brep import BrepModel, face_props

        if self.total > 128:
            raise CadError(
                "E_TOO_LARGE", "B-rep spring exceeds 128 turns", "reduce turns or use mesh", retry={"kernel": "mesh"}
            )
        r, R = self.wire / 2, self.mean / 2
        solids = []
        phase = 0.0
        try:
            for turns, start, end in self.spans():
                path = bd.Edge.make_helix((end - start) / turns, end - start, R, center=(0, 0, start))
                plane = bd.Plane(origin=(R, 0, start), x_dir=(1, 0, 0), z_dir=(0, 1, 0))
                if sections == 1:
                    section = bd.Wire.make_circle(r, plane)
                else:
                    section = bd.Wire(
                        [
                            bd.Edge.make_circle(
                                r, plane, start_angle=i * 360 / sections, end_angle=(i + 1) * 360 / sections
                            )
                            for i in range(sections)
                        ]
                    )
                sweep = BRepOffsetAPI_MakePipeShell(bd.Wire(path).wrapped)
                sweep.SetMode(True)
                sweep.SetMaxSegments(max(100, math.ceil(turns * 32)))
                sweep.SetTolerance(1e-6, 1e-6, 1e-5)
                sweep.Add(section.wrapped, False, False)
                sweep.Build()
                if not sweep.IsDone() or not sweep.MakeSolid():
                    raise ValueError("the wire did not close")
                segment = bd.Solid(TopoDS.Solid(sweep.Shape())).rotate(bd.Axis.Z, phase * 360)
                solids.append(segment)
                phase += turns
            spring = solids[0].fuse(*solids[1:]) if len(solids) > 1 else solids[0]
            if self.ends == "closed_ground":
                margin = R + 2 * r
                box = bd.Solid.make_box(2 * margin, 2 * margin, self.length, bd.Plane(origin=(-margin, -margin, 0)))
                clipped = spring.intersect(box).solids()
                if len(clipped) != 1:
                    raise ValueError("the ground faces split the coil")
                spring = clipped[0]
            if spring is None or not spring.is_valid or len(spring.solids()) != 1:
                raise ValueError("invalid or disconnected coil")
        except (RuntimeError, ValueError) as err:
            raise CadError(
                "E_GEOM_OP_FAILED", f"spring sweep failed: {err}", "use the mesh kernel", retry={"kernel": "mesh"}
            ) from err

        def role(i: int, face: Any, origin: Any) -> tuple[str, None]:
            p = face_props(face)
            if p.normal is not None and abs(p.normal[2]) > 0.999:
                return ("top" if p.normal[2] > 0 else "bottom"), None
            return "wire", None

        return BrepModel.from_shape(spring, feature=ctx.feature, roles=role)
