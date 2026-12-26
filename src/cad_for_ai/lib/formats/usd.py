"""Read bounded local USD geometry with the optional OpenUSD bindings.

The closed prims of a scene are judged together by the one rule of kernel.bodies: a body that is inside out is turned
round, and the volume is that of the material, with W_BODIES_FAULTY. Prims that overlap stay prims of their own.

Each layer is opened anonymously and its composition arcs are rebound to
validated in-memory layers before stage composition. Shader assets are never
fetched. Package names are looked up in the archive and never extracted as paths.
"""

from __future__ import annotations

import math
import posixpath
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import reader
from cad_for_ai.kernel.names import NameTable
from cad_for_ai.kernel.surface import SurfaceModel

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx


_UNITS = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "ft": 304.8}
_LAYERS = (".usd", ".usda", ".usdc")
_FIX = "export local meshes and supported primitives with consistent units"
_BYTES = 256 * 1024**2


def _stage(path: Path, ctx: Ctx, archive: zipfile.ZipFile | None):
    from pxr import Sdf, Usd, UsdUtils

    root = path.parent.resolve()
    first = path.name
    if archive:
        members = [item for item in archive.infolist() if not item.is_dir()]
        if not members or len(members) > 4096 or len({i.filename for i in members}) != len(members):
            raise CadError("E_MODEL_LOAD", "empty, duplicate or excessive USDZ entries", _FIX)
        first = members[0].filename
        for member in members:
            if member.flag_bits & 1 or member.compress_type != zipfile.ZIP_STORED:
                raise CadError("E_MODEL_LOAD", "USDZ requires uncompressed, unencrypted entries", _FIX)
            if (
                any(k in member.filename for k in ("\\", ":"))
                or member.filename.startswith("/")
                or ".." in PurePosixPath(member.filename).parts
            ):
                raise CadError("E_PATH_OUTSIDE", "unsafe USDZ member name", _FIX)
    layers = {}
    seen = set()
    total = 0

    def load(name: str):
        nonlocal total
        if name in seen:
            raise CadError("E_MODEL_LOAD", "cyclic USD composition", _FIX)
        if name in layers:
            return layers[name].identifier
        if len(layers) >= 128 or len(seen) >= 32:
            raise CadError("E_TOO_LARGE", "USD exceeds 128 layers or 32 levels", "flatten the USD stage")
        suffix = PurePosixPath(name).suffix.lower()
        if suffix not in _LAYERS:
            raise CadError("E_MODEL_LOAD", "unsupported composition asset", _FIX)
        seen.add(name)
        if archive:
            item = archive.getinfo(name)
            total += item.file_size
            if total > _BYTES:
                raise CadError("E_TOO_LARGE", "USD scene exceeds 256 MiB", "reduce the geometry")
            with tempfile.TemporaryDirectory(prefix="cad-usd-") as work:
                tmp = Path(work) / ("stage" + suffix)
                tmp.write_bytes(archive.read(item))
                layer = Sdf.Layer.OpenAsAnonymous(str(tmp))
        else:
            local = (root / name).resolve()
            if not local.is_relative_to(root):
                raise CadError("E_PATH_OUTSIDE", "USD layer outside the input folder", _FIX)
            if not local.is_file():
                raise CadError("E_REF_NOT_FOUND", "referenced USD layer is missing", _FIX)
            total += local.stat().st_size
            if total > _BYTES:
                raise CadError("E_TOO_LARGE", "USD scene exceeds 256 MiB", "reduce the geometry")
            ctx.file_dep(local)
            layer = Sdf.Layer.OpenAsAnonymous(str(local))
        if not layer:
            raise CadError("E_MODEL_LOAD", "unreadable USD layer", _FIX)
        layers[name] = layer
        deps = set(layer.GetCompositionAssetDependencies())
        translated = {}
        for dep in sorted(deps):
            if any(c in dep for c in (":", "\\", "[", "]", "?", "#")) or dep.startswith("/"):
                raise CadError("E_PATH_OUTSIDE", "only local relative USD layers are supported", _FIX)
            child = posixpath.normpath(posixpath.join(posixpath.dirname(name), dep))
            if child == ".." or child.startswith("../"):
                raise CadError("E_PATH_OUTSIDE", "USD reference leaves the stage root", _FIX)
            translated[dep] = load(child)
        # Clear unrelated asset paths (textures and clips) before composition.
        UsdUtils.ModifyAssetPaths(layer, lambda p: translated.get(p, ""))
        if set(layer.GetCompositionAssetDependencies()) - set(translated.values()):
            raise CadError("E_PATH_OUTSIDE", "unresolved USD composition paths", _FIX)
        seen.remove(name)
        return layer.identifier

    load(first)
    stage = Usd.Stage.Open(layers[first], load=Usd.Stage.LoadAll)
    if not stage or stage.GetCompositionErrors():
        raise CadError("E_MODEL_LOAD", "USD composition failed", _FIX)
    return stage


