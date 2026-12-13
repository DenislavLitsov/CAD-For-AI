"""Sketch kernel (section 4.10.5): 2D entities and constraints on a plane, with solved coordinates and profiles.

Entities: {"id": "e0", "type": "line", "p0": [x, y], "p1": [x, y]}; arc: c, r, a0_deg, a1_deg (counter-clockwise
from a0 to a1); circle: c, r; point: p; polyline: pts, closed; spline: pts (fit). Ids "e<k>" are ENTITY_IDs (4.9);
an entity with "construction": true is not part of any profile. Constraints:
{"id": "c3", "type": "distance", "refs": ["e0.p0", "e1"], "value_mm": 20}.

Profiles: circles and closed polylines are loops by themselves; lines, arcs and open polylines chain end to end
(within 1e-6 mm) into loops; loops nest by even-odd containment (a loop inside an odd number of others is a hole);
outer loops are counter-clockwise, holes clockwise; arcs are discretised with sagitta <= tol_mm (0.01 by default).
Profile2D.edge_ids names the sketch entity of every segment, the outer loop first, then each hole.
"""

from __future__ import annotations

import itertools
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

import manifold3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.types import Vec3
from cad_for_ai.kernel.model import Model, atomic_write_bytes, canonical_json, register_model_kind, to_jsonable

__all__ = ["Profile2D", "SketchModel", "arc_table", "entity_loops", "loop_area", "nest_loops"]

DEFAULT_TOL_MM = 0.01
_JOIN_MM = 1e-6


@dataclass(frozen=True)
class Profile2D:
    """A closed profile: outer loop (CCW), hole loops (CW), the sketch edge id of each segment, and its area.

    The loops are polylines (arcs and circles at the sagitta tolerance of profiles()); area_mm2 is exact for lines,
    arcs and circles: each chord of an arc adds its circular segment r^2/2 (theta - sin theta)."""

    outer: np.ndarray
    holes: tuple[np.ndarray, ...]
    edge_ids: tuple[str, ...]
    area_mm2: float


# --- loops from entities (shared with kernel.flat) -------------------------------------------------------------------


def _arc_points(c: Sequence[float], r: float, a0: float, a1: float, tol_mm: float) -> np.ndarray:
    sweep = (a1 - a0) % 360.0
    if sweep == 0.0:
        sweep = 360.0
    step = 2.0 * math.degrees(math.acos(max(-1.0, 1.0 - tol_mm / r))) if r > tol_mm else 45.0
    n = max(2, math.ceil(sweep / max(step, 1e-6)))
    ang = np.radians(a0 + np.linspace(0.0, sweep, n + 1))
    return np.column_stack([c[0] + r * np.cos(ang), c[1] + r * np.sin(ang)])


def _segment_points(ent: Mapping[str, Any], tol_mm: float) -> tuple[np.ndarray, bool] | None:
    """(points along the entity, closed by itself) of a profile entity; None for points, text and dimensions."""
    t = ent.get("type")
    if t == "line":
        return np.array([ent["p0"], ent["p1"]], dtype=float), False
    if t == "arc":
        return _arc_points(ent["c"], float(ent["r"]), float(ent["a0_deg"]), float(ent["a1_deg"]), tol_mm), False
    if t == "circle":
        pts = _arc_points(ent["c"], float(ent["r"]), 0.0, 360.0, tol_mm)
        return pts[:-1], True
    if t in ("polyline", "spline"):
        pts = np.asarray(ent.get("pts", []), dtype=float).reshape(-1, 2)
        if len(pts) < 2:
            return None
        closed = bool(ent.get("closed", False))
        if closed and np.allclose(pts[0], pts[-1]):
            pts = pts[:-1]
        return pts, closed
    return None


