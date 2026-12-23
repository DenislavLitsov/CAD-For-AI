"""print.fit_gauge: one print-in-place sample per clearance, to find the fit a printer needs (section 8.6)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Lengths

COLS = ["fit_mm", "gap_mm", "x_mm"]


@op(
    "print.fit_gauge",
    version="1.0.0",
    produces="mesh",
    returns={
        "fits": Metric("table", "per sample, smallest fit first: fit_mm gap_mm (kernel min_gap) x_mm", "table", 0),
        "samples": Metric("count", "samples on the gauge", priority=1),
    },
    cost="fast",
    stability="stable",
    errors=("E_PARAM_RANGE",),
    keywords=("clearance test", "tolerance test", "calibration", "fit test", "print in place", "test print"),
    validated_by=(
        "tests/ops/print/test_fit_gauge.py::test_pin_gaps_equal_labels",
        "tests/ops/print/test_fit_gauge.py::test_slot_and_hinge_gaps_equal_labels",
        "tests/ops/print/test_fit_gauge.py::test_a_cut_corner_marks_the_smallest_fit",
        "tests/ops/print/test_fit_gauge.py::test_loose_hinge_samples_can_be_told_apart",
        "tests/ops/print/test_fit_gauge.py::test_bad_fits",
        "tests/ops/print/test_fit_gauge.py::test_hinge_gauge_takes_every_fit_up_to_2_mm",
    ),
    examples=[
        Example(
            {"fits_mm": [0.2, 0.3], "kind": "pin"},
            expect={"fits[0].gap_mm": (0.2, 1e-6), "fits[1].gap_mm": (0.3, 1e-6)},
            note="two d6 pins in their holes: each pin's clearance is its label",
        )
    ],
)
def fit_gauge(
    ctx: Ctx,
    fits_mm: Lengths = [0.2, 0.25, 0.3, 0.35, 0.4, 0.5],  # noqa: B006 - the 8.6 signature; never mutated
    kind: Literal["pin", "slot", "hinge"] = "pin",
) -> Result:
    """A fit gauge: one labelled print-in-place sample per clearance, smallest first.

    Args:
        fits_mm: clearances to try (each in (0, 2] mm, listed once).
        kind: pin = d6 pins in holes; slot = 4 mm keys in slots; hinge = small pip hinges (radial fit; pins and
            knuckles grow with large fits).

    Notes:
        Samples lie along x, smallest fit first. The plate of pins and slots has a cut corner at the smallest fit
        (face <feature>.mark). Hinge samples come off the bed one by one: the k-th has k notches in one leaf (in a
        long gauge a wide notch counts five). Faces are named <feature>.<role>[<fit>] (pin/hole, key/slot,
        hinge_a/hinge_b/mark), so the agent can measure any sample. gap_mm is the kernel's min_gap between the
        sample's two parts (polygon-exact construction: it equals the label). Print it with the printer's settings;
        the smallest sample that moves freely is the fit to use (fit.pip_radial_mm and others).
    """
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable
    from cad_for_ai.lib.pip import fit as lib
    from cad_for_ai.lib.pip import hinge as hinge_lib

    names: dict[int, str] = {}
    feature = ctx.feature
    solid, samples = lib.gauge(fits_mm, str(kind), names, feature, hinge_builder=hinge_lib.gauge_samples)
    gaps = lib.measured_gaps(samples)
    model = MeshModel.from_manifold(solid, feature=feature, names=NameTable(lib.names_table(names)))
    rows = [[s.fit_mm, g, s.x_mm] for s, g in zip(samples, gaps)]
    worst = max(abs(g - s.fit_mm) for s, g in zip(samples, gaps))
    agree = "equal their labels (< 1e-9 mm)" if worst < 1e-9 else f"within {worst:.2g} mm of their labels"
    marks = f" (1 to {len(samples)} notches)" if kind == "hinge" and len(samples) > 1 else ""
    return Result(
        data={"fits": {"cols": list(COLS), "rows": rows}, "samples": len(samples)},
        models={"out": model},
        summary=(
            f"{kind} gauge, {len(samples)} samples {', '.join(lib.fit_key(s.fit_mm) for s in samples)} mm{marks}; "
            f"measured gaps {agree}"
        ),
        method="exact_mesh",
        accuracy={"abs_mm": 1e-6},
    )
