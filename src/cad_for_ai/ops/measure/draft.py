"""measure.draft: draft angles of every face against a pull direction, with area buckets."""

from __future__ import annotations

import itertools
import math
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, Dir3, SolidIn

if TYPE_CHECKING:
    import numpy as np

_TESTS = "tests/ops/measure/test_draft.py::"


@op(
    "measure.draft",
    version="1.0.0",
    returns={
        "min_draft_deg": Metric("deg", "smallest |draft| over the surface (0 for a wall parallel to pull)", priority=0),
        "area_below_mm2": Metric("mm2", "area whose |draft| is below the required min_draft_deg", priority=0),
        "negative_area_mm2": Metric("mm2", "area whose draft is <= -min_draft_deg (released against pull)"),
        "buckets": Metric("table", "area per draft range: range_deg, area_mm2", "table"),
        "faces": Metric("table", "per face: ref, min_deg, max_deg, area_mm2 (smallest |draft| first)", "table"),
    },
    accepts=("mesh", "brep"),
    cost="fast",
    stability="stable",
    errors=("E_KERNEL_MISMATCH", "E_PARAM_RANGE"),
    keywords=("draft angle", "molding", "moulding", "taper", "pull direction", "ejection", "undercut"),
    validated_by=(
        _TESTS + "test_tapered_box_one_degree",
        _TESTS + "test_tapered_box_one_degree_brep",
        _TESTS + "test_cone_half_angle_three",
        _TESTS + "test_cone_half_angle_three_brep",
        _TESTS + "test_vertical_wall_is_zero",
        _TESTS + "test_buckets_and_negative_area",
        _TESTS + "test_pull_direction_tokens",
        _TESTS + "test_sphere_reaches_zero_draft_brep",
        _TESTS + "test_horizontal_cylinder_and_mesh_sphere",
    ),
    examples=[
        Example(
            {"model": "fixture:box", "pull": "+z", "min_draft_deg": 1.0},
            expect={"min_draft_deg": (0.0, 1e-6), "area_below_mm2": (1800.0, 1e-6)},
            note="a 10 x 20 x 30 box has vertical sides: 2 (10 + 20) 30 = 1800 mm2 need draft",
        )
    ],
)
def draft(ctx: Ctx, model: SolidIn, pull: Dir3 = "+z", min_draft_deg: Angle = 1.0) -> Result:  # type: ignore[assignment]
    """Draft angle of every face against a pull direction, with area buckets.

    Args:
        model: the solid (B-rep normals exact; mesh faces from primitive fits).
        pull: the pull (ejection) direction, a unit vector or +x -x +y -y +z -z.
        min_draft_deg: the draft required; faces with |draft| below it count in area_below_mm2.

    Notes:
        draft = 90 deg - angle(outward normal, pull): +90 faces the pull, 0 a wall parallel to it, -90 faces away.
        Face ranges include critical points and edges (a curved face crossing the horizontal reads 0); areas are
        integrated on triangles. Mesh faces that fit no primitive use facet normals (method tess).
    """
    from cad_for_ai.lib.measure import draft as ld
    from cad_for_ai.lib.measure.deviation import sig2_up

    p = ld.as_direction(pull)
    if p is None:
        raise CadError("E_PARAM_RANGE", "pull must be a non-zero direction", "pass +z or [x, y, z]", param="pull")
    loaded = ctx.load(model)
    m = abs(float(min_draft_deg))
    if m > 90:
        raise CadError("E_PARAM_RANGE", "draft exceeds a right angle", "choose 0 to 90 degrees", param="min_draft_deg")
    if loaded.kind == "brep":
        got = ld.brep_draft(loaded, _tessellation(ctx, loaded), p, m)
    elif loaded.kind == "mesh":
        got = ld.mesh_draft(loaded, p, m)
    else:
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"measure.draft measures solids, not a {loaded.kind} model",
            "pass a mesh or B-rep",
            param="model",
        )
    names = loaded.names.name
    tri_f, tri_a = got.tri_f(), got.tri_area()
    sin_m = math.sin(math.radians(m))

    def below(t: float, strict: bool = True) -> np.ndarray:
        return ld.fraction_below(tri_f, t, strict=strict)

    edges = ld.bucket_edges(m)
    buckets = []
    for i, (lo, hi) in enumerate(itertools.pairwise(edges)):
        last = i == len(edges) - 2
        upper = below(math.sin(math.radians(hi)), strict=not last)
        buckets.append([[lo, hi], float(tri_a @ (upper - below(math.sin(math.radians(lo)))))])
    rows = []
    least = math.inf
    for face in got.faces:
        lo_deg, hi_deg = _deg(face.lo), _deg(face.hi)
        rows.append([names(int(face.id)) or f"face:{int(face.id)}", lo_deg, hi_deg, float(face.area)])
        least = min(least, 0.0 if face.lo <= 0.0 <= face.hi else min(abs(lo_deg), abs(hi_deg)))

    def nearest(row: list[Any]) -> float:
        lo, hi = row[1], row[2]
        return 0.0 if lo <= 0.0 <= hi else min(abs(lo), abs(hi))

    rows.sort(key=lambda r: (round(nearest(r), 9), r[0]))
    data: dict[str, Any] = {
        "min_draft_deg": least if rows else None,
        # The strict band (-m, m) is empty at zero, even for vertical faces.
        "area_below_mm2": 0.0 if m == 0 else float(tri_a @ (below(sin_m) - below(-sin_m, strict=False))),
        "negative_area_mm2": float(tri_a @ below(-sin_m, strict=False)),
        "buckets": {"cols": ["range_deg", "area_mm2"], "rows": buckets},
        "faces": {"cols": ["ref", "min_deg", "max_deg", "area_mm2"], "rows": rows},
    }
    worst = rows[0][0] if rows else "-"
    summary = (
        f"min draft {data['min_draft_deg']:.3f} deg at {worst}; {data['area_below_mm2']:.3f} mm2 below "
        f"{m:g} deg, {data['negative_area_mm2']:.3f} mm2 negative"
    )
    sampled = max((f.sampled_deg for f in got.faces), default=0.0)
    rel = max((f.area_rel for f in got.faces), default=0.0)
    if loaded.kind == "brep":
        method = "exact_brep" if got.exact else "sampled"
    else:
        method = "exact_mesh" if got.exact else "tess"
    accuracy = {"abs_deg": sig2_up(max(sampled, 1e-6)), "rel": sig2_up(max(rel, 1e-9))}
    return Result(data=data, summary=summary[:160], method=method, accuracy=accuracy)


def _deg(f: float) -> float:
    """asin(f) in degrees (0 exactly for |f| < 1e-11)."""
    return 0.0 if abs(f) < 1e-11 else math.degrees(math.asin(max(-1.0, min(1.0, f))))


def _tessellation(ctx: Ctx, model: Any) -> Any:
    """The B-rep's triangles (labels = face ids + 1). The normals are exact wherever the faces are read, so facets of
    up to 5 deg (and 1e-4 x the size) only carry the area: no finer than the settings' tolerance asks."""
    from cad_for_ai.kernel import convert

    (x0, y0, z0), (x1, y1, z1) = model.bbox()
    size = math.dist((x0, y0, z0), (x1, y1, z1))
    return convert.to_mesh(
        model,
        tol_mm=max(float(ctx.settings.tess_tol_mm), 1e-4 * size),
        angle_deg=max(float(ctx.settings.tess_angle_deg), 5.0),
        max_tris=int(ctx.settings.max_tris),
        ctx=ctx,
    )
