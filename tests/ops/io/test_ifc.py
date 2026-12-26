"""An element remains placed relative to the building and storey it belongs to."""

from pathlib import Path

import numpy as np
import pytest

from cad_for_ai.testing import call, envelope

pytest.importorskip("ifcopenshell")

WALL = (Path(__file__).resolve().parents[2] / "data/io/ifc_wall.ifc").read_text(encoding="utf-8")


def store(ws, text):
    (ws.root / "model.ifc").write_text(text, encoding="utf-8")
    return "model.ifc"


def test_import(ws):
    path = store(ws, WALL)
    r = call("io.ifc", path=path)
    assert r.data["elements"] == r.data["storeys"] == 1
    assert r.data["volume_mm3"] == pytest.approx(5e8)
    assert r.data["skipped"]["rows"] == []
    key, kind, guid, name, floor, tris, volume = r.data["parts"]["rows"][0]
    assert name == "Wall 1000 x 200 x 2500"
    assert kind == "IfcWall" and floor == "Ground floor" and tris == 12 and volume == pytest.approx(5e8)
    assert r.models["out"].part_model(key).meta["ifc_id"] == guid
    other = call("io.read", path=path)
    assert other.data["kind"] == "asm" and other.data["format"] == "ifc"
    assert np.asarray(other.models["out"].bbox()) == pytest.approx(np.array([[0, 0, 0], [1000, 200, 2500]]))
    override = envelope("io.ifc", path=path, units="cm")
    assert override["data"]["volume_mm3"] == pytest.approx(5e11)
    assert any(w["code"] == "W_UNITS_ASSUMED" for w in override["warn"])
    assert envelope("io.ifc", path=path, units="unknown")["error"]["code"] == "E_PARAM_RANGE"


def test_placement(ws):
    text = WALL.replace(
        "#41=IFCLOCALPLACEMENT(#31,#12);",
        """#42=IFCCARTESIANPOINT((150.,300.,4500.));
#43=IFCAXIS2PLACEMENT3D(#42,#9,#10);
#41=IFCLOCALPLACEMENT(#31,#43);""",
    )
    path = store(ws, text)
    asm = call("io.ifc", path=path).models["out"]
    assert np.asarray(asm.bbox()) == pytest.approx(np.array([[150, 300, 4500], [1150, 500, 7000]]))
    assert np.asarray(asm.part_model("wall_60").bbox()) == pytest.approx(np.array([[0, 0, 0], [1000, 200, 2500]]))
    assert asm.placements["wall_60"][:3, 3] == pytest.approx([150, 300, 4500])
    small = call("arch.scale_for_print", model=asm, scale_ratio=0.01, min_wall_mm=2.4)
    assert small.data["min_wall_mm"] == pytest.approx(2.4)
    assert np.asarray(small.models["out"].bbox()) == pytest.approx(np.array([[1.5, 2.8, 45], [11.5, 5.2, 70]]))


def test_partial_is_visible(ws):
    text = WALL.replace(
        "#80=IFCREL",
        """#75=IFCWALL('2cT5ewbiv5ROA6XdjIyQhD',$,'Missing body',$,$,#61,$,$,.STANDARD.);
#80=IFCREL""",
    )
    r = envelope("io.ifc", path=store(ws, text))
    assert r["ok"] and r["verdict"] == "incomplete"
    assert r["data"]["elements"] == 1 and r["data"]["skipped"]["rows"][0][0] == "wall_75"
    assert any(w["code"] == "W_ATTRIBUTES_LOST" for w in r["warn"])


def test_invalid_ifc(ws):
    assert envelope("io.ifc", path=store(ws, "not an IFC file"))["error"]["code"] == "E_MODEL_LOAD"
    assert envelope("io.ifc", path="missing.ifc")["error"]["code"] == "E_REF_NOT_FOUND"


# --- elements of several bodies ----------------------------------------------------------------------------------------


