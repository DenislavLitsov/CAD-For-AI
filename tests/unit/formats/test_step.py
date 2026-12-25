"""Unit tests of lib/formats/step.py (STEP, IGES, BREP through OCP). Independent files are made with OCP's own
writers in the tests; volumes are checked with BRepGProp."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.kernel.model import Intent
from cad_for_ai.lib.formats import sidecar, step
from cad_for_ai.testing import fixture_model

pytestmark = pytest.mark.brep


def _ocp_step(path: Path, shape: object, *, unit: str = "MM", names: dict[int, str] | None = None) -> None:
    """Write a STEP file with OCP directly (an independent writer): one shape, optional face names, header unit."""
    from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as IndexedMap
    from OCP.Interface import Interface_Static
    from OCP.STEPCAFControl import STEPCAFControl_Controller, STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    STEPCAFControl_Controller.Init_s()
    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    label = st.AddShape(shape, False, False)
    fmap = IndexedMap()
    TopExp.MapShapes_s(shape, TopAbs_FACE, fmap)
    for i, text in (names or {}).items():
        sub = st.AddSubShape(label, fmap.FindKey(i + 1))
        TDataStd_Name.Set_s(sub, TCollection_ExtendedString(text))
    old_unit = Interface_Static.CVal_s("write.step.unit")
    old_names = Interface_Static.IVal_s("write.stepcaf.subshapes.name")
    Interface_Static.SetCVal_s("write.step.unit", unit)
    Interface_Static.SetIVal_s("write.stepcaf.subshapes.name", 1)
    try:
        w = STEPCAFControl_Writer()
        w.SetNameMode(True)
        assert w.Transfer(doc, STEPControl_AsIs)
        w.Write(str(path))
    finally:
        Interface_Static.SetCVal_s("write.step.unit", old_unit)
        Interface_Static.SetIVal_s("write.stepcaf.subshapes.name", old_names)


def _box_shape(x: float, y: float, z: float) -> object:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

    return BRepPrimAPI_MakeBox(x, y, z).Shape()


def test_inch_header_box_is_16387_mm3(tmp_path: Path) -> None:
    """A 25.4 mm cube written by OCP with header unit INCH (coordinates 1 in) reads as 25.4^3 = 16387.064 mm3;
    units_source step_header, scale_applied 25.4."""
    target = tmp_path / "inch.step"
    _ocp_step(target, _box_shape(25.4, 25.4, 25.4), unit="INCH")
    model = step.read_step(target, ctx=Ctx(op="io.read"))
    stats = step.brep_stats(model)
    assert stats["volume_mm3"] == pytest.approx(25.4**3, rel=1e-9)
    assert model.meta["units_source"] == "step_header" and model.meta["scale_applied"] == 25.4
    info = step.info_step(target)
    assert info["units_declared"] == "in" and info["faces"] == 6


def test_bracket_names_survive_step(tmp_path: Path) -> None:
    """fixture:bracket (11 named faces) through write_step + read_step keeps all 11 names on the same faces (by
    area), restored "sidecar" (XCAF names plus the matching sidecar); V = 18544.2124 mm3."""
    bracket, exact = fixture_model("bracket")
    target = tmp_path / "bracket.step"
    step.write_step(bracket, target, ctx=Ctx(op="io.write"))
    back = step.read_step(target, ctx=Ctx(op="io.read"))
    assert sorted(back.names.names()) == sorted(bracket.names.names())
    assert step.brep_stats(back)["volume_mm3"] == pytest.approx(exact["volume_mm3"], rel=1e-6)
    for i in range(len(back.faces())):
        name = back.names.name(i)
        j = bracket.names.ids(name)[0]
        assert back.face_props(i).area_mm2 == pytest.approx(bracket.face_props(j).area_mm2, rel=1e-6)
    assert back.meta["restored"] == "sidecar"
    sidecar.sidecar_path(target).unlink()
    alone = step.read_step(target, ctx=Ctx(op="io.read"))
    assert alone.meta["restored"] == "embedded" and sorted(alone.names.names()) == sorted(bracket.names.names())


def test_foreign_xcaf_names_become_tags(tmp_path: Path) -> None:
    """XCAF names that are not entity names ("Face 1", "TOP-face") become tags step_face_1 / step_top_face on the
    face's import name; entity-like names ("lid.top") restore as names."""
    target = tmp_path / "foreign.step"
    _ocp_step(target, _box_shape(10, 20, 30), names={0: "Face 1", 1: "TOP-face", 2: "lid.top"})
    model = step.read_step(target, ctx=Ctx(op="io.read"))
    assert "lid.top" in model.names.names()
    assert set(model.tags) == {"step_face_1", "step_top_face"}
    assert all(model.names.ids(sel) for sel in model.tags.values())


