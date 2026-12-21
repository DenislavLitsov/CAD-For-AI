"""FE preview integrity and sampling, without trusting user-supplied artifact links."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from cad_for_ai.lib.fe.field_samples import MAX_SAMPLES, fingerprint, sample_indices, samples
from cad_for_ai.viewer.field import read_field
from cad_for_ai.viewer.jobs import ViewerError

RID = "r:01234567"
MODEL = "support@v3"
HASH = "1" * 64


def test_reduced_samples_are_deterministic_and_include_real_extrema():
    n = MAX_SAMPLES * 21
    stress = np.full(n, 1.0)
    displacement = np.full(n, 0.1)
    stress[[101, 102]] = [0.35, 5.75]
    displacement[[103, 104]] = [0, 0.2]
    indices = sample_indices(stress, displacement)
    assert MAX_SAMPLES - 4 <= len(indices) <= MAX_SAMPLES
    assert {101, 102, 103, 104} <= set(indices)
    assert np.all(np.diff(indices) > 0) and np.diff(indices).max() <= 44
    assert len(np.unique(indices % 21)) == 21
    assert np.array_equal(indices, sample_indices(stress, displacement))
    assert np.array_equal(sample_indices(stress[:MAX_SAMPLES], displacement[:MAX_SAMPLES]), np.arange(MAX_SAMPLES))
    xyz = np.column_stack([np.arange(n), np.zeros(n), np.ones(n)])
    data = samples(
        xyz, stress, displacement, result=RID, source_hash=HASH, kind="mesh", part=None, mode="model", voxel_mm=1
    )
    assert data["nodes"] == n and len(data["rows"]) == len(indices)
    assert len(json.dumps(data)) < 2 * 1024**2
    assert data.pop("sha256") == fingerprint(data)
    for i, x, y, z, vm, u in data["rows"]:
        assert (x, y, z, vm, u) == (i, 0, 1, stress[i], displacement[i])


@pytest.fixture
def saved(ws):
    path = ws.out_path(RID, "fe_nodes", "json")
    points = samples(
        np.arange(12, dtype=float).reshape((4, 3)),
        np.arange(4, dtype=float),
        np.arange(4, dtype=float) * 2,
        result=RID,
        source_hash=HASH,
        kind="mesh",
        part=None,
        mode="model",
        voxel_mm=1,
    )
    record = {
        "ok": True,
        "id": RID,
        "op": "fe.voxel_static@1.4.0",
        "verdict": "incomplete",
        "inputs": {"model": MODEL, "mode": "model", "extra": "private user term"},
        "data": {"dofs": 12, "converged": True, "voxel_mm": 1, "max_disp_mm": 6.0, "max_von_mises_mpa": 3.0},
        "accuracy": {"rel": 0.1, "stress_rel": 0.5, "unrelated": "private user term"},
        "warn": [{"code": "W_LOW_RESOLUTION", "msg": "private user term"}],
        "files": {"field_samples": path.relative_to(ws.root).as_posix()},
    }
    ws.store_result(RID, record)
    path.write_text(json.dumps(points), encoding="ascii")
    return path, points, record


def read(ws):
    return read_field(ws, RID, MODEL, HASH, "mesh")


@pytest.mark.parametrize(
    "defect", ["none", "hash", "extra channel", "point id", "wrong peak", "wrong basis", "too many", "damaged"]
)
def test_tetrahedral_field_samples_are_revision_scoped(ws, saved, defect):
    from cad_for_ai.lib.fe.field_samples import continuum_samples

    path, _, record = saved
    stress = np.arange(8, dtype=float)
    coords = np.arange(24, dtype=float).reshape((8, 3))
    data = continuum_samples(
        [("von_mises_mpa", coords, stress), ("displacement_mm", coords, stress / 2)],
        result=RID,
        kind="mesh",
        source_hash=HASH,
        op="fe.tet_static",
    )
    record.update(
        op="fe.tet_static@1.0.0",
        data={"elements": 2, "size_mm": 1, "nodes": 8, "max_von_mises_mpa": 7, "max_disp_mm": 3.5},
    )
    ws.store_result(RID, record)
    first = data["fields"][0]
    if defect == "hash":
        data["hash"] = "9" * 64
    if defect == "extra channel":
        data["fields"].append(first)
    if defect == "point id":
        first["rows"][-1][0] = 42
    if defect == "wrong peak":
        first["rows"][-1][4] = 13
    if defect == "wrong basis":
        first["metric"] = "mode"
    if defect == "too many":
        first["rows"].append([8, 1, 2, 3, 4])
    data.pop("sha256")
    data["sha256"] = fingerprint(data) if defect != "damaged" else "0" * 64
    path.write_text(json.dumps(data), encoding="ascii")
    if defect == "none":
        shown = read(ws)
        assert shown["fields"][0]["rows"][-1][4] == 7
        assert "private user term" not in str(shown)
    else:
        with pytest.raises(ViewerError):
            read(ws)


def rewrite(path: Path, points):
    points.pop("sha256", None)
    path.write_text(json.dumps({**points, "sha256": fingerprint(points)}), encoding="ascii")


def test_grid_evidence_whitelists_metrics_and_checks_the_saved_limit(ws, saved):
    _, _, record = saved
    assert read(ws)["grid"] is None
    record["data"].update(
        comparison_voxel_mm=2,
        max_grid_change_ratio=0.1,
        grid_tolerance_ratio=0.05,
        grid_sensitive_metric="max_disp_mm",
        grid_within_tolerance=False,
        private="private input",
    )
    ws.store_result(RID, record)
    assert read(ws)["grid"] == {"coarse_mm": 2, "max_change_ratio": 0.1, "limit_ratio": 0.05, "metric": "max_disp_mm"}
    for key, value in (
        ("comparison_voxel_mm", 1),
        ("max_grid_change_ratio", -0.1),
        ("grid_sensitive_metric", "private input"),
        ("grid_within_tolerance", True),
        ("grid_tolerance_ratio", True),
    ):
        invalid = {**record, "data": {**record["data"], key: value}}
        ws.store_result(RID, invalid)
        with pytest.raises(ViewerError):
            read(ws)


def test_failure_and_low_resolution_evidence_stay_visible_without_private_metadata(ws, saved):
    path, _, record = saved
    field = read(ws)
    assert field["verdict"] == "incomplete" and field["warnings"] == ["W_LOW_RESOLUTION"]
    assert field["accuracy"] == {"rel": 0.1, "stress_rel": 0.5}
    assert "private" not in json.dumps(field)
    record["verdict"] = "fail"
    ws.store_result(RID, record)
    assert read(ws)["verdict"] == "fail"
    del record["files"]["field_samples"]
    ws.store_result(RID, record)
    with pytest.raises(ViewerError) as error:
        read(ws)
    assert error.value.status == 404 and path.exists()


@pytest.mark.parametrize(
    "defect",
    [
        "checksum",
        "swapped",
        "revision",
        "mismatch",
        "part",
        "voxel",
        "columns",
        "node_id",
        "count",
        "negative",
        "row",
        "duplicate",
        "truncated",
        "numeric_bool",
        "peak",
        "wide",
        "units",
        "infinite",
        "archive",
        "oversize",
        "hardlink",
        "file",
        "mode",
        "solution",
        "version",
        "accuracy",
        "record_link",
    ],
)
def test_missing_changed_or_other_workspace_fields_never_get_drawn(ws, saved, defect, tmp_path):
    path, points, record = saved
    if defect == "checksum":
        points["rows"][0][2] = 777
        path.write_text(json.dumps(points), "ascii")
    elif defect == "swapped":
        points["result"] = "r:abcdef01"
    elif defect == "revision":
        points["hash"] = "4" * 64
    elif defect == "mismatch":
        record["inputs"]["model"] = "support@v4"
    elif defect == "part":
        points["part"] = "unrelated"
    elif defect == "voxel":
        points["voxel_mm"] = 0.25
    elif defect == "columns":
        points["cols"].reverse()
    elif defect == "node_id":
        points["rows"][-1][0] = 4
    elif defect == "count":
        points["nodes"] = 11
    elif defect == "negative":
        points["rows"][0][-1] = -1
    elif defect == "row":
        points["rows"][0].append(88)
    elif defect == "duplicate":
        points["rows"][1][0] = 0
    elif defect == "truncated":
        points["rows"].pop()
    elif defect == "numeric_bool":
        points["rows"][0][1] = True
    elif defect == "peak":
        record["data"]["max_von_mises_mpa"] = 3.1
    elif defect == "wide":
        points["rows"][0][2] = 1e81
    elif defect == "units":
        points["cols"][-1] = "displacement_cm"
    elif defect == "infinite":
        path.write_bytes(b'{"x":1e999}')
    elif defect == "archive":
        path.write_bytes(b"PK\x03\x04")
    elif defect == "oversize":
        path.write_bytes(b" " * (2097152 + 1))
    elif defect == "hardlink":
        (tmp_path / "second.file").hardlink_to(path)
    elif defect == "record_link":
        (tmp_path / "second.file").hardlink_to(ws.result_path(RID))
    elif defect == "file":
        record["files"]["field_samples"] = "../private/other/result.json"
    elif defect == "mode":
        points["mode"] = "printed"
    elif defect == "solution":
        record["data"]["converged"] = False
    elif defect == "version":
        record["op"] = "fe.voxel_static@2.0.0"
    elif defect == "accuracy":
        record["accuracy"]["rel"] = -1
    if defect not in {"checksum", "infinite", "archive", "oversize", "hardlink", "record_link"}:
        rewrite(path, points)
        ws.store_result(RID, record)
    with pytest.raises(ViewerError) as error:
        read(ws)
    assert error.value.status == (409 if defect in {"swapped", "revision", "mismatch"} else 422)
    assert "private" not in str(error.value)
