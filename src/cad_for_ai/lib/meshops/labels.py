"""Labelled mesh construction for the mesh package (names of section 2.6 on MeshModel triangles).

Every triangle of a MeshModel carries a label id mapped to a face name "<feature>.<role>[<key>]" by the model's
NameTable. This module builds labelled meshes from arrays: boxes (roles top, bottom, side[+x] ...), discrete
revolutions of (r, z) loops (one label per loop segment, plus start/end caps for partial revolutions), and it holds
the small helpers the ops share: role tables, the nearest profile segment of 2D points (side labels of extrusions),
copy names of patterns (`<feature>.<role>[<key>,<k>]`), relabelling a whole model and counting removed slivers.

Revolutions follow manifold3d's convention: a closed loop in the (r, z) half-plane, counter-clockwise for an outer
boundary and clockwise for a hole, turns about the z axis with the angle increasing counter-clockwise seen from +z;
n segments make a full turn, so a regular n-gon ring of radius r has area n/2 r^2 sin(2 pi/n) and the solid's volume
is n sin(2 pi/n) Int_P r dA (Pappus on the inscribed polygon).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

import manifold3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.names import Name, NameTable

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx

__all__ = [
    "AXIS_EPS",
    "BOX_ROLES",
    "Loop",
    "Profile",
    "box_arrays",
    "check_tris",
    "compose_bodies",
    "copy_name",
    "extrude",
    "extrude_tris",
    "mesh_from_arrays",
    "names_for",
    "nearest_segment",
    "number_pieces",
    "one_label",
    "primitive_parts",
    "profile_of",
    "refine_loop",
    "revolution",
    "revolution_tris",
    "revolve",
    "role_table",
    "sagitta_count",
    "separate_names",
    "slivers_removed",
    "transformed",
    "twist_plan",
]

AXIS_EPS = 1e-9  # |r| below this (relative to the profile size) lies on the revolution axis
BOX_ROLES = ("top", "bottom", "side[+x]", "side[-x]", "side[+y]", "side[-y]")


class Loop:
    """A closed polyline in a plane with one label per segment (segment k joins point k and point k + 1, cyclic)."""

    __slots__ = ("labels", "pts")

    def __init__(self, pts: Any, labels: Sequence[int] | int) -> None:
        p = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
        if len(p) > 1 and np.array_equal(p[0], p[-1]):
            p = p[:-1]
        lab = np.full(len(p), int(labels), dtype=np.int64) if isinstance(labels, (int, np.integer)) else labels
        lab = np.asarray(lab, dtype=np.int64).reshape(-1)
        if len(lab) != len(p):
            raise ValueError(f"{len(lab)} segment labels for {len(p)} loop points")
        self.pts = p
        self.labels = lab

    def signed_area(self) -> float:
        """Shoelace area: positive for counter-clockwise loops."""
        x, y = self.pts[:, 0], self.pts[:, 1]
        return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y))

    def reversed(self) -> Loop:
        """The same loop traversed the other way (segment labels follow their segments)."""
        pts = self.pts[::-1]
        # reversed segment k joins old points m-1-k and m-2-k, i.e. old segment m-2-k (cyclic)
        m = len(self.pts)
        idx = (m - 2 - np.arange(m)) % m
        return Loop(pts, self.labels[idx])


def role_table(feature: str, roles: Sequence[str]) -> tuple[NameTable, dict[str, int]]:
    """A NameTable naming labels 1, 2, ... "<feature>.<role>" in the given order, and role -> label."""
    names = NameTable()
    ids: dict[str, int] = {}
    for role in roles:
        if role in ids:
            continue
        label = len(ids) + 1
        names.add(str(Name.parse(f"{feature}.{role}")), [label])
        ids[role] = label
    return names, ids


def names_for(feature: str, ids: Mapping[str, int]) -> NameTable:
    """A NameTable naming each label "<feature>.<role>" from a role -> label map."""
    return NameTable({int(label): str(Name.parse(f"{feature}.{role}")) for role, label in ids.items() if label})


def mesh_from_arrays(
    verts: np.ndarray,
    tris: np.ndarray,
    labels: np.ndarray,
    names: NameTable,
    *,
    feature: str,
    what: str = "mesh",
) -> MeshModel:
    """A MeshModel from float64 vertices, triangles and labels (coincident vertices welded along open edges).
    Inside-out input (negative volume) is flipped; anything that does not close raises E_GEOM_OP_FAILED."""
    v = np.ascontiguousarray(np.asarray(verts, dtype=np.float64).reshape(-1, 3))
    t = np.ascontiguousarray(np.asarray(tris, dtype=np.int64).reshape(-1, 3))
    lab = np.asarray(labels, dtype=np.uint32).reshape(-1)
    if len(t) == 0:
        raise CadError("E_GEOM_EMPTY", f"{feature}: the {what} has no triangles", "check the sizes and the profile")
    try:
        mm = manifold3d.Mesh64(vert_properties=v, tri_verts=t.astype(np.uint64), face_id=lab.astype(np.uint64))
        mm = mm.merge(1e-9 * max(1.0, float(np.abs(v).max())))
        m = manifold3d.Manifold(mm)
    except manifold3d.ManifoldError as exc:
        raise CadError(
            "E_GEOM_OP_FAILED", f"{feature}: the {what} is not a closed solid ({exc})", "check the profile"
        ) from exc
    if m.status() != manifold3d.Error.NoError or m.is_empty():
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"{feature}: the {what} is not a closed solid ({getattr(m.status(), 'name', m.status())})",
            "check that the profile is a simple closed outline that does not cross itself",
        )
    if m.volume() < 0:
        return mesh_from_arrays(v, t[:, ::-1], lab, names, feature=feature, what=what)
    return MeshModel.from_manifold(m, feature=feature, names=names)


def box_arrays(lo: Sequence[float], hi: Sequence[float], labels: Mapping[str, int]) -> tuple[np.ndarray, ...]:
    """8 vertices, 12 outward triangles and their labels (by the roles of BOX_ROLES) of the box lo..hi."""
    x0, y0, z0 = (float(c) for c in lo)
    x1, y1, z1 = (float(c) for c in hi)
    v = np.array(
        [[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0], [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]]
    )
    quads = [
        ((4, 5, 6, 7), "top"),
        ((0, 3, 2, 1), "bottom"),
        ((1, 2, 6, 5), "side[+x]"),
        ((0, 4, 7, 3), "side[-x]"),
        ((3, 7, 6, 2), "side[+y]"),
        ((0, 1, 5, 4), "side[-y]"),
    ]
    tris, labs = [], []
    for (a, b, c, d), role in quads:
        tris += [(a, b, c), (a, c, d)]
        labs += [labels[role], labels[role]]
    return v, np.array(tris, dtype=np.int64), np.array(labs, dtype=np.int64)


def revolution(
    loops: Sequence[Loop],
    n: int,
    angle_deg: float = 360.0,
    *,
    start_label: int = 0,
    end_label: int = 0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(verts, tris, labels) of the (r, z) loops turned about z by angle_deg in steps of 360/n deg (a partial turn
    uses ceil(n |angle| / 360) steps and closes with the start cap at angle 0 and the end cap at angle_deg).

    Outer loops are counter-clockwise and holes clockwise in (r, z); points with |r| <= AXIS_EPS x size lie on the
    axis (one vertex), segments along the axis make no faces; r < 0 raises E_PARAM_RANGE."""
    n = int(n)
    if n < 3:
        raise CadError("E_PARAM_RANGE", f"segments must be >= 3, not {n}", "pass segments >= 3", param="segments")
    angle = float(angle_deg)
    if not math.isfinite(angle) or angle == 0.0 or abs(angle) > 360.0 + 1e-9:
        raise CadError(
            "E_PARAM_RANGE", f"angle_deg must be in [-360, 360] and not 0, not {angle_deg}", "pass 0 < |angle| <= 360"
        )
    full = abs(abs(angle) - 360.0) <= 1e-9
    size = max(1.0, max(float(np.abs(lp.pts).max()) for lp in loops if len(lp.pts)))
    eps = AXIS_EPS * size
    for lp in loops:
        if (lp.pts[:, 0] < -eps).any():
            raise CadError(
                "E_PARAM_RANGE",
                "the profile crosses the revolution axis (points with r < 0)",
                "keep the whole profile on one side of the axis (u >= 0)",
                param="profile",
            )
    if full:
        thetas = 2.0 * math.pi * np.arange(n) / n
    else:
        steps = max(1, math.ceil(n * abs(angle) / 360.0 - 1e-9))
        thetas = math.radians(abs(angle)) * np.arange(steps + 1) / steps
    rings = len(thetas)
    cos, sin = np.cos(thetas), np.sin(thetas)
    verts: list[np.ndarray] = []
    count = 0
    vid_of: list[list[Any]] = []  # per loop: per point -> ring start (int) or axis vertex id (int) and on-axis flag
    for lp in loops:
        ids = []
        for r, z in lp.pts:
            if abs(r) <= eps:
                verts.append(np.array([[0.0, 0.0, z]]))
                ids.append((count, True))
                count += 1
            else:
                verts.append(np.column_stack([r * cos, r * sin, np.full(rings, z)]))
                ids.append((count, False))
                count += rings
        vid_of.append(ids)

    def vid(entry: tuple[int, bool], j: int) -> int:
        start, on_axis = entry
        if on_axis:
            return start
        return start + (j % rings if full else j)

    tris: list[tuple[int, int, int]] = []
    labels: list[int] = []
    wedges = rings if full else rings - 1
    for lp, ids in zip(loops, vid_of):
        m = len(lp.pts)
        for k in range(m):
            a, b = ids[k], ids[(k + 1) % m]
            if a[1] and b[1]:
                continue  # a segment on the axis sweeps nothing
            lab = int(lp.labels[k])
            for j in range(wedges):
                t1 = (vid(a, j), vid(a, j + 1), vid(b, j))
                t2 = (vid(b, j), vid(a, j + 1), vid(b, j + 1))
                for t in (t1, t2):
                    if len(set(t)) == 3:
                        tris.append(t)
                        labels.append(lab)
    if not full:
        polys = [lp.pts for lp in loops]
        cap = np.asarray(manifold3d.triangulate([np.ascontiguousarray(p) for p in polys]), dtype=np.int64)
        flat_ids = [e for ids in vid_of for e in ids]
        for j, label, flip in ((0, start_label, False), (rings - 1, end_label, True)):
            for t in cap:
                tri = tuple(vid(flat_ids[i], j) for i in t)
                if len(set(tri)) == 3:
                    tris.append(tri[::-1] if flip else tri)
                    labels.append(int(label))
    v = np.vstack(verts) if verts else np.zeros((0, 3))
    t_arr = np.array(tris, dtype=np.int64).reshape(-1, 3)
    lab_arr = np.array(labels, dtype=np.int64)
    if angle < 0:  # turn the other way: mirror y (angles negate) and flip the triangles to stay outward
        v = v * np.array([1.0, -1.0, 1.0])
        t_arr = t_arr[:, ::-1]
    return v, t_arr, lab_arr