def _triangulate(points, indices, counts, holes):
    import manifold3d as md

    if counts.ndim != 1 or indices.ndim != 1 or np.any(counts < 3) or int(counts.sum()) != len(indices):
        raise CadError("E_MODEL_LOAD", "invalid USD polygon sizes", _FIX)
    if not len(indices) or np.any(indices < 0) or np.any(indices >= len(points)):
        raise CadError("E_MODEL_LOAD", "invalid USD vertex index", _FIX)
    if np.max(counts) > 20000:
        raise CadError("E_TOO_LARGE", "USD polygon exceeds 20,000 vertices", "triangulate polygons first")
    if np.all(counts == 3) and not len(holes):
        return indices.reshape(-1, 3), np.arange(len(indices)).reshape(-1, 3), np.arange(len(counts))
    out = []
    rows = []
    offset = 0
    for i, count in enumerate(counts):
        loop = np.arange(offset, offset + count)
        offset += count
        if i in holes:
            continue
        if count == 3:
            triangles = [loop]
        else:
            poly = points[indices[loop]]
            normal = np.sum(np.cross(poly - poly[0], np.roll(poly, -1, axis=0) - poly[0]), axis=0)
            drop = int(np.argmax(abs(normal)))
            if abs(normal[drop]) < 1e-14:
                raise CadError("E_MODEL_LOAD", "degenerate USD polygon", _FIX)
            xy = poly[:, [(drop + 1) % 3, (drop + 2) % 3]].copy()
            if normal[drop] < 0:
                xy[:, 0] *= -1
            triangles = loop[np.asarray(md.triangulate([np.ascontiguousarray(xy)]), int)]
            if len(triangles) != count - 2:
                raise CadError("E_MODEL_LOAD", "failed to triangulate USD polygon", _FIX)
        out.extend(triangles)
        rows.extend([i] * len(triangles))
    corners = np.asarray(out, int).reshape(-1, 3)
    return indices[corners], corners, np.asarray(rows, int)


def _values(pv, time, triangles, corners, rows, width):
    arr = pv.ComputeFlattened(time) if pv else None
    if arr is None or not len(arr):
        return None
    values = np.asarray(arr, float).reshape(-1, width)
    mode = str(pv.GetInterpolation())
    if not np.isfinite(values).all():
        raise CadError("E_MODEL_LOAD", "non-finite USD attributes", _FIX)
    if mode == "constant":
        return np.tile(values[0], (triangles.size, 1))
    if mode == "uniform":
        return np.repeat(values[rows], 3, axis=0)
    if mode == "faceVarying":
        return values[corners.ravel()]
    if mode in ("vertex", "varying"):
        return values[triangles.ravel()]
    return None


