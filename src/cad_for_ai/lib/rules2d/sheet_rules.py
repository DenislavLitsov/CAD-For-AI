"""Bend and hole measurements on the reference shell, in the coordinates of the part."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from cad_for_ai.core.types import Vec3


@dataclass(frozen=True)
class Feature:
    metric: str
    value: float
    limit: float
    at: Vec3
    ref: str | None


@dataclass(frozen=True)
class Bend:
    ref: str | None
    at: Vec3
    radius_mm: float
    angle_deg: float


def _flange(plane: Any, fold: Any, step: float) -> tuple[float, list]:
    """Straight extent perpendicular to a fold and any fold ends embedded in material."""
    mid = fold.position_at(0.5)
    along = fold.tangent_at(0.5)
    inward = plane.normal_at().cross(along)
    if plane.distance_to(mid + step * inward) > step / 2:
        inward = -inward
    reach = max((v.center() - mid).dot(inward) for v in plane.outer_wire().vertices())
    ends = []
    for side in (-1, 1):
        end = mid + along * (side * fold.length / 2)
        probe = end + along * (side * step) + inward * step
        if plane.distance_to(probe) < step / 2:
            ends.append(end)
    return float(reach), ends


def round_hole(wire: Any) -> tuple[float, Vec3] | None:
    """Recognize a complete circle, including an opening split across several coincident arcs."""
    from build123d import GeomType

    edges = wire.edges()
    if not edges or any(edge.geom_type != GeomType.CIRCLE for edge in edges):
        return None
    initial = edges[0]
    r = float(initial.radius)
    if not math.isclose(math.fsum(e.length for e in edges), math.tau * r, rel_tol=1e-9, abs_tol=1e-7):
        return None
    center = initial.arc_center
    if any(abs(float(edge.radius) - r) > 1e-7 or (edge.arc_center - center).length > 1e-7 for edge in edges[1:]):
        return None
    return 2 * r, tuple(float(v) for v in initial.position_at(0.5))


def inspect(model: Any, profile: dict) -> tuple[list[Bend], list[Feature], list[tuple[Vec3, str | None]]]:
    from build123d import Face
    from build123d.sheet_utils import is_positive_bend, surface_offset
    from OCP.BRepAdaptor import BRepAdaptor_Surface

    from cad_for_ai.kernel.sheet import b3d_params

    t = model.sheet.thickness_mm
    params = b3d_params(model.sheet)
    shell_faces = model.faces()
    radii = {}
    bends = []
    observations = []
    missing = {}
    for i, face in enumerate(shell_faces):
        props = model.face_props(i)
        if props.type != "cyl":
            continue
        r = props.radius_mm - surface_offset(params, is_positive_bend(face))
        radii[i] = r
        # A cylinder's U coordinate is the angle in radians. Use the
        # trimmed limits so either fold direction gives a positive sweep.
        surface = BRepAdaptor_Surface(face, True)
        angle = math.degrees(abs(surface.LastUParameter() - surface.FirstUParameter()))
        bends.append(Bend(props.name, props.centroid_mm, r, angle))
        observations.append(
            Feature("min_bend_radius_mm", r, profile.get("bend_radius_mm", t), props.centroid_mm, props.name)
        )
    for i, shape in enumerate(shell_faces):
        props = model.face_props(i)
        if props.type != "plane":
            continue
        face = Face(shape)
        holes = face.inner_wires()
        for wire in holes:
            # Do not infer a diameter from a slot's rounded end.
            circle = round_hole(wire)
            if circle is not None:
                diameter, at = circle
                observations.append(Feature("min_hole_d_mm", diameter, profile.get("min_hole_d_mm", t), at, props.name))
        for edge in face.outer_wire().edges():
            eid = model.edge_id(edge)
            if eid < 0:
                continue
            neighbors = model.edge_faces(eid)
            bend = next((fid for fid in neighbors if fid in radii), None)
            if bend is not None:
                if model.edge_props(eid).type != "line":
                    continue
                step = 0.01 * min(edge.length, t)
                length, ends = _flange(face, edge, step)
                observations.append(
                    Feature(
                        "min_flange_mm",
                        length,
                        profile.get("min_flange_mm", 4 * t),
                        tuple(edge.position_at(0.5)),
                        props.name,
                    )
                )
                for end in ends:
                    # Opposite sides of the same fold describe the same bend end.
                    axis = model.face_props(bend).axis
                    key = (bend, round(sum(a * b for a, b in zip(axis, end)), 6))
                    missing[key] = (tuple(end), model.face_props(bend).name)
                metric = "min_hole_to_bend_mm"
                limit = profile.get(metric, 2.5 * t + radii[bend])
            elif len(neighbors) == 1:
                metric = "min_hole_to_edge_mm"
                limit = profile.get(metric, 2 * t)
            else:
                continue
            for hole in holes:
                distance, point, _ = hole.distance_to_with_closest_points(edge)
                observations.append(Feature(metric, float(distance), limit, tuple(point), props.name))
    return bends, observations, list(missing.values())
