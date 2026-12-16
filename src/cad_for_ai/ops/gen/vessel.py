"""gen.vessel: an open-top vessel whose wall is equally wide on every print layer (section 8.6)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, PosLength, Unit

if TYPE_CHECKING:
    from cad_for_ai.lib.vessel import ribbon


@op(
    "gen.vessel",
    version="1.0.0",
    produces="mesh",
    returns={
        "wall_width_min_mm": Metric(
            "mm", "narrowest wall on any layer between floor and lip (exact slices)", priority=0
        ),
        "wall_width_max_mm": Metric("mm", "widest wall on any layer between floor and lip", priority=0),
        "capacity_ml": Metric("ml", "inner volume from the floor to the rim", priority=0),
        "volume_mm3": Metric("mm3", "material volume"),
    },
    cost="slow",
    stability="stable",
    errors=("E_EXPR_INVALID", "E_GEOM_OP_FAILED", "E_PARAM_RANGE"),
    keywords=("vase", "cup", "bowl", "pot", "container", "spiral vase", "ribbed", "lofted wall", "constant wall"),
    validated_by=(
        "tests/ops/gen/test_vessel.py::test_cylinder_wall_and_capacity",
        "tests/ops/gen/test_vessel.py::test_ribbed_twisted_wall_stays_constant",
        "tests/ops/gen/test_vessel.py::test_table_radius_and_flat_lip",
        "tests/ops/gen/test_vessel.py::test_bad_radius",
        "tests/ops/gen/test_vessel.py::test_twisted_capacity_is_the_meshs_cavity",
        "tests/ops/gen/test_vessel.py::test_quantity_radius",
    ),
    examples=[
        Example(
            {"mid_radius_mm": "30", "height_mm": 20, "wall_mm": 1.6, "floor_mm": 1.6},
            expect={
                "wall_width_min_mm": (1.6, 0.005),
                "wall_width_max_mm": (1.6, 0.005),
                "capacity_ml": (49.286, 0.01),
            },
            note="a cylinder r 30 (wall centre), wall 1.6: capacity pi 29.2^2 (20 - 1.6) / 1000 = 49.29 ml (288 columns)",
        )
    ],
)
def vessel(
    ctx: Ctx,
    mid_radius_mm: Annotated[str | list[list[float]], Unit("mm")],
    height_mm: PosLength,
    wall_mm: PosLength,
    floor_mm: PosLength,
    twist_deg: Angle = 0,
    lip: Literal["round", "flat"] = "round",
    layer_mm: PosLength = 0.2,
) -> Result:
    """Open-top vessel from a wall centre radius r(theta, z); equally wide wall on every layer.

    Args:
        mid_radius_mm: wall centre: string in z (mm), theta (deg), "30" a cylinder; or [[z_mm, r_mm]].
        height_mm: total height (rim top).
        wall_mm: wall width in the layer plane.
        floor_mm: floor thickness.
        twist_deg: pattern turn, bottom to top (spiral ribs).
        lip: round or flat.
        layer_mm: ring spacing.

    Notes:
        e.g. "30 + 2*sin(radians(6*theta))"; rings offset +-wall/2 in their plane, one per layer; widths on exact
        slices; chords within 0.002 mm; capacity exact for the mesh.
    """
    from cad_for_ai.kernel.layers import LayerPlan
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable
    from cad_for_ai.lib.vessel import ribbon

    spec = ribbon.VesselSpec(
        height_mm=float(height_mm),
        wall_mm=float(wall_mm),
        floor_mm=float(floor_mm),
        twist_deg=float(twist_deg),
        lip=str(lip),
        layer_mm=float(layer_mm),
    )
    radius = _radius(ctx, mid_radius_mm)
    ctx.progress(0.1, "building the rings")
    built = ribbon.build(radius, spec)
    feature = ctx.feature
    names = NameTable({k + 1: f"{feature}.{role}" for k, role in enumerate(ribbon.ROLES)})
    mesh = MeshModel.from_arrays(built.verts, built.tris, built.labels, names, feature=feature)
    if mesh.volume_mm3() <= 0:
        raise CadError("E_GEOM_OP_FAILED", "the vessel mesh encloses no volume", "check the radius and the sizes")
    ctx.progress(0.6, "measuring the wall on every layer")
    plan = LayerPlan(first_mm=spec.layer_mm, height_mm=spec.layer_mm)
    mids = plan.mids(spec.height_mm)
    wall_z = [float(z) for z in mids if spec.floor_mm < z < spec.lip_z]
    lo, hi, layers = ribbon.wall_widths(mesh.manifold, wall_z)
    if layers == 0:
        raise CadError(
            "E_GEOM_OP_FAILED",
            "no layer between the floor and the lip cuts a single ring wall",
            "check that the radius gives one closed wall at every height",
            param="mid_radius_mm",
        )
    cap_ml = built.capacity_mm3 / 1000.0
    return Result(
        data={
            "wall_width_min_mm": lo,
            "wall_width_max_mm": hi,
            "capacity_ml": cap_ml,
            "volume_mm3": mesh.volume_mm3(),
        },
        models={"out": mesh},
        summary=(
            f"vessel {spec.height_mm:g} mm, wall {lo:.3f}..{hi:.3f} mm on {layers} layers, "
            f"capacity {cap_ml:.2f} ml, {mesh.volume_mm3() / 1000.0:.2f} cm3"
        ),
        method="exact_mesh",
        accuracy={"abs_mm": ribbon.round_up(built.chord_mm + 1e-6), "rel": 1e-9},
    )


def _radius(ctx: Ctx, value: Any) -> ribbon.RadiusFn:
    """The radius function; a plain quantity string ("30 mm", "3 cm") is read as a constant radius in mm."""
    from cad_for_ai.lib.vessel import ribbon

    try:
        return ribbon.radius_function(value)
    except CadError as err:
        if not isinstance(value, str) or err.code != "E_EXPR_INVALID":
            raise
        try:
            number = ctx.convert(value, "mm", "mid_radius_mm")
        except CadError:
            raise err from None
        return ribbon.radius_function(repr(float(number)))
