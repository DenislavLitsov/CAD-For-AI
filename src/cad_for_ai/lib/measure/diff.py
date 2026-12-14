"""Model comparison: faces matched by name, then by fingerprint (face type, area, centroid, direction and radius, as
the kernel's names re-match faces after an edit), and classified as added, removed, moved (the underlying surface
moved: plane offset, axis line, centre), changed (same surface, other trim or size) or unchanged."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np


@dataclass
class FaceRec:
    """One face (B-rep face id or mesh label) with the properties the comparison reads."""

    id: int
    name: str | None
    props: Any  # FaceProps
    ref: str = ""  # the name, or a raw ref face:<id>@<hash8> for unnamed faces


@dataclass
class Diff:
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    moved: list[list[Any]] = field(default_factory=list)  # [ref, d_mm]
    changed: list[list[Any]] = field(default_factory=list)  # [ref, d_area_mm2]
    unchanged: int = 0
    rematched: int = 0  # pairs matched by fingerprint rather than by name


def face_records(model: Any) -> list[FaceRec]:
    """Every face of a B-rep (face ids) or mesh (label groups) with its FaceProps."""
    from cad_for_ai.kernel.model import raw_ref

    ids = list(range(len(model.faces()))) if model.kind == "brep" else sorted(int(k) for k in model.label_groups())
    out = []
    for i in ids:
        name = model.names.name(i)
        out.append(FaceRec(i, name, model.face_props(i), name or raw_ref(model, "face", i)))
    return out


def _vec(v: Any) -> np.ndarray | None:
    return None if v is None else np.asarray(v, dtype=np.float64)


def surface_shift(pa: Any, pb: Any) -> float:
    """How far the face's underlying surface moved: planes by their offset along the normal, cylinders and cones by
    the distance between their axis lines, spheres and tori by their centres; anything else (and rotated
    surfaces) by the area-weighted centroid."""
    ca, cb = np.asarray(pa.centroid_mm, dtype=np.float64), np.asarray(pb.centroid_mm, dtype=np.float64)
    centroid = float(np.linalg.norm(cb - ca))
    if pa.type != pb.type:
        return centroid
    if pa.type == "plane":
        na, nb = _vec(pa.normal), _vec(pb.normal)
        if na is None or nb is None or float(na @ nb) < 1.0 - 1e-9:
            return centroid
        return abs(float(na @ (cb - ca)))
    if pa.type in ("cyl", "cone"):
        da, db = _vec(pa.axis), _vec(pb.axis)
        qa, qb = _vec(pa.axis_point_mm), _vec(pb.axis_point_mm)
        if da is None or db is None or qa is None or qb is None or abs(float(da @ db)) < 1.0 - 1e-9:
            return centroid
        w = qb - qa
        return float(np.linalg.norm(w - (w @ da) * da))
    if pa.type in ("sphere", "torus"):
        qa, qb = _vec(pa.axis_point_mm), _vec(pb.axis_point_mm)
        if qa is not None and qb is not None:
            return float(np.linalg.norm(qb - qa))
    return centroid


def diff(a: list[FaceRec], b: list[FaceRec], *, size_mm: float, tol_mm: float) -> Diff:
    """Match b's faces to a's (equal names first, then fingerprints with confidence >= 0.9 among the rest) and
    classify each pair; unmatched faces of a are removed, of b added."""
    from cad_for_ai.kernel.names import rematch

    out = Diff()
    by_name_b = {r.name: r for r in b if r.name}
    pairs: list[tuple[FaceRec, FaceRec]] = []
    left_a: list[FaceRec] = []
    used_b: set[int] = set()
    for ra in a:
        rb = by_name_b.get(ra.name) if ra.name else None
        if rb is not None and rb.id not in used_b:
            pairs.append((ra, rb))
            used_b.add(rb.id)
        else:
            left_a.append(ra)
    left_b = [r for r in b if r.id not in used_b]
    if left_a and left_b:
        keys = {f"#{ra.id}": ra for ra in left_a}
        got = rematch(
            [(k, ra.props.fingerprint()) for k, ra in keys.items()],
            [(rb.id, rb.props.fingerprint()) for rb in left_b],
            size_mm=size_mm,
        )
        b_by_id = {rb.id: rb for rb in left_b}
        for k, (ids, _conf) in sorted(got.items()):
            if ids and ids[0] in b_by_id and ids[0] not in used_b:
                pairs.append((keys[k], b_by_id[ids[0]]))
                used_b.add(ids[0])
                left_a.remove(keys[k])
                out.rematched += 1
    out.removed = sorted(_ref(r) for r in left_a)
    out.added = sorted(_ref(r) for r in b if r.id not in used_b)
    area_tol = max(tol_mm * math.sqrt(max(size_mm, 1.0)), 1e-9)
    for ra, rb in pairs:
        shift = surface_shift(ra.props, rb.props)
        d_area = float(rb.props.area_mm2) - float(ra.props.area_mm2)
        d_cen = float(np.linalg.norm(np.subtract(rb.props.centroid_mm, ra.props.centroid_mm)))
        d_rad = abs((rb.props.radius_mm or 0.0) - (ra.props.radius_mm or 0.0))
        if shift > tol_mm:
            out.moved.append([_ref(rb), shift])
        elif abs(d_area) > area_tol or d_cen > tol_mm or d_rad > tol_mm:
            out.changed.append([_ref(rb), d_area])
        else:
            out.unchanged += 1
    out.moved.sort(key=lambda r: (-round(r[1], 9), r[0]))
    out.changed.sort(key=lambda r: (-round(abs(r[1]), 9), r[0]))
    return out


def _ref(r: FaceRec) -> str:
    return r.ref or (r.name if r.name else f"face:{r.id}")
