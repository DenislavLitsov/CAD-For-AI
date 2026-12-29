"""Analytic dimensions, cross sections and world-space placements, without exporting a display mesh."""

import json
import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef
from cad_for_ai.kernel.guards import KernelWarning
from cad_for_ai.kernel.model import raw_ref
from cad_for_ai.testing import fixture_model
from cad_for_ai.viewer.inspection import inspect_model

KERNELS = ["mesh", pytest.param("brep", marks=pytest.mark.brep)]


def inspect(model, tmp_path, *refs, **kwargs):
    if refs:
        result = inspect_model(model, "measure", {"refs": list(refs), **kwargs}, tmp_path)
    else:
        result = inspect_model(model, "section", kwargs, tmp_path)
    assert json.loads(json.dumps(result, allow_nan=False)) == result
    assert not list(tmp_path.iterdir())
    return result


@pytest.mark.parametrize("kernel", KERNELS)
def test_face_pair_and_pinned_raw_reference(kernel, tmp_path):
    box, _ = fixture_model("cube", kernel=kernel)
    result = inspect(box, tmp_path, "cube.top", "cube.bottom")
    assert result["method"] == "exact_" + kernel
    assert result["distance_mm"] == pytest.approx(10)
    assert result["angle_deg"] == pytest.approx(180)
    assert result["supplement_deg"] == pytest.approx(0)
    assert result["point_a_mm"][2] == pytest.approx(10)
    assert result["point_b_mm"][2] == pytest.approx(0)
    assert np.linalg.norm(np.subtract(result["point_a_mm"], result["point_b_mm"])) == pytest.approx(10)
    top = result["items"][0]
    assert top["normal"] == top["direction"] == [0, 0, 1]
    assert top["area_mm2"] == pytest.approx(100)
    assert top["center_mm"] == pytest.approx([0, 0, 10])
    assert top["diameter_mm"] is None
    local = raw_ref(box, "face", top["id"])
    with pytest.warns(KernelWarning, match="W_REF_UNSTABLE"):
        single = inspect(box, tmp_path, local)
    assert single["distance_mm"] is None and single["angle_deg"] is None
    assert single["items"][0]["area_mm2"] == pytest.approx(100)
    stale = local[:-1] + ("0" if local[-1] != "0" else "1")
    with pytest.raises(CadError, match="E_REF_STALE"):
        inspect(box, tmp_path, stale)
    corner = inspect(box, tmp_path, "cube.top", "cube.side[+x]")
    assert corner["angle_deg"] == pytest.approx(90)
    assert corner["distance_mm"] == pytest.approx(0, abs=1e-8)


@pytest.mark.brep
def test_true_bore_not_a_polygon(tmp_path):
    part, _ = fixture_model("bracket", kernel="brep")
    prop = inspect(part, tmp_path, "hole.wall[0]")["items"][0]
    assert prop["type"] == "cyl" and prop["diameter_mm"] == pytest.approx(10)
    assert prop["method"] == prop["radius_method"] == "exact_brep" and prop["fit_rms_mm"] is None
    assert prop["area_mm2"] == pytest.approx(80 * math.pi, abs=1e-8)
    assert prop["center_mm"] == pytest.approx([15, 0, 4], abs=1e-9)
    assert prop["axis"] == prop["direction"] == [0, 0, 1] and prop["normal"] is None


def test_mesh_primitive_fit_and_non_unique_angle(tmp_path):
    sphere, _ = fixture_model("sphere")
    face = inspect(sphere, tmp_path, "sphere.surface")["items"][0]
    assert face["radius_method"] == "fit" and face["fit_rms_mm"] < 1e-8
    assert face["diameter_mm"] == pytest.approx(20)
    assert face["center_mm"] == pytest.approx([0, 0, 10], abs=1e-9)
    assert face["axis"] is None and face["normal"] is None
    plate, _ = fixture_model("plate_holes")
    holes = inspect(plate, tmp_path, "hole.wall[0]", "hole.wall[1]")
    assert holes["distance_mm"] > 0 and holes["angle_deg"] is None
    assert all(f["diameter_mm"] == pytest.approx(5) for f in holes["items"])


