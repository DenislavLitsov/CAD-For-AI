"""Check the nominal envelopes, socket cuts and threaded shanks without a CAD viewer."""

import math
import sys

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, table


@pytest.mark.parametrize(
    "grip,depth,overlap,verdict",
    [
        (20, 14, 12, "pass"),
        (20, 12, 12, "fail"),
        (20, 10, 10, "fail"),
        (6, 30, 24, "fail"),
        (28, None, 4, "fail"),
        (34, None, 0, "fail"),
        (8, None, 24, "pass"),
    ],
)
def test_stack_uses_actual_thread_interval(grip, depth, overlap, verdict):
    result = call(
        "std.screw",
        size="M6",
        length_mm=32,
        grip_mm=grip,
        tap_depth_mm=depth,
        min_engagement_mm=8,
        kernel="mesh",
        hand="left",
    )
    assert result.verdict == verdict
    assert result.data["engagement_mm"] == overlap
    assert result.data["engaged_turns"] == overlap
    assert result.data["shoulder_clearance_mm"] == grip - 8
    assert result.data.get("bottom_clearance_mm") == (None if depth is None else depth - (32 - grip))
    assert result.models["out"].meta["threads"]["thread_1"]["hand"] == "left"
    assert result.data["lead_mm"] == -1


def test_countersunk_grip_reference_and_incomplete_stack():
    result = call("std.screw", size="M6", standard="ISO10642", length_mm=20, grip_mm=10, kernel="mesh")
    assert result.data["engagement_mm"] == pytest.approx(20 - 3.72 - 10)
    with pytest.raises(CadError) as err:
        call("std.screw", tap_depth_mm=10)
    assert err.value.param == "grip_mm"


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
def test_left_hand_screw_shank(kernel):
    result = call("std.screw", kernel=kernel, thread="modelled", length_mm=2, hand="left")
    model = result.models["out"]
    pts = [(0, 2.8, 0.25), (0, -2.8, 0.25)]
    if kernel == "mesh":
        inside = (model.winding(np.array(pts)) != 0).tolist()
    else:
        import build123d as bd

        inside = [bd.Solid(model.shape).is_inside(p) for p in pts]
    assert inside == [False, True]


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
def test_cap(kernel: str) -> None:
    result = call("std.screw", size="m4", length_mm="12 mm", kernel=kernel, feature="cap")
    m = result.models["out"]
    assert m.kind == kernel
    assert result.data["head_d_mm"] == 7 and result.data["head_h_mm"] == 4
    assert result.data["drive_s_mm"] == 3
    assert result.data["stress_area_mm2"] == pytest.approx(8.78, abs=0.01)
    assert np.asarray(m.bbox()) == pytest.approx(np.array([[-3.5, -3.5, 0], [3.5, 3.5, 16]]), abs=1e-5)
    assert m.meta["threads"]["thread_1"]["length_mm"] == 12
    assert m.tags["thread_1"] == "cap.thread"
    assert {"head", "shank", "thread"} <= {str(k).split(".")[1].split("~")[0] for k in m.names.names()}
    # A hexagonal 3 mm socket cut 2 mm deep into the cap.
    volume = math.pi * (2**2 * 12 + 3.5**2 * 4) - math.sqrt(3) / 2 * 3**2 * 2
    assert result.data["mass_g"] == pytest.approx(0.00785 * volume, rel=0.002 if kernel == "mesh" else 1e-7)


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
@pytest.mark.parametrize("size,length,thread", [("M4", 40, 20), ("M6", 32, 24), ("M6", 60, 24)])
def test_cosmetic_thread_face_ends_at_the_partial_thread_boundary(kernel, size, length, thread):
    result = call("std.screw", size=size, length_mm=length, kernel=kernel, feature="cap")
    model = result.models["out"]
    ids = model.names.ids(model.tags["thread_1"])
    assert ids
    assert model.meta["threads"]["thread_1"]["length_mm"] == result.data["thread_length_mm"] == thread
    assert result.data["plain_length_mm"] == length - thread
    assert result.data["overall_length_mm"] == length + result.data["head_h_mm"]
    if kernel == "mesh":
        vertices, triangles, labels = model.arrays()
        z = vertices[np.unique(triangles[np.isin(labels, ids)]), 2]
        extent = float(z.min()), float(z.max())
    else:
        from build123d import Face

        boxes = [Face(model.faces()[i]).bounding_box() for i in ids]
        extent = min(b.min.Z for b in boxes), max(b.max.Z for b in boxes)
    assert extent == pytest.approx([0, thread], abs=1e-5)


