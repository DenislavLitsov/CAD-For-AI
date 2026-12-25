"""print.pip_swivel: a print-in-place swivel about a vertical axis, with fits, a stop and solid zones (section 8.6)."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import register_error
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, Point3, PosLength, ProfileRef

if TYPE_CHECKING:
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.model import Intent
    from cad_for_ai.lib.pip.swivel import Swivel, SwivelSizes

register_error(
    "W_PRINT_PIP_BRIDGE",
    exit=0,
    fix="use a smaller stop_deg or a smaller scale, as the warning says",
    doc="the ring of a print-in-place swivel spans more over the tongue's slot than the gap below it takes",
)

SOURCE = "generator:print.pip_swivel"
# A bridge of bridge_max_mm sags one to two layers, and printer profiles leave three below it (fit.pip_bridge_mm). It
# sags with the square of its span, so the ring reaches the tongue from sqrt(3 / 2) times that length on.
SPAN_K = math.sqrt(1.5)


@op(
    "print.pip_swivel",
    version="1.0.0",
    produces="mesh",
    returns={
        "neck_r_mm": Metric("mm", "radius of the narrow shaft under the pin head", priority=0),
        "ring_gap_mm": Metric("mm", "gap round the pin and between b's face and the ring (polygon-exact)", priority=0),
        "min_gap_mm": Metric("mm", "smallest gap in the joint as printed, the stop faces included", priority=0),
        "stop_deg": Metric("deg", "turn to each side at which the bodies meet", priority=0),
        "ring_span_mm": Metric("mm", "free span of the ring's first layers over the tongue's slot", priority=0),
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
        "tests/ops/print/test_pip_gaps.py::test_the_gap_leaves_two_layers_of_the_printer_empty",
        "tests/ops/print/test_pip_gaps.py::test_a_small_swing_reports_the_gap_of_the_bodies",
        "tests/ops/print/test_pip_gaps.py::test_the_reply_tells_how_far_the_ring_hangs_free",
        "tests/integration/test_moving_joints.py::test_the_swivel_of_the_guide_passes_its_own_checks",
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
        E_PARAM_RANGE (retry: the least scale). The ring prints in the air over ring_span_mm; too far warns.
    """
    import numpy as np

    from cad_for_ai.kernel.guards import below
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable
    from cad_for_ai.lib.pip import swivel as lib
    from cad_for_ai.lib.pip.fit import Fit, guaranteed_gap, low_gaps, printer_gap, strand_layer, wider_for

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
    layer = strand_layer(prof)
    if low := low_gaps(fit, layer, ("radial",)):
        ctx.warn("W_PRINT_PIP_FUSE", f"{feature}: {low}")
    rest, keep = lib.rest_gap(sz, stop), min(printer_gap(prof), fit.radial)
    if below(rest, keep):
        least = math.ceil(lib.least_stop(sz, keep) * 10.0) / 10.0
        ctx.warn(
            "W_PRINT_PIP_FUSE",
            f"{feature}: as printed, the stop faces of the two bodies are {rest:.3g} mm apart and fuse: "
            f"stop_deg >= {least:g} keeps {keep:g} mm",
        )
    span, bridges = lib.ring_span(sz, stop), float(prof.get("bridge_max_mm") or 10.0)
    if layer and span > SPAN_K * bridges:  # powder and resin hold the ring
        ctx.warn("W_PRINT_PIP_BRIDGE", f"{feature}: {_too_far(spec, sz, span, bridges, keep)}")
    table = NameTable({k: f"{feature}.{name}" for name, k in solids.labels.items()})

    def model(m: Any) -> MeshModel:
        return MeshModel.from_manifold(m, feature=feature, names=table)

    heading = math.radians(float(heading_deg))
    direction = [float(c) + 0.0 for c in np.round([math.cos(heading), math.sin(heading), 0.0], 12)]
    shrink = sz.head_r * (1.0 - math.cos(math.pi / sz.n))  # the head's facets turning between aligned poses
    reach = round(lib.JOIN_K * sz.neck_r, 6)
    made_for = prof.ref if prof.get("process", "fdm") == "fdm" else None
    intents = _intents(feature, guaranteed_gap(fit.radial, shrink), stop, sz.ring_r, direction, reach, made_for)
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
    roof = f", {fit.bridge:g} mm over the tongue" if "bridge" in fit.widened else ""
    return Result(
        data={
            "neck_r_mm": sz.neck_r,
            "ring_gap_mm": fit.radial,
            "min_gap_mm": min(fit.radial, lib.tongue_gap(sz, stop), rest),
            "stop_deg": stop,
            "ring_span_mm": span,
            "ring_r_mm": sz.ring_r,
            "ring_h_mm": sz.ring_h,
            "joint": joint,
        },
        models=models,
        summary=(
            f"swivel {feature}: neck r {sz.neck_r:.2f} mm, ring r {sz.ring_r:.2f} x {sz.ring_h:.2f} mm, "
            f"gap {fit.radial:g} mm{roof}{wider_for(fit, layer, 'radial', 'bridge')}, stop +-{stop:g} deg, "
            f"spans {span:.3g} mm over its slot"
        ),
        method="exact_mesh",
        accuracy={"abs_mm": 1e-6, "abs_deg": 0.01},
    )


def _too_far(spec: Swivel, sz: SwivelSizes, span: float, bridges: float, keep: float) -> str:
    """What the warning about the ring's span says, with a stop or a scale that stays within the limit."""
    from cad_for_ai.lib.pip import swivel as lib

    limit = SPAN_K * bridges
    stops = [k for k in range(math.ceil(lib.least_stop(sz, keep)), 91) if lib.ring_span(sz, k) <= limit]

    def fits(scale: float) -> bool:
        return lib.ring_span(lib.sizes(scale, sz.fit, sz.line, sz.layer, sz.n), spec.stop_deg) <= limit

    first = math.ceil(lib.min_scale(sz.fit, sz.line, sz.layer, sz.n) * 100.0)
    scales = [k / 100.0 for k in range(first, math.floor(spec.scale * 100.0) + 1) if fits(k / 100.0)]
    ways = [f"stop_deg <= {max(stops)}"] if stops else []
    ways += [f"scale <= {max(scales):g}"] if scales else []
    advice = " or ".join(ways) + " stays within it" if ways else "use a smaller stop_deg and a smaller scale"
    return (
        f"the ring spans {span:.3g} mm in the air over the tongue's slot, the printer bridges {bridges:g} mm. Its "
        f"first layers can sag onto the tongue: {advice}"
    )


def _intents(
    feature: str, min_gap: float, stop: float, ring_r: float, direction: list[float], reach: float, printer: str | None
) -> list[Intent]:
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
            {"min_layers": 2, **({"printer": printer} if printer else {})},
            why="two empty layers over the pin, or it fuses to the ring",
            source=SOURCE,
        ),
        *(
            Intent(
                name,
                "stop",
                (f"{feature}.ring", pin),
                {"joint": feature, "at_deg": at_deg, "tol_deg": 0.5},
                why=f"both bodies must stand beside the ring (r {ring_r:.2f} mm) to meet",
                source=SOURCE,
            )
            for name, at_deg in ((f"{feature}_stop", float(stop)), (f"{feature}_stop_minus", -float(stop)))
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
