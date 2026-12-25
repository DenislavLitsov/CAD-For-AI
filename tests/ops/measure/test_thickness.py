"""measure.thickness acceptance: the B-rep tube by rays and by inscribed spheres, the hollow
sphere, a shelled box, two plates with a gap, in-plane layer widths, regions and thin spots."""

from __future__ import annotations

import math

import manifold3d as m3d
import numpy as np
import pytest

import cad_for_ai
from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.ops.measure import thickness as _thickness  # noqa: F401 - registers measure.thickness
from cad_for_ai.testing import approx, call, envelope


def _save(manifold: m3d.Manifold, name: str, feature: str) -> str:
    cad_for_ai.save(MeshModel.from_manifold(manifold, feature=feature, roles_by_normal=True), name)
    return name


@pytest.mark.brep
def test_tube_brep_ray_is_two_within_chord() -> None:
    """Tube OD 20 / ID 16 (B-rep): (20 - 16) / 2 = 2.000 along every radial ray. Samples sit on the exact faces and
    the rays are cast on the tessellation, so min and median lie within the chord tolerance (accuracy abs_mm)."""
    res = call("measure.thickness", model="fixture:tube:kernel=brep", limit_mm=2.5, samples=2000)
    tol = res.accuracy["abs_mm"]
    assert tol == approx(0.01) and res.method == "sampled"
    assert res.data["min_mm"] == approx(2.0, abs=tol)
    assert res.data["median_mm"] == approx(2.0, abs=tol)
    assert res.data["max_mm"] == approx(20.0, abs=tol)  # the axial rays from the end faces: h = 20
    assert res.data["spots"]["top"][0]["ref"] in ("tube.inner", "tube.outer")


@pytest.mark.brep
def test_tube_brep_sphere_within_half_voxel() -> None:
    """The largest inscribed sphere of a 2 mm tube wall has diameter 2.000; with voxel_mm 0.05 the declared accuracy
    is max(chord 0.01, voxel / 2) = 0.025, and min and median lie within it. On the walls alone (region tube.outer)
    the max is 2.000 too: no sphere spans the 20 mm axial length. A sphere tangent to an end face is stopped by the
    cylinders at 90 deg (an edge ball, not a wall), so the end-face samples take their ray value, the axial length
    h = 20.000, as by method ray (the whole model's max)."""
    res = call("measure.thickness", model="fixture:tube:kernel=brep", method="sphere", voxel_mm=0.05, samples=1000)
    assert res.accuracy["abs_mm"] == approx(0.025) and res.accuracy["voxel_mm"] == approx(0.05)
    assert res.data["min_mm"] == approx(2.0, abs=0.025)
    assert res.data["median_mm"] == approx(2.0, abs=0.025)
    assert res.data["max_mm"] == approx(20.0, abs=0.025)
    wall = call(
        "measure.thickness",
        model="fixture:tube:kernel=brep",
        method="sphere",
        voxel_mm=0.05,
        samples=1000,
        region="tube.outer",
    )
    assert wall.data["min_mm"] == approx(2.0, abs=0.025) and wall.data["max_mm"] == approx(2.0, abs=0.025)


@pytest.mark.brep
def test_hollow_sphere_is_ro_minus_ri() -> None:
    """Hollow sphere Ro 10, Ri 8 (B-rep, concentric): every normal ray crosses the shell radially: Ro - Ri = 2.000
    within the chord tolerance."""
    res = call("measure.thickness", model="fixture:hollow_sphere:kernel=brep", samples=1500)
    tol = res.accuracy["abs_mm"]
    for key in ("min_mm", "median_mm", "max_mm"):
        assert res.data[key] == approx(10.0 - 8.0, abs=tol)


def test_a_long_name_does_not_halve_the_last_number() -> None:
    """The summary names the part. With a long name the line is full before its end, "(ray, 20000 samples)", and ends
    after a whole word."""
    plate = m3d.Manifold.cube((40, 20, 1.23)) + m3d.Manifold.cube((3, 20, 12.345))
    for length in range(60, 100, 3):
        env = envelope("measure.thickness", model=MeshModel.from_manifold(plate, feature="a" * length), samples=20000)
        text = env["summary"]
        assert len(text) <= 160 and text.endswith(("(ray, 20000 samples)", " ...")), text
        assert not {"2", "20", "200", "2000"} & {word.strip("(),") for word in text.split()}