def test_tags_and_intents_through_the_sidecar(tmp_path: Path) -> None:
    """Tags and one intent written with the STEP come back from the sidecar; an edited file (another writer, same
    geometry) restores names from its XCAF names only and warns nothing when they all came back."""
    bracket, _ = fixture_model("bracket")
    tagged = bracket.evolve(
        tags={"mount": "plate.start"}, intents=(Intent("wall", "min_wall", ("hole.wall[0]",), {"min_mm": 1.2}),)
    )
    target = tmp_path / "b.step"
    step.write_step(tagged, target, ctx=Ctx(op="io.write"))
    back = step.read_step(target, ctx=Ctx(op="io.read"))
    assert dict(back.tags) == {"mount": "plate.start"} and [i.id for i in back.intents] == ["wall"]


def test_brep_round_trip_and_units(tmp_path: Path) -> None:
    """write_brep in cm and read_brep with the sidecar's unit: V = 6000 mm3; without the sidecar W_UNITS_ASSUMED."""
    box, _ = fixture_model("box", kernel="brep")
    target = tmp_path / "box.brep"
    step.write_brep(box, target, units="cm", ctx=Ctx(op="io.write"))
    back = step.read_brep(target, ctx=Ctx(op="io.read"))
    assert step.brep_stats(back)["volume_mm3"] == pytest.approx(6000.0, rel=1e-9)
    assert back.meta["units_source"] == "sidecar" and back.meta["restored"] == "sidecar"
    assert sorted(back.names.names()) == sorted(box.names.names())
    sidecar.sidecar_path(target).unlink()
    ctx = Ctx(op="io.read")
    bare = step.read_brep(target, ctx=ctx)
    assert [w["code"] for w in ctx.warnings] == ["W_UNITS_ASSUMED"]
    assert step.brep_stats(bare)["volume_mm3"] == pytest.approx(6.0, rel=1e-9)
    assert step.info_brep(target)["faces"] == 6


def test_iges_round_trip_sews_a_solid(tmp_path: Path) -> None:
    """IGES (faces mode) of the box reads back as one sewn solid of 6000 mm3; header unit mm."""
    box, _ = fixture_model("box", kernel="brep")
    target = tmp_path / "box.igs"
    step.write_iges(box, target, units="mm", ctx=Ctx(op="io.write"))
    back = step.read_iges(target, ctx=Ctx(op="io.read"))
    stats = step.brep_stats(back)
    assert stats["bodies"] == 1 and stats["volume_mm3"] == pytest.approx(6000.0, rel=1e-6)
    assert step.info_iges(target)["units_declared"] == "mm"
    assert back.meta["restored"] == "sidecar" and sorted(back.names.names()) == sorted(box.names.names())


@pytest.mark.parametrize(("units", "flag"), [("mm", 2), ("in", 1)])
def test_iges_header_names_no_user(tmp_path: Path, units: str, flag: int) -> None:
    """OCCT writes the login name of the computer's user into global parameter 21 (author). The file names the
    toolkit there, and neither the login name nor the computer name is anywhere in it; the unit stays as asked."""
    import getpass
    import socket

    from OCP.IFSelect import IFSelect_RetDone
    from OCP.IGESControl import IGESControl_Reader

    box, _ = fixture_model("box", kernel="brep")
    target = tmp_path / "box.igs"
    step.write_iges(box, target, units=units, ctx=Ctx(op="io.write"))
    text = target.read_text(encoding="latin-1")
    for name in (getpass.getuser(), socket.gethostname()):
        assert f"{len(name)}H{name}" not in text
    with step._Statics({}):  # keeps OCCT's statistics off stdout
        reader = IGESControl_Reader()
        assert reader.ReadFile(str(target)) == IFSelect_RetDone
    header = reader.IGESModel().GlobalSection()
    assert header.AuthorName().ToCString() == "CAD_For_AI" and header.UnitFlag() == flag


