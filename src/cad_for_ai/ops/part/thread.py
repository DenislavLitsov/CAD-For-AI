"""part.thread: a cosmetic (tag + intent) or modelled (helical sweep, beta) thread on a cylindrical face."""

from __future__ import annotations

import math
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn, OneFace, PosLength
from cad_for_ai.lib.part import features

_TAG_PREFIX = "thread_"
MARGIN = 0.1  # the groove body reaches this fraction of the pitch past the hole wall or boss surface
SELF_CHECK_REL = 0.02  # a modelled thread must remove the screw-motion volume within this


@op(
    "part.thread",
    version="1.0.0",
    returns={
        "d_mm": Metric("mm", "nominal (major) diameter", priority=0),
        "pitch_mm": Metric("mm", "thread pitch", priority=0),
        "length_mm": Metric("mm", "threaded length along the face"),
    },
    produces="brep",
    requires=("brep",),
    cost="slow",
    stability="beta",
    errors=("E_PARAM_TYPE", "E_PARAM_RANGE", "E_GEOM_OP_FAILED"),
    keywords=("tap", "screw thread", "metric thread", "cosmetic thread", "helix"),
    validated_by=(
        "tests/ops/part/test_thread.py::test_cosmetic_thread_takes_d_and_pitch_from_std_thread",
        "tests/ops/part/test_thread.py::test_cosmetic_thread_tag_and_intent_survive_later_ops",
        "tests/ops/part/test_thread.py::test_wrong_hole_size_and_flat_face_are_rejected",
        "tests/ops/part/test_thread.py::test_modelled_internal_thread_removes_the_screw_volume",
    ),
)
def thread(
    ctx: Ctx,
    model: BrepIn,
    face: OneFace,
    spec: str = "M6x1",
    length_mm: PosLength | None = None,
    modelled: bool = False,
) -> Result:
    """Thread a hole wall or a round boss: cosmetic record, or modelled helical groove (beta).

    Args:
        model: the solid.
        face: one cylindrical face: a hole wall (internal thread) or a boss (external thread).
        spec: thread designation such as M6x1; d and pitch come from std.thread.
        length_mm: threaded length from the face's start along its axis (default: the whole face).
        modelled: cut the real helical groove (beta; slow) instead of recording a cosmetic thread.

    Notes:
        Cosmetic: the face gets the tag thread_<k> and a dimension intent (the drilled or turned diameter the
        thread needs, measured as a diameter), and meta.threads records spec, d, pitch, length and side; the
        geometry is unchanged. Modelled (beta): the ISO 68-1 basic groove swept along the exact helix (fixed
        binormal), roles thread; internal threads need the tap-drill hole, external ones a boss at d.
    """
    from cad_for_ai.kernel.model import Intent, raw_ref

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
    res = ctx.call("std.thread", spec=spec, length_mm=length, internal=internal)
    data = dict(res.data)
    d = _required(data, "d_mm", spec)
    pitch = _required(data, "pitch_mm", spec)
    face_d = 2.0 * float(props.radius_mm or 0.0)
    _check_fit(internal, face_d, d, data, spec)
    feature = ctx.feature
    start, sense = features.thread_start(base, origin, axis, s0, s1, 0.5 * face_d, internal)
    if modelled:
        pts, _area, _rc = features.thread_profile(internal, d, pitch, 0.5 * face_d, MARGIN * pitch)
        run = axis * sense
        cutter = features.thread_cutter(pts, origin, run, float(start * sense), length, pitch, feature)
        cutter = _trim(cutter, origin + start * axis + length * run, run, feature)
        out = features.boolean(base, [cutter], "cut", feature=feature, ctx=ctx)
        _check_removed(base, out, pts, 0.5 * face_d, internal, length, pitch)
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
            why=f"{spec} {side} thread, {length:g} mm (part.thread)",
            source="op:part.thread",
        )
        threads = dict(base.meta.get("threads") or {})
        threads[tag] = {"spec": spec, "d_mm": d, "pitch_mm": pitch, "length_mm": length, "side": side, "face": name}
        out = base.evolve(
            tags={**base.tags, tag: name},
            intents=(*base.intents, intent),
            meta={**base.meta, "threads": threads},
        )
    result = {"d_mm": d, "pitch_mm": pitch, "length_mm": length}
    accuracy = dict(features.ACCURACY)
    return Result(data=result, models={"out": out}, method="exact_brep", accuracy=accuracy)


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


def _check_removed(
    base: Any, out: Any, pts: Any, r_surface: float, internal: bool, length: float, pitch: float
) -> None:
    """The groove of a screw motion removes length / pitch x A x 2 pi r_c (A, r_c: the profile part in the
    material); a boolean that misses it by more than SELF_CHECK_REL raises E_GEOM_OP_FAILED."""
    area, rc = features.groove_in_material(pts, r_surface, internal)
    expected = length / pitch * area * 2.0 * math.pi * rc
    removed = features.volume_of(base.shape) - features.volume_of(out.shape)
    if expected <= 0 or abs(removed - expected) > SELF_CHECK_REL * expected:
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"the modelled thread removed {removed:.3f} mm3 instead of {expected:.3f} mm3",
            "use a cosmetic thread (modelled=false); the helical boolean did not cut cleanly",
            param="modelled",
            retry={"modelled": False},
        )


def _trim(cutter: Any, end: Any, run: Any, feature: str) -> Any:
    """Cut the groove body off past the threaded length: everything beyond the plane at `end` along `run`."""
    tool = features.halfspace(end, run, cutter.size_mm() + 1.0, feature, "cap")
    return features.boolean(cutter, [tool], "cut", feature=feature)
