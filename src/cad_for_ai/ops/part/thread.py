"""A cosmetic or modelled metric thread on a cylindrical face."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Annotated, Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import BrepIn, OneFace, PosLength, Range

_TAG_PREFIX = "thread_"
MARGIN = 0.1  # the groove body reaches this fraction of the pitch past the hole wall or boss surface
SELF_CHECK_REL = 0.02  # a modelled thread must remove the screw-motion volume within this
# where a modelled groove ends, in pitches past the face's end, tried in order until the cut is clean
OPEN_END = (0.25, 0.1, 0.375, 0.5, 0.15, -0.1, -0.2)  # try full-depth cuts before stopping short
CLOSED_END = (-0.1, -0.05, -0.2)  # stop short of a shoulder or a hole floor


@op(
    "part.thread",
    version="1.2.0",
    returns={
        "d_mm": Metric("mm", "nominal (major) diameter", priority=0),
        "pitch_mm": Metric("mm", "thread pitch", priority=0),
        "hand": Metric("enum", "helix direction, right or left"),
        "lead_mm": Metric("mm", "signed advance per positive revolution around direction"),
        "turns": Metric("factor", "resulting axial span divided by pitch"),
        "full_turns": Metric("count", "whole pitches contained in the resulting span", priority=0),
        "unused_wall_mm": Metric("mm", "cylindrical wall length beyond the actual end"),
        "length_mm": Metric("mm", "threaded length along the face"),
        "requested_length_mm": Metric("mm", "specified length or the full cylindrical wall length"),
        "end_relief_mm": Metric("mm", "distance left short of the requested end"),
        "start_mm": Metric("mm", "centre of the open end", "vec3"),
        "end_mm": Metric("mm", "axis point at the reported thread length", "vec3"),
        "direction": Metric("factor", "unit vector from the start to the threaded end", "vec3"),
        "internal": Metric("bool", "true for a bore, false for a boss"),
        "modelled": Metric("bool", "whether the groove was cut into the solid"),
        "volume_removed_mm3": Metric("mm3", "volume removed by the groove, zero for a cosmetic annotation"),
    },
    produces="brep",
    requires=("brep",),
    cost="slow",
    stability="stable",
    errors=("E_PARAM_TYPE", "E_PARAM_RANGE", "E_GEOM_OP_FAILED"),
    keywords=("tap", "screw thread", "metric thread", "cosmetic thread", "helix"),
    validated_by=(
        "tests/integration/test_imported_features.py::test_rotated_imported_tap_retains_the_entry_and_thread_volume",
        "tests/ops/part/test_thread.py::test_cosmetic_thread_takes_d_and_pitch_from_std_thread",
        "tests/ops/part/test_thread.py::test_cosmetic_thread_tag_and_intent_survive_later_ops",
        "tests/ops/part/test_thread.py::test_wrong_hole_size_and_flat_face_are_rejected",
        "tests/ops/part/test_thread.py::test_modelled_internal_thread_removes_the_screw_volume",
        "tests/ops/part/test_thread.py::test_modelled_external_thread_on_a_plain_boss",
        "tests/ops/part/test_thread.py::test_blind_tap_starts_at_the_open_end",
        "tests/ops/part/test_thread.py::test_left_hand_length_and_engagement",
    ),
    examples=[
        Example(
            {"model": "fixture:plate_holes:kernel=brep,n=1,d_mm=5", "face": "hole.wall[0]", "spec": "M6x1"},
            expect={"d_mm": (6, 0), "pitch_mm": (1, 0)},
        ),
        Example(
            {
                "model": "fixture:plate_holes:kernel=brep,n=1,d_mm=5",
                "face": "hole.wall[0]",
                "spec": "M6x1",
                "length_mm": 2.5,
                "hand": "left",
                "min_full_turns": 3,
            },
            expect={"lead_mm": (-1, 0), "full_turns": (2, 0), "turns": (2.5, 1e-8)},
            note="The requested cosmetic span contains only two complete pitches. The three-turn check fails.",
        ),
    ],
)
def thread(
    ctx: Ctx,
    model: BrepIn,
    face: OneFace,
    spec: str = "M6x1",
    length_mm: PosLength | None = None,
    modelled: bool = False,
    hand: Literal["right", "left"] = "right",
    min_full_turns: Annotated[int, Range(ge=1)] | None = None,
) -> Result:
    """Thread a hole wall or a round boss with a cosmetic record or a modelled helical groove.

    Args:
        model: the solid.
        face: a hole wall (internal) or a round boss (external).
        spec: designation such as M6x1; d and pitch from std.thread.
        length_mm: from the face's open end (default: the whole face).
        modelled: cut the helical groove.
        hand: right or left. The signed lead refers to the returned direction vector.
        min_full_turns: optionally require this many complete pitches after trimming.

    Notes:
        Cosmetic threads add a tag, a dimension intent and meta.threads. Modelled grooves can stop
        up to 0.2 pitch short of a face end. The screw-motion volume is checked within 2 percent.
        Full turns describe the axial span and exclude any prediction of manufactured thread strength.
    """
    from cad_for_ai.kernel.model import Intent, raw_ref
    from cad_for_ai.lib.part import features

    base = features.load_brep(ctx, model)
    sel = features.selected(ctx, face, base, "face", "face", one=True)
    fid = sel.ids[0]
    props = base.face_props(fid)
    origin, axis, s0, s1 = features.axial_extent(base, fid)
    internal = props.convex is False
    face_len = s1 - s0
    length = face_len if length_mm is None else float(length_mm)
    if length > face_len + 1e-6 * max(1.0, face_len):
        raise CadError(
            "E_PARAM_RANGE",
            f"length_mm {length:g} exceeds the face's length {face_len:.3f}",
            f"pass length_mm <= {face_len:.3f}",
            param="length_mm",
            retry={"length_mm": math.floor(face_len * 1000) / 1000},
        )
    res = ctx.call("std.thread", spec=spec, length_mm=length, internal=internal, hand=hand)
    data = dict(res.data)
    d = _required(data, "d_mm", spec)
    pitch = _required(data, "pitch_mm", spec)
    face_d = 2.0 * float(props.radius_mm or 0.0)
    _check_fit(internal, face_d, d, data, spec)
    feature = ctx.feature
    start, sense = features.thread_start(base, origin, axis, s0, s1, 0.5 * face_d, internal)
    requested = length
    entry = origin + start * axis
    run = axis * sense
    removed = 0.0
    if modelled and not features.open_beyond(
        base, origin, axis, start, -sense, 0.5 * face_d, internal, max(1e-3, 1e-4 * face_len)
    ):
        raise CadError(
            "E_PARAM_TYPE",
            "The cylindrical wall has no open end for the groove.",
            "Select an open bore or boss, or keep a cosmetic annotation.",
            param="face",
        )
    if props.area_mm2 < math.pi * face_d * face_len * (1 - 1e-6):
        if modelled:
            raise CadError(
                "E_PARAM_TYPE",
                "The selected cylinder is partial or interrupted.",
                "Select a complete cylindrical wall for a modelled thread.",
                param="face",
            )
        ctx.warn("W_ESTIMATE", "The chosen cylinder is partial or interrupted. Inspect the intended thread extent.")
    if modelled:
        pts, _area, _rc = features.thread_profile(internal, d, pitch, 0.5 * face_d, MARGIN * pitch)
        ends = _end_candidates(base, origin, axis, start + sense * length, sense, face_d, internal, length, face_len)
        # A whole-turn sweep can leave its two seams aligned. On blind taps the resulting
        # OCCT cut sometimes removes material outside the groove, even after an end trim.
        # Stagger the far seam in the discarded portion. The entry and trim stay fixed.
        sweep_length = length + 0.25 * pitch if ends == CLOSED_END else length
        cutter = features.thread_cutter(
            pts, origin, run, float(start * sense), sweep_length, pitch, feature, left_hand=hand == "left"
        )
        out, length, removed = _cut_groove(base, cutter, ends, entry, run, pts, face_d, internal, length, pitch, ctx)
    else:
        k = 1 + sum(1 for t in base.tags if t.startswith(_TAG_PREFIX))
        while f"{_TAG_PREFIX}{k}" in base.tags:
            k += 1
        tag = f"{_TAG_PREFIX}{k}"
        name = base.names.name(fid) or raw_ref(base, "face", fid)
        side = "internal" if internal else "external"
        intent = Intent(
            id=tag,
            kind="dimension",
            targets=(name,),
            params={"nominal_mm": face_d, "measure": "diameter"},
            why=f"{spec} {hand}-hand {side} thread, {length:g} mm (part.thread)",
            source="op:part.thread",
        )
        threads = dict(base.meta.get("threads") or {})
        threads[tag] = {
            "spec": spec,
            "d_mm": d,
            "pitch_mm": pitch,
            "length_mm": length,
            "side": side,
            "face": name,
            "hand": hand,
        }
        out = base.evolve(
            tags={**base.tags, tag: name},
            intents=(*base.intents, intent),
            meta={**base.meta, "threads": threads},
        )
    turns = length / pitch
    full_turns = math.floor(turns + 8 * math.ulp(turns))
    result = {
        "d_mm": d,
        "pitch_mm": pitch,
        "hand": hand,
        "lead_mm": pitch if hand == "right" else -pitch,
        "turns": turns,
        "full_turns": full_turns,
        "unused_wall_mm": max(0.0, face_len - length),
        "length_mm": length,
        "requested_length_mm": requested,
        "end_relief_mm": requested - length,
        "start_mm": entry.tolist(),
        "end_mm": (entry + length * run).tolist(),
        "direction": run.tolist(),
        "internal": internal,
        "modelled": modelled,
        "volume_removed_mm3": removed,
    }
    accuracy = dict(features.ACCURACY)
    checks = [] if min_full_turns is None else [Check("part.full_turns", full_turns, min_full_turns, ">=")]
    return Result(data=result, models={"out": out}, checks=checks, method="exact_brep", accuracy=accuracy)


def _required(data: dict[str, Any], key: str, spec: str) -> float:
    value = data.get(key)
    if value is None:
        raise CadError(
            "E_PARAM_RANGE", f"std.thread gives no {key} for {spec}", "pass a metric spec such as M6x1", param="spec"
        )
    return float(value)


def _check_fit(internal: bool, face_d: float, d: float, data: dict[str, Any], spec: str) -> None:
    """An internal thread needs a hole between the minor diameter and d; an external one a boss of about d."""
    tol = 0.05
    if internal:
        lo = data.get("d1_mm")
        if face_d >= d - 1e-9 or (lo is not None and face_d < float(lo) - tol):
            raise CadError(
                "E_PARAM_RANGE",
                f"the hole is d {face_d:.3f}; an internal {spec} thread needs one between the minor "
                f"diameter{'' if lo is None else f' {float(lo):.3f}'} and {d:g}",
                "drill the tap drill first (part.hole spec=... kind=tapped)",
                param="face",
            )
    else:
        lo = data.get("d3_mm")
        if face_d > d + tol or (lo is not None and face_d <= float(lo)):
            raise CadError(
                "E_PARAM_RANGE",
                f"the boss is d {face_d:.3f}; an external {spec} thread needs about d {d:g}",
                "turn the boss to the thread's nominal diameter",
                param="face",
            )


def _cut_groove(
    base: Any,
    cutter: Any,
    ends: Sequence[float],
    start_point: Any,
    run: Any,
    pts: Any,
    face_d: float,
    internal: bool,
    length: float,
    pitch: float,
    ctx: Ctx,
) -> tuple[Any, float, float]:
    """Cut the groove trimmed at each candidate end (fractions of the pitch past the threaded length) until the cut
    removes the screw-motion volume: length / pitch x A x 2 pi r_c (A, r_c: the profile part in the material)
    within SELF_CHECK_REL. Returns the model, threaded length and removed volume. E_GEOM_OP_FAILED when no
    candidate cuts cleanly (the OCCT boolean of a helical sweep is not always clean)."""
    from cad_for_ai.lib.part import features

    area, rc = features.groove_in_material(pts, 0.5 * face_d, internal)
    before = features.volume_of(base.shape)
    seen = []
    for extra in ends:
        ctx.check_cancel()
        threaded = length + min(extra, 0.0) * pitch
        if threaded <= 0:
            continue
        expected = threaded / pitch * area * 2.0 * math.pi * rc
        try:
            trimmed = _trim(cutter, start_point + (length + extra * pitch) * run, run, ctx.feature)
            out = features.boolean(base, [trimmed], "cut", feature=ctx.feature, ctx=ctx)
        except CadError as err:
            if err.code not in ("E_GEOM_OP_FAILED", "E_GEOM_EMPTY", "E_MODEL_INVALID"):
                raise
            seen.append("failed")
            continue
        removed = before - features.volume_of(out.shape)
        if expected > 0 and abs(removed - expected) <= SELF_CHECK_REL * expected:
            return out, threaded, removed
        seen.append(f"{removed:.3f}")
    expected = length / pitch * area * 2.0 * math.pi * rc
    raise CadError(
        "E_GEOM_OP_FAILED",
        f"the modelled thread removed {', '.join(seen)} mm3 instead of about {expected:.3f} mm3",
        "use a cosmetic thread (modelled=false); the helical boolean did not cut cleanly",
        param="modelled",
        retry={"modelled": False},
    )


def _end_candidates(
    base: Any,
    origin: Any,
    axis: Any,
    s_end: float,
    sense: float,
    face_d: float,
    internal: bool,
    length: float,
    face_len: float,
) -> tuple[float, ...]:
    """Where the groove may end, in pitches past the threaded length, tried in order: a thread to the face's end
    runs out into the air beyond an open end (a through hole, a free boss end) or stops short of a closed one (a
    shoulder, a hole floor), so the groove's end face never lies on or near a face of the part; a shorter thread
    stops at its length. The fallbacks stop up to 0.2 P short."""
    from cad_for_ai.lib.part import features

    if abs(length - face_len) > 1e-6 * max(1.0, face_len):
        return (0.0, -0.1)
    eps = max(1e-3, 1e-4 * face_len)
    if features.open_beyond(base, origin, axis, s_end, sense, 0.5 * face_d, internal, eps):
        return OPEN_END
    return CLOSED_END


def _trim(cutter: Any, end: Any, run: Any, feature: str) -> Any:
    """Cut the groove body off past the threaded length: everything beyond the plane at `end` along `run`."""
    from cad_for_ai.lib.part import features

    tool = features.halfspace(end, run, cutter.bbox(), feature, "cap")
    return features.boolean(cutter, [tool], "cut", feature=feature)
