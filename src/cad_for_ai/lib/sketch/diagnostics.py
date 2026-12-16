"""Diagnostic metadata shared by sketch operations and tool descriptions."""

from __future__ import annotations

from typing import Any

# Codes of the sketch package: the op modules that raise or report them register them with these exact values
# (register_error(code, **CODES[code]), register_finding(code, **FINDINGS[code])).
CODES: dict[str, dict[str, Any]] = {
    "E_SKETCH_CONFLICT": {
        "exit": 3,
        "fix": "remove or change one of the constraints the message names",
        "doc": "the sketch's constraints contradict each other (residual above 1e-6 mm after solving)",
    },
    "E_SKETCH_UNDER": {
        "exit": 3,
        "fix": "add dimensions or fixes on the entities listed in free, or pass require=any",
        "doc": "the sketch is under-constrained and require=well was asked",
    },
    "W_SKETCH_POLYLINE": {
        "exit": 0,
        "fix": "offset by less, or simplify the outline, to keep exact arcs",
        "doc": "the result lost its true arcs: polylines at tess_tol_mm",
    },
}
FINDINGS: dict[str, dict[str, str]] = {
    "SKETCH_OPEN_END": {"unit": "mm", "doc": "an outline chain ends without closing; size = gap to the next open end"},
    "SKETCH_SELF_INTERSECTION": {"unit": "count", "doc": "two outline entities cross or touch away from a shared end"},
    "SKETCH_BRANCH": {"unit": "count", "doc": "three or more outline entities meet at one point (ambiguous profile)"},
    "SKETCH_KERF_HOLE_LOST": {
        "unit": "mm",
        "doc": "a hole narrower than the kerf cannot be cut and is left out of the tool path; size = its width",
    },
    "SKETCH_KERF_GAP": {
        "unit": "mm",
        "doc": "two contours closer than the kerf: their tool paths overlap; size = the gap between the contours",
    },
}
