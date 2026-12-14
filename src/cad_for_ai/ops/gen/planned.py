"""Reserved contracts of the gen namespace: typed signatures with one analytic acceptance case each; calling them
gives E_NOT_IMPLEMENTED with the plugin command."""

from __future__ import annotations

from typing import Any, Literal

from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.types import NonNegLength, Point3, PosLength, ProfileRef

_PI = 3.141592653589793


@interface(
    "gen.knob",
    version="1.0.0",
    returns={"volume_mm3": Metric("mm3", "volume of the knob", priority=0)},
    produces="mesh",
    acceptance=[
        Case(
            {"d_mm": 20, "h_mm": 10, "shaft_d_mm": 6},
            {"volume_mm3": (_PI * (10.0**2 - 3.0**2) * 10.0, 1e-3)},
            "a plain d20 h10 cylinder with a d6 bore: pi (10^2 - 3^2) 10 = 2858.849 mm3",
        )
    ],
)
def knob(
    d_mm: PosLength, h_mm: PosLength, shaft_d_mm: PosLength, grip: Literal["none", "knurl", "flutes"] = "none"
) -> Any:
    """A knob for a round shaft, plain, knurled or fluted (planned).

    Args:
        d_mm: outer diameter.
        h_mm: height.
        shaft_d_mm: bore diameter (through).
        grip: none, knurl (a diamond pattern) or flutes (axial grooves).

    Notes:
        Printed bore-up; the bore is shaft_d_mm as given (pass the shaft plus the fit you want).
    """


@interface(
    "gen.cable_clip",
    version="1.0.0",
    returns={
        "inner_d_mm": Metric("mm", "inner diameter of the clip", priority=0),
        "volume_mm3": Metric("mm3", "volume of the clip", priority=0),
    },
    produces="mesh",
    acceptance=[
        Case(
            {"cable_d_mm": 6, "clearance_mm": 0.2},
            {"inner_d_mm": (6.4, 1e-9)},
            "inner diameter = cable d + 2 clearance = 6 + 2 x 0.2 = 6.400",
        )
    ],
)
def cable_clip(
    cable_d_mm: PosLength, wall_mm: PosLength = 1.5, width_mm: PosLength = 8, clearance_mm: NonNegLength = 0.2
) -> Any:
    """A snap-in clip that holds a round cable (planned).

    Args:
        cable_d_mm: cable diameter.
        wall_mm: wall thickness of the ring.
        width_mm: width along the cable.
        clearance_mm: radial room round the cable.

    Notes:
        An open ring with an opening slightly narrower than the cable and a flat foot with a screw hole.
    """


@interface(
    "gen.grid_bin",
    version="1.0.0",
    returns={
        "outer_mm": Metric("mm", "outer size x, y, z", shape="vec3", priority=0),
        "volume_mm3": Metric("mm3", "volume of the bin", priority=0),
    },
    produces="mesh",
    acceptance=[
        Case(
            {"units_x": 2, "units_y": 1, "units_z": 3},
            {"outer_mm[0]": (83.5, 1e-9), "outer_mm[1]": (41.5, 1e-9)},
            "footprint = n x grid - clearance: 2 x 42 - 0.5 = 83.5 and 1 x 42 - 0.5 = 41.5",
        )
    ],
)
def grid_bin(
    units_x: int,
    units_y: int,
    units_z: int,
    grid_mm: PosLength = 42,
    height_unit_mm: PosLength = 7,
    clearance_mm: NonNegLength = 0.5,
) -> Any:
    """A storage bin sized in grid units for a modular base plate (planned).

    Args:
        units_x: grid units along x.
        units_y: grid units along y.
        units_z: height units.
        grid_mm: grid pitch.
        height_unit_mm: height of one unit.
        clearance_mm: total play per side pair (the footprint is n x grid - clearance).

    Notes:
        A generic modular grid (no specific commercial system's profile is copied).
    """


@interface(
    "gen.hinge_box",
    version="1.0.0",
    returns={
        "outer_mm": Metric("mm", "outer size x, y, z", shape="vec3", priority=0),
        "range_max_deg": Metric("deg", "how far the lid opens", priority=0),
    },
    produces="mesh",
    acceptance=[
        Case(
            {"inner_mm": [50, 30, 20], "wall_mm": 2.0},
            {"outer_mm[0]": (54.0, 1e-9), "outer_mm[1]": (34.0, 1e-9), "outer_mm[2]": (24.0, 1e-9)},
            "outer = inner + 2 wall; the hinge's clearance intent is print.pip_hinge's guaranteed gap: the printer's "
            "fit.pip_radial_mm less the pins' facet loss and 0.002 mm",
        )
    ],
)
def hinge_box(inner_mm: Point3, wall_mm: PosLength = 2.0, printer: ProfileRef = "printer:fdm_generic_0.4") -> Any:
    """A print-in-place box whose lid turns on a print.pip_hinge (planned).

    Args:
        inner_mm: inner space x, y, z.
        wall_mm: wall, floor and lid thickness.
        printer: printer profile (pip fits).

    Notes:
        Returns models.base and models.lid printed in place, the hinge's intents (clearance = fit.pip_radial_mm less
        the facet loss and 0.002 mm, as print.pip_hinge writes it) and its joint.
    """
