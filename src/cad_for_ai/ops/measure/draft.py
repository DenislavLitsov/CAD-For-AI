"""measure.draft: draft angles of every face against a pull direction, with area buckets."""

from __future__ import annotations

import itertools
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, Dir3, SolidIn
from cad_for_ai.lib.measure import draft as ld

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
        _TESTS + "test_cone_half_angle_three",
        _TESTS + "test_vertical_wall_is_zero",
        _TESTS + "test_buckets_and_negative_area",
        _TESTS + "test_pull_direction_tokens",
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
        Mesh faces that fit no primitive use facet normals (method tess).
    """
    p = ld.as_direction(pull)
    if p is None:
        raise CadError("E_PARAM_RANGE", "pull must be a non-zero direction", "pass +z or [x, y, z]", param="pull")
    loaded = ctx.load(model)
    if loaded.kind == "brep":
        smp = ld.brep_normals(loaded)
        names = loaded.names.name
    elif loaded.kind == "mesh":
        smp = ld.mesh_normals(loaded)
        names = loaded.names.name
    else:
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"measure.draft measures solids, not a {loaded.kind} model",
            "pass a mesh or B-rep",
            param="model",
        )
    angles = ld.draft_deg(smp.normals, p)
    angles = np.where(np.abs(angles) < 1e-9, 0.0, angles)
    m = abs(float(min_draft_deg))
    w = smp.weight
    edges = ld.bucket_edges(m)
    buckets = []
    for i, (lo, hi) in enumerate(itertools.pairwise(edges)):
        inside = (angles >= lo) & ((angles < hi) | (i == len(edges) - 2))
        buckets.append([[lo, hi], float(w[inside].sum())])
    rows = []
    for fid in np.unique(smp.faces):
        sel = smp.faces == fid
        a = angles[sel]
        rows.append([names(int(fid)) or f"face:{int(fid)}", float(a.min()), float(a.max()), float(w[sel].sum())])

    def least(row: list[Any]) -> float:
        lo, hi = row[1], row[2]
        return 0.0 if lo <= 0.0 <= hi else min(abs(lo), abs(hi))

    rows.sort(key=lambda r: (round(least(r), 9), r[0]))
    data: dict[str, Any] = {
        "min_draft_deg": float(np.abs(angles).min()) if len(angles) else None,
        "area_below_mm2": float(w[np.abs(angles) < m].sum()),
        "negative_area_mm2": float(w[angles <= -m].sum()),
        "buckets": {"cols": ["range_deg", "area_mm2"], "rows": buckets},
        "faces": {"cols": ["ref", "min_deg", "max_deg", "area_mm2"], "rows": rows},
    }
    worst = rows[0][0] if rows else "-"
    summary = (
        f"min draft {data['min_draft_deg']:.3f} deg at {worst}; {data['area_below_mm2']:.3f} mm2 below "
        f"{m:g} deg, {data['negative_area_mm2']:.3f} mm2 negative"
    )
    method = "exact_brep" if loaded.kind == "brep" else ("exact_mesh" if smp.exact else "tess")
    accuracy = {"abs_deg": 1e-6} if smp.exact else {"abs_deg": 0.5}
    return Result(data=data, summary=summary[:160], method=method, accuracy=accuracy)
