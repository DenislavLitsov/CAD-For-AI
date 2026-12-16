"""view.ascii: a depth picture of a solid, surface or assembly, or the outline of a sketch or flat, as text."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_error
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import AsmIn, Length, Pose, Range, ResultRef, SketchIn, SurfaceIn

if TYPE_CHECKING:
    import numpy as np

    from cad_for_ai.lib.view import ascii as av

ViewName = Literal["top", "bottom", "front", "back", "left", "right"]

register_error(
    "W_VIEW_EMPTY",
    exit=0,
    fix="pick another view or section_mm, or check the model with measure.summary",
    doc="the model has geometry but the picture shows no cell of it",
)


@op(
    "view.ascii",
    version="1.0.0",
    returns={
        "text": Metric("str", "the picture: header, labelled rows, finding letters", priority=0),
        "col_mm": Metric("mm", "column pitch"),
        "row_mm": Metric("mm", "row pitch"),
        "depth_range_mm": Metric("mm", "far and near ends of the shade ramp along the view axis", shape="vec2"),
        "marks": Metric("table", "letter, at_mm, code and ref of each lettered finding", shape="table"),
    },
    accepts=("mesh", "surface", "brep", "sketch", "flat", "asm"),
    cost="fast",
    stability="stable",
    errors=("E_KERNEL_MISMATCH", "E_PARAM_RANGE", "E_REF_NOT_FOUND", "E_GEOM_EMPTY"),
    keywords=("picture", "preview", "look", "see", "show", "text", "depth", "outline", "image", "ascii"),
    validated_by=(
        "tests/ops/view/test_ascii.py::test_box_top_view_is_full",
        "tests/ops/view/test_ascii.py::test_section_shades_the_cut",
        "tests/ops/view/test_ascii.py::test_envelope_within_budget",
        "tests/ops/view/test_ascii.py::test_letters_follow_finding_order",
        "tests/ops/view/test_ascii.py::test_sketch_renders_its_outline",
        "tests/ops/view/test_ascii.py::test_assembly_renders_at_a_pose",
    ),
    examples=[
        Example(
            {"model": "fixture:box", "view": "top", "width": 40},
            expect={"col_mm": (1.0, 1e-9), "row_mm": (2.0, 1e-9)},
            note="a 10 x 20 mm box seen from above: 10 columns of 1 mm, 10 rows of 2 mm",
        )
    ],
)
def ascii_view(
    ctx: Ctx,
    model: SurfaceIn | SketchIn | AsmIn,
    view: ViewName = "top",
    width: Annotated[int, Range(ge=8, le=56)] = 48,
    mark: ResultRef | None = None,
    section_mm: Length | None = None,
    pose: Pose = {},  # noqa: B006 - section 8.16 signature; never mutated
) -> Result:
    """Picture a model as text: depth shades for solids, outlines for sketches and flats.

    Args:
        model: a solid, surface, assembly, sketch or flat.
        view: direction looked from (sketches, flats: own plane).
        width: columns at most (about 250 tokens).
        mark: r:ID whose first 5 findings are lettered A..E.
        section_mm: cut across the view axis here; shows the far part.
        pose: assembly joint values, e.g. {"hinge": "90deg"}.

    Notes:
        A cell is drawn when half its 4 x 4 samples are covered; thinner parts show one cell wide.
    """
    from cad_for_ai.lib.view import ascii as av

    loaded = ctx.load(model)
    marks = _marks(ctx, mark)
    kind = loaded.kind
    if pose and kind != "asm":
        raise CadError("E_PARAM_RANGE", "pose applies to assemblies only", "drop pose", param="pose")
    if kind in ("sketch", "flat"):
        if section_mm is not None:
            raise CadError(
                "E_PARAM_RANGE", "section_mm applies to solids and surfaces", "drop section_mm", param="section_mm"
            )
        result = _outline(loaded, width, marks)
        label = kind
    elif kind in ("mesh", "brep", "surface", "asm"):
        result = _solid(ctx, loaded, view, width, marks, section_mm, pose)
        label = view
    else:
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"view.ascii draws solids, surfaces, assemblies, sketches and flats, not a {kind} model",
            "pass a solid, surface, assembly, sketch or flat",
            param="model",
        )
    data = {
        "text": result.text,
        "col_mm": result.col_mm,
        "row_mm": result.row_mm,
        "depth_range_mm": list(result.depth_range_mm),
        "marks": {"cols": ["letter", "at_mm", "code", "ref"], "rows": result.marks},
    }
    if result.filled == 0:
        ctx.warn("W_VIEW_EMPTY", f"{label} view of {model} shows no cell: nothing lies in the picture")
    lettered = f", {len(result.marks)} marks" if result.marks else ""
    summary = (
        f"{label} view {result.cols} x {result.rows} cells, 1 col = {av.num(result.col_mm, result.col_mm)} mm,"
        f" 1 row = {av.num(result.row_mm, result.row_mm)} mm{lettered}"
    )
    return Result(
        data=data,
        summary=summary,
        method="raster",
        accuracy={"abs_mm": max(result.col_mm, result.row_mm) / 2.0},
    )


def _marks(ctx: Ctx, mark: str | None) -> list[av.Mark]:
    """The first five findings of result `mark` with a position, lettered A..E by their place among its findings."""
    from cad_for_ai.lib.view import ascii as av

    return av.finding_marks(ctx.workspace, mark, "mark") if mark else []


def _triangles(manifold: Any) -> np.ndarray:
    import numpy as np

    mesh = manifold.to_mesh64()
    verts = np.asarray(mesh.vert_properties, dtype=float)[:, :3]
    tris = np.asarray(mesh.tri_verts, dtype=np.int64)
    return verts[tris] if len(tris) else np.zeros((0, 3, 3))


def _manifold_of(ctx: Ctx, model: Any) -> Any:
    """The manifold of a mesh, or of a B-rep tessellated at a view tolerance (1e-3 x its diagonal)."""
    import numpy as np

    if model.kind == "mesh":
        return model.manifold
    if model.kind == "brep":
        lo, hi = model.bbox()
        diag = float(np.linalg.norm(np.subtract(hi, lo)))
        tol = max(float(getattr(ctx.settings, "tess_tol_mm", 0.01) or 0.01), 1e-3 * diag)
        return model.tessellate(tol, 15.0).manifold
    raise CadError(
        "E_KERNEL_MISMATCH",
        f"an assembly part must be a mesh or B-rep, not a {model.kind} model",
        "place solid parts in the assembly",
        param="model",
    )


def _solid(
    ctx: Ctx,
    model: Any,
    view_name: str,
    width: int,
    marks: list[av.Mark],
    section_mm: float | None,
    pose: dict[str, Any],
) -> av.AsciiView:
    import numpy as np

    from cad_for_ai.lib.view import ascii as av

    view = av.VIEWS[view_name]
    index, sign = view.w
    clip_w = None if section_mm is None else sign * float(section_mm)
    normal = [0.0, 0.0, 0.0]
    normal[index] = -float(sign)
    offset = -float(sign) * float(section_mm) if section_mm is not None else 0.0
    parts: list[np.ndarray] = []
    corners: list[np.ndarray] = []
    if model.kind == "surface":
        verts = np.asarray(model.verts, dtype=float)
        tris = np.asarray(model.tris, dtype=np.int64)
        parts.append(verts[tris] if len(tris) else np.zeros((0, 3, 3)))
        if len(verts):
            corners += [verts.min(axis=0), verts.max(axis=0)]
    else:
        if model.kind == "asm":
            placed = model.pose(pose)
            solids = [_manifold_of(ctx, model.part_model(name)).transform(m4[:3, :]) for name, m4 in placed.items()]
        else:
            solids = [_manifold_of(ctx, model)]
        for solid in solids:
            if solid.is_empty():
                continue
            box = solid.bounding_box()
            corners += [np.array(box[:3]), np.array(box[3:])]
            kept = solid.trim_by_plane(tuple(normal), offset) if section_mm is not None else solid
            parts.append(_triangles(kept))
    if not corners:
        raise CadError("E_GEOM_EMPTY", "the model has no triangles to draw", "pass a non-empty model", param="model")
    pts = np.vstack(corners)
    extent = (pts.min(axis=0), pts.max(axis=0))
    tris = np.concatenate(parts) if parts else np.zeros((0, 3, 3))
    note = ""
    if section_mm is not None:
        keep = "<=" if sign > 0 else ">="
        note = f"cut {av.AXES[index]} {keep} {av.num(float(section_mm), 0.001)} mm"
    return av.render_solid(
        tris,
        view_name,
        width=width,
        marks=marks,
        extent=extent,
        clip_w=clip_w if model.kind == "surface" else None,
        section_note=note,
    )


def _outline(model: Any, width: int, marks: list[av.Mark]) -> av.AsciiView:
    import numpy as np

    from cad_for_ai.lib.view import ascii as av

    if model.kind == "sketch":
        lo, hi = model.bbox()
        step = max(float(np.linalg.norm(np.subtract(hi, lo))), 1.0) / 2000.0
        layers = [("SKETCH", av.entity_polylines(model.entities, step))]
        origin, x_dir, normal = (np.asarray(v, dtype=float) for v in model.plane)
        y_dir = np.cross(normal, x_dir)
        local = []
        for m in marks:
            d = np.asarray(m.at, dtype=float) - origin
            local.append(av.Mark((float(d @ x_dir), float(d @ y_dir), 0.0), m.code, m.ref))
        return av.render_outlines(layers, width=width, marks=local, label="sketch")
    lo, hi = model.bbox()
    step = max(float(np.linalg.norm(np.subtract(hi, lo))), 1.0) / 2000.0
    layers = [(name, av.entity_polylines(ents, step)) for name, ents in sorted(model.layers.items())]
    return av.render_outlines(layers, width=width, marks=marks, label="flat")