def check_tris(estimate: float, limit: int, *, what: str, param: str, fix: str, retry: Any = None) -> None:
    """E_TOO_LARGE (on `param`, with an optional retry patch) when an op would build more than settings.max_tris
    triangles (`limit`), before it builds them."""
    if estimate > limit:
        raise CadError(
            "E_TOO_LARGE",
            f"{what} would make about {int(estimate)} triangles, more than settings.max_tris {int(limit)}",
            fix,
            param=param,
            retry=retry,
        )


def revolution_tris(loops: Sequence[Loop], n: int, angle_deg: float = 360.0) -> int:
    """An upper bound of the triangles revolution() makes: two per loop segment and step, plus the caps."""
    points = sum(len(lp.pts) for lp in loops)
    steps = max(1, math.ceil(int(n) * abs(float(angle_deg)) / 360.0 - 1e-9))
    return 2 * (steps + 1) * points


def extrude_tris(loops: Sequence[Loop], divisions: int, max_len_mm: float | None = None) -> int:
    """An upper bound of the triangles extrude() makes: two per profile segment and section gap (segments split to
    max_len_mm first), plus the two caps."""
    points = 0
    for lp in loops:
        if max_len_mm is None:
            points += len(lp.pts)
        else:
            seg = np.linalg.norm(np.roll(lp.pts, -1, axis=0) - lp.pts, axis=1)
            points += int(np.maximum(1, np.ceil(seg / float(max_len_mm) - 1e-9)).sum())
    return 2 * (int(divisions) + 1) * points + 2 * points


