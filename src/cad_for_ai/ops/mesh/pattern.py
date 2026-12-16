"""mesh.pattern: linear or polar copies of a mesh united into one model (section 8.5)."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn


@op(
    "mesh.pattern",
    version="1.0.0",
    produces="mesh",
    accepts=("mesh", "brep"),
    returns={
        "copies": Metric("count", "copies placed (the original is copy 0)", priority=0),
        "volume_mm3": Metric("mm3", "volume of the united copies", priority=0),
        "bodies": Metric("count", "disconnected bodies of the result"),
    },
    exclusive=[("linear", "polar")],
    cost="fast",
    stability="stable",
    errors=("E_PARAM_CONFLICT", "E_TOO_LARGE"),
    keywords=("array", "repeat", "copies", "circular pattern", "linear pattern", "grid"),
    validated_by=(
        "tests/ops/mesh/test_pattern.py::test_linear_copies_and_names",
        "tests/ops/mesh/test_pattern.py::test_polar_copies_overlap",
    ),
    examples=[
        Example(
            {"model": "fixture:cube", "linear": {"n": 3, "step_mm": 15, "dir": "+x"}},
            expect={"volume_mm3": (3000.0, 1e-6), "copies": (3, 0)},
        )
    ],
)
def pattern(ctx: Ctx, model: MeshIn, linear: dict | None = None, polar: dict | None = None) -> Result:
    """Linear or polar copies of a mesh, united into one model.

    Args:
        model: the mesh to copy (copy 0 stays in place; B-reps are tessellated).
        linear: {"n": copies, "step_mm": spacing, "dir": "+x" or [x, y, z]} (as part.pattern).
        polar: {"n": copies, "angle_deg": step between copies (default 360/n), "axis": "+z", "center_mm": [x, y, z]}.

    Notes:
        Copy 0 keeps its names, tags and intents; faces of copy k >= 1 are <feature>.<role>[<key>,k] (2.6:
        pat.side[+x,2]), with their own feature first in the key when the model has several (pat.top[boss,1]).
        Overlapping copies merge (manifold3d union); separate ones stay separate bodies.
    """
    from cad_for_ai.lib.meshops import labels as lab
    from cad_for_ai.lib.meshops import pattern as pat

    if linear is None and polar is None:
        raise CadError("E_PARAM_MISSING", "pass linear or polar", "linear={'n': 3, 'step_mm': 10}", param="linear")
    spec: dict[str, Any] = dict(linear if linear is not None else polar)  # type: ignore[arg-type]
    which = "linear" if linear is not None else "polar"
    n = pat.copy_count(spec, which)
    mesh = ctx.load(model, "mesh")
    limit = int(ctx.settings.max_tris)
    lab.check_tris(
        n * mesh.tris(),  # type: ignore[attr-defined]
        limit,
        what=f"{n} copies of {mesh.tris()} triangles",  # type: ignore[attr-defined]
        param=which,
        fix="use fewer copies (n) or decimate the model first (mesh.decimate)",
        retry={which: {**spec, "n": max(1, limit // max(1, mesh.tris()))}},  # type: ignore[attr-defined]
    )
    mats = pat.linear_matrices(spec) if linear is not None else pat.polar_matrices(spec)
    start = len(ctx.warnings)
    out = pat.pattern(mesh, mats, feature=ctx.feature, ctx=ctx)
    return Result(
        data={
            "copies": len(mats),
            "volume_mm3": out.volume_mm3(),
            "bodies": out.bodies(),
        },
        models={"out": out},
        method="exact_mesh",
        accuracy={"rel": 1e-9},
        raw={"slivers_removed": lab.slivers_removed(ctx, start)},
    )