@pytest.mark.parametrize("kernel", KERNELS)
def test_cone_diameter_at_centroid_and_angle(tmp_path, kernel):
    part, _ = fixture_model("chamfer_block", kernel=kernel)
    result = inspect(part, tmp_path, "chamfer_block.chamfer", "chamfer_block.bottom")
    assert result["angle_deg"] == pytest.approx(45)
    assert result["items"][0]["center_mm"][2] == pytest.approx(25 / 9)
    assert result["items"][0]["diameter_mm"] == pytest.approx(2 * (5 + 25 / 9))


@pytest.mark.parametrize(
    "axis,level,area,perimeter,center",
    [
        ("x", 5, 300, 80, [5, 0, 15]),
        ("y", -1, 600, 100, [0, -1, 15]),
        ("z", 30, 200, 60, [0, 0, 30]),
        ("z", 31, 0, 0, None),
    ],
)
def test_world_loops_and_empty_or_coplanar_slice(tmp_path, axis, level, area, perimeter, center):
    block, _ = fixture_model("box", x_mm=20, y_mm=10, z_mm=30)
    cut = inspect(block, tmp_path, axis=axis, level_mm=level)
    assert cut["method"] == "exact_mesh" and cut["aggregation"] == "solid"
    assert cut["area_mm2"] == pytest.approx(area) and cut["perimeter_mm"] == pytest.approx(perimeter)
    assert not cut["holes"]
    if center:
        assert cut["centroid_mm"] == pytest.approx(center)
        assert cut["regions"] == 1
        (loop,) = cut["loops_mm"]
        assert loop[0] != loop[-1]
        assert all(p["xyz".index(axis)] == level for p in loop)
    else:
        assert cut["centroid_mm"] is None and cut["regions"] == 0 and cut["loops_mm"] == []


@pytest.mark.brep
def test_oblique_brep_section_retains_elliptical_perimeter(tmp_path):
    from build123d import Cylinder, Rot
    from scipy.special import ellipe

    from cad_for_ai.kernel.brep import BrepModel

    rod = BrepModel.from_shape(Rot(70, 0, 0) * Cylinder(5, 60), feature="rod")
    cut = inspect(rod, tmp_path, axis="z", level_mm=0)
    a, b = 5 / math.cos(math.radians(70)), 5
    assert cut["area_mm2"] == pytest.approx(math.pi * a * b, rel=1e-9)
    assert cut["perimeter_mm"] == pytest.approx(4 * a * ellipe(1 - (b / a) ** 2), rel=1e-9)


@pytest.mark.brep
def test_round_section_uses_curves_and_keeps_void(tmp_path):
    tube, _ = fixture_model("tube", kernel="brep", od_mm=12, id_mm=8)
    cut = inspect(tube, tmp_path, axis="z", level_mm=10)
    assert cut["method"] == "exact_brep"
    assert cut["area_mm2"] == pytest.approx(20 * math.pi, abs=1e-8)
    assert cut["perimeter_mm"] == pytest.approx(20 * math.pi, abs=1e-8)
    assert cut["centroid_mm"] == pytest.approx([0, 0, 10], abs=1e-9)
    assert cut["regions"] == cut["holes"] == 1 and len(cut["loops_mm"]) == 2
    for loop in cut["loops_mm"]:
        xy = np.asarray(loop)[:, :2]
        r = np.linalg.norm(xy, axis=1)
        assert np.allclose(r, r[0]) and round(r[0]) in {4, 6}


@pytest.mark.brep
@pytest.mark.parametrize("kernel", ["mesh", "brep"])
@pytest.mark.parametrize("axis,level,area,perimeter", [("z", 4, 2400, 200), ("y", 11, 480, 136)])
def test_section_in_the_plane_of_a_face_or_touching_a_wall(tmp_path, kernel, axis, level, area, perimeter):
    """Plate 60 x 40 x 8 with a boss at x 5..15, y -8..8, z 4..20 and a blind hole r 5 at (-15, 6), z 0..4. The slider
    stops at the plate's top and at the side of the hole: one contour each, the plate's own."""
    from build123d import Box, Cylinder, Pos

    from cad_for_ai.kernel.brep import BrepModel

    part = Box(60, 40, 8) + Pos(10, 0, 12) * Box(10, 16, 16) - Pos(-15, 6, 2) * Cylinder(5, 4)
    if axis == "z":  # the mouth of the hole lies in this plane too, so leave the hole out
        part = Box(60, 40, 8) + Pos(10, 0, 12) * Box(10, 16, 16)
    model = BrepModel.from_shape(part, feature="plate")
    cut = inspect(model if kernel == "brep" else model.tessellate(0.01, 2.0), tmp_path, axis=axis, level_mm=level)
    assert cut["area_mm2"] == pytest.approx(area) and cut["perimeter_mm"] == pytest.approx(perimeter)
    assert (cut["regions"], cut["holes"], len(cut["loops_mm"])) == (1, 0, 1)