def sagitta_count(r_mm: float, tol_mm: float) -> int:
    """Segments of a full circle of radius r: the smallest multiple of 4, at least 8, whose sagitta
    r (1 - cos(pi / n)) is <= tol_mm (the fixtures' rule)."""
    from cad_for_ai.kernel.fixtures import sagitta_segments

    return int(sagitta_segments(float(r_mm), float(tol_mm)))


def _arc(r: float, zc: float, a0: float, a1: float, k: int) -> list[tuple[float, float]]:
    """k + 1 points (r, z) on the circle of radius r about (0, zc) from polar angle a0 to a1 (radians, from -z)."""
    pts = [(r * math.sin(a0 + (a1 - a0) * j / k), zc - r * math.cos(a0 + (a1 - a0) * j / k)) for j in range(k + 1)]
    return [(0.0 if abs(x) < 1e-12 * r else x, z) for x, z in pts]


def primitive_parts(
    shape: str, dims: Mapping[str, float], n: int, n_minor: int | None = None
) -> tuple[list[Loop] | None, dict[str, int], Any]:
    """(meridian loops or None for a box, role -> label, box size or None) of a primitive resting on z = 0 and
    centred on the z axis (a box from -size/2 to size/2 in x and y).

    Roles (as part.primitive): box top bottom side[+x] side[-x] side[+y] side[-y]; cylinder and cone bottom wall
    top (no top when r2 = 0); capsule bottom (lower half sphere) wall top (upper half sphere); sphere and torus
    surface."""
    if shape == "box":
        size = [float(c) for c in dims["size_mm"]]
        return None, {r: i + 1 for i, r in enumerate(BOX_ROLES)}, size
    if shape == "cylinder":
        r, h = dims["r_mm"], dims["h_mm"]
        ids = {"bottom": 1, "wall": 2, "top": 3}
        return [Loop([(0, 0), (r, 0), (r, h), (0, h)], [1, 2, 3, 0])], ids, None
    if shape == "cone":
        r1, r2, h = dims["r_mm"], dims.get("r2_mm", 0.0) or 0.0, dims["h_mm"]
        if r2 > 0:
            return [Loop([(0, 0), (r1, 0), (r2, h), (0, h)], [1, 2, 3, 0])], {"bottom": 1, "wall": 2, "top": 3}, None
        return [Loop([(0, 0), (r1, 0), (0, h)], [1, 2, 0])], {"bottom": 1, "wall": 2}, None
    if shape == "sphere":
        r = dims["r_mm"]
        bands = max(2, math.ceil(n / 2))
        pts = _arc(r, r, 0.0, math.pi, bands)
        return [Loop(pts, [1] * bands + [0])], {"surface": 1}, None
    if shape == "capsule":
        r, h = dims["r_mm"], dims["h_mm"]
        k = max(1, math.ceil(n / 4))
        low = _arc(r, r, 0.0, math.pi / 2, k)
        high = _arc(r, h - r, math.pi / 2, math.pi, k)
        if h - 2 * r > 1e-12 * h:
            pts = low + high
            labels = [1] * k + [2] + [3] * k + [0]
            return [Loop(pts, labels)], {"bottom": 1, "wall": 2, "top": 3}, None
        pts = low + high[1:]
        return [Loop(pts, [1] * k + [3] * k + [0])], {"bottom": 1, "top": 3}, None
    if shape == "torus":
        big, small = dims["r_mm"], dims["minor_r_mm"]
        k = int(n_minor or n)
        ang = 2.0 * math.pi * np.arange(k) / k
        pts = np.column_stack([big + small * np.cos(ang), small + small * np.sin(ang)])
        return [Loop(pts, 1)], {"surface": 1}, None
    raise CadError("E_PARAM_RANGE", f"unknown shape {shape!r}", "use box, cylinder, sphere, cone, torus or capsule")