def test_shelled_box_ray_is_two() -> None:
    """A closed box 20 x 20 x 20 shelled to 16 x 16 x 16 inside: every wall is (20 - 16) / 2 = 2.000 thick, exactly
    (axis-aligned faces, rays along the normals); the largest values are rays leaving a face near the outer edges
    through the void-free corner blocks, at most the full 20 mm width."""
    name = _save(
        m3d.Manifold.cube((20, 20, 20), center=True) - m3d.Manifold.cube((16, 16, 16), center=True), "shell", "shell"
    )
    res = call("measure.thickness", model=name, samples=2000)
    assert res.data["min_mm"] == approx(2.0) and res.data["median_mm"] == approx(2.0)
    assert res.data["p05_mm"] == approx(2.0) and res.data["max_mm"] <= 20.0 + 1e-9
    assert res.data["thin_area_mm2"] == 0.0 and res.data["spots"] == {"n": 0, "top": []}


def test_two_plates_gap_is_one_and_a_half() -> None:
    """Two 20 x 20 x 2 plates at z 0..2 and 3.5..5.5: of=gap gives the empty slot 3.5 - 2 = 1.500 (rays leave the
    facing faces outward; the outer faces have no opposite wall inside the bounding box). The two_boxes fixture
    with gap_mm=1.5 gives the same along x."""
    name = _save(
        m3d.Manifold.cube((20, 20, 2)) + m3d.Manifold.cube((20, 20, 2)).translate((0, 0, 3.5)), "plates", "plates"
    )
    res = call("measure.thickness", model=name, of="gap", samples=2000)
    assert res.data["min_mm"] == approx(1.5) and res.data["max_mm"] == approx(1.5)
    two = call("measure.thickness", model="fixture:two_boxes:gap_mm=1.5", of="gap", samples=2000)
    assert two.data["min_mm"] == approx(1.5) and two.summary.startswith("min gap 1.500 mm")


def test_layer_method_reads_in_plane_width() -> None:
    """A slab 2 x 20 x 20 sheared by x' = x + z: every horizontal section is a 2 x 20 rectangle, so the in-plane
    (layer) width is 2.000 exactly, while the wall is 2 / sqrt(2) = 1.414 thick along its normal (ray). The mesh
    tube (72-gon walls, same vertex angles inside and out) is (ro - ri) cos(pi / 72) = 1.998096 wide in every
    layer (polygon-exact)."""
    shear = np.array([[1.0, 0.0, 1.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]])
    name = _save(m3d.Manifold.cube((2, 20, 20)).transform(shear), "slab", "slab")
    layer = call("measure.thickness", model=name, method="layer", voxel_mm=1.0, samples=2000)
    assert layer.data["median_mm"] == approx(2.0, abs=1e-9)
    assert layer.accuracy["voxel_mm"] == approx(1.0)
    ray = call("measure.thickness", model=name, samples=2000)  # the slanted faces hold 88 % of the area
    assert ray.data["median_mm"] == approx(2.0 / math.sqrt(2.0), abs=1e-9)
    tube = call("measure.thickness", model="fixture:tube", method="layer", samples=2000)
    assert tube.data["min_mm"] == approx(2.0 * math.cos(math.pi / 72), rel=1e-9)


def test_region_limits_the_samples() -> None:
    """Mesh tube 20/16 h 20: the end face alone (region tube.top) is measured along the axis: every ray runs the
    full height 20.000; the outer wall alone reads the polygon-exact 2 cos(pi / 72) as its minimum. A region of
    edges is a parameter error."""
    top = call("measure.thickness", model="fixture:tube", region="tube.top", samples=500)
    assert top.data["min_mm"] == approx(20.0) and top.data["max_mm"] == approx(20.0)
    outer = call("measure.thickness", model="fixture:tube", region="tube.outer", samples=500)
    assert outer.data["min_mm"] == approx(2.0 * math.cos(math.pi / 72), rel=1e-9)
    with pytest.raises(CadError) as info:
        call("measure.thickness", model="fixture:tube", region="edges(all)")
    assert info.value.code == "E_PARAM_TYPE" and info.value.param == "region"


