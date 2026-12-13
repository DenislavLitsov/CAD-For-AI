"""Surfaces, STL files and point clouds (sections 2.3, 4.10.3, 8.1 "Surfaces and clouds").

A 10 mm cube has 12 triangles and 18 edges. Without its top (2 triangles) it has 4 open edges (the rim); one
triangle written twice is one duplicate. Volumes of the cube are exact (1000 mm3); scaled by s, s^3 x 1000.
"""

from __future__ import annotations

import math
from pathlib import Path

import manifold3d as m3
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel import guards
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.pointcloud import PointCloudModel, read_xyz
from cad_for_ai.kernel.stl import parse_stl, read_stl, write_stl
from cad_for_ai.kernel.surface import SurfaceModel


def cube() -> MeshModel:
    return MeshModel.from_manifold(m3.Manifold.cube((10, 10, 10), True), feature="box", roles_by_normal=True)


def binary_stl(corners: np.ndarray) -> bytes:
    rec = np.zeros(len(corners), dtype=[("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["v"] = corners
    return b"\0" * 80 + np.uint32(len(corners)).tobytes() + rec.tobytes()


def open_cube_with_duplicate() -> bytes:
    m = cube()
    verts, tris, labels = m.arrays()
    top = m.names.ids("box.top")[0]
    keep = tris[labels != top]  # 10 triangles: the top is open
    corners = verts[keep]
    return binary_stl(np.concatenate([corners, corners[:1]]))  # one triangle written twice


def test_open_stl_with_a_duplicate_loads_as_a_surface(tmp_path: Path) -> None:
    path = tmp_path / "open.stl"
    path.write_bytes(open_cube_with_duplicate())
    model = read_stl(path)
    assert isinstance(model, SurfaceModel)
    assert model.kind == "surface"
    st = model.stats()
    assert st["duplicate_tris"] == 1
    assert st["open_edges"] == 4
    assert st["nonmanifold_edges"] == 0
    assert st["degenerate_tris"] == 0
    assert st["tris"] == 11
    assert st["watertight"] is False
    assert st["oriented"] is True
    assert st["components"] == 1
    with pytest.raises(CadError) as info:
        model.to_mesh()
    assert info.value.code == "E_MODEL_INVALID"
    assert "mesh.repair" in (info.value.fix or "")


def test_closed_stl_loads_as_a_mesh_binary_and_ascii(tmp_path: Path) -> None:
    for binary in (True, False):
        path = tmp_path / f"cube_{binary}.stl"
        written = write_stl(cube(), path, binary=binary)
        assert written == path.stat().st_size
        model = read_stl(path)
        assert isinstance(model, MeshModel)
        assert model.volume_mm3() == pytest.approx(1000.0, rel=1e-12)
        assert model.names.names() == []  # unlabelled: io.read restores or segments names
        assert model.meta["stl_binary"] is binary
    scaled = read_stl((tmp_path / "cube_True.stl").read_bytes(), scale=25.4)
    assert scaled.volume_mm3() == pytest.approx(1000.0 * 25.4**3, rel=1e-6)
    corners, binary = parse_stl((tmp_path / "cube_False.stl").read_bytes())
    assert corners.shape == (12, 3, 3) and binary is False


def test_stl_errors_and_float32_warning(tmp_path: Path) -> None:
    with pytest.raises(CadError) as info:
        read_stl(b"not an stl at all")
    assert info.value.code == "E_MODEL_LOAD"
    with pytest.raises(CadError):
        read_stl(binary_stl(np.zeros((0, 3, 3))))
    far = cube().translate((1e5 + 0.123456, 0.0, 0.0))
    with guards.collect_warnings() as warned:
        write_stl(far, tmp_path / "far.stl")
    assert [w["code"] for w in warned] == ["W_LOW_RESOLUTION"]
    assert warned[0]["loss_mm"] > 0.001
    with guards.collect_warnings() as quiet:
        write_stl(cube(), tmp_path / "near.stl")
    assert quiet == []


def test_surface_attributes_round_trip(tmp_path: Path) -> None:
    m = cube()
    verts, tris, labels = m.arrays()
    corner_uv = np.tile([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]], (len(tris), 1))
    s = SurfaceModel(verts=verts, tris=tris, labels=labels, attrs={"uv": corner_uv}, names=m.names.copy())
    names, cols, per_corner = s.props_layout()
    assert names == ("u", "v") and per_corner and cols.shape == (36, 2)
    mesh = s.to_mesh()
    assert mesh.props == ("u", "v")
    assert mesh.volume_mm3() == pytest.approx(1000.0)
    back = mesh.to_surface()
    assert back.attrs["uv"].shape == (36, 2)
    s.save(tmp_path / "s")
    loaded = SurfaceModel.load(tmp_path / "s")
    assert loaded.version_hash() == s.version_hash()
    assert loaded.attrs["uv"] == pytest.approx(corner_uv)
    colour = SurfaceModel(verts=verts, tris=tris, attrs={"color": np.ones((len(verts), 3))})
    assert colour.props_layout()[0] == ("r", "g", "b", "a")
    with pytest.raises(ValueError):
        SurfaceModel(verts=verts, tris=tris, attrs={"uv": np.zeros((5, 2))})
    assert s.area_mm2() == pytest.approx(600.0)
    assert s.bbox() == ((-5.0, -5.0, -5.0), (5.0, 5.0, 5.0))
    assert not s.verts.flags.writeable


def test_degenerate_and_nonmanifold_counts() -> None:
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [0, -1, 0], [2, 0, 0]], dtype=float)
    # three triangles on the edge (0, 1): non-manifold; one triangle with a repeated vertex; one collinear
    t = np.array([[0, 1, 2], [1, 0, 3], [0, 1, 4], [0, 0, 1], [0, 1, 5]])
    st = SurfaceModel(verts=v, tris=t).stats()
    assert st["degenerate_tris"] == 2
    assert st["nonmanifold_edges"] == 1
    assert st["watertight"] is False


