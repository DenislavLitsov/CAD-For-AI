"""Project 3MF files (lib/slicers/project3mf.py): the OrcaSlicer version tag, modifier parts with their settings, one
object per model, no thumbnails, byte-deterministic output, and the PrusaSlicer layout."""

from __future__ import annotations

import zipfile
from pathlib import Path

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.lib.slicers.project3mf import (
    Object3MF,
    Part3MF,
    format_number,
    read_project_3mf,
    transform_3mf,
    write_orca_3mf,
    write_prusa_3mf,
)

DATA = Path(__file__).resolve().parents[2] / "data" / "slicers"


def _mesh(m: m3d.Manifold) -> tuple[np.ndarray, np.ndarray]:
    g = m.to_mesh()
    return np.asarray(g.vert_properties)[:, :3].astype(np.float64), np.asarray(g.tri_verts).astype(np.int64)


def _objects() -> list[Object3MF]:
    bar_v, bar_t = _mesh(m3d.Manifold.cube((40, 10, 6)).translate((90, 105, 0)))
    zone_v, zone_t = _mesh(m3d.Manifold.cube((10, 12, 8)).translate((105, 104, -1)))
    cube_v, cube_t = _mesh(m3d.Manifold.cube((10, 10, 10)).translate((60, 60, 0)))
    solid = {"sparse_infill_density": "100%", "solid_infill_direction": "90"}
    bar = Object3MF("bar", (Part3MF("bar", bar_v, bar_t), Part3MF("neck", zone_v, zone_t, "modifier_part", solid)))
    return [bar, Object3MF("cube", (Part3MF("cube", cube_v, cube_t),))]


def test_orca_project_tag_modifiers_and_objects(tmp_path: Path) -> None:
    """The 3MF carries <metadata name="OrcaSlicer">2.4.2</metadata>, the modifier part with its settings, and two
    models give two objects whose plate bounds are the placed meshes' (bar 90..130 x 105..115 x 0..6)."""
    path = write_orca_3mf(tmp_path / "p.3mf", _objects(), version="2.4.2", project_settings={"layer_height": "0.2"})
    info = read_project_3mf(path)
    assert info.tags["OrcaSlicer"] == "2.4.2"
    with zipfile.ZipFile(path) as z:
        assert '<metadata name="OrcaSlicer">2.4.2</metadata>' in z.read("3D/3dmodel.model").decode("ascii")
    assert [o["name"] for o in info.objects] == ["bar", "cube"]
    bar = info.objects[0]
    assert [(p["name"], p["subtype"]) for p in bar["parts"]] == [("bar", "normal_part"), ("neck", "modifier_part")]
    assert bar["parts"][1]["settings"] == {"solid_infill_direction": "90", "sparse_infill_density": "100%"}
    assert bar["parts"][0]["bounds_mm"] == [[90.0, 105.0, 0.0], [130.0, 115.0, 6.0]]
    assert bar["parts"][0]["tris"] == 12
    assert info.project_settings == {"layer_height": "0.2"}
    assert not info.thumbnails and not info.gcode_entries


def test_no_tag_and_application(tmp_path: Path) -> None:
    """version="" writes no OrcaSlicer tag (the -24 fixture); an application string is written as Application."""
    path = write_orca_3mf(tmp_path / "p.3mf", _objects()[1:], version="", application="BambuStudio-02.05.00.00")
    info = read_project_3mf(path)
    assert "OrcaSlicer" not in info.tags and info.tags["Application"] == "BambuStudio-02.05.00.00"
    assert info.project_settings is None
    recorded = read_project_3mf(DATA / "orca_no_version_tag.3mf")
    assert "OrcaSlicer" not in recorded.tags and recorded.tags["Application"].startswith("BambuStudio-02.05")


