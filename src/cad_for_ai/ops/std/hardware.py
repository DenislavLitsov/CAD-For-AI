"""Shaft hardware, sealing geometry, stock sections and single-start screw profiles."""

from __future__ import annotations

from typing import Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Percent, PosLength, ProfileRef


def _thread_result(ctx: Ctx, thread: Any, data: dict[str, Any], length: float, kernel: str, hand: str) -> Result:
    from cad_for_ai.lib.std import threads

    left = hand == "left"
    if kernel == "brep":
        ctx.require("brep")
        model = threads.brep_thread(thread, length, ctx.feature, left_hand=left)
        method, tolerance = "brep_sweep", 0.0001
    else:
        model, tolerance = threads.mesh_thread(
            thread, length, ctx.feature, float(ctx.settings.tess_tol_mm), int(ctx.settings.max_tris), left_hand=left
        )
        method = "tess"
    data.update(lead_mm=(-1 if left else 1) * thread.pitch, turns=length / thread.pitch)
    return Result(data=data, models={"out": model}, method=method, accuracy={"abs_mm": tolerance})


@op(
    "std.key",
    version="1.0.0",
    produces="mesh",
    returns={
        "t2_mm": Metric("mm", "depth of the hub keyway"),
        "length_mm": Metric("mm", "overall length including rounded ends"),
        "volume_mm3": Metric("mm3", "key volume"),
        "source": Metric("str", "key dimension reference"),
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
    stability="stable",
    cost="fast",
    errors=["E_PARAM_RANGE", "E_SCHEMA_INVALID", "E_GEOM_OP_FAILED"],
    keywords=["parallel key", "shaft key", "keyway", "DIN 6885", "round ends"],
    validated_by=["tests/ops/std/test_stock.py::test_key", "tests/ops/std/test_stock.py::test_bad_input"],
)
def key(ctx: Ctx, shaft_d_mm: PosLength, standard: str = "DIN6885A", length_mm: PosLength | None = None) -> Result:
    """Select and model a parallel key for a shaft.

    Args:
        shaft_d_mm: nominal shaft diameter.
        standard: parallel key standard and form.
        length_mm: key length, default selected from the standard.

    Notes:
        Form A has two rounded ends. The selected catalogue length can be overridden. Size the key for torque separately.
    """
    from cad_for_ai.lib.std.stock import key as build

    model, data = build(ctx, shaft_d_mm, standard, length_mm)
    return Result(data=data, models={"out": model}, method="tess", accuracy={"abs_mm": float(ctx.settings.tess_tol_mm)})


@op(
    "std.oring_groove",
    version="1.0.0",
    returns={
        "fill_pct": Metric("pct", "free ring volume as a percentage of the gland volume"),
        "mean_d_mm": Metric("mm", "assumed mean diameter"),
        "ring_volume_mm3": Metric("mm3", "free ring volume"),
        "groove_volume_mm3": Metric("mm3", "rectangular gland volume"),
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
    stability="stable",
    cost="fast",
    errors=["E_PARAM_RANGE"],
    keywords=["o-ring", "oring seal", "gland width", "radial squeeze", "seal groove"],
    validated_by=["tests/ops/std/test_stock.py::test_squeeze", "tests/ops/std/test_stock.py::test_bad_input"],
)
def oring_groove(
    ctx: Ctx,
    id_mm: PosLength,
    cs_mm: PosLength,
    kind: Literal["static_radial", "dynamic_radial", "face"] = "static_radial",
    depth_mm: PosLength | None = None,
    target_fill_pct: Percent = 75,
) -> Result:
    """Size an O-ring groove or calculate squeeze at a specified depth.

    Args:
        id_mm: free inside diameter of the ring.
        cs_mm: free cross-section diameter.
        kind: seal location and motion.
        depth_mm: groove depth to evaluate, otherwise selected by seal type.
        target_fill_pct: design volume fill between zero and 100.

    Notes:
        Assumes an unchanged mean diameter, rectangular gland and no swelling. Defaults use 20, 12 and 25 percent
        squeeze for static radial, dynamic radial and face seals. A pass establishes positive squeeze only.
    """
    from cad_for_ai.core.result import Check
    from cad_for_ai.lib.std.stock import seal

    data = seal(id_mm, cs_mm, kind, depth_mm, target_fill_pct)
    return Result(
        data=data,
        checks=[Check("std.squeeze_pct", data["squeeze_pct"], 0, ">", "pct", tol=0)],
        method="analytic",
        accuracy={"rel": 1e-10},
    )


@op(
    "std.unc",
    version="1.0.0",
    produces="any",
    returns={
        "lead_mm": Metric("mm", "signed advance per turn"),
        "turns": Metric("factor", "turn count along the specified length"),
        "d3_mm": Metric("mm", "diameter at rounded root"),
        "threads_per_inch": Metric("count", "threads per inch"),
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
    stability="stable",
    cost="slow",
    errors=["E_PARAM_RANGE", "E_TOO_LARGE", "E_DEP_MISSING", "E_GEOM_OP_FAILED", "E_SCHEMA_INVALID"],
    keywords=["UNC", "unified coarse", "inch thread", "imperial thread", "threads per inch"],
    validated_by=["tests/ops/std/test_stock.py::test_unc", "tests/ops/std/test_stock.py::test_bad_input"],
)
def unc(
    ctx: Ctx,
    size: str = "1/4-20",
    length_mm: PosLength = 20,
    kernel: Literal["mesh", "brep"] = "mesh",
    hand: Literal["right", "left"] = "right",
) -> Result:
    """Make a Unified National Coarse thread and report the dimensions in mm.

    Args:
        size: inch designation with threads per inch.
        length_mm: threaded length.
        kernel: mesh or B-rep output.
        hand: right for positive lead, left for negative.

    Notes:
        Basic 60-degree round-root external thread. Use a coarse designation such as #10-24 or 1/4-20.
        No class allowance, runout or chamfer. Compare fit tolerances separately.
    """
    from cad_for_ai.lib.std import threads

    thread, tpi = threads.unified(ctx, size)
    data = thread.dimensions()
    data.pop("d1_mm")
    data["threads_per_inch"] = tpi
    return _thread_result(ctx, thread, data, float(length_mm), kernel, hand)


@op(
    "std.trapezoidal",
    version="1.0.0",
    produces="any",
    returns={
        "lead_mm": Metric("mm", "signed advance per turn"),
        "turns": Metric("factor", "turn count along the specified length"),
        "clearance_mm": Metric("mm", "basic crest clearance"),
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
    stability="stable",
    cost="slow",
    errors=["E_PARAM_RANGE", "E_TOO_LARGE", "E_DEP_MISSING", "E_GEOM_OP_FAILED"],
    keywords=["lead screw", "trapezoidal thread", "DIN 103", "Tr8x2", "30 degree"],
    validated_by=["tests/ops/std/test_stock.py::test_trapezoid", "tests/ops/std/test_stock.py::test_bad_input"],
)
def trapezoidal(
    ctx: Ctx,
    spec: str = "Tr8x2",
    length_mm: PosLength = 50,
    kernel: Literal["mesh", "brep"] = "mesh",
    hand: Literal["right", "left"] = "right",
) -> Result:
    """Make a metric trapezoidal external thread.

    Args:
        spec: thread designation with nominal diameter and pitch.
        length_mm: threaded length.
        kernel: mesh or B-rep output.
        hand: right for positive lead, left for negative.

    Notes:
        Single-start 30-degree profile with flat root and crest. Nominal diameters follow the basic profile.
        No fit class, runout or fillet. Diameter and pitch are explicit, independent of catalogue availability.
    """
    from cad_for_ai.lib.std import threads

    thread = threads.trapezoid(spec)
    data = thread.dimensions()
    return _thread_result(ctx, thread, data, float(length_mm), kernel, hand)


@op(
    "std.pin",
    version="1.0.0",
    produces="mesh",
    returns={
        "chamfer_mm": Metric("mm", "axial allowance for each chamfer"),
        "end_d_mm": Metric("mm", "diameter at each end"),
        "shank_mm": Metric("mm", "length at full diameter"),
        "source": Metric("str", "pin reference"),
        "volume_mm3": Metric("mm3", "pin volume after end treatments", priority=0),
    },
    acceptance=[
        Case(
            {"standard": "ISO2338", "d_mm": 4, "length_mm": 20},
            {"volume_mm3": (251.327412287, 0.02)},
            "cylinder volume pi x 4^2 x 20 / 4 mm3 with 2 percent allowance for end chamfers",
        )
    ],
    stability="stable",
    cost="fast",
    errors=["E_PARAM_RANGE", "E_SCHEMA_INVALID", "E_GEOM_OP_FAILED"],
    keywords=["parallel dowel pin", "locating pin", "ISO 2338", "alignment pin"],
    validated_by=["tests/ops/std/test_stock.py::test_pin", "tests/ops/std/test_stock.py::test_bad_input"],
)
def pin(ctx: Ctx, standard: str = "ISO2338", d_mm: PosLength = 4, length_mm: PosLength = 20) -> Result:
    """Make a standard cylindrical locating pin.

    Args:
        standard: pin standard designation.
        d_mm: nominal diameter.
        length_mm: nominal pin length.

    Notes:
        Both ends have 15-degree chamfers. Nominal geometry only. Specify a tolerance and mating fit separately.
    """
    from cad_for_ai.lib.std.stock import pin as build

    model, data = build(ctx, standard, d_mm, length_mm)
    return Result(data=data, models={"out": model}, method="tess", accuracy={"abs_mm": float(ctx.settings.tess_tol_mm)})


@op(
    "std.retaining_ring",
    version="1.0.0",
    produces="mesh",
    returns={
        "free_id_mm": Metric("mm", "free ring bore"),
        "modeled_id_mm": Metric("mm", "modelled ring bore"),
        "plier_hole_mm": Metric("mm", "minimum hole diameter"),
        "source": Metric("str", "groove reference"),
        "volume_mm3": Metric("mm3", "volume of the ring model"),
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
    stability="stable",
    cost="fast",
    errors=["E_PARAM_RANGE", "E_SCHEMA_INVALID", "E_GEOM_OP_FAILED"],
    keywords=["snap ring", "circlip", "DIN 471", "external retaining ring", "groove"],
    validated_by=["tests/ops/std/test_stock.py::test_ring", "tests/ops/std/test_stock.py::test_bad_input"],
)
def retaining_ring(
    ctx: Ctx,
    standard: str = "DIN471",
    d_mm: PosLength = 10,
    seated: bool = True,
) -> Result:
    """Make a retaining ring and return the shaft groove dimensions.

    Args:
        standard: retaining ring standard designation.
        d_mm: nominal shaft diameter.
        seated: use the groove diameter for the ring bore. False uses its free diameter.

    Notes:
        The split band and plier ears approximate the ring envelope. Groove and free bore dimensions come from the table.
        Verify edge distance, permitted expansion and load with the supplier.
    """
    from cad_for_ai.lib.std.stock import ring as build

    model, data = build(ctx, standard, d_mm, seated)
    return Result(data=data, models={"out": model}, method="tess", accuracy={"abs_mm": float(ctx.settings.tess_tol_mm)})


@op(
    "std.extrusion",
    version="1.0.0",
    produces="mesh",
    returns={
        "iyy_mm4": Metric("mm4", "centroidal second moment about Y"),
        "volume_mm3": Metric("mm3", "ideal area times length"),
        "centroid_mm": Metric("mm", "centroid from lower left corner", shape="vec2"),
        "density_g_cm3": Metric("g_cm3", "density from material or null"),
        "area_mm2": Metric("mm2", "profile cross-sectional area", priority=0),
        "ixx_mm4": Metric("mm4", "second moment of area about the centroidal x axis", priority=0),
        "mass_g": Metric("g", "mass for the selected material"),
        "material_profile": Metric("ref", "effective material profile used to compute mass"),
    },
    acceptance=[
        Case(
            {"profile": "square20", "length_mm": 100},
            {"area_mm2": (400, 1e-6), "ixx_mm4": (13333.333333333, 1e-6)},
            "solid square of side 20 mm, A = 20^2 and Ixx = 20^4 / 12",
        )
    ],
    stability="stable",
    cost="fast",
    errors=["E_PARAM_RANGE", "E_PARAM_TYPE", "E_PROFILE_INVALID", "E_PROFILE_NOT_FOUND", "E_GEOM_OP_FAILED"],
    keywords=["bar stock", "rectangular tube", "extruded profile", "channel", "angle stock", "cross section", "mass"],
    validated_by=["tests/ops/std/test_stock.py::test_stock", "tests/ops/std/test_stock.py::test_bad_input"],
)
def extrusion(
    ctx: Ctx, profile: str = "square20", length_mm: PosLength = 100, material: ProfileRef | None = None
) -> Result:
    """Extrude a standard profile and report section properties.

    Args:
        profile: section designation, with square20 denoting a solid 20 mm square.
        length_mm: extrusion length.
        material: material profile for calculating mass. Defaults to the project material.

    Notes:
        Examples include square20, round16, rect40x20, tube20x2, box30x20x2, angle30x20x2 and i30x60x3x4.
        Centroid is from the lower left. The mesh is centred on it. Mass needs a material profile.
    """
    from cad_for_ai.lib.std.stock import extrusion as build

    model, data = build(ctx, profile, length_mm, material)
    return Result(data=data, models={"out": model}, method="tess", accuracy={"abs_mm": float(ctx.settings.tess_tol_mm)})