def test_xyz_file_loads_as_a_pointcloud(tmp_path: Path) -> None:
    pts = np.array([[0.0, 0.0, 0.0], [1.0, 2.0, 3.0], [-1.5, 0.25, 9.0]])
    path = tmp_path / "scan.xyz"
    path.write_text("# x y z\n" + "\n".join(" ".join(f"{c:g}" for c in p) for p in pts) + "\n", encoding="utf-8")
    cloud = read_xyz(path)
    assert isinstance(cloud, PointCloudModel) and cloud.kind == "pointcloud"
    assert cloud.points == pytest.approx(pts)
    assert cloud.normals is None and cloud.colors is None
    assert cloud.bbox() == ((-1.5, 0.0, 0.0), (1.0, 2.0, 9.0))
    with_normals = read_xyz(b"0,0,0,0,0,1\n1,0,0,1,0,0\n")
    assert with_normals.normals == pytest.approx(np.array([[0, 0, 1], [1, 0, 0]], dtype=float))
    with_colours = read_xyz(b"0 0 0 255 0 0\n1 1 1 0 255 0\n")
    assert with_colours.colors == pytest.approx(np.array([[1, 0, 0], [0, 1, 0]], dtype=float))
    pts_file = read_xyz(b"2\n0 0 0 10 255 255 255\n1 0 0 20 0 0 0\n", scale=10.0)
    assert len(pts_file) == 2 and pts_file.points[1, 0] == 10.0
    with pytest.raises(CadError):
        read_xyz(b"# nothing\n")
    with pytest.raises(CadError):
        read_xyz(b"0 0 0\n1 1\n")


def test_pointcloud_save_load_transform(tmp_path: Path) -> None:
    rng = np.random.default_rng(0)
    pts = rng.normal(size=(50, 3))
    normals = pts / np.linalg.norm(pts, axis=1)[:, None]
    cloud = PointCloudModel(points=pts, normals=normals, colors=np.ones((50, 4)))
    cloud.save(tmp_path / "c")
    back = PointCloudModel.load(tmp_path / "c")
    assert back.version_hash() == cloud.version_hash()
    a = math.radians(90)
    rz = np.array([[math.cos(a), -math.sin(a), 0, 1], [math.sin(a), math.cos(a), 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])
    moved = cloud.transform(rz)
    assert moved.points[:, 0] == pytest.approx(1 - pts[:, 1])
    assert moved.normals[:, 1] == pytest.approx(normals[:, 0])
    with pytest.raises(CadError):
        PointCloudModel(points=np.array([[0.0, np.nan, 0.0]]))
