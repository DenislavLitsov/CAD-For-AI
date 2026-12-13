"""Acceptance tests of ws.info (section 8.16): counts after saving known versions, the root, and the per-user
default workspace when the server starts in the home directory (section 4.11)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import manifold3d as m3d
import pytest

import cad_for_ai as cad
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.testing import call


def _box(size: float, feature: str) -> MeshModel:
    return MeshModel.from_manifold(m3d.Manifold.cube((size, size, size)), feature=feature, roles_by_normal=True)


def test_info_counts_models_and_versions(ws: Any) -> None:
    """Two versions of "plate" and one of "pin": 2 models, 3 versions; the root is the test workspace, not the
    default one; no job runs."""
    cad.save(_box(10, "plate"), "plate")
    cad.save(_box(12, "plate"), "plate")
    cad.save(_box(3, "pin"), "pin")
    data = call("ws.info").data
    assert (data["models"], data["versions"], data["jobs_running"]) == (2, 3, 0)
    assert data["root"] == Path(ws.root).as_posix()
    assert data["default"] is False
    assert data["cache_mb"] > 0


def test_info_in_the_home_directory_uses_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Started in the home directory without CADFORAI_WORKSPACE, the per-user default <data dir>/workspace is
    used and reported (default true)."""
    from cad_for_ai.core import paths

    monkeypatch.delenv("CADFORAI_WORKSPACE", raising=False)
    monkeypatch.chdir(Path.home())
    data = call("ws.info").data
    assert data["default"] is True
    assert data["root"] == (paths.data_dir() / "workspace").as_posix()