def entity_loops(
    entities: Sequence[Mapping[str, Any]], tol_mm: float = DEFAULT_TOL_MM
) -> tuple[list[tuple[np.ndarray, list[str]]], list[str]]:
    """(closed loops as (points (n, 2) without the repeated first point, entity id of each segment), ids of open
    chains that did not close)."""
    loops: list[tuple[np.ndarray, list[str]]] = []
    pieces: list[tuple[np.ndarray, str]] = []
    for ent in entities:
        if ent.get("construction"):
            continue
        got = _segment_points(ent, tol_mm)
        if got is None:
            continue
        pts, closed = got
        eid = str(ent.get("id", ""))
        if closed:
            loops.append((pts, [eid] * len(pts)))
        else:
            pieces.append((pts, eid))
    open_ids: list[str] = []
    used = [False] * len(pieces)
    for start in range(len(pieces)):
        if used[start]:
            continue
        used[start] = True
        chain = [pieces[start][0]]
        ids = [pieces[start][1]] * (len(pieces[start][0]) - 1)
        head, tail = chain[0][0], chain[0][-1]
        grown = True
        while grown and np.linalg.norm(head - tail) > _JOIN_MM:
            grown = False
            for j in range(len(pieces)):
                if used[j]:
                    continue
                pts, eid = pieces[j]
                if np.linalg.norm(pts[0] - tail) <= _JOIN_MM:
                    nxt = pts
                elif np.linalg.norm(pts[-1] - tail) <= _JOIN_MM:
                    nxt = pts[::-1]
                else:
                    continue
                used[j] = grown = True
                chain.append(nxt[1:])
                ids += [eid] * (len(nxt) - 1)
                tail = nxt[-1]
                break
        if np.linalg.norm(head - tail) <= _JOIN_MM and sum(len(c) for c in chain) > 3:
            pts = np.vstack(chain)[:-1]
            loops.append((pts, ids))
        else:
            open_ids.extend(sorted(set(ids)))
    return loops, open_ids


def _signed_area(p: np.ndarray) -> float:
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y))


def arc_table(entities: Sequence[Mapping[str, Any]]) -> dict[str, tuple[float, float, float]]:
    """Entity id -> (cx, cy, r) of the arcs and circles of a sketch (nest_loops makes their chords exact)."""
    out: dict[str, tuple[float, float, float]] = {}
    for ent in entities:
        if ent.get("type") in ("arc", "circle") and not ent.get("construction"):
            c = ent["c"]
            out[str(ent.get("id", ""))] = (float(c[0]), float(c[1]), float(ent["r"]))
    return out


def loop_area(p: np.ndarray, ids: Sequence[str], arcs: Mapping[str, tuple[float, float, float]] | None) -> float:
    """The signed area of a loop whose segments on arcs and circles follow the true curve: the polyline's area plus,
    for each chord of an arc, the circular segment r^2/2 (theta - sin theta), theta signed by the traversal about
    the arc's centre (Green's theorem); segment k joins point k and k + 1 (cyclic)."""
    area = _signed_area(p)
    if not arcs:
        return area
    nxt = np.roll(p, -1, axis=0)
    for k, eid in enumerate(ids):
        arc = arcs.get(eid)
        if arc is None:
            continue
        cx, cy, r = arc
        v0x, v0y = p[k, 0] - cx, p[k, 1] - cy
        v1x, v1y = nxt[k, 0] - cx, nxt[k, 1] - cy
        theta = math.atan2(v0x * v1y - v0y * v1x, v0x * v1x + v0y * v1y)
        area += 0.5 * r * r * (theta - math.sin(theta))
    return area


def _inside(point: np.ndarray, poly: np.ndarray) -> bool:
    x, y = float(point[0]), float(point[1])
    xs, ys = poly[:, 0], poly[:, 1]
    xj, yj = np.roll(xs, 1), np.roll(ys, 1)
    cond = (ys > y) != (yj > y)
    with np.errstate(divide="ignore", invalid="ignore"):
        xint = (xj - xs) * (y - ys) / (yj - ys) + xs
    return bool(np.count_nonzero(cond & (x < xint)) % 2)


def _probe(p: np.ndarray) -> np.ndarray:
    """A point safely inside a loop: the midpoint of its first edge nudged to the inner side."""
    a, b = p[0], p[1]
    mid = (a + b) / 2
    d = b - a
    normal = np.array([-d[1], d[0]]) / (np.linalg.norm(d) or 1.0)
    nudge = normal * 1e-7 * (1.0 + float(np.abs(p).max()))
    return mid + nudge if _inside(mid + nudge, p) else mid - nudge


def _nest_indices(loops: Sequence[tuple[np.ndarray, list[str]]]) -> list[tuple[int, list[int]]]:
    """(outer loop index, hole loop indices) by even-odd containment depth."""
    n = len(loops)
    areas = [abs(_signed_area(p)) for p, _ in loops]
    probes = [_probe(p) for p, _ in loops]
    parent: list[int | None] = []
    depth = [0] * n
    for i in range(n):
        containers = [j for j in range(n) if j != i and areas[j] > areas[i] and _inside(probes[i], loops[j][0])]
        depth[i] = len(containers)
        parent.append(min(containers, key=lambda j: areas[j]) if containers else None)
    out = []
    for i in range(n):
        if depth[i] % 2:
            continue
        out.append((i, [j for j in range(n) if parent[j] == i and depth[j] == depth[i] + 1]))
    return out


