"""Entity names, the name table and fingerprint re-matching (sections 2.6 and 4.10.2).

Re-matching expectations are closed forms on the bracket of section 4.15 (a 60 x 40 x 8 plate on z 0..8 centred
in x and y, a d10 hole at x = 15, r2 blends on the vertical edges): L = sqrt(60^2 + 40^2 + 8^2) = 72.553 mm.
- Hole wall: cylinder r 5, area 2 pi r h = 80 pi, centroid (15, 0, 4); moved 5 mm -> c_pos = 5 / L = 0.0689,
  confidence 1 - 0.4 c_pos = 0.972.
- Blend at the (+x, +y) corner: quarter cylinder of radius r, area (pi / 2) r h, centroid
  (30 - r + 2 r / pi, 20 - r + 2 r / pi, 4) (arc centroid at 2 sqrt(2) r / pi from the axis along the bisector);
  r 2 -> 3: c_area = c_rad = 1/3, c_pos = sqrt(2) (1 - 2 / pi) / L = 0.0071, confidence 0.864.
"""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.names import (
    REMATCH_WEIGHTS,
    Fingerprint,
    Name,
    NameTable,
    edge_name,
    fingerprint_cost,
    rematch,
    sort_names,
)

L_BRACKET = math.sqrt(60**2 + 40**2 + 8**2)


@pytest.mark.parametrize(
    ("text", "parts"),
    [
        ("plate.end", ("plate", "end", None, None)),
        ("plate.side[n]", ("plate", "side", "n", None)),
        ("hole.wall[0]~2", ("hole", "wall", "0", 2)),
        ("pat.side[+x,2]", ("pat", "side", "+x,2", None)),
        ("round.blend[plate.side[e]^plate.side[n]]", ("round", "blend", "plate.side[e]^plate.side[n]", None)),
        ("import.f12", ("import", "f12", None, None)),
        ("sculpt.part[body]~10", ("sculpt", "part", "body", 10)),
    ],
)
def test_name_parse_and_str_round_trip(text: str, parts: tuple) -> None:
    name = Name.parse(text)
    assert (name.feature, name.role, name.key, name.split) == parts
    assert str(name) == text
    assert Name(*parts) == name


@pytest.mark.parametrize(
    ("text", "col"),
    [
        ("Plate.end", 1),
        ("plate", 6),
        ("plate.", 7),
        ("plate.End", 7),
        ("plate.end[n", 10),
        ("plate.end[]", 11),
        ("plate.end~0", 11),
        ("plate.end~~2", 11),
        ("plate.end~1x", 12),
        ("plate.end x", 10),
    ],
)
def test_name_parse_errors_report_the_column(text: str, col: int) -> None:
    with pytest.raises(CadError) as info:
        Name.parse(text)
    assert info.value.code == "E_REF_SYNTAX"
    assert f"column {col}" in info.value.msg


def test_name_fields_are_validated() -> None:
    with pytest.raises(CadError):
        Name("Plate", "end")
    with pytest.raises(CadError):
        Name("plate", "end", split=0)
    assert Name("plate", "end", split=3).base == Name("plate", "end")


def test_edge_names_are_sorted_byte_wise() -> None:
    assert edge_name(["plate.side[n]", "plate.side[e]"]) == "plate.side[e]^plate.side[n]"
    assert edge_name(["plate.side[e]", "plate.side[n]"]) == "plate.side[e]^plate.side[n]"
    assert edge_name(["plate.end", "hole.wall[0]"]) == "hole.wall[0]^plate.end"
    # "+" (0x2b) sorts before "-" (0x2d); "[" (0x5b) before "_" (0x5f)
    assert edge_name(["box.side[-x]", "box.side[+x]"]) == "box.side[+x]^box.side[-x]"
    assert sort_names(["plate.side_2[n]", "plate.side[n]"]) == ["plate.side[n]", "plate.side_2[n]"]


def test_seam_free_and_numbered_edges() -> None:
    assert edge_name(["hole.wall[0]", "hole.wall[0]"]) == "hole.wall[0]^hole.wall[0]"
    assert edge_name(["sheet.face"], free=True) == "sheet.face^free"
    assert edge_name(["plate.end", "hole.wall[0]"], k=2) == "hole.wall[0]^plate.end~~2"
    assert edge_name(["plate.end", "hole.wall[0]", "hole.wall[0]"]) == "hole.wall[0]^hole.wall[0]^plate.end"
    with pytest.raises(ValueError):
        edge_name([])
    with pytest.raises(ValueError):
        edge_name(["a.b"], k=0)
    with pytest.raises(TypeError):
        edge_name("a.b")


