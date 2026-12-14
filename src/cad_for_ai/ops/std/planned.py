"""Reserved standard parts interfaces and their analytic or tabulated acceptance cases."""

from __future__ import annotations

from typing import Any, Literal

from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.types import Angle, NonNegLength, PosLength, ProfileRef


@interface(
    "std.gear_helical",
    version="1.0.0",
    produces="any",
    returns={
        "pitch_d_mm": Metric("mm", "transverse pitch diameter", priority=0),
        "lead_mm": Metric("mm", "axial advance for one turn of a tooth"),
    },
    acceptance=[
        Case(
            {"module_mm": 2, "teeth": 20, "helix_deg": 20, "width_mm": 10},
            {"pitch_d_mm": (42.567110899, 1e-6)},
            "normal module times tooth count divided by cos(beta) = 40 / cos(20 deg) mm",
        )
    ],
)
def gear_helical(
    module_mm: PosLength,
    teeth: int,
    helix_deg: Angle,
    width_mm: PosLength,
    pressure_deg: Angle = 20,
    kernel: Literal["mesh", "brep"] = "mesh",
) -> Any:
    """Make a helical gear from its normal module and helix angle (planned).

    Args:
        module_mm: normal module.
        teeth: tooth count.
        helix_deg: signed helix angle at the pitch cylinder.
        width_mm: axial face width.
        pressure_deg: normal pressure angle.
        kernel: mesh or B-rep output.
    """


@interface(
    "std.gear_bevel",
    version="1.0.0",
    produces="mesh",
    returns={
        "pitch_d_mm": Metric("mm", "pitch diameter at the large end", priority=0),
        "pitch_angle_deg": Metric("deg", "pitch cone half-angle", priority=0),
    },
    acceptance=[
        Case(
            {"module_mm": 2, "teeth": 20, "mate_teeth": 40},
            {"pitch_angle_deg": (26.565051177, 1e-6), "pitch_d_mm": (40, 1e-6)},
            "at right angles the pitch cone angle is atan(20/40), diameter = 2 x 20 mm",
        )
    ],
)
def gear_bevel(
    module_mm: PosLength, teeth: int, mate_teeth: int, shaft_angle_deg: Angle = 90, width_mm: PosLength = 10
) -> Any:
    """Make one bevel gear for a specified shaft angle and mating gear (planned).

    Args:
        module_mm: module at the large end.
        teeth: tooth count of this gear.
        mate_teeth: tooth count of its mate.
        shaft_angle_deg: included angle of the two axes.
        width_mm: face width measured along the pitch cone.
    """


@interface(
    "std.worm",
    version="1.0.0",
    returns={
        "lead_angle_deg": Metric("deg", "lead angle at the pitch cylinder", priority=0),
        "ratio": Metric("factor", "worm speed divided by wheel speed", priority=0),
        "lead_mm": Metric("mm", "axial advance per turn of the worm"),
    },
    acceptance=[
        Case(
            {"module_mm": 2, "starts": 1, "d_mm": 20, "wheel_teeth": 30},
            {"lead_angle_deg": (5.7105931375, 1e-6), "ratio": (30, 0), "lead_mm": (6.28318530718, 1e-6)},
            "one start gives lead 2 pi mm, angle atan(2/20) and reduction 30/1",
        )
    ],
)
def worm(module_mm: PosLength, starts: int, d_mm: PosLength, wheel_teeth: int) -> Any:
    """Calculate the lead and reduction ratio of a worm and wheel (planned).

    Args:
        module_mm: axial module of the worm.
        starts: number of thread starts.
        d_mm: worm pitch diameter.
        wheel_teeth: tooth count of the wheel.
    """


