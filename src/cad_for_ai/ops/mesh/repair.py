"""mesh.repair: turn a surface (open, duplicated, flipped, non-manifold) into a closed mesh (sections 2.4, 8.5)."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.extensions import fixture
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PosLength, SurfaceIn


@fixture("mesh_open_cube", kernels=("surface",))
def _mesh_open_cube(
    kernel: str,
    size_mm: float = 10,
    missing_tris: int = 2,
    dup_tris: int = 0,
    flip_tris: int = 0,
    fin: bool = False,
    uv: bool = False,
) -> tuple[Any, dict[str, float]]:
    """A cube surface of edge size_mm (faces cube.top ... as fixture:cube, resting on z = 0) with defects:
    missing_tris triangles of the top face removed, dup_tris of its triangles duplicated, flip_tris of the bottom
    face's triangles reversed, fin = one extra triangle hanging from a top edge (a non-manifold edge); uv = per-corner
    texture coordinates and two materials (top: "red", others: "grey"). The repaired solid is the cube, V = size^3,
    except with a fin and missing top triangles: the fin's free edges then join the hole's loop, the filling closes
    over the fin and no exact volume is given."""
    import numpy as np

    from cad_for_ai.kernel.fixtures import get_fixture
    from cad_for_ai.kernel.mesh import Material

    cube, _ = get_fixture("cube", size_mm=size_mm)
    surf = cube.to_surface()
    verts = np.asarray(surf.verts)
    tris = np.asarray(surf.tris, dtype=np.int64)
    labels = np.asarray(surf.labels)
    names = cube.names.copy()
    top = names.ids("cube.top")[0]
    bottom = names.ids("cube.bottom")[0]
    top_rows = np.flatnonzero(labels == top)
    bottom_rows = np.flatnonzero(labels == bottom)
    keep = np.ones(len(tris), dtype=bool)
    keep[top_rows[: int(missing_tris)]] = False
    tris[bottom_rows[: int(flip_tris)]] = tris[bottom_rows[: int(flip_tris)]][:, ::-1]
    dup = top_rows[int(missing_tris) : int(missing_tris) + int(dup_tris)]
    out_t = np.vstack([tris[keep], tris[dup]])
    out_l = np.concatenate([labels[keep], labels[dup]])
    v = verts
    if fin:
        s = float(size_mm)
        v = np.vstack([verts, [[0.0, -s / 2, 1.5 * s]]])
        a = int(np.flatnonzero(np.all(np.isclose(verts, [-s / 2, -s / 2, s]), axis=1))[0])
        b = int(np.flatnonzero(np.all(np.isclose(verts, [s / 2, -s / 2, s]), axis=1))[0])
        out_t = np.vstack([out_t, [[a, b, len(verts)]]])
        out_l = np.concatenate([out_l, [top]])
    attrs = {}
    materials: tuple[Any, ...] = ()
    if uv:
        corners = v[out_t.reshape(-1)]
        attrs["uv"] = (corners[:, :2] - corners[:, :2].min(axis=0)) / max(float(size_mm), 1e-9)
        materials = (Material("grey"), Material("red", base_color=(0.8, 0.1, 0.1, 1.0)))
        for label in list(names):
            names.set_material([label], 1 if label == top else 0)
    model = surf.evolve(verts=v, tris=out_t, labels=out_l, attrs=attrs, materials=materials, names=names)
    return model, ({} if fin and int(missing_tris) > 0 else {"volume_mm3": float(size_mm) ** 3})


@op(
    "mesh.repair",
    version="1.0.0",
    produces="mesh",
    accepts=("surface", "mesh", "brep"),
    returns={
        "holes_filled": Metric("count", "boundary loops closed", priority=0),
        "faces_removed": Metric("count", "degenerate triangles dropped (repeated vertex or zero area)"),
        "duplicates_removed": Metric("count", "repeated triangles dropped (same three vertices)", priority=0),
        "flipped": Metric("count", "triangles turned to make the orientation consistent and outward"),
        "volume_delta_pct": Metric(
            "pct", "voxel fallback: volume change against the input's closed part (0 without it; null: no closed part)"
        ),
        "watertight": Metric("bool", "the result is a closed manifold mesh", priority=0),
        "voxel_remeshed": Metric("bool", "the voxel fallback rebuilt the surface", priority=0),
    },
    cost="slow",
    stability="stable",
    errors=("E_GEOM_OP_FAILED", "E_GEOM_EMPTY", "W_ATTRIBUTES_LOST", "W_BODIES_FAULTY"),
    keywords=("fix mesh", "heal", "watertight", "close holes", "manifold", "stl repair", "make solid"),
    validated_by=(
        "tests/ops/mesh/test_repair.py::test_cube_missing_a_face_closes",
        "tests/ops/mesh/test_repair.py::test_duplicates_and_flips",
        "tests/ops/mesh/test_repair.py::test_stl_cube_with_a_duplicated_face",
        "tests/ops/mesh/test_repair.py::test_nested_shell_stays_a_cavity",
        "tests/ops/mesh/test_repair.py::test_a_body_that_sticks_in_another_one_is_no_cavity",
        "tests/ops/mesh/test_repair.py::test_a_good_closed_mesh_keeps_its_triangles",
        "tests/ops/mesh/test_repair.py::test_textured_hole_keeps_uv_and_materials",
        "tests/ops/mesh/test_repair.py::test_voxel_fallback_warns",
        "tests/ops/mesh/test_repair.py::test_max_hole_negative_control",
    ),
    examples=[
        Example({"model": "fixture:mesh_open_cube"}, expect={"holes_filled": (1, 0), "duplicates_removed": (0, 0)}),
        Example({"model": "fixture:mesh_open_cube:missing_tris=0,dup_tris=2"}, expect={"duplicates_removed": (2, 0)}),
    ],
)
def repair(ctx: Ctx, model: SurfaceIn, max_hole_mm: PosLength | None = None, voxel_fallback: bool = True) -> Result:
    """Repair a surface into a closed mesh: weld, drop duplicates, fill holes, orient.

    Args:
        model: a surface, mesh or brep.
        max_hole_mm: holes wider than this stay open (and the repair fails); default: fill all.
        voxel_fallback: rebuild by voxels when the triangles stay non-manifold (UVs lost: W_ATTRIBUTES_LOST).

    Notes:
        A closed mesh keeps its triangles. Bodies that are inside out are turned round, those that overlap are united, and
        copies are dropped, with W_BODIES_FAULTY; cavities and bodies that only touch stay. Fills are named
        <feature>.fill and take their neighbours' material and UVs; other names are kept.
    """
    from cad_for_ai.lib.meshops import repair as rp

    start = len(ctx.warnings)
    src = ctx.load(model)
    if src.kind == "brep":
        src = ctx.load(src, "mesh")
    open_input = any(w.get("code") == "W_NOT_SOLID" for w in ctx.warnings[start:])
    surface = src.to_surface() if src.kind == "mesh" else src  # type: ignore[attr-defined]
    out, rep = rp.repair(surface, feature=ctx.feature, max_hole_mm=max_hole_mm, voxel_fallback=voxel_fallback, ctx=ctx)
    accuracy: dict[str, float] = {"rel": 1e-9}
    method = "exact_mesh"
    if rep.voxel:
        method = "voxel"
        accuracy = {"abs_mm": rep.extra["voxel_mm"] / 2.0, "voxel_mm": rep.extra["voxel_mm"]}
    summary = None
    if open_input:  # the reader's W_NOT_SOLID is about the input: say so next to the closed result
        summary = (
            f"holes_filled {rep.holes_filled}, duplicates_removed {rep.duplicates_removed}, watertight True"
            f"{', voxel_remeshed True' if rep.voxel else ''}; the input (not a closed solid) is closed now"
        )
    return Result(
        data={
            "holes_filled": rep.holes_filled,
            "faces_removed": rep.faces_removed,
            "duplicates_removed": rep.duplicates_removed,
            "flipped": rep.flipped,
            "volume_delta_pct": rep.volume_delta_pct,
            "watertight": True,
            "voxel_remeshed": rep.voxel,
        },
        models={"out": out},
        method=method,
        accuracy=accuracy,
        summary=summary,
    )