def test_name_table_lookups() -> None:
    t = NameTable()
    t.add("plate.end~1", [1])
    t.add(Name("plate", "end", split=2), [2])
    t.add("hole.wall[0]", [3, 4], material=1)
    assert t.names() == ["hole.wall[0]", "plate.end~1", "plate.end~2"]
    assert t.ids("plate.end") == [1, 2]  # bare name -> every ~k piece
    assert t.ids("plate.end~2") == [2]
    assert t.ids("hole.wall[0]") == [3, 4]
    assert t.ids("hole.wall[1]") == []
    assert t.name(3) == "hole.wall[0]"
    assert t.name(9) is None
    assert t.material(4) == 1
    assert t.material(1) is None
    assert t.next_label() == 5
    assert "plate.end" in t
    assert "plate.top" not in t
    assert NameTable().next_label() == 1


def test_name_table_rename_offset_merge() -> None:
    a = NameTable({1: "box.top", 2: "box.bottom"})
    a.add("box.lid", [2])  # renaming an id moves it
    assert a.name(2) == "box.lid"
    assert a.ids("box.bottom") == []
    b = NameTable({1: "cyl.wall", 2: "cyl.top"})
    with pytest.raises(ValueError):
        a.merge(b)  # colliding ids must be offset first
    merged = a.merge(b.offset(a.next_label() - 1))
    assert merged.items() == [(1, "box.top"), (2, "box.lid"), (3, "cyl.wall"), (4, "cyl.top")]
    # the same name in both keeps the ids of both
    c = NameTable({7: "box.top"})
    assert a.merge(c).ids("box.top") == [1, 7]
    assert a.remap({1: 5, 2: 0}).items() == [(5, "box.top")]
    assert a.subset([2]).items() == [(2, "box.lid")]


def test_name_table_json_round_trip_and_edges() -> None:
    t = NameTable({3: "plate.end", 1: "plate.top", 2: "plate.end"}, materials={1: 0})
    t.add_edge("sheet1.edge[tip]", [4])
    d = t.to_json()
    assert d == {
        "faces": {"plate.end": [2, 3], "plate.top": [1]},
        "materials": {"1": 0},
        "edges": {"sheet1.edge[tip]": [4]},
    }
    back = NameTable.from_json(d)
    assert back == t
    assert back.edge_name(4) == "sheet1.edge[tip]"
    assert back.edge_ids("sheet1.edge[tip]") == [4]
    assert NameTable.from_json(NameTable().to_json()) == NameTable()
    assert t.features() == ["plate"]
    copy = t.copy()
    copy.add("plate.bottom", [9])
    assert t.name(9) is None


def test_name_table_rejects_bad_names_and_ids() -> None:
    t = NameTable()
    with pytest.raises(CadError):
        t.add("Plate.top", [1])
    with pytest.raises(ValueError):
        t.add("plate.top", [-1])
    with pytest.raises(TypeError):
        t.add("plate.top", [True])


def _hole(x: float) -> Fingerprint:
    return Fingerprint("cyl", 80 * math.pi, (x, 0.0, 4.0), (0.0, 0.0, 1.0), "axis", 5.0)


def _blend(r: float, sx: int = 1, sy: int = 1) -> Fingerprint:
    c = 2 * r / math.pi
    return Fingerprint(
        "cyl", math.pi / 2 * r * 8, (sx * (30 - r + c), sy * (20 - r + c), 4.0), (0.0, 0.0, -1.0), "axis", r
    )


def _plane(n: tuple[float, float, float], c: tuple[float, float, float], area: float) -> Fingerprint:
    return Fingerprint("plane", area, c, n, "normal", None)


def test_rematch_confidences_of_the_worked_examples() -> None:
    # hole moved from x 15 to 20: c_pos = 5 / L
    moved = 1 - REMATCH_WEIGHTS["pos"] * 5 / L_BRACKET
    assert moved == pytest.approx(0.972, abs=1e-3)
    assert 1 - fingerprint_cost(_hole(15), _hole(20), L_BRACKET) == pytest.approx(moved, rel=1e-12)
    # blend r2 -> r3 (axis sign is irrelevant for axes)
    c_pos = math.sqrt(2) * (1 - 2 / math.pi) / L_BRACKET
    assert c_pos == pytest.approx(0.0071, abs=5e-5)
    blend = 1 - (0.4 * c_pos + 0.3 / 3 + 0.1 / 3)
    assert blend == pytest.approx(0.864, abs=1e-3)
    assert 1 - fingerprint_cost(_blend(2), _blend(3), L_BRACKET) == pytest.approx(blend, rel=1e-12)
    # an unchanged face has confidence 1
    assert fingerprint_cost(_hole(15), _hole(15), L_BRACKET) == 0.0


