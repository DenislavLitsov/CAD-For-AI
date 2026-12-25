"""gcode.voxelize acceptance: bead volume, the hollow neck's filled ratio in its model, direction bins and
layers, and the voxel file."""

from __future__ import annotations

import io
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.gcode import synth
from cad_for_ai.ops.gcode import read as _read  # noqa: F401 - registers gcode.read and the toolpath fixtures
from cad_for_ai.ops.gcode import voxelize as _voxelize  # noqa: F401 - registers gcode.voxelize
from cad_for_ai.testing import call, fixture_model

W, H = 0.45, 0.2


def test_bead_volume_is_conserved() -> None:
    """One 10 mm bead (w 0.45, h 0.2): the stadium swept along L plus its two round ends,
    V = L h (w - h (1 - pi/4)) + pi (c^2 h + c pi r^2 + 4 r^3 / 3) with c = (w - h)/2, r = h/2 = 0.8405 mm3;
    at 0.01 mm voxels the occupied volume matches within 1 %."""
    g = synth.GcodeWriter()
    g.layer(0.2, H)
    g.path([(100.0, 100.0), (110.0, 100.0)], "outer_wall", W, H)
    tp = call("gcode.read", content=g.text()).models["out"]
    res = call("gcode.voxelize", toolpath=tp, voxel_mm=0.01)
    c, r = (W - H) / 2, H / 2
    exact = 10 * H * (W - H * (1 - math.pi / 4)) + math.pi * (c * c * H + c * math.pi * r * r + 4 * r**3 / 3)
    assert res.data["voxels"] * 0.01**3 == pytest.approx(exact, rel=0.01)


def test_hollow_neck_filled_ratio_in_the_model() -> None:
    """The two-wall neck voxelised in its model's frame (region = the cylinder's whole solid). The op measures the
    union of the stadium beads: per layer the two loops hold (L1 + L2) A, less the lens where the rounded sides of
    neighbouring beads (centres s apart) overlap, along the middle loop L_mid. L_i = 2 n tan(pi/n) (a - d_i) with
    d = w/2, w/2 + s/2, w/2 + s (64-gon, apothem a = 2.8 cos(pi/64)), A = h (w - h (1 - pi/4)); the lens is the
    overlap of the two side circles (radius r = h/2, centres D = s - (w - h) apart): 2 r^2 acos(D / 2r) -
    (D / 2) sqrt(4 r^2 - D^2) = 0.003626 mm2. Filled ratio = ((L1 + L2) A - L_mid lens) / (n a^2 tan(pi/n) h) =
    0.4820. The 50 %-height rule converges to it to first order in the voxel size (0.4894 at 0.05 mm, 0.4852 at
    0.025 mm); at 0.05 mm within 2 %, inside the declared abs_mm v/2 (0.6 v = 0.03 on this band)."""
    n, a = 64, 2.8 * math.cos(math.pi / 64)
    s = synth.spacing(W, H)
    area = synth.bead_area(W, H)

    def loop(d: float) -> float:
        return 2 * n * math.tan(math.pi / n) * (a - d)

    r, gap = H / 2, s - (W - H)
    lens = 2 * r * r * math.acos(gap / (2 * r)) - (gap / 2) * math.sqrt(4 * r * r - gap * gap)
    expected = (loop(W / 2) * area + loop(W / 2 + s) * area - loop(W / 2 + s / 2) * lens) / (
        n * a * a * math.tan(math.pi / n) * H
    )
    assert expected == pytest.approx(0.48204, abs=1e-5)
    res = call(
        "gcode.voxelize",
        toolpath="fixture:gcode_neck",
        voxel_mm=0.05,
        region="fixture:cylinder:r_mm=2.8,h_mm=10,segments=64::all",
    )
    assert res.data["filled_ratio"] == pytest.approx(expected, rel=0.02)
    assert abs(res.data["filled_ratio"] - expected) <= 0.6 * res.accuracy["abs_mm"] * 2


@pytest.mark.parametrize("voxel_mm", [0.4, 0.8])
def test_coarse_voxels_of_a_solid_neck_are_solid(voxel_mm: float) -> None:
    """Voxels of two and four layer heights (G-R14): the solid neck (concentric loops one spacing s apart) is
    solid wherever its beads cover at least half of each layer's height. Between two loops the column at the
    midpoint is covered where the stadium half-width (w - h)/2 + sqrt((h/2)^2 - u^2) reaches s/2: for |u| <=
    0.062 mm, 0.62 of the layer; at the outline the outer bead (centre w/2 inside it) covers half the height up to
    (w - h)/2 + (sqrt(3)/4) h = 0.2116 mm from its centre, so exactly the voxel centres more than 0.225 - 0.2116
    = 0.0134 mm inside the outline are occupied (checked with a 0.002 mm margin), and none outside it."""
    res = call(
        "gcode.voxelize",
        toolpath="fixture:gcode_neck:fill=solid",
        voxel_mm=voxel_mm,
        region="fixture:cylinder:r_mm=2.8,h_mm=10,segments=64::all",
    )
    vox = res.raw["voxels"]
    n, a = 64, 2.8 * math.cos(math.pi / 64)
    angles = 2 * math.pi * (np.arange(n) + 0.5) / n  # edge normals of the 64-gon (a vertex at angle 0)
    xs, ys = vox.centers(0), vox.centers(1)
    px, py = np.meshgrid(xs, ys, indexing="ij")
    depth = (a - (px[..., None] * np.cos(angles) + py[..., None] * np.sin(angles))).min(axis=-1)
    edge = (W - H) / 2 + math.sqrt(3) / 4 * H
    inside_far = depth > (W / 2 - edge) + 0.002
    outside = depth < 0.0
    printed = [iz for iz, z in enumerate(vox.centers(2)) if 0.0 < z < 10.0]
    assert len(printed) == round(10.0 / voxel_mm)
    for iz in printed:
        occ = vox.occ[:, :, iz]
        assert occ[inside_far].all() and not occ[outside].any()
    assert res.data["filled_ratio"] >= 0.9