def nearest_segment(points: np.ndarray, loops: Sequence[Loop]) -> np.ndarray:
    """The label of the loop segment nearest to each 2D point (distance to the segment, ties to the first)."""
    p = np.asarray(points, dtype=np.float64).reshape(-1, 2)
    a = np.vstack([lp.pts for lp in loops])
    b = np.vstack([np.roll(lp.pts, -1, axis=0) for lp in loops])
    labs = np.concatenate([lp.labels for lp in loops])
    out = np.zeros(len(p), dtype=np.int64)
    d = b - a
    dd = np.einsum("ij,ij->i", d, d)
    dd = np.where(dd > 0, dd, 1.0)
    chunk = max(1, 2_000_000 // max(1, len(a)))
    for s in range(0, len(p), chunk):
        q = p[s : s + chunk]
        rel = q[:, None, :] - a[None, :, :]
        t = np.clip(np.einsum("ijk,jk->ij", rel, d) / dd[None, :], 0.0, 1.0)
        dist = np.linalg.norm(rel - t[:, :, None] * d[None, :, :], axis=2)
        out[s : s + chunk] = labs[np.argmin(dist, axis=1)]
    return out


def copy_name(name: str, feature: str, k: int, *, source: bool = False) -> str:
    """The name of face `name` on pattern copy k: "<feature>.<role>[<key>,<k>]" (2.6: pat.side[+x,2], pat.wall[2]);
    source=True puts the face's own feature first in the key ("<feature>.<role>[<source>,<key>,<k>]", e.g.
    pat.top[plate,1]), which keeps same-role faces of different features apart; a ~n piece number is kept. The
    mapping is injective: the source feature has no comma and the copy index comes last."""
    parsed = Name.parse(name)
    parts = [parsed.feature] if source else []
    if parsed.key is not None:
        parts.append(parsed.key)
    parts.append(str(int(k)))
    return str(Name(feature, parsed.role, ",".join(parts), parsed.split))


def compose_bodies(model: MeshModel, ids: Sequence[int]) -> MeshModel:
    """Bodies `ids` (the kernel's body order) of a model as one model: a raw manifold3d union of disjoint bodies,
    which only gathers them (exact), without the kernel's sliver guard, so a small body that was asked for is never
    dropped; names pruned to the labels left; props, materials, tags, intents and meta kept."""
    bodies = model.body_manifolds()
    joined = manifold3d.Manifold.batch_boolean([bodies[int(i)] for i in ids], manifold3d.OpType.Add)
    out = model.evolve(manifold=joined, provenance=None)
    present = {int(x) for x in np.unique(out.arrays()[2])} - {0}
    return out.evolve(names=model.names.subset(present))


_TEMP_PIECE = 10**9  # temporary ~k piece numbers that keep colliding names apart through a boolean


def separate_names(models: Sequence[MeshModel]) -> tuple[list[MeshModel], dict[str, list[str]]]:
    """Face names held by more than one operand (compared without ~k) get a temporary piece number per operand and
    name, so the kernel's boolean, which merges a name present in two operands into one label, keeps the faces
    apart; returns the renamed operands and base name -> its temporary names (number_pieces finishes the job)."""
    owners: dict[str, set[int]] = {}
    for i, m in enumerate(models):
        for name in m.names.names():
            owners.setdefault(str(Name.parse(name).base), set()).add(i)
    shared = {base for base, who in owners.items() if len(who) > 1}
    if not shared:
        return list(models), {}
    temps: dict[str, list[str]] = {}
    out = []
    j = 0
    for m in models:
        by_name: dict[str, list[int]] = {}
        for label, name in m.names.items():
            by_name.setdefault(name, []).append(label)
        names = m.names.copy()
        for name in sorted(by_name):
            base = Name.parse(name).base
            if str(base) not in shared:
                continue
            j += 1
            temp = str(Name(base.feature, base.role, base.key, _TEMP_PIECE + j))
            names.add(temp, by_name[name])
            temps.setdefault(str(base), []).append(temp)
        out.append(m.evolve(names=names))
    return out, temps


def number_pieces(model: MeshModel, temps: Mapping[str, Sequence[str]]) -> MeshModel:
    """The temporary names of separate_names renamed <name>~1, ~2, ... by area-weighted centroid (x, then y, then z,
    rounded to 1e-6 mm; section 2.6), so the bare name still selects every piece; a single surviving piece takes
    the bare name."""
    if not temps:
        return model
    verts, tris, labels = model.arrays()
    tv = np.asarray(verts, dtype=np.float64)[np.asarray(tris, dtype=np.int64)]
    area = 0.5 * np.linalg.norm(np.cross(tv[:, 1] - tv[:, 0], tv[:, 2] - tv[:, 0]), axis=1)
    cen = tv.mean(axis=1)
    lab = np.asarray(labels)
    names = model.names.copy()
    for base, temp_names in temps.items():
        pieces = []
        for temp in temp_names:
            ids = [i for i, n in names.items() if n == temp]
            sel = np.isin(lab, np.asarray(ids, dtype=lab.dtype))
            if not sel.any():
                continue  # the piece did not survive the boolean
            w = area[sel]
            c = (cen[sel] * w[:, None]).sum(axis=0) / w.sum() if w.sum() > 0 else cen[sel].mean(axis=0)
            pieces.append((tuple(round(float(x), 6) + 0.0 for x in c), min(ids), ids))
        pieces.sort(key=lambda p: (p[0], p[1]))
        for k, (_, _, ids) in enumerate(pieces, start=1):
            names.add(base if len(pieces) == 1 else f"{base}~{k}", ids)
    return model.evolve(names=names)


def one_label(model: MeshModel, name: str) -> MeshModel:
    """A copy of `model` whose every triangle carries one label named `name` (materials dropped)."""
    text = str(Name.parse(name))
    labels = np.ones(model.tris(), dtype=np.uint32)
    return model.relabel(labels, NameTable({1: text}))


def slivers_removed(ctx: Ctx | None, start: int) -> int:
    """How many sliver bodies the kernel guards removed (W_SLIVERS_REMOVED warnings in ctx.warnings[start:])."""
    if ctx is None:
        return 0
    total = 0
    for rec in ctx.warnings[start:]:
        if rec.get("code") == "W_SLIVERS_REMOVED":
            total += int(rec.get("count", 1))
    return total


# --- profiles (mesh.extrude, mesh.revolve) ---------------------------------------------------------------------------


class Profile:
    """The closed regions of a sketch or flat model: loops (outer counter-clockwise, holes clockwise) whose segment
    labels index `entity_ids` from 1 (label k = entity_ids[k - 1]), the sketch edge key of each of those entities
    (`side_keys[k - 1]`: its "key", else its id; extruded sides and revolved faces are named by it, as part.extrude
    names them), and the plane frame (origin, x_dir, normal)."""

    def __init__(
        self,
        loops: list[Loop],
        entity_ids: list[str],
        plane: tuple[Any, Any, Any],
        side_keys: list[str] | None = None,
    ) -> None:
        self.loops = loops
        self.entity_ids = entity_ids
        self.plane = plane
        self.side_keys = list(side_keys) if side_keys is not None else list(entity_ids)

    def frame(self) -> np.ndarray:
        """4x4 matrix from sketch coordinates (u, v, w) to model space: o + u x + v (n x x) + w n."""
        o, x, n = (np.asarray(c, dtype=np.float64) for c in self.plane)
        m = np.eye(4)
        m[:3, 0], m[:3, 1], m[:3, 2], m[:3, 3] = x, np.cross(n, x), n, o
        return m

    def size(self) -> float:
        """The largest |coordinate| of the loops (scale of the profile)."""
        return max(float(np.abs(lp.pts).max()) for lp in self.loops)


def profile_of(model: Any, tol_mm: float, *, layer: str | None = None) -> Profile:
    """The closed loops of a sketch (its profiles) or of a flat model's layer (CUT, else the first layer with closed
    loops), arcs at the sagitta tolerance tol_mm, with each entity's edge key; E_GEOM_EMPTY without a closed loop."""
    from cad_for_ai.kernel.sketch import arc_table, edge_key, entity_loops, nest_loops

    kind = getattr(model, "kind", None)
    if kind == "sketch":
        entities = list(model.entities)
        plane = model.plane
    elif kind == "flat":
        layers = dict(model.layers)
        names = [layer] if layer else (["CUT"] if "CUT" in layers else sorted(layers))
        entities = []
        for name in names:
            if name in layers and entity_loops(layers[name], tol_mm)[0]:
                entities = list(layers[name])
                break
        plane = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    else:
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"a {kind} model is not a 2D profile",
            "pass a sketch (sketch.*) or a flat model (draw.*, io.read of DXF/SVG)",
            param="profile",
        )
    loops, open_ids = entity_loops(entities, tol_mm)
    if not loops:
        hint = f" (open chains: {', '.join(open_ids[:5])})" if open_ids else ""
        raise CadError("E_GEOM_EMPTY", f"the profile has no closed outline{hint}", "close the outline", param="profile")
    ids: list[str] = []
    index: dict[str, int] = {}
    out: list[Loop] = []
    for prof in nest_loops(loops, arc_table(entities)):
        seg_ids = list(prof.edge_ids)
        start = 0
        for pts in (prof.outer, *prof.holes):
            m = len(pts)
            labs = []
            for eid in seg_ids[start : start + m]:
                if eid not in index:
                    ids.append(eid)
                    index[eid] = len(ids)
                labs.append(index[eid])
            start += m
            out.append(Loop(pts, labs))
    keys = {str(e.get("id", "")): edge_key(e) for e in entities}
    plane3 = tuple(tuple(float(c) for c in v) for v in plane)
    return Profile(out, ids, plane3, [keys.get(eid, eid) for eid in ids])  # type: ignore[arg-type]


