"""Acceptance tests of io.info (section 8.2): header facts without importing the model."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.testing import call, fixture_model


def test_stl_counts(tmp_path: Path) -> None:
    """Binary STL of fixture:box: 12 triangles (84 + 50 x 12 = 684 bytes), version binary, no units declared; the
    ASCII form counts its 12 facets; base64 content gives the same answer."""
    from cad_for_ai.kernel.stl import write_stl

    box, _ = fixture_model("box")
    write_stl(box, tmp_path / "b.stl", binary=True)
    write_stl(box, tmp_path / "a.stl", binary=False)
    res = call("io.info", path=(tmp_path / "b.stl").as_posix())
    assert res.data == {"format": "stl", "bytes": 684, "tris": 12, "objects": 1, "version": "binary"}
    ascii_info = call("io.info", path=(tmp_path / "a.stl").as_posix())
    assert ascii_info.data["tris"] == 12 and ascii_info.data["version"] == "ascii"
    inline = call("io.info", content=base64.b64encode((tmp_path / "b.stl").read_bytes()).decode(), encoding="base64")
    assert inline.data["tris"] == 12


def test_3mf_unit_and_objects() -> None:
    """A 3MF written in inches declares unit in, one build item, 12 triangles and the application CAD_For_AI."""
    call("io.write", model="fixture:box", path="out/box.3mf", units="in")
    res = call("io.info", path="out/box.3mf")
    assert res.data["units_declared"] == "in" and res.data["objects"] == 1 and res.data["tris"] == 12
    assert res.data["version"] == "CAD_For_AI"


@pytest.mark.brep
def test_step_header() -> None:
    """A STEP of fixture:bracket written in mm: schema AUTOMOTIVE_DESIGN (AP214), unit mm, 11 ADVANCED_FACE
    entities, one product."""
    call("io.write", model="fixture:bracket", path="out/bracket.step")
    res = call("io.info", path="out/bracket.step")
    assert res.data["units_declared"] == "mm" and res.data["faces"] == 11 and res.data["objects"] == 1
    assert "AUTOMOTIVE_DESIGN" in res.data["version"] and res.data["entities"] > 11


def test_dxf_and_svg_entities() -> None:
    """The plate sketch (1 polyline, 4 circles) gives 5 entities on 1 layer in DXF (AC1015, mm) and in SVG."""
    ents = [{"id": "e0", "type": "polyline", "pts": [[0, 0], [100, 0], [100, 50], [0, 50]], "closed": True}]
    ents += [{"id": f"e{k}", "type": "circle", "c": [10 * k, 10], "r": 2.5} for k in range(1, 5)]
    plate = SketchModel(entities=ents)
    call("io.write", model=plate, path="out/p.dxf")
    call("io.write", model=plate, path="out/p.svg")
    d = call("io.info", path="out/p.dxf").data
    assert (d["version"], d["units_declared"], d["entities"], d["objects"]) == ("AC1015", "mm", 5, 1)
    s = call("io.info", path="out/p.svg").data
    assert (s["units_declared"], s["entities"], s["objects"]) == ("mm", 5, 1)


def test_xyz_points() -> None:
    """Inline XYZ text with 4 points: points 4, no units declared (the summary says so)."""
    res = call("io.info", content="0 0 0\n10 0 0\n0 10 0\n0 0 10\n", format="xyz")
    assert res.data["points"] == 4 and "units_declared" not in res.data
    assert "no units declared" in res.summary


def test_missing_file(tmp_path: Path) -> None:
    """A missing file is E_REF_NOT_FOUND naming path."""
    with pytest.raises(CadError) as info:
        call("io.info", path=(tmp_path / "nope.stl").as_posix())
    assert (info.value.code, info.value.param) == ("E_REF_NOT_FOUND", "path")


def test_counts_are_analytic_and_singular() -> None:
    """io.info reads counts from the header or the text: method analytic (no mesh was built; review rev-io-use N6);
    a one-point cloud reads "1 point"."""
    env = call("io.info", content="1 2 3", format="xyz")
    assert env.method == "analytic" and env.data["points"] == 1 and "1 point" in env.summary
    assert "1 points" not in env.summary
