"""measure.silhouette: the outline of a solid seen from a standard view, with its size and area, as a sketch."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import NonNegLength, SolidIn

if TYPE_CHECKING:
    import numpy as np

_TESTS = "tests/ops/measure/test_silhouette.py::"


@op(
    "measure.silhouette",
    version="1.0.0",
    produces="sketch",
    returns={
        "width_mm": Metric("mm", "outline extent along the view's horizontal (image right)", priority=0),
        "height_mm": Metric("mm", "outline extent along the view's vertical (image up)", priority=0),
        "area_mm2": Metric("mm2", "area inside the outline (the projected area)", priority=0),
        "loops": Metric("count", "closed outline loops: outer outlines and holes seen through"),
    },
    accepts=("mesh", "brep"),
    cost="fast",
    stability="stable",
    errors=("E_KERNEL_MISMATCH", "E_GEOM_EMPTY"),
    keywords=("outline", "projection", "shadow", "footprint", "profile", "view", "projected area", "2d"),
    validated_by=(
        _TESTS + "test_box_from_the_top",
        _TESTS + "test_sphere_is_its_equator",
        _TESTS + "test_sphere_brep_within_tessellation",
        _TESTS + "test_views_and_frames",
        _TESTS + "test_holes_seen_through_and_the_sketch",
        _TESTS + "test_input_name_keeps_the_solid",
    ),
    examples=[
        Example(
            {"model": "fixture:box", "view": "top"},
            expect={"width_mm": (10.0, 1e-9), "height_mm": (20.0, 1e-9), "area_mm2": (200.0, 1e-9)},
            note="the 10 x 20 x 30 box seen from the top",
        )
    ],
)
def silhouette(
    ctx: Ctx,
    model: SolidIn,
    view: Literal["top", "bottom", "front", "back", "left", "right"] = "top",
    simplify_mm: NonNegLength = 0.05,
) -> Result:
    """The outline of a solid seen from a standard view (size, area, loops) as a sketch.

    Args:
        model: the solid (a B-rep is tessellated at tess_tol_mm).
        view: top looks along -z, bottom +z, front +y, back -y, right -x, left +x (ISO first angle).
        simplify_mm: the sketch's outline drops vertices closer than this to their neighbours' chord (0 keeps all).

    Notes:
        Manifold.project of the solid turned so the view looks along -z: exact on meshes; sizes from the
        unsimplified outline. models.out: a sketch <model>-silhouette on the view plane through the origin
        (x_dir = image right, normal toward the viewer), a polyline per loop.
    """
    import numpy as np

    from cad_for_ai.lib.measure import silhouette as ls
    from cad_for_ai.lib.measure.deviation import sig2_up

    loaded = ctx.load(model)
    if loaded.kind == "mesh":
        mesh, chord = loaded, 0.0
    elif loaded.kind == "brep":
        from cad_for_ai.kernel import convert

        mesh = convert.to_mesh(
            loaded,
            tol_mm=float(ctx.settings.tess_tol_mm),
            angle_deg=float(ctx.settings.tess_angle_deg),
            max_tris=int(ctx.settings.max_tris),
            ctx=ctx,
        )
        tess = mesh.provenance.tess if mesh.provenance is not None else None
        chord = float(tess["tol_mm"]) if tess and "tol_mm" in tess else float(ctx.settings.tess_tol_mm)
    else:
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"measure.silhouette projects solids (mesh or brep), not a {loaded.kind} model",
            "pass a solid; a sketch is already 2D",
            param="model",
        )
    sil = ls.silhouette(mesh.manifold, view)
    if not sil.loops:
        raise CadError("E_GEOM_EMPTY", "the model projects to nothing", "pass a solid with volume", param="model")
    loops = ls.simplified(sil.loops, float(simplify_mm))
    sketch = _sketch(loops, sil.frame)
    data: dict[str, Any] = {
        "width_mm": sil.width_mm,
        "height_mm": sil.height_mm,
        "area_mm2": sil.area_mm2,
        "loops": len(sil.loops),
    }
    summary = (
        f"{view}: {sil.width_mm:.3f} x {sil.height_mm:.3f} mm, area {sil.area_mm2:.3f} mm2, {len(sil.loops)} loop"
        + ("s" if len(sil.loops) != 1 else "")
    )
    perimeter = sum(float(np.linalg.norm(np.roll(p, -1, axis=0) - p, axis=1).sum()) for p in sil.loops)
    if chord > 0:
        accuracy = {"abs_mm": sig2_up(chord), "abs_mm2": sig2_up(chord * perimeter)}
        method = "tess"
    else:
        accuracy = {"abs_mm": sig2_up(1e-9 * max(sil.width_mm, sil.height_mm, 1.0))}
        method = "exact_mesh"
    out = ls.save_named(ctx, model, sketch, "silhouette")
    return Result(data=data, models={"out": out}, summary=summary[:160], method=method, accuracy=accuracy)


def _sketch(loops: list[np.ndarray], frame: np.ndarray) -> Any:
    """A sketch on the view plane through the origin: one closed polyline per loop, in (u, v)."""
    from cad_for_ai.kernel.sketch import SketchModel

    entities = [
        {"id": f"e{k}", "type": "polyline", "pts": [[float(x), float(y)] for x, y in p], "closed": True}
        for k, p in enumerate(loops)
    ]
    u, w = frame[0], frame[2]
    plane = ((0.0, 0.0, 0.0), tuple(float(x) for x in u), tuple(float(x) for x in w))
    return SketchModel(entities=entities, plane=plane)  # type: ignore[arg-type]
