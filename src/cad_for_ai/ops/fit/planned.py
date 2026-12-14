"""Reserved interface for tolerance chains with geometric tolerances."""

from __future__ import annotations

from typing import Any, Literal

from cad_for_ai.core.op import Case, Metric, interface


@interface(
    "fit.gdt_stack",
    version="1.0.0",
    returns={
        "min_mm": Metric("mm", "lower limit of the stack", priority=0),
        "max_mm": Metric("mm", "upper limit of the stack", priority=0),
        "range_mm": Metric("mm", "upper limit minus lower limit"),
    },
    acceptance=[
        Case(
            {
                "chain": [
                    {"name": "a", "nominal_mm": 10, "plus_mm": 0.1, "minus_mm": 0.1},
                    {"name": "b", "nominal_mm": 10, "plus_mm": 0.1, "minus_mm": 0.1},
                    {"name": "position", "position_d_mm": 0.2},
                ],
            },
            {"min_mm": (19.7, 1e-6), "max_mm": (20.3, 1e-6), "range_mm": (0.6, 1e-6)},
            "worst case at nominal 20 mm, each side adds 0.1 + 0.1 + 0.2 / 2 = 0.3 mm",
        )
    ],
)
def gdt_stack(chain: list[dict], method: Literal["worst", "rss"] = "worst") -> Any:
    """Combine dimensional and geometric tolerances in a linear stack (planned).

    Args:
        chain: dimension links as in fit.stackup or position links with position_d_mm, the diameter of the
            tolerance zone. A position link contributes its radius along the stack.
        method: worst case or root sum of squares.
    """
