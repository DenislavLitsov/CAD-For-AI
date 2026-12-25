"""Known rigid motions, symmetric ambiguity, outliers and scans that do not belong to the part."""

import json
import math
import re

import manifold3d as md
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.pointcloud import PointCloudModel
from cad_for_ai.ops.scan import register as _registration  # noqa:F401
from cad_for_ai.testing import call, envelope, fixture_model

BOX = "fixture:box:x_mm=20,y_mm=10,z_mm=5"
TURN = np.linalg.qr(np.array([[1.0, 2.0, 0.5], [-1.5, 1.0, 1.0], [0.3, -1.0, 2.0]]))[0]
TURN *= np.sign(np.linalg.det(TURN))
SHIFT = np.array([30.0, -20.0, 10.0])


def _bracket(x=45, y=25, z=25, wall=5, scale=1.0):
    """An angle with a block beside the web: no plane or axis of symmetry."""
    box = md.Manifold.cube
    solid = box((x, y, wall)) + box((wall, y, z)) + box((10, 8, 9)).translate((x * 0.6, 4, wall))
    return MeshModel.from_manifold(solid.scale((scale,) * 3), feature="part", roles_by_normal=True)


def _sheet(x=60, y=40, t=2, hole=(52, 33), d=3):
    """A thin sheet with one small hole near a corner. Turned by half a turn it lies on itself, except at the hole."""
    cut = md.Manifold.cylinder(20, d / 2, d / 2, 48).translate((*hole, -5))
    return MeshModel.from_manifold(md.Manifold.cube((x, y, t)) - cut, feature="sheet", roles_by_normal=True)


def _cover(hole_x):
    """An open cover of 60 x 40 x 15 mm with 2 mm walls and a 3 mm cable hole in one long side."""
    cable = md.Manifold.cylinder(20, 1.5, 1.5, 48).rotate((90, 0, 0)).translate((hole_x, 10, 8))
    solid = md.Manifold.cube((60, 40, 15)) - md.Manifold.cube((56, 36, 15)).translate((2, 2, 2)) - cable
    return MeshModel.from_manifold(solid, feature="cover", roles_by_normal=True)


def _scan(part, n=1200, seed=1, facing=None):
    """n points spread evenly over the surface, in the frame of the part. With `facing` only over faces that a
    scanner in this direction sees."""
    verts, tris, _ = part.arrays()
    a, b, c = np.asarray(verts, float)[np.asarray(tris)].transpose(1, 0, 2)
    normal = np.cross(b - a, c - a)
    area = np.linalg.norm(normal, axis=1)
    if facing is not None:
        area = np.where(normal @ np.asarray(facing, float) > 1e-9, area, 0)
    rng = np.random.default_rng(seed)
    k = rng.choice(len(area), n, p=area / area.sum())
    u, v = rng.random((2, n, 1))
    u, v = np.where(u + v > 1, 1 - u, u), np.where(u + v > 1, 1 - v, v)
    return a[k] + u * (b - a)[k] + v * (c - a)[k]


def _align(points, part, **options):
    """The reply, and how far each point of the aligned scan is from where it was taken."""
    placed = PointCloudModel(points=points @ TURN.T + SHIFT)
    reply = envelope("scan.register", cloud=placed, model=part, **options)
    result = call("scan.register", cloud=placed, model=part, **options)
    return reply, np.linalg.norm(result.models["out"].points - points, axis=1)


def test_moved_cloud(ws):
    cloud = fixture_model("box_cloud", dx_mm=1, dy_mm=2, dz_mm=3, rz_deg=5)[0]
    h = cloud.version_hash()
    r = call("scan.register", cloud=cloud, model=BOX)
    d = r.data
    moved = r.models["out"]
    assert d["converged"] and d["rms_mm"] < 1e-8 and d["max_mm"] < 1e-7
    assert d["initial_choices"] == 4 and r.verdict is None
    assert call("scan.register", cloud=cloud, model=BOX, max_rms_mm=0.01).verdict == "warn"  # which of the four?
    assert np.asarray(moved.bbox()) == pytest.approx(np.array([[-10, -5, 0], [10, 5, 5]]), abs=1e-8)
    theta = math.radians(5)
    inv = np.array([[math.cos(theta), math.sin(theta), 0], [-math.sin(theta), math.cos(theta), 0], [0, 0, 1]])
    m = np.asarray(d["transform"])
    assert np.linalg.det(m[:3, :3]) == pytest.approx(1)
    assert m[:3, :3] == pytest.approx(inv, abs=1e-8)
    assert m[:3, 3] == pytest.approx(-inv @ [1, 2, 3], abs=1e-8)
    assert cloud.version_hash() == h
    with np.load(ws.root / r.files["residuals"], allow_pickle=False) as data:
        assert data["points_mm"] == pytest.approx(moved.points)
        assert np.all(data["distance_mm"] < 1e-7)


