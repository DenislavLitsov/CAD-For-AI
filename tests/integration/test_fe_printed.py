"""Integration (after the merge): printed-mode fe.voxel_static on the real gcode.voxelize.

- A recorded slicer G-code (tests/data/slicers/orca242_cube10.gcode: OrcaSlicer 2.4.2, the 10 mm fixture cube with
  two walls, solid top and bottom and sparse infill, 50 layers of 0.2 mm) reproduces the stubbed results within
  2 %: the same voxels handed in through a stub give the same stiffness, and the recorded beads rasterised the way
  the stubbed acceptance tests rasterise synthetic beads (rectangles, tests/ops/fe/test_voxel_static.py) give the
  stiffness of the real voxeliser within 2 %.
- G-code text written from known beads by WP-gcode's toolpath fixtures and parsed by the real reader reproduces the
  closed forms the stubbed acceptance tests check: a solid printed bar pulled along z (E_z A_printed / L) and the
  two-wall hollow neck against the same neck printed solid (the printed area ratio).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from cad_for_ai.api import save
from cad_for_ai.core.result import Result
from cad_for_ai.kernel.model import Intent
from cad_for_ai.ops.fe import voxel_static as _voxel_static  # noqa: F401 - registers fe.voxel_static
from cad_for_ai.testing import call, fixture_model, profile, stub_op

pytestmark = pytest.mark.integration

E, EZ = 2000.0, 0.75
MATERIAL = {
    "density_g_cm3": 1.0,
    "e_mpa": E,
    "poisson_ratio": 0.3,
    "yield_mpa": 50.0,
    "uts_mpa": 60.0,
    "fdm": {"e_z_ratio": EZ, "e_across_ratio": 0.9, "bond_strength_ratio": 0.5},
}


def _rollers(model: Any, bottom: str, side_x: str, side_y: str) -> Any:
    return model.evolve(
        intents=(
            Intent("hold_z", "fixture", (bottom,), {"dofs": "z"}),
            Intent("hold_x", "fixture", (side_x,), {"dofs": "x"}),
            Intent("hold_y", "fixture", (side_y,), {"dofs": "y"}),
        )
    )


def test_printed_solid_bar_matches_e_z_a_over_l(ws: Any) -> None:
    """fixture:gcode_box 4 x 4 x 2 (two walls and solid infill, 10 layers of 0.2 mm) on its model, voxel 0.1:
    the real voxels fill about the whole section, and the stiffness along z is E_z x filled_ratio x A / L =
    1500 x f x 16 / 2 within 2 % (the stubbed test: E_z A / L for a dense bar)."""
    box, _ = fixture_model("box", x_mm=4, y_mm=4, z_mm=2)
    ref = save(_rollers(box, "box.bottom", "box.side[-x]", "box.side[-y]"), "fe_bar")
    tp = "fixture:gcode_box:x_mm=4,y_mm=4,z_mm=2"
    vox = call("gcode.voxelize", toolpath=tp, voxel_mm=0.1, region=f"{ref}::all")
    filled = float(vox.data["filled_ratio"])
    assert filled > 0.9
    with profile("material", "fe_int", MATERIAL) as mat:
        res = call(
            "fe.voxel_static",
            model=ref,
            mode="printed",
            toolpath=tp,
            material=mat,
            voxel_mm=0.1,
            loads=[{"at": "box.top", "force_n": [0, 0, 10]}],
        )
    expected = EZ * E * filled * 16.0 / 2.0
    assert res.data["stiffness_n_per_mm"] == pytest.approx(expected, rel=0.02)


def test_printed_hollow_neck_area_ratio(ws: Any) -> None:
    """fixture:gcode_neck (r 2.8 mm, two walls, 50 layers) hollow and filled, voxel 0.2: the axial stiffness ratio
    equals the printed area ratio (hollow filled_ratio / solid filled_ratio from gcode.voxelize) within 2 %, and the
    exact filled ratio of the two-wall neck 1 - ((a - w - s) / a)^2 = 0.519 (apothem a = 2.8 cos(pi/64), w 0.45,
    s = w - h (1 - pi/4) the bead spacing at h 0.2) within 5 % (voxels of 0.2 mm on 0.45 mm beads)."""
    neck, _ = fixture_model("cylinder", r_mm=2.8, h_mm=10, segments=64)
    # free lateral contraction on a round section: z on the bottom; x at the two bottom points on the y axis and y at
    # one on the x axis (where the uniaxial contraction moves them along the other axis only)
    model = neck.evolve(
        intents=(
            Intent("hold_z", "fixture", ("cylinder.bottom",), {"dofs": "z"}),
            Intent("pin_x", "fixture", ("point(0,-2.8,0)", "point(0,2.8,0)"), {"dofs": "x"}),
            Intent("pin_y", "fixture", ("point(-2.8,0,0)",), {"dofs": "y"}),
        )
    )
    ref = save(model, "fe_neck")
    a = 2.8 * math.cos(math.pi / 64)  # apothem of the 64-gon
    exact_ratio = 1.0 - ((a - 0.45 - (0.45 - 0.2 * (1 - math.pi / 4))) / a) ** 2
    stiff, filled = {}, {}
    with profile("material", "fe_int", MATERIAL) as mat:
        for fill in ("none", "solid"):
            tp = f"fixture:gcode_neck:r_mm=2.8,walls=2,fill={fill}"
            filled[fill] = float(
                call("gcode.voxelize", toolpath=tp, voxel_mm=0.2, region=f"{ref}::all").data["filled_ratio"]
            )
            res = call(
                "fe.voxel_static",
                model=ref,
                mode="printed",
                toolpath=tp,
                material=mat,
                voxel_mm=0.2,
                loads=[{"at": "cylinder.top", "force_n": [0, 0, 10]}],
            )
            stiff[fill] = res.data["stiffness_n_per_mm"]
    ratio = stiff["none"] / stiff["solid"]
    assert ratio == pytest.approx(filled["none"] / filled["solid"], rel=0.02)
    assert ratio == pytest.approx(exact_ratio, rel=0.05)


RECORDED = Path(__file__).resolve().parents[1] / "data" / "slicers" / "orca242_cube10.gcode"


def _rect_voxels(cols: dict, shift_xy: tuple[float, float], origin: np.ndarray, v: float, shape: tuple) -> dict:
    """The stubbed tests' rasteriser on recorded beads: a voxel is solid when its centre lies on an extrusion
    (along its segment, within width / 2 across it, z_top - height < z <= z_top); dir_bin = floor(angle / 15 deg)
    of the bead; z_layer = the bead layer of each z-slice; beads shifted by shift_xy into the model frame."""
    ctr = [origin[a] + (np.arange(shape[a]) + 0.5) * v for a in range(3)]
    gx, gy = np.meshgrid(ctr[0], ctr[1], indexing="ij")
    occ = np.zeros(shape, dtype=bool)
    dir_bin = np.full(shape, 255, dtype=np.uint8)
    z_layer = np.full(shape[2], -1, dtype=np.int32)
    ext = np.flatnonzero((cols["kind"] == 1) & (cols["width_mm"] > 0) & (cols["height_mm"] > 0))
    for i in ext:
        p0 = np.array([cols["x0_mm"][i], cols["y0_mm"][i]]) + shift_xy
        p1 = np.array([cols["x1_mm"][i], cols["y1_mm"][i]]) + shift_xy
        d = p1 - p0
        length = float(np.hypot(*d))
        if length <= 0:
            continue
        t = d / length
        along = (gx - p0[0]) * t[0] + (gy - p0[1]) * t[1]
        across = -(gx - p0[0]) * t[1] + (gy - p0[1]) * t[0]
        hit = (along >= -1e-9) & (along <= length + 1e-9) & (np.abs(across) <= cols["width_mm"][i] / 2 + 1e-9)
        top, h = cols["z1_mm"][i], cols["height_mm"][i]
        b = int(math.degrees(math.atan2(d[1], d[0])) % 180.0 // 15.0)
        for k in np.flatnonzero((ctr[2] > top - h + 1e-9) & (ctr[2] <= top + 1e-9)):
            occ[:, :, k] |= hit
            dir_bin[:, :, k][hit] = b
            z_layer[k] = int(cols["layer"][i])
    return {"occ": occ, "dir_bin": dir_bin, "z_layer": z_layer, "origin_mm": origin, "voxel_mm": v, "frame": "model"}


def test_recorded_cube_reproduces_the_stubbed_voxels(ws: Any) -> None:
    """The recorded 10 mm cube (placed at (110, 110) on the bed; gcode.voxelize registers it to fixture:cube),
    held on its bottom and pushed down 10 N on its top, voxel 0.2 mm: (1) gcode.voxelize stubbed to return the very
    voxels it made gives the same stiffness (to 1e-9: the plumbing, frame and cache paths agree); (2) the recorded
    beads rasterised as rectangles, as the stubbed acceptance tests do, give the real voxeliser's stiffness within
    2 %; (3) it lies between the two perimeter walls alone, E_z 4 x 10 x (0.42 + 0.45) / L less the corners
    (1500 x 31.8 / 10 = 4770 N/mm), and the solid cube E_z A / L = 1500 x 100 / 10 = 15000 N/mm."""
    from cad_for_ai.core.ctx import Ctx

    gcode = RECORDED.as_posix()
    cube, _ = fixture_model("cube")
    ref = save(cube, "cube10")
    args = {
        "model": ref,
        "mode": "printed",
        "toolpath": gcode,
        "voxel_mm": 0.2,
        "fixtures": ["cube.bottom"],
        "loads": [{"at": "cube.top", "force_n": [0, 0, -10]}],
    }
    with profile("material", "fe_int", MATERIAL) as mat:
        real = call("fe.voxel_static", material=mat, **args)
        made = call("gcode.voxelize", toolpath=gcode, voxel_mm=0.2, region=f"{ref}::all")
        with np.load(Path(ws.root) / made.files["voxels"]) as z:
            vox = {k: z[k] for k in z.files}
        with stub_op("gcode.voxelize", fn=lambda **p: Result(data={"filled_ratio": 1.0}, raw={"voxels": vox})):
            same = call("fe.voxel_static", material=mat, **args)
        read = call("gcode.read", path=gcode)
        cols = Ctx(op="fe.voxel_static", workspace=ws).load(read.models["out"], "toolpath").cols
        origin = np.asarray(vox["origin_mm"], dtype=np.float64)
        rect = _rect_voxels(cols, (-110.0, -110.0), origin, 0.2, tuple(np.asarray(vox["occ"]).shape))
        with stub_op("gcode.voxelize", fn=lambda **p: Result(data={"filled_ratio": 1.0}, raw={"voxels": rect})):
            stubbed = call("fe.voxel_static", material=mat, **args)
    k = real.data["stiffness_n_per_mm"]
    assert same.data["stiffness_n_per_mm"] == pytest.approx(k, rel=1e-9)
    assert stubbed.data["stiffness_n_per_mm"] == pytest.approx(k, rel=0.02)
    assert 4770.0 < k < 15000.0