def test_spots_name_the_thin_face() -> None:
    """A 20 x 20 x 10 block with a 10 x 10 pocket from the top down to z = 0.5 leaves a 0.5 mm floor: min 0.500
    exactly, one spot (the floor's two sides lie within the 2 mm merge radius) named after the floor, and the thin
    area holds the 10 x 10 pocket floor (100 mm2) plus the samples of the bottom face under it (about 100 mm2);
    the 5 mm side walls are not thin."""
    block = MeshModel.from_manifold(
        m3d.Manifold.cube((20, 20, 10)).translate((-10, -10, 0)), feature="block", roles_by_normal=True
    )
    pocket = MeshModel.from_manifold(
        m3d.Manifold.cube((10, 10, 10)).translate((-5, -5, 0.5)), feature="pocket", roles_by_normal=True
    )
    cad_for_ai.save(block.boolean(pocket, "cut", feature="cut1"), "pocketed")
    res = call("measure.thickness", model="pocketed", limit_mm=0.8, samples=4000)
    assert res.data["min_mm"] == approx(0.5)
    spots = res.data["spots"]
    assert spots["n"] == 1 and spots["top"][0]["thickness_mm"] == approx(0.5)
    assert spots["top"][0]["ref"] in ("pocket.bottom", "block.bottom")
    assert res.data["thin_area_mm2"] == approx(200.0, rel=0.05)
    env = envelope("measure.thickness", model="pocketed", limit_mm=0.8, samples=4000)
    assert env["summary"].startswith("min wall 0.500 mm") and env["method"] == "sampled"


def test_thin_rod_thin_area_by_every_method() -> None:
    """A rod r 0.3, h 10 (fixture cylinder: a 16-gon prism) is 2 r cos(pi/16) = 0.588471 wide across its parallel
    facets, below limit 0.8 everywhere on its side: the thin area is the side, 16 x 2 r sin(pi/16) x h = 18.727 mm2
    (polygon-exact), within the sampling granularity (each of 4000 samples stands for about 0.005 mm2: 1 %). The
    largest ball tangent off a facet's midline is pinched by the next facet (an edge ball), so the sphere and layer
    methods read those samples by their ray: all three methods agree. The caps read the axial 10.000."""
    side = 16 * 2 * 0.3 * math.sin(math.pi / 16) * 10.0
    width = 2 * 0.3 * math.cos(math.pi / 16)
    for method in ("ray", "sphere", "layer"):
        res = call(
            "measure.thickness", model="fixture:cylinder:r_mm=0.3,h_mm=10", method=method, limit_mm=0.8, samples=4000
        )
        assert res.data["thin_area_mm2"] == approx(side, rel=0.01), method
        assert res.data["min_mm"] == approx(width, rel=1e-9) and res.data["median_mm"] == approx(width, rel=1e-9)


def test_sphere_and_layer_on_blocky_solids() -> None:
    """Every sample gets a value: a ball (disk) stopped by an adjacent face at a convex edge (90 deg) measures the
    edge, so that sample takes its ray value. The 10 mm cube: 10.000 everywhere by both methods (balls of diameter
    10 at the face centres, rays of 10 elsewhere; every section a 10 x 10 square). A 40 x 40 x 3 plate by sphere:
    3.000 on its large faces (min and median: 2 x 1600 of 3680 mm2), its 3 mm side faces 40.000 across the plate
    by ray (max); by layer every section is the 40 x 40 square, 40.000 wide in-plane."""
    for method in ("sphere", "layer"):
        cube = call("measure.thickness", model="fixture:cube", method=method, samples=2000)
        assert cube.data["min_mm"] == approx(10.0) and cube.data["max_mm"] == approx(10.0), method
    plate = "fixture:box:x_mm=40,y_mm=40,z_mm=3"
    sphere = call("measure.thickness", model=plate, method="sphere", samples=3000)
    assert sphere.data["min_mm"] == approx(3.0) and sphere.data["median_mm"] == approx(3.0)
    assert sphere.data["max_mm"] == approx(40.0)
    layer = call("measure.thickness", model=plate, method="layer", samples=3000)
    assert layer.data["min_mm"] == approx(40.0) and layer.data["max_mm"] == approx(40.0)
    with pytest.raises(CadError) as info:
        call("measure.thickness", model=plate, method="sphere", of="gap", samples=500)
    assert info.value.code == "E_GEOM_EMPTY" and info.value.param == "of" and "no gap" in str(info.value)