BOX = ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))
INWARDS = range(6)


class Building:
    """The bundled file with other elements in place of its wall, written line by line. Sizes in mm."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def add(self, text: str) -> str:
        self.lines.append(f"#{len(self.lines) + 100}={text};")
        return f"#{len(self.lines) + 99}"

    def point(self, p) -> str:
        return self.add(f"IFCCARTESIANPOINT(({','.join(repr(float(c)) for c in p)}))")

    def axes(self, at) -> str:
        return self.add(f"IFCAXIS2PLACEMENT3D({self.point(at)},#9,#10)")

    def box(self, size, at=(0, 0, 0)) -> str:
        """An extruded rectangle with its lowest corner at `at`."""
        x, y, z = size
        middle = self.add(f"IFCAXIS2PLACEMENT2D({self.point((x / 2, y / 2))},$)")
        outline = self.add(f"IFCRECTANGLEPROFILEDEF(.AREA.,$,{middle},{float(x)},{float(y)})")
        return self.add(f"IFCEXTRUDEDAREASOLID({outline},{self.axes(at)},#9,{float(z)})")

    def faces(self, size, at=(0, 0, 0), turned=()) -> str:
        """The same box, written face by face; `turned`: those that point inwards."""
        corners = [self.point(np.add(at, np.multiply(size, c))) for c in np.ndindex(2, 2, 2)]
        out = []
        for k, face in enumerate(BOX):
            loop = self.add(f"IFCPOLYLOOP(({','.join(corners[i] for i in face[:: -1 if k in turned else 1])}))")
            out.append(self.add(f"IFCFACE(({self.add(f'IFCFACEOUTERBOUND({loop},.T.)')}))"))
        return self.add(f"IFCFACETEDBREP({self.add(f'IFCCLOSEDSHELL(({chr(44).join(out)}))')})")

    def face_set(self, size, inside_out=False) -> str:
        """The same box as a list of triangles."""
        points = ",".join(f"({x},{y},{z})" for x, y, z in np.multiply(np.array(list(np.ndindex(2, 2, 2)), float), size))
        tris = [t for a, b, c, d in BOX for t in ((a, b, c), (a, c, d))]
        rows = ",".join(f"({a + 1},{b + 1},{c + 1})" for a, b, c in (t[:: -1 if inside_out else 1] for t in tris))
        return self.add(f"IFCTRIANGULATEDFACESET({self.add(f'IFCCARTESIANPOINTLIST3D(({points}))')},$,.T.,({rows}),$)")

    def shape(self, items) -> str:
        return self.add(f"IFCSHAPEREPRESENTATION(#13,'Body','SolidModel',({','.join(items)}))")

    def part(self, *items) -> str:
        return self.add(f"IFCREPRESENTATIONMAP(#12,{self.shape(items)})")

    def copy(self, part, mirror="", at=(0, 0, 0)) -> str:
        """A copy of a part, mirrored in the directions that `mirror` names."""
        x, y = (self.add(f"IFCDIRECTION(({v}))") for v in ("-1.,0.,0." if "x" in mirror else "1.,0.,0.", "0.,1.,0."))
        if "y" in mirror:
            y = self.add("IFCDIRECTION((0.,-1.,0.))")
        operator = self.add(f"IFCCARTESIANTRANSFORMATIONOPERATOR3D({x},{y},{self.point(at)},1.,#9)")
        return self.add(f"IFCMAPPEDITEM({part},{operator})")

    def element(self, name, *items, at=(0, 0, 0)) -> None:
        shape = self.add(f"IFCPRODUCTDEFINITIONSHAPE($,$,({self.shape(items)}))")
        place = self.add(f"IFCLOCALPLACEMENT(#41,{self.axes(at)})")
        guid = f"'{len(self.lines):022d}'"
        self.add(f"IFCFURNISHINGELEMENT({guid},$,'{name}',$,$,{place},{shape},$)")

    def read(self, ws, schema="IFC4") -> tuple[dict, object]:
        """(the reply of io.ifc, its model); io.read says the same about the file."""
        head, rest = WALL.split("#60=")[0], "ENDSEC;\nEND-ISO-10303-21;\n"
        path = store(ws, head.replace("'IFC4'", f"'{schema}'") + "\n".join([*self.lines, rest]))
        env = envelope("io.ifc", path=path, save_as="building")
        assert env["ok"], env.get("error")
        other = envelope("io.read", path=path)
        assert other["data"]["volume_mm3"] == pytest.approx(env["data"]["volume_mm3"])
        assert faulty(other) == faulty(env)
        return env, call("io.ifc", path=path).models["out"]


def faulty(env: dict) -> list[str]:
    return [w["msg"] for w in env.get("warn", []) if w["code"] == "W_BODIES_FAULTY"]


@pytest.mark.parametrize("schema", ["IFC4", "IFC2X3"])
@pytest.mark.parametrize("way", ["box", "faces"])
def test_a_mirrored_leaf_of_a_double_door_counts(ws, way, schema):
    """A frame of three bars (34080000 mm3) and two leaves of 740 x 40 x 2040 mm, the second a mirrored copy of the first:
    154848000 mm3 in one valid element, its middle at half the width. A mirrored copy is no fault and needs no warning."""
    door = Building()
    frame = [
        door.box((60, 100, 2100)),
        door.box((60, 100, 2100), (1540, 0, 0)),
        door.box((1480, 100, 60), (60, 0, 2040)),
    ]
    leaf = door.part(getattr(door, way)((740, 40, 2040)))
    door.element("double door", *frame, door.copy(leaf, at=(60, 30, 0)), door.copy(leaf, "x", at=(1540, 30, 0)))
    env, asm = door.read(ws, schema)
    assert env["data"]["elements"] == 1 and env["data"]["skipped"]["rows"] == [] and "warn" not in env
    assert env["data"]["volume_mm3"] == env["data"]["parts"]["rows"][0][-1] == pytest.approx(154848000)
    mass = call("measure.mass", model="building", density_g_cm3=1.0).data
    assert mass["mass_g"] == pytest.approx(154848) and mass["com_mm"][0] == pytest.approx(800)
    (name,) = asm.parts
    assert asm.part_model(name).names.names() == [f"{name}.surface"]
    check = call("check.solid", model=asm.part_model(name))
    assert check.verdict == "pass" and check.data["bodies"] == 5


def test_mirrored_copies_are_elements_of_their_own(ws):
    """An angle of two blocks, plain, mirrored in x and in y, and turned by half a turn (mirrored in both): four elements of
    4000000 mm3 with their middle where the mirror puts it, two bodies each, none skipped, no warning."""
    b = Building()
    angle = b.part(b.box((300, 100, 100)), b.box((100, 100, 100), (0, 100, 0)))
    ways = {"": (1, 1), "x": (-1, 1), "y": (1, -1), "xy": (-1, -1)}
    for i, mirror in enumerate(ways):
        b.element(f"angle {mirror}", b.copy(angle, mirror), at=(1000 * i, 0, 0))
    env, asm = b.read(ws)
    assert env["data"]["elements"] == 4 and env["data"]["skipped"]["rows"] == [] and "warn" not in env
    for i, (name, (x, y)) in enumerate(zip(asm.parts, ways.values())):
        mass = call("measure.mass", model=asm.part_model(name), density_g_cm3=1.0).data
        assert mass["volume_mm3"] == pytest.approx(4e6) and mass["com_mm"] == pytest.approx([125 * x, 75 * y, 50])
        assert asm.placements[name][:3, 3] == pytest.approx([1000 * i, 0, 0])
        assert call("check.solid", model=asm.part_model(name)).data["bodies"] == 2


def test_a_body_written_inside_out_is_turned_round_and_named(ws):
    """A cupboard of 1000 x 500 x 2000 mm with a box of 24000000 mm3 beside it whose faces point inwards; the same box alone,
    as a list of triangles; and it in one element with a mirrored copy of a good part, which is not to blame. The warning
    names each element."""
    b = Building()
    b.element("cupboard", b.box((1000, 500, 2000)), b.faces((400, 300, 200), (2000, 0, 0), turned=INWARDS))
    b.element("box", b.face_set((400, 300, 200), inside_out=True), at=(0, 3000, 0))
    good = b.part(b.faces((100, 50, 20)))
    b.element("both", b.copy(good, "x"), b.faces((400, 300, 200), (2000, 0, 0), turned=INWARDS), at=(0, 6000, 0))
    env, asm = b.read(ws)
    volumes = [row[-1] for row in env["data"]["parts"]["rows"]]
    assert volumes == pytest.approx([1.024e9, 2.4e7, 2.41e7]) and env["data"]["skipped"]["rows"] == []
    (msg,) = faulty(env)
    assert msg.startswith("model.ifc: the bodies of 3 elements were put right: ")
    for name in asm.parts:
        assert f"{name}: 1 body is inside out, turned round: 2.4e+07 mm3 at (" in msg
    assert "at (2200, 150, 100); volume 1.024e+09 mm3, the plain sum is 9.76e+08 mm3 (+4.92 %)" in msg


def test_geometry_in_map_coordinates(ws):
    """A wall of 4000 x 240 x 2500 mm whose corners are written in map coordinates, 500 km east and 5400 km north, and one that
    overlaps it by half, both face by face: 2400000000 and 3600000000 mm3, the second with a warning."""
    b, at = Building(), (5e8, 5.4e9, 0)
    size, beside = (4000, 240, 2500), (at[0], at[1] + 5000, 0)
    b.element("wall", b.faces(size, at))
    b.element("two", b.faces(size, beside), b.faces(size, (beside[0] + 2000, beside[1], 0)))
    env, _ = b.read(ws)
    assert [row[-1] for row in env["data"]["parts"]["rows"]] == pytest.approx([2.4e9, 3.6e9], rel=1e-6)
    assert env["data"]["skipped"]["rows"] == []
    (msg,) = faulty(env)
    assert "the bodies of 1 element were put right" in msg and "2 bodies overlap, united: 2.4e+09 + 2.4e+09 mm3" in msg


def test_a_single_face_turned_the_wrong_way(ws):
    """One of the six faces of a box points inwards, in a box and in its mirrored copy; in the third all but one do. All are
    boxes of 24000000 mm3, and the warning says how many triangles did not fit."""
    b = Building()
    b.element("one", b.faces((400, 300, 200), turned=(1,)))
    b.element("copy", b.copy(b.part(b.faces((400, 300, 200), turned=(1,))), "x"))
    b.element("five", b.faces((400, 300, 200), turned=(0, 2, 3, 4, 5)))
    env, asm = b.read(ws)
    assert [row[-1] for row in env["data"]["parts"]["rows"]] == pytest.approx([2.4e7] * 3)
    (msg,) = faulty(env)
    one, copy, five = asm.parts
    words = "2 triangles facing the other way than the rest, turned round"
    assert f"{one}: {words}" in msg and f"{copy}: {words}" in msg and f"{five}: {words}; 1 body is inside out" in msg
    assert all(call("check.solid", model=asm.part_model(name)).verdict == "pass" for name in asm.parts)


@pytest.mark.parametrize("mirror", ["", "x"])
def test_solids_that_the_library_hands_over_inwards(ws, mirror):
    """Blocks and pyramids come from IfcOpenShell with their faces inwards, a hollow block does so when it is mirrored: the
    file is right, so the volumes are too, without a warning."""
    b = Building()
    solids = {
        400 * 300 * 200: b.add(f"IFCCSGSOLID({b.add(f'IFCBLOCK({b.axes((0, 0, 0))},400.,300.,200.)')})"),
        400 * 300 * 200 / 3: b.add(
            f"IFCCSGSOLID({b.add(f'IFCRECTANGULARPYRAMID({b.axes((0, 0, 0))},400.,300.,200.)')})"
        ),
        400 * 300 * 200 - 1e6: b.add(
            f"IFCBOOLEANRESULT(.DIFFERENCE.,{b.box((400, 300, 200))},{b.box((100, 100, 100), (150, 100, 50))})"
        ),
    }
    for solid in solids.values():
        b.element("solid", b.copy(b.part(solid), mirror) if mirror else solid)
        b.element("two", solid, b.copy(b.part(solid), mirror, at=(-1000, 0, 0)))
    env, _ = b.read(ws)
    assert "warn" not in env and env["data"]["skipped"]["rows"] == []
    assert [row[-1] for row in env["data"]["parts"]["rows"]] == pytest.approx([n * v for v in solids for n in (1, 2)])


def test_overlapping_bodies_of_an_element_count_once(ws):
    """Two posts that overlap by half (15000000 of 20000000 mm3), a frame of four bars that overlap in its corners (9500000
    of 10000000), a mirrored insert inside a wall (the wall alone) are united and named; a beam of three plates and two
    blocks with a common face stay as they are."""
    b = Building()
    b.element("posts", b.box((100, 100, 1000)), b.box((100, 100, 1000), (50, 0, 0)))
    bars = [
        ((1000, 50, 50), (0, 0, 0)),
        ((1000, 50, 50), (0, 0, 950)),
        ((50, 50, 1000), (0, 0, 0)),
        ((50, 50, 1000), (950, 0, 0)),
    ]
    b.element("frame", *(b.box(*bar) for bar in bars))
    b.element("wall", b.box((1000, 200, 2500)), b.copy(b.part(b.box((100, 50, 100))), "x", at=(500, 50, 1000)))
    b.element("beam", b.box((200, 10, 3000)), b.box((10, 180, 3000), (95, 10, 0)), b.box((200, 10, 3000), (0, 190, 0)))
    b.element("blocks", b.box((100, 100, 100)), b.box((100, 100, 100), (100, 0, 0)))
    env, asm = b.read(ws)
    volumes = [row[-1] for row in env["data"]["parts"]["rows"]]
    assert volumes == pytest.approx([1.5e7, 9.5e6, 5e8, 1.74e7, 2e6])
    (msg,) = faulty(env)
    posts, frame, wall, *_ = asm.parts
    assert "the bodies of 3 elements were put right" in msg
    assert (
        f"{posts}: 2 bodies overlap, united: 1e+07 + 1e+07 mm3" in msg and f"{frame}: 4 bodies overlap, united" in msg
    )
    assert f"{wall}: 1 body lies in the material of another one" in msg
    pieces = [call("check.solid", model=asm.part_model(name)) for name in asm.parts]
    assert [r.data["bodies"] for r in pieces] == [1, 1, 1, 3, 2] and all(r.verdict == "pass" for r in pieces)


def test_many_faulty_elements_give_one_warning(ws):
    """Of twelve elements with bodies that overlap the warning names the three with the largest difference."""
    b = Building()
    for k in range(1, 13):
        b.element(f"e{k}", b.box((100, 100, 1000)), b.box((100, 100, 1000), (100 - 5 * k, 0, 0)))
    env, asm = b.read(ws)
    assert env["data"]["volume_mm3"] == pytest.approx(sum(2e7 - 5e4 * 1000 * k / 100 for k in range(1, 13)))
    (msg,) = faulty(env)
    assert "the bodies of 12 elements were put right" in msg and msg.endswith("; and 9 more elements")
    names = list(asm.parts)
    assert [n for n in names if f"{n}: " in msg] == names[-3:]
