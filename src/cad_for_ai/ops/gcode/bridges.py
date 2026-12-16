"""gcode.bridges: stretches of bead laid over nothing (bridges and cantilevers) per layer (section 8.13)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Finding, Result
from cad_for_ai.core.types import MeshIn, ToolpathIn

__all__ = ["bridges"]

_TESTS = "tests/ops/gcode/test_bridges.py::"


@op(
    "gcode.bridges",
    version="1.0.0",
    returns={
        "unsupported_beads": Metric("count", "stretches of bead over nothing, 1 mm or longer", priority=0),
        "max_unsupported_mm": Metric("mm", "longest such stretch", priority=0),
    },
    accepts=("toolpath", "mesh", "brep"),
    cost="slow",
    stability="stable",
    errors=("E_TWIN_REGISTRATION", "E_KERNEL_MISMATCH", "E_GEOM_EMPTY", "E_PARAM_RANGE"),
    findings=("GCODE_UNSUPPORTED",),
    keywords=("bridge", "overhang", "cantilever", "mid-air", "unsupported", "sagging", "loose lines"),
    validated_by=(
        _TESTS + "test_bridge_span_is_exact",
        _TESTS + "test_cantilever_is_free_and_supported_layer_is_clean",
        _TESTS + "test_model_gives_face_refs",
        _TESTS + "test_layer_below_by_print_height",
    ),
    examples=[
        Example(
            {"toolpath": "fixture:gcode_box:z_mm=0.6"},
            expect={"unsupported_beads": (0, 0)},
            note="a solid box: every bead lies on the layer below",
        )
    ],
)
def bridges(ctx: Ctx, toolpath: ToolpathIn, model: MeshIn | None = None) -> Result:
    """Stretches of bead laid over nothing (bridges and cantilevers), per layer.

    Args:
        toolpath: the printed toolpath (gcode.read, slice.run or a .gcode path).
        model: the model it was sliced from: findings then name the nearest face.

    Notes:
        A bead point is carried when a bead of the layer below overlaps it by a quarter of its width; sparse
        infill, ironing and support are not tested. Anchored stretches (bridges) are info, free ones warn.
    """
    import numpy as np

    from cad_for_ai.lib.gcode.beads import beads_of
    from cad_for_ai.lib.gcode.bridges import MIN_STRETCH_MM, unsupported
    from cad_for_ai.lib.gcode.register import check_residual, load_mesh, load_toolpath, register, warn_registration
    from cad_for_ai.lib.gcode.seams import face_name, faces_near

    tp = load_toolpath(ctx, toolpath)
    cols = tp.cols
    ext = (np.asarray(cols["kind"]) == 1) & (np.asarray(cols["layer"]) >= 0) & (np.asarray(cols["e_mm3"]) > 0)
    below = beads_of(tp, ext)
    tested = beads_of(tp)
    mesh = None
    reg = None
    if model is not None:
        mesh = load_mesh(ctx, model)
        reg = register(tp, mesh)
        check_residual(reg)
        warn_registration(ctx, reg)
    found = unsupported(tested, below)
    pts = np.array([s.at for s in found], dtype=np.float64).reshape(-1, 3)
    if reg is not None and len(pts):
        pts = reg.points(pts)
    names: list[str | None] = [None] * len(found)
    if mesh is not None and len(pts):
        near = faces_near(pts, mesh, 2.0)
        names = [face_name(mesh, labs[0]) if labs else None for labs in near]
    findings = []
    for s, at, ref in zip(found, pts.tolist(), names):
        findings.append(
            Finding(
                "GCODE_UNSUPPORTED",
                "info" if s.anchored else "warn",
                at=(float(at[0]), float(at[1]), float(at[2])),
                size=s.length_mm,
                unit="mm",
                ref=ref,
                hint=(
                    f"{s.feature} over {s.length_mm:.1f} mm of air, "
                    + ("anchored at both ends" if s.anchored else "free end")
                )[:100],
            )
        )
    longest = max((s.length_mm for s in found), default=0.0)
    free = sum(1 for s in found if not s.anchored)
    if found:
        summary = (
            f"{len(found)} stretch{'' if len(found) == 1 else 'es'} over air ({MIN_STRETCH_MM:g} mm or more), "
            f"longest {longest:.2f} mm; {free} with a free end"
        )
    else:
        summary = f"no bead over air for {MIN_STRETCH_MM:g} mm or more"

    return Result(
        data={"unsupported_beads": len(found), "max_unsupported_mm": longest},
        findings=findings,
        method="toolpath",
        accuracy={"abs_mm": 0.1},
        summary=summary[:160],
    )
