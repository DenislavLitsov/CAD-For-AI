"""Rigid and similarity transforms of every model kind, and patterns of mesh copies (model.transform, model.align,
mesh.pattern).

A transform is a 4x4 matrix built by `matrix()`: p' = T(translate) T(about) R_axis Rz Ry Rx M S T(-about) p, i.e.
scale S and mirror M about `about_mm`, then the extrinsic rotations X, Y, Z (rotate_deg), then the axis-angle
rotation, all about `about_mm`, then the translation. `apply()` maps any model kind through it:

- mesh: MeshModel.transform (a mirror flips the triangles, labels kept);
- surface: vertices, per-vertex or per-corner normals (inverse transpose), triangle order flipped by mirrors;
- pointcloud: PointCloudModel.transform;
- brep: OCP BRepBuilderAPI_Transform with its shape history, so every face keeps its name (BrepModel.derive);
  a sheet's thickness and bend radius scale with it;
- sketch: the plane moves with the rigid part; entity coordinates scale (and mirror in v);
- flat: 2D drawings in z = 0 take rotations about z, mirrors in x or y, uniform scale and xy moves;
- asm: placements and joint frames take rigid transforms only (parts keep their own geometry);
- toolpath: moves in their plane (rotations about z, mirrors in x or y, xy and z moves), scale 1.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.trace import note_move

__all__ = [
    "apply",
    "axis_rotation",
    "copy_count",
    "euler_xyz",
    "face_frame",
    "linear_matrices",
    "matrix",
    "pattern",
    "polar_matrices",
    "rotation_between",
    "translation",
]

_EPS = 1e-12
MIN_FLAT = 0.5  # mean unit normal of a non-planar face below this: not flat enough to rest on


def translation(t: Sequence[float]) -> np.ndarray:
    """4x4 translation by t."""
    m = np.eye(4)
    m[:3, 3] = np.asarray(t, dtype=np.float64)
    return m


def axis_rotation(axis: Sequence[float], angle_deg: float) -> np.ndarray:
    """3x3 rotation by angle_deg about a unit axis (right-hand rule, Rodrigues)."""
    a = np.asarray(axis, dtype=np.float64)
    n = float(np.linalg.norm(a))
    if not n > 0:
        raise CadError("E_PARAM_RANGE", "the rotation axis has no length", "pass a direction such as +z", param="axis")
    a = a / n
    t = math.radians(float(angle_deg))
    k = np.array([[0.0, -a[2], a[1]], [a[2], 0.0, -a[0]], [-a[1], a[0], 0.0]])
    r = np.eye(3) + math.sin(t) * k + (1.0 - math.cos(t)) * (k @ k)
    r[np.abs(r) < _EPS] = 0.0
    return r


def _rx(a: float) -> np.ndarray:
    return axis_rotation((1, 0, 0), a)


def _ry(a: float) -> np.ndarray:
    return axis_rotation((0, 1, 0), a)


def _rz(a: float) -> np.ndarray:
    return axis_rotation((0, 0, 1), a)


def matrix(
    translate_mm: Sequence[float] = (0.0, 0.0, 0.0),
    rotate_deg: Sequence[float] = (0.0, 0.0, 0.0),
    axis: Sequence[float] | None = None,
    angle_deg: float = 0.0,
    about_mm: Sequence[float] = (0.0, 0.0, 0.0),
    scale: float = 1.0,
    mirror: str | None = None,
) -> np.ndarray:
    """The 4x4 matrix of model.transform (order in the module docstring)."""
    s = float(scale)
    if not (math.isfinite(s) and s > 0):
        raise CadError("E_PARAM_RANGE", f"scale must be > 0, not {scale}", "use mirror= to flip", param="scale")
    lin = np.eye(3) * s
    if mirror is not None:
        k = "xyz".index(mirror)
        mm = np.eye(3)
        mm[k, k] = -1.0
        lin = mm @ lin
    rx, ry, rz = (float(v) for v in rotate_deg)
    lin = _rz(rz) @ _ry(ry) @ _rx(rx) @ lin
    if axis is not None and float(angle_deg) != 0.0:
        lin = axis_rotation(axis, angle_deg) @ lin
    elif axis is None and float(angle_deg) != 0.0:
        raise CadError(
            "E_PARAM_MISSING", "angle_deg needs an axis", "pass axis (for example +z) with angle_deg", param="axis"
        )
    c = np.asarray(about_mm, dtype=np.float64)
    m = np.eye(4)
    m[:3, :3] = lin
    m[:3, 3] = c - lin @ c + np.asarray(translate_mm, dtype=np.float64)
    return m


def euler_xyz(r: np.ndarray) -> tuple[float, float, float]:
    """Extrinsic X, Y, Z angles in degrees (R = Rz(c) Ry(b) Rx(a)) of a rotation matrix, b in [-90, 90]; at
    b = +-90 deg the X angle is 0 (gimbal lock)."""
    r = np.asarray(r, dtype=np.float64)[:3, :3]
    sb = -float(np.clip(r[2, 0], -1.0, 1.0))
    b = math.asin(sb)
    if abs(abs(sb) - 1.0) < 1e-12:
        a = 0.0
        c = math.atan2(-r[0, 1], r[1, 1])
    else:
        a = math.atan2(r[2, 1], r[2, 2])
        c = math.atan2(r[1, 0], r[0, 0])
    out = tuple(0.0 if abs(math.degrees(v)) < 1e-9 else math.degrees(v) + 0.0 for v in (a, b, c))
    return out  # type: ignore[return-value]


def rotation_between(src: Sequence[float], dst: Sequence[float]) -> np.ndarray:
    """The smallest rotation taking direction src to dst; opposite directions turn 180 deg about the axis
    perpendicular to src closest to x (else y)."""
    a = np.asarray(src, dtype=np.float64)
    b = np.asarray(dst, dtype=np.float64)
    a = a / np.linalg.norm(a)
    b = b / np.linalg.norm(b)
    c = float(np.clip(a @ b, -1.0, 1.0))
    v = np.cross(a, b)
    s = float(np.linalg.norm(v))
    if s < 1e-12:
        if c > 0:
            return np.eye(3)
        helper = np.array([1.0, 0.0, 0.0]) if abs(a[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
        axis = helper - (helper @ a) * a
        return axis_rotation(axis / np.linalg.norm(axis), 180.0)
    return axis_rotation(v / s, math.degrees(math.atan2(s, c)))


# --- patterns --------------------------------------------------------------------------------------------------------


def _direction(value: Any, default: Sequence[float]) -> np.ndarray:
    tokens = {
        "+x": (1, 0, 0),
        "-x": (-1, 0, 0),
        "+y": (0, 1, 0),
        "-y": (0, -1, 0),
        "+z": (0, 0, 1),
        "-z": (0, 0, -1),
        "x": (1, 0, 0),
        "y": (0, 1, 0),
        "z": (0, 0, 1),
    }
    if value is None:
        value = default
    if isinstance(value, str):
        if value not in tokens:
            raise CadError("E_PARAM_RANGE", f"unknown direction {value!r}", "use +x -x +y -y +z -z or [x, y, z]")
        value = tokens[value]
    d = np.asarray(value, dtype=np.float64).reshape(-1)
    if d.shape != (3,) or not np.isfinite(d).all() or not np.linalg.norm(d) > 0:
        raise CadError("E_PARAM_RANGE", f"bad direction {value!r}", "use +x -x +y -y +z -z or [x, y, z]")
    return d / np.linalg.norm(d)


def copy_count(spec: Mapping[str, Any], what: str) -> int:
    """The number of copies n of a linear or polar spec (E_PARAM_RANGE unless an integer >= 1)."""
    return _count(spec, what)


def _count(spec: Mapping[str, Any], what: str) -> int:
    n = spec.get("n")
    if isinstance(n, bool) or not isinstance(n, (int, float)) or int(n) != n or int(n) < 1:
        raise CadError("E_PARAM_RANGE", f"{what}.n must be an integer >= 1", f"pass {what}={{'n': 3, ...}}", param=what)
    return int(n)


def _number(spec: Mapping[str, Any], key: str, what: str, default: float | None = None) -> float:
    value = spec.get(key, default)
    if value is None:
        raise CadError("E_PARAM_MISSING", f"{what} needs {key}", f"pass {what}={{..., '{key}': ...}}", param=what)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise CadError("E_PARAM_TYPE", f"{what}.{key} must be a number", f"pass a number for {key}", param=what)
    return float(value)


def linear_matrices(spec: Mapping[str, Any]) -> list[np.ndarray]:
    """Copy k (0..n-1) moved by k x step_mm along dir: spec {n, step_mm, dir="+x"} (as part.pattern)."""
    unknown = sorted(set(spec) - {"n", "step_mm", "dir"})
    if unknown:
        raise CadError(
            "E_PARAM_UNKNOWN", f"linear has no key {', '.join(unknown)}", "use n, step_mm, dir", param="linear"
        )
    n = _count(spec, "linear")
    step = _number(spec, "step_mm", "linear")
    d = _direction(spec.get("dir"), (1.0, 0.0, 0.0))
    return [translation(d * step * k) for k in range(n)]


def polar_matrices(spec: Mapping[str, Any]) -> list[np.ndarray]:
    """Copy k (0..n-1) turned by k x angle_deg about the axis through center_mm: spec {n, angle_deg=360/n,
    axis="+z", center_mm=[0, 0, 0]} (angle_deg is the step between neighbouring copies)."""
    unknown = sorted(set(spec) - {"n", "angle_deg", "axis", "center_mm"})
    if unknown:
        raise CadError(
            "E_PARAM_UNKNOWN",
            f"polar has no key {', '.join(unknown)}",
            "use n, angle_deg, axis, center_mm",
            param="polar",
        )
    n = _count(spec, "polar")
    step = _number(spec, "angle_deg", "polar", 360.0 / n)
    axis = _direction(spec.get("axis"), (0.0, 0.0, 1.0))
    centre = np.asarray(spec.get("center_mm", (0.0, 0.0, 0.0)), dtype=np.float64).reshape(-1)
    if centre.shape != (3,) or not np.isfinite(centre).all():
        raise CadError("E_PARAM_TYPE", "polar.center_mm must be [x, y, z]", "pass center_mm=[0, 0, 0]", param="polar")
    out = []
    for k in range(n):
        m = np.eye(4)
        r = axis_rotation(axis, step * k)
        m[:3, :3] = r
        m[:3, 3] = centre - r @ centre
        out.append(m)
    return out


def pattern(model: Any, mats: Sequence[np.ndarray], *, feature: str, ctx: Any = None) -> Any:
    """The union of the model's copies. Copy 0 keeps its names (so tags and intents carry over); the faces of copy
    k >= 1 are named "<feature>.<role>[<key>,k]" (2.6, as part.pattern names the tool's faces), with the face's own
    feature first in the key when the model has faces of several features (labels.copy_name); materials kept.
    E_PARAM_CONFLICT when a copy name is already a name of the model (the pattern's feature id is in use)."""
    from cad_for_ai.lib.meshops.labels import copy_name

    source = len(model.names.features()) > 1
    old = set(model.names.names())
    copies = []
    for k, m4 in enumerate(mats):
        names = model.names
        if k > 0:
            names = model.names.copy()
            for label, name in model.names.items():
                names.add(copy_name(name, feature, k, source=source), [label])
            clash = sorted(old & set(names.names()))
            if clash:
                raise CadError(
                    "E_PARAM_CONFLICT",
                    f"the copies' names ({clash[0]} ...) are already faces of the model: feature {feature} is in use",
                    "pass feature=<an id the model does not use yet>",
                    param="feature",
                    retry={"feature": _free_feature(model.names.features(), feature)},
                )
        moved = model if np.allclose(m4, np.eye(4), atol=0.0) else model.transform(m4)
        copies.append(moved.evolve(names=names))
    if len(copies) == 1:
        return copies[0]
    return copies[0].boolean(copies[1:], "union", feature=feature, ctx=ctx)


def _free_feature(used: Sequence[str], feature: str) -> str:
    """feature_2, feature_3, ...: the first id not among `used`."""
    k = 2
    while f"{feature}_{k}" in used:
        k += 1
    return f"{feature}_{k}"


# --- transforms of every kind ------------------------------------------------------------------------------------------


def _parts(m4: np.ndarray) -> tuple[np.ndarray, np.ndarray, float, bool]:
    """(linear 3x3, translation, uniform scale, mirrored) of a similarity transform."""
    lin = np.asarray(m4, dtype=np.float64)[:3, :3]
    det = float(np.linalg.det(lin))
    s = float(np.linalg.norm(lin[:, 0]))  # every column of s R has length s (exact for s I, unlike det^(1/3))
    return lin, np.asarray(m4, dtype=np.float64)[:3, 3], s, det < 0


def apply(model: Any, m4: np.ndarray, *, feature: str, ctx: Any = None) -> Any:
    """The model of the same kind moved by the 4x4 similarity transform m4 (module docstring)."""
    kind = getattr(model, "kind", None)
    fn = _APPLY.get(str(kind))
    if fn is None:
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"model.transform does not know {kind} models",
            "transform the parts it was made from, or convert it first",
        )
    m4 = np.asarray(m4, dtype=np.float64)
    out = fn(model, m4, feature, ctx)
    if kind not in ("mesh", "brep"):  # these note it with their faces
        note_move(out, model, m4)
    return out


def _mesh(model: Any, m4: np.ndarray, feature: str, ctx: Any) -> Any:
    return model.transform(m4)


def _cloud(model: Any, m4: np.ndarray, feature: str, ctx: Any) -> Any:
    return model.transform(m4)


def _surface(model: Any, m4: np.ndarray, feature: str, ctx: Any) -> Any:
    lin, t, _, mirrored = _parts(m4)
    verts = np.asarray(model.verts) @ lin.T + t
    tris = np.asarray(model.tris)
    attrs = {k: np.asarray(v) for k, v in model.attrs.items()}
    if "normal" in attrs:
        inv_t = np.linalg.inv(lin).T
        nrm = attrs["normal"] @ inv_t.T
        length = np.linalg.norm(nrm, axis=1)
        attrs["normal"] = nrm / np.where(length > 0, length, 1.0)[:, None]
    if mirrored:
        tris = tris[:, ::-1]
        m = len(tris)
        for key, value in attrs.items():
            if len(value) == 3 * m and len(value) != len(model.verts):
                attrs[key] = value.reshape(m, 3, -1)[:, ::-1, :].reshape(3 * m, -1)
    return model.evolve(verts=verts, tris=tris, attrs=attrs, provenance=None)


def _brep(model: Any, m4: np.ndarray, feature: str, ctx: Any) -> Any:
    from build123d.topology.history import ShapeHistory
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf

    from cad_for_ai.kernel.brep import SheetParams

    _, _, s, _ = _parts(m4)
    trsf = gp_Trsf()
    a = m4
    trsf.SetValues(
        float(a[0, 0]),
        float(a[0, 1]),
        float(a[0, 2]),
        float(a[0, 3]),
        float(a[1, 0]),
        float(a[1, 1]),
        float(a[1, 2]),
        float(a[1, 3]),
        float(a[2, 0]),
        float(a[2, 1]),
        float(a[2, 2]),
        float(a[2, 3]),
    )
    algo = BRepBuilderAPI_Transform(model.shape, trsf, True)
    algo.Build()
    if not algo.IsDone():
        raise CadError("E_GEOM_OP_FAILED", f"{feature}: the B-rep transform failed", "check the transform values")
    result = algo.Shape()
    history = ShapeHistory.from_algorithm(algo, [model.shape], result)
    out = model.derive(result, history, feature=feature, ctx=ctx)
    note_move(out, model, m4)
    if any("~~" in (name or "") for name in (*model.edge_name_list(), *model.vertex_names())):
        # edges and vertices that share their faces keep their numbers
        out = out.evolve(names=out.names.with_turn(model.names.turned(m4[:3, :3].tolist()).turn))
    if model.sheet is not None and abs(s - 1.0) > 1e-12:
        sp = model.sheet
        scaled = SheetParams(
            thickness_mm=sp.thickness_mm * s,
            bend_radius_mm=sp.bend_radius_mm * s,
            k_factor=sp.k_factor,
            surface=sp.surface,
        )
        meta = dict(out.meta)
        meta.pop("sheet", None)
        out = out.evolve(sheet=scaled, meta=meta)
    return out.evolve(tags=model.tags, intents=model.intents)


def _map2(points: Any, lin2: np.ndarray, t2: np.ndarray) -> list[float]:
    p = np.asarray(points, dtype=np.float64)
    q = p @ lin2.T + t2
    return [float(c) + 0.0 for c in q.reshape(-1)]


def _entity_2d(ent: Mapping[str, Any], lin2: np.ndarray, t2: np.ndarray, s: float, theta: float, flip: bool) -> dict:
    """A 2D entity mapped by p -> lin2 p + t2 (lin2 = s R(theta) [M]); arcs keep counter-clockwise order."""
    out = dict(ent)
    for key in ("p0", "p1", "p", "c", "at"):
        if key in out:
            out[key] = _map2(out[key], lin2, t2)
    if "pts" in out:
        pts = np.asarray(out["pts"], dtype=np.float64).reshape(-1, 2)
        out["pts"] = (pts @ lin2.T + t2).tolist()
    if "r" in out:
        out["r"] = float(out["r"]) * s
    if out.get("type") == "arc":
        a0, a1 = float(out["a0_deg"]), float(out["a1_deg"])
        deg = math.degrees(theta)
        if (
            flip
        ):  # p -> R(theta) M p with M = diag(1, -1): angle a -> theta - a, so the arc runs theta - a1 .. theta - a0
            a0, a1 = deg - a1, deg - a0
        else:
            a0, a1 = a0 + deg, a1 + deg
        out["a0_deg"], out["a1_deg"] = a0, a1
    for key in ("h_mm", "value_mm"):
        if key in out:
            out[key] = float(out[key]) * s
    return out


def _sketch(model: Any, m4: np.ndarray, feature: str, ctx: Any) -> Any:
    lin, t, s, mirrored = _parts(m4)
    rot = lin / s
    o, x, n = (np.asarray(v, dtype=np.float64) for v in model.plane)
    # p = o + u x + v (n x x) maps to o' + s u (R x) + s v R(n x x); for a mirror R(n x x) = -(R n x R x), so with
    # x' = R x and n' = R n the entities scale by s and flip in v
    new_x, new_n = rot @ x, rot @ n
    new_o = lin @ o + t
    lin2 = np.diag([s, -s if mirrored else s])
    ents = [_entity_2d(e, lin2, np.zeros(2), s, 0.0, mirrored) for e in model.entities]
    cons = []
    for c in model.constraints:
        c2 = dict(c)
        if "value_mm" in c2:
            c2["value_mm"] = float(c2["value_mm"]) * s
        cons.append(c2)
    dims = {k: (float(v) * s if k.endswith("_mm") else float(v)) for k, v in model.dims.items()}
    plane = (tuple(new_o), tuple(new_x / np.linalg.norm(new_x)), tuple(new_n / np.linalg.norm(new_n)))
    return model.evolve(plane=plane, entities=ents, constraints=cons, dims=dims, provenance=None)


def _planar(m4: np.ndarray, what: str) -> tuple[np.ndarray, np.ndarray, float, bool, float]:
    """(2x2 linear, 2D translation, scale, mirrored, z shift) of a transform that keeps the xy plane and the +z
    direction; E_PARAM_RANGE otherwise."""
    lin, t, s, mirrored = _parts(m4)
    if np.abs(lin[2, :2]).max() > 1e-9 * s or np.abs(lin[:2, 2]).max() > 1e-9 * s or abs(lin[2, 2] - s) > 1e-9 * s:
        raise CadError(
            "E_PARAM_RANGE",
            f"{what} models move in their xy plane only (rotations about z, mirrors in x or y)",
            "use rotate_deg=[0, 0, a], axis=+z, or mirror x|y",
        )
    return lin[:2, :2], t[:2], s, mirrored, float(t[2])


def _flat(model: Any, m4: np.ndarray, feature: str, ctx: Any) -> Any:
    lin2, t2, s, mirrored, dz = _planar(m4, "flat")
    if abs(dz) > 1e-9:
        raise CadError("E_PARAM_RANGE", "flat models lie in z = 0", "move them in x and y only", param="translate_mm")
    # lin2 = s R(theta) M with M = diag(1, -1) when mirrored: theta from lin2 M
    base = lin2 @ np.diag([1.0, -1.0]) if mirrored else lin2
    theta = math.atan2(base[1, 0], base[0, 0])
    layers = {k: [_entity_2d(e, lin2, t2, s, theta, mirrored) for e in v] for k, v in model.layers.items()}
    return model.evolve(layers=layers, provenance=None)


def _toolpath(model: Any, m4: np.ndarray, feature: str, ctx: Any) -> Any:
    lin2, t2, s, _, dz = _planar(m4, "toolpath")
    if abs(s - 1.0) > 1e-9:
        raise CadError("E_PARAM_RANGE", "toolpaths cannot be scaled", "use scale=1", param="scale")
    cols = {k: np.asarray(v) for k, v in model.cols.items()}
    for a, b in (("x0_mm", "y0_mm"), ("x1_mm", "y1_mm")):
        if a in cols and b in cols:
            xy = np.column_stack([cols[a], cols[b]]) @ lin2.T + t2
            cols[a], cols[b] = xy[:, 0], xy[:, 1]
    for key in ("z0_mm", "z1_mm"):
        if key in cols:
            cols[key] = cols[key] + dz
    plate = None if model.plate_transform is None else m4 @ np.asarray(model.plate_transform)
    return model.evolve(cols=cols, plate_transform=plate, provenance=None)


def _asm(model: Any, m4: np.ndarray, feature: str, ctx: Any) -> Any:
    from cad_for_ai.kernel.asm import Joint

    _, _, s, mirrored = _parts(m4)
    if abs(s - 1.0) > 1e-9 or mirrored:
        raise CadError(
            "E_PARAM_RANGE",
            "assemblies take rigid transforms only (no scale or mirror)",
            "scale or mirror each part with model.transform, then rebuild the assembly with asm.create",
        )
    placements = {k: m4 @ np.asarray(v, dtype=np.float64) for k, v in model.placements.items()}
    rot = m4[:3, :3]
    joints = []
    for j in model.joints:
        o = rot @ np.asarray(j.origin_mm) + m4[:3, 3]
        a = rot @ np.asarray(j.axis)
        joints.append(
            Joint(
                name=j.name,
                kind=j.kind,
                parent=j.parent,
                child=j.child,
                origin_mm=(float(o[0]), float(o[1]), float(o[2])),
                axis=(float(a[0]), float(a[1]), float(a[2])),
                range=j.range,
                home=j.home,
                homes=j.homes,
                x_axis=tuple(rot @ j.x_axis) if j.x_axis is not None else None,
            )
        )
    return model.evolve(placements=placements, joints=tuple(joints), provenance=None)


_APPLY = {
    "mesh": _mesh,
    "surface": _surface,
    "pointcloud": _cloud,
    "brep": _brep,
    "sketch": _sketch,
    "flat": _flat,
    "toolpath": _toolpath,
    "asm": _asm,
}


def face_frame(model: object, fid: int, name: str) -> tuple[np.ndarray, np.ndarray]:
    """(outward unit normal, area-weighted centroid) of a face: the plane normal of planar faces, else the
    area-weighted mean triangle normal of a mesh or surface label (E_PARAM_RANGE when it is far from flat)."""
    kind = getattr(model, "kind", None)
    if kind in ("mesh", "brep"):
        props = model.face_props(fid)  # type: ignore[attr-defined]
        if props.normal is not None:
            return np.asarray(props.normal, dtype=np.float64), np.asarray(props.centroid_mm, dtype=np.float64)
        if kind == "brep":
            raise CadError(
                "E_PARAM_RANGE",
                f"face {name} is a {props.type} face, not a plane",
                "pick a planar face, e.g. faces(type=plane)",
                param="face",
            )
    if kind == "mesh":
        verts, tris, labels = model.arrays()  # type: ignore[attr-defined]
    elif kind == "surface":
        verts, tris, labels = model.verts, model.tris, model.labels  # type: ignore[attr-defined]
    else:
        raise CadError("E_KERNEL_MISMATCH", f"model.align needs faces; a {kind} model has none", "pass a mesh or brep")
    t = np.asarray(tris, dtype=np.int64)[np.asarray(labels) == fid]
    a, b, c = (np.asarray(verts)[t[:, k]] for k in range(3))
    cross = np.cross(b - a, c - a)
    area = np.linalg.norm(cross, axis=1)
    total = float(area.sum())
    if total <= 0:
        raise CadError("E_PARAM_RANGE", f"face {name} has no area", "pick another face", param="face")
    mean = cross.sum(axis=0) / total
    if float(np.linalg.norm(mean)) < MIN_FLAT:
        raise CadError(
            "E_PARAM_RANGE",
            f"face {name} is curved (mean normal length {float(np.linalg.norm(mean)):.2f})",
            "pick a planar face, e.g. faces(type=plane)",
            param="face",
        )
    centroid = (((a + b + c) / 3.0) * area[:, None]).sum(axis=0) / total
    return mean / np.linalg.norm(mean), centroid
