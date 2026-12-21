"""Screw-motion solids for metric, Unified coarse and metric trapezoidal profiles."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.std.tables import size_row


@dataclass(frozen=True)
class Thread:
    d: float
    pitch: float
    internal: bool
    offset: float  # signed radial allowance, positive for the bore cutter

    @property
    def h(self) -> float:
        """Height of the fundamental 60 degree triangle."""
        return math.sqrt(3) * self.pitch / 2

    def dimensions(self) -> dict[str, float]:
        """ISO 724:2023 basic diameters, unrounded. The allowance only moves the manufactured surface."""
        return {
            "d_mm": self.d,
            "pitch_mm": self.pitch,
            "d2_mm": self.d - 3 * self.h / 4,
            "d1_mm": self.d - 5 * self.h / 4,
            "d3_mm": self.d - 17 * self.h / 12,
        }

    def radius(self, phase: float) -> float:
        """Radius at a fraction of a turn, from crest centre (0) to root centre (1/2) and back.

        The flat at the major diameter spans P/8. The 60 degree flanks meet the internal flat (width
        P/4) or the external root arc (radius H/6) tangential to both flanks at phase 3/8 and 5/8.
        """
        r = self.d / 2 + self.offset
        x = min(phase, 1 - phase)
        if x <= 1 / 16:
            return r
        if x <= 3 / 8:
            return r - math.sqrt(3) * self.pitch * (x - 1 / 16)
        if self.internal:
            return r - 5 * self.h / 8
        rho = self.h / 6
        return r - 17 * self.h / 24 + rho - math.sqrt(rho**2 - ((x - 0.5) * self.pitch) ** 2)

    def xy(self, phase: float) -> tuple[float, float]:
        r = self.radius(phase)
        return r * math.cos(math.tau * phase), r * math.sin(math.tau * phase)

    def flank_interval(self) -> tuple[float, float]:
        return 1 / 16, 3 / 8


@dataclass(frozen=True)
class Trapezoid(Thread):
    clearance: float

    def dimensions(self) -> dict[str, float]:
        return {
            "d_mm": self.d,
            "pitch_mm": self.pitch,
            "d2_mm": self.d - self.pitch / 2,
            "d3_mm": self.d - self.pitch - 2 * self.clearance,
            "clearance_mm": self.clearance,
        }

    def flank_interval(self) -> tuple[float, float]:
        tangent = math.tan(math.radians(15))
        return (1 - tangent) / 4, 0.25 + (0.25 + self.clearance / self.pitch) * tangent

    def radius(self, phase: float) -> float:
        x = min(phase, 1 - phase)
        flank = self.d / 2 - self.pitch / 4 + (0.25 - x) * self.pitch / math.tan(math.radians(15))
        return min(self.d / 2, max(self.d / 2 - self.pitch / 2 - self.clearance, flank))


def trapezoid(spec: str) -> Trapezoid:
    found = re.fullmatch(r"tr\s*(\d{1,4}(?:\.\d+)?)\s*[x×]\s*(\d{1,2}(?:\.\d+)?)", spec.strip(), re.IGNORECASE)
    if not found:
        raise CadError(
            "E_PARAM_RANGE", "invalid trapezoidal designation", "use Tr8x2 for a single-start thread", param="spec"
        )
    d, p = map(float, found.groups())
    if p not in (1.5, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 14):
        raise CadError(
            "E_PARAM_RANGE",
            "unsupported trapezoidal pitch",
            "use an available single-start pitch",
            param="spec",
            allowed=[1.5, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 14],
        )
    ac = 0.15 if p == 1.5 else 0.25 if p <= 6 else 0.5
    if d - p - 2 * ac <= 0 or d < 2 * p:
        raise CadError(
            "E_PARAM_RANGE",
            "pitch leaves too little core",
            "increase the nominal diameter or reduce the pitch",
            param="spec",
        )
    return Trapezoid(d, p, False, 0, ac)


def unified(ctx: Ctx, size: str) -> tuple[Thread, int]:
    """Canonical coarse size, with a round-root 60 degree design profile."""
    key = re.sub(r'\s+|["″]', "", size.upper()).removesuffix("UNC").removeprefix("UNC")
    if re.fullmatch(r"(?:4|5|6|8|10|12)-\d+", key):
        key = "#" + key
    row = size_row(ctx, "unc", key, param="size")
    major = row.get("major_in")
    tpi = row.get("tpi")
    if (
        type(major) not in (float, int)
        or not 0 < major < math.inf
        or type(tpi) is not int
        or tpi <= 0
        or major * tpi <= 1.23
    ):
        raise CadError("E_SCHEMA_INVALID", "invalid UNC row", "check the nominal inch diameter and thread count")
    return Thread(25.4 * major, 25.4 / tpi, False, 0.0), tpi


def metric(ctx: Ctx, spec: str, internal: bool, allowance: float) -> Thread:
    match = re.fullmatch(r"[Mm]\s*(\d{1,3}(?:\.\d{1,3})?)(?:\s*[xX×]\s*(\d{1,2}(?:\.\d{1,3})?))?", spec.strip())
    if not match:
        raise CadError(
            "E_PARAM_RANGE",
            f"invalid metric thread {spec!r}",
            "use a size such as M6 or M6x1 (diameter x pitch in mm)",
            param="spec",
        )
    d = float(match[1])
    size = f"M{d:g}"
    row = size_row(ctx, "iso261", size, param="spec")
    coarse, fine = row.get("pitch_mm"), row.get("fine_mm", [])
    if (
        row.get("d_mm") != d
        or not isinstance(fine, list)
        or any(type(p) not in (int, float) or not 0 < p < d / 1.227 for p in [coarse, *fine])
    ):
        raise CadError("E_SCHEMA_INVALID", f"invalid diameter or pitch for {size}", "check the iso261.json override")
    pitch = float(match[2]) if match[2] else float(coarse)
    if pitch not in [coarse, *fine]:
        raise CadError(
            "E_PARAM_RANGE",
            f"{size} has no listed pitch {pitch:g} mm",
            f"omit pitch for the {coarse:g} mm coarse thread",
            param="spec",
            allowed=[f"{size}x{p:g}" for p in [coarse, *fine]],
            retry={"spec": size},
        )
    thread = Thread(d, pitch, internal, allowance if internal or not allowance else -allowance)
    if thread.radius(0.5) <= 0:
        raise CadError(
            "E_PARAM_RANGE",
            f"radial allowance {allowance:g} mm removes the core of {size}",
            "use an allowance smaller than half the root diameter",
            param="allowance_mm",
            retry={"allowance_mm": 0},
        )
    return thread


def mesh_thread(
    thread: Thread, length: float, feature: str, tol: float, max_tris: int, *, left_hand: bool = False
) -> tuple[Any, float]:
    """Twist the polar section to form the solid. Both end caps are fans around the axis."""
    import numpy as np

    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable

    # Multiples of 16 include the junctions of the 60 degree profile.
    turns = length / thread.pitch
    step_count = math.pi * math.sqrt((2 * thread.radius(0) + 2 * thread.pitch) / tol)
    if not math.isfinite(step_count) or not math.isfinite(turns) or step_count > max_tris or turns > max_tris:
        raise CadError("E_TOO_LARGE", "thread exceeds max_tris", "use a shorter thread or coarser tess_tol_mm")
    n = 16 * max(3, math.ceil(step_count / 16))
    # Give the first and last rings room for the acute angle between a flank and a cut end. Thin bands
    # here, or a triangulation across nearly collinear points on a cap, introduce artificial slivers.
    dz = thread.pitch / n
    end = max(dz, min(0.031, 3.1 * tol))
    if length <= 2 * end:
        steps = max(1, math.ceil(length / dz))
        end = length / steps
    else:
        steps = 2 + math.ceil((length - 2 * end) / dz)
    tris = 2 * n * (steps + 1)
    if tris > max_tris:
        raise CadError(
            "E_TOO_LARGE",
            f"thread needs {tris} triangles, max_tris is {max_tris}",
            "use a shorter thread or coarser tess_tol_mm",
            param="length_mm",
        )
    z = np.r_[0, np.linspace(end, length - end, steps - 1), length]
    theta = math.tau * (np.arange(n) / n + z[:, None] / thread.pitch)
    r = np.array([thread.radius(i / n) for i in range(n)])
    rings = np.stack((r * np.cos(theta), r * np.sin(theta), np.broadcast_to(z[:, None], theta.shape)), axis=2)
    # Offset the seam at each end to balance the angular span of a triangle against its axial phase span.
    q = end / dz
    shift = math.ceil(q / 2) if q > 1.5 else 0
    rings[0] = np.roll(rings[0], -shift, axis=0)
    rings[-1] = np.roll(rings[-1], shift, axis=0)
    verts = np.vstack((rings.reshape(-1, 3), [[0, 0, 0], [0, 0, length]]))
    idx = np.arange(n * steps).reshape(-1, n)
    a, b = idx.ravel(), np.roll(idx, -1, axis=1).ravel()
    triangles = np.vstack(
        (
            np.column_stack((a, b, a + n)),
            np.column_stack((a + n, b, b + n)),
            np.column_stack((a[:n], np.full(n, len(verts) - 2), b[:n])),
            np.column_stack((a[-n:] + n, b[-n:] + n, np.full(n, len(verts) - 1))),
        )
    )
    labels = np.repeat([1, 2, 3], [2 * n * steps, n, n])
    if left_hand:
        # Reflection in XZ keeps the crest at +X at z=0. Reverse every
        # triangle, including the end fans, to retain outward normals.
        verts[:, 1] *= -1
        triangles = triangles[:, [0, 2, 1]]
    names = NameTable({1: f"{feature}.thread", 2: f"{feature}.bottom", 3: f"{feature}.top"})
    # Interpolating a surface triangle: the angular chord costs at most R delta_theta^2 / 8.
    # Radius variation is bounded by the flank slope. The mean absolute deviation of
    # the three phases from their barycentre is bounded by half their range.
    angle_span = math.tau * max(1, abs(q - shift), abs(q - shift - 1)) / n
    slope = 1 / math.tan(math.radians(15)) if isinstance(thread, Trapezoid) else math.sqrt(3)
    bound = thread.radius(0) * angle_span**2 / 8 + slope * dz * (shift + 1) / 2
    return MeshModel.from_arrays(verts, triangles, labels, names, feature=feature), bound


def brep_thread(thread: Thread, length: float, feature: str, *, left_hand: bool = False) -> Any:
    """Sweep a transverse wire along the axis using a helical guide to specify the rotation.

    Circle arcs describe the flats. Interpolated curves describe the spirals of the flanks and the root.
    OCCT's default limit on spline spans loses accuracy after several turns, so scale it with length.
    """
    import build123d as bd
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipeShell
    from OCP.TopoDS import TopoDS

    from cad_for_ai.kernel.brep import BrepModel, face_props

    turns = length / thread.pitch
    if turns > 128:
        raise CadError(
            "E_TOO_LARGE",
            "B-rep thread exceeds 128 turns",
            "reduce length_mm or use the mesh kernel",
            param="length_mm",
            retry={"kernel": "mesh"},
        )

    def flank(a: float, b: float) -> Any:
        return bd.Edge.make_spline([(*thread.xy(a + (b - a) * i / 32), 0) for i in range(33)])

    def role(index: int, face: Any, origin: Any) -> tuple[str, None]:
        props = face_props(face)
        if props.type == "plane":
            return ("top" if props.centroid_mm[2] > length / 2 else "bottom"), None
        return "thread", None

    try:
        first, last = thread.flank_interval()
        crest = bd.Edge.make_circle(thread.radius(0), start_angle=-360 * first, end_angle=360 * first)
        if thread.internal or isinstance(thread, Trapezoid):
            root = bd.Edge.make_circle(thread.radius(0.5), start_angle=360 * last, end_angle=360 * (1 - last))
        else:
            # Equal angles along the root arc sample both tangent ends more closely.
            phases = [0.5 + math.sin((i / 16 - 1) * math.pi / 3) * thread.h / (6 * thread.pitch) for i in range(33)]
            root = bd.Edge.make_spline([(*thread.xy(f), 0) for f in phases])
        section = bd.Wire([crest, flank(first, last), root, flank(1 - last, 1 - first)])
        axis = bd.Wire([bd.Edge.make_line((0, 0, 0), (0, 0, length))])
        guide = bd.Wire([bd.Edge.make_helix(thread.pitch, length, 1, lefthand=left_hand)])
        sweep = BRepOffsetAPI_MakePipeShell(axis.wrapped)
        sweep.SetMode(guide.wrapped, False)
        sweep.SetMaxSegments(max(100, math.ceil(32 * turns)))
        sweep.SetTolerance(1e-6, 1e-6, 1e-5)
        sweep.Add(section.wrapped)
        sweep.Build()
        if not sweep.IsDone() or not sweep.MakeSolid():
            raise ValueError("the thread sweep did not close")
        solid = bd.Solid(TopoDS.Solid(sweep.Shape()))
        expected = bd.Face(section).area * length
        if not solid.is_valid or not math.isclose(solid.volume, expected, rel_tol=1e-4):
            raise ValueError("the thread sweep failed its validity or volume check")
        return BrepModel.from_shape(solid, feature=feature, roles=role)
    except (ValueError, RuntimeError) as exc:
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"thread sweep failed: {exc}",
            "try the mesh thread",
            retry={"kernel": "mesh"},
        ) from exc
