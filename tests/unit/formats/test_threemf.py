"""Unit tests of lib/formats/threemf.py: the in-house 3MF reader and writer (zipfile + ElementTree)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import manifold3d
import numpy as np
import pytest

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import Material, MeshModel
from cad_for_ai.kernel.names import NameTable
from cad_for_ai.lib.formats import threemf

CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
PROD = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
MAT = "http://schemas.microsoft.com/3dmanufacturing/material/2015/02"
# a unit cube with outward triangles (two per face)
CUBE_V = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
CUBE_T = [
    (0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
    (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7),
]  # fmt: skip


def _mesh_xml(scale: float = 1.0, extra: str = "") -> str:
    vs = "".join(f'<vertex x="{x * scale}" y="{y * scale}" z="{z * scale}"/>' for x, y, z in CUBE_V)
    ts = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"{extra}/>' for a, b, c in CUBE_T)
    return f"<mesh><vertices>{vs}</vertices><triangles>{ts}</triangles></mesh>"


def _package(model_xml: str, extra_parts: dict[str, str] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/3dmodel.model" Id="r0" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>',
        )
        zf.writestr("3D/3dmodel.model", model_xml)
        for name, text in (extra_parts or {}).items():
            zf.writestr(name, text)
    return buf.getvalue()


def _write(tmp_path: Path, name: str, data: bytes) -> Path:
    p = tmp_path / name
    p.write_bytes(data)
    return p


def test_inch_cube_reads_as_16387_mm3(tmp_path: Path) -> None:
    """unit="inch": a 1 in cube is 25.4^3 = 16387.064 mm3, scale_applied 25.4, units_source 3mf_unit."""
    xml = (
        f'<model unit="inch" xmlns="{CORE}"><resources><object id="1" type="model">{_mesh_xml()}</object>'
        '</resources><build><item objectid="1"/></build></model>'
    )
    model = threemf.read_3mf(_write(tmp_path, "c.3mf", _package(xml)), ctx=Ctx(op="io.read"))
    assert model.kind == "mesh"
    assert model.volume_mm3() == pytest.approx(25.4**3, rel=1e-12)
    assert model.meta["scale_applied"] == 25.4 and model.meta["units_source"] == "3mf_unit"


def test_components_in_another_part_with_transforms(tmp_path: Path) -> None:
    """A build item (translate 5 0 0) of a component in 3D/Objects/o.model (translate 0 0 2, scale 2): the cube
    spans x 5..7, z 2..4 and holds 2^3 = 8 mm3 (3MF row-vector transforms)."""
    root = (
        f'<model unit="millimeter" xmlns="{CORE}" xmlns:p="{PROD}"><resources>'
        '<object id="9" type="model"><components>'
        '<component objectid="3" p:path="/3D/Objects/o.model" transform="2 0 0 0 2 0 0 0 2 0 0 2"/>'
        "</components></object></resources>"
        '<build><item objectid="9" transform="1 0 0 0 1 0 0 0 1 5 0 0"/></build></model>'
    )
    part = (
        f'<model unit="millimeter" xmlns="{CORE}"><resources><object id="3">{_mesh_xml()}</object></resources></model>'
    )
    data = _package(root, {"3D/Objects/o.model": part})
    model = threemf.read_3mf(_write(tmp_path, "comp.3mf", data), ctx=Ctx(op="io.read"))
    lo, hi = model.bbox()
    assert lo == pytest.approx((5.0, 0.0, 2.0)) and hi == pytest.approx((7.0, 2.0, 4.0))
    assert model.volume_mm3() == pytest.approx(8.0, rel=1e-12)


def test_base_materials_and_colour_groups(tmp_path: Path) -> None:
    """Base materials become the material table (a material per label); a colour group gives per-corner colours."""
    based = _mesh_xml(extra=' pid="1" p1="0"')
    xml = (
        f'<model unit="millimeter" xmlns="{CORE}" xmlns:m="{MAT}"><resources>'
        '<basematerials id="1"><base name="red" displaycolor="#FF0000"/><base name="blue" displaycolor="#0000FFFF"/>'
        "</basematerials>"
        f'<object id="2" pid="1" pindex="1">{based}</object></resources>'
        '<build><item objectid="2"/></build></model>'
    )
    model = threemf.read_3mf(_write(tmp_path, "mat.3mf", _package(xml)), ctx=Ctx(op="io.read"))
    assert [m.name for m in model.materials] == ["red", "blue"]
    assert model.materials[0].base_color == pytest.approx((1.0, 0.0, 0.0, 1.0))
    used = {model.names.material(label) for label in model.label_groups()}
    assert used == {0}
    coloured_mesh = _mesh_xml(extra=' pid="5" p1="0" p2="1" p3="1"')
    colour_xml = (
        f'<model unit="millimeter" xmlns="{CORE}" xmlns:m="{MAT}"><resources>'
        '<m:colorgroup id="5"><m:color color="#FF0000"/><m:color color="#00FF00"/></m:colorgroup>'
        f'<object id="2">{coloured_mesh}</object></resources>'
        '<build><item objectid="2"/></build></model>'
    )
    coloured = threemf.read_3mf(_write(tmp_path, "col.3mf", _package(colour_xml)), ctx=Ctx(op="io.read"))
    assert coloured.props[-4:] == ("r", "g", "b", "a")
    vp, _t, _l = coloured.prop_arrays()
    colours = {tuple(np.round(row[3:7], 6)) for row in vp}
    assert colours == {(1.0, 0.0, 0.0, 1.0), (0.0, 1.0, 0.0, 1.0)}


def test_writer_is_deterministic_and_has_no_trimesh(tmp_path: Path) -> None:
    """Two writes of one model give identical bytes (fixed zip times, sorted entries); the package holds the
    application metadata, the unit attribute and Metadata/cadforai.json."""
    box = MeshModel.from_manifold(manifold3d.Manifold.cube((10, 20, 30)), feature="plate", roles_by_normal=True)
    (tmp_path / "one").mkdir()
    (tmp_path / "two").mkdir()
    a, b = tmp_path / "one" / "a.3mf", tmp_path / "two" / "a.3mf"
    threemf.write_3mf(box, a, units="cm")
    threemf.write_3mf(box, b, units="cm")
    assert a.read_bytes() == b.read_bytes()
    with zipfile.ZipFile(a) as zf:
        names = zf.namelist()
        model_xml = zf.read("3D/3dmodel.model").decode("utf-8")
    assert names[0] == "[Content_Types].xml" and "Metadata/cadforai.json" in names
    assert 'unit="centimeter"' in model_xml and ">CAD_For_AI<" in model_xml
    back = threemf.read_3mf(a, ctx=Ctx(op="io.read"))
    assert back.volume_mm3() == pytest.approx(6000.0, rel=1e-9)
    assert back.meta["restored"] == "embedded" and sorted(back.names.names()) == sorted(box.names.names())


def test_materials_round_trip(tmp_path: Path) -> None:
    """A mesh with two materials (labels mapped to them) writes base materials and reads them back per label."""
    box = MeshModel.from_manifold(manifold3d.Manifold.cube((10, 20, 30)), feature="plate", roles_by_normal=True)
    table = NameTable()
    for label, nm in box.names.items():
        table.add(nm, [label], material=0 if nm == "plate.top" else 1)
    painted = box.evolve(names=table, materials=(Material("red", (1, 0, 0, 1)), Material("grey", (0.5, 0.5, 0.5, 1))))
    target = tmp_path / "m.3mf"
    threemf.write_3mf(painted, target)
    back = threemf.read_3mf(target, ctx=Ctx(op="io.read"))
    assert [m.name for m in back.materials] == ["red", "grey"]
    top = back.names.ids("plate.top")[0]
    assert back.names.material(top) == 0
    assert back.names.material(back.names.ids("plate.bottom")[0]) == 1


def test_not_a_package_is_model_load(tmp_path: Path) -> None:
    """A file that is not a zip, or a zip without a model part, raises E_MODEL_LOAD."""
    with pytest.raises(CadError) as info:
        threemf.read_3mf(_write(tmp_path, "x.3mf", b"not a zip"), ctx=Ctx(op="io.read"))
    assert info.value.code == "E_MODEL_LOAD"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("hello.txt", "x")
    with pytest.raises(CadError) as info:
        threemf.read_3mf(_write(tmp_path, "y.3mf", buf.getvalue()), ctx=Ctx(op="io.read"))
    assert info.value.code == "E_MODEL_LOAD"


def test_edge_tags_of_a_turned_mesh_survive_3mf(tmp_path: Path) -> None:
    """The top edge of a plate in two pieces between the same faces; after half a turn ~~1 is the piece at x 33.5. It
    still is after writing and reading the file."""
    from cad_for_ai.kernel.select import select
    from cad_for_ai.testing import call

    part = call("mesh.primitive", shape="box", size_mm=[80, 30, 8], feature="plate").models["out"]
    slot = call("mesh.primitive", shape="box", size_mm=[10, 40, 6], feature="slot").models["out"]
    slot = call("model.transform", model=slot, translate_mm=[-22, 0, 4]).models["out"]
    part = call("mesh.boolean", a=part, b=slot, op="cut").models["out"]
    part = call("model.transform", model=part, rotate_deg=[0, 0, 180]).models["out"]
    first = "plate.side[-y]^plate.top~~1"
    assert part.edge_names()[first].mean(axis=0) == pytest.approx([33.5, 15, 4])
    threemf.write_3mf(part.evolve(tags={"rim": first}), tmp_path / "part.3mf", ctx=Ctx(op="io.write"))
    back = threemf.read_3mf(tmp_path / "part.3mf", ctx=Ctx(op="io.read"))
    (name,) = select(back, "rim").names
    assert back.edge_names()[name].mean(axis=0) == pytest.approx([33.5, 15, 4])
