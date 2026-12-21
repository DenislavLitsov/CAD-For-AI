"""The sculpt program of sdf.sculpt: parts parsed from JSON, applied in order to one signed distance field, meshed by
marching cubes and labelled per part.

A part is a dict {"id", "shape", <unit-suffixed params>, "op": "add" | "cut" | "keep", "blend_mm"}. The parts are
applied in order to one field: add is a smooth minimum with it, cut a smooth maximum with the part's negated
distance, keep a smooth maximum with the part over the whole grid. blend_mm sets the width of the smooth transition
between the part and the field built so far (0 = a sharp crease). With mirror_y each part is the union of itself and
its mirror image in y = 0, min(d(x, y, z), d(x, -y, z)), evaluated on a grid sampled symmetrically about y = 0: a
part given on one side appears on both, cuts and keeps are mirrored too, and the field is exactly symmetric
(averaging the field with its mirror instead would shrink or erase a part given on one side only). The mesh is
symmetric within the simplify tolerance, voxel/10. Each triangle is named "<feature>.part[<id>]" after the part with
the smallest |distance| at its centroid (not the smallest signed field: a cut face is named after the cutting
part).

Shapes and their keys (lengths in mm, angles in deg, directions as [x, y, z]):
- sphere: center_mm, r_mm
- ellipsoid: center_mm, radii_mm [a, b, c], rotate_deg (extrinsic x, y, z; default 0)
- capsule: a_mm, b_mm, r_mm, r2_mm (radius at b; default r_mm)
- tube: points_mm (a smooth Catmull-Rom curve through them, or straight with smooth false), r_mm or radii_mm (one
  per point, interpolated), spacing_mm (capsule length; default 0.6 x smallest radius within 0.2..0.6)
- box: center_mm, size_mm, rotate_deg, round_mm (edge radius)
- cone: a_mm (base centre), b_mm (top centre), r_mm (base radius), r2_mm (top radius, default 0); flat ends
- torus: center_mm, major_mm, minor_mm, axis (default [0, 0, 1])
- revolve: profile_mm [[r, z], ...] turned about the vertical axis through center_mm [x, y] (default [0, 0])
- plate: origin_mm, u, v (plane directions), outline_mm [[u, v], ...], thickness_mm (rounded edges)
- spike: base_mm, tip_mm, width_mm, thickness_mm (flat blade when smaller than width), tip_r_mm, flat (blade
  normal, default [0, 1, 0])
- halfspace: point_mm, normal (the solid lies opposite the normal; unbounded, so it needs bounds_mm to be added)
"""

from __future__ import annotations

import difflib
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.names import Name, NameTable
from cad_for_ai.lib.sdf import primitives as pr
from cad_for_ai.lib.sdf.grid import Grid, evaluate

__all__ = ["SHAPES", "Step", "field", "label_parts", "parse_parts", "sculpt"]

_ID_RE = re.compile(r"[a-z][a-z0-9_]*")
_COMMON = {"id", "shape", "op", "blend_mm"}
SHAPES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {  # shape -> (required keys, optional keys)
    "sphere": (("center_mm", "r_mm"), ()),
    "mesh": (("index",), ()),
    "ellipsoid": (("center_mm", "radii_mm"), ("rotate_deg",)),
    "capsule": (("a_mm", "b_mm", "r_mm"), ("r2_mm",)),
    "tube": (("points_mm",), ("r_mm", "radii_mm", "spacing_mm", "smooth")),
    "box": (("center_mm", "size_mm"), ("rotate_deg", "round_mm")),
    "cone": (("a_mm", "b_mm", "r_mm"), ("r2_mm",)),
    "torus": (("center_mm", "major_mm", "minor_mm"), ("axis",)),
    "revolve": (("profile_mm",), ("center_mm",)),
    "plate": (("origin_mm", "u", "v", "outline_mm", "thickness_mm"), ()),
    "spike": (("base_mm", "tip_mm", "width_mm"), ("thickness_mm", "tip_r_mm", "flat")),
    "halfspace": (("point_mm", "normal"), ()),
}


@dataclass(frozen=True)
class Step:
    """One parsed part: id, op, blend and its distance function."""

    id: str
    op: str
    blend: float
    shape: pr.Shape
    spec: Mapping[str, Any]