def _geometry(prim, time, budget: int):
    from pxr import UsdGeom

    kind = prim.GetTypeName()
    if prim.IsA(UsdGeom.Mesh):
        mesh = UsdGeom.Mesh(prim)
        pts = np.asarray(mesh.GetPointsAttr().Get(time), float)
        indices = np.asarray(mesh.GetFaceVertexIndicesAttr().Get(time), dtype=np.int64)
        counts = np.asarray(mesh.GetFaceVertexCountsAttr().Get(time), dtype=np.int64)
        voids = set(mesh.GetHoleIndicesAttr().Get(time) or ())
        if len(pts.shape) != 2 or pts.shape[1] != 3 or not np.isfinite(pts).all():
            raise CadError("E_MODEL_LOAD", "invalid USD point array", _FIX)
        if int(indices.size - 2 * counts.size) > budget or len(pts) > 5_000_000:
            raise CadError("E_TOO_LARGE", "USD exceeds geometry budget", "reduce the number of faces or points")
        tris, corners, rows = _triangulate(pts, indices, counts, voids)
    else:
        import trimesh

        def value(key):
            v = float(prim.GetAttribute(key).Get(time))
            if not 0 < v < 1e10:
                raise CadError("E_MODEL_LOAD", f"invalid {kind} {key}", _FIX)
            return v

        if kind == "Cube":
            obj = trimesh.creation.box(extents=[value("size")] * 3)
        elif kind == "Sphere":
            obj = trimesh.creation.icosphere(subdivisions=3, radius=value("radius"))
        elif kind == "Plane":
            u, v = value("width") / 2, value("length") / 2
            obj = trimesh.Trimesh(
                vertices=[[-u, -v, 0], [u, -v, 0], [u, v, 0], [-u, v, 0]], faces=[[0, 1, 2], [0, 2, 3]], process=False
            )
        elif kind == "Cylinder":
            obj = trimesh.creation.cylinder(radius=value("radius"), height=value("height"), sections=96)
        elif kind == "Cone":
            h = value("height")
            obj = trimesh.creation.cone(radius=value("radius"), height=h, sections=96)
            obj.apply_translation((0, 0, -h / 2))
        elif kind == "Capsule":
            obj = trimesh.creation.capsule(radius=value("radius"), height=value("height"), count=[32, 48])
        else:
            return None
        pts = np.asarray(obj.vertices, float)
        if kind in ("Plane", "Cylinder", "Cone", "Capsule"):
            axis = prim.GetAttribute("axis").Get(time)
            if axis == "X":
                pts = pts[:, [2, 0, 1]]
            if axis == "Y":
                pts = pts[:, [1, 2, 0]]
        tris = np.asarray(obj.faces, int)
        corners = np.arange(tris.size).reshape(-1, 3)
        rows = np.arange(len(tris))
    if not len(tris):
        return None
    if len(tris) > budget:
        raise CadError("E_TOO_LARGE", "USD exceeds geometry budget", "reduce the number of faces")
    primvars = UsdGeom.PrimvarsAPI(prim)
    attrs = {}
    for name, key, width in (("displayColor", "color", 3), ("st", "uv", 2)):
        values = _values(primvars.GetPrimvar(name), time, tris, corners, rows, width)
        if values is not None:
            attrs[key] = values
    if "color" in attrs:
        alpha = _values(primvars.GetPrimvar("displayOpacity"), time, tris, corners, rows, 1)
        attrs["color"] = np.column_stack([attrs["color"], np.ones(tris.size) if alpha is None else alpha])
    return pts, tris, attrs


def _put_right(
    ctx: Ctx,
    name: str,
    vertices: list[np.ndarray],
    triangles: list[np.ndarray],
    attrs: list[dict],
    closed: list[int],
    *,
    turn: bool,
) -> float | None:
    """The volume of the material in the closed prims, None when there are none. Their bodies that are inside out are
    turned round, with the values at their corners (turn=False: they are only named)."""
    from cad_for_ai.kernel.bodies import judge_arrays, warn_faults

    if not closed:
        return None
    found, turned = judge_arrays(np.vstack(vertices), np.vstack([triangles[i] for i in closed]), ctx=ctx)
    ends = np.cumsum([len(triangles[i]) for i in closed])[:-1]
    for i, rows in zip(closed, np.split(turned, ends)):
        if turn and rows.any():
            triangles[i][rows] = triangles[i][rows][:, ::-1]
            for key, values in attrs[i].items():
                corners = np.array(values).reshape(len(rows), 3, -1)
                corners[rows] = corners[rows][:, ::-1]
                attrs[i][key] = corners.reshape(3 * len(rows), -1)
    warn_faults(found, name, ctx=ctx, solid=False, turned=turn)
    return found.volume_mm3