def test_identity():
    source = fixture_model("box_cloud", step_mm=2)[0]
    exact = call("scan.register", cloud=source, model=BOX, init="none")
    assert exact.data["converged"] and exact.data["initial_choices"] == 1
    assert np.asarray(exact.data["transform"]) == pytest.approx(np.eye(4), abs=1e-9)
    shifted = source.evolve(points=source.points + [0.4, 0.15, -0.3])
    small = call("scan.register", cloud=shifted, model=BOX, init="none", max_iterations=1, max_rms_mm=1)
    assert not small.data["converged"] and small.verdict == "warn"
    fit = call("scan.register", cloud=shifted, model=BOX, init="none", tol_mm=1e-6)
    assert fit.data["converged"] and fit.data["rms_mm"] < 1e-5


def test_a_verdict_needs_a_limit_on_the_distances():
    """The search always ends somewhere. Only the distances that remain say whether the scan fits."""
    part = _bracket()
    noise = np.random.default_rng(3).normal(0, 0.05, (1200, 3))
    points = _scan(part) + noise
    free, off = _align(points, part)
    assert free["data"]["converged"] and free["data"]["rms_mm"] == pytest.approx(0.05, abs=0.006)
    assert "verdict" not in free and "checks" not in free and "warn" not in free
    assert off.max() < 0.03  # the pose is right: the default settings found it
    assert free["data"]["history"]["rows"][-2][2] > 0  # the coarse accuracy of the pose does not round the steps away
    for limit, verdict in ((0.1, "pass"), (0.02, "fail")):
        judged, _ = _align(points, part, max_rms_mm=limit)
        assert judged["verdict"] == verdict
        assert judged["checks"]["rows"][0][:2] == ["scan.rms_mm", verdict]


@pytest.mark.parametrize(
    ("wrong", "share"),
    [
        ("inches", 1 / 25.4),
        ("centimetres", 0.1),
        ("metres", 0.001),
        ("3 percent too large", 1.03),
        ("mirrored", None),
        ("another part", None),
    ],
)
def test_a_scan_of_something_else_never_passes(wrong, share):
    """Points in the wrong unit shrink onto one face, a few hundredths of a millimetre from it. A limit on the
    distances alone would accept them."""
    part = _bracket()
    points = _scan(part)
    if wrong == "mirrored":
        points = points * [1, -1, 1]
    elif wrong == "another part":
        points = _scan(_bracket(60, 30, 40, 6))
    else:
        points = points * share
    reply, _ = _align(points, part, max_rms_mm=10)
    (note,) = [note for note in reply["warn"] if note["code"] == "W_SCAN_MISMATCH"]
    assert reply["verdict"] == "warn" and "(doubtful fit" in reply["summary"]
    if share is not None and share < 0.2:
        assert reply["data"]["size_ratio"] == pytest.approx(share, rel=0.05)
        assert wrong in note["msg"]


def test_noise_on_a_small_part_is_no_mismatch():
    """0.1 mm of noise on a bracket of 22 x 12 x 12 mm: the distances are a third of a percent of the part, and the
    farthest point is more than one percent off. That is the scanner, not another part."""
    part = _bracket(scale=0.5)
    points = _scan(part, 3000) + np.random.default_rng(4).normal(0, 0.1, (3000, 3))
    reply, off = _align(points, part, max_rms_mm=0.12)
    assert reply["verdict"] == "pass" and "warn" not in reply
    assert off.max() < 0.05