@interface(
    "std.pulley",
    version="1.0.0",
    produces="mesh",
    returns={"pitch_d_mm": Metric("mm", "diameter of the belt pitch circle", priority=0)},
    acceptance=[
        Case(
            {"profile": "GT2", "teeth": 20},
            {"pitch_d_mm": (12.7323954474, 1e-6)},
            "20 pitches of 2 mm give circumference 40 mm and diameter 40 / pi mm",
        )
    ],
)
def pulley(profile: str = "GT2", teeth: int = 20, width_mm: PosLength = 6, bore_mm: NonNegLength = 5) -> Any:
    """Make a synchronous belt pulley with a round bore (planned).

    Args:
        profile: belt profile and pitch designation.
        teeth: number of teeth.
        width_mm: belt face width.
        bore_mm: shaft bore diameter, zero for a solid hub.
    """


@interface(
    "std.sprocket",
    version="1.0.0",
    produces="mesh",
    returns={"pitch_d_mm": Metric("mm", "diameter through the chain roller centres", priority=0)},
    acceptance=[
        Case(
            {"chain": "08B", "teeth": 20},
            {"pitch_d_mm": (81.184155913, 1e-6)},
            "ISO 606 08B pitch 12.7 mm is a chord of the pitch circle, d = 12.7 / sin(180 deg / 20)",
        )
    ],
)
def sprocket(chain: str = "08B", teeth: int = 20) -> Any:
    """Make a roller-chain sprocket from a chain designation (planned).

    Args:
        chain: roller chain size designation.
        teeth: number of teeth.
    """


@interface(
    "std.key",
    version="1.0.0",
    produces="mesh",
    returns={
        "b_mm": Metric("mm", "key width", priority=0),
        "h_mm": Metric("mm", "key height", priority=0),
        "t1_mm": Metric("mm", "depth of the shaft keyway"),
    },
    acceptance=[
        Case(
            {"shaft_d_mm": 20},
            {"b_mm": (6, 0), "h_mm": (6, 0), "t1_mm": (3.5, 0)},
            "DIN 6885 form A, 17 < shaft diameter <= 22 mm, 6 x 6 mm key and 3.5 mm shaft keyway",
        )
    ],
)
def key(shaft_d_mm: PosLength, standard: str = "DIN6885A", length_mm: PosLength | None = None) -> Any:
    """Select and model a parallel key for a shaft (planned).

    Args:
        shaft_d_mm: nominal shaft diameter.
        standard: parallel key standard and form.
        length_mm: key length, default selected from the standard.
    """


@interface(
    "std.oring_groove",
    version="1.0.0",
    returns={
        "groove_width_mm": Metric("mm", "groove width"),
        "groove_depth_mm": Metric("mm", "groove depth"),
        "squeeze_pct": Metric("pct", "compression as a percentage of the free cross-section", priority=0),
    },
    acceptance=[
        Case(
            {"id_mm": 20, "cs_mm": 2, "depth_mm": 1.5},
            {"groove_depth_mm": (1.5, 1e-6), "squeeze_pct": (25, 1e-6)},
            "100 (2 - 1.5) / 2 = 25 percent compression",
        )
    ],
)
def oring_groove(
    id_mm: PosLength,
    cs_mm: PosLength,
    kind: Literal["static_radial", "dynamic_radial", "face"] = "static_radial",
    depth_mm: PosLength | None = None,
) -> Any:
    """Size an O-ring groove or calculate squeeze at a specified depth (planned).

    Args:
        id_mm: free inside diameter of the ring.
        cs_mm: free cross-section diameter.
        kind: seal location and motion.
        depth_mm: groove depth to evaluate, otherwise selected by seal type.
    """


@interface(
    "std.unc",
    version="1.0.0",
    produces="any",
    returns={
        "d_mm": Metric("mm", "major diameter", priority=0),
        "pitch_mm": Metric("mm", "axial thread pitch", priority=0),
        "d2_mm": Metric("mm", "pitch diameter"),
    },
    acceptance=[
        Case(
            {"size": "1/4-20"},
            {"d_mm": (6.35, 1e-6), "pitch_mm": (1.27, 1e-6)},
            "one inch = 25.4 mm, diameter = 25.4 / 4 and pitch = 25.4 / 20",
        )
    ],
)
def unc(size: str = "1/4-20", length_mm: PosLength = 20, kernel: Literal["mesh", "brep"] = "mesh") -> Any:
    """Make a Unified National Coarse thread and report the dimensions in mm (planned).

    Args:
        size: inch designation with threads per inch.
        length_mm: threaded length.
        kernel: mesh or B-rep output.
    """


