"""Verify viewer print exports by reopening the generated files in a clean workspace."""

import json
import zipfile

import numpy as np
import pytest

from cad_for_ai import call
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.execute import in_process
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.kernel.asm import AsmModel, Coupling, Joint, PartRef
from cad_for_ai.kernel.pointcloud import PointCloudModel
from cad_for_ai.testing import fixture_model
from cad_for_ai.viewer import printing


@pytest.fixture(autouse=True)
def _worker_context():
    with in_process():
        yield


def _roundtrip(model, tmp_path, fmt, **options):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    destination = tmp_path / ("export." + fmt)
    identity = model.version_hash()
    args = {"expected": identity, "format": fmt, **options}
    info = printing.export_model(model, args, scratch, destination)
    assert json.loads(json.dumps(info, allow_nan=False)) == info
    assert info["hash"] == identity == model.version_hash()
    assert info["format"] == fmt and info["units"] == "mm"
    assert info["bytes"] == destination.stat().st_size
    assert info["tris"] > 0
    assert not list(tmp_path.glob("*.cadforai.json"))
    if fmt == "3mf":
        with zipfile.ZipFile(destination) as package:
            assert "Metadata/cadforai.json" not in package.namelist()
            xml = package.read("3D/3dmodel.model")
            assert b'unit="millimeter"' in xml and b"private-tag" not in xml
    else:
        assert info["bytes"] == 84 + 50 * info["tris"]
    back = call("io.read", path=destination.name, workspace=tmp_path, cache=False)
    back.unwrap()
    return info, back.model(), back.data


@pytest.mark.parametrize("fmt", ["stl", "3mf"])
@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
def test_solid_roundtrip(tmp_path, fmt, kernel):
    box, _ = fixture_model("box", kernel=kernel)
    info, restored, data = _roundtrip(box.evolve(meta={"secret": "private-tag"}), tmp_path, fmt)
    assert restored.kind == "mesh" and info["tris"] == 12
    np.testing.assert_allclose(restored.bbox(), box.bbox(), atol=1e-6)
    assert data["volume_mm3"] == pytest.approx(6000)
    if fmt == "3mf":
        assert info["entities"] == 1


def _saved_assembly(ws):
    box, _ = fixture_model("box")
    refs = {name: PartRef(box.version_hash(), name) for name in ("base", "child", "driven")}
    move = np.eye(4)
    move[0, 3] = 50
    other = np.eye(4)
    other[0, 3] = 100
    asm = AsmModel(
        parts=refs,
        placements={"child": move, "driven": other},
        joints=(
            Joint("slide", "prismatic", "base", "child", (0, 0, 0), (1, 0, 0), (0, 30)),
            Joint("coupled", "prismatic", "child", "driven", (0, 0, 0), (0, 0, 1)),
        ),
        couplings=(Coupling("slide", "coupled", 0.5),),
    ).with_parts(dict.fromkeys(refs, box))
    handle = ws.save(asm, "assembly", op="test", result=None)
    return Workspace(ws.root).load_object(handle.hash)


@pytest.mark.parametrize("fmt", ["stl", "3mf"])
@pytest.mark.parametrize("part", [None, "driven"])
def test_placed_assembly_and_child_use_source_geometry(ws, tmp_path, fmt, part):
    model = _saved_assembly(ws)
    versions = ws.names()
    pose = {"slide": 12}
    info, restored, data = _roundtrip(model, tmp_path, fmt, pose=pose, part=part)
    assert ws.names() == versions and model.joint_values()["slide"] == 0
    count = 1 if part else 3
    assert data["volume_mm3"] == pytest.approx(6000 * count)
    assert info["tris"] == 12 * count
    if fmt == "3mf":
        assert info["entities"] == count
    if part:
        # Both the parent translation and the coupled child motion must be applied.
        expected = np.asarray(model.part_model("driven").bbox()) + [112, 0, 6]
    else:
        expected = model.bbox(pose)
    np.testing.assert_allclose(restored.bbox(), expected, atol=1e-6)
    if fmt == "3mf" and not part:
        assert set(restored.parts) == set(model.parts)
        assert not restored.joints and not restored.couplings
        for name, placement in model.pose(pose).items():
            np.testing.assert_allclose(restored.placements[name], placement)


@pytest.mark.parametrize(
    "change",
    [
        {"expected": "0" * 64},
        {"format": "step"},
        {"format": "../stl"},
        {"format": "3mf"},
        {"part": "missing"},
        {"part": []},
        {"pose": []},
        {"pose": {"slide": 40}},
        {"pose": {"coupled": 4}},
        {"path": "../replacement.stl"},
        {"sidecar": True},
    ],
)
def test_rejects_stale_or_invalid_requests_before_export(ws, tmp_path, change):
    model = _saved_assembly(ws)
    args = {"expected": model.version_hash(), "format": "stl", **change}
    with pytest.raises((CadError, ValueError, TypeError)) as error:
        printing.export_model(model, args, tmp_path, tmp_path / "new.stl")
    if "expected" in change:
        assert error.value.code == "E_VIEW_STALE_REV"
    assert list(tmp_path.iterdir()) == [ws.root]


def test_no_overwrites_and_no_point_cloud_export(tmp_path):
    cloud = PointCloudModel(points=np.zeros((1, 3)))
    args = {"expected": cloud.version_hash(), "format": "stl"}
    destination = tmp_path / "file.stl"
    with pytest.raises(CadError, match="E_KERNEL_MISMATCH"):
        printing.export_model(cloud, args, tmp_path, destination)
    assert not destination.exists()
    destination.write_bytes(b"existing file")
    with pytest.raises(ValueError, match="already in use"):
        printing.export_model(cloud, args, tmp_path, destination)
    assert destination.read_bytes() == b"existing file"


def test_engine_defaults_cannot_change_download_format(tmp_path):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    defaults = {"format": "obj", "units": "in", "binary": False, "sidecar": True}
    (scratch / "cadforai.json").write_text(json.dumps({"cadforai": 1, "defaults": defaults}), encoding="utf-8")
    box, _ = fixture_model("box")
    destination = tmp_path / "box.stl"
    info = printing.export_model(box, {"expected": box.version_hash(), "format": "stl"}, scratch, destination)
    assert info["format"] == "stl" and info["units"] == "mm"
    assert destination.stat().st_size == 84 + 50 * 12
    assert not list((scratch / "out").glob("*.cadforai.json"))
