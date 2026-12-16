"""part.shell: hollow a solid to a constant wall thickness, opening faces (section 8.4)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn, FaceSel, PosLength


@op(
    "part.shell",
    version="1.0.0",
    returns={
        "volume_mm3": Metric("mm3", "volume of the walls", priority=0),
        "min_wall_mm": Metric("mm", "wall thickness by construction (offset faces)"),
    },
    produces="brep",
    requires=("brep",),
    cost="slow",
    stability="stable",
    errors=("E_GEOM_OP_FAILED", "E_GEOM_EMPTY", "E_PARAM_TYPE"),
    keywords=("hollow", "wall", "enclosure", "thickness", "cup"),
    validated_by=(
        "tests/ops/part/test_shell.py::test_open_top_shell_of_a_box",
        "tests/ops/part/test_shell.py::test_inner_faces_are_named_after_their_faces",
        "tests/ops/part/test_shell.py::test_closed_shell_and_outward_shell",
        "tests/ops/part/test_shell.py::test_too_thick_shell_fails",
        "tests/ops/part/test_shell.py::test_outward_shell_with_an_open_face",
    ),
    examples=[
        Example(
            {"model": "fixture:box:kernel=brep", "open_faces": "box.top", "thickness_mm": 1},
            expect={"volume_mm3": (1824.0, 1e-3)},
        )
    ],
)
def shell(
    ctx: Ctx,
    model: BrepIn,
    *,
    open_faces: FaceSel | None = None,
    thickness_mm: PosLength,
    inward: bool = True,
) -> Result:
    """Hollow a solid to walls of constant thickness, opening the given faces.

    Args:
        model: the solid.
        open_faces: faces removed to open the shell (none: a closed solid with an inner void).
        thickness_mm: wall thickness.
        inward: walls grow inside the original surface (true) or outside it (false: the part grows).

    Notes:
        Roles inner[<face name>] for the inner wall offset from each face; the rim of an opened face keeps its
        name. min_wall_mm is the thickness the offset builds (corners are thicker).
    """
    from cad_for_ai.lib.part import features

    base = features.load_brep(ctx, model)
    ids: list[int] = []
    if open_faces is not None:
        ids = list(features.selected(ctx, open_faces, base, "face", "open_faces").ids)
    out = features.shell(base, ids, float(thickness_mm), inward=inward, feature=ctx.feature, ctx=ctx)
    data = {"volume_mm3": features.volume_of(out.shape), "min_wall_mm": float(thickness_mm)}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))