def test_a_plate_turned_the_wrong_way_is_not_taken_for_a_fit():
    """One hole near a corner tells the ends of the plate apart. Turned by 180 degrees nearly all points lie on the
    surface, and only those at the hole do not."""
    hole = md.Manifold.cylinder(20, 2, 2, 48).translate((52, 8, -5))
    plate = MeshModel.from_manifold(md.Manifold.cube((60, 40, 8)) - hole, feature="plate", roles_by_normal=True)
    turned = PointCloudModel(points=_scan(plate, 2000) * [-1, -1, 1] + [60, 40, 0])
    reply = envelope("scan.register", cloud=turned, model=plate, init="none", max_rms_mm=1)
    assert reply["data"]["p95_mm"] < 0.1 and reply["data"]["max_mm"] > 1.5
    assert reply["verdict"] == "warn" and "W_SCAN_MISMATCH" in [note["code"] for note in reply["warn"]]


def _fit(points, part, **options):
    """The reply for a scan that already lies where the search would leave it, judged against 0.1 mm."""
    options = {"init": "none", "max_rms_mm": 0.1, "tol_mm": 0.01, **options}
    reply = envelope("scan.register", cloud=PointCloudModel(points=points), model=part, **options)
    return reply, [note["msg"] for note in reply.get("warn", []) if note["code"] == "W_SCAN_MISMATCH"]


def _turned_as_advised(reason, points):
    """The points after the call of model.transform that the message gives, taken as it stands."""
    axis, angle, about = re.search(r"\(axis=(.*), angle_deg=(.*), about_mm=(.*)\)", reason).groups()
    turn = {"axis": json.loads(axis), "angle_deg": float(angle), "about_mm": json.loads(about)}
    return call("model.transform", model=PointCloudModel(points=points), **turn).models["out"].points


def _noise(points, sigma=0.02):
    return points + np.random.default_rng(6).normal(0, sigma, points.shape)


@pytest.mark.parametrize(
    ("turned", "axis"), [((-1, -1, 1), [0, 0, 1]), ((1, -1, -1), [1, 0, 0]), ((-1, 1, -1), [0, 1, 0])]
)
def test_a_thin_sheet_in_the_wrong_place_is_named_with_the_way_back(turned, axis):
    """No point is more than half the thickness from a sheet that it lies in, so the distances stay small in the wrong
    place, 40 to 72 mm from the right one. The points at the hole tell, and the turn in the message puts it right."""
    sheet, centre = _sheet(), np.array([30, 20, 1])
    points = (_noise(_scan(sheet, 3000)) - centre) * turned + centre
    reply, (reason,) = _fit(points, sheet)
    assert reply["data"]["rms_mm"] < 0.1 and reply["data"]["max_mm"] < 0.02 * 72
    assert reply["verdict"] == "warn" and "(doubtful fit" in reply["summary"]
    assert f"axis={axis}, angle_deg=180, about_mm=[30, 20, 1]" in reason and "mirror" not in reason
    assert reply["accuracy"]["abs_mm"] > 35  # the place is not known, whatever the distances say
    unjudged, reasons = _fit(points, sheet, max_rms_mm=None)
    assert "verdict" not in unjudged and reasons == [reason]
    assert _fit(points, sheet, trim_ratio=0.02)[1]  # leaving out the points at the hole does not hide it

    good, reasons = _fit(_turned_as_advised(reason, points), sheet)
    assert good["verdict"] == "pass" and not reasons and good["data"]["max_mm"] < 0.15


def test_the_mirror_image_of_a_thin_cover_is_named():
    part = _cover(14)
    for seed in range(2):
        reply, (reason,) = _fit(_noise(_scan(_cover(46), 6000, seed)), part)
        assert reply["data"]["rms_mm"] < 0.1 and reply["verdict"] == "warn"
        assert "mirror image" in reason and "model.transform" not in reason
    reply, reasons = _fit(_noise(_scan(part, 3000)), part)
    assert reply["verdict"] == "pass" and not reasons


def test_a_small_hole_in_a_large_sheet_tells_the_sides_apart():
    """The hole is a hundredth of the length. The points at it are off by less than half a percent of the size."""
    sheet = _sheet(300, 200, 2, (270, 170), 4)
    points = _noise(_scan(sheet, 50000))
    turned = points * [-1, -1, 1] + [300, 200, 0]
    reply, (reason,) = _fit(turned, sheet)
    assert reply["data"]["max_mm"] < 0.0055 * 360 and reply["data"]["rms_mm"] < 0.04
    assert reply["verdict"] == "warn" and "axis=[0, 0, 1]" in reason
    assert not _fit(points, sheet)[1]
    # one point in ten: too few at the hole to say which way the scan lies, but it is not passed over
    reply, (reason,) = _fit(turned[::10], sheet)
    assert reply["verdict"] == "warn" and "Compare the part there" in reason and "Turned by" not in reason


