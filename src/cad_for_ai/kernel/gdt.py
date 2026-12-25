"""Face-bound geometric tolerance controls shared by drawings and measurements."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.errors import CadError

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.model import Model, Selection

KINDS = ("flatness", "parallelism", "position")


@dataclass(frozen=True)
class Control:
    kind: str
    tolerance: float
    ref: str
    target: Selection | None
    datum: str | None
    reference: Selection | None


def control(ctx: Ctx, solid: Model, raw: dict, *, annotation: bool = False) -> Control:
    """Resolve all selectors against the same revision before processing geometry."""

    def read(key: str, alt: str, default: Any = None) -> Any:
        if key in raw and alt in raw:
            raise CadError("E_PARAM_CONFLICT", f"both {key} and {alt} supplied", f"keep only {key}", param="frame")
        return raw.get(key, raw.get(alt, default))

    def resolve(name: str) -> Selection:
        if not isinstance(name, str) or not name.strip():
            raise CadError("E_PARAM_TYPE", "invalid face selector", "use a face name", param="frame")
        selection = ctx.entities(name, solid)
        if selection.kind != "face" or selection.frame is not None:
            raise CadError(
                "E_PARAM_TYPE",
                "control points to a non-face",
                "select faces on the specified model",
                param="frame",
            )
        if not selection.ids:
            raise CadError("E_REF_NOT_FOUND", "empty face selection", "check model.faces", param="frame")
        return selection

    fields = {"kind", "type", "value_mm", "tol_mm", "ref", "target", "datum", "datums"}
    kind = read("kind", "type")
    if kind not in KINDS:
        raise CadError(
            "E_PARAM_RANGE",
            "unknown tolerance type",
            "use flatness, parallelism or position",
            param="frame",
            allowed=list(KINDS),
        )
    if kind == "position" and not annotation:
        fields.update(("nominal_mm", "axis"))
    if set(raw) - fields:
        raise CadError(
            "E_PARAM_RANGE",
            "unsupported frame fields",
            "use the supported controls without modifiers",
            param="frame",
            allowed=sorted(fields),
        )
    tol = read("value_mm", "tol_mm")
    if type(tol) not in (int, float, str):
        raise CadError("E_PARAM_TYPE", "missing or invalid tolerance", "give a positive tolerance in mm", param="frame")
    value = ctx.convert(tol, "mm", "frame.tol_mm")
    if not 0 < value < math.inf:
        raise CadError("E_PARAM_RANGE", "invalid tolerance", "give a finite positive tolerance", param="frame")
    ref = read("ref", "target")
    if isinstance(ref, str) and ref.strip():
        ref = ctx.selector(ref, solid)  # the drawing shows it, and finds the number of the hole by it
    target = None if ref == "all" and not annotation and kind != "position" else resolve(ref)
    if target and (annotation or kind == "position"):
        target.one()
    datum = read("datum", "datums", [])
    if isinstance(datum, str):
        datum = [datum]
    if not isinstance(datum, list) or len(datum) > 1:
        raise CadError(
            "E_PARAM_TYPE", "expected at most one planar datum", "give one face name in datums", param="frame"
        )
    if (kind == "flatness" and datum) or (kind == "parallelism" and not datum):
        raise CadError(
            "E_PARAM_CONFLICT", "wrong datum count", "flatness takes no datum and parallelism needs one", param="frame"
        )
    base = resolve(datum[0]).one() if datum else None
    if base:
        datum = [ctx.selector(datum[0], solid)]
    if base:
        if solid.face_props(base.ids[0]).type != "plane":
            raise CadError("E_PARAM_TYPE", "datum is not planar", "select a single plane", param="frame")
        if target and base.ids[0] in target.ids:
            raise CadError("E_PARAM_CONFLICT", "datum is also the target", "choose different faces", param="frame")
    if kind == "position" and solid.face_props(target.ids[0]).type != "cyl":
        raise CadError(
            "E_PARAM_TYPE", "position needs a cylindrical feature", "select a bore or shaft face", param="frame"
        )
    return Control(kind, value, ref, target, datum[0] if datum else None, base)