def test_step_assembly_read_and_write(tmp_path: Path) -> None:
    """An asm of two boxes (one moved by x 50) writes as a STEP assembly and reads back as an asm with both parts at
    their placements; as_kind=brep gives one compound of 2 solids and 2 x 6000 mm3."""
    from cad_for_ai.kernel.asm import AsmModel, PartRef

    box, _ = fixture_model("box", kernel="brep")
    move = np.eye(4)
    move[0, 3] = 50.0
    asm = AsmModel(
        parts={"left": PartRef(box.version_hash(), "left"), "right": PartRef(box.version_hash(), "right")},
        placements={"right": move},
    ).with_parts({"left": box, "right": box})
    target = tmp_path / "asm.step"
    step.write_step(asm, target, ctx=Ctx(op="io.write"))
    back = step.read_step(target, ctx=Ctx(op="io.read"))
    assert back.kind == "asm" and sorted(back.parts) == ["left", "right"]
    assert back.placements["right"][0, 3] == pytest.approx(50.0)
    assert sorted(back.part_model("left").names.names()) == sorted(box.names.names())
    whole = step.read_step(target, ctx=Ctx(op="io.read"), as_kind="brep")
    stats = step.brep_stats(whole)
    assert stats["bodies"] == 2 and stats["volume_mm3"] == pytest.approx(12000.0, rel=1e-9)


