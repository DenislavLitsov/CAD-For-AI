"""Metric threaded fasteners and washer envelopes."""

from __future__ import annotations

import math
from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PosLength
from cad_for_ai.lib.std import fasteners, threads

_ERRORS = ("E_PARAM_RANGE", "E_SCHEMA_INVALID", "E_DEP_MISSING", "E_TOO_LARGE", "E_GEOM_OP_FAILED")


@op(
    "std.screw",
    version="1.1.0",
    produces="any",
    cost="slow",
    stability="beta",
    returns={
        "d_mm": Metric("mm", "nominal diameter", priority=0),
        "pitch_mm": Metric("mm", "coarse pitch"),
        "head_d_mm": Metric("mm", "head diameter or sharp hex across corners", priority=0),
        "head_h_mm": Metric("mm", "head height", priority=0),
        "thread_length_mm": Metric("mm", "length of the threaded region from the tip"),
        "plain_length_mm": Metric("mm", "unthreaded length below the head"),
        "overall_length_mm": Metric("mm", "end to end length including the head"),
        "drive_s_mm": Metric("mm", "key or wrench across flats"),
        "stress_area_mm2": Metric("mm2", "nominal tensile stress area"),
        "mass_g": Metric("g", "model volume at steel density 7.85 g/cm3"),
    },
    errors=_ERRORS,
    keywords=("metric bolt", "socket head cap screw", "hex head", "button head", "countersunk", "DIN 912", "ISO 4762"),
    examples=[
        Example(
            {"size": "M4", "kernel": "mesh"}, expect={"head_d_mm": (7, 0), "head_h_mm": (4, 0), "drive_s_mm": (3, 0)}
        )
    ],
    validated_by=(
        "tests/ops/std/test_screw.py::test_cap",
        "tests/ops/std/test_screw.py::test_real_helix",
        "tests/integration/test_imported_mesh_limits.py::test_reopened_screw_and_thread_follow_a_pitch_per_turn",
        "tests/ops/std/test_screw.py::test_custom_table",
        "tests/ops/std/test_screw.py::test_cosmetic_thread_face_ends_at_the_partial_thread_boundary",
    ),
)
def screw(
    ctx: Ctx,
    standard: str = "ISO4762",
    size: str = "M6",
    length_mm: PosLength = 20,
    thread: Literal["cosmetic", "modelled"] = "cosmetic",
    kernel: Literal["brep", "mesh"] = "brep",
) -> Result:
    """Make a metric screw with its tip at z=0 and head along +Z.

    Args:
        standard: ISO4762 socket, ISO4017 hex, ISO7380 button, ISO10642 countersunk or a screw table.
        size: coarse size, e.g. M4.
        length_mm: shank length. Includes the head for countersunk screws.
        thread: nominal cylinder with metadata or physical helical profile.
        kernel: B-rep or triangle mesh.
    """
    return fasteners.screw(ctx, standard.strip(), size.strip().upper(), float(length_mm), thread == "modelled", kernel)


@op(
    "std.nut",
    version="1.0.0",
    produces="any",
    cost="fast",
    stability="stable",
    returns={
        "s_mm": Metric("mm", "width across flats", priority=0),
        "m_mm": Metric("mm", "maximum thickness", priority=0),
        "e_mm": Metric("mm", "minimum width over corners per table"),
        "mass_g": Metric("g", "model volume at steel density 7.85 g/cm3"),
    },
    errors=_ERRORS,
    keywords=("metric hex nut", "jam nut", "ISO 4032", "ISO 4035", "thin nut"),
    examples=[Example({"kernel": "mesh"}, expect={"s_mm": (10, 0), "m_mm": (5.2, 0), "e_mm": (11.05, 0)})],
    validated_by=("tests/ops/std/test_nut.py::test_hex_nut",),
)
def nut(ctx: Ctx, standard: str = "ISO4032", size: str = "M6", kernel: Literal["brep", "mesh"] = "brep") -> Result:
    """Make a sharp-corner hex nut with a cosmetic nominal bore on +Z.

    Args:
        standard: ISO4032 regular, ISO4035 thin or a nut table.
        size: coarse size, e.g. M6.
        kernel: B-rep or triangle mesh.
    """
    size = size.strip().upper()
    _, row = fasteners.standard_row(ctx, "nut", standard, size)
    profile = threads.metric(ctx, size, True, 0)
    s, m, e = (fasteners.positive(row, key) for key in ("s_mm", "m_mm", "e_mm"))
    form, model = fasteners.ring(ctx, kernel, profile.d, 2 * s / math.sqrt(3), m, nut_s=s)
    data = {"s_mm": s, "m_mm": m, "e_mm": e, "mass_g": fasteners.steel_mass(model)}
    return form.result(model, data, f"{standard} {size} hex nut, {s:g} mm across flats, steel {data['mass_g']:.3g} g")


@op(
    "std.washer",
    version="1.0.0",
    produces="any",
    cost="fast",
    stability="stable",
    returns={
        "d1_mm": Metric("mm", "bore diameter", priority=0),
        "d2_mm": Metric("mm", "outer diameter", priority=0),
        "h_mm": Metric("mm", "nominal thickness", priority=0),
    },
    errors=_ERRORS,
    keywords=("flat washer", "metric washer", "ISO 7089", "ISO 7090", "chamfered washer"),
    examples=[Example({"kernel": "mesh"}, expect={"d1_mm": (6.4, 0), "d2_mm": (12, 0), "h_mm": (1.6, 0)})],
    validated_by=("tests/ops/std/test_washer.py::test_washer",),
)
def washer(ctx: Ctx, standard: str = "ISO7089", size: str = "M6", kernel: Literal["brep", "mesh"] = "brep") -> Result:
    """Make a normal-series metric washer on +Z with its flat bottom at z=0.

    Args:
        standard: ISO7089 plain, ISO7090 with a 45 degree outer chamfer or a washer table.
        size: mating screw size, e.g. M6.
        kernel: B-rep or triangle mesh.
    """
    size = size.strip().upper()
    form_name, row = fasteners.standard_row(ctx, "washer", standard, size)
    d1, d2, h = (fasteners.positive(row, key) for key in ("d1_mm", "d2_mm", "h_mm"))
    form, model = fasteners.ring(ctx, kernel, d1, d2, h, chamfer=form_name == "chamfer")
    data = {"d1_mm": d1, "d2_mm": d2, "h_mm": h}
    return form.result(model, data, f"{standard} {size} washer, {d1:g} mm ID x {d2:g} mm OD x {h:g} mm")
