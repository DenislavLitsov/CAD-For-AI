"""Named surface materials, texture transfer and discrete presentation meshes."""

from __future__ import annotations

import io
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result
from cad_for_ai.kernel.mesh import Material
from cad_for_ai.kernel.surface import SurfaceModel
from cad_for_ai.kernel.textures import store_texture


def _texture(data: bytes):
    from PIL import Image

    try:
        with Image.open(io.BytesIO(data), formats=["PNG", "JPEG"]) as image:
            if image.width * image.height > 16_777_216:
                raise CadError("E_TOO_LARGE", "texture exceeds 16 megapixels", "resize the source image")
            return image.convert("RGBA")
    except (OSError, ValueError, Image.DecompressionBombError) as err:
        raise CadError("E_PARAM_TYPE", "unreadable texture", "provide a PNG or JPEG image") from err


def _png(image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def _factor(v: Any) -> float:
    if type(v) not in (int, float) or not 0 <= v <= 1:
        raise CadError(
            "E_PARAM_RANGE", "invalid material factor", "use numeric values from zero to one", param="palette"
        )
    return float(v)


def _material(ctx: Ctx, name: str, entry: Any, original: Material | None) -> Material:
    from PIL import ImageColor

    if entry is None and original:
        return original
    if isinstance(entry, (str, list, tuple)):
        entry = {"base_color": entry}
    if entry is None:
        entry = {}
    if not isinstance(entry, dict) or set(entry) - {"base_color", "metallic", "roughness", "texture"}:
        raise CadError(
            "E_PARAM_TYPE",
            "invalid material definition",
            "use base_color, metallic, roughness or texture",
            param="palette",
        )
    base = original or Material(name)
    texture = base.texture
    if "texture" in entry:
        path = entry["texture"]
        if not isinstance(path, str):
            raise CadError("E_PARAM_TYPE", "invalid texture path", "supply a workspace path", param="palette")
        file = ctx.workspace.path_in(path)
        if not file.is_file():
            raise CadError("E_REF_NOT_FOUND", "texture missing", "choose a local PNG or JPEG", param="palette")
        if file.stat().st_size > 64 * 1024**2:
            raise CadError("E_TOO_LARGE", "large texture file", "use an image under 64 MiB")
        ctx.file_dep(file)
        texture = store_texture(ctx, _png(_texture(file.read_bytes())), "png")
    color = entry.get("base_color")
    if color is None:
        key = name.lower().removeprefix("paint_")
        color = (1.0, 1.0, 1.0, 1.0) if texture and not original else base.base_color
        if original is None and not texture and key in ImageColor.colormap:
            color = key
    if isinstance(color, str):
        try:
            color = tuple(c / 255 for c in ImageColor.getcolor(color, "RGBA"))
        except (ValueError, TypeError) as err:
            raise CadError("E_PARAM_RANGE", "unknown color", "use a CSS color or #RRGGBB", param="palette") from err
    if not isinstance(color, (list, tuple)) or len(color) not in (3, 4):
        raise CadError("E_PARAM_TYPE", "invalid material color", "supply three or four components", param="palette")
    rgba = tuple(_factor(v) for v in color)
    if len(rgba) == 3:
        rgba += (1.0,)
    return Material(
        name,
        rgba,
        texture,
        _factor(entry.get("metallic", base.metallic)),
        _factor(entry.get("roughness", base.roughness)),
    )


def materials(ctx: Ctx, ref: Any, assign: dict, palette: dict) -> Result:
    if not assign or len(assign) > 1024:
        raise CadError("E_PARAM_RANGE", "invalid assignment count", "select 1 to 1024 face groups", param="assign")
    if set(palette) - set(assign.values()):
        raise CadError(
            "E_PARAM_CONFLICT", "unused palette entry", "include every defined material in assign", param="palette"
        )
    source = ctx.load(ref)
    surf = ctx.load(source, "surface")
    names = surf.names.copy()
    mats = list(surf.materials)
    indices = {m.name: i for i, m in enumerate(mats)}
    mapping = {}
    for selector, name in assign.items():
        if not name.strip() or len(name) > 120 or not name.isprintable():
            raise CadError(
                "E_PARAM_RANGE", "invalid material name", "use 1 to 120 printable characters", param="assign"
            )
        if selector == "all":
            labels = list(map(int, np.unique(surf.labels)))
        else:
            selection = ctx.entities(selector, source)
            if selection.kind != "face" or (
                selection.model is not source and selection.model.version_hash() != source.version_hash()
            ):
                raise CadError(
                    "E_PARAM_TYPE",
                    "only faces of this revision can be painted",
                    "use named faces or tags",
                    param="assign",
                )
            labels = [idx + int(source.kind == "brep") for idx in selection.ids]
        if not labels or not np.isin(surf.labels, labels).any():
            raise CadError(
                "E_REF_NOT_FOUND", "no triangles in the selected region", "check model.faces", param="assign"
            )
        for label in labels:
            if label in mapping and mapping[label] != name:
                raise CadError(
                    "E_PARAM_CONFLICT",
                    "more than one material on the same label",
                    "use disjoint assignments or paint in separate operations",
                    param="assign",
                )
            mapping[label] = name
    for name in sorted(set(mapping.values())):
        previous = indices.get(name)
        mat = _material(ctx, name, palette.get(name), mats[previous] if previous is not None else None)
        if mat.texture and "uv" not in surf.attrs:
            raise CadError(
                "E_PARAM_MISSING",
                "surface has no UV coordinates",
                "run asset.uv_unwrap before assigning a texture",
                param="model",
            )
        if previous is not None:
            mats[previous] = mat
        else:
            indices[name] = len(mats)
            mats.append(mat)
    for label, name in mapping.items():
        names.set_material([label], indices[name])
    assigned = int(np.isin(surf.labels, list(mapping)).sum())
    out = surf.evolve(names=names, materials=tuple(mats))
    rows = [
        [key, indices[key], int(np.isin(surf.labels, [k for k, v in mapping.items() if v == key]).sum())]
        for key in sorted(set(mapping.values()))
    ]
    return Result(
        models={"out": out},
        data={
            "materials": len(mats),
            "tris_assigned": assigned,
            "assigned": {"cols": ["name", "material", "tris"], "rows": rows},
        },
        method="analytic",
    )


def lod(ctx: Ctx, ref: Any, ratios: list[float]) -> Result:
    if not 1 <= len(ratios) <= 12 or any(not 0 < x <= 1 for x in ratios):
        raise CadError("E_PARAM_RANGE", "invalid LOD list", "give 1 to 12 triangle ratios in (0,1]", param="ratios")
    surf = ctx.load(ref, "surface")
    before = len(surf.tris)
    if not before:
        raise CadError("E_GEOM_EMPTY", "empty input", "use a surface with triangles")
    if before * len(ratios) > 6_000_000:
        raise CadError("E_TOO_LARGE", "level series too large", "use a smaller surface or fewer levels")
    # Not every selector can be read on an open surface: the tags follow from the input when the levels are done.
    bare = surf.evolve(tags={}, intents=())
    models = {}
    rows = []
    spacing = 0.0
    for i, ratio in enumerate(ratios):
        ctx.progress(i / len(ratios), f"simplifying level {i}")
        target = round(before * ratio)
        if ratio == 1 or target == before:
            out = surf
            error = 0.0
        else:
            if target < 4:
                raise CadError(
                    "E_PARAM_RANGE",
                    "a level requests fewer than four triangles",
                    "raise the triangle ratio",
                    param="ratios",
                )
            measured = ctx.call("mesh.decimate", model=bare, target_tris=target)
            out = measured.models["out"]
            error = measured.data["hausdorff_mm"]
            spacing = max(spacing, measured.accuracy.get("abs_mm", 0.0))
        key = f"lod{i}"
        models[key] = out
        rows.append([ratio, len(out.tris), float(error), key, len(out.tris) / before])
    return Result(
        models=models,
        data={"levels": {"cols": ["ratio", "tris", "hausdorff_mm", "role", "actual_ratio"], "rows": rows}},
        method="sampled",
        accuracy={"abs_mm": spacing},
        summary=f"{len(rows)} levels, {before} input triangles",
    )


def _tri_values(surf: SurfaceModel, key: str) -> np.ndarray:
    values = surf.attrs[key]
    return values[surf.tris] if len(values) == len(surf.verts) else values.reshape(len(surf.tris), 3, -1)


def _raster(ctx: Ctx, uv: np.ndarray, size: int) -> tuple[np.ndarray, int, int]:
    # Rasterize pixel centres. Bounded strips keep very large triangles cheap
    # in memory. An imported shared texture may intentionally stack islands.
    owner = np.full((size, size), -1, dtype=np.int32)
    overlap = np.zeros((size, size), bool)
    ignored = 0
    coords = uv.copy() * size
    coords[:, :, 1] = size - coords[:, :, 1]
    lo = np.maximum(0, np.ceil(coords.min(axis=1) - 0.5)).astype(int)
    hi = np.minimum(size, np.floor(coords.max(axis=1) + 0.5)).astype(int)
    if np.prod(np.maximum(hi - lo, 0), axis=1).sum() > 150_000_000:
        raise CadError("E_TOO_LARGE", "too much overlapping UV work", "reduce size_px or unwrap the surface")
    for idx, ((x, y), (u, v), tri) in enumerate(zip(lo, hi, coords, strict=True)):
        if idx % 1000 == 0:
            ctx.progress(0.35 * idx / len(uv), f"rasterizing triangle {idx + 1}")
        a, b, c = tri
        e, f = b - a, c - a
        det = e[0] * f[1] - e[1] * f[0]
        if abs(det) < 1e-14:
            ignored += 1
            continue
        if x >= u or y >= v:
            continue
        du = np.arange(x, u, dtype=float)[None, :] + 0.5 - a[0]
        for j in range(y, v, 64):
            end = min(j + 64, v)
            dv = np.arange(j, end, dtype=float)[:, None] + 0.5 - a[1]
            s = (du * f[1] - dv * f[0]) / det
            t = (dv * e[0] - du * e[1]) / det
            include = (s >= -1e-10) & (t >= -1e-10) & (s + t <= 1 + 1e-10)
            here = owner[j:end, x:u]
            overlap[j:end, x:u] |= (here >= 0) & (s > 1e-9) & (t > 1e-9) & (s + t < 1 - 1e-9)
            here[include & (here < 0)] = idx
    if not (owner >= 0).any():
        raise CadError("E_GEOM_EMPTY", "no pixel centres inside the UVs", "unwrap UVs or increase size_px")
    return owner, int(overlap.sum()), ignored


def _weights(tri: np.ndarray, points: np.ndarray) -> np.ndarray:
    # Works for local two-dimensional UV and three-dimensional closest points.
    a, b, c = tri.transpose(1, 0, 2)
    u, v, q = b - a, c - a, points - a
    uu = np.sum(u * u, axis=1)
    vv = np.sum(v * v, axis=1)
    uv = np.sum(u * v, axis=1)
    uq = np.sum(u * q, axis=1)
    vq = np.sum(v * q, axis=1)
    det = uu * vv - uv * uv
    if np.any(det <= 0):
        raise CadError(
            "E_MODEL_INVALID", "degenerate source or UV triangle", "remove slivers or unwrap the surface again"
        )
    s = (vv * uq - uv * vq) / det
    t = (uu * vq - uv * uq) / det
    return np.column_stack((1 - s - t, s, t))


def _colors(ctx: Ctx, surf: SurfaceModel):
    from cad_for_ai.kernel.textures import load_texture

    default = (1.0, 1.0, 1.0, 1.0) if "color" in surf.attrs else Material("default").base_color
    tint = np.tile(default, (len(surf.tris), 1))
    images = {}
    cache = {}
    total = 0
    for label in np.unique(surf.labels):
        idx = surf.names.material(int(label))
        if idx is None:
            continue
        if not 0 <= idx < len(surf.materials):
            raise CadError("E_MODEL_INVALID", "missing material index", "assign valid materials")
        mat = surf.materials[idx]
        tint[surf.labels == label] = mat.base_color
        if mat.texture:
            if mat.texture in cache:
                images[int(label)] = cache[mat.texture]
                continue
            stored = load_texture(ctx, mat.texture)
            if stored is None or "uv" not in surf.attrs:
                raise CadError(
                    "E_REF_NOT_FOUND",
                    "a source texture or its UV mapping is missing",
                    "import the complete source asset",
                )
            image = np.asarray(_texture(stored[0]), dtype=np.uint8)
            total += image.nbytes
            if total > 128 * 1024**2:
                raise CadError("E_TOO_LARGE", "source textures exceed 128 MiB", "reduce the texture resolutions")
            images[int(label)] = cache[mat.texture] = image
    return tint, images


def bake(ctx: Ctx, model: Any, source: Any, size: int) -> Result:
    from PIL import Image

    from cad_for_ai.lib.meshops.decimate import MeshDistance

    if not 4 <= size <= 4096:
        raise CadError("E_PARAM_RANGE", "invalid texture size", "use 4 to 4096 pixels per side", param="size_px")
    surf = ctx.load(model, "surface")
    original = ctx.load(source, "surface")
    if "uv" not in surf.attrs:
        raise CadError("E_PARAM_MISSING", "surface has no UV channels", "run asset.uv_unwrap first", param="model")
    if not len(surf.tris) or not len(original.tris):
        raise CadError("E_GEOM_EMPTY", "empty source or target", "use two nonempty models")
    uv = _tri_values(surf, "uv")
    if uv.shape[-1] != 2 or not np.isfinite(uv).all() or uv.min() < -1e-8 or uv.max() > 1 + 1e-8:
        raise CadError("E_PARAM_RANGE", "target UVs outside the unit square", "unwrap the surface in a single tile")
    owner, stacked, ignored = _raster(ctx, uv, size)
    tint, images = _colors(ctx, original)
    vertex_colors = _tri_values(original, "color") if "color" in original.attrs else None
    if vertex_colors is not None and vertex_colors.shape[-1] not in (3, 4):
        raise CadError("E_MODEL_INVALID", "invalid color channels", "supply RGB or RGBA")
    source_uv = _tri_values(original, "uv") if images else None
    equal = np.array_equal(surf.verts, original.verts) and np.array_equal(surf.tris, original.tris)
    constant = vertex_colors is None and not images and np.all(tint == tint[0])
    index = None if equal or constant else MeshDistance(original.verts, original.tris)
    rgba = np.zeros((size, size, 4), dtype=np.uint8)
    maximum = 0.0
    if constant:
        rgba[owner >= 0] = np.round(np.clip(tint[0], 0, 1) * 255).astype(np.uint8)
    else:
        for start in range(0, size, max(1, 32768 // size)):
            ctx.progress(0.35 + 0.63 * start / size, "sampling source color")
            yy, xx = np.nonzero(owner[start : start + max(1, 32768 // size)] >= 0)
            if not len(yy):
                continue
            yy += start
            ids = owner[yy, xx]
            texels = np.column_stack(((xx + 0.5) / size, 1 - (yy + 0.5) / size))
            weights = _weights(uv[ids], texels)
            if index is not None:
                xyz = np.einsum("ni,nij->nj", weights, surf.verts[surf.tris[ids]])
                dist, ids, near = index.query(xyz, exact=True)
                maximum = max(maximum, float(dist.max()))
                weights = _weights(original.verts[original.tris[ids]], near)
            color = tint[ids]
            if vertex_colors is not None:
                interp = np.einsum("ni,nij->nj", weights, vertex_colors[ids])
                color[:, : interp.shape[1]] *= interp
            if images:
                st = np.einsum("ni,nij->nj", weights, source_uv[ids])
                for label in np.unique(original.labels[ids]):
                    if label not in images:
                        continue
                    image = images[label]
                    mask = original.labels[ids] == label
                    h, w = image.shape[:2]
                    tx, ty = np.clip(st[mask], 0, 1).T
                    color[mask] *= (
                        image[np.minimum(h - 1, ((1 - ty) * h).astype(int)), np.minimum(w - 1, (tx * w).astype(int))]
                        / 255.0
                    )
            rgba[yy, xx] = np.round(np.clip(color, 0, 1) * 255).astype(np.uint8)
    used = owner >= 0
    colors = len(np.unique(rgba.view("<u4").reshape(size, size)[used]))
    if (stacked and not constant) or ignored:
        ctx.warn("W_ESTIMATE", "stacked UVs use the first triangle. Degenerate UVs cannot contribute texels.")
    data = {
        "colors": colors,
        "coverage_ratio": float(used.mean()),
        "overlapping_texels": stacked,
        "ignored_tris": ignored,
        "transfer_mm": None if constant else maximum,
    }
    return Result(
        data=data,
        files={"texture": ctx.artifact("baked", _png(Image.fromarray(rgba)), "png")},
        method="sampled",
        verdict="warn" if (stacked and not constant) or ignored else None,
        accuracy={"pixel_ratio": 1 / size},
    )
