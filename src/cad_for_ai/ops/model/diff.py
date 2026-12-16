"""model.diff: what changed between two models (versions): volume, area, size, and faces added, removed or moved."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef

_TESTS = "tests/ops/model/test_diff.py::"


@op(
    "model.diff",
    version="1.0.0",
    returns={
        "d_volume_mm3": Metric("mm3", "volume of b minus volume of a", priority=0),
        "d_area_mm2": Metric("mm2", "surface area of b minus that of a"),
        "d_bbox_mm": Metric("mm", "bounding-box size of b minus that of a (x, y, z)", "vec3"),
        "faces_added": Metric("ref", "faces of b matching no face of a", "list", priority=0),
        "faces_removed": Metric("ref", "faces of a matching no face of b", "list", priority=0),
        "faces_moved": Metric("table", "faces whose surface moved: ref, d_mm (largest first)", "table", priority=0),
        "faces_changed": Metric(
            "table", "faces on the same surface with another trim or size: ref, d_area_mm2", "table"
        ),
        "unchanged": Metric("count", "faces that did not change"),
    },
    accepts=("brep", "mesh"),
    cost="fast",
    stability="stable",
    errors=("E_KERNEL_MISMATCH",),
    keywords=("compare", "difference", "changes", "versions", "what changed", "delta", "revision"),
    validated_by=(
        _TESTS + "test_moved_hole_is_listed",
        _TESTS + "test_wider_box_moves_one_side",
        _TESTS + "test_identical_models_are_unchanged",
        _TESTS + "test_added_and_removed_faces",
        _TESTS + "test_unnamed_faces_match_by_fingerprint",
        _TESTS + "test_small_volume_change_is_reported",
    ),
    examples=[
        Example(
            {"a": "fixture:box", "b": "fixture:box:x_mm=12"},
            expect={"d_volume_mm3": (1200.0, 1e-6), "unchanged": (0, 0)},
            note="the 10 x 20 x 30 box made 2 mm wider (x -6..6): both x sides move by 1, four faces grow",
        )
    ],
)
def diff(ctx: Ctx, a: ModelRef, b: ModelRef) -> Result:
    """What changed from model a to model b: volume, area, size; faces added, removed, moved.

    Args:
        a: the earlier model (or version), e.g. bracket@v3.
        b: the later model, e.g. bracket@v4.

    Notes:
        Faces pair by name, then by fingerprint (type, area, centroid, direction, radius; confidence >= 0.9).
        moved: the surface itself moved (plane offset, axis line, centre), by d_mm; changed: same surface, other
        trim or size; B-reps exact, meshes compare label groups and their fits.
    """
    import numpy as np

    from cad_for_ai.lib.measure import diff as ld
    from cad_for_ai.lib.measure.deviation import sig2_up

    ma, mb = ctx.load(a), ctx.load(b)
    for model, param in ((ma, "a"), (mb, "b")):
        if model.kind not in ("brep", "mesh"):
            raise CadError(
                "E_KERNEL_MISMATCH",
                f"model.diff compares solids (brep or mesh), not a {model.kind} model",
                "pass two B-reps or two meshes (or versions of one model)",
                param=param,
            )
    tess = 0.0
    if ma.kind != mb.kind:
        ma, mb, tess = _as_meshes(ctx, ma, mb)
    va, aa = _volume_area(ma)
    vb, ab = _volume_area(mb)
    lo_a, hi_a = (np.asarray(c, dtype=np.float64) for c in ma.bbox())
    lo_b, hi_b = (np.asarray(c, dtype=np.float64) for c in mb.bbox())
    size = float(max(np.linalg.norm(hi_a - lo_a), np.linalg.norm(hi_b - lo_b))) or 1.0
    tol = max(1e-6 * size, tess, 1e-9)
    got = ld.diff(ld.face_records(ma), ld.face_records(mb), size_mm=size, tol_mm=tol)
    d_bbox = [_clean(x, tol) for x in (hi_b - lo_b) - (hi_a - lo_a)]
    # volumes and areas of two B-reps (BRepGProp) or two meshes are exact to float noise: only that is zeroed; a
    # B-rep against a mesh compares tessellations, whose volumes differ by up to the chord x the area
    vol_tol = tess * size * size if tess else 1e-9 * size**3
    area_tol = tess * size if tess else 1e-9 * size**2
    data: dict[str, Any] = {
        "d_volume_mm3": _clean(vb - va, vol_tol),
        "d_area_mm2": _clean(ab - aa, area_tol),
        "d_bbox_mm": d_bbox,
        "faces_added": got.added,
        "faces_removed": got.removed,
        "faces_moved": {"cols": ["ref", "d_mm"], "rows": got.moved},
        "faces_changed": {"cols": ["ref", "d_area_mm2"], "rows": got.changed},
        "unchanged": got.unchanged,
    }
    parts = [f"{len(got.moved)} moved", f"{len(got.changed)} changed", f"{len(got.added)} added"]
    parts += [f"{len(got.removed)} removed", f"{got.unchanged} unchanged"]
    lead = f"; largest move {got.moved[0][1]:.3f} mm ({got.moved[0][0]})" if got.moved else ""
    summary = f"faces: {', '.join(parts)}; volume {data['d_volume_mm3']:+.3f} mm3{lead}"
    method = "exact_brep" if ma.kind == "brep" else ("tess" if tess else "exact_mesh")
    accuracy = {"abs_mm": sig2_up(tol), "abs_mm3": sig2_up(vol_tol), "abs_mm2": sig2_up(area_tol)}
    return Result(data=data, summary=summary[:160], method=method, accuracy=accuracy)


def _clean(x: float, tol: float) -> float:
    return 0.0 if abs(float(x)) <= tol else float(x)


def _volume_area(model: Any) -> tuple[float, float]:
    """Volume and area: B-rep from BRepGProp (exact), meshes from the manifold."""
    if model.kind == "mesh":
        return float(model.volume_mm3()), float(model.area_mm2())
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    vol = GProp_GProps()
    BRepGProp.VolumeProperties_s(model.solid(), vol, 1e-8)
    area = GProp_GProps()
    BRepGProp.SurfaceProperties_s(model.solid(), area, 1e-8)
    return float(vol.Mass()), float(area.Mass())


def _as_meshes(ctx: Ctx, ma: Any, mb: Any) -> tuple[Any, Any, float]:
    """A B-rep compared with a mesh is tessellated (labels = face names); returns the chord tolerance used."""
    from cad_for_ai.kernel import convert

    out, chord = [], 0.0
    for m in (ma, mb):
        if m.kind == "brep":
            m = convert.to_mesh(
                m,
                tol_mm=float(ctx.settings.tess_tol_mm),
                angle_deg=float(ctx.settings.tess_angle_deg),
                max_tris=int(ctx.settings.max_tris),
                ctx=ctx,
            )
            tess = m.provenance.tess if m.provenance is not None else None
            chord = max(chord, float(tess["tol_mm"]) if tess and "tol_mm" in tess else float(ctx.settings.tess_tol_mm))
        out.append(m)
    return out[0], out[1], chord