def _scene(
    ctx: Ctx, path: Path, units: str | None, feature: str, time_code: float | None, *, put_right: bool, turn: bool
):
    from pxr import Usd, UsdGeom

    from cad_for_ai.kernel.bodies import judge_arrays

    if path.stat().st_size > _BYTES:
        raise CadError("E_TOO_LARGE", "USD file exceeds 256 MiB", "reduce or split the stage")
    if path.suffix.lower() == ".usdz":
        with zipfile.ZipFile(path) as archive:
            stage = _stage(path, ctx, archive)
    else:
        stage = _stage(path, ctx, None)
    original_scale = float(UsdGeom.GetStageMetersPerUnit(stage)) * 1000
    scale = original_scale if units is None else _UNITS[units]
    if not math.isfinite(scale) or scale <= 0:
        raise CadError("E_PARAM_RANGE", "invalid stage scale", "specify units explicitly", param="units")
    if units is not None and UsdGeom.StageHasAuthoredMetersPerUnit(stage) and not math.isclose(scale, original_scale):
        ctx.warn("W_UNITS_ASSUMED", f"{units} overrides USD stage scale {original_scale:g} mm/unit. Verify dimensions.")
    up = str(UsdGeom.GetStageUpAxis(stage))
    if up not in ("Y", "Z"):
        raise CadError("E_MODEL_LOAD", "USD up axis must be Y or Z", _FIX)
    time = Usd.TimeCode(time_code) if time_code is not None else Usd.TimeCode(float(stage.GetStartTimeCode()))
    cache = UsdGeom.XformCache(time)
    vertices = []
    triangles = []
    labels = []
    attrs = []
    parts = []
    nodes = []
    names = NameTable()
    offset = 0
    count = 0
    budget = min(ctx.settings.max_tris, 5_000_000)
    omitted = set()
    subdivision = False
    for rank, prim in enumerate(stage.Traverse(Usd.TraverseInstanceProxies())):
        if rank % 100 == 0:
            ctx.check_cancel()
        if rank >= 100000 or len(parts) >= 20000:
            raise CadError("E_TOO_LARGE", "USD scene contains too many nodes", "split the stage")
        if (
            not prim.IsA(UsdGeom.Imageable)
            or UsdGeom.Imageable(prim).ComputeVisibility(time) == UsdGeom.Tokens.invisible
        ):
            continue
        model = _geometry(prim, time, budget - count)
        if model is None:
            if prim.IsA(UsdGeom.Gprim) or prim.GetTypeName() == "PointInstancer":
                omitted.add(prim.GetTypeName())
            continue
        if prim.IsA(UsdGeom.Mesh) and UsdGeom.Mesh(prim).GetSubdivisionSchemeAttr().Get(time) not in ("none", None):
            subdivision = True
        v, t, fields = model
        xf = np.asarray(cache.GetLocalToWorldTransform(prim), dtype=float)
        if not np.all(np.isfinite(xf)) or not np.allclose(xf[:, 3], [0, 0, 0, 1]):
            raise CadError("E_MODEL_LOAD", "expected a finite affine USD placement", _FIX)
        coords = (v @ xf[:3, :3] + xf[3, :3]) * scale
        if up == "Y":
            coords = coords[:, [0, 2, 1]] * [1, -1, 1]
        orientation = prim.GetAttribute("orientation").Get(time)
        if (orientation == "leftHanded") != (np.linalg.det(xf[:3, :3]) < 0):
            t = t[:, ::-1]
            fields = {k: a.reshape(len(t), 3, -1)[:, ::-1].reshape(len(t) * 3, -1) for k, a in fields.items()}
        local = SurfaceModel(verts=coords, tris=t)
        stats = local.stats()
        closed = stats["watertight"] and stats["oriented"] and not stats["degenerate_tris"]
        volume = None
        if closed:
            try:
                volume = judge_arrays(coords, t, ctx=ctx)[0].volume_mm3
            except CadError:
                closed = False
        label = len(parts) + 1
        ref = f"{feature}.prim[{label - 1}]"
        names.add(ref, [label])
        full = prim.GetPath().pathString
        nodes.append({"name": full, "matrix": np.eye(4).tolist(), "tris": [count, count + len(t)]})
        parts.append([full, prim.GetTypeName(), ref, len(t), closed, volume])
        vertices.append(coords)
        triangles.append(t + offset)
        labels.append(np.full(len(t), label, dtype=np.uint32))
        attrs.append(fields)
        offset += len(coords)
        count += len(t)
    if not parts:
        raise CadError("E_GEOM_EMPTY", "no supported visible USD primitives", _FIX)
    if omitted:
        ctx.warn(
            "W_ATTRIBUTES_LOST",
            "skipped unsupported USD geometry: " + ", ".join(sorted(omitted)[:4]),
            lost=sorted(omitted),
        )
    if subdivision:
        ctx.warn(
            "W_ESTIMATE",
            "USD subdivision meshes use the stored polygon cage. Export evaluated surfaces for measurements.",
        )
    total = None
    if put_right:
        solid = [i for i, part in enumerate(parts) if part[4]]
        total = _put_right(ctx, path.name, vertices, triangles, attrs, solid, turn=turn)
    data = {}
    for key, width in (("uv", 2), ("color", 4)):
        if any(key in fields for fields in attrs):
            values = []
            for fields, tri in zip(attrs, triangles, strict=True):
                if key in fields:
                    values.append(fields[key])
                else:
                    values.append(np.full((tri.size, width), 0.0 if key == "uv" else 1.0))
            data[key] = np.vstack(values)
    meta = {
        "format": "usd",
        "source": path.name,
        "units_source": "override"
        if units
        else "file"
        if UsdGeom.StageHasAuthoredMetersPerUnit(stage)
        else "usd_default",
        "scale_applied": scale,
        "up_axis": up,
        "time_code": time.GetValue(),
        "prims": parts,
        "volume_mm3": total,
    }
    if meta["units_source"] == "usd_default":
        ctx.warn("W_UNITS_ASSUMED", "unmarked USD stage uses the OpenUSD centimetre fallback. Verify the size.")
    return SurfaceModel(
        verts=np.vstack(vertices),
        tris=np.vstack(triangles),
        labels=np.concatenate(labels),
        names=names,
        attrs=data,
        nodes=tuple(nodes),
        meta=meta,
    )


