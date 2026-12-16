"""measure.volume: enclosed volume of a solid and of each of its bodies (section 8.9)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import SolidIn


@op(
    "measure.volume",
    version="1.0.0",
    returns={
        "volume_mm3": Metric("mm3", "enclosed volume of all bodies (voids subtracted)", priority=0),
        "bodies": Metric("table", "per body: id (body index in kernel order) and volume_mm3", shape="table"),
    },
    accepts=("brep", "mesh"),
    cost="fast",
    stability="stable",
    keywords=("capacity", "size", "material volume", "bodies", "cm3"),
    validated_by=(
        "tests/ops/measure/test_volume.py::test_cube_and_prism_polygon_exact",
        "tests/ops/measure/test_volume.py::test_brep_exact_and_bodies",
        "tests/ops/measure/test_volume.py::test_hollow_sphere_void",
    ),
    examples=[
        Example({"model": "fixture:cube"}, expect={"volume_mm3": (1000.0, 1e-6)}),
        Example({"model": "fixture:two_boxes"}, expect={"volume_mm3": (2000.0, 1e-6)}),
    ],
)
def volume(ctx: Ctx, model: SolidIn) -> Result:
    """Enclosed volume of a solid and of each body (exact on B-reps, polygon-exact on meshes).

    Args:
        model: a B-rep (sheet parts: their metal) or a mesh.
    """
    from cad_for_ai.lib.measure import massprops, topology

    m = ctx.load(model)
    topology.warn_units(ctx, m)
    props = massprops.body_props(m)
    method, accuracy = massprops.accuracy_of(m)
    total = float(sum(p.volume_mm3 for p in props))
    rows = [[i, float(p.volume_mm3)] for i, p in enumerate(props)]
    text = f"volume {topology.fmt('volume_mm3', total, accuracy)} mm3"
    if len(props) > 1:
        text += f" in {len(props)} bodies"
    return Result(
        data={"volume_mm3": total, "bodies": {"cols": ["id", "volume_mm3"], "rows": rows}},
        method=method,
        accuracy=accuracy,
        summary=text,
    )
