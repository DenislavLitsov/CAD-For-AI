"""measure.angle: angle between faces, edges, axes, planes and directions (section 8.9)."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Dir3, EntitySel, Pose

if TYPE_CHECKING:
    from cad_for_ai.lib.measure import distance as dist


@op(
    "measure.angle",
    version="1.0.0",
    returns={
        "angle_deg": Metric("deg", "angle between the two directions", priority=0),
        "supplement_deg": Metric("deg", "180 - angle_deg (two planar faces at an edge: their interior angle)"),
        "fit_rms_mm": Metric("mm", "meshes: rms of the primitive fits the directions came from"),
    },
    cost="fast",
    stability="stable",
    keywords=("chamfer angle", "draft", "slope", "tilt", "dihedral", "perpendicular", "parallel", "taper"),
    validated_by=(
        "tests/ops/measure/test_angle.py::test_box_chamfer_brep",
        "tests/ops/measure/test_angle.py::test_chamfer_cone_both_kernels",
        "tests/ops/measure/test_angle.py::test_conventions",
        "tests/ops/measure/test_angle.py::test_varying_angle_is_an_error",
        "tests/ops/measure/test_angle.py::test_curved_face_error_retries_its_axis",
    ),
    examples=[
        Example(
            {"a": "fixture:chamfer_block::chamfer_block.chamfer", "b": "fixture:chamfer_block::chamfer_block.bottom"},
            expect={"angle_deg": (45.0, 1e-6)},
        ),
        Example({"a": "fixture:cube::cube.side[+x]", "b": "+z"}, expect={"angle_deg": (90.0, 1e-6)}),
    ],
)
def angle(ctx: Ctx, a: EntitySel, b: Dir3 | EntitySel, pose: Pose = {}) -> Result:  # noqa: B006 - read only
    """Angle between faces, edges, axes, planes and directions (exact normals, never raw facets).

    Args:
        a: one face, edge, axis(...) or plane (`<model>::<selector>`; `asm::part/...` for assembly parts).
        b: another entity like a, or a direction (+x -x +y -y +z -z or [x,y,z]).
        pose: assembly joint values for part-qualified refs; home pose when empty.

    Notes:
        Planar faces count by their outward normal, directions as given (0..180); lines, axes and circles have no
        sign (0..90). A cylinder or cone face has one angle only against its axis direction (a 45 deg chamfer cone
        reads 45 against the face under it). Meshes use plane, cylinder and cone fits (fit_rms_mm).
    """
    from cad_for_ai.lib.measure import distance as dist
    from cad_for_ai.lib.measure import topology

    ia = _one(ctx, a, pose, "a")
    da = dist.direction_of(ia, "a")
    models = [ia.model]
    if isinstance(b, str):
        ib = _one(ctx, b, pose, "b")
        models.append(ib.model)
        db = dist.direction_of(ib, "b")
    else:
        v = dist.as_direction(b, "b")
        db = dist.Direction(v, True, "dir", dist.direction_text(v))
    topology.warn_units(ctx, *models)
    try:
        value = dist.angle_between(da, db)
    except CadError as err:
        raise _axis_retry(err, da, db, a, b) from None
    kinds = {getattr(x, "kind", None) for x in models}
    data: dict[str, float] = {"angle_deg": value, "supplement_deg": 180.0 - value}
    fits = [d for d in (da, db) if d.rms_mm is not None]
    if fits:
        fit = float(max(d.rms_mm or 0.0 for d in fits))
        data["fit_rms_mm"] = fit
        # a fit with rms e over points spread L wide tilts by about atan(2 e / L) (both sides add)
        tilt = sum(math.atan2(2.0 * float(d.rms_mm or 0.0), max(float(d.span_mm or 0.0), 1e-9)) for d in fits)
        method = "tess" if any(dist._mesh_method(x) == "tess" for x in models if x is not None) else "exact_mesh"
        accuracy = {"abs_deg": max(1e-9, math.degrees(tilt)), "abs_mm": max(fit, 1e-9)}
    else:
        method = "exact_brep" if "brep" in kinds else ("exact_mesh" if kinds & {"mesh", "surface"} else "analytic")
        accuracy = {"abs_deg": 1e-9}
    text = f"angle {topology.fmt('angle_deg', value, accuracy)} deg ({da.ref} to {db.ref})"
    return Result(data=data, method=method, accuracy=accuracy, summary=text)


def _one(ctx: Ctx, ref: str, pose: dict, param: str) -> dist.Item:
    from cad_for_ai.lib.measure import distance as dist

    with dist.param_errors(param):
        items = dist.items_of(ctx.entities(ref, pose=pose), pose)
    if len(items) != 1:
        raise CadError(
            "E_REF_AMBIGUOUS",
            f"{ref!r} selects {len(items)} parts",
            "select one face, edge or axis of one part (<asm>::<part>/<selector>)",
            param=param,
        )
    return items[0]


def _axis_retry(err: CadError, da: dist.Direction, db: dist.Direction, a: object, b: object) -> CadError:
    """The error of angle_between with param (the side whose curved face has no single normal) and, when that side
    is a `<model>::<face name>` ref, a retry patch measuring its axis instead."""
    if err.code != "E_PARAM_TYPE":
        return err
    curved = [(d, name, v) for d, name, v in ((da, "a", a), (db, "b", b)) if d.kind in ("cyl", "cone")]
    if not curved:
        return err
    d, name, value = curved[0]
    err.param = err.param or name
    if err.retry is None and isinstance(value, str) and "::" in value:
        model, sel = value.split("::", 1)
        if sel == d.ref and "(" not in sel and "/" not in sel:
            err.retry = {name: f"{model}::axis({sel})"}
    return err
