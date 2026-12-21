"""Reserved standard parts interfaces and their analytic or tabulated acceptance cases."""

from __future__ import annotations

from typing import Any, Literal

from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.types import PosLength, ProfileRef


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