def transformed(model: MeshModel, m4: np.ndarray) -> MeshModel:
    """model.transform(m4) unless m4 is the identity."""
    if np.allclose(m4, np.eye(4), rtol=0.0, atol=1e-15):
        return model
    return model.transform(m4)


MAX_TWIST_DIVISIONS = 720


def refine_loop(lp: Loop, max_len: float) -> Loop:
    """The loop with points inserted so that no segment is longer than max_len (labels follow their segments)."""
    pts, labs = [], []
    nxt = np.roll(lp.pts, -1, axis=0)
    for a, b, label in zip(lp.pts, nxt, lp.labels):
        k = max(1, math.ceil(float(np.linalg.norm(b - a)) / max_len - 1e-9))
        for j in range(k):
            pts.append(a + (b - a) * (j / k))
            labs.append(int(label))
    return Loop(np.array(pts), labs)


def twist_plan(prof: Profile, twist_deg: float, tol_mm: float, divisions: int, angle_step_deg: float = 2.0) -> dict:
    """Divisions and segment length of a twisted extrusion. A twisted side quad of length L turned by d radians
    between two sections leaves its triangles about d L / 4 from the ruled surface (and a vertex path's chord r d^2/8
    from its helix), so the volume converges only to first order in d. With divisions = 0 the count is chosen so
    that d L / 4 <= tol_mm on the longest segment, between ceil(twist / angle_step_deg) and MAX_TWIST_DIVISIONS,
    and longer segments are split; returns {"divisions", "max_len_mm" (None: no split), "deviation_mm"}."""
    theta = abs(math.radians(float(twist_deg)))
    seg = max(float(np.linalg.norm(np.roll(lp.pts, -1, axis=0) - lp.pts, axis=1).max()) for lp in prof.loops)
    r_max = max(float(np.linalg.norm(lp.pts, axis=1).max()) for lp in prof.loops)
    if theta == 0.0:
        return {"divisions": int(divisions), "max_len_mm": None, "deviation_mm": 0.0}
    max_len = None
    if divisions <= 0:
        need = math.ceil(theta * seg / (4.0 * tol_mm) - 1e-9)
        divisions = max(math.ceil(math.degrees(theta) / angle_step_deg - 1e-9), min(need, MAX_TWIST_DIVISIONS), 1)
        step = theta / (divisions + 1)
        if seg * step / 4.0 > tol_mm:
            max_len = 4.0 * tol_mm / step
            seg = max_len
    step = theta / (int(divisions) + 1)
    return {"divisions": int(divisions), "max_len_mm": max_len, "deviation_mm": seg * step / 4.0 + r_max * step**2 / 8}


