"""view.render: PNG pictures of a model from standard directions (pyvista, the [render] extra)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef, Range, ResultRef

if TYPE_CHECKING:
    import numpy as np

    from cad_for_ai.lib.view import render as rv


@op(
    "view.render",
    version="1.0.0",
    returns={"views": Metric("str", "the rendered views, one PNG each in files", shape="list", priority=0)},
    accepts=("mesh", "surface", "brep", "pointcloud", "sketch", "flat", "asm"),
    requires=("render",),
    cost="slow",
    stability="stable",
    errors=("E_DEP_MISSING", "E_PARAM_RANGE", "E_KERNEL_MISMATCH", "E_REF_NOT_FOUND"),
    keywords=("png", "image", "picture", "screenshot", "render", "visualize", "visualise", "preview"),
    validated_by=(
        "tests/ops/view/test_render.py::test_render_writes_pngs",
        "tests/ops/view/test_render.py::test_render_highlights_findings",
    ),
    examples=[
        Example(
            {"model": "fixture:cube", "views": ["iso", "top"], "size_px": 128},
            expect={"views[0]": ("iso", 0), "views[1]": ("top", 0)},
            note="Render two PNGs at 128 pixels and check their named directions.",
        )
    ],
)
def render(
    ctx: Ctx,
    model: ModelRef,
    views: list[str] = ["iso"],  # noqa: B006 - section 8.16 signature; never mutated
    size_px: Annotated[int, Range(ge=64, le=4096)] = 800,
    highlight: ResultRef | None = None,
    inline: bool = False,
) -> Result:
    """Render PNG pictures of a model; prefer view.ascii, which costs fewer tokens.

    Args:
        model: any model: solid, surface, point cloud, sketch, flat or assembly (home pose).
        views: iso, top, bottom, front, back, left or right; one PNG each.
        size_px: width and height of each picture.
        highlight: a result whose findings are drawn as red points lettered A..E in their order.
        inline: MCP returns the pictures as images too (the only image output of the server).

    Notes:
        Parallel projection at the centre of the bounding box; the files are listed under files.<view>.
    """
    from cad_for_ai.lib.view import render as rv

    del inline  # read by the MCP server, which returns the PNG files as images
    unknown = [v for v in views if v not in rv.VIEWS]
    if unknown or not views:
        raise CadError(
            "E_PARAM_RANGE",
            f"unknown view {unknown[0]!r}" if unknown else "views is empty",
            "pass views from allowed",
            param="views",
            allowed=list(rv.VIEWS),
        )
    loaded = ctx.load(model)
    scene = rv.Scene()
    _fill(ctx, scene, loaded)
    if scene.empty():
        raise CadError("E_GEOM_EMPTY", "the model has nothing to draw", "pass a non-empty model", param="model")
    scene.marks = _marks(ctx, highlight)
    tmp = ctx.tmpdir()
    files: dict[str, str] = {}
    shown: list[str] = []
    for i, view in enumerate(dict.fromkeys(views)):
        ctx.progress(i / len(views), f"{i}/{len(views)} {view}")
        path = rv.render_png(scene, view, size_px, tmp / f"{view}.png")
        files[view] = ctx.artifact(view, path.read_bytes(), "png")
        shown.append(view)
    return Result(
        data={"views": shown},
        files=files,
        summary=f"{len(shown)} PNG views {', '.join(shown)} at {size_px} px",
        method="render",
    )


def _marks(ctx: Ctx, highlight: str | None) -> list[tuple[str, tuple[float, float, float]]]:
    """(letter, at) of the first five findings of `highlight` with a position, lettered A..E by their place among
    its findings (as view.ascii letters them)."""
    from cad_for_ai.lib.view.ascii import finding_marks

    if not highlight:
        return []
    return [(str(m.letter), m.at) for m in finding_marks(ctx.workspace, highlight, "highlight")]


def _add_solid(ctx: Ctx, scene: rv.Scene, model: Any, m4: np.ndarray | None = None) -> None:
    import numpy as np

    if model.kind == "brep":
        lo, hi = model.bbox()
        tol = max(
            float(getattr(ctx.settings, "tess_tol_mm", 0.01) or 0.01), 1e-3 * float(np.linalg.norm(np.subtract(hi, lo)))
        )
        model = model.tessellate(tol, 10.0)
    if model.kind == "mesh":
        mesh = model.manifold.to_mesh64()
        verts = np.asarray(mesh.vert_properties, dtype=float)[:, :3]
        tris = np.asarray(mesh.tri_verts, dtype=np.int64)
    elif model.kind == "surface":
        verts = np.asarray(model.verts, dtype=float)
        tris = np.asarray(model.tris, dtype=np.int64)
    else:
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"cannot draw a {model.kind} model as a solid",
            "pass a solid, surface, point cloud, sketch, flat or assembly",
            param="model",
        )
    if m4 is not None:
        verts = verts @ np.asarray(m4[:3, :3]).T + np.asarray(m4[:3, 3])
    scene.add_triangles(verts, tris)


def _fill(ctx: Ctx, scene: rv.Scene, model: Any) -> None:
    import numpy as np

    from cad_for_ai.lib.view import render as rv

    kind = model.kind
    if kind in ("mesh", "brep", "surface"):
        _add_solid(ctx, scene, model)
    elif kind == "asm":
        for name, m4 in model.pose({}).items():
            _add_solid(ctx, scene, model.part_model(name), m4)
    elif kind == "pointcloud":
        scene.points = np.asarray(model.points, dtype=float).reshape(-1, 3)
    elif kind == "sketch":
        lo, hi = model.bbox()
        scene.lines = rv.sketch_lines(model.entities, model.plane, rv.step_for(lo, hi))
    elif kind == "flat":
        lo, hi = model.bbox()
        scene.lines = rv.flat_lines(model.layers, rv.step_for(lo, hi))
    else:
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"view.render cannot draw a {kind} model",
            "pass a solid, surface, point cloud, sketch, flat or assembly",
            param="model",
        )
