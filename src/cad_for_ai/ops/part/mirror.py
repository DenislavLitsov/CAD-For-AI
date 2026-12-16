"""part.mirror: mirror a B-rep about a plane, keeping or dropping the original (section 8.4)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn, PlaneSpec


@op(
    "part.mirror",
    version="1.0.0",
    returns={"volume_mm3": Metric("mm3", "volume of the result", priority=0)},
    produces="brep",
    requires=("brep",),
    cost="fast",
    stability="stable",
    errors=("E_PARAM_TYPE", "E_GEOM_OP_FAILED"),
    keywords=("symmetry", "reflect", "symmetric half"),
    validated_by=(
        "tests/ops/part/test_mirror.py::test_mirror_a_box_off_the_plane_doubles_the_volume",
        "tests/ops/part/test_mirror.py::test_half_model_mirrored_onto_itself_merges",
        "tests/ops/part/test_mirror.py::test_mirror_names_and_keep_original_false",
        "tests/ops/part/test_mirror.py::test_a_face_given_as_plane_gets_a_retry",
    ),
    examples=[
        Example(
            {"model": "fixture:box:kernel=brep", "plane": "plane:x=10"},
            expect={"volume_mm3": (12000.0, 1e-3)},
        )
    ],
)
def mirror(ctx: Ctx, model: BrepIn, plane: PlaneSpec = "yz", keep_original: bool = True) -> Result:
    """Mirror a solid about a plane; with keep_original the image is united with it.

    Args:
        model: the solid.
        plane: the mirror plane: xy, yz, xz, plane:x=5, or plane(<planar face>).
        keep_original: unite the image with the original (false: the image alone).

    Notes:
        The image of face N is <feature>.mirror[N]; original faces keep their names, and a face merged with its
        image across the plane keeps the original's name.
    """
    from cad_for_ai.lib.part import features

    base = features.load_brep(ctx, model)
    origin, normal = features.plane_of(ctx, plane, base, "plane")
    out = features.mirror(base, origin, normal, keep_original=keep_original, feature=ctx.feature, ctx=ctx)
    data = {"volume_mm3": features.volume_of(out.shape)}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))
