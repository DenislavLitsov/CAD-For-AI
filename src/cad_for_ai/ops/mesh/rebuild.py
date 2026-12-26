"""Rational polyhedral booleans and feature-aware remeshing with explicit OBJ topology."""

from __future__ import annotations

from typing import Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.extensions import fixture
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, PosLength


@fixture("mesh_cube_shifted", kernels=("mesh",))
def _mesh_cube_shifted(kernel: str, dx_mm: float = 5, size_mm: float = 10) -> tuple[Any, dict[str, float]]:
    """fixture:cube of edge size_mm moved dx_mm along +x (x from dx - s/2 to dx + s/2, y centred, z 0..s). With
    fixture:cube it overlaps (s - |dx|) s^2: cube minus this cube leaves min(|dx|, s) s^2 (500 for s 10, dx 5)."""
    from cad_for_ai.kernel.fixtures import get_fixture

    s, dx = float(size_mm), float(dx_mm)
    cube, _ = get_fixture("cube", size_mm=s)
    keep = min(abs(dx), s) * s * s
    return cube.translate((dx, 0.0, 0.0)), {"volume_mm3": s**3, "cube_minus_this_mm3": keep}


@op(
    "mesh.retopology",
    version="1.0.0",
    returns={
        "tris": Metric("count", "triangles of the result", priority=0),
        "quads": Metric("count", "quads of the result (0 when quads is false)", priority=0),
        "max_dev_mm": Metric("mm", "largest distance between the input and the result surface", priority=0),
        "area_mm2": Metric("mm2", "surface area of the result"),
    },
    produces="mesh",
    acceptance=[
        Case(
            {"model": "fixture:sphere:r_mm=10", "edge_mm": 1},
            {"area_mm2": (1256.637, 0.005), "max_dev_mm": (0.025, 1.0)},
            "4 pi r^2 = 1256.637 for r 10 (area within 0.5 %); max_dev_mm <= 0.05 at edge 1 mm (0.025 +- 100 %)",
        )
    ],
    stability="stable",
    cost="slow",
    errors=["E_TOO_LARGE", "E_GEOM_EMPTY", "E_MODEL_INVALID", "E_GEOM_OP_FAILED", "E_PARAM_RANGE", "W_ATTRIBUTES_LOST"],
    keywords=["quad mesh", "retopologize", "even edges", "remeshing", "edge flip", "isotropic", "OBJ"],
    validated_by=[
        "tests/ops/mesh/test_retopology.py::test_sphere",
        "tests/ops/mesh/test_retopology.py::test_sharp_boundaries",
        "tests/ops/mesh/test_retopology.py::test_budget",
    ],
    accepts=("mesh", "brep"),
)
def retopology(ctx: Ctx, model: MeshIn, edge_mm: PosLength, quads: bool = True) -> Result:
    """Rebuild a mesh with even, feature-aligned triangles or quads of about edge_mm.

    Args:
        model: the mesh to rebuild (B-reps are tessellated).
        edge_mm: target edge length of the new mesh.
        quads: quad-dominant output (pairs of triangles), else triangles only.

    Notes:
        Protect label boundaries and sharp edges. Project smoothed vertices back to the input.
        The saved mesh stays triangulated. files.topology is an OBJ with explicit quad faces when requested.
        max_dev_mm samples both directions and can miss local peaks. Vertex attributes are dropped.
    """
    from cad_for_ai.lib.meshops.retopology import rebuild

    source = ctx.load(model, "mesh")
    out, stats, obj, spacing = rebuild(ctx, source, float(edge_mm), quads)
    if source.props:
        ctx.warn("W_ATTRIBUTES_LOST", "the rebuilt mesh keeps face labels and drops vertex attributes")
    return Result(
        data=stats,
        models={"out": out},
        files={"topology": ctx.artifact("topology", obj, "obj")},
        method="isotropic_remesh",
        accuracy={"abs_mm": spacing},
    )