def nest_loops(
    loops: Sequence[tuple[np.ndarray, list[str]]], arcs: Mapping[str, tuple[float, float, float]] | None = None
) -> list[Profile2D]:
    """Even-odd nesting: each loop at even depth is an outer loop (CCW) with the loops directly inside it as holes
    (CW). With `arcs` (arc_table of the entities) the areas are exact for arcs and circles, else polyline areas."""
    profiles = []
    for i, hole_ids in _nest_indices(loops):
        outer, outer_ids = loops[i]
        if _signed_area(outer) < 0:
            outer, outer_ids = outer[::-1], _reversed_ids(outer_ids)
        holes: list[np.ndarray] = []
        ids = list(outer_ids)
        area = abs(loop_area(outer, outer_ids, arcs))
        for j in hole_ids:
            h, hid = loops[j]
            if _signed_area(h) > 0:
                h, hid = h[::-1], _reversed_ids(hid)
            holes.append(h)
            ids += hid
            area -= abs(loop_area(h, hid, arcs))
        profiles.append(Profile2D(outer=outer, holes=tuple(holes), edge_ids=tuple(ids), area_mm2=area))
    return profiles


def _reversed_ids(ids: list[str]) -> list[str]:
    # segment k joins point k and k + 1 (cyclic); reversing the points reverses the segment order
    return ids[::-1][1:] + ids[::-1][:1] if ids else ids


# --- the model -------------------------------------------------------------------------------------------------------


def _frozen_list(items: Any) -> list[Mapping[str, Any]]:
    return [MappingProxyType(dict(x)) for x in (items or ())]


