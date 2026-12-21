"""Render-asset operations and surface fixtures."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.extensions import fixture
from cad_for_ai.core.op import Case, Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef, Ratio, SurfaceIn

_ICOSAHEDRON_FACES = (
    (0, 11, 5),
    (0, 5, 1),
    (0, 1, 7),
    (0, 7, 10),
    (0, 10, 11),
    (1, 5, 9),
    (5, 11, 4),
    (11, 10, 2),
    (10, 7, 6),
    (7, 1, 8),
    (3, 9, 4),
    (3, 4, 2),
    (3, 2, 6),
    (3, 6, 8),
    (3, 8, 9),
    (4, 9, 5),
    (2, 4, 11),
    (6, 2, 10),
    (8, 6, 7),
    (9, 8, 1),
)


def _subdivide(verts: list, faces: list[tuple[int, int, int]]) -> list[tuple[int, int, int]]:
    """Split every triangle into 4 at its edge midpoints pushed onto the unit sphere (appends to verts)."""
    import numpy as np

    middle: dict[tuple[int, int], int] = {}

    def mid(i: int, j: int) -> int:
        key = (min(i, j), max(i, j))
        if key not in middle:
            m = verts[i] + verts[j]
            verts.append(m / np.linalg.norm(m))
            middle[key] = len(verts) - 1
        return middle[key]

    split: list[tuple[int, int, int]] = []
    for a, b, c in faces:
        ab, bc, ca = mid(a, b), mid(b, c), mid(c, a)
        split += [(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)]
    return split


@fixture("icosphere", kernels=("mesh",))
def _icosphere(kernel: str, k: int = 5, r_mm: float = 10) -> tuple[object, dict[str, float]]:
    """An icosahedron whose triangles are split into 4, k times, with the vertices pushed onto the sphere r
    (icosphere.surface): 20 x 4^k triangles, 10 x 4^k + 2 vertices."""
    import numpy as np

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable

    levels, r = int(k), float(r_mm)
    if not 0 <= levels <= 7 or r <= 0:
        raise CadError("E_PARAM_RANGE", "icosphere needs 0 <= k <= 7 and r_mm > 0", "pass k in 0..7")
    p = (1.0 + 5.0**0.5) / 2.0
    corners = [(-1, p, 0), (1, p, 0), (-1, -p, 0), (1, -p, 0), (0, -1, p), (0, 1, p), (0, -1, -p), (0, 1, -p)]
    corners += [(p, 0, -1), (p, 0, 1), (-p, 0, -1), (-p, 0, 1)]
    verts = [np.asarray(c, dtype=np.float64) / np.linalg.norm(c) for c in corners]
    faces = list(_ICOSAHEDRON_FACES)
    for _ in range(levels):
        faces = _subdivide(verts, faces)
    tris = np.asarray(faces, dtype=np.int64)
    model = MeshModel.from_arrays(
        np.asarray(verts) * r,
        tris,
        np.ones(len(tris), dtype=np.uint32),
        NameTable({1: "icosphere.surface"}),
        feature="icosphere",
    )
    return model, {"tris": float(20 * 4**levels), "faces": 1.0}


_CUBE_FACES = (
    ("top", ((0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1))),
    ("bottom", ((0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 0, 0))),
    ("side[+x]", ((1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1))),
    ("side[-x]", ((0, 0, 0), (0, 0, 1), (0, 1, 1), (0, 1, 0))),
    ("side[+y]", ((0, 1, 0), (0, 1, 1), (1, 1, 1), (1, 1, 0))),
    ("side[-y]", ((0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1))),
)


@fixture("uv_cube", kernels=("mesh",))
def _uv_cube(kernel: str, size_mm: float = 10) -> tuple[object, dict[str, float]]:
    """A cube of edge s centred on the z axis and resting on z = 0 (cube.top, cube.side[+x], ...) whose faces each
    carry the unit square of UV coordinates (property channels u, v): V = s^3, A = 6 s^2, 12 triangles."""
    import numpy as np

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable

    s = float(size_mm)
    if s <= 0:
        raise CadError("E_PARAM_RANGE", "uv_cube needs size_mm > 0", "pass a positive size")
    verts, tris, labels, uv, names = [], [], [], [], {}
    for i, (role, quad) in enumerate(_CUBE_FACES, 1):
        base = len(verts)
        verts += [((x - 0.5) * s, (y - 0.5) * s, z * s) for x, y, z in quad]
        uv += [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
        tris += [(base, base + 1, base + 2), (base, base + 2, base + 3)]
        labels += [i, i]
        names[i] = f"cube.{role}"
    model = MeshModel.from_arrays(
        np.asarray(verts, dtype=np.float64),
        np.asarray(tris, dtype=np.int64),
        np.asarray(labels, dtype=np.uint32),
        NameTable(names),
        feature="cube",
        props=np.asarray(uv, dtype=np.float64),
        prop_names=("u", "v"),
    )
    return model, {"volume_mm3": s**3, "area_mm2": 6 * s * s, "tris": 12.0, "faces": 6.0}


@op(
    "asset.uv_unwrap",
    version="1.0.0",
    produces="surface",
    returns={
        "coverage_ratio": Metric("ratio", "UV area fraction"),
        "atlas_scale_mm": Metric("mm", "unscaled atlas side"),
        "padding_ratio": Metric("ratio", "actual edge margin after normalization"),
        "islands": Metric("count", "UV islands (charts)", priority=0),
        "stretch_ratio": Metric("ratio", "largest relative area stretch of a triangle in UV space"),
    },
    acceptance=[
        Case(
            params={"model": "fixture:cube", "max_stretch_ratio": 0.1},
            expect={"islands": (6, 0.0), "stretch_ratio": (0.0, 1e-9)},
            derivation="every face of a cube is planar: one undistorted island per face, 6 islands, stretch 0",
        )
    ],
    stability="stable",
    cost="heavy",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_MISSING",
        "E_PARAM_CONFLICT",
        "E_MODEL_INVALID",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "E_KERNEL_MISMATCH",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_PATH_OUTSIDE",
        "W_ESTIMATE",
        "W_ATTRIBUTES_LOST",
    ],
    keywords=["UV mapping", "unwrapping", "texture atlas", "UV islands"],
    validated_by=["tests/ops/asset/test_assets.py::test_uv_unwrap", "tests/ops/asset/test_assets.py::test_invalid"],
    accepts=("mesh", "surface", "brep"),
    mem_mb=1600,
)
def uv_unwrap(
    ctx: Ctx,
    model: SurfaceIn,
    max_stretch_ratio: Ratio = 0.1,
    padding_ratio: Ratio = 0.002,
) -> Result:
    """Unwrap a surface into UV islands with bounded stretch.

    Args:
        model: the surface or mesh.
        max_stretch_ratio: largest allowed area stretch before an island is split.
        padding_ratio: island margin relative to the square root of surface area.

    Notes:
        Produces per-corner u and v channels. Each island is scaled to preserve area before packing.
        Stretch is the maximum relative change of triangle area within its island. Check coverage_ratio.
    """
    from cad_for_ai.lib.meshops.uv import unwrap as make

    return make(ctx, ctx.load(model, "surface"), max_stretch_ratio, padding_ratio)


@op(
    "asset.lod",
    version="1.0.0",
    produces="surface",
    returns={"levels": Metric("table", "one row per level: ratio, tris, hausdorff_mm", shape="table", priority=0)},
    acceptance=[
        Case(
            params={"model": "fixture:icosphere:k=5,r_mm=10", "ratios": [1.0, 0.5, 0.25]},
            expect={"levels[0].tris": (20480, 0.01), "levels[1].tris": (10240, 0.01), "levels[2].tris": (5120, 0.01)},
            derivation="a 20480-triangle sphere at ratios 1, 0.5, 0.25: ratio x 20480 triangles +- 1 %",
        )
    ],
    stability="stable",
    cost="heavy",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_MISSING",
        "E_PARAM_CONFLICT",
        "E_MODEL_INVALID",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "E_KERNEL_MISMATCH",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_PATH_OUTSIDE",
        "W_ESTIMATE",
        "W_ATTRIBUTES_LOST",
    ],
    keywords=["LOD", "levels of detail", "mesh reduction", "simplify assets", "decimation"],
    validated_by=["tests/ops/asset/test_assets.py::test_lod", "tests/ops/asset/test_assets.py::test_invalid"],
    accepts=("mesh", "surface", "brep"),
    mem_mb=1600,
)
def lod(ctx: Ctx, model: SurfaceIn, ratios: list[float]) -> Result:
    """Levels of detail of a surface: one decimated copy per triangle ratio, with its deviation.

    Args:
        model: the surface or mesh.
        ratios: triangle-count ratios of the levels (1.0 keeps the input).

    Notes:
        Produces models.lod0, models.lod1 and so on in the order of the requested ratios.
        Every level is measured against the original. Hausdorff distances are sampled estimates.
    """
    from cad_for_ai.lib.meshops.assets import lod as make

    return make(ctx, model, ratios)


@op(
    "asset.texture_bake",
    version="1.0.0",
    examples=[
        Example(
            {"model": "fixture:uv_cube:size_mm=10", "source": "fixture:cube", "size_px": 256},
            expect={"colors": (1, 0), "coverage_ratio": (1.0, 0)},
            note="Every pixel centre lies inside a square UV face. A uniform source gives one color.",
        )
    ],
    returns={
        "transfer_mm": Metric("mm", "maximum distance to a sampled source point, null for uniform color"),
        "overlapping_texels": Metric("count", "pixels in overlapping triangle interiors"),
        "ignored_tris": Metric("count", "degenerate texture triangles"),
        "coverage_ratio": Metric("ratio", "fraction of texels inside a UV island", priority=0),
        "colors": Metric("count", "distinct colours in the baked texture"),
    },
    acceptance=[
        Case(
            params={"model": "fixture:uv_cube:size_mm=10", "source": "fixture:cube", "size_px": 256},
            expect={"colors": (1, 0.0), "coverage_ratio": (0.95, 0.05 / 0.95)},  # coverage in [0.9, 1.0]
            derivation="a constant-colour source baked on unit UVs: one colour, coverage in [0.9, 1.0]",
        )
    ],
    stability="stable",
    cost="heavy",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_MISSING",
        "E_PARAM_CONFLICT",
        "E_MODEL_INVALID",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "E_KERNEL_MISMATCH",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_PATH_OUTSIDE",
        "W_ESTIMATE",
        "W_ATTRIBUTES_LOST",
    ],
    keywords=["bake texture", "PNG", "vertex colors", "color map"],
    validated_by=["tests/ops/asset/test_assets.py::test_texture_bake", "tests/ops/asset/test_assets.py::test_invalid"],
    accepts=("mesh", "surface", "brep"),
    mem_mb=1400,
    cacheable=False,
)
def texture_bake(ctx: Ctx, model: SurfaceIn, source: ModelRef, size_px: int = 1024) -> Result:
    """Bake the colours of a source model into a texture on the target's UVs.

    Args:
        model: the target with u, v property channels.
        source: the model whose colours (or default colour) are baked.
        size_px: texture edge in pixels.

    Notes:
        Samples nearest source triangles in model coordinates and returns files.texture as an RGBA PNG.
        Outside texels are transparent. With stacked UVs the first triangle wins. Check overlapping_texels.
    """
    from cad_for_ai.lib.meshops.assets import bake as make

    return make(ctx, model, source, size_px)


@op(
    "asset.materials",
    version="1.0.0",
    produces="surface",
    returns={
        "assigned": Metric("table", "assigned material names, indices and triangle counts", shape="table"),
        "materials": Metric("count", "materials in the model", priority=0),
        "tris_assigned": Metric("count", "triangles that received a material"),
    },
    acceptance=[
        Case(
            params={"model": "fixture:cube", "assign": {"cube.top": "paint_red"}},
            expect={"materials": (1, 0.0), "tris_assigned": (2, 0.0)},
            derivation="one material on the label group cube.top: a cube face is 2 triangles",
        )
    ],
    stability="stable",
    cost="fast",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_MISSING",
        "E_PARAM_CONFLICT",
        "E_MODEL_INVALID",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "E_KERNEL_MISMATCH",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_PATH_OUTSIDE",
        "W_ESTIMATE",
        "W_ATTRIBUTES_LOST",
    ],
    keywords=["paint color", "assign materials", "base color", "texture", "metallic", "roughness", "PBR"],
    validated_by=["tests/ops/asset/test_assets.py::test_materials", "tests/ops/asset/test_assets.py::test_invalid"],
    accepts=("mesh", "surface", "brep"),
)
def materials(
    ctx: Ctx,
    model: SurfaceIn,
    assign: dict[str, str],
    palette: dict | None = None,
) -> Result:
    """Assign named materials to label groups (faces) of a surface.

    Args:
        model: the surface or mesh.
        assign: selector -> material name (faces or tags of the model).
        palette: material name to CSS color, RGB(A) factors or a material object with a workspace texture.

    Notes:
        Use all to cover every face or pass disjoint named selections. Named colors include paint_red.
        An optional palette accepts base_color, metallic, roughness and texture. UVs are required for an image.
    """
    from cad_for_ai.lib.meshops.assets import materials as make

    return make(ctx, model, assign, palette or {})
