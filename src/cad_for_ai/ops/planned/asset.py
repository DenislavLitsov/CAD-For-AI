"""Reserved contracts of the asset namespace (section 2.1: rendering assets) and the fixtures their cases use.

Fixtures: `icosphere` (a subdivided icosahedron with 20 x 4^k triangles) and `uv_cube` (a cube whose six faces
each carry unit UV coordinates, property channels u and v).
"""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.extensions import fixture
from cad_for_ai.core.op import Case, Metric, interface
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


@interface(
    "asset.uv_unwrap",
    version="1.0.0",
    produces="surface",
    returns={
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
)
def uv_unwrap(ctx: Ctx, model: SurfaceIn, max_stretch_ratio: Ratio = 0.1) -> Result:
    """Unwrap a surface into UV islands with bounded stretch.

    Args:
        model: the surface or mesh.
        max_stretch_ratio: largest allowed area stretch before an island is split.

    Notes:
        Produces the model with u, v property channels. Reserved contract.
    """


@interface(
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
)
def lod(ctx: Ctx, model: SurfaceIn, ratios: list[float]) -> Result:
    """Levels of detail of a surface: one decimated copy per triangle ratio, with its deviation.

    Args:
        model: the surface or mesh.
        ratios: triangle-count ratios of the levels (1.0 keeps the input).

    Notes:
        Produces models.lod0, models.lod1, ... Reserved contract.
    """


@interface(
    "asset.texture_bake",
    version="1.0.0",
    returns={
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
)
def texture_bake(ctx: Ctx, model: SurfaceIn, source: ModelRef, size_px: int = 1024) -> Result:
    """Bake the colours of a source model into a texture on the target's UVs.

    Args:
        model: the target with u, v property channels.
        source: the model whose colours (or default colour) are baked.
        size_px: texture edge in pixels.

    Notes:
        Returns files.texture (PNG). Reserved contract.
    """


@interface(
    "asset.materials",
    version="1.0.0",
    produces="surface",
    returns={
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
)
def materials(ctx: Ctx, model: SurfaceIn, assign: dict[str, str]) -> Result:
    """Assign named materials to label groups (faces) of a surface.

    Args:
        model: the surface or mesh.
        assign: selector -> material name (faces or tags of the model).

    Notes:
        Produces the model with its material table. Reserved contract.
    """
