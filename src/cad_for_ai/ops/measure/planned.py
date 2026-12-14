"""Reserved contracts of the measure namespace (declared now, implemented by plugins): measure.gdt.

A provider registers as x.<plugin>.gdt with implements="measure.gdt" (a plugin op); calling the interface before
then gives E_NOT_IMPLEMENTED with the scaffold command. The acceptance cases run as written (the contract kit passes
case params unchanged), on fixtures.
"""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import SolidIn


@interface(
    "measure.gdt",
    version="0.1.0",
    returns={
        "value_mm": Metric(
            "mm", "the measured tolerance zone: e.g. flatness = max - min distance to the best plane", priority=0
        ),
        "ok": Metric("bool", "value_mm within the frame's tolerance (tol_mm)", priority=0),
    },
    acceptance=[
        Case(
            params={"model": "fixture:box", "frame": {"type": "flatness", "target": "box.top", "tol_mm": 0.01}},
            expect={"value_mm": (0.0, 1e-9), "ok": (True, 0.0)},
            derivation="the top face of the 10 x 20 x 30 box is planar: every point lies on its best plane, so max "
            "minus min distance to the best plane is 0.000 (within tol_mm 0.01: ok)",
        ),
        Case(
            params={
                "model": "fixture:torus:major_mm=20,minor_mm=0.025",
                "frame": {"type": "flatness", "target": "all", "tol_mm": 0.01},
            },
            expect={"value_mm": (0.05, 1e-3), "ok": (False, 0.0)},
            derivation="a nominally flat ring with a 0.05 mm rise: the torus R 20, r 0.025 resting on z = 0 fills "
            "0 <= z <= 2 r = 0.05; the best plane is z = 0.025 and the points lie -0.025 .. +0.025 from it, so max "
            "minus min distance = 0.050 (> tol_mm 0.01: not ok); relative tolerance 1e-3 for the polygonal tube",
        ),
    ],
    accepts=("brep", "mesh"),
)
def gdt(ctx: Ctx, model: SolidIn, frame: dict) -> Result:
    """Evaluate a GD&T feature control frame (flatness, parallelism, position) on a solid.

    Args:
        model: the solid whose faces the frame controls.
        frame: {"type": "flatness" | "parallelism" | "position" | ..., "target": selector, "tol_mm": ..., "datums"}.
    """
    raise NotImplementedError("measure.gdt is a reserved contract")