@pytest.mark.brep
def test_section_of_pipes_at_the_ends_of_the_slider(tmp_path):
    """Two pipes d 20 side by side on z = 0. At the lowest and highest stop the plane only touches them: nothing is cut."""
    from build123d import Compound, Cylinder, Pos, Rot

    from cad_for_ai.kernel.brep import BrepModel

    pipe = Cylinder(10, 60) - Cylinder(8, 60)
    lying = Compound([(Pos(x, 0, 10) * Rot(90, 0, 0) * pipe).solids()[0] for x in (0, 20)])
    model = BrepModel.from_shape(lying, feature="pipes")
    for level, area, regions in ((0, 0, 0), (20, 0, 0), (10, 480, 3)):
        cut = inspect(model, tmp_path, axis="z", level_mm=level)
        assert cut["area_mm2"] == pytest.approx(area) and cut["regions"] == regions and len(cut["loops_mm"]) == regions


@pytest.mark.parametrize("kernel", KERNELS)
def test_pair_and_section_at_rotated_pose(tmp_path, kernel):
    box, _ = fixture_model("cube", kernel=kernel)
    refs = {name: PartRef(box.version_hash(), "part@v1") for name in ("base", "moving")}
    shift = np.eye(4)
    shift[:3, 3] = [20, 0, 0]
    asm = AsmModel(
        parts=refs,
        placements={"moving": shift},
        joints=(Joint("turn", "revolute", "base", "moving", (20, 0, 0), range=(0, 90)),),
    ).with_parts({key: box for key in refs})
    home = inspect(asm, tmp_path, "base/cube.side[+x]", "moving/cube.side[+y]")
    assert home["angle_deg"] == pytest.approx(90)
    pose = {"turn": 90}
    result = inspect(asm, tmp_path, "base/cube.side[+x]", "moving/cube.side[+y]", pose=pose)
    assert result["items"][1]["centroid_mm"] == pytest.approx([15, 0, 5], abs=1e-8)
    assert result["items"][1]["normal"] == pytest.approx([-1, 0, 0], abs=1e-8)
    assert result["angle_deg"] == pytest.approx(180)
    assert result["distance_mm"] == pytest.approx(10)
    cut = inspect(asm, tmp_path, axis="z", level_mm=5, pose=pose)
    assert cut["aggregation"] == "part_sum" and cut["area_mm2"] == pytest.approx(200)
    assert cut["centroid_mm"] == pytest.approx([10, 0, 5], abs=1e-8)
    assert [(p["name"], p["start"], p["count"]) for p in cut["parts"]] == [("base", 0, 1), ("moving", 1, 1)]
    single = inspect(asm, tmp_path, axis="x", level_mm=19, pose=pose)
    assert single["area_mm2"] == pytest.approx(100)
    assert single["centroid_mm"] == pytest.approx([19, 0, 5], abs=1e-8)
    assert len(single["loops_mm"]) == 1
    with pytest.raises(CadError):
        inspect(asm, tmp_path, axis="z", level_mm=5, pose={"turn": 95})


@pytest.mark.parametrize(
    "job,args",
    [
        ("anything", {}),
        ("measure", {"refs": "cube.top"}),
        ("measure", {"refs": []}),
        ("measure", {"refs": ["cube.top"] * 3}),
        ("measure", {"refs": ["fixture:cube::cube.top"]}),
        ("measure", {"refs": ["point(0,0,0)"]}),
        ("measure", {"refs": ["cube.top^cube.side[+x]"]}),
        ("measure", {"refs": ["cube.top"], "pose": {"turn": 12}}),
        ("measure", {"refs": [None]}),
        ("section", {"axis": "xy", "level_mm": 0}),
        ("section", {"axis": "x", "level_mm": True}),
        ("section", {"axis": "z", "level_mm": float("inf")}),
        ("section", {"axis": "z", "level_mm": float("nan")}),
    ],
)
def test_invalid_requests(tmp_path, job, args):
    with pytest.raises((ValueError, CadError)):
        inspect_model(fixture_model("cube")[0], job, args, tmp_path)
