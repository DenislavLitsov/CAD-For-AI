"""An editable build plate is a static assembly of independently placed solid meshes.

The placements and the part hashes are authoritative. Recompute the footprint checks
from geometry before slicing, including when a plate is loaded from another project.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.asm import AsmModel

if TYPE_CHECKING:
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.model import Model

TOL_MM = 1e-6
MAX_INSTANCES = 128
PLATE_KEY = "print_plate"


def _invalid(message: str) -> CadError:
    return CadError("E_PARAM_RANGE", message, "Check the plate dimensions and part placements.", param="placements")


def number(value: Any, label: str, *, lo: float = -1e6, hi: float = 1e6) -> float:
    if type(value) not in (int, float) or not lo <= value <= hi or not math.isfinite(value):
        raise _invalid(f"{label} must be a finite number in [{lo:g}, {hi:g}].")
    return float(value)


def vector(value: Any, size: int, label: str, *, lo: float = -1e6) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) != size:
        raise _invalid(f"{label} needs {size} coordinates.")
    return [number(n, label, lo=lo) for n in value]


@dataclass(frozen=True)
class Bed:
    dimensions: tuple[float, float, float]
    gap: float
    edge: float

    @classmethod
    def create(cls, bed_mm: Sequence[float], gap_mm: float, edge_mm: float) -> Bed:
        x, y, z = vector(bed_mm, 3, "bed_mm", lo=0.001)
        gap = number(gap_mm, "gap_mm", lo=0)
        edge = number(edge_mm, "edge_mm", lo=0)
        if edge * 2 >= min(x, y):
            raise _invalid("The edge margin leaves no usable bed.")
        return cls((x, y, z), gap, edge)

    def json(self) -> dict:
        return {"version": 1, "bed_mm": list(self.dimensions), "gap_mm": self.gap, "edge_mm": self.edge}


def is_plate(model: Model) -> bool:
    return isinstance(model, AsmModel) and PLATE_KEY in model.meta


def plate_bed(model: Model) -> Bed:
    meta = model.meta.get(PLATE_KEY)
    if not isinstance(model, AsmModel) or not isinstance(meta, Mapping) or meta.get("version") != 1:
        raise CadError(
            "E_KERNEL_MISMATCH",
            "This assembly has no print layout.",
            "Use print.plate to place individual parts or export the assembly at its mechanical pose.",
            param="model",
        )
    if model.joints or model.couplings or not 1 <= len(model.parts) <= MAX_INSTANCES:
        raise _invalid(f"Use a static plate of 1 to {MAX_INSTANCES} parts.")
    return Bed.create(meta.get("bed_mm"), meta.get("gap_mm"), meta.get("edge_mm"))


def project_footprint(mesh: MeshModel) -> Any:
    """Project the actual mesh silhouette, retaining internal holes and disconnected islands."""
    import shapely

    section = mesh.manifold.project()
    rings = [shapely.LinearRing(contour) for contour in section.to_polygons() if len(contour) >= 3]
    footprint = shapely.build_area(shapely.MultiLineString(rings))
    if (
        footprint.is_empty
        or not footprint.is_valid
        or not math.isfinite(footprint.area)
        or not math.isclose(footprint.area, float(section.area()), rel_tol=1e-6, abs_tol=1e-7)
    ):
        raise CadError(
            "E_GEOM_OP_FAILED",
            "Could not resolve a closed plate footprint.",
            "Check for degenerate faces or repair the mesh before placement.",
        )
    return footprint


@dataclass
class Layout:
    bed: Bed
    placed: dict[str, MeshModel]
    positions: dict[str, dict]
    issues: list[dict]
    min_gap_mm: float | None
    min_edge_mm: float

    def report(self) -> dict:
        return {
            **self.bed.json(),
            "items": self.positions,
            "issues": self.issues,
            "ready": not self.issues,
            "min_gap_mm": self.min_gap_mm,
            "min_edge_mm": self.min_edge_mm,
        }

    def require_ready(self) -> None:
        if self.issues:
            item = self.issues[0]
            raise CadError(
                "E_PARAM_RANGE",
                "Print layout needs attention. " + item["message"],
                "Move, rotate or remove the affected parts and check the plate again.",
                param="model",
            )

    def combined(self) -> MeshModel:
        self.require_ready()
        first, *rest = self.placed.values()
        return first.boolean(rest, "union", feature="plate") if rest else first


def inspect_plate(plate: AsmModel, *, bed_mm: Sequence[float] | None = None, brim_mm: float = 0.0) -> Layout:
    """Check all rigid transforms, bed contact, height, true XY edge margins and projected pair gaps."""
    from cad_for_ai.kernel.mesh import MeshModel

    bed = plate_bed(plate)
    if bed_mm is not None and not np.allclose(vector(bed_mm, 3, "bed_mm"), bed.dimensions, atol=TOL_MM, rtol=0):
        raise CadError(
            "E_PARAM_CONFLICT",
            "The plate and printer build volumes differ.",
            "Choose a matching printer or prepare the plate for this printer.",
            param="printer",
        )
    bx, by, bz = bed.dimensions
    brim = number(brim_mm, "brim_mm", lo=0)
    edge = max(bed.edge, brim)
    gap = max(bed.gap, 2 * brim)
    placed: dict[str, MeshModel] = {}
    footprints: dict[str, Any] = {}
    positions: dict[str, dict] = {}
    issues: list[dict] = []
    min_edge = math.inf
    min_gap = math.inf
    for name in sorted(plate.parts):
        source = plate.part_model(name)
        m = plate.placements[name]
        r = m[:3, :3]
        if (
            not isinstance(source, MeshModel)
            or source.version_hash() != plate.parts[name].hash
            or not np.isfinite(m).all()
            or not np.allclose(m[3], [0, 0, 0, 1], atol=1e-9, rtol=0)
            or not np.allclose(r.T @ r, np.eye(3), atol=1e-9, rtol=0)
            or np.linalg.det(r) <= 0
        ):
            raise _invalid(f"{name} needs a rigid placement of a verified mesh.")
        mesh = source.transform(m)
        placed[name] = mesh
        lo, hi = (np.asarray(p) for p in mesh.bbox())
        if not np.isfinite([lo, hi]).all() or not mesh.volume_mm3() > 0:
            raise _invalid(f"{name} has no finite solid volume.")
        margin = float(min(lo[0], lo[1], bx - hi[0], by - hi[1]))
        min_edge = min(min_edge, margin)
        footprint = project_footprint(mesh)
        positions[name] = {
            "matrix": m.tolist(),
            "at_mm": ((lo[:2] + hi[:2]) / 2).tolist(),
            "size_mm": (hi - lo).tolist(),
            "min_mm": lo.tolist(),
            "max_mm": hi.tolist(),
            "edge_mm": margin,
            "area_mm2": float(footprint.area),
        }

        def issue(kind: str, message: str, names: list[str], amount: float) -> None:
            issues.append({"kind": kind, "parts": names, "message": message, "shortfall_mm": float(amount)})

        if abs(lo[2]) > TOL_MM:
            issue("contact", f"{name} starts at Z {lo[2]:.3f} mm instead of the bed.", [name], abs(lo[2]))
        if hi[2] > bz + TOL_MM:
            issue("height", f"{name} exceeds the build height by {hi[2] - bz:.3f} mm.", [name], hi[2] - bz)
        if margin < -TOL_MM:
            issue("outside", f"{name} extends {-margin:.3f} mm beyond the bed.", [name], -margin)
        elif margin + TOL_MM < edge:
            issue("edge", f"{name} has {margin:.3f} mm to the edge. Allow {edge:g} mm.", [name], edge - margin)
        for other, shape in footprints.items():
            distance = float(footprint.distance(shape))
            if not math.isfinite(distance):
                raise _invalid(f"Cannot measure the distance between {other} and {name}.")
            min_gap = min(min_gap, distance)
            if distance <= TOL_MM:
                overlap = float(footprint.intersection(shape).area)
                label = "overlap" if overlap > TOL_MM**2 else "touch"
                issue(label, f"{other} and {name} {label} in the XY projection.", [other, name], max(0, gap - distance))
                issues[-1]["overlap_mm2"] = overlap
            elif distance + TOL_MM < gap:
                issue(
                    "gap",
                    f"{other} and {name} are {distance:.3f} mm apart. Allow {gap:g} mm.",
                    [other, name],
                    gap - distance,
                )
        footprints[name] = footprint
    return Layout(bed, placed, positions, issues, None if math.isinf(min_gap) else min_gap, min_edge)