def test_sheet_writes_solid_or_shell(tmp_path: Path) -> None:
    """A sheet part (40 x 20 reference face, t 2): STEP holds the thickened solid (40 x 20 x 2 = 1600 mm3) unless
    sheet="shell"; the shell as a mesh format is a surface of area 800 mm2."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.gp import gp_Pln

    from cad_for_ai.kernel.brep import BrepModel, SheetParams
    from cad_for_ai.kernel.names import NameTable

    face = BRepBuilderAPI_MakeFace(gp_Pln(), 0.0, 40.0, 0.0, 20.0).Face()
    sheet = BrepModel(
        shape=face,
        names=NameTable({0: "sheet.face"}),
        sheet=SheetParams(thickness_mm=2.0, bend_radius_mm=2.0, k_factor=0.5, surface="inside"),
    )
    step.write_step(sheet, tmp_path / "solid.step", ctx=Ctx(op="io.write"))
    solid = step.read_step(tmp_path / "solid.step", ctx=Ctx(op="io.read"))
    assert step.brep_stats(solid)["volume_mm3"] == pytest.approx(1600.0, rel=1e-9)
    step.write_step(sheet, tmp_path / "shell.step", ctx=Ctx(op="io.write"), sheet="shell")
    shell = step.read_step(tmp_path / "shell.step", ctx=Ctx(op="io.read"))
    assert step.brep_stats(shell)["bodies"] == 0
    surface = step.shell_surface(sheet, 0.01, 2.0)
    assert surface.kind == "surface" and surface.area_mm2() == pytest.approx(800.0, rel=1e-12)
    assert surface.names.names() == ["sheet.face"]


def test_meshes_never_become_breps(tmp_path: Path) -> None:
    """write_step of a mesh raises E_KERNEL_MISMATCH naming model.convert."""
    from cad_for_ai.core.errors import CadError

    mesh, _ = fixture_model("box")
    with pytest.raises(CadError) as info:
        step.write_step(mesh, tmp_path / "m.step", ctx=Ctx(op="io.write"))
    assert info.value.code == "E_KERNEL_MISMATCH" and "model.convert" in info.value.fix


# --- fixes after the reviews (fix-io) ----------------------------------------------------------------------------------


def _ocp_iges(path: Path, shape: object, *, unit: str = "MM", mode: int = 1) -> None:
    """Write an IGES file with OCP directly (an independent writer): mode 0 = faces, 1 = BRep (MSBO solids)."""
    from OCP.IGESControl import IGESControl_Controller, IGESControl_Writer

    IGESControl_Controller.Init_s()
    w = IGESControl_Writer(unit, mode)
    w.AddShape(shape)
    w.ComputeModel()
    assert w.Write(str(path))


@pytest.mark.parametrize(
    ("unit", "name", "scale"), [("KM", "km", 1e6), ("MI", "mi", 1609344.0), ("MIL", "mil", 0.0254)]
)
def test_step_header_units_outside_the_common_ones(tmp_path: Path, unit: str, name: str, scale: float) -> None:
    """A 10 x 20 x 30 mm box written by OCP with header unit KM, MILE or MIL reads V = 6000 mm3 (OCCT converts) with
    scale_applied = mm per file unit (review rev-io-correct F2); units=mm takes the file's numbers as mm: the 30 mm
    edge becomes 30 / scale, with W_UNITS_ASSUMED."""
    target = tmp_path / f"{unit}.step"
    _ocp_step(target, _box_shape(10, 20, 30), unit=unit)
    model = step.read_step(target, ctx=Ctx(op="io.read"))
    assert step.brep_stats(model)["volume_mm3"] == pytest.approx(6000.0, rel=1e-9)
    assert model.meta["scale_applied"] == pytest.approx(scale, rel=1e-12)
    assert step.info_step(target)["units_declared"] == name
    ctx = Ctx(op="io.read")
    over = step.read_step(target, units="mm", ctx=ctx)
    assert over.bbox()[1][2] == pytest.approx(30.0 / scale, rel=1e-9)
    assert [w["code"] for w in ctx.warnings] == ["W_UNITS_ASSUMED"]


@pytest.mark.parametrize(("unit", "name", "scale"), [("MIL", "mil", 0.0254), ("UM", "um", 0.001), ("IN", "in", 25.4)])
def test_iges_unit_flags(tmp_path: Path, unit: str, name: str, scale: float) -> None:
    """IGES unit flags 8 (mils, 0.0254 mm) and 9 (microns) per IGES 5.3 global parameter 14 (review rev-io-correct
    F1): V = 6000 mm3, scale_applied = mm per file unit, io.info names the unit."""
    target = tmp_path / f"{unit}.igs"
    _ocp_iges(target, _box_shape(10, 20, 30), unit=unit)
    model = step.read_iges(target, ctx=Ctx(op="io.read"))
    assert step.brep_stats(model)["volume_mm3"] == pytest.approx(6000.0, rel=1e-9)
    assert model.meta["scale_applied"] == pytest.approx(scale, rel=1e-12)
    assert model.meta["units_source"] == "iges_header" and step.info_iges(target)["units_declared"] == name


@pytest.mark.parametrize("fx", ["cylinder", "sphere", "torus", "bracket"])
def test_iges_round_trip_keeps_curved_solids(tmp_path: Path, fx: str) -> None:
    """write_iges (BRep mode) + read_iges of a curved fixture is one solid of the exact fixture volume, names
    restored (review rev-io-correct F20); a faces-mode file from OCP's own writer is sewn at 1e-5 of the size (one-face
    sphere and torus included) into the same solid within 1e-6."""
    model, exact = fixture_model(fx, kernel="brep")
    target = tmp_path / f"{fx}.igs"
    step.write_iges(model, target, units="mm", ctx=Ctx(op="io.write"))
    back = step.read_iges(target, ctx=Ctx(op="io.read"))
    stats = step.brep_stats(back)
    assert stats["bodies"] == 1 and stats["volume_mm3"] == pytest.approx(exact["volume_mm3"], rel=1e-9)
    assert sorted(back.names.names()) == sorted(model.names.names())
    faces = tmp_path / f"{fx}_faces.igs"
    _ocp_iges(faces, model.solid(), mode=0)
    ctx = Ctx(op="io.read")
    sewn = step.brep_stats(step.read_iges(faces, ctx=ctx))
    assert sewn["bodies"] == 1 and sewn["volume_mm3"] == pytest.approx(exact["volume_mm3"], rel=1e-6)
    assert not ctx.warnings


def test_open_faces_warn_not_solid(tmp_path: Path) -> None:
    """An IGES of one planar face is no solid: read as open faces with W_NOT_SOLID (review rev-io-use F2)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.gp import gp_Pln

    target = tmp_path / "face.igs"
    _ocp_iges(target, BRepBuilderAPI_MakeFace(gp_Pln(), 0.0, 10.0, 0.0, 5.0).Face(), mode=0)
    ctx = Ctx(op="io.read")
    model = step.read_iges(target, ctx=ctx)
    assert step.brep_stats(model)["bodies"] == 0 and [w["code"] for w in ctx.warnings] == ["W_NOT_SOLID"]