@pytest.mark.parametrize(
    "standard,h,top,drive", [("ISO4017", 4, 24, 10), ("ISO7380", 3.3, 23.3, 4), ("ISO10642", 3.72, 20, 4)]
)
@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
def test_styles(standard, h, top, drive, kernel) -> None:
    result = call("std.screw", kernel=kernel, standard=standard)
    assert result.data["drive_s_mm"] == drive and result.data["head_h_mm"] == h
    assert result.models["out"].bbox()[1][2] == pytest.approx(top, abs=1e-5)
    assert result.data["overall_length_mm"] == pytest.approx(top)
    assert result.data["stress_area_mm2"] == pytest.approx(20.12, abs=0.01)


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
def test_real_helix(kernel: str) -> None:
    real = call("std.screw", thread="modelled", length_mm=3, kernel=kernel)
    plain = call("std.screw", length_mm=3, kernel=kernel)
    assert real.data["mass_g"] < plain.data["mass_g"]
    points = [[0, 2.8, 0.25], [0, -2.8, 0.25], [0, 2.8, 0.75], [0, -2.8, 0.75], [0, 0, 8]]
    model = real.models["out"]
    if kernel == "brep":
        import build123d as bd

        solid = bd.Solid(model.shape)
        inside = [solid.is_inside(p) for p in points]
    else:
        inside = (model.winding(np.array(points)) != 0).tolist()
    assert inside == [True, False, False, True, False]


def test_custom_table() -> None:
    with table("x_acme_screws", {"M6": {"head_d_mm": 14, "head_h_mm": 5, "drive_s_mm": 5}}):
        result = call("std.screw", standard="x_acme_screws", kernel="mesh")
        assert result.data["head_d_mm"] == 14
        assert result.models["out"].bbox()[1][2] == 25
        with pytest.raises(CadError) as err:
            call("std.screw", standard="other", kernel="mesh")
        assert "x_acme_screws" in err.value.allowed and "ISO4762" in err.value.allowed


@pytest.mark.parametrize("params", [{"standard": "iso4032"}, {"size": "M18"}, {"standard": "ISO10642", "length_mm": 1}])
def test_bad_parameters(params) -> None:
    with pytest.raises(CadError) as err:
        call("std.screw", kernel="mesh", **params)
    assert err.value.code == "E_PARAM_RANGE"


@pytest.mark.parametrize("op", ["std.screw", "std.nut", "std.washer", "std.bearing"])
def test_mesh_without_brep(monkeypatch, op) -> None:
    monkeypatch.setitem(sys.modules, "OCP", None)
    monkeypatch.setitem(sys.modules, "build123d", None)
    with pytest.raises(CadError) as err:
        call(op)
    assert err.value.code == "E_DEP_MISSING" and err.value.retry == {"kernel": "mesh"}
    assert call(op, kernel="mesh").models["out"].kind == "mesh"


def test_invalid_table() -> None:
    with table("iso4762", {"M6": {"head_d_mm": 2, "head_h_mm": 5, "drive_s_mm": 5}}), pytest.raises(CadError) as err:
        call("std.screw", kernel="mesh")
    assert err.value.code == "E_SCHEMA_INVALID"