@dataclass(frozen=True, eq=False, kw_only=True)
class SketchModel(Model):
    """A constrained 2D sketch on a plane."""

    kind = "sketch"
    plane: tuple[Vec3, Vec3, Vec3] = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))  # origin_mm, x_dir, normal
    entities: list[Mapping[str, Any]]
    constraints: list[Mapping[str, Any]] = ()  # type: ignore[assignment]
    dims: Mapping[str, float] = MappingProxyType({})  # named driving dimensions
    solve: Mapping[str, Any] = MappingProxyType({})  # {"status", "dof", "residual_mm", "free", "redundant"}

    def __post_init__(self) -> None:
        super().__post_init__()
        o, x, n = (np.asarray(v, dtype=float) for v in self.plane)
        if o.shape != (3,) or x.shape != (3,) or n.shape != (3,):
            raise CadError("E_MODEL_INVALID", "the sketch plane is (origin, x_dir, normal) 3-vectors", "fix plane")
        nn = np.linalg.norm(n)
        xx = x - np.dot(x, n) / (nn * nn) * n if nn > 0 else x
        if nn == 0 or np.linalg.norm(xx) == 0:
            raise CadError("E_MODEL_INVALID", "the sketch plane's normal and x_dir are degenerate", "fix plane")
        n, xx = n / nn, xx / np.linalg.norm(xx)
        object.__setattr__(self, "plane", (_t3(o), _t3(xx), _t3(n)))
        object.__setattr__(self, "entities", _frozen_list(self.entities))
        object.__setattr__(self, "constraints", _frozen_list(self.constraints))
        object.__setattr__(self, "dims", MappingProxyType({str(k): float(v) for k, v in dict(self.dims).items()}))
        object.__setattr__(self, "solve", MappingProxyType(dict(self.solve)))
        ids = [str(e.get("id", "")) for e in self.entities]
        bad = [i for i in ids if not (i.startswith("e") and i[1:].isdigit())]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if bad or dup:
            raise CadError(
                "E_MODEL_INVALID",
                f"sketch entity ids must be unique e<k>: bad {bad[:3]}, duplicated {dup[:3]}",
                "number entities e0, e1, ...",
            )
        object.__setattr__(self, "_c", {})

    # --- geometry ------------------------------------------------------------------------------------------------

    def entity(self, eid: str) -> Mapping[str, Any]:
        """The entity with id `eid` (E_REF_NOT_FOUND otherwise)."""
        for e in self.entities:
            if e.get("id") == eid:
                return e
        raise CadError("E_REF_NOT_FOUND", f"no sketch entity {eid!r}", "list entities with sketch.info")

    def to_model(self, p2: Sequence[float] | np.ndarray) -> np.ndarray:
        """Sketch (u, v) -> model-space points (works on (2,) and (n, 2))."""
        o, x, n = (np.asarray(v, dtype=float) for v in self.plane)
        y = np.cross(n, x)
        p = np.asarray(p2, dtype=float)
        return o + p[..., :1] * x + p[..., 1:2] * y if p.ndim > 1 else o + p[0] * x + p[1] * y

    def profiles(self, tol_mm: float = DEFAULT_TOL_MM) -> list[Profile2D]:
        """Closed loops with holes resolved and orientation normalised (outer CCW, holes CW)."""
        key = ("profiles", float(tol_mm))
        got = self._c.get(key)
        if got is None:
            loops, _open = entity_loops(self.entities, tol_mm)
            got = nest_loops(loops, arc_table(self.entities))
            self._c[key] = got
        return list(got)

    def to_cross_section(self, tol_mm: float) -> manifold3d.CrossSection:
        """A CrossSection built with even_odd (any orientation), arcs at tol_mm; empty -> E_GEOM_EMPTY."""
        from cad_for_ai.kernel import guards

        loops, open_ids = entity_loops(self.entities, tol_mm)
        if not loops:
            hint = f" (open chains: {', '.join(open_ids[:5])})" if open_ids else ""
            raise CadError("E_GEOM_EMPTY", f"the sketch has no closed profile{hint}", "close the outline")
        return guards.section([p for p, _ids in loops], fill="even_odd")

    def to_faces(self) -> list[Any]:
        """build123d Faces with true arcs [brep], one per outer loop with its holes, on the sketch plane."""
        from build123d import Face, Plane, Vector, Wire

        loops, open_ids = entity_loops(self.entities, DEFAULT_TOL_MM)
        if not loops:
            hint = f" (open chains: {', '.join(open_ids[:5])})" if open_ids else ""
            raise CadError("E_GEOM_EMPTY", f"the sketch has no closed profile{hint}", "close the outline")
        exact = {str(e.get("id")): e for e in self.entities}
        o, x, n = self.plane
        place = Plane(origin=Vector(*o), x_dir=Vector(*x), z_dir=Vector(*n)).location

        def wire(k: int) -> Any:
            order: list[str] = []
            for i in loops[k][1]:
                if not order or order[-1] != i:
                    order.append(i)
            if len(order) > 1 and order[0] == order[-1]:
                order.pop()
            edges = [edge for i in order for edge in _b3d_edges(exact[i])]
            return Wire(edges)

        faces = []
        for outer, holes in _nest_indices(loops):
            inner = [wire(h) for h in holes]
            face = Face(wire(outer), inner) if inner else Face(wire(outer))
            faces.append(place * face)
        return faces

    def edge_of(self, pts2d: np.ndarray) -> np.ndarray:
        """The nearest sketch edge id per point (side labels of extrusions); "" without profile entities."""
        pts = np.atleast_2d(np.asarray(pts2d, dtype=float))
        ents = [e for e in self.entities if not e.get("construction") and e.get("type") not in ("point", "text", "dim")]
        out = np.full(len(pts), "", dtype=object)
        if not ents:
            return out
        dists = np.stack([_entity_distance(e, pts) for e in ents], axis=1)
        best = np.argmin(dists, axis=1)
        ids = np.array([str(e.get("id")) for e in ents], dtype=object)
        return ids[best]

    # --- storage -------------------------------------------------------------------------------------------------

    def _record(self) -> dict[str, Any]:
        return {
            "plane": [list(v) for v in self.plane],
            "entities": to_jsonable(self.entities),
            "constraints": to_jsonable(self.constraints),
            "dims": to_jsonable(self.dims),
            "solve": to_jsonable(self.solve),
        }

    def version_hash(self) -> str:
        """sha256 over the canonical JSON + names + tags + intents + meta."""
        h = self._c.get("hash")
        if h is None:
            h = self.hash_with(canonical_json(self._record()))
            self._c["hash"] = h
        return h

    def bbox(self) -> tuple[Vec3, Vec3]:
        """(min corner, max corner) in mm, in model space (arcs at 0.01 mm)."""
        pts = []
        for e in self.entities:
            got = _segment_points(e, DEFAULT_TOL_MM)
            if got is not None:
                pts.append(got[0])
            elif e.get("type") == "point":
                pts.append(np.asarray([e["p"]], dtype=float))
        if not pts:
            o = self.plane[0]
            return o, o
        p3 = self.to_model(np.vstack(pts))
        lo, hi = p3.min(axis=0), p3.max(axis=0)
        return _t3(lo), _t3(hi)

    def save(self, stem: Path) -> list[Path]:
        """<stem>.json + <stem>.meta.json, atomic."""
        stem = Path(stem)
        data = json.dumps(self._record(), sort_keys=True, indent=1, ensure_ascii=True).encode("ascii")
        path = atomic_write_bytes(stem.with_name(stem.name + ".json"), data)
        return [path, self.write_meta(stem)]

    @classmethod
    def load(cls, stem: Path) -> SketchModel:
        """Read a sketch written by save()."""
        stem = Path(stem)
        record = cls.read_meta(stem)
        data = _read_json(stem.with_name(stem.name + ".json"))
        plane = tuple(tuple(float(c) for c in v) for v in data["plane"])
        return cls(
            plane=plane,  # type: ignore[arg-type]
            entities=data.get("entities", []),
            constraints=data.get("constraints", []),
            dims=data.get("dims", {}),
            solve=data.get("solve", {}),
            **cls.base_fields(record),
        )


