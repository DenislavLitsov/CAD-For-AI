"""Acceptance tests of ws.models (section 8.16): versions listed by name and version with their kind, the first 8
hex digits of their content hash (what name@<hash8> takes), the writing op and the time in whole unix seconds,
filtered by name and kind; a kind that is no model kind is an error."""

from __future__ import annotations

import time
from typing import Any

import manifold3d as m3d
import pytest

import cad_for_ai as cad
from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.testing import call


def _box(size: float, feature: str) -> MeshModel:
    return MeshModel.from_manifold(m3d.Manifold.cube((size, size, size)), feature=feature, roles_by_normal=True)


def test_models_lists_versions_in_order(ws: Any) -> None:
    """plate v1, plate v2 (meshes) and outline v1 (a sketch) are listed sorted by name then version, with the first
    8 hex digits of the models' version hashes, the writing op cad.save and the saving time in whole seconds; name=
    and kind= filter the rows."""
    a, b = _box(10, "plate"), _box(11, "plate")
    sketch = SketchModel(entities=[{"id": "e0", "type": "circle", "c": [0, 0], "r": 4}])
    start = time.time()
    cad.save(a, "plate")
    cad.save(sketch, "outline")
    cad.save(b, "plate")
    data = call("ws.models").data
    cols = data["rows"]["cols"]
    assert cols == ["name", "v", "kind", "hash", "op", "time"]
    rows = [dict(zip(cols, r)) for r in data["rows"]["rows"]]
    assert [(r["name"], r["v"], r["kind"]) for r in rows] == [
        ("outline", 1, "sketch"),
        ("plate", 1, "mesh"),
        ("plate", 2, "mesh"),
    ]
    assert [r["hash"] for r in rows[1:]] == [a.version_hash()[:8], b.version_hash()[:8]]
    assert all(r["op"] == "cad.save" and isinstance(r["time"], int) for r in rows)
    assert all(round(start) - 1 <= r["time"] <= time.time() + 1 for r in rows)
    assert (data["names"], data["versions"]) == (2, 3)
    only = call("ws.models", name="plate").data
    assert only["versions"] == 2 and only["names"] == 1
    sketches = call("ws.models", kind="sketch").data
    assert [r[0] for r in sketches["rows"]["rows"]] == ["outline"]


def test_models_of_an_empty_workspace(ws: Any) -> None:
    """No saved model: zero rows, zero names."""
    data = call("ws.models").data
    assert data["rows"]["rows"] == [] and (data["names"], data["versions"]) == (0, 0)


def test_unknown_kind_is_an_error(ws: Any) -> None:
    """kind=stl names a file format, not a model kind: E_PARAM_RANGE on kind, listing the kinds (mesh among them)."""
    cad.save(_box(10, "plate"), "plate")
    with pytest.raises(CadError) as info:
        call("ws.models", kind="stl")
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "kind"
    assert "mesh" in (info.value.allowed or ())
