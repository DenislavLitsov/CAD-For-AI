"""Unit tests of lib/formats/pointcloud.py: XYZ and PTS readers and writers."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.pointcloud import PointCloudModel
from cad_for_ai.lib.formats import pointcloud


def _cloud() -> PointCloudModel:
    pts = np.array([[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [0.0, 20.0, 0.0], [1.5, 2.25, 30.125]])
    normals = np.array([[0.0, 0.0, 1.0]] * 4)
    colours = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0], [1.0, 1.0, 1.0]])
    return PointCloudModel(points=pts, normals=normals, colors=colours)


def test_xyz_round_trip_with_normals_and_colours(tmp_path: Path) -> None:
    """x y z nx ny nz r g b: points, unit normals and colours (0..255 in the file) come back."""
    target = tmp_path / "c.xyz"
    out = pointcloud.write_xyz(_cloud(), target)
    assert out["entities"] == 4
    ctx = Ctx(op="io.read")
    back = pointcloud.read_xyz(target, units="mm", ctx=ctx)
    assert np.allclose(back.points, _cloud().points) and np.allclose(back.normals, _cloud().normals)
    assert np.allclose(back.colors, _cloud().colors) and ctx.warnings == []


def test_pts_count_line_and_units(tmp_path: Path) -> None:
    """PTS starts with the count; points read in cm are x10; without units= W_UNITS_ASSUMED."""
    target = tmp_path / "c.pts"
    ctx = Ctx(op="io.write")
    pointcloud.write_pts(_cloud(), target, ctx=ctx)
    assert target.read_text(encoding="ascii").splitlines()[0] == "4"
    assert [w["code"] for w in ctx.warnings] == ["W_ATTRIBUTES_LOST"]  # PTS has no normals
    back = pointcloud.read_pts(target, units="cm", ctx=Ctx(op="io.read"))
    assert np.allclose(back.points, _cloud().points * 10.0)
    ctx = Ctx(op="io.read")
    pointcloud.read_pts(target, ctx=ctx)
    assert [w["code"] for w in ctx.warnings] == ["W_UNITS_ASSUMED"]
    assert pointcloud.info_points(target) == {"points": 4, "units_declared": None}


def test_meshes_are_not_point_files(tmp_path: Path) -> None:
    """Writing a mesh as XYZ raises E_KERNEL_MISMATCH."""
    from cad_for_ai.testing import fixture_model

    mesh, _ = fixture_model("cube")
    with pytest.raises(CadError) as info:
        pointcloud.write_xyz(mesh, tmp_path / "m.xyz")
    assert info.value.code == "E_KERNEL_MISMATCH"


def test_info_counts_only_point_lines(tmp_path: Path) -> None:
    """io.info counts lines that start with three numbers: a PTS count line, a text line and a two-number line are
    not points (review rev-io-use F6)."""
    target = tmp_path / "p.xyz"
    target.write_text("2\n0 0 0\nhello world\n1 2\n3,4,5\n")
    assert pointcloud.info_points(target) == {"points": 2, "units_declared": None}