def test_a_closed_hole_is_not_taken_for_a_turned_sheet():
    """Scanning programs close small holes. Then the points over the hole of the model are off, and a turn would move
    them onto a face. In a sparse scan chance can hide that others come to lie over the hole. Turning the scan as
    advised would put a right one into the wrong place."""
    closed = MeshModel.from_manifold(md.Manifold.cube((60, 40, 2)), feature="sheet", roles_by_normal=True)
    said = [_fit(_noise(_scan(closed, 1000, seed)), _sheet())[1] for seed in range(12)]
    assert sum(map(bool, said)) >= 3  # the reply names the place of these points
    assert not [text for (text,) in filter(None, said) if "Turned by" in text or "mirror image of" in text]


def test_a_turned_part_is_found_in_any_orientation_of_the_model():
    """The turn follows the box of the part, not the axes of the file. A square sheet can also be off by a quarter."""
    sheet = _sheet(50, 50, 2, (42, 40))
    points = _noise(_scan(sheet, 5000))
    quarter = np.column_stack([50 - points[:, 1], points[:, 0], points[:, 2]])
    reply, (reason,) = _fit(quarter, sheet)
    assert reply["verdict"] == "warn" and "angle_deg=90" in reason
    placed = sheet.transform(np.vstack([np.column_stack([TURN, SHIFT]), [0, 0, 0, 1]]))
    half = points * [-1, -1, 1] + [50, 50, 0]
    reply, (reason,) = _fit(half @ TURN.T + SHIFT, placed)
    assert reply["verdict"] == "warn" and "angle_deg=180" in reason
    assert not _fit(points @ TURN.T + SHIFT, placed)[1]


def test_a_flange_that_is_off_by_one_hole_is_named():
    """A round part has no direction to start from, and with six bolt holes it fits in six places. Only the small hole
    for the pin tells them apart."""
    disc = md.Manifold.cylinder(4, 50, 50, 96)
    for k in range(6):
        disc -= md.Manifold.cylinder(20, 3.3, 3.3, 32).translate((40, 0, -5)).rotate((0, 0, 60 * k))
    disc -= md.Manifold.cylinder(20, 2, 2, 32).translate((30, 5, -5))
    flange = MeshModel.from_manifold(disc, feature="flange", roles_by_normal=True)
    points = _noise(_scan(flange, 6000))
    c, s = math.cos(math.radians(60)), math.sin(math.radians(60))
    turned = points @ np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]]).T
    reply, (reason,) = _fit(turned, flange)
    assert reply["verdict"] == "warn" and reply["data"]["rms_mm"] < 0.1 and "Turned by 60 deg" in reason
    assert _turned_as_advised(reason, turned) == pytest.approx(points, abs=0.01)
    assert not _fit(points, flange)[1]


def test_another_version_of_a_thin_part_is_named_with_the_place():
    """The hole of the scanned sheet is 9 mm further. No turn and no reflection explains that."""
    reply, (reason,) = _fit(_noise(_scan(_sheet(hole=(43, 33)), 3000)), _sheet())
    assert reply["verdict"] == "warn" and reply["data"]["rms_mm"] < 0.1
    assert "turned by" not in reason.lower() and "mirror image of the scan" not in reason
    place = np.array([float(x) for x in reason.split("(")[1].split(")")[0].split(",")])
    assert min(np.linalg.norm(place[:2] - hole) for hole in ([43, 33], [52, 33])) < 2


@pytest.mark.parametrize("flaw", ["shrunk", "lump", "layer lines"])
def test_a_real_part_in_its_place_is_not_taken_for_a_turned_one(flaw):
    """Real parts are not perfect. None of this fits better the other way round."""
    sheet = _sheet()
    points = _scan(sheet, 3000)
    if flaw == "shrunk":
        points = [30, 20, 1] + (points - [30, 20, 1]) * 0.995
    elif flaw == "lump":  # 0.3 mm high and 4 mm wide, at the place of the hole on the other side
        points[:, 2] += 0.3 * ((points[:, 2] > 1.99) & (np.linalg.norm(points[:, :2] - [8, 7], axis=1) < 2))
    else:
        points[:, 0] += np.where(np.abs(points[:, 0] - 30) > 29.99, 0.15 * np.sign(np.sin(points[:, 2] * 15)), 0)
    reply, reasons = _fit(_noise(points), sheet)
    assert reply["verdict"] == "pass" and not reasons


