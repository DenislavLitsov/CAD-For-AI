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

register_error(
    "W_PRINT_PIP_OVERHANG",
    exit=0,
    fix="keep |stop_deg| <= 45, or support the stop face",
    doc="a print-in-place joint leaves a face flatter than 45 deg over an air gap",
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
        "range_min_deg": Metric("deg", "joint range start (the printed pose is 0)", priority=0),
        "range_max_deg": Metric("deg", "joint range end", priority=0),
        "knuckle_r_mm": Metric("mm", "knuckle radius (the axis height must be at least this)"),
        "joint": Metric("str", "revolute joint for asm.create: name kind parent child origin_mm axis range_deg", "map"),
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
        knuckles: [{start_mm, length_mm, part a|b}].
        pin_r_mm: pin radius.
        fit_radial_mm: pin gap.
        fit_face_mm: face gap.
        fit_bridge_mm: pin top gap.
        stop_deg: b lands on a.
        printer: fits, nozzle.

    Notes:
        start_mm: along axis from origin_mm, default last end. p = (body - cut_p) + add_p; intents on out.
        stop_deg > 0: a's body on +w = z x axis.
    """
    import numpy as np

    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable
    from cad_for_ai.lib.pip import hinge as lib
    from cad_for_ai.lib.pip.fit import Fit, guaranteed_gap

    prof = ctx.profile(printer)
    fit = Fit.from_printer(prof, fit_radial_mm, fit_face_mm, fit_bridge_mm)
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
    if len(set(solids.cone_dirs)) < 2:
        ctx.warn("W_PRINT_PIP_LOOSE", f"{feature}: all pins point one way, so part b can slide off along the axis")
    table = NameTable({k: f"{feature}.{name}" for name, k in solids.labels.items()})

    def model(m: Any) -> MeshModel:
        return MeshModel.from_manifold(m, feature=feature, names=table)

    u = [float(c) + 0.0 for c in np.round(solids.matrix[:3, 2], 12)]
    lo, hi = solids.range_deg
    shrink = spec.pin_r * (1.0 - math.cos(math.pi / spec.n)) / math.sqrt(2.0)
    intents = _intents(feature, guaranteed_gap(fit.radial, shrink), u, spec.stop_deg, lo, hi)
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
    rng = f"{lo:g}..{hi:g} deg" if spec.stop_deg is not None else "free turn"
    return Result(
        data={
            "knuckles": len(solids.knuckles),
            "radial_gap_mm": solids.radial_gap,
            "face_gap_mm": solids.face_gap,
            "range_min_deg": lo,
            "range_max_deg": hi,
            "knuckle_r_mm": solids.knuckle_r,
            "joint": joint,
        },
        models=models,
        summary=(
            f"hinge {feature}: {len(solids.knuckles)} knuckles r {solids.knuckle_r:.2f} mm, radial gap "
            f"{fit.radial:g} mm, face gap {solids.face_gap:g} mm, {rng}"
        ),
        method="exact_mesh",
        accuracy={"abs_mm": 1e-6, "abs_deg": 0.01},
    )


def _intents(feature: str, min_gap: float, axis: list[float], stop: float | None, lo: float, hi: float) -> list[Intent]:
    from cad_for_ai.kernel.model import Intent

    pin, pocket = f"{feature}.pin", f"{feature}.pocket"
    clearance: dict[str, Any] = {"min_gap_mm": float(min_gap)}
    if stop is not None:
        clearance.update({"joint": feature, "range_deg": [lo, hi]})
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
            {"min_layers": 2},
            why="two empty layers over the pins, or they fuse",
            source=SOURCE,
        ),
    ]
    if stop is not None:
        out.append(
            Intent(
                f"{feature}_stop",
                "stop",
                (f"{feature}.knuckle_a", f"{feature}.knuckle_b"),
                {"joint": feature, "at_deg": float(stop), "tol_deg": 0.5},
                why="part b lands on part a at the stop",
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