@interface(
    "std.trapezoidal",
    version="1.0.0",
    produces="any",
    returns={
        "d_mm": Metric("mm", "major diameter"),
        "pitch_mm": Metric("mm", "axial thread pitch"),
        "d2_mm": Metric("mm", "pitch diameter", priority=0),
        "d3_mm": Metric("mm", "minor diameter of the external thread"),
    },
    acceptance=[
        Case(
            {"spec": "Tr8x2"},
            {"d_mm": (8, 1e-6), "pitch_mm": (2, 1e-6), "d2_mm": (7, 1e-6)},
            "ISO 2904, basic pitch diameter d2 = d - P / 2 = 8 - 2 / 2 mm",
        )
    ],
)
def trapezoidal(spec: str = "Tr8x2", length_mm: PosLength = 50, kernel: Literal["mesh", "brep"] = "mesh") -> Any:
    """Make a metric trapezoidal external thread (planned).

    Args:
        spec: thread designation with nominal diameter and pitch.
        length_mm: threaded length.
        kernel: mesh or B-rep output.
    """


@interface(
    "std.pin",
    version="1.0.0",
    produces="mesh",
    returns={"volume_mm3": Metric("mm3", "pin volume after end treatments", priority=0)},
    acceptance=[
        Case(
            {"standard": "ISO2338", "d_mm": 4, "length_mm": 20},
            {"volume_mm3": (251.327412287, 0.02)},
            "cylinder volume pi x 4^2 x 20 / 4 mm3 with 2 percent allowance for end chamfers",
        )
    ],
)
def pin(standard: str = "ISO2338", d_mm: PosLength = 4, length_mm: PosLength = 20) -> Any:
    """Make a standard cylindrical locating pin (planned).

    Args:
        standard: pin standard designation.
        d_mm: nominal diameter.
        length_mm: nominal pin length.
    """


@interface(
    "std.retaining_ring",
    version="1.0.0",
    produces="mesh",
    returns={
        "groove_d_mm": Metric("mm", "groove diameter", priority=0),
        "groove_w_mm": Metric("mm", "groove width"),
        "thickness_mm": Metric("mm", "ring thickness", priority=0),
    },
    acceptance=[
        Case(
            {"standard": "DIN471", "d_mm": 10},
            {"groove_d_mm": (9.6, 1e-6), "thickness_mm": (1, 0)},
            "DIN 471 row for a nominal shaft diameter of 10 mm",
        )
    ],
)
def retaining_ring(standard: str = "DIN471", d_mm: PosLength = 10) -> Any:
    """Make a retaining ring and return the shaft groove dimensions (planned).

    Args:
        standard: retaining ring standard designation.
        d_mm: nominal shaft diameter.
    """


@interface(
    "std.extrusion",
    version="1.0.0",
    produces="mesh",
    returns={
        "area_mm2": Metric("mm2", "profile cross-sectional area", priority=0),
        "ixx_mm4": Metric("mm4", "second moment of area about the centroidal x axis", priority=0),
        "mass_g": Metric("g", "mass for the selected material"),
    },
    acceptance=[
        Case(
            {"profile": "square20", "length_mm": 100},
            {"area_mm2": (400, 1e-6), "ixx_mm4": (13333.333333333, 1e-6)},
            "solid square of side 20 mm, A = 20^2 and Ixx = 20^4 / 12",
        )
    ],
)
def extrusion(profile: str = "square20", length_mm: PosLength = 100, material: ProfileRef | None = None) -> Any:
    """Extrude a standard profile and report section properties (planned).

    Args:
        profile: section designation, with square20 denoting a solid 20 mm square.
        length_mm: extrusion length.
        material: optional material profile for calculating mass.
    """