def test_stray_points_are_named_and_can_be_left_out():
    """Ten points float 3 mm above a sheet that lies right. They stay off in every other place, too."""
    sheet = _sheet()
    points = _noise(_scan(sheet, 3000))
    points[::300, 2] += 3
    reply, (reason,) = _fit(points, sheet, max_rms_mm=0.3)
    assert reply["verdict"] == "warn" and reason.startswith("10 of 3000 points") and "trim_ratio" in reason
    reply, reasons = _fit(points, sheet, max_rms_mm=0.3, trim_ratio=0.005)
    assert reply["verdict"] == "pass" and not reasons
    # in the wrong place the points at the hole still speak
    turned = points * [-1, -1, 1] + [60, 40, 0]
    for trim in (0, 0.02):
        reply, reasons = _fit(turned, sheet, max_rms_mm=0.3, trim_ratio=trim)
        assert reply["verdict"] == "warn" and reasons


def test_the_search_does_not_stop_at_a_pause():
    """This search moves by 1.8 mm, then by 0.0014 mm, and then turns the points by another 0.4 mm into place."""
    small = "fixture:box_cloud:x_mm=0.7874,y_mm=0.3937,z_mm=0.19685,step_mm=0.05"
    data = call("scan.register", cloud=small, model=BOX, tol_mm=0.002).data
    steps = [row[2] for row in data["history"]["rows"]]
    pause = next(i for i, step in enumerate(steps) if step <= 0.002)
    assert data["converged"] and max(steps[pause + 1 :]) > 0.1 and data["rms_mm"] < 0.1


@pytest.mark.parametrize("tol", [0.01, 0.001])
def test_the_accuracy_covers_what_is_left_to_go(tol):
    """The last step of the search is much smaller than the way that remains. For a perfect scan the stated accuracy
    must cover the true distance of every point from its place."""
    part = _bracket()
    reply, off = _align(_scan(part), part, tol_mm=tol)
    assert reply["data"]["converged"] and off.max() > tol
    assert off.max() <= reply["accuracy"]["abs_mm"] <= 5 * off.max()


@pytest.mark.parametrize("noise", [0, 0.03])
def test_the_accuracy_covers_a_scan_from_one_side(noise):
    """Seen from the front, the part can slide sideways while all faces stay on the model. Only the few points
    beside the edges show it, and the rms distance hides them."""
    part = _bracket()
    c, s = math.cos(math.radians(2)), math.sin(math.radians(2))
    points = _scan(part, facing=(0, -1, 1))
    points = points + np.random.default_rng(5).normal(0, noise, points.shape)
    moved = PointCloudModel(points=points @ np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]]).T + [0.5, -0.4, 0.3])
    result = call("scan.register", cloud=moved, model=part, init="none")
    off = np.linalg.norm(result.models["out"].points - points, axis=1).max()
    assert result.data["converged"] and off > 3 * result.data["rms_mm"]
    assert off <= result.accuracy["abs_mm"] <= 6 * off


def test_trim_reports_all_distances():
    pts = fixture_model("box_cloud", step_mm=1.0)[0].points
    cloud = PointCloudModel(points=np.vstack([pts, [100, 100, 100]]))
    d = call("scan.register", cloud=cloud, model=BOX, init="none", trim_ratio=0.1).data
    assert d["rms_mm"] > 1 and d["max_mm"] > 100 and d["inlier_rms_mm"] < 1e-6
    assert d["points"] == len(cloud) > d["fit_points"]


@pytest.mark.parametrize(
    "opts",
    [
        {"trim_ratio": 0.5},
        {"max_iterations": 0},
        {"max_rms_mm": 0},
        {"cloud": PointCloudModel(points=np.array([[0, 0, 0], [1, 1, 1], [2, 2, 2]]))},
    ],
)
def test_bad_scan(opts):
    with pytest.raises(CadError) as err:
        call("scan.register", model=BOX, **{"cloud": "fixture:box_cloud", **opts})
    assert err.value.code in {"E_PARAM_RANGE", "E_MODEL_INVALID"}
