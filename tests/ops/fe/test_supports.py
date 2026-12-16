"""Verify per-support transfer without relying on the FE shape functions."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.fe.loads import _nearest_nodes
from cad_for_ai.testing import call, envelope

BEAM = "fixture:box:x_mm=40,y_mm=8,z_mm=4"
SIMPLE = [
    {"at": "box.side[-x]", "dofs": "z"},
    {"at": "box.side[+x]", "dofs": "z"},
    {"at": "point(-20,-4,0)", "dofs": "xy"},
    {"at": "point(20,-4,0)", "dofs": "y"},
]


def _records(table):
    return [dict(zip(table["cols"], row, strict=True)) for row in table["rows"]]


def _check_audit(result):
    data = result.data
    for table, prefix in (("fixture_reactions", "reaction"), ("load_resultants", "applied")):
        rows = _records(data[table])
        for column in ("force_n", "moment_nmm"):
            assert np.sum([row[column] for row in rows], axis=0) == pytest.approx(data[f"{prefix}_{column}"], abs=1e-8)
    fixtures = _records(data["fixture_reactions"])
    assert sum(row["counted_dofs"] for row in fixtures) == int(result.raw["fixed"].sum())
    assert data["reaction_balance_ratio"] < 1e-6 and data["moment_balance_ratio"] < 1e-6


@pytest.mark.parametrize("voxel", [1, 2])
@pytest.mark.parametrize("x", [-10, 0, 10])
def test_two_supports_match_force_and_lever_balance(voxel, x):
    # A 40 N distributed load, plus 8 N at offset x from midspan. With
    # vertical rollers at ±20, the right reaction is 20 + 8*(x+20)/40.
    result = call(
        "fe.voxel_static",
        model=BEAM,
        voxel_mm=voxel,
        fixtures=SIMPLE,
        loads=[{"at": "box.top", "pressure_mpa": 0.125}, {"at": f"point({x},0,4)", "force_n": [0, 0, -8]}],
        max_snap_mm=0,
    )
    _check_audit(result)
    data = result.data
    assert data["balance_origin_mm"] == pytest.approx([0, 0, 2])
    assert data["max_point_snap_mm"] == 0 and data["shared_fixture_dofs"] == 0
    left, right, pin, roller = _records(data["fixture_reactions"])
    assert [row["index"] for row in (left, right, pin, roller)] == list(range(4))
    assert left["ref"] == "box.side[-x]" and right["ref"] == "box.side[+x]"
    assert [left["dofs"], right["dofs"], pin["dofs"], roller["dofs"]] == ["z", "z", "xy", "y"]
    r = 20 + 8 * (x + 20) / 40
    assert right["force_n"] == pytest.approx([0, 0, r], abs=1e-5)
    assert left["force_n"] == pytest.approx([0, 0, 48 - r], abs=1e-5)
    assert right["moment_nmm"][1] == pytest.approx(-20 * r, abs=1e-3)
    assert left["moment_nmm"][1] == pytest.approx(20 * (48 - r), abs=1e-3)
    pressure, point = _records(data["load_resultants"])
    assert pressure["force_n"] == pytest.approx([0, 0, -40])
    assert pressure["moment_nmm"] == pytest.approx([0, 0, 0], abs=1e-8)
    assert pressure["held_ratio"] == pytest.approx(voxel / 40)
    assert pressure["snap_mm"] is None and pressure["node_mm"] is None
    assert point["force_n"] == [0, 0, -8]
    assert point["moment_nmm"] == pytest.approx([0, 8 * x, 0])
    assert point["node_mm"] == [x, 0, 4]
    assert point["held_ratio"] == 0


@pytest.mark.parametrize(
    "fixtures",
    [
        ["box.bottom", "box.side[-x]"],
        ["box.side[-x]", "box.bottom"],
        ["box.bottom", "box.side[-x]", {"at": "box.bottom", "dofs": "y"}],
    ],
)
def test_overlapping_constraints_report_ambiguous_reactions_only_once(fixtures):
    result = call(
        "fe.voxel_static",
        model=BEAM,
        voxel_mm=2,
        fixtures=fixtures,
        loads=[{"at": "box.top", "force_n": [0, 5, -30]}],
    )
    _check_audit(result)
    rows = _records(result.data["fixture_reactions"])
    shared = rows[-1]
    # The five nodes on the common edge share three directions. A repeated
    # bottom-y constraint contributes only the additional 20 x 5 directions.
    expected = 15 if len(fixtures) == 2 else 115
    assert result.data["shared_fixture_dofs"] == shared["counted_dofs"] == expected
    assert shared["index"] is None and shared["ref"] is None
    assert rows[0]["shared_dofs"] >= 15
    assert np.linalg.norm(shared["force_n"]) > 0
    if len(fixtures) == 3:
        assert rows[2]["counted_dofs"] == 0 and rows[2]["shared_dofs"] == 105
        assert rows[2]["force_n"] == [0.0, 0.0, 0.0]


def test_coincident_supports_do_not_invent_a_load_split():
    result = call(
        "fe.voxel_static",
        model=BEAM,
        voxel_mm=2,
        fixtures=["box.bottom"] * 3,
        loads=[{"at": "box.top", "force_n": [0, 0, -12]}],
    )
    _check_audit(result)
    rows = _records(result.data["fixture_reactions"])
    assert all(r["counted_dofs"] == 0 for r in rows[:3])
    assert rows[-1]["force_n"] == pytest.approx([0, 0, 12], abs=1e-8)
    assert result.data["shared_fixture_dofs"] == 21 * 5 * 3


@pytest.mark.parametrize("kind", ["loads", "fixtures"])
def test_distant_coordinate_rejected_instead_of_snap_to_an_unrelated_corner(kind):
    params = {"loads": [{"at": "box.top", "force_n": [0, 0, -1]}], "fixtures": ["box.bottom"]}
    if kind == "loads":
        params["loads"][0]["at"] = "point(100,300,500)"
    else:
        params["fixtures"].append("point(100,300,500)")
    with pytest.raises(CadError) as problem:
        call("fe.voxel_static", model=BEAM, voxel_mm=2, **params)
    assert problem.value.code == "E_REF_NOT_FOUND" and problem.value.param == kind
    assert "snap limit 3 mm" in problem.value.msg


def test_point_snap_limit_units_coordinates_and_deliberate_override():
    params = {
        "model": BEAM,
        "voxel_mm": 2,
        "fixtures": ["box.bottom"],
        "loads": [{"at": "point(10.4,0,4)", "force_n": [0, 0, -5]}],
    }
    with pytest.raises(CadError, match="E_REF_NOT_FOUND"):
        call("fe.voxel_static", max_snap_mm="0.39mm", **params)
    result = call("fe.voxel_static", max_snap_mm="0.04cm", **params)
    (item,) = _records(result.data["load_resultants"])
    assert result.data["max_point_snap_mm"] == pytest.approx(0.4)
    assert item["node_mm"] == [10, 0, 4] and item["snap_mm"] == pytest.approx(0.4)
    assert item["moment_nmm"] == pytest.approx([0, 50, 0])
    params["loads"] = [{"at": "point(0,0,8)", "force_n": [0, 0, -1]}]
    response = envelope("fe.voxel_static", max_snap_mm="4mm", **params)
    assert response["ok"] and any("moved 4 mm" in warning["msg"] for warning in response["warn"])


def test_vertex_search_matches_direct_minima_with_ties():
    rng = np.random.default_rng(42)
    xyz = np.vstack((np.eye(3), np.eye(3), rng.uniform(2, 20, (800, 3))))
    pts = np.vstack((np.zeros((1, 3)), np.eye(3), rng.uniform(2, 20, (50, 3))))
    nodes, maximum = _nearest_nodes(xyz, pts)
    direct = np.linalg.norm(xyz[None, :, :] - pts[:, None, :], axis=2)
    assert nodes.tolist() == direct.argmin(axis=1).tolist()
    assert maximum == pytest.approx(float(direct.min(axis=1).max()))