def test_rematch_rebinds_only_confident_pairs() -> None:
    old = [
        ("plate.top", _plane((0, 0, 1), (0, 0, 8), 2400.0)),
        ("plate.bottom", _plane((0, 0, -1), (0, 0, 0), 2400.0)),
        ("hole.wall[0]", _hole(15)),
        ("round.blend[a]", _blend(2, 1, 1)),
        ("round.blend[b]", _blend(2, -1, 1)),
    ]
    new = [
        (10, _blend(3, -1, 1)),
        (11, _plane((0, 0, -1), (0, 0, 0), 2400.0)),
        (12, _hole(20)),
        (13, _plane((0, 0, 1), (0, 0, 8), 2400.0)),
        (14, _blend(3, 1, 1)),
    ]
    got = rematch(old, new, size_mm=L_BRACKET)
    assert set(got) == {"plate.top", "plate.bottom", "hole.wall[0]"}
    assert got["plate.top"] == ([13], 1.0)
    assert got["plate.bottom"] == ([11], 1.0)
    assert got["hole.wall[0]"][0] == [12]
    assert got["hole.wall[0]"][1] == pytest.approx(0.972, abs=1e-3)
    # with a lower threshold the blends rebind to the right corners
    low = rematch(old, new, size_mm=L_BRACKET, min_confidence=0.8)
    assert low["round.blend[a]"][0] == [14]
    assert low["round.blend[b]"][0] == [10]
    assert low["round.blend[a]"][1] == pytest.approx(0.864, abs=1e-3)


def test_rematch_never_pairs_different_types_and_handles_split_names() -> None:
    old = [("a.f", _plane((0, 0, 1), (0, 0, 0), 100.0))]
    new = [(0, Fingerprint("cyl", 100.0, (0, 0, 0), (0, 0, 1), "axis", 5.0))]
    assert rematch(old, new, size_mm=10.0) == {}
    assert rematch([], new, size_mm=10.0) == {}
    # a name listed twice (two pieces) collects both new ids
    old2 = [("a.f", _plane((0, 0, 1), (0, 0, 0), 50.0)), ("a.f", _plane((0, 0, 1), (10, 0, 0), 50.0))]
    new2 = [(5, _plane((0, 0, 1), (10, 0, 0), 50.0)), (4, _plane((0, 0, 1), (0, 0, 0), 50.0))]
    assert rematch(old2, new2, size_mm=100.0) == {"a.f": ([4, 5], 1.0)}


def test_plane_normal_cost_uses_the_sign() -> None:
    up = _plane((0, 0, 1), (0, 0, 0), 10.0)
    down = _plane((0, 0, -1), (0, 0, 0), 10.0)
    assert fingerprint_cost(up, down, 10.0) == pytest.approx(0.2)  # (1 - (-1)) / 2 x 0.2
    assert fingerprint_cost(_hole(0), Fingerprint("cyl", 80 * math.pi, (0, 0, 4), (0, 0, -1), "axis", 5.0), 1.0) == 0


def test_fingerprint_dict_round_trip() -> None:
    fp = _blend(2)
    assert Fingerprint.from_dict(fp.to_dict()) == fp


def test_the_table_remembers_the_turn_of_its_model() -> None:
    """Edges and vertices that join the same faces are numbered by where they were before the moves since the last edit:
    place() turns a point back, through several moves and a mirror; a full turn leaves nothing to remember.
    Copies, subsets and the stored form keep it; a table without a turn is stored as before."""
    names = NameTable({1: "b.top", 2: "b.side[+x]"})
    quarter = [[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]
    turned = names.turned(quarter)
    assert names.turn is None and "turn" not in names.to_json()
    assert turned.place((0.0, 7.0, 3.0)) == pytest.approx((7.0, 0.0, 3.0))  # (7, 0, 3) went to (0, 7, 3)
    twice = turned.turned([[-2.0, 0.0, 0.0], [0.0, 2.0, 0.0], [0.0, 0.0, 2.0]])  # mirrored in x, twice as large
    assert twice.place((0.0, 14.0, 6.0)) == pytest.approx((14.0, 0.0, 6.0))  # a scale changes no order
    back = turned
    for _ in range(3):
        back = back.turned(quarter)
    assert back.turn is None and back == names
    for copy in (turned.copy(), turned.offset(5), turned.subset([1]), NameTable.from_json(turned.to_json())):
        assert copy.turn == turned.turn
    assert NameTable.from_json(turned.to_json()) == turned != names
    with pytest.raises(ValueError, match="3x3"):
        NameTable(turn=[1.0, 0.0])
