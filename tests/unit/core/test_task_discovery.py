"""Search with ordinary user requests across operations, without preloading schemas."""

from cad_for_ai.core.registry import Registry


def test_find_user_intent(tmp_path):
    registry = Registry(plugins=False, cache_dir=tmp_path)
    for task, op in [
        ("How heavy is this part in PLA?", "measure.mass"),
        ("import a STEP file", "io.read"),
        ("open an STL model", "io.read"),
        ("find thin walls before 3D printing", "measure.thickness"),
        ("clearance between two moving parts", "asm.interference"),
        ("assembly collision throughout travel", "asm.sweep"),
        ("compare model revisions", "model.diff"),
        ("ISO H7 g6 clearance fit", "fit.iso286"),
        ("will this bracket flex under load?", "fe.voxel_static"),
        ("tolerance stack up", "fit.stackup"),
        ("turn a sketch into a solid", "part.extrude"),
        ("flat pattern DXF", "sheet.unfold"),
        ("laser kerf compensation", "draw.kerf"),
        ("CNC machinability", "check.cnc"),
        ("check 3D printability", "check.fdm"),
        ("generate a screw", "std.screw"),
        ("thermal expansion", "calc.thermal_expansion"),
        ("shaft press fit", "calc.press_fit"),
        ("compare G-code files", "gcode.compare"),
        ("center of gravity", "measure.mass"),
        ("M6 tap drill", "std.hole_spec"),
        ("step to stl conversion", "io.write"),
        ("lid hits the base when it opens", "asm.sweep"),
        ("mass of an aluminium housing", "measure.mass"),
        ("root sum of squares tolerance analysis", "fit.stackup"),
        ("undercut relative to mold pull direction", "check.molding"),
        ("manufacturing sign-off with missing evidence", "report.card"),
        ("Wandstärke prüfen", "measure.thickness"),
        ("Schwerpunkt und Gewicht", "measure.mass"),
        ("épaisseur de paroi", "measure.thickness"),
        ("centre de gravité", "measure.mass"),
        ("товщина стінки", "measure.thickness"),
        ("маса деталі", "measure.mass"),
        ("ланцюг допусків", "fit.stackup"),
        ("експорт STL", "io.write"),
        ("імпорт STEP", "io.read"),
        ("нарізати модель", "slice.run"),
        ("create box", "mesh.primitive"),
        ("make a box", "mesh.primitive"),
        ("through hole", "part.hole"),
        ("circular spacer with through hole", "part.hole"),
        ("missing material", "gcode.fill"),
        ("show worst collision in viewer", "viewer.focus"),
    ]:
        hits = registry.find(task, limit=3)
        assert all(hit.stability != "planned" for hit in hits)
        names = [hit.name for hit in hits]
        assert op in names, (task, names)
