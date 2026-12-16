"""model.edges: the named edges of a model with their type, length, radius, convexity and dihedral angle."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef

_DEFAULT = "edges(all)"


@op(
    "model.edges",
    version="1.0.0",
    returns={
        "edges": Metric("table", "ref, type, length_mm, r_mm, convex, dihedral_deg", shape="table"),
        "n": Metric("count", "edges the selector matched (the table shows the first `limit`)", priority=0),
    },
    cost="fast",
    stability="stable",
    keywords=("list edges", "edge names", "fillet edges", "sharp edges", "convex", "concave", "dihedral"),
    validated_by=(
        "tests/ops/model/test_edges.py::test_cube_edges_both_kernels",
        "tests/ops/model/test_edges.py::test_bracket_edges_and_limit",
        "tests/ops/model/test_edges.py::test_assembly_lists_every_part",
    ),
    examples=[
        Example({"model": "fixture:cube"}, expect={"n": (12, 0)}),
        Example({"model": "fixture:cylinder", "select": "edges(type=circle)"}, expect={"n": (2, 0)}),
    ],
)
def edges(ctx: Ctx, model: ModelRef, select: str = _DEFAULT, limit: int = 20) -> Result:
    """The named edges of a model: ref, type, length, radius, convexity and dihedral angle.

    Args:
        model: a B-rep or a mesh (assemblies: every part's edges; lid/edges(all) selects one part's).
        select: selector relative to the model (edges(type=circle), plate.end^hole.wall[0]).
        limit: largest number of rows shown.

    Notes:
        Edge refs are their two faces joined by ^ (sorted). dihedral_deg is the angle between the face normals
        (0 = smooth); convex is true for outside corners, false for inside corners, null when smooth or mixed.
        Mesh edges are label-group boundaries: types from line and circle fits, angles from their triangles.
    """
    from cad_for_ai.lib.measure import topology

    m = ctx.load(model)
    if m.kind not in ("brep", "mesh", "asm"):
        from cad_for_ai.core.errors import CadError

        raise CadError(
            "E_KERNEL_MISMATCH",
            f"{'an' if m.kind[:1] in 'aeiou' else 'a'} {m.kind} model has no named edges",
            "pass a B-rep or a mesh; model.faces lists sketch entities",
            param="model",
        )
    rows: list[list[Any]] = []
    kinds = {m.kind}
    if m.kind == "asm" and select == _DEFAULT:  # every part's edges, part-qualified
        from cad_for_ai.kernel.select import select as kselect

        for part in sorted(m.parts):
            pm = m.part_model(part)
            if pm.kind in ("brep", "mesh"):
                sel = kselect(pm, _DEFAULT)
                rows += topology.edge_rows(pm, sel.ids, sel.names, prefix=f"{part}/")
                kinds.add(pm.kind)
    else:
        sel = ctx.entities(select, m)
        if sel.kind != "edge":
            from cad_for_ai.core.errors import CadError

            raise CadError(
                "E_PARAM_TYPE",
                f"{select!r} selects {sel.kind} entities, not edges",
                "use edges(...)",
                param="select",
                retry={"select": _DEFAULT},
            )
        prefix = f"{sel.qual}/" if sel.qual else ""
        rows = topology.edge_rows(sel.model, sel.ids, sel.names, prefix=prefix)
        kinds.add(sel.model.kind)
    shown = rows[: max(0, int(limit))]
    cols = ["ref", "type", "length_mm", "r_mm", "convex", "dihedral_deg"]
    data = {"edges": {"cols": cols, "rows": shown}, "n": len(rows)}
    types: dict[str, int] = {}
    for r in rows:
        types[str(r[1])] = types.get(str(r[1]), 0) + 1
    text = f"{len(rows)} edge{'' if len(rows) == 1 else 's'}: " + ", ".join(
        f"{n} {t}" for t, n in sorted(types.items())
    )
    if len(rows) > len(shown):
        text += f" (first {len(shown)} listed)"
    method = "exact_mesh" if "mesh" in kinds else "exact_brep"
    return Result(data=data, method=method, accuracy={"rel": 1e-9}, summary=text)
