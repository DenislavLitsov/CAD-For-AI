"""print.pip_swivel: a print-in-place swivel about a vertical axis, with fits, a stop and solid zones (section 8.6)."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, Point3, PosLength, ProfileRef

if TYPE_CHECKING:
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.model import Intent

SOURCE = "generator:print.pip_swivel"


@op(
    "print.pip_swivel",
    version="1.0.0",
    produces="mesh",
    returns={
        "neck_r_mm": Metric("mm", "radius of the narrow shaft under the pin head", priority=0),
        "ring_gap_mm": Metric("mm", "gap round the pin and between b's face and the ring (polygon-exact)", priority=0),
        "stop_deg": Metric("deg", "turn to each side at which the bodies meet", priority=0),
        "ring_r_mm": Metric("mm", "outer radius of the ring"),
        "ring_h_mm": Metric("mm", "height of the ring"),
        "joint": Metric("str", "revolute joint for asm.create: name kind parent child origin_mm axis range_deg", "map"),
    },
    cost="fast",
    stability="stable",
    errors=("E_PARAM_RANGE",),
    keywords=("print in place", "swivel", "pivot", "turntable", "rotating joint", "articulated", "vertical pin", "pip"),
    validated_by=(
        "tests/ops/print/test_pip_swivel.py::test_radial_gap_at_aligned_turns",
        "tests/ops/print/test_pip_swivel.py::test_bodies_meet_at_the_stop",
        "tests/ops/print/test_pip_swivel.py::test_zone_holds_pin_and_tongue",
        "tests/ops/print/test_pip_swivel.py::test_intents_names_and_scale",
        "tests/ops/print/test_pip_swivel.py::test_small_scale_is_refused",
        "tests/ops/print/test_pip_swivel.py::test_bad_inputs",
    ),
    examples=[
        Example(
            {"at_mm": [0, 0, 0]},
            expect={"neck_r_mm": (2.5, 1e-9), "ring_gap_mm": (0.35, 1e-9), "stop_deg": (30.0, 1e-9)},
            note="scale 1 (neck r 2.5) with the generic printer's fits, swinging 30 deg to each side",
        )
    ],
)
def pip_swivel(
    ctx: Ctx,
    at_mm: Point3,
    heading_deg: Angle = 0,
    scale: float = 1.0,
    fit_radial_mm: PosLength | None = None,
    fit_face_mm: PosLength | None = None,
    stop_deg: Angle | None = None,
    printer: ProfileRef = "printer:fdm_generic_0.4",
) -> Result:
    """Print-in-place swivel: a headed pin of part b in a ring of part a; b turns about z.

    Args:
        at_mm: axis foot (x, y) and base z.
        heading_deg: direction from the axis to part b.
        scale: size factor (neck radius 2.5 x scale); fits stay.
        fit_radial_mm: gap round pin and ring.
        fit_face_mm: gap beside the tongue.
        stop_deg: swing each way until the bodies meet (30).
        printer: fits, nozzle, layer.

    Notes:
        part = (body - cut_<p>) + add_<p>; models.out carries the intents. A scale too small for the fits is
        E_PARAM_RANGE (retry: the least scale).
    """
    import numpy as np

    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable
    from cad_for_ai.lib.pip import swivel as lib
    from cad_for_ai.lib.pip.fit import Fit, guaranteed_gap

    prof = ctx.profile(printer)
    fit = Fit.from_printer(prof, fit_radial_mm, fit_face_mm, None)
    stop = lib.DEFAULT_STOP_DEG if stop_deg is None else float(stop_deg)
    spec = lib.Swivel(
        x=float(at_mm[0]),
        y=float(at_mm[1]),
        z=float(at_mm[2]),
        heading_deg=float(heading_deg),
        fit=fit,
        scale=float(scale),
        stop_deg=stop,
        line_mm=float(prof.get("nozzle_mm") or 0.4),
        layer_mm=float(prof.get("layer_mm") or 0.2),
    )
    solids = lib.build(spec)
    sz = solids.sizes
    feature = ctx.feature
    table = NameTable({k: f"{feature}.{name}" for name, k in solids.labels.items()})

    def model(m: Any) -> MeshModel:
        return MeshModel.from_manifold(m, feature=feature, names=table)

    heading = math.radians(float(heading_deg))
    direction = [float(c) + 0.0 for c in np.round([math.cos(heading), math.sin(heading), 0.0], 12)]
    shrink = sz.head_r * (1.0 - math.cos(math.pi / sz.n))  # the head's facets turning between aligned poses
    reach = round(lib.JOIN_K * sz.neck_r, 6)
    intents = _intents(feature, guaranteed_gap(fit.radial, shrink), stop, direction, reach)
    joint = {
        "name": feature,
        "kind": "revolute",
        "parent": "a",
        "child": "b",
        "origin_mm": [float(at_mm[0]), float(at_mm[1]), float(at_mm[2])],
        "axis": [0.0, 0.0, 1.0],
        "range_deg": [-stop, stop],
        "home_deg": 0.0,
    }
    models = {
        "out": model(solids.add_a + solids.add_b).evolve(intents=tuple(intents)),
        "add_a": model(solids.add_a),
        "cut_a": model(solids.cut_a),
        "add_b": model(solids.add_b).evolve(intents=tuple(i for i in intents if i.kind == "solid_zone")),
        "cut_b": model(solids.cut_b),
        "zone": model(solids.zone),
    }
    return Result(
        data={
            "neck_r_mm": sz.neck_r,
            "ring_gap_mm": fit.radial,
            "stop_deg": stop,
            "ring_r_mm": sz.ring_r,
            "ring_h_mm": sz.ring_h,
            "joint": joint,
        },
        models=models,
        summary=(
            f"swivel {feature}: neck r {sz.neck_r:.2f} mm, ring r {sz.ring_r:.2f} x {sz.ring_h:.2f} mm, "
            f"gap {fit.radial:g} mm, stop +-{stop:g} deg"
        ),
        method="exact_mesh",
        accuracy={"abs_mm": 1e-6, "abs_deg": 0.01},
    )


def _intents(feature: str, min_gap: float, stop: float, direction: list[float], reach: float) -> list[Intent]:
    from cad_for_ai.kernel.model import Intent

    pin, cavity = f"{feature}.pin", f"{feature}.cavity"
    return [
        Intent(
            f"{feature}_clearance",
            "clearance",
            (pin, cavity),
            {"min_gap_mm": float(min_gap), "joint": feature, "range_deg": [-stop, stop]},
            why="the pin keeps its gap in the ring over the swing",
            source=SOURCE,
        ),
        Intent(
            f"{feature}_z_gap_layers",
            "z_gap_layers",
            (pin, cavity),
            {"min_layers": 2},
            why="two empty layers over the pin, or it fuses to the ring",
            source=SOURCE,
        ),
        Intent(
            f"{feature}_stop",
            "stop",
            (f"{feature}.ring", pin),
            {"joint": feature, "at_deg": float(stop), "tol_deg": 0.5},
            why="at the stop angle the two bodies touch flat on flat while the tongue still has room in its slot",
            source=SOURCE,
        ),
        Intent(
            f"{feature}_solid_zone",
            "solid_zone",
            (f"{feature}.pin+{feature}.tongue",),
            {"direction": direction, "reach_mm": float(reach), "min_fill_ratio": 0.9, "min_along_ratio": 0.7},
            why="the tongue and the pin's neck carry the pull: print them solid",
            source=SOURCE,
        ),
    ]
