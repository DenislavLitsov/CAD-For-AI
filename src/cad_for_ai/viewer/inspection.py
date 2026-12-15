"""Read-only kernel measurements and section contours for the local viewer.

All points are world coordinates in mm, including posed assemblies. Never infer face
properties or nearest points from the viewer's reduced, float32 display geometry.
"""

from __future__ import annotations

import math
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.refs import parse_entity_ref
from cad_for_ai.kernel.model import Model, Selection, to_jsonable
from cad_for_ai.kernel.sections import Section2D, planar_section, plane_frame
from cad_for_ai.kernel.select import select
from cad_for_ai.lib.measure import distance, massprops, sections


def _face(model: Model, ref: str, pose: dict) -> distance.Item:
    if not isinstance(ref, str) or not ref.strip() or len(ref) > 512 or "::" in ref:
        raise ValueError("Select a face of the displayed version.")
    parsed = parse_entity_ref(ref)
    terms = parsed.selector.terms
    if parsed.model is not None or len(terms) != 1 or terms[0].kind not in {"eref", "raw", "tag"}:
        raise ValueError("Select a single named face or a version-specific face index.")
    selection = select(model, parsed.selector, qual=parsed.qual, one=True, pose=pose)
    if selection.kind != "face" or not hasattr(selection.model, "face_props"):
        raise ValueError("Choose a face on a mesh or B-rep.")
    return distance.items_of(selection, pose)[0]


def _properties(item: distance.Item, ref: str) -> dict:
    face = item.model.face_props(item.ids[0])
    props = asdict(face)
    for name in ("normal", "axis", "centroid_mm", "axis_point_mm"):
        if props[name] is not None:
            v = np.asarray(props[name], dtype=float)
            props[name] = (item.place(v) if name.endswith("_mm") else item.turn(v)).tolist()
    method, accuracy = massprops.accuracy_of(item.model)
    # Match measure.radius. A cone is measured at the centroid's axial station.
    # A torus reports its tube diameter, not the diameter across its outside.
    return {
        **props,
        "ref": ref,
        "direction": props["normal"] or props["axis"],
        "center_mm": props["axis_point_mm"] or props["centroid_mm"],
        "diameter_mm": 2 * face.radius_mm if face.radius_mm is not None else None,
        "radius_method": ("fit" if face.fit_rms_mm is not None else method) if face.radius_mm is not None else None,
        "method": method,
        "accuracy": accuracy,
    }