def extrude(
    prof: Profile,
    height_mm: float,
    *,
    feature: str,
    twist_deg: float = 0.0,
    scale_top: Sequence[float] = (1.0, 1.0),
    divisions: int = 0,
    max_len_mm: float | None = None,
) -> MeshModel:
    """The profile extruded along its plane normal (Manifold.extrude, any loop orientation through
    kernel.guards.section): roles start (on the sketch plane), end, side[<edge key>] by the nearest profile segment
    of each side triangle's centroid with twist and scale undone. max_len_mm splits longer profile segments first
    (twisted extrusions, see twist_plan)."""
    from cad_for_ai.kernel import guards

    loops = prof.loops if max_len_mm is None else [refine_loop(lp, max_len_mm) for lp in prof.loops]
    cs = guards.section([lp.pts for lp in loops], fill="even_odd")
    sx, sy = (float(s) for s in scale_top)
    try:
        m = manifold3d.Manifold.extrude(cs, float(height_mm), int(divisions), float(twist_deg), (sx, sy))
    except manifold3d.ManifoldError as exc:
        raise CadError("E_GEOM_OP_FAILED", f"{feature}: extrusion failed ({exc})", "check height and scale") from exc
    base = MeshModel.from_manifold(guards.checked(m, op=f"{feature}: extrude", sliver_mm3=0.0), feature=feature)
    verts, tris, _ = base.arrays()
    tv = verts[tris.astype(np.int64)]
    z = tv[:, :, 2]
    h = float(height_mm)
    eps = 1e-9 * max(1.0, h, prof.size())
    start = np.all(np.abs(z) <= eps, axis=1)
    end = np.all(np.abs(z - h) <= eps, axis=1)
    if end.any():  # a top scaled to a line (a wedge) leaves zero-area end triangles: they join the sides
        end_area = 0.5 * np.linalg.norm(np.cross(tv[end, 1] - tv[end, 0], tv[end, 2] - tv[end, 0]), axis=1).sum()
        if end_area <= 1e-12 * max(1.0, prof.size()) ** 2:
            end[:] = False
    side = ~(start | end)
    cen = tv.mean(axis=1)
    t = np.clip(cen[:, 2] / h, 0.0, 1.0)
    fx = 1.0 + (sx - 1.0) * t
    fy = 1.0 + (sy - 1.0) * t
    px = np.where(np.abs(fx) > 1e-12, cen[:, 0] / np.where(np.abs(fx) > 1e-12, fx, 1.0), 0.0)
    py = np.where(np.abs(fy) > 1e-12, cen[:, 1] / np.where(np.abs(fy) > 1e-12, fy, 1.0), 0.0)
    ang = -np.radians(float(twist_deg)) * t
    qx = np.cos(ang) * px - np.sin(ang) * py
    qy = np.sin(ang) * px + np.cos(ang) * py
    labels = np.zeros(len(tris), dtype=np.int64)
    n_ids = len(prof.entity_ids)
    labels[start] = n_ids + 1
    labels[end] = n_ids + 2
    if side.any():
        labels[side] = nearest_segment(np.column_stack([qx[side], qy[side]]), loops)
    names = NameTable()
    for k, key in enumerate(prof.side_keys, start=1):
        if (labels == k).any():
            names.add(str(Name(feature, "side", key)), [k])
    names.add(str(Name(feature, "start")), [n_ids + 1])
    if end.any():
        names.add(str(Name(feature, "end")), [n_ids + 2])
    out = base.relabel(labels.astype(np.uint32), names)
    return transformed(out, prof.frame())