def test_byte_deterministic(tmp_path: Path) -> None:
    """The same content gives the same bytes (fixed zip dates, ids from content)."""
    a = write_orca_3mf(tmp_path / "a.3mf", _objects(), version="2.4.2", project_settings={"a": "1"})
    b = write_orca_3mf(tmp_path / "b.3mf", _objects(), version="2.4.2", project_settings={"a": "1"})
    assert a.read_bytes() == b.read_bytes()


def test_recorded_rotated_bar_keeps_its_rotation() -> None:
    """R-slice-0006 fixture: the bar turned 30 deg about Z spans x 110 +- (40 cos 30 + 10 sin 30) / 2 = 110 +- 19.82
    and y 110 +- (40 sin 30 + 10 cos 30) / 2 = 110 +- 14.33 (not the 90 deg-turned 10 x 40 footprint)."""
    info = read_project_3mf(DATA / "orca_bar30.3mf")
    (x0, y0, _), (x1, y1, z1) = info.objects[0]["parts"][0]["bounds_mm"]
    c, s = np.cos(np.radians(30)), np.sin(np.radians(30))
    assert (x1 - x0) / 2 == pytest.approx((40 * c + 10 * s) / 2, abs=1e-5)
    assert (y1 - y0) / 2 == pytest.approx((40 * s + 10 * c) / 2, abs=1e-5)
    assert (x0 + x1) / 2 == pytest.approx(110, abs=1e-5) and z1 == pytest.approx(6)


def test_prusa_project(tmp_path: Path) -> None:
    """PrusaSlicer layout: one mesh per object with every volume; volumes name their triangle ranges, modifier
    flags and settings; the ini goes to Slic3r_PE.config; no thumbnails."""
    path = write_prusa_3mf(tmp_path / "p.3mf", _objects(), version="2.7.1", ini={"layer_height": "0.2"})
    info = read_project_3mf(path)
    assert info.tags["slic3rpe:Version3mf"] == "1" and info.tags["Application"] == "PrusaSlicer-2.7.1"
    bar = info.objects[0]
    assert [(p["subtype"], p["tris"]) for p in bar["parts"]] == [("normal_part", 12), ("modifier_part", 12)]
    assert bar["parts"][1]["settings"]["sparse_infill_density"] == "100%"
    assert bar["parts"][1]["bounds_mm"] == [[105.0, 104.0, -1.0], [115.0, 116.0, 7.0]]
    assert info.ini == {"layer_height": "0.2"} and not info.thumbnails


def test_numbers_and_transforms() -> None:
    """Coordinates print with at most 6 decimals; 3MF transforms map row vectors p M + t."""
    assert format_number(1.0) == "1" and format_number(-0.0000001) == "0" and format_number(2.5) == "2.5"
    with pytest.raises(ValueError):
        format_number(float("inf"))
    pts = transform_3mf(np.array([[1.0, 0.0, 0.0]]), "0 1 0 -1 0 0 0 0 1 10 20 30")
    assert pts.tolist() == [[10.0, 21.0, 30.0]]


def test_invalid_input(tmp_path: Path) -> None:
    """Empty projects, empty objects, bad indices, unknown subtypes and non-ASCII names are refused."""
    v, t = _mesh(m3d.Manifold.cube((1, 1, 1)))
    with pytest.raises(ValueError):
        write_orca_3mf(tmp_path / "x.3mf", [], version="2.4.2")
    with pytest.raises(ValueError):
        write_orca_3mf(tmp_path / "x.3mf", [Object3MF("o", ())], version="2.4.2")
    with pytest.raises(ValueError):
        write_orca_3mf(tmp_path / "x.3mf", [Object3MF("o", (Part3MF("p", v, t + 100),))], version="2.4.2")
    with pytest.raises(ValueError):
        write_orca_3mf(tmp_path / "x.3mf", [Object3MF("o", (Part3MF("p", v, t, "support"),))], version="2.4.2")
    with pytest.raises(ValueError):
        write_orca_3mf(tmp_path / "x.3mf", [Object3MF(chr(233), (Part3MF("p", v, t),))], version="2.4.2")