def _bad(i: int, pid: str, what: str, fix: str, code: str = "E_PARAM_RANGE") -> CadError:
    return CadError(code, f"parts[{i}] ({pid}): {what}", fix, param="parts")


def _vec(value: Any, n: int, i: int, pid: str, key: str) -> np.ndarray:
    a = np.asarray(value, dtype=np.float64).reshape(-1) if isinstance(value, (list, tuple)) else None
    if a is None or a.shape != (n,) or not np.isfinite(a).all():
        raise _bad(i, pid, f"{key} must be {n} numbers", f"pass {key}: [{', '.join(['0'] * n)}]", "E_PARAM_TYPE")
    return a


def _points(value: Any, n: int, i: int, pid: str, key: str, at_least: int) -> np.ndarray:
    try:
        a = np.asarray(value, dtype=np.float64).reshape(-1, n)
    except (ValueError, TypeError):
        a = None
    if a is None or len(a) < at_least or not np.isfinite(a).all():
        raise _bad(i, pid, f"{key} must be at least {at_least} points of {n} numbers", f"fix {key}", "E_PARAM_TYPE")
    return a


def _pos(value: Any, i: int, pid: str, key: str, allow_zero: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise _bad(i, pid, f"{key} must be a number", f"pass a number for {key}", "E_PARAM_TYPE")
    v = float(value)
    if v < 0 or (v == 0 and not allow_zero):
        raise _bad(i, pid, f"{key} must be {'>= 0' if allow_zero else '> 0'}, not {v:g}", f"fix {key}")
    return v


def _build(shape: str, p: Mapping[str, Any], i: int, pid: str) -> pr.Shape:
    if shape == "sphere":
        return pr.Sphere(_vec(p["center_mm"], 3, i, pid, "center_mm"), _pos(p["r_mm"], i, pid, "r_mm"))
    if shape == "ellipsoid":
        radii = _vec(p["radii_mm"], 3, i, pid, "radii_mm")
        if (radii <= 0).any():
            raise _bad(i, pid, "radii_mm must be > 0", "fix radii_mm")
        rot = pr.rotation_xyz(_vec(p.get("rotate_deg", [0, 0, 0]), 3, i, pid, "rotate_deg"))
        return pr.Ellipsoid(_vec(p["center_mm"], 3, i, pid, "center_mm"), radii, rot)
    if shape in ("capsule", "cone"):
        a, b = _vec(p["a_mm"], 3, i, pid, "a_mm"), _vec(p["b_mm"], 3, i, pid, "b_mm")
        r = _pos(p["r_mm"], i, pid, "r_mm")
        if shape == "capsule":
            return pr.Capsule(a, b, r, _pos(p.get("r2_mm", r), i, pid, "r2_mm", allow_zero=True))
        if np.linalg.norm(b - a) <= 0:
            raise _bad(i, pid, "a_mm and b_mm coincide", "give the cone a height")
        return pr.Cone(a, b, r, _pos(p.get("r2_mm", 0.0), i, pid, "r2_mm", allow_zero=True))
    if shape == "tube":
        pts = _points(p["points_mm"], 3, i, pid, "points_mm", 2)
        if "radii_mm" in p:
            radii = np.asarray(p["radii_mm"], dtype=np.float64).reshape(-1)
            if radii.shape != (len(pts),) or (radii <= 0).any():
                raise _bad(i, pid, "radii_mm needs one radius > 0 per point", "fix radii_mm")
        else:
            radii = np.full(len(pts), _pos(p.get("r_mm", 0), i, pid, "r_mm"))
        step = p.get("spacing_mm")
        step = float(np.clip(0.6 * radii.min(), 0.2, 0.6)) if step is None else _pos(step, i, pid, "spacing_mm")
        path, knots = pr.resample(pts, step, bool(p.get("smooth", True)))
        rad = np.interp(knots, np.arange(len(pts)), radii)
        caps = [pr.Capsule(path[k], path[k + 1], rad[k], rad[k + 1]) for k in range(len(path) - 1)]
        return pr.Group(caps) if len(caps) > 1 else caps[0]
    if shape == "box":
        size = _vec(p["size_mm"], 3, i, pid, "size_mm")
        if (size <= 0).any():
            raise _bad(i, pid, "size_mm must be > 0", "fix size_mm")
        rnd = _pos(p.get("round_mm", 0.0), i, pid, "round_mm", allow_zero=True)
        if rnd * 2 > size.min():
            raise _bad(i, pid, "round_mm exceeds half the smallest size", f"use round_mm <= {size.min() / 2:g}")
        rot = pr.rotation_xyz(_vec(p.get("rotate_deg", [0, 0, 0]), 3, i, pid, "rotate_deg"))
        return pr.Box(_vec(p["center_mm"], 3, i, pid, "center_mm"), size, rot, rnd)
    if shape == "torus":
        big, small = _pos(p["major_mm"], i, pid, "major_mm"), _pos(p["minor_mm"], i, pid, "minor_mm")
        axis = _vec(p.get("axis", [0, 0, 1]), 3, i, pid, "axis")
        return pr.Torus(_vec(p["center_mm"], 3, i, pid, "center_mm"), big, small, axis)
    if shape == "revolve":
        prof = _points(p["profile_mm"], 2, i, pid, "profile_mm", 3)
        if (prof[:, 0] < 0).any():
            raise _bad(i, pid, "profile_mm radii must be >= 0", "keep the profile at r >= 0")
        return pr.Revolve(_vec(p.get("center_mm", [0, 0]), 2, i, pid, "center_mm"), prof)
    if shape == "plate":
        outline = _points(p["outline_mm"], 2, i, pid, "outline_mm", 3)
        u, v = _vec(p["u"], 3, i, pid, "u"), _vec(p["v"], 3, i, pid, "v")
        if np.linalg.norm(np.cross(u, v)) <= 1e-12:
            raise _bad(i, pid, "u and v are parallel", "pass two directions spanning the plate's plane")
        t = _pos(p["thickness_mm"], i, pid, "thickness_mm")
        return pr.Plate(_vec(p["origin_mm"], 3, i, pid, "origin_mm"), u, v, outline, t)
    if shape == "spike":
        base, tip = _vec(p["base_mm"], 3, i, pid, "base_mm"), _vec(p["tip_mm"], 3, i, pid, "tip_mm")
        width = _pos(p["width_mm"], i, pid, "width_mm")
        length = float(np.linalg.norm(tip - base))
        if length <= 0:
            raise _bad(i, pid, "base_mm and tip_mm coincide", "give the spike a length")
        tip_r = _pos(p.get("tip_r_mm", min(0.3, width / 4)), i, pid, "tip_r_mm", allow_zero=True)
        thick = p.get("thickness_mm")
        if thick is None or float(thick) >= width:
            return pr.Capsule(base, tip, width / 2.0, tip_r)
        t = _pos(thick, i, pid, "thickness_mm")
        cone = pr.Capsule((0.0, 0.0, 0.0), (length, 0.0, 0.0), width / 2.0, tip_r)
        rot = pr.frame(tip - base, up=_vec(p.get("flat", [0, 1, 0]), 3, i, pid, "flat"))
        return pr.Scaled(cone, base, rot, (1.0, 1.0, t / width))
    if shape == "halfspace":
        normal = _vec(p["normal"], 3, i, pid, "normal")
        if np.linalg.norm(normal) <= 0:
            raise _bad(i, pid, "normal has no length", "pass a direction such as [0, 0, 1]")
        return pr.HalfSpace(_vec(p["point_mm"], 3, i, pid, "point_mm"), normal)
    raise _bad(i, pid, f"unknown shape {shape!r}", "use one of: " + ", ".join(SHAPES))  # pragma: no cover


def parse_parts(
    parts: Sequence[Mapping[str, Any]], *, meshes: Sequence[Any] = (), voxel: float = 0.25, ctx: Any = None
) -> list[Step]:
    """Validated steps; every problem is a CadError on param "parts" naming the part's index and id."""
    if not isinstance(parts, (list, tuple)) or not parts:
        raise CadError("E_PARAM_MISSING", "parts is empty", "pass at least one part to add", param="parts")
    steps: list[Step] = []
    fields: dict[int, pr.Shape] = {}
    seen: set[str] = set()
    for i, raw in enumerate(parts):
        if not isinstance(raw, Mapping):
            raise CadError("E_PARAM_TYPE", f"parts[{i}] is not an object", 'pass {"shape": ...}', param="parts")
        pid = str(raw.get("id", f"p{i}"))
        if not _ID_RE.fullmatch(pid) or pid in seen:
            raise _bad(i, pid, "id must match [a-z][a-z0-9_]* and be unique", "rename the part", "E_PARAM_TYPE")
        seen.add(pid)
        shape = raw.get("shape")
        if shape not in SHAPES:
            close = difflib.get_close_matches(str(shape), list(SHAPES), n=3, cutoff=0.5)
            raise CadError(
                "E_PARAM_RANGE",
                f"parts[{i}] ({pid}): unknown shape {shape!r}",
                f"use {close[0]}" if close else "use a shape listed in allowed",
                param="parts",
                allowed=list(SHAPES),
                did_you_mean=close,
            )
        need, optional = SHAPES[shape]
        unknown = sorted(set(raw) - _COMMON - set(need) - set(optional))
        if unknown:
            known = sorted(_COMMON | set(need) | set(optional))
            raise CadError(
                "E_PARAM_UNKNOWN",
                f"parts[{i}] ({pid}): a {shape} has no key {', '.join(unknown)}",
                f"use the keys of a {shape}: {', '.join(known)}",
                param="parts",
                did_you_mean=difflib.get_close_matches(unknown[0], known, n=3, cutoff=0.6),
            )
        missing = [k for k in need if k not in raw]
        if shape == "tube" and "r_mm" not in raw and "radii_mm" not in raw:
            missing.append("r_mm")
        if missing:
            raise _bad(i, pid, f"a {shape} needs {', '.join(missing)}", f"add {', '.join(missing)}", "E_PARAM_MISSING")
        op = raw.get("op", "add")
        if op not in ("add", "cut", "keep"):
            raise _bad(i, pid, f"op {op!r} is not add, cut or keep", "use add, cut or keep")
        blend = _pos(raw.get("blend_mm", 0.0), i, pid, "blend_mm", allow_zero=True)
        if shape == "mesh":
            from cad_for_ai.lib.sdf.mesh import MeshField

            index = raw["index"]
            if type(index) is not int or not 0 <= index < len(meshes):
                raise _bad(i, pid, "invalid mesh index", "pass meshes and use a zero-based index")
            if index not in fields:
                fields[index] = MeshField(ctx.load(meshes[index], "mesh"), voxel, ctx)
            part = fields[index]
        else:
            part = _build(str(shape), raw, i, pid)
        steps.append(Step(pid, str(op), blend, part, dict(raw)))
    if not any(s.op == "add" for s in steps):
        raise CadError("E_PARAM_MISSING", "no part adds material", "make the first part op add", param="parts")
    return steps


def field(
    steps: Sequence[Step],
    voxel_mm: float,
    *,
    mirror_y: bool = False,
    bounds_mm: Sequence[Sequence[float]] | None = None,
    ctx: Any = None,
) -> tuple[Grid, np.ndarray]:
    """The program's field on its grid (float32, negative inside); with bounds_mm the solid is clipped to that box
    (the grid reaches 3 voxels beyond it), otherwise the grid covers the added parts. With a ctx, every part reports
    progress (a cancellation point)."""
    v = float(voxel_mm)
    if bounds_mm is not None:
        try:
            box = np.asarray(bounds_mm, dtype=np.float64)
        except (TypeError, ValueError):
            box = np.zeros(0)
        if box.shape != (2, 3) or not np.isfinite(box).all() or np.any(box[1] <= box[0]):
            raise CadError(
                "E_PARAM_RANGE",
                "bounds_mm must be [[xmin, ymin, zmin], [xmax, ymax, zmax]] with min < max",
                "fix bounds_mm, or drop it to fit the added parts",
                param="bounds_mm",
            )
        lo, hi = box[0], box[1]
    else:
        los, his = [], []
        for s in steps:
            if s.op != "add":
                continue
            blo, bhi = s.shape.bounds()
            if not (np.isfinite(blo).all() and np.isfinite(bhi).all()):
                raise CadError(
                    "E_PARAM_MISSING",
                    f"part {s.id} is unbounded (a halfspace) and adds material",
                    "pass bounds_mm, or cut/keep with the halfspace",
                    param="bounds_mm",
                )
            los.append(blo - s.blend / 4)
            his.append(bhi + s.blend / 4)
        lo, hi = np.min(los, axis=0), np.max(his, axis=0)
    grid = Grid(lo, hi, v, symmetric_y=mirror_y)
    f = np.full(grid.shape, pr.BIG, dtype=np.float32)
    ny = grid.shape[1]
    for k, s in enumerate(steps):
        if ctx is not None:
            ctx.progress(0.05 + 0.6 * k / len(steps), f"part {s.id}")
        pad = s.blend + 3.0 * v
        if s.op == "keep":
            block = grid.full()
        else:
            blo, bhi = s.shape.bounds()
            block = grid.block(blo - pad, bhi + pad)
            if block is None:
                continue
        if mirror_y:  # widen the block to its mirror image (sample j <-> ny - 1 - j), then take the part's mirror too
            j0, j1 = block[1].start, block[1].stop
            block = (block[0], slice(min(j0, ny - j1), max(j1, ny - j0)), block[2])
        d = evaluate(s.shape, grid, block, pad)
        if mirror_y:
            d = np.minimum(d, d[:, ::-1, :])
        cur = f[block]
        if s.op == "add":
            f[block] = pr.smin(cur, d, s.blend)
        elif s.op == "cut":
            f[block] = pr.smax(cur, -d, s.blend)
        else:
            f[block] = pr.smax(cur, d, s.blend)
    if bounds_mm is not None:  # clip to the box (mirrored too, so a mirrored field stays symmetric)
        d = evaluate(pr.Box((lo + hi) / 2.0, hi - lo), grid, grid.full(), 0.0)
        if mirror_y:
            d = np.minimum(d, d[:, ::-1, :])
        f = np.maximum(f, d)
    return grid, f


def label_parts(steps: Sequence[Step], feature: str, mirror_y: bool = False) -> Any:
    """labeler(centroids, normals) -> (labels, names): the part with the smallest |distance| at each centroid (with
    mirror_y, of the part or its mirror image)."""

    def label(cen: np.ndarray, nrm: np.ndarray) -> tuple[np.ndarray, NameTable]:
        x, y, z = cen[:, 0], cen[:, 1], cen[:, 2]
        best = np.full(len(cen), np.inf)
        which = np.zeros(len(cen), dtype=np.int64)
        for k, s in enumerate(steps):
            d = np.asarray(s.shape.sdf(x, y, z), dtype=np.float64)
            if mirror_y:
                d = np.minimum(d, np.asarray(s.shape.sdf(x, -y, z), dtype=np.float64))
            d = np.abs(d)
            better = d < best
            best = np.where(better, d, best)
            which = np.where(better, k, which)
        labels = which + 1
        names = NameTable()
        for k in np.unique(which):
            names.add(str(Name(feature, "part", steps[int(k)].id)), [int(k) + 1])
        return labels, names

    return label


def sculpt(
    parts: Sequence[Mapping[str, Any]],
    voxel_mm: float,
    *,
    feature: str,
    mirror_y: bool = False,
    bounds_mm: Sequence[Sequence[float]] | None = None,
    ctx: Any = None,
    meshes: Sequence[Any] | None = None,
) -> Any:
    """The labelled MeshModel of a sculpt program (marching cubes at 0, simplify(voxel/10)); meta.sdf_program holds
    the program."""
    from cad_for_ai.lib.meshops.offset import Field, marching_mesh

    steps = parse_parts(parts, meshes=meshes or (), voxel=voxel_mm, ctx=ctx)
    grid, f = field(steps, voxel_mm, mirror_y=mirror_y, bounds_mm=bounds_mm, ctx=ctx)
    fld = Field(grid.origin, grid.voxel, f, f < 0)
    empty = ("use a smaller voxel_mm than the parts (or larger parts)", "voxel_mm")
    labeler = label_parts(steps, feature, mirror_y)
    mesh = marching_mesh(fld, 0.0, feature=feature, labeler=labeler, ctx=ctx, empty=empty)
    program = {
        "parts": [dict(s.spec) for s in steps],
        "voxel_mm": float(voxel_mm),
        "mirror_y": bool(mirror_y),
        "bounds_mm": None if bounds_mm is None else [list(map(float, b)) for b in bounds_mm],
    }
    if meshes:
        program["meshes"] = [ref if isinstance(ref, str) else ref.version_hash() for ref in meshes]
    return mesh.evolve(meta={**dict(mesh.meta), "sdf_program": program})
