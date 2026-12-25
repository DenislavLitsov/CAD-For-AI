"""gcode.voxelize: voxels of the printed beads (stadium sections), the as-printed solid for printed-mode FE (8.13)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import EntitySel, PosLength, ToolpathIn

if TYPE_CHECKING:
    import numpy as np

__all__ = ["voxelize"]

_TESTS = "tests/ops/gcode/test_voxelize.py::"


@op(
    "gcode.voxelize",
    version="1.0.0",
    returns={
        "filled_ratio": Metric(
            "ratio", "occupied voxels / voxels of the region's solid (else of the outlines)", priority=0
        ),
        "voxels": Metric("count", "occupied voxels", priority=0),
    },
    accepts=("toolpath",),
    cost="heavy",
    mem_mb=2000,
    stability="stable",
    errors=("E_TOO_LARGE", "E_TWIN_REGISTRATION", "E_KERNEL_MISMATCH", "E_GEOM_EMPTY", "E_PARAM_TYPE", "E_PARAM_RANGE"),
    keywords=("voxels", "as printed", "printed solid", "fe printed mode", "bead directions", "occupancy"),
    validated_by=(
        _TESTS + "test_bead_volume_is_conserved",
        _TESTS + "test_hollow_neck_filled_ratio_in_the_model",
        _TESTS + "test_direction_bins_and_layers",
        _TESTS + "test_voxel_file_round_trip",
        _TESTS + "test_coarse_voxels_of_a_solid_neck_are_solid",
        _TESTS + "test_too_many_voxels_suggest_a_size",
    ),
    examples=[
        Example(
            {"toolpath": "fixture:gcode_box:z_mm=0.4", "voxel_mm": 0.1},
            expect={"voxels": (160000, 4000)},
            note="2 layers of a solid 20 x 20 mm box at 0.1 mm: about 20 x 20 x 0.4 / 0.001 voxels",
        )
    ],
)
def voxelize(ctx: Ctx, toolpath: ToolpathIn, voxel_mm: PosLength = 0.1, region: EntitySel | None = None) -> Result:
    """Voxels of the printed beads: occupancy, bead direction and layer per voxel.

    Args:
        toolpath: the printed toolpath (or a .gcode path).
        voxel_mm: voxel edge.
        region: crop to entities of a model (part::all): its frame, its solid as the base.

    Notes:
        Beads: stadium sections (w from volume) along their centre lines. files.voxels (npz): occ, dir_bin
        (12 x 15 deg, 255 empty), z_layer, origin_mm, voxel_mm, frame. No region: the recorded model frame,
        filled_ratio against each slice's outline.
    """
    import numpy as np

    from cad_for_ai.core.refs import parse_entity_value
    from cad_for_ai.lib.gcode.beads import beads_of, plate_to_model, raster_section
    from cad_for_ai.lib.gcode.register import check_residual, load_toolpath, register, warn_registration
    from cad_for_ai.lib.gcode.voxelize import footprint_ratio, volume_of, voxelize_beads

    tp = load_toolpath(ctx, toolpath)
    beads = beads_of(tp)
    if len(beads) == 0:
        raise CadError("E_GEOM_EMPTY", "the toolpath extrudes nothing", "pass a printed toolpath", param="toolpath")
    v = float(voxel_mm)
    mesh = None
    bounds = None
    if region is not None:
        sel = ctx.entities(region)
        solid = getattr(sel, "model", None)
        if getattr(solid, "kind", None) not in ("mesh", "brep") or sel.kind not in ("face", "body"):
            raise CadError(
                "E_PARAM_TYPE",
                f"region must select faces or bodies of a solid model (model::selector), not the {sel.kind} {region!r}",
                "pass region='<model>::all' or '<model>::faces(...)'",
                param="region",
            )
        mesh = ctx.load(solid, "mesh")
        if mesh is not solid:  # an exact solid counts its faces from 0, the mesh made from it has labels from 1
            sel = ctx.entities(parse_entity_value(region, has_model=False).selector.text, mesh)
        reg = register(tp, mesh)
        check_residual(reg, param="region")
        warn_registration(ctx, reg)
        beads = reg.beads(beads)
        frame = "model"
        bounds = _selection_bounds(sel, mesh, v)
    elif tp.plate_transform is not None:
        beads = beads.transformed(plate_to_model(tp.plate_transform))
        frame = "model"
    else:
        frame = "plate"
    vox = voxelize_beads(beads, v, bounds=bounds, frame=frame, progress=ctx.progress)
    if mesh is not None:
        solid = np.zeros_like(vox.occ)
        for iz, z in enumerate(vox.centers(2)):
            cs = mesh.manifold.slice(float(z))
            if not cs.is_empty():
                solid[:, :, iz] = raster_section(cs, vox.origin_mm[:2], v, vox.occ.shape[:2])
        inside = int(solid.sum())
        filled = float((vox.occ & solid).sum()) / inside if inside else 0.0
    else:
        filled = footprint_ratio(vox)
    files: dict[str, str] = {}
    try:
        files["voxels"] = ctx.artifact("voxels", vox.to_npz(), ext="npz")
    except NotImplementedError:
        pass
    count = int(vox.occ.sum())
    data: dict[str, Any] = {"filled_ratio": filled, "voxels": count}
    nx, ny, nz = vox.occ.shape
    summary = (
        f"{count} voxels of {v:g} mm ({volume_of(vox):.1f} mm3 of {float(beads.e.sum()):.1f} extruded), filled "
        f"{filled:.3f}; grid {nx} x {ny} x {nz} in the {frame} frame"
    )
    return Result(
        data=data,
        files=files,
        method="voxel",
        accuracy={"voxel_mm": v, "abs_mm": v / 2.0},
        summary=summary[:160],
        raw={"voxels": vox},
    )


def _selection_bounds(sel: Any, mesh: Any, v: float) -> tuple[np.ndarray, np.ndarray]:
    """Bounding box (model frame) of the selected faces or bodies, one voxel wider; the whole model otherwise."""
    import numpy as np

    verts, tris, labels = mesh.arrays()
    verts = np.asarray(verts, dtype=np.float64)
    pts = verts
    kind = getattr(sel, "kind", None)
    if kind == "face" and len(sel.ids):
        mask = np.isin(np.asarray(labels).astype(np.int64), np.asarray(sel.ids, dtype=np.int64))
        if mask.any():
            pts = verts[np.unique(np.asarray(tris)[mask].reshape(-1))]
    elif kind == "body" and len(sel.ids):
        bodies = mesh.decompose()
        chosen = [bodies[i] for i in sel.ids if 0 <= i < len(bodies)]
        if chosen:
            pts = np.vstack([np.asarray(b.bbox(), dtype=np.float64) for b in chosen])
    lo = pts.min(axis=0) - v
    hi = pts.max(axis=0) + v
    lo[2] = max(lo[2], float(verts[:, 2].min()))
    return lo, hi
