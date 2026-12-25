"""print.pip_hinge: a print-in-place hinge on a horizontal axis, with fits, an optional stop and solid zones
(section 8.6)."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_error
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, Dir3, Point3, PosLength, ProfileRef

if TYPE_CHECKING:
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.model import Intent
    from cad_for_ai.lib.pip.hinge import HingeSolids

register_error(
    "W_PRINT_PIP_OVERHANG",
    exit=0,
    fix="keep |stop_deg| <= 45, or support the stop face",
    doc="a print-in-place joint leaves a face flatter than 45 deg over an air gap",
)
register_error(
    "W_PRINT_PIP_FUSE",
    exit=0,
    fix="use the fit or the stop_deg that the warning names",
    doc="a print-in-place joint's parts lie too close as printed: under two empty layers, or under the printer's gap",
)
register_error(
    "W_PRINT_PIP_LOOSE",
    exit=0,
    fix="put an a knuckle on both sides of a b knuckle (or b on both sides of a)",
    doc="a print-in-place joint's parts can slide apart along the axis",
)

SOURCE = "generator:print.pip_hinge"
ZONE_REACH_MM = 2.0


@op(
    "print.pip_hinge",
    version="1.0.0",
    produces="mesh",
    returns={
        "knuckles": Metric("count", "knuckles built", priority=0),
        "radial_gap_mm": Metric("mm", "pin-to-pocket gap square to the 45 deg facets (polygon-exact)", priority=0),
        "face_gap_mm": Metric("mm", "smallest gap between an a and a b knuckle face", priority=0),
        "min_gap_mm": Metric("mm", "smallest gap in the joint as printed, the stop face included", priority=0),
        "range_min_deg": Metric("deg", "joint range start (the printed pose is 0)", priority=0),
        "range_max_deg": Metric("deg", "joint range end; a stop holds on its own side only", priority=0),
        "stop_z_mm": Metric(
            "mm", "heights between which b lands on a's body at the stop: it must reach above the first", "list"
        ),
        "knuckle_r_mm": Metric("mm", "knuckle radius (the axis height must be at least this)"),
        "joint": Metric(
            "str",
            "revolute joint for asm.create: name kind parent child origin_mm axis range_deg (narrow it to what the "
            "bodies allow)",
            "map",
        ),
    },
    cost="fast",
    stability="stable",
    errors=("E_PARAM_RANGE",),
    keywords=("print in place", "hinge", "knuckle", "pin joint", "living joint", "folding", "lid hinge", "pip"),
    validated_by=(
        "tests/ops/print/test_pip_hinge.py::test_bad_inputs",
        "tests/ops/print/test_pip_hinge.py::test_radial_gap_at_13_angles",
        "tests/ops/print/test_pip_hinge.py::test_stop_lands_at_stop_deg",
        "tests/ops/print/test_pip_hinge.py::test_zone_holds_the_pins",
        "tests/ops/print/test_pip_hinge.py::test_no_flat_downward_face_over_air",
        "tests/ops/print/test_pip_hinge.py::test_intents_and_model_names",
        "tests/ops/print/test_pip_hinge.py::test_pins_must_reach_their_b_knuckle",
        "tests/ops/print/test_pip_gaps.py::test_the_gap_leaves_two_layers_of_the_printer_empty",
        "tests/ops/print/test_pip_gaps.py::test_a_small_stop_reports_the_gap_that_is_really_there",
        "tests/ops/print/test_pip_gaps.py::test_the_reply_tells_how_high_part_a_has_to_be",
        "tests/ops/print/test_pip_gaps.py::test_a_stop_holds_on_one_side_only",
        "tests/integration/test_moving_joints.py::test_the_hinge_of_the_guide_passes_its_own_checks",
    ),
    examples=[
        Example(
            {
                "origin_mm": [0, 0, 4],
                "knuckles": [
                    {"length_mm": 8, "part": "a"},
                    {"length_mm": 8, "part": "b"},
                    {"length_mm": 8, "part": "a"},
                ],
            },
            expect={"radial_gap_mm": (0.35, 1e-9), "face_gap_mm": (0.45, 1e-9)},
            note="knuckles a b a of 8 mm (0..24) on the x axis 4 mm above the bed, generic fits, free turn",
        )
    ],
)
def pip_hinge(
    ctx: Ctx,
    origin_mm: Point3,
    axis: Dir3 = "+x",
    *,
    knuckles: list[dict],
    pin_r_mm: PosLength = 2.0,
    fit_radial_mm: PosLength | None = None,
    fit_face_mm: PosLength | None = None,
    fit_bridge_mm: PosLength | None = None,
    stop_deg: Angle | None = None,
    printer: ProfileRef = "printer:fdm_generic_0.4",
) -> Result:
    """Print-in-place hinge: 45 deg pins, stop, zones.

    Args:
        origin_mm: axis point; z: height.
        axis: horizontal.
        knuckles: [{length_mm, part a|b, start_mm?}].
        pin_r_mm: pin radius.
        fit_radial_mm: pin gap.
        fit_face_mm: face gap.
        fit_bridge_mm: pin top gap.
        stop_deg: b lands on a.
        printer: fits, nozzle.

    Notes:
        p = (body - cut_p) + add_p; intents on out.
        stop_deg > 0: a's body on +w = z x axis, above stop_z_mm; other way free.
    """
    import numpy as np

    from cad_for_ai.kernel.guards import below
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable
    from cad_for_ai.lib.pip import hinge as lib
    from cad_for_ai.lib.pip.fit import Fit, guaranteed_gap, low_gaps, printer_gap, round_up, strand_layer, wider_for

    prof = ctx.profile(printer)
    # with a stop, a body of part a that is higher than the knuckles follows their round tops at the face gap
    over = ("radial",) if stop_deg is None else ("radial", "face")
    fit = Fit.from_printer(prof, fit_radial_mm, fit_face_mm, fit_bridge_mm, over=(*over, "bridge"))
    nozzle = float(prof.get("nozzle_mm") or 0.4)
    spec = lib.Hinge(
        origin=(float(origin_mm[0]), float(origin_mm[1]), float(origin_mm[2])),
        axis=(float(axis[0]), float(axis[1]), float(axis[2])),
        knuckles=lib.parse_knuckles(knuckles),
        pin_r=float(pin_r_mm),
        fit=fit,
        stop_deg=None if stop_deg is None else float(stop_deg),
        wall_mm=max(1.2, 3.0 * nozzle),
        min_engage_mm=max(2.5 * nozzle, fit.radial),
    )
    if spec.stop_deg is not None and not 0.0 < abs(spec.stop_deg) <= 90.0:
        raise CadError(
            "E_PARAM_RANGE",
            f"stop_deg must lie in [-90, 0) or (0, 90], not {spec.stop_deg:g}",
            "pass a stop within 90 deg, or none for a free turn (the bodies then stop the joint)",
            param="stop_deg",
            allowed=[-90, 90],
        )
    solids = lib.build(spec)
    feature = ctx.feature
    if spec.stop_deg is not None and abs(spec.stop_deg) > 45.0:
        tilt = 90.0 - abs(spec.stop_deg)
        ctx.warn("W_PRINT_PIP_OVERHANG", f"{feature}: the stop face of part a is {tilt:.1f} deg from the bed")
    layer = strand_layer(prof)
    if low := low_gaps(fit, layer, over):  # over the pins the radial fit leaves room enough
        ctx.warn("W_PRINT_PIP_FUSE", f"{feature}: {low}")
    keep = min(printer_gap(prof), fit.radial, fit.face)
    if solids.stop_gap is not None and spec.stop_deg and below(solids.stop_gap, keep):
        least = math.copysign(math.ceil(lib.least_stop(solids.knuckle_r, fit.face, keep) * 10.0) / 10.0, spec.stop_deg)
        ctx.warn(
            "W_PRINT_PIP_FUSE",
            f"{feature}: as printed, the stop face is {solids.stop_gap:.3g} mm from the knuckle and fuses with it: "
            f"stop_deg {'>=' if least > 0 else '<='} {least:g} keeps {keep:g} mm, or a wider fit_face_mm",
        )
    if len(set(solids.cone_dirs)) < 2:
        ctx.warn("W_PRINT_PIP_LOOSE", f"{feature}: all pins point one way, so part b can slide off along the axis")
    table = NameTable({k: f"{feature}.{name}" for name, k in solids.labels.items()})

    def model(m: Any) -> MeshModel:
        return MeshModel.from_manifold(m, feature=feature, names=table)

    u = [float(c) + 0.0 for c in np.round(solids.matrix[:3, 2], 12)]
    lo, hi = solids.range_deg
    shrink = spec.pin_r * (1.0 - math.cos(math.pi / spec.n)) / math.sqrt(2.0)
    made_for = prof.ref if prof.get("process", "fdm") == "fdm" else None
    intents = _intents(feature, guaranteed_gap(fit.radial, shrink), u, spec.origin[2], spec.stop_deg, solids, made_for)
    add_a = model(solids.add_a)
    out = model(solids.add_a + solids.add_b)
    joint = {
        "name": feature,
        "kind": "revolute",
        "parent": "a",
        "child": "b",
        "origin_mm": [float(c) for c in spec.origin],
        "axis": u,
        "range_deg": [lo, hi],
        "home_deg": 0.0,
    }
    models = {
        "out": out.evolve(intents=tuple(intents)),
        "add_a": add_a.evolve(intents=tuple(i for i in intents if i.kind == "solid_zone")),
        "cut_a": model(solids.cut_a),
        "add_b": model(solids.add_b),
        "cut_b": model(solids.cut_b),
        "zone": model(solids.zone),
    }
    motion = "free turn"
    data = {
        "knuckles": len(solids.knuckles),
        "radial_gap_mm": solids.radial_gap,
        "face_gap_mm": solids.face_gap,
        "min_gap_mm": min(g for g in (solids.radial_gap, solids.face_gap, solids.stop_gap) if g is not None),
        "range_min_deg": lo,
        "range_max_deg": hi,
        "knuckle_r_mm": solids.knuckle_r,
        "joint": joint,
    }
    if solids.stop_z is not None:
        data["stop_z_mm"] = list(solids.stop_z)
        above = f"if part a tops z {round_up(solids.stop_z[0]):.2f} mm"  # nobody has seen its body here
        motion = f"stop {spec.stop_deg:g} deg {above}, free the other way"
    grown = wider_for(fit, layer, "face")
    return Result(
        data=data,
        models=models,
        summary=(
            f"hinge {feature}: {len(solids.knuckles)} knuckles r {solids.knuckle_r:.2f} mm, radial gap {fit.radial:g} "
            f"mm{'' if grown else wider_for(fit, layer, 'radial')}, face gap {solids.face_gap:g} mm{grown}, {motion}"
        ),
        method="exact_mesh",
        accuracy={"abs_mm": 1e-6, "abs_deg": 0.01},
    )


def _intents(
    feature: str,
    min_gap: float,
    axis: list[float],
    axis_z: float,
    stop: float | None,
    solids: HingeSolids,
    printer: str | None,
) -> list[Intent]:
    from cad_for_ai.kernel.model import Intent
    from cad_for_ai.lib.pip.fit import round_up

    pin, pocket = f"{feature}.pin", f"{feature}.pocket"
    clearance: dict[str, Any] = {"min_gap_mm": float(min_gap)}
    if stop is not None:
        clearance.update({"joint": feature, "range_deg": list(solids.range_deg)})
    out = [
        Intent(
            f"{feature}_clearance",
            "clearance",
            (pin, pocket),
            clearance,
            why="the pins keep their gap in the pockets" + (" over the joint's range" if stop is not None else ""),
            source=SOURCE,
        ),
        Intent(
            f"{feature}_z_gap_layers",
            "z_gap_layers",
            (pin, pocket),
            {"min_layers": 2, **({"printer": printer} if printer else {})},
            why="two empty layers over the pins, or they fuse",
            source=SOURCE,
        ),
    ]
    if stop is not None and solids.stop_z is not None:
        low = round_up(solids.stop_z[0] - axis_z)  # seen from the axis, so it stays true when the hinge is moved
        bound = f"< {-low:.2f} mm below" if low < 0 else f"> {low:.2f} mm above"
        out.append(
            Intent(
                f"{feature}_stop",
                "stop",
                (f"{feature}.knuckle_a", f"{feature}.knuckle_b"),
                {"joint": feature, "at_deg": float(stop), "tol_deg": 0.5},
                why=f"part a's top must be {bound} the axis, on the side b folds to",
                source=SOURCE,
            )
        )
    out.append(
        Intent(
            f"{feature}_solid_zone",
            "solid_zone",
            (pin,),
            {"direction": axis, "reach_mm": ZONE_REACH_MM, "min_fill_ratio": 0.9, "min_along_ratio": 0.7},
            why="the pins carry the load: print them solid",
            source=SOURCE,
        )
    )
    return out
