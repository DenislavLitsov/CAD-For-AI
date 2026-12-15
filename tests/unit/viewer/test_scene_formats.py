"""Exercise standalone OBJ, binary glTF and single-file JSON glTF in the local display pipeline."""

from __future__ import annotations

import io
import json
from itertools import pairwise
from pathlib import Path

import numpy as np
import pytest
import trimesh

from cad_for_ai.testing import call
from cad_for_ai.viewer.display import export_model


@pytest.mark.parametrize("ext", ["obj", "glb", "gltf"])
def test_standalone_mesh_files_retain_units_and_pick_ranges(tmp_path: Path, ext: str):
    # OBJ has no declared units, whereas the two glTF encodings use metres.
    millimeters = np.array([12, 25, 42])
    source = trimesh.creation.box(millimeters if ext == "obj" else millimeters / 1000)
    path = tmp_path / ("model." + ext)
    if ext == "gltf":
        content = source.export(file_type=ext, embed_buffers=True)["model.gltf"]
        assert all(b["uri"].startswith("data:") for b in json.loads(content)["buffers"])
        path.write_bytes(content)
    elif ext == "obj":
        path.write_text(source.export(file_type=ext), encoding="ascii")
    else:
        path.write_bytes(source.export(file_type=ext))
    original = path.read_bytes()
    model = call("io.read", path=path.as_posix()).models["out"]
    binary, index = export_model(model, quality="12345678")
    assert path.read_bytes() == original and index["hash"] == model.version_hash()
    assert index["units"] == "mm" and not index["unsupported"]
    box = np.asarray(index["bbox_mm"])
    assert box[3:] - box[:3] == pytest.approx(millimeters, abs=1e-5)
    assert index["tess"]["tris"] == 12
    ranges = index["faces"]["rows"]
    assert sum(row[4] for row in ranges) == 12 and ranges[0][3] == 0
    assert all(prev[3] + prev[4] == row[3] for prev, row in pairwise(ranges))
    # An independent glTF reader sees the metre scale and Z-up to Y-up transform.
    scene = trimesh.load(io.BytesIO(binary), file_type="glb", force="scene")
    assert 1000 * scene.extents == pytest.approx(millimeters[[0, 2, 1]], abs=1e-5)
