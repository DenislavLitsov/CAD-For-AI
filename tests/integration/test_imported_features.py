"""Edit externally constructed STEP solids without relying on sidecars or generated names."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call

pytestmark = [pytest.mark.integration, pytest.mark.brep]


def _external(ws, shape, name):
    import build123d as bd

    filename = name + ".step"
    bd.export_step(shape, ws.root / filename)
    # STEP may describe a transformed single solid as an assembly occurrence.
    # Request a B-rep to apply its placement before editing the measured face.
    return call("io.read", path=filename, as_kind="brep", save_as=name).models["out"]


def _plate(ws, kind):
    import build123d as bd

    block = bd.Box(40, 20, 12)
    for x in (-10, 10):
        bore = bd.Pos(x, 0, 2.5) * bd.Cylinder(2.5, 9)
        if kind == "tap":
            bore += bd.Pos(x, 0, -2.75) * bd.Cone(0, 2.5, 1.5)
        elif kind == "csk":
            bore += bd.Pos(x, 0, 5) * bd.Cone(2.5, 4.5, 2)
        elif kind == "cbore":
            bore += bd.Pos(x, 0, 5.25) * bd.Cylinder(4.5, 2.5)
        block -= bore
    return _external(ws, block, "blank")


@pytest.mark.parametrize(
    "kind,count,volume",
    [
        ("plain", 2, 8 * 2.5**2),
        ("tap", 2, (8 + 1.5 / 3) * 2.5**2),
        ("cbore", 4, 6 * 2.5**2 + 2 * 4.5**2),
        ("csk", 3, 6 * 2.5**2 + 2 * (2.5**2 + 2.5 * 4.5 + 4.5**2) / 3),
    ],
)
def test_imported_hole_is_completed_without_filling_neighbour(ws, kind, count, volume):
    source = _plate(ws, kind)
    original = source.version_hash()
    holes = call("measure.features", model=source, kinds=["holes"]).data["holes"]["rows"]
    assert len(holes) == 2
    first, second = [row[0] for row in holes]
    assert first.startswith("import.f") and second.startswith("import.f")
    with pytest.raises(CadError) as fault:
        call("part.defeature", model=source, faces=first, save_as="not_created")
    assert fault.value.code == "E_PARAM_CONFLICT" and "not_created" not in ws.names()
    related = {row["ref"] for row in fault.value.candidates}
    assert len(related) == count - 1 and second not in related
    # Starting on a tip, shoulder, counterbore or floor must find the same
    # boundary. No geometric proximity search should include the other bore.
    for ref in related:
        with pytest.raises(CadError, match="E_PARAM_CONFLICT") as alternate:
            call("part.defeature", model=source, faces=ref)
        assert {row["ref"] for row in alternate.value.candidates} | {ref} == related | {first}
    filled = call("part.defeature", model=source, faces=first, hole_policy="complete", audit_material=True)
    assert filled.data["added_mm3"] == pytest.approx(math.pi * volume, abs=1e-5)
    assert filled.data["removed_mm3"] == pytest.approx(0, abs=1e-5)
    assert set(filled.data["inferred_refs"]) == set(filled.data["removed_refs"]) == related | {first}
    assert set(filled.data["added_refs"]) == related
    assert filled.data["faces_removed"] == count
    assert filled.data["volume_change_mm3"] == pytest.approx(math.pi * volume, abs=1e-6)
    assert source.version_hash() == original and ws.load("blank@v1").version_hash() == original
    call("io.write", model=filled.models["out"], path="repaired.step", sidecar=False)
    reopened = call("io.read", path="repaired.step").models["out"]
    measured = call("measure.summary", model=reopened).data
    assert measured["volume_mm3"] == pytest.approx(40 * 20 * 12 - math.pi * volume, abs=1e-5)
    assert measured["watertight"] and measured["bodies"] == 1
    remaining = call("measure.features", model=reopened, kinds=["holes"]).data["holes"]["rows"]
    assert len(remaining) == 1 and remaining[0][1:3] == pytest.approx([5, 8])
    name = remaining[0][0]
    assert reopened.face_props(reopened.names.ids(name)[0]).centroid_mm[0] == pytest.approx(10)


def test_rotated_imported_tap_retains_the_entry_and_thread_volume(ws):
    import build123d as bd

    block = bd.Box(24, 18, 12)
    bore = bd.Pos(0, 0, 2.5) * bd.Cylinder(2.5, 9) + bd.Pos(0, 0, -2.75) * bd.Cone(0, 2.5, 1.5)
    assembly_frame = bd.Pos(37, 13, -8) * bd.Rot(0, 90, 0)
    source = _external(ws, assembly_frame * (block - bore), "rotated")
    (row,) = call("measure.features", model=source, kinds=["holes"]).data["holes"]["rows"]
    assert row[1:3] == pytest.approx([5, 8])
    before = call("measure.summary", model=source).data["volume_mm3"]
    threaded = call("part.thread", model=source, face=row[0], spec="M6", modelled=True)
    data = threaded.data
    assert data["start_mm"] == pytest.approx([43, 13, -8])
    assert data["direction"] == pytest.approx([-1, 0, 0], abs=1e-8)
    assert data["end_mm"] == pytest.approx([43 - data["length_mm"], 13, -8])
    assert data["length_mm"] + data["end_relief_mm"] == pytest.approx(8)
    assert data["volume_removed_mm3"] > 0
    call("io.write", model=threaded.models["out"], path="thread.step", sidecar=False)
    imported = call("io.read", path="thread.step", as_kind="brep").models["out"]
    summary = call("measure.summary", model=imported).data
    assert summary["watertight"] and summary["bodies"] == 1
    assert summary["volume_mm3"] == pytest.approx(before - data["volume_removed_mm3"], rel=1e-5)


def test_intersecting_bores_cannot_be_automatically_grouped(ws):
    import build123d as bd

    block = bd.Box(24, 20, 12)
    shape = block - bd.Cylinder(2.5, 20) - bd.Rot(0, 90, 0) * bd.Cylinder(1, 30)
    imported = _external(ws, shape, "crossing")
    before = imported.version_hash()
    faces = [imported.face_props(i) for i in range(len(imported.faces()))]
    bore = next(p for p in faces if p.type == "cyl" and p.radius_mm == pytest.approx(2.5))
    with pytest.raises(CadError, match="E_PARAM_CONFLICT"):
        call("part.defeature", model=imported, faces=bore.name, hole_policy="complete")
    with pytest.raises(CadError, match="E_PARAM_TYPE"):
        call("part.thread", model=imported, face=bore.name, spec="M6", modelled=True)
    assert imported.version_hash() == before and ws.load("crossing@v1").version_hash() == before


@pytest.mark.parametrize("offset", [0.0, 0.003, 0.006])
def test_imported_fit_lower_bound_matches_nearest_brep_points(ws, offset):
    import build123d as bd
    import numpy as np

    bush = _external(ws, bd.Cylinder(10, 12) - bd.Cylinder(5.004, 14), "bush")
    shaft = _external(ws, bd.Pos(offset, 0, 0) * bd.Cylinder(4.995, 10), "pin")

    def cylinder(model, role):
        faces = [model.face_props(i) for i in range(len(model.faces()))]
        (found,) = [f for f in faces if f.type == "cyl" and f.convex is (role == "pin")]
        return f"{role}@v1::{found.name}"

    a, b = cylinder(bush, "bush"), cylinder(shaft, "pin")
    case = call("fit.check", hole=a, shaft=b, nominal_mm=10, axis_offset_mm=offset, min_radial_gap_mm="4 um")
    actual = call("measure.distance", a=a, b=b)
    points = actual.data["point_a_mm"], actual.data["point_b_mm"]
    assert np.linalg.norm(np.subtract(*points)) == pytest.approx(0.009 - offset, abs=1e-7)
    assert case.data["radial_gap_range_mm"][0] == pytest.approx(actual.data["distance_mm"], abs=1e-7)
    assert case.data["hole_ok"] and case.data["shaft_ok"]
    assert case.verdict == ("fail" if offset > 0.005 else "pass")