@op(
    "mesh.boolean_exact",
    version="1.0.0",
    returns={
        "volume_mm3": Metric("mm3", "volume of the result (exact rational arithmetic)", priority=0),
        "bodies": Metric("count", "separate pieces of material, 0 when only a film is left", priority=0),
    },
    produces="mesh",
    edits="a",
    derives_when=("op", "intersect"),
    acceptance=[
        Case(
            {"a": "fixture:cube", "b": "fixture:mesh_cube_shifted:dx_mm=5", "op": "cut"},
            {"volume_mm3": (500.0, 1e-12)},
            "rational arithmetic: cube 10 minus the same cube shifted 5 in x leaves 10 x 10 x 5 = 500 exactly",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_TOO_LARGE",
        "E_GEOM_EMPTY",
        "E_MODEL_INVALID",
        "E_GEOM_OP_FAILED",
        "W_SLIVERS_REMOVED",
        "W_BODIES_FAULTY",
        "W_ATTRIBUTES_LOST",
    ],
    keywords=["exact CSG", "rational", "subtract", "difference", "intersection", "coplanar", "thin overlap"],
    validated_by=[
        "tests/ops/mesh/test_exact.py::test_box_clipping",
        "tests/ops/mesh/test_exact.py::test_bore_and_rotation",
        "tests/ops/mesh/test_exact.py::test_overlap_and_thin_sliver",
        "tests/ops/mesh/test_exact.py::test_every_pair_of_small_stepped_parts",
        "tests/ops/mesh/test_exact.py::test_parts_that_were_turned_together",
        "tests/ops/mesh/test_exact.py::test_round_and_tilted_cuts_are_valid_solids",
        "tests/ops/mesh/test_exact.py::test_a_part_that_touches_itself",
    ],
    accepts=("mesh", "brep"),
)
def boolean_exact(ctx: Ctx, a: MeshIn, b: MeshIn, op: Literal["union", "cut", "intersect"]) -> Result:
    """Union, cut or intersect meshes in exact rational arithmetic.

    Args:
        a: the first operand.
        b: the second operand.
        op: union, cut (a minus b) or intersect.

    Notes:
        Cuts and volume are exact. Faces that miss each other only by the rounding of their numbers (1e-11 of the
        largest coordinate) count as flush; accuracy says what that may change. Films that the 7 digits of an STL file
        leave beside a body are taken out (W_SLIVERS_REMOVED), though volume_mm3 counts them. A union joins all that
        touches, also bodies of one part. The mesh (float64) has to pass check.solid, but for slivers where the shape
        itself is that thin. What it rejects, like a solid that touches itself along an edge only, is an error that
        states the place and the volume.
        Up to 8192 input triangles in total, fewer on finely curved parts (work limit). Faces keep names, tags and
        materials. Vertex data (uv, colours) is dropped. On ordinary parts mesh.boolean gives the same result faster.
        Use this op for overlaps below 0.001 mm3, which mesh.boolean drops, and to confirm a volume: both kernels have
        to agree on it.
    """
    from cad_for_ai.kernel.mesh import _group_props
    from cad_for_ai.lib.meshops.rational import boolean
    from cad_for_ai.lib.pip.zones import round_up

    first = ctx.load(a, "mesh")
    second = ctx.load(b, "mesh")
    out, volume, off, bodies = boolean(ctx, first, second, op)
    lost = sorted({key for m in (first, second) for key, _ in _group_props(m.props)})
    if lost:
        same = not (first.props and second.props) or first.props == second.props  # else mesh.boolean refuses them
        kept = " (mesh.boolean keeps it)" if same else ""
        ctx.warn("W_ATTRIBUTES_LOST", f"vertex data dropped: {', '.join(lost)}{kept}", lost=lost)
    return Result(
        data={"volume_mm3": volume, "bodies": bodies},
        models={"out": out},
        method="rational_csg",
        accuracy={"rel": max(1e-12, round_up(off / volume))},
    )