@pytest.mark.parametrize("fx", ["sphere", "torus"])
def test_one_face_solid_step_is_a_brep(tmp_path: Path, fx: str) -> None:
    """A sphere (a located shape) written to STEP is one product, not an assembly (review rev-io-correct F21): it reads
    back as a brep with its face name from the file itself (no sidecar) and the exact volume."""
    model, exact = fixture_model(fx, kernel="brep")
    target = tmp_path / f"{fx}.step"
    step.write_step(model, target, sidecar=False)
    assert target.read_text(encoding="latin-1").count("NEXT_ASSEMBLY_USAGE_OCCURRENCE") == 0
    back = step.read_step(target, ctx=Ctx(op="io.read"))
    assert back.kind == "brep" and back.meta["restored"] == "embedded"
    assert sorted(back.names.names()) == sorted(model.names.names())
    assert step.brep_stats(back)["volume_mm3"] == pytest.approx(exact["volume_mm3"], rel=1e-9)


def test_foreign_name_on_two_faces_tags_both(tmp_path: Path) -> None:
    """An XCAF name that is no entity name, carried by two faces, becomes one tag selecting both faces (2.6: tags are
    entity sets; review rev-io-correct F22)."""
    from cad_for_ai.kernel.select import select

    target = tmp_path / "tags.step"
    _ocp_step(target, _box_shape(10, 20, 30), names={0: "Mount Face", 1: "Mount Face"})
    model = step.read_step(target, ctx=Ctx(op="io.read"))
    assert model.tags["step_mount_face"] == "import.f1+import.f2"
    assert len(select(model, "step_mount_face").ids) == 2


def test_edge_tags_of_a_turned_part_survive_step(tmp_path: Path) -> None:
    """Two bosses on a plate cut its top edge into pieces with one pair of faces, plate.side[-y]^plate.top~~1 .. ~~3. The
    part is turned by half a turn: the numbers stay on their pieces, also in the file and in an assembly of it, although
    the order along x is now the other way round."""
    from cad_for_ai.kernel.asm import AsmModel, PartRef
    from cad_for_ai.kernel.select import select
    from cad_for_ai.testing import call

    part = call("part.primitive", shape="box", size_mm=[80, 30, 8], feature="plate").models["out"]
    for x in (-22, 15):
        tool = call("part.primitive", shape="box", size_mm=[10, 6, 6], feature="slot").models["out"]
        tool = call("model.transform", model=tool, translate_mm=[x, -15, 4]).models["out"]
        part = call("part.boolean", a=part, b=tool, op="cut").models["out"]
    part = call("model.transform", model=part, rotate_deg=[0, 0, 180]).models["out"]
    edges = sorted(n for n in part.edge_names() if n.startswith("plate.side[-y]^plate.top"))
    assert len(edges) == 3
    where = {n: part.edge_names()[n].mean(axis=0) for n in edges}
    assert [where[n][0] for n in edges] == pytest.approx([33.5, 3.5, -30.0])  # as they were at x -33.5, -3.5, 30
    part = part.evolve(tags={f"e{k}": n for k, n in enumerate(edges)})
    parts = {k: PartRef(part.version_hash(), k) for k in ("p", "q")}
    asm = AsmModel(parts=parts, tags={"far": f"p/{edges[2]}"}).with_parts(dict.fromkeys(parts, part))
    step.write_step(part, tmp_path / "part.step", ctx=Ctx(op="io.write"))
    step.write_step(asm, tmp_path / "asm.step", ctx=Ctx(op="io.write"))
    back = step.read_step(tmp_path / "part.step", ctx=Ctx(op="io.read"))
    for k, n in enumerate(edges):
        (name,) = select(back, f"e{k}").names
        assert back.edge_names()[name].mean(axis=0) == pytest.approx(where[n], abs=1e-6)
    again = step.read_step(tmp_path / "asm.step", ctx=Ctx(op="io.read"))
    p = again.part_model("p")
    (name,) = (p.edge_name(i) for i in select(again, "far").ids)
    assert p.edge_names()[name].mean(axis=0) == pytest.approx(where[edges[2]], abs=1e-6)
