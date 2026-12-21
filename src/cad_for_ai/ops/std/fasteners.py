"""Metric threaded fasteners and washer envelopes."""

from __future__ import annotations

import math
from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import NonNegLength, PosLength
from cad_for_ai.lib.std import fasteners, threads

_ERRORS = ("E_PARAM_RANGE", "E_SCHEMA_INVALID", "E_DEP_MISSING", "E_TOO_LARGE", "E_GEOM_OP_FAILED")


@op(
    "std.screw",
    version="1.2.0",
    produces="any",
    cost="slow",
    stability="stable",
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
        "hand": Metric("enum", "right or left thread"),
        "lead_mm": Metric("mm", "signed axial advance for one positive revolution around +Z"),
        "reach_mm": Metric("mm", "signed projection past the grip stack"),
        "engagement_mm": Metric("mm", "axial intersection of the threaded shank and tapped region", priority=0),
        "engaged_turns": Metric("factor", "nominal thread engagement divided by pitch"),
        "shoulder_clearance_mm": Metric("mm", "distance from the plain shank end to the tapped entrance"),
        "bottom_clearance_mm": Metric("mm", "distance from tip to supplied usable depth"),
    },
    errors=(*_ERRORS, "E_PARAM_MISSING"),
    keywords=("metric bolt", "socket head cap screw", "hex head", "button head", "countersunk", "DIN 912", "ISO 4762"),
    examples=[
        Example(
            {"size": "M4", "kernel": "mesh"}, expect={"head_d_mm": (7, 0), "head_h_mm": (4, 0), "drive_s_mm": (3, 0)}
        ),
        Example(
            {
                "size": "M6",
                "length_mm": 32,
                "kernel": "mesh",
                "grip_mm": 20,
                "tap_depth_mm": 14,
                "min_engagement_mm": 10,
                "hand": "left",
            },
            expect={"engagement_mm": (12, 1e-8), "bottom_clearance_mm": (2, 1e-8), "lead_mm": (-1, 0)},
            note="A 20 mm stack leaves 12 nominal turns in a 14 mm usable tap depth.",
        ),
    ],
    validated_by=(
        "tests/ops/std/test_screw.py::test_cap",
        "tests/ops/std/test_screw.py::test_real_helix",
        "tests/ops/std/test_screw.py::test_stack_uses_actual_thread_interval",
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
    hand: Literal["right", "left"] = "right",
    grip_mm: NonNegLength | None = None,
    tap_depth_mm: PosLength | None = None,
    min_engagement_mm: PosLength | None = None,
) -> Result:
    """Make a metric screw with its tip at z=0 and head along +Z.

    Args:
        standard: ISO4762 socket, ISO4017 hex, ISO7380 button, ISO10642 countersunk or a screw table.
        size: coarse size, e.g. M4.
        length_mm: shank length. Includes the head for countersunk screws.
        thread: nominal cylinder with metadata or physical helical profile.
        kernel: B-rep or triangle mesh.
        hand: thread direction for the modelled helix or cosmetic record.
        grip_mm: axial distance from the head/shank junction to the tapped entrance, including washers.
        tap_depth_mm: usable depth from that entrance to a blind stop. Omit for a through thread.
        min_engagement_mm: required nominal axial overlap. Requires grip_mm.

    Notes:
        With grip_mm, checks positive engagement and clearance from the plain shank and any blind stop.
        The countersunk reference is the narrow end of the head. Allow separately for incomplete turns,
        chamfers, tolerances, material strength and the actual seating surface.
    """
    if grip_mm is None and (tap_depth_mm is not None or min_engagement_mm is not None):
        raise CadError("E_PARAM_MISSING", "The tapped entrance is unspecified.", "Supply grip_mm.", param="grip_mm")
    result = fasteners.screw(
        ctx, standard.strip(), size.strip().upper(), float(length_mm), thread == "modelled", kernel, hand=hand
    )
    if grip_mm is None:
        return result
    data = result.data
    # In tip coordinates the tapped interval is [reach - depth, reach].
    length = data["thread_length_mm"]
    reach = length + data["plain_length_mm"] - grip_mm
    bottom = max(0, reach - tap_depth_mm) if tap_depth_mm is not None else 0
    engagement = max(0.0, min(reach, length) - bottom)
    shoulder = grip_mm - data["plain_length_mm"]
    eps = 4 * math.ulp(max(length_mm, grip_mm))
    if abs(shoulder) <= eps:
        shoulder = 0.0
    if min_engagement_mm and engagement > 0 and abs(engagement - min_engagement_mm) <= eps:
        engagement = min_engagement_mm
    data.update(
        reach_mm=reach,
        engagement_mm=engagement,
        engaged_turns=engagement / data["pitch_mm"],
        shoulder_clearance_mm=shoulder,
    )
    result.checks.extend(
        [
            Check(
                "std.engagement_mm", engagement, min_engagement_mm or 0, ">=" if min_engagement_mm else ">", "mm", tol=0
            ),
            Check("std.shoulder_clearance_mm", shoulder, 0, ">=", "mm", tol=0),
        ]
    )
    if tap_depth_mm is not None:
        gap = tap_depth_mm - reach
        data["bottom_clearance_mm"] = 0.0 if abs(gap) <= eps else gap
        result.checks.append(Check("std.bottom_clearance_mm", data["bottom_clearance_mm"], 0, ">", "mm", tol=0))
    result.summary = f"{standard} {size} {hand}-hand, {engagement:g} mm nominal engagement, {reach:g} mm reach"[:155]
    return result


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