def revolve(
    prof: Profile,
    *,
    feature: str,
    segments: int | None,
    tol_mm: float,
    angle_deg: float = 360.0,
    max_tris: int | None = None,
) -> tuple[MeshModel, int]:
    """The profile revolved about its local v axis (the line through the plane origin along n x x_dir, u = radius):
    roles face[<edge key>] for the surface each profile segment sweeps, start and end for the caps of a partial
    turn. A profile entirely at u <= 0 is mirrored first; one that crosses the axis raises E_PARAM_RANGE; more than
    max_tris triangles raise E_TOO_LARGE before building. Returns (model, segments of a full turn)."""
    loops = prof.loops
    size = prof.size()
    us = np.concatenate([lp.pts[:, 0] for lp in loops])
    eps = AXIS_EPS * max(1.0, size)
    if (us < -eps).any() and (us > eps).any():
        raise CadError(
            "E_PARAM_RANGE",
            "the profile crosses the revolution axis (u < 0 and u > 0)",
            "keep the whole profile on one side of the sketch's v axis",
            param="profile",
        )
    if (us < -eps).any():
        loops = [Loop(lp.pts * np.array([-1.0, 1.0]), lp.labels).reversed() for lp in loops]
    r_max = max(float(np.abs(lp.pts[:, 0]).max()) for lp in loops)
    if r_max <= eps:
        raise CadError("E_GEOM_EMPTY", "the profile lies on the axis", "move it off the axis", param="profile")
    n = int(segments) if segments is not None else sagitta_count(r_max, tol_mm)
    if max_tris is not None:
        points = sum(len(lp.pts) for lp in loops)
        check_tris(
            revolution_tris(loops, n, angle_deg),
            max_tris,
            what=f"revolving {points} profile points in {n} segments",
            param="segments",
            fix="pass fewer segments (or a coarser settings.tess_tol_mm)",
            retry={"segments": max(3, int(max_tris) // (2 * points) - 1)},
        )
    n_ids = len(prof.entity_ids)
    verts, tris, labels = revolution(loops, n, angle_deg, start_label=n_ids + 1, end_label=n_ids + 2)
    names = NameTable()
    present = set(np.unique(labels).tolist())
    for k, key in enumerate(prof.side_keys, start=1):
        if k in present:
            names.add(str(Name(feature, "face", key)), [k])
    if n_ids + 1 in present:
        names.add(str(Name(feature, "start")), [n_ids + 1])
        names.add(str(Name(feature, "end")), [n_ids + 2])
    model = mesh_from_arrays(verts, tris, labels, names, feature=feature, what="revolution")
    o, x, nrm = (np.asarray(c, dtype=np.float64) for c in prof.plane)
    y = np.cross(nrm, x)
    m4 = np.eye(4)
    m4[:3, 0], m4[:3, 1], m4[:3, 2], m4[:3, 3] = x, np.cross(y, x), y, o
    return transformed(model, m4), n
