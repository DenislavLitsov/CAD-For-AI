"""B-rep storage and sheet models (ARCHITECTURE.md 4.10.4, 2.3 and 8.1 "B-rep storage", "Sheet models"): the
canonical BREP text has no triangulation and normalised run-time flags, so saving, tessellating and saving again
gives identical bytes and version hash; a sheet brep from a 40 x 20 reference face with t 2 has a solid() volume of
40 x 20 x 2 = 1600.000 and keeps meta.sheet through save and load."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError

pytestmark = pytest.mark.brep


@pytest.fixture(scope="module")
def bracket() -> Any:
    from cad_for_ai.kernel.fixtures import build_bracket

    return build_bracket()


def test_save_tessellate_save_gives_identical_bytes_and_hash(bracket: Any, tmp_path: Path) -> None:
    """Tessellating runs on a BRepBuilderAPI_Copy and the text is written without triangles, so the second save is
    byte-identical; the hash is computed over that canonical text."""
    first = bracket.save(tmp_path / "a")
    data = (tmp_path / "a.brep").read_bytes()
    h1 = bracket.version_hash()
    mesh = bracket.tessellate(0.01, 2.0)
    assert mesh.manifold.num_tri() > 0
    bracket.save(tmp_path / "b")
    assert (tmp_path / "b.brep").read_bytes() == data
    assert bracket.version_hash() == h1
    assert [p.name for p in first] == ["a.brep", "a.meta.json"]
    assert b"Triangulations" not in data or b"Triangulations 0" in data
    assert data.isascii()


def test_tessellating_the_shape_itself_keeps_the_canonical_text(tmp_path: Path) -> None:
    """Even when another tool meshes or checks the stored shape in place (BRepMesh, BRepCheck flip the shape's
    Modified/Checked flags), the canonical text and the hash stay the same."""
    from build123d import Box
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepMesh import BRepMesh_IncrementalMesh

    from cad_for_ai.kernel.brep import BrepModel, _brep_text

    shape = Box(10, 20, 30).wrapped
    before = _brep_text(shape)
    BRepMesh_IncrementalMesh(shape, 0.01, False, math.radians(2.0), False)
    BRepCheck_Analyzer(shape).IsValid()
    assert _brep_text(shape) == before
    model = BrepModel.from_shape(shape, feature="box")
    assert model.brep_bytes() == before


def test_load_round_trip_keeps_hash_names_and_geometry(bracket: Any, tmp_path: Path) -> None:
    """load() reads the BREP text back with the same face order, names and version hash."""
    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.model import load_model

    bracket.save(tmp_path / "m")
    loaded = BrepModel.load(tmp_path / "m")
    assert loaded.version_hash() == bracket.version_hash()
    assert loaded.names == bracket.names
    assert loaded.edge_name_list() == bracket.edge_name_list()
    lines, before = loaded.edge_names(), bracket.edge_names()  # BREP text keeps 15 digits: equal to 1e-9 mm
    assert sorted(lines) == sorted(before)
    assert all(lines[k].shape == before[k].shape and np.allclose(lines[k], before[k], atol=1e-9) for k in lines)
    assert loaded.face_props(4).area_mm2 == pytest.approx(bracket.face_props(4).area_mm2, rel=1e-15)
    loaded.save(tmp_path / "n")
    assert (tmp_path / "n.brep").read_bytes() == (tmp_path / "m.brep").read_bytes()
    again = load_model(tmp_path / "m")
    assert isinstance(again, BrepModel)
    tagged = loaded.evolve(tags={"mount": "hole.wall[0]"})
    assert tagged.brep_bytes() == loaded.brep_bytes()  # evolve keeps the canonical text of the shape
    renamed = loaded.evolve(names=loaded.names.copy())
    assert renamed.face_props(10).name == loaded.face_props(10).name
    with pytest.raises(CadError) as err:
        BrepModel.load(tmp_path / "missing")
    assert err.value.code == "E_MODEL_LOAD"


def test_hash_covers_names_tags_and_meta(bracket: Any) -> None:
    """The version hash changes with tags and meta but not with provenance."""
    from cad_for_ai.kernel.model import Provenance

    h = bracket.version_hash()
    assert bracket.evolve(tags={"mount": "hole.wall[0]"}).version_hash() != h
    assert bracket.evolve(meta={"units_source": "native"}).version_hash() != h
    prov = Provenance(op="part.fillet@1.0.0", params_hash="x", inputs=(), kernels={})
    assert bracket.evolve(provenance=prov).version_hash() == h


def test_check_reports_a_valid_bracket_as_clean(bracket: Any) -> None:
    """BRepCheck_Analyzer + BOPAlgo_ArgumentAnalyzer find nothing on the bracket."""
    assert bracket.check() == []


def test_bbox_is_exact_without_triangulation(bracket: Any) -> None:
    """The bracket spans x -30..30, y -20..20, z 0..8 (BRepBndLib.AddOptimal)."""
    lo, hi = bracket.bbox()
    assert lo == pytest.approx((-30.0, -20.0, 0.0), abs=1e-9)
    assert hi == pytest.approx((30.0, 20.0, 8.0), abs=1e-9)


def test_sheet_solid_volume_and_meta_round_trip(tmp_path: Path) -> None:
    """A 40 x 20 reference face with t 2: solid() is the thickened metal, V = 40 x 20 x 2 = 1600.000 (exact for a
    flat sheet), and meta.sheet survives save and load; sheet_shells takes the solid apart again (thickness 2)."""
    from build123d import Rectangle, Shell
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    from cad_for_ai.kernel.brep import BrepModel, SheetParams
    from cad_for_ai.kernel.sheet import sheet_shells

    params = SheetParams(thickness_mm=2.0, bend_radius_mm=2.0, k_factor=0.5, surface="inside")
    sheet = BrepModel.from_shape(Shell([Rectangle(40, 20).face()]), feature="base", sheet=params)
    assert sheet.meta["sheet"] == {"thickness_mm": 2.0, "bend_radius_mm": 2.0, "k_factor": 0.5, "surface": "inside"}
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(sheet.solid(), props)
    assert props.Mass() == pytest.approx(1600.0, abs=5e-4)
    assert sheet.solid() is sheet.solid()  # cached per version
    sheet.save(tmp_path / "s")
    loaded = BrepModel.load(tmp_path / "s")
    assert loaded.sheet == params
    assert dict(loaded.meta)["sheet"] == dict(sheet.meta)["sheet"]
    assert loaded.version_hash() == sheet.version_hash()
    a, b, t = sheet_shells(sheet.solid())
    assert t == pytest.approx(2.0, abs=1e-9)
    assert not a.IsNull() and not b.IsNull()


def test_sheet_params_validate() -> None:
    """Thickness must be > 0 and the surface one of inside outside mid neutral."""
    from cad_for_ai.kernel.brep import SheetParams

    with pytest.raises(CadError):
        SheetParams(0.0, 1.0, 0.5, "inside")
    with pytest.raises(CadError):
        SheetParams(1.0, 1.0, 0.5, "middle")  # type: ignore[arg-type]
    assert SheetParams.from_dict({"thickness_mm": 1.5}).bend_radius_mm == 1.5