def test_direction_bins_and_layers() -> None:
    """Infill along x falls in bin 0 (0-15 deg), along y in bin 6 (90-105 deg); every z-slice of 0.1 mm belongs to
    layer floor(z / 0.2) of the 0.2 mm layers."""
    for along, b in (("x", 0), ("y", 6)):
        res = call("gcode.voxelize", toolpath=f"fixture:gcode_zone_bar:infill_along={along}", voxel_mm=0.1)
        vox = res.raw["voxels"]
        bins = vox.dir_bin[vox.occ]
        assert np.bincount(bins, minlength=13).argmax() == b
        z = vox.centers(2)
        assert vox.z_layer.tolist() == np.floor(z / 0.2 + 1e-9).astype(int).tolist()


def test_voxel_file_round_trip(ws: object) -> None:
    """files.voxels (npz) holds occ, dir_bin, z_layer, origin_mm, voxel_mm and frame; its occ counts the voxels."""
    res = call("gcode.voxelize", toolpath="fixture:gcode_box:z_mm=0.4", voxel_mm=0.1)
    path = Path(ws.root) / res.files["voxels"]  # type: ignore[attr-defined]
    with np.load(io.BytesIO(path.read_bytes()), allow_pickle=False) as data:
        assert set(data.files) == {"occ", "dir_bin", "z_layer", "origin_mm", "voxel_mm", "frame"}
        assert int(data["occ"].sum()) == res.data["voxels"] and str(data["frame"]) == "model"
        assert float(data["voxel_mm"]) == pytest.approx(0.1)


def test_too_many_voxels_suggest_a_size() -> None:
    """F10: the 20 x 20 x 2 mm box of beads at 0.001 mm is 20000 x 20000 x 2000 = 8e11 voxels, over the 2e8 limit:
    E_TOO_LARGE on voxel_mm with a retry of the coarsest size that fits, 0.001 (8e11 / 2e8)^(1/3) = 0.01587,
    rounded up to two digits: 0.016 mm (1250 x 1250 x 125 = 1.95e8 voxels)."""
    from cad_for_ai.core.errors import CadError

    with pytest.raises(CadError) as info:
        call("gcode.voxelize", toolpath="fixture:gcode_box", voxel_mm=0.001)
    assert info.value.code == "E_TOO_LARGE" and info.value.param == "voxel_mm"
    assert info.value.retry == {"voxel_mm": pytest.approx(0.016)}
    assert math.ceil(20 / 0.016) ** 2 * math.ceil(2 / 0.016) <= 200_000_000


@pytest.mark.brep
@pytest.mark.parametrize(
    ("face", "low", "high"),
    [
        ("side[-x]", (-3, -10, 0), (-3, 10, 4)),
        ("side[+x]", (3, -10, 0), (3, 10, 4)),
        ("side[-y]", (-3, -10, 0), (3, -10, 4)),
        ("side[+y]", (-3, 10, 0), (3, 10, 4)),
        ("bottom", (-3, -10, 0), (3, 10, 0)),
        ("top", (-3, -10, 4), (3, 10, 4)),
    ],
)
def test_the_region_is_the_named_face_of_an_exact_part(ws: Any, face: str, low: tuple, high: tuple) -> None:
    """A bar 6 x 20 x 4 cropped to one face: the grid spans this face and a voxel (0.2 mm) around it, on the exact solid
    as on its mesh. The exact one gave the face before it in the list."""
    given = {"toolpath": "fixture:gcode_zone_bar:infill_along=y", "voxel_mm": 0.2}
    grids = []
    for name, kernel in (("solid", "brep"), ("mesh", "mesh")):
        ws.save(fixture_model("box", x_mm=6, y_mm=20, z_mm=4, kernel=kernel)[0], name, op="test", result=None)
        vox = call("gcode.voxelize", **given, region=f"{name}::box.{face}").raw["voxels"]
        for axis in range(3):
            centres = vox.centers(axis)
            assert centres[0] - 0.1 >= low[axis] - 0.2 - 1e-6 and centres[-1] + 0.1 <= high[axis] + 0.4 + 1e-6, name
            assert centres[-1] + 0.1 >= high[axis] and centres[0] - 0.1 <= max(low[axis], 0.0 if axis == 2 else -99)
        grids.append(vox.occ)
    assert np.array_equal(*grids)


def test_a_region_is_faces_or_bodies(ws: Any) -> None:
    """An edge or a corner cropped nothing, without a word."""
    for region in ("fixture:box::box.top^box.side[+x]", "fixture:box::vertices(max=z)"):
        with pytest.raises(CadError) as info:
            call("gcode.voxelize", toolpath="fixture:gcode_box:z_mm=0.4", region=region)
        assert (info.value.code, info.value.param) == ("E_PARAM_TYPE", "region")
