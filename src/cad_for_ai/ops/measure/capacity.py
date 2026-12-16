"""measure.capacity: how much liquid an open container holds when filled from above until it spills."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Dir3, PosLength, SolidIn

if TYPE_CHECKING:
    import numpy as np

    from cad_for_ai.lib.measure import capacity as lc

_TESTS = "tests/ops/measure/test_capacity.py::"


@op(
    "measure.capacity",
    version="1.0.0",
    returns={
        "capacity_ml": Metric("ml", "liquid held when filled until it spills", priority=0),
        "cavity_mm3": Metric("mm3", "the same liquid volume in mm3"),
        "fill_height_mm": Metric("mm", "liquid depth: spill level minus the lowest wetted point", priority=0),
        "spill_at_mm": Metric("mm", "where the liquid first escapes (a point on the lowest rim)", "vec3"),
    },
    accepts=("mesh", "brep"),
    cost="slow",
    stability="stable",
    errors=("E_KERNEL_MISMATCH", "E_PARAM_RANGE", "E_TOO_LARGE"),
    keywords=("volume", "liquid", "container", "cup", "fill", "spill", "watertight", "tray", "vessel"),
    validated_by=(
        _TESTS + "test_cup_holds_133_932_ml",
        _TESTS + "test_cup_brep_is_exact",
        _TESTS + "test_notch_lowers_the_fill_height",
        _TESTS + "test_up_direction",
        _TESTS + "test_no_cavity_holds_nothing",
        _TESTS + "test_two_basins_fill_to_the_first_spill",
        _TESTS + "test_wall_thinner_than_the_voxel_holds",
        _TESTS + "test_leak_narrower_than_the_voxel",
    ),
    examples=[
        Example(
            {"model": "fixture:tube", "up": "+z"},
            expect={"capacity_ml": (0.0, 1e-9)},
            note="a tube is open at both ends: it holds nothing",
        )
    ],
)
def capacity(ctx: Ctx, model: SolidIn, up: Dir3 = "+z", voxel_mm: PosLength | None = None) -> Result:  # type: ignore[assignment]
    """Liquid an open container holds when filled from above until it spills.

    Args:
        model: the container (sealed voids inside it hold nothing).
        up: the direction the liquid surface faces (+z: filled from above).
        voxel_mm: resolution of the scan that finds basins; default the thinnest wall / 4.

    Notes:
        A conservative voxel scan (thin walls hold) finds the basins; each spill height is bisected on the exact
        solid (leaks narrower than a voxel count), the first wins; the liquid volume is exact (B-reps:
        BRepAlgoAPI_Cut). Several basins fill to the first spill level. No basin found: method voxel.
    """
    import numpy as np

    from cad_for_ai.lib.measure import capacity as lc
    from cad_for_ai.lib.measure.deviation import rotation_to, sig2_up
    from cad_for_ai.lib.measure.draft import as_direction

    direction = as_direction(up)
    if direction is None:
        raise CadError("E_PARAM_RANGE", "up must be a non-zero direction", "pass +z or [x, y, z]", param="up")
    loaded = ctx.load(model)
    if loaded.kind == "mesh":
        mesh, brep, chord = loaded, None, 0.0
    elif loaded.kind == "brep":
        from cad_for_ai.kernel import convert

        mesh = convert.to_mesh(
            loaded,
            tol_mm=float(ctx.settings.tess_tol_mm),
            angle_deg=float(ctx.settings.tess_angle_deg),
            max_tris=int(ctx.settings.max_tris),
            ctx=ctx,
        )
        tess = mesh.provenance.tess if mesh.provenance is not None else None
        chord = float(tess["tol_mm"]) if tess and "tol_mm" in tess else float(ctx.settings.tess_tol_mm)
        brep = loaded
    else:
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"measure.capacity measures solids (mesh or brep), not a {loaded.kind} model",
            "pass a closed solid; repair a surface with mesh.repair first",
            param="model",
        )
    rot = rotation_to(direction, (0.0, 0.0, 1.0))
    verts, tris, _ = mesh.arrays()
    up_verts = np.asarray(verts, dtype=np.float64) @ rot.T
    solid = lc.fill_voids(up_verts, tris)
    from cad_for_ai.kernel.mesh import MeshModel

    upright = MeshModel.from_manifold(solid, feature="capacity")
    voxel = float(voxel_mm) if voxel_mm is not None else _default_voxel(upright)
    voxel = _bounded(ctx, upright, voxel, voxel_mm is not None)
    ctx.progress(0.2, f"voxel scan at {voxel:.4g} mm")
    occ, origin = lc.occupancy(solid, voxel)
    ctx.progress(0.5, "spill height")
    got = lc.capacity(solid, up_verts, voxel, occ, origin)
    volume = got.volume_mm3
    if brep is not None and got.spill_z_mm is not None and got.volume_mm3 > 0:
        volume = _brep_volume(brep, rot, up_verts, got, voxel) or volume
    spill_at = None if got.spill_at is None else [float(x) + 0.0 for x in rot.T @ got.spill_at]
    fill = 0.0 if got.spill_z_mm is None or got.floor_z_mm is None or volume <= 0 else got.spill_z_mm - got.floor_z_mm
    data: dict[str, Any] = {
        "capacity_ml": volume / 1000.0,
        "cavity_mm3": volume,
        "fill_height_mm": fill,
        "spill_at_mm": spill_at if volume > 0 else None,
    }
    if volume > 0:
        summary = f"holds {volume / 1000.0:.3f} ml, {fill:.3f} mm deep; spills at {_fmt(spill_at)}"
    elif got.exact:
        summary = "holds no liquid filled along up (every basin leaks below its brim)"
    else:
        summary = f"holds no liquid filled along up (no basin wider than about {2 * voxel:.3g} mm)"
    if not got.exact:
        # the zero is the voxel scan's: a basin narrower or shallower than about two cells is not resolved
        accuracy = {"abs_mm": sig2_up(voxel)}
        method = "voxel"
    elif brep is not None:
        accuracy = {"abs_mm": sig2_up(max(chord, 1e-6)), "rel": 1e-6}
        method = "exact_brep"
    else:
        accuracy = {"abs_mm": 1e-6, "rel": 1e-9}
        method = "exact_mesh"
    return Result(data=data, summary=summary[:160], method=method, accuracy=accuracy)


def _fmt(p: list[float] | None) -> str:
    return "-" if p is None else "(" + ", ".join(f"{x:.3f}" for x in p) + ")"


def _default_voxel(mesh: Any) -> float:
    """A quarter of the thinnest wall (1st percentile of inward-ray thickness on 3000 samples)."""
    import numpy as np

    from cad_for_ai.lib.measure.deviation import surface_samples
    from cad_for_ai.lib.measure.thickness import ray_thickness

    verts, tris, labels = mesh.arrays()
    smp = surface_samples(verts, tris, labels, 3000)
    lo, hi = (np.asarray(c, dtype=np.float64) for c in mesh.bbox())
    size = float(np.linalg.norm(hi - lo)) or 1.0
    ray = ray_thickness(mesh.manifold, smp.points, smp.normals, of="material", standoff_mm=max(1e-7 * size, 1e-9))
    finite = ray[np.isfinite(ray) & (ray > 1e-6 * size)]
    wall = float(np.percentile(finite, 1.0)) if len(finite) else size / 50.0
    return max(wall / 4.0, size / 2000.0)


def _bounded(ctx: Ctx, mesh: Any, voxel: float, given: bool) -> float:
    """The voxel, coarsened (with W_LOW_RESOLUTION) when the scan grid would exceed lc.MAX_SCAN_VOXELS cells."""
    import numpy as np

    from cad_for_ai.lib.measure import capacity as lc

    lo, hi = (np.asarray(c, dtype=np.float64) for c in mesh.bbox())
    cells = float(np.prod((hi - lo) / voxel + 4.0))
    if cells <= lc.MAX_SCAN_VOXELS:
        return voxel
    coarse = voxel * math.ceil((cells / lc.MAX_SCAN_VOXELS) ** (1.0 / 3.0) * 100.0) / 100.0
    while float(np.prod((hi - lo) / coarse + 4.0)) > lc.MAX_SCAN_VOXELS:
        coarse *= 1.1
    what = "voxel_mm" if given else "the default voxel (thinnest wall / 4)"
    ctx.warn("W_LOW_RESOLUTION", f"measure.capacity: {what} {voxel:.4g} mm coarsened to {coarse:.4g} mm")
    return coarse


def _brep_volume(brep: Any, rot: np.ndarray, up_verts: np.ndarray, got: lc.Capacity, voxel: float) -> float | None:
    """The exact liquid volume on the B-rep (rotated so up is +z) at the spill height found on its tessellation."""
    import numpy as np
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf

    from cad_for_ai.lib.measure import capacity as lc

    trsf = gp_Trsf()
    r = rot
    trsf.SetValues(*[float(x) for x in r[0]], 0.0, *[float(x) for x in r[1]], 0.0, *[float(x) for x in r[2]], 0.0)
    shape = BRepBuilderAPI_Transform(brep.solid(), trsf, True).Shape()
    lo, hi = up_verts.min(axis=0), up_verts.max(axis=0)
    size = float(np.linalg.norm(hi - lo))
    delta = max(1e-6 * size, 1e-9)
    pad = max(2.0 * voxel, 1e-3 * size)
    try:
        return lc.brep_liquid(shape, lo, hi, pad, float(got.spill_z_mm) - delta, delta)  # type: ignore[arg-type]
    except ValueError:
        return None
