"""print.relieve_first_layer: pull the lowest layers in against elephant foot (section 8.6)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, PosLength, ProfileRef


@op(
    "print.relieve_first_layer",
    version="1.0.0",
    produces="mesh",
    accepts=("mesh", "brep"),
    returns={
        "relieved_area_mm2": Metric("mm2", "first-layer area removed (exact sections before and after)", priority=0),
        "layers": Metric("count", "layers pulled in", priority=1),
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
        printer: printer profile (first_layer_mm, layer_mm).

    Notes:
        Layer i (bottom z_i) is pulled in by inset x (depth - z_i) / depth along its own exact section, corners
        mitred; holes grow by the same amount. The cut faces are named <feature>.relief. An inset that removes a
        whole layer outline is E_PARAM_RANGE.
    """
    from cad_for_ai.kernel.layers import LayerPlan
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.lib.pip import relieve as lib

    mesh = ctx.load(model, "mesh")
    inset = float(depth_mm) if inset_mm is None else float(inset_mm)
    plan = LayerPlan.from_profile(ctx.profile(printer))
    lo, hi = mesh.bbox()  # type: ignore[attr-defined]
    height = float(hi[2] - lo[2])
    tops = plan.tops(height)
    relief = lib.relief_cutter(mesh.manifold, tops, float(depth_mm), inset)  # type: ignore[attr-defined]
    first_mid = float(lo[2]) + min(float(tops[0]), height) / 2.0
    before = mesh.manifold.slice(first_mid).area()  # type: ignore[attr-defined]
    if relief.steps == 0:
        return Result(
            data={"relieved_area_mm2": 0.0, "layers": 0, "volume_mm3": mesh.volume_mm3()},  # type: ignore[attr-defined]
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
    return Result(
        data={"relieved_area_mm2": float(before - after), "layers": relief.steps, "volume_mm3": out.volume_mm3()},
        models={"out": out},
        summary=(
            f"relieved {relief.steps} layer{'' if relief.steps == 1 else 's'}; the first is {before - after:.3f} mm2 "
            f"smaller (inset {relief.insets_mm[0]:g} mm)"
        ),
        method="exact_mesh",
        accuracy={"abs_mm": 1e-6},
    )
