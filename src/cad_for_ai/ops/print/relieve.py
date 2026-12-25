"""print.relieve_first_layer: pull the lowest layers in against elephant foot (section 8.6)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_error
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, PosLength, ProfileRef

if TYPE_CHECKING:
    from cad_for_ai.lib.pip.relieve import Relief

register_error(
    "W_PRINT_RELIEF_REDUCED",
    exit=0,
    fix="repeat with the smaller inset_mm on the part before the relief (the message names both), or trim it by hand",
    doc="print.relieve_first_layer: walls too thin for the inset keep their full width and their elephant foot",
)
KEPT_COLS = ["x_mm", "y_mm", "width_mm", "area_mm2", "layer"]


@op(
    "print.relieve_first_layer",
    version="1.0.0",
    produces="mesh",
    accepts=("mesh", "brep"),
    returns={
        "relieved_area_mm2": Metric("mm2", "first-layer area removed (exact sections before and after)", priority=0),
        "layers": Metric("count", "layers pulled in", priority=1),
        "kept": Metric(
            "table",
            "places too thin for the inset, which keep their width: x_mm y_mm width_mm area_mm2 layer (lowest kept)",
            shape="table",
        ),
        "volume_mm3": Metric("mm3", "volume of the relieved part"),
    },
    cost="fast",
    stability="stable",
    errors=("E_PARAM_RANGE",),
    keywords=("elephant foot", "first layer", "bottom chamfer", "squish", "bed", "fused parts", "relief"),
    validated_by=(
        "tests/ops/print/test_relieve_first_layer.py::test_cube_bottom_steps",
        "tests/ops/print/test_relieve_first_layer.py::test_hole_grows_and_names",
        "tests/ops/print/test_relieve_first_layer.py::test_too_large_inset",
        "tests/ops/print/test_relieve_first_layer.py::test_steep_sides_lose_only_their_own_inset",
        "tests/ops/print/test_relieve_first_layer.py::test_a_thin_rib_keeps_its_first_layer",
        "tests/ops/print/test_relieve_first_layer.py::test_nothing_narrower_than_a_line_is_left",
        "tests/ops/print/test_relieve_first_layer.py::test_the_advice_starts_from_the_part_before_the_relief",
        "tests/ops/print/test_relieve_first_layer.py::test_a_part_of_thin_walls_only_is_refused",
    ),
    examples=[
        Example(
            {"model": "fixture:cube:size_mm=20"},
            expect={"relieved_area_mm2": (31.36, 1e-6), "layers": (2, 0)},
            note="a 20 mm cube at 0.2 mm layers: the first layer loses a 0.4 mm band, 20^2 - 19.2^2 = 31.36 mm2",
        )
    ],
)
def relieve_first_layer(
    ctx: Ctx,
    model: MeshIn,
    depth_mm: PosLength = 0.4,
    inset_mm: PosLength | None = None,
    printer: ProfileRef = "printer:fdm_generic_0.4",
) -> Result:
    """Pull the lowest layers in (a stepped chamfer) so parts and holes do not fuse on the bed.

    Args:
        model: the part (a B-rep is tessellated); its lowest point is the bed.
        depth_mm: height of the relief: the layers whose tops lie within it (at least the first).
        inset_mm: inward offset of the first layer's outline (default depth_mm: a 45 deg stepped chamfer).
        printer: printer profile (first_layer_mm, layer_mm, line_width_mm).

    Notes:
        Layer i (bottom z_i) is pulled in by inset x (depth - z_i) / depth along its own exact section, corners
        mitred; holes grow by the same amount. The cut faces are named <feature>.relief. A wall, rib or pin that
        the inset would leave narrower than one line keeps its full width, and so its elephant foot: kept and a
        warning name the place and the largest inset_mm that relieves it too. Repeat with it on the part before the
        relief: insets add up. An inset that leaves no line of the first layer is E_PARAM_RANGE.
    """
    from cad_for_ai.kernel.layers import LayerPlan
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.lib.pip import relieve as lib

    mesh = ctx.load(model, "mesh")
    inset = float(depth_mm) if inset_mm is None else float(inset_mm)
    prof = ctx.profile(printer)
    plan = LayerPlan.from_profile(prof)
    # the narrowest strip that prints: a line, on machines without lines the thinnest wall
    line = float(prof.get("line_width_mm.inner") or prof.get("min_wall_mm") or prof.get("nozzle_mm") or 0.4)
    lo, hi = mesh.bbox()  # type: ignore[attr-defined]
    height = float(hi[2] - lo[2])
    tops = plan.tops(height)
    if not len(tops):
        raise CadError(
            "E_PARAM_RANGE",
            f"the part is {height:.3g} mm high, less than half the first layer ({plan.first_mm:g} mm): nothing prints",
            "make the part thicker, or pass a printer with a thinner first layer",
            param="model",
        )
    relief = lib.relief_cutter(mesh.manifold, tops, float(depth_mm), inset, line)  # type: ignore[attr-defined]
    kept = {"cols": list(KEPT_COLS), "rows": [[k.x_mm, k.y_mm, k.width_mm, k.area_mm2, k.layer] for k in relief.kept]}
    first_mid = float(lo[2]) + min(float(tops[0]), height) / 2.0
    before = mesh.manifold.slice(first_mid).area()  # type: ignore[attr-defined]
    if relief.steps == 0:
        return Result(
            data={
                "relieved_area_mm2": 0.0,
                "layers": 0,
                "kept": kept,
                "volume_mm3": mesh.volume_mm3(),  # type: ignore[attr-defined]
            },
            models={"out": mesh},
            method="exact_mesh",
            accuracy={"abs_mm": 1e-6},
        )
    feature = ctx.feature
    cutter = MeshModel.from_manifold(relief.cutter, feature=feature, role="relief")
    out = mesh.boolean(cutter, "cut", feature=feature, ctx=ctx)  # type: ignore[attr-defined]
    if out.bodies() != mesh.bodies():  # type: ignore[attr-defined]
        raise CadError(
            "E_PARAM_RANGE",
            f"the relief splits the part into {out.bodies()} bodies (it had {mesh.bodies()})",  # type: ignore[attr-defined]
            "pass a smaller inset_mm or depth_mm (a thin foot is cut through)",
            param="inset_mm",
        )
    after = out.manifold.slice(first_mid).area()
    summary = (
        f"relieved {relief.steps} layer{'' if relief.steps == 1 else 's'}; the first is {before - after:.3f} mm2 "
        f"smaller (inset {relief.insets_mm[0]:g} mm)"
    )
    if relief.kept:
        from cad_for_ai.lib.intent.compile import pinned_ref

        many = len(relief.kept) > 1
        summary += f"; {len(relief.kept)} thin place{'s keep their' if many else ' keeps its'} width"
        ctx.warn("W_PRINT_RELIEF_REDUCED", _reduced(relief, line, pinned_ref(ctx, model)))
    return Result(
        data={
            "relieved_area_mm2": float(before - after),
            "layers": relief.steps,
            "kept": kept,
            "volume_mm3": out.volume_mm3(),
        },
        models={"out": out},
        summary=summary,
        method="exact_mesh",
        accuracy={"abs_mm": 1e-6},
    )


def _reduced(relief: Relief, line: float, source: str | None) -> str:
    """The warning about places that keep their width: the largest three, and what relieves them all. The relieved part
    can be the newest version of the name it was read from, so the version to start from belongs to the advice."""
    at = [(round(k.x_mm, 1) + 0.0, round(k.y_mm, 1) + 0.0) for k in relief.kept[:3]]
    places = [f"{k.width_mm:.2f} mm wide at ({x:.1f}, {y:.1f})" for k, (x, y) in zip(relief.kept, at)]
    more = f" and {len(relief.kept) - 3} more (kept)" if len(relief.kept) > 3 else ""
    text = f"an inset of {relief.insets_mm[0]:g} mm leaves less than one {line:g} mm line of a wall "
    text += f"{', '.join(places)}{more}: full width and elephant foot stay there"
    if relief.safe_inset_mm >= 0.05:
        text += f"; inset_mm={relief.safe_inset_mm:g} relieves every place: repeat with "
        text += f"model={source}, the part before this relief" if source else "the part before this relief"
    return text