def _t3(v: Any) -> Vec3:
    a, b, c = (float(x) + 0.0 for x in np.asarray(v, dtype=float))
    return (a, b, c)


def _read_json(path: Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise CadError("E_MODEL_LOAD", f"missing model file {Path(path).name}", "save the model again") from exc
    except json.JSONDecodeError as exc:
        raise CadError("E_MODEL_LOAD", f"unreadable model file {Path(path).name}: {exc}", "save it again") from exc


def _entity_distance(ent: Mapping[str, Any], pts: np.ndarray) -> np.ndarray:
    """Distance from each 2D point to an entity (lines and polylines as segments, arcs and circles exact)."""
    t = ent.get("type")
    if t in ("circle", "arc"):
        c = np.asarray(ent["c"], dtype=float)
        r = float(ent["r"])
        d = pts - c
        rad = np.linalg.norm(d, axis=1)
        if t == "circle":
            return np.abs(rad - r)
        a0 = float(ent["a0_deg"])
        sweep = (float(ent["a1_deg"]) - a0) % 360.0 or 360.0
        ang = (np.degrees(np.arctan2(d[:, 1], d[:, 0])) - a0) % 360.0
        on = ang <= sweep
        e0 = c + r * np.array([math.cos(math.radians(a0)), math.sin(math.radians(a0))])
        e1 = c + r * np.array([math.cos(math.radians(a0 + sweep)), math.sin(math.radians(a0 + sweep))])
        ends = np.minimum(np.linalg.norm(pts - e0, axis=1), np.linalg.norm(pts - e1, axis=1))
        return np.where(on, np.abs(rad - r), ends)
    got = _segment_points(ent, DEFAULT_TOL_MM)
    if got is None:
        return np.full(len(pts), math.inf)
    poly, closed = got
    if closed:
        poly = np.vstack([poly, poly[:1]])
    a, b = poly[:-1], poly[1:]
    best = np.full(len(pts), math.inf)
    for p0, p1 in zip(a, b):
        d = p1 - p0
        dd = float(d @ d)
        t_ = np.clip(((pts - p0) @ d) / dd, 0.0, 1.0) if dd > 0 else np.zeros(len(pts))
        best = np.minimum(best, np.linalg.norm(pts - (p0 + np.outer(t_, d)), axis=1))
    return best


def _b3d_edges(ent: Mapping[str, Any]) -> list[Any]:
    """build123d edges of one entity in the sketch's local XY plane, with true arcs and circles."""
    from build123d import Edge, Location, Vector

    t = ent.get("type")
    if t == "line":
        return [Edge.make_line(Vector(*ent["p0"], 0), Vector(*ent["p1"], 0))]
    if t == "arc":
        c, r = ent["c"], float(ent["r"])
        a0 = float(ent["a0_deg"])
        sweep = (float(ent["a1_deg"]) - a0) % 360.0 or 360.0

        def at(a: float) -> Any:
            return Vector(c[0] + r * math.cos(math.radians(a)), c[1] + r * math.sin(math.radians(a)), 0)

        return [Edge.make_three_point_arc(at(a0), at(a0 + sweep / 2), at(a0 + sweep))]
    if t == "circle":
        c = ent["c"]
        return [Edge.make_circle(float(ent["r"])).moved(Location((float(c[0]), float(c[1]), 0.0)))]
    pts = [Vector(float(p[0]), float(p[1]), 0) for p in ent.get("pts", [])]
    closed = bool(ent.get("closed", False))
    if t == "spline":
        if closed and len(pts) > 2 and (pts[0] - pts[-1]).length < 1e-12:
            pts = pts[:-1]
        return [Edge.make_spline(pts, periodic=closed)]
    seq = pts + ([pts[0]] if closed and (pts[0] - pts[-1]).length > 1e-12 else [])
    return [Edge.make_line(a, b) for a, b in itertools.pairwise(seq)]


register_model_kind("sketch", SketchModel, ext="json")