@reader("usd", exts=(".usd", ".usda", ".usdc", ".usdz"), produces=("surface",), units="file")
def read_usd(
    path: Path, *, units: str | None = None, ctx: Ctx, feature: str = "usd", time_code: float | None = None, **opts: Any
) -> SurfaceModel:
    """Static visible meshes and primitive shapes with scene transforms applied."""
    ctx.require("usd")
    if units is not None and units not in _UNITS:
        raise CadError(
            "E_PARAM_RANGE", "unknown unit override", "use mm, cm, m, in or ft", param="units", allowed=list(_UNITS)
        )
    if not path.is_file():
        raise CadError("E_REF_NOT_FOUND", "USD stage is missing", "check path", param="path")
    try:
        # what makes a solid of the scene afterwards puts its bodies right itself, and says so
        kind = opts.get("as_kind")
        solid = kind == "mesh" or bool(opts.get("heal"))
        return _scene(ctx, path, units, feature, time_code, put_right=not solid, turn=kind != "surface")
    except CadError:
        raise
    except ImportError as err:
        raise CadError("E_DEP_MISSING", "OpenUSD bindings are not available", 'pip install "cad-for-ai[usd]"') from err
    except Exception as err:
        raise CadError("E_MODEL_LOAD", f"invalid USD stage ({type(err).__name__})", _FIX, param="path") from err