def _mesh_witness(a: np.ndarray, b: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
    """Closest points on two world-space triangle arrays without a quadratic candidate list."""
    from scipy.spatial import cKDTree

    va, vb = a.reshape(-1, 3), b.reshape(-1, 3)
    if not len(va) or not len(vb):
        raise CadError("E_REF_NOT_FOUND", "No geometry on the selected face.", "Choose a different face.")
    # A vertex touching the other face or realizing the box separation already
    # proves the result. This includes adjacent and opposing plate faces.
    ds, near = cKDTree(vb).query(va)
    idx = int(ds.argmin())
    best = float(ds[idx]), va[idx], vb[near[idx]]
    if best[0] == 0:
        return best
    lower = np.maximum(va.min(0) - vb.max(0), vb.min(0) - va.max(0)).clip(min=0)
    if np.linalg.norm(lower) >= best[0]:
        return best

    def hierarchy(triangles: np.ndarray):
        # A spatial permutation makes adjacent leaves likely to share small boxes.
        order = cKDTree(triangles.mean(axis=1)).indices
        low, high = triangles.min(axis=1)[order], triangles.max(axis=1)[order]
        layers = [(low, high)]
        while len(low) > 1:
            starts = np.arange(0, len(low), 2)
            low, high = np.minimum.reduceat(low, starts), np.maximum.reduceat(high, starts)
            layers.append((low, high))
        return order, layers

    order_a, boxes_a = hierarchy(a)
    order_b, boxes_b = hierarchy(b)

    def descend(i: int, j: int, u: np.ndarray, v: np.ndarray) -> None:
        nonlocal best
        a0, a1 = boxes_a[i]
        b0, b1 = boxes_b[j]
        delta = np.maximum(a0[u] - b1[v], b0[v] - a1[u]).clip(min=0)
        keep = np.einsum("ij,ij->i", delta, delta) < best[0] ** 2
        if not keep.any():
            return
        u, v = u[keep], v[keep]
        if i == 0 and j == 0:
            distances, x, y = distance.tri_tri(a[order_a[u]], b[order_b[v]])
            k = int(distances.argmin())
            if distances[k] < best[0]:
                best = float(distances[k]), x[k].copy(), y[k].copy()
            return
        if i:
            i -= 1
            u = (u[:, None] * 2 + [0, 1]).ravel()
            valid = u < len(boxes_a[i][0])
            u, v = u[valid], np.repeat(v, 2)[valid]
        if j:
            j -= 1
            v = (v[:, None] * 2 + [0, 1]).ravel()
            valid = v < len(boxes_b[j][0])
            u, v = np.repeat(u, 2)[valid], v[valid]
        # Limit the temporary triangle-pair arrays even on nearly parallel surfaces.
        for start in range(0, len(u), 8192):
            if best[0] == 0:
                return
            descend(i, j, u[start : start + 8192], v[start : start + 8192])

    descend(len(boxes_a) - 1, len(boxes_b) - 1, np.array([0]), np.array([0]))
    return best


def _gap(a: distance.Item, b: distance.Item) -> distance.Distance:
    if a.model.kind != "mesh" or b.model.kind != "mesh":
        return distance.min_distance([a], [b], distance.Tess())
    ia, ib = a.model.label_groups()[a.ids[0]], b.model.label_groups()[b.ids[0]]
    if len(ia) * len(ib) < 65536:
        return distance.min_distance([a], [b], distance.Tess())
    va, ta, _ = a.model.arrays()
    if a.model is b.model and a.ids == b.ids and np.array_equal(a.frame, b.frame):
        # A surface has zero distance to itself, even when its centroid is in a hole.
        d = 0.0
        x = y = a.place(va[ta[ia[0], 0]])
    else:
        vb, tb, _ = b.model.arrays()
        d, x, y = _mesh_witness(a.place(va[ta[ia]]), b.place(vb[tb[ib]]))
    methods = [massprops.accuracy_of(item.model) for item in (a, b)]
    method = "tess" if any(name == "tess" for name, _ in methods) else "exact_mesh"
    tol = max(acc.get("abs_mm", 1e-9) for _, acc in methods)
    return distance.Distance(d, x, y, a.ref(0), b.ref(0), method, tol)


def _measure(model: Model, refs: Any, pose: dict) -> dict:
    if not isinstance(refs, list) or not 1 <= len(refs) <= 2:
        raise ValueError("Supply one or two local face references.")
    faces = [_face(model, ref, pose) for ref in refs]
    items = [_properties(face, ref) for face, ref in zip(faces, refs, strict=True)]
    result = {
        "items": items,
        "method": items[0]["method"],
        "accuracy": items[0]["accuracy"],
        "distance_mm": None,
        "point_a_mm": None,
        "point_b_mm": None,
        "angle_deg": None,
        "supplement_deg": None,
    }
    if len(faces) == 1:
        return result
    a, b = faces
    gap = _gap(a, b)
    result.update(
        method=gap.method,
        accuracy={"abs_mm": gap.abs_mm},
        distance_mm=gap.distance_mm,
        point_a_mm=gap.point_a.tolist(),
        point_b_mm=gap.point_b.tolist(),
    )
    try:
        da, db = distance.direction_of(a), distance.direction_of(b)
        angle = distance.angle_between(da, db)
    except CadError as exc:
        # A curved surface need not have a unique normal. Its gap is still meaningful.
        if exc.code != "E_PARAM_TYPE":
            raise
        return result
    result.update(angle_deg=angle, supplement_deg=180 - angle)
    uncertainty = sum(math.atan2(2 * (d.rms_mm or 0), max(d.span_mm or 0, 1e-9)) for d in (da, db))
    result["accuracy"]["abs_deg"] = max(1e-9, math.degrees(uncertainty))
    return result


def _section_metrics(section: Section2D) -> tuple[float, float, np.ndarray, int, int]:
    if not section.faces:
        props = sections.section_props(section)
        return props.area_mm2, props.perimeter_mm, props.centroid_mm, props.regions, props.holes

    # Integrate the exact faces already returned by planar_section. Repeating the
    # cut or measuring the sampled display loops introduces latency or chord error.
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepGProp import BRepGProp
    from OCP.GCPnts import GCPnts_AbscissaPoint
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    total = GProp_GProps()
    length = 0.0
    for face in section.faces:
        surface = GProp_GProps()
        BRepGProp.SurfaceProperties_s(face, surface, 1e-12)
        total.Add(surface)
        # LinearProperties uses fixed quadrature, which underestimates elongated ellipses.
        edges = TopExp_Explorer(face, TopAbs_EDGE)
        while edges.More():
            curve = BRepAdaptor_Curve(TopoDS.Edge(edges.Current()))
            length += GCPnts_AbscissaPoint.Length_s(curve, curve.FirstParameter(), curve.LastParameter(), 1e-10)
            edges.Next()
    regions = len(section.faces)
    return total.Mass(), length, np.asarray(total.CentreOfMass().Coord()), regions, len(section.loops) - regions


def _section(model: Model, axis: Any, level: Any, pose: dict) -> dict:
    if axis not in ("x", "y", "z") or type(level) not in (int, float) or not math.isfinite(level):
        raise ValueError("Choose axis x, y or z and a finite level_mm.")
    i = "xyz".index(axis)
    _, x, normal = plane_frame(None, f"plane:{axis}={level}")
    x, normal = np.asarray(x), np.asarray(normal)
    y = np.cross(normal, x)
    frames = model.pose(pose) if model.kind == "asm" else {"": np.eye(4)}
    parts = []
    loops = []
    moment = np.zeros(3)
    methods = set()
    accuracy: dict[str, float] = {}
    for name, frame in sorted(frames.items()):
        solid = model.part_model(name) if name else model
        distance.require_solid(solid, "section")
        method, bounds = massprops.accuracy_of(solid)
        methods.add(method)
        for key, value in bounds.items():
            accuracy[key] = max(accuracy.get(key, 0), value)
        # Move the cutting plane into the original part's frame. Keep the 2D
        # origin near the solid to avoid cancellation for distant assemblies.
        rot, t = frame[:3, :3], frame[:3, 3]
        lo, hi = np.asarray(solid.bbox(), dtype=float)
        origin = rot @ ((lo + hi) / 2) + t
        if abs(level - origin[i]) > np.abs(rot[i]) @ (hi - lo) / 2 + 1e-7:
            continue
        origin[i] = level
        plane = Selection(
            solid,
            "plane",
            (),
            (),
            geometry={
                "origin_mm": rot.T @ (origin - t),
                "normal": rot.T @ normal,
                "x_dir": rot.T @ x,
            },
        )
        cut = planar_section(solid, plane)
        if not cut.loops:
            continue
        area, perimeter, centroid, regions, holes = _section_metrics(cut)
        if area <= 0:
            continue
        center = rot @ centroid + t
        moment += area * center
        parts.append(
            {
                "name": name,
                "area_mm2": area,
                "perimeter_mm": perimeter,
                "centroid_mm": center.tolist(),
                "regions": regions,
                "holes": holes,
                "method": method,
                "start": len(loops),
                "count": len(cut.loops),
            }
        )
        for points in cut.loops:
            loops.append((origin + points[:, :1] * x + points[:, 1:] * y).tolist())

    area = math.fsum(p["area_mm2"] for p in parts)
    return {
        "axis": axis,
        "level_mm": level,
        "method": next(iter(methods)) if len(methods) == 1 else "mixed",
        "accuracy": accuracy,
        "aggregation": "part_sum" if model.kind == "asm" else "solid",
        "area_mm2": area,
        "perimeter_mm": math.fsum(p["perimeter_mm"] for p in parts),
        "centroid_mm": (moment / area).tolist() if area else None,
        "regions": sum(p["regions"] for p in parts),
        "holes": sum(p["holes"] for p in parts),
        "parts": parts,
        "loops_mm": loops,
    }


def inspect_model(model: Model, job: str, args: dict, scratch: Path) -> dict:
    """Inspect one loaded model without making a workspace, temporary files or versions.

    Section contours are closed implicitly. Assembly metrics sum independent parts,
    so overlapping material counts once per contributing part.
    """
    if not isinstance(args, dict):
        raise TypeError("Expected inspection parameters.")
    pose = args.get("pose", {})
    if not isinstance(pose, dict) or (pose and model.kind != "asm"):
        raise ValueError("Only assemblies accept a nonempty pose.")
    if job == "measure":
        return to_jsonable(_measure(model, args.get("refs"), pose))
    if job == "section":
        return to_jsonable(_section(model, args.get("axis"), args.get("level_mm"), pose))
    raise ValueError("Choose measure or section.")
