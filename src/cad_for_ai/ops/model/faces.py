"""model.faces: the named faces of a model with their type, area, centroid, direction and radius (section 8.9)."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef

_DEFAULT = "faces(all)"


@op(
    "model.faces",
    version="1.0.0",
    returns={
        "faces": Metric("table", "ref, type, area_mm2, centroid_mm, dir (normal or axis), r_mm", shape="table"),
        "n": Metric("count", "faces the selector matched (the table shows the first `limit`)", priority=0),
    },
    cost="fast",
    stability="stable",
    keywords=("list faces", "face names", "selectors", "refs", "holes", "planes", "what faces"),
    validated_by=(
        "tests/ops/model/test_faces.py::test_cube_and_bracket_faces",
        "tests/ops/model/test_faces.py::test_select_limit_sketch_and_assembly",
        "tests/ops/model/test_faces.py::test_point_cloud_has_no_faces",
    ),
    examples=[
        Example({"model": "fixture:cube"}, expect={"n": (6, 0)}),
        Example({"model": "fixture:plate_holes", "select": "faces(type=cyl)"}, expect={"n": (4, 0)}),
    ],
)
def faces(ctx: Ctx, model: ModelRef, select: str = _DEFAULT, limit: int = 20) -> Result:
    """The named faces of a model: ref, type, area, centroid, normal or axis, radius.

    Args:
        model: a B-rep, mesh or surface (sketches and flats: their entities; assemblies: every part's faces).
        select: selector relative to the model (faces(type=cyl), hole.wall[0], lid/faces(all) on assemblies).
        limit: largest number of rows shown.

    Notes:
        Refs are pasteable selectors (unnamed faces get raw refs face:<id>@<hash8>). Mesh face types come from
        primitive fits (fit within 2 x tess_tol_mm, every facet within 20 deg).
    """
    m = ctx.load(model)
    if m.kind not in ("brep", "mesh", "surface", "sketch", "flat", "asm"):
        from cad_for_ai.core.errors import CadError

        raise CadError(
            "E_KERNEL_MISMATCH",
            f"{'an' if m.kind[:1] in 'aeiou' else 'a'} {m.kind} model has no faces",
            "pass a B-rep, mesh, surface, sketch, flat or assembly; measure.summary reads every kind",
            param="model",
        )
    rows = _rows(ctx, m, select)
    shown = rows[: max(0, int(limit))]
    data = {"faces": {"cols": ["ref", "type", "area_mm2", "centroid_mm", "dir", "r_mm"], "rows": shown}, "n": len(rows)}
    types: dict[str, int] = {}
    for r in rows:
        types[str(r[1])] = types.get(str(r[1]), 0) + 1
    text = f"{len(rows)} face{'' if len(rows) == 1 else 's'}: " + ", ".join(
        f"{n} {t}" for t, n in sorted(types.items())
    )
    if len(rows) > len(shown):
        text += f" (first {len(shown)} listed)"
    method = "exact_brep" if m.kind == "brep" else ("analytic" if m.kind in ("sketch", "flat") else "exact_mesh")
    return Result(data=data, method=method, accuracy={"rel": 1e-9}, summary=text)


def _rows(ctx: Ctx, m: Any, select: str) -> list[list[Any]]:
    from cad_for_ai.lib.measure import topology

    if m.kind in ("sketch", "flat"):
        sel = ctx.entities("entities(all)" if select == _DEFAULT else select, m)
        return topology.entity_rows(m, sel.ids, sel.names)
    if m.kind == "asm" and select == _DEFAULT:
        rows: list[list[Any]] = []
        for part in sorted(m.parts):
            pm = m.part_model(part)
            if pm.kind in ("brep", "mesh", "surface"):
                from cad_for_ai.kernel.select import select as kselect

                sel = kselect(pm, _DEFAULT)
                rows += topology.face_rows(pm, sel.ids, sel.names, prefix=f"{part}/")
        return rows
    sel = ctx.entities(select, m)
    if sel.kind != "face":
        from cad_for_ai.core.errors import CadError

        raise CadError(
            "E_PARAM_TYPE",
            f"{select!r} selects {sel.kind} entities, not faces",
            "use faces(...)",
            param="select",
            retry={"select": _DEFAULT},
        )
    prefix = f"{sel.qual}/" if sel.qual else ""
    return topology.face_rows(sel.model, sel.ids, sel.names, prefix=prefix)
