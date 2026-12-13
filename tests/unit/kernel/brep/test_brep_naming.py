"""B-rep naming acceptance (ARCHITECTURE.md 2.6 and 8.1 "B-rep naming"): history names survive a rebuild, a second
hole changes no name, a split face gets ~1/~2, edge names are byte-wise sorted (27 distinct on the bracket, the seam
named hole.wall[0]^hole.wall[0]), raw indices of another version are stale, and fingerprint re-matching gives the
confidences of 2.6 on the bracket (L = 72.553 mm)."""

from __future__ import annotations

import math
from typing import Any

import pytest

from cad_for_ai.core.errors import CadError

pytestmark = pytest.mark.brep

L_BRACKET = math.sqrt(60**2 + 40**2 + 8**2)  # bbox diagonal of the bracket, 72.553 mm

BRACKET_FACES = {
    "plate.start",
    "plate.end",
    "plate.side[n]",
    "plate.side[e]",
    "plate.side[s]",
    "plate.side[w]",
    "hole.wall[0]",
    "round.blend[plate.side[e]^plate.side[n]]",
    "round.blend[plate.side[e]^plate.side[s]]",
    "round.blend[plate.side[n]^plate.side[w]]",
    "round.blend[plate.side[s]^plate.side[w]]",
}


class FakeCtx:
    """Collects ctx.warn calls (the kernel's only use of a Ctx here)."""

    def __init__(self) -> None:
        self.warnings: list[tuple[str, str]] = []

    def warn(self, code: str, msg: str, **data: Any) -> None:
        self.warnings.append((code, msg))


@pytest.fixture(scope="module")
def bracket() -> Any:
    from cad_for_ai.kernel.fixtures import build_bracket

    return build_bracket()


def _face_names(model: Any) -> set[str]:
    return {model.names.name(i) for i in range(len(model.faces()))}


def _split_operands(edge: str) -> list[str]:
    """The face names of an edge name: split at the '^' outside brackets (a KEY may hold '^')."""
    parts, depth, start = [], 0, 0
    for i, ch in enumerate(edge):
        depth += {"[": 1, "]": -1}.get(ch, 0)
        if ch == "^" and depth == 0:
            parts.append(edge[start:i])
            start = i + 1
    return [*parts, edge[start:]]


def test_bracket_faces_are_named_by_history(bracket: Any) -> None:
    """plate (extrude: start end side[n|e|s|w]), hole (wall[0]), round (blend[<edge name>]) as in 8.4; the hole wall's
    area-weighted centroid is (15, 0, 4) and a blend's is (28 + 4/pi, 18 + 4/pi, 4)."""
    assert _face_names(bracket) == BRACKET_FACES
    wall = bracket.face_props(bracket.names.ids("hole.wall[0]")[0])
    assert wall.type == "cyl" and wall.convex is False
    assert wall.centroid_mm == pytest.approx((15.0, 0.0, 4.0), abs=1e-9)
    assert wall.radius_mm == pytest.approx(5.0, rel=1e-12)
    blend = bracket.face_props(bracket.names.ids("round.blend[plate.side[e]^plate.side[n]]")[0])
    assert blend.convex is True
    assert blend.centroid_mm == pytest.approx((28 + 4 / math.pi, 18 + 4 / math.pi, 4.0), abs=1e-9)
    assert blend.area_mm2 == pytest.approx(8 * math.pi, rel=1e-12)  # quarter cylinder: pi/2 x 2 x 8


def test_bracket_edges_have_27_distinct_sorted_names(bracket: Any) -> None:
    """11 faces and 27 edges (8 + 8 outline edges, 8 vertical, 2 hole circles and the hole wall's seam), every edge
    named by its two faces sorted byte-wise; the seam repeats its face."""
    names = bracket.edge_name_list()
    assert len(bracket.faces()) == 11
    assert len(names) == 27
    assert len(set(names)) == 27 and None not in names
    assert "hole.wall[0]^hole.wall[0]" in names
    assert "hole.wall[0]^plate.end" in names
    for n in names:
        parts = _split_operands(n)
        assert len(parts) == 2 and all(p in BRACKET_FACES for p in parts), n
        assert parts == sorted(parts, key=lambda s: s.encode("utf-8")), n
    assert "plate.end^round.blend[plate.side[e]^plate.side[n]]" in names
    assert sorted(bracket.edge_names()) == sorted(names)  # name -> polyline, as on meshes
    seam = names.index("hole.wall[0]^hole.wall[0]")
    assert bracket.edge_props(seam).length_mm == pytest.approx(8.0, rel=1e-12)
    assert bracket.edge_props(seam).dihedral_deg == 0.0


def test_vertex_names_list_the_seam_face_twice(bracket: Any) -> None:
    """A seam vertex is named by three faces with the seam's face listed twice (2.6)."""
    names = bracket.vertex_names()
    assert "hole.wall[0]^hole.wall[0]^plate.end" in names
    assert "hole.wall[0]^hole.wall[0]^plate.start" in names
    assert len(set(names)) == len(names) == 18


def test_edge_lookup_is_order_insensitive() -> None:
    """On the holed plate (before the fillet) 'plate.side[n]^plate.side[e]' resolves to the edge named
    'plate.side[e]^plate.side[n]'; its four vertical outer edges are edges(parallel=z,convex)."""
    from cad_for_ai.kernel.fixtures import build_bracket
    from cad_for_ai.kernel.select import select

    holed = _holed_plate(build_bracket)
    sel = select(holed, "plate.side[n]^plate.side[e]")
    assert sel.kind == "edge" and sel.names == ("plate.side[e]^plate.side[n]",)
    assert holed.edge_props(sel.ids[0]).midpoint_mm == pytest.approx((30.0, 20.0, 4.0), abs=1e-9)
    vertical = select(holed, "edges(parallel=z,convex)")
    assert sorted(vertical.names) == sorted(
        [
            "plate.side[e]^plate.side[n]",
            "plate.side[e]^plate.side[s]",
            "plate.side[n]^plate.side[w]",
            "plate.side[s]^plate.side[w]",
        ]
    )


def _holed_plate(build_bracket: Any) -> Any:
    """The bracket's plate + hole steps (the input of the fillet)."""
    from build123d import Align, Cylinder, Pos, Rectangle, extrude

    from cad_for_ai.kernel.brep import BrepModel

    bracket = build_bracket()
    plate_shape = extrude(Rectangle(60, 40), 8)

    def plate_roles(i: int, face: Any, origin: Any) -> tuple[str, str | None]:
        from cad_for_ai.kernel.brep import _face_props

        nx, ny, nz = _face_props(face, i, None).normal  # type: ignore[misc]
        if abs(nz) > 0.5:
            return ("end", None) if nz > 0 else ("start", None)
        if abs(nx) >= abs(ny):
            return ("side", "e") if nx > 0 else ("side", "w")
        return ("side", "n") if ny > 0 else ("side", "s")

    plate = BrepModel.from_shape(plate_shape, feature="plate", roles=plate_roles)
    holed = plate_shape - Pos(15, 0, 0) * Cylinder(5, 8, align=(Align.CENTER, Align.CENTER, Align.MIN))
    model = plate.derive(holed, holed._history, feature="hole", roles=lambda i, f, o: ("wall", "0"))
    assert {n for n in _face_names(model)} <= _face_names(bracket) | {"plate.side[e]"}
    return model


def test_rebuild_with_moved_hole_and_larger_fillet_keeps_every_name(bracket: Any) -> None:
    """Hole x 15 -> 20 and fillet r2 -> r3: the face, edge and vertex names are unchanged; hole.wall[0] now sits at
    x = 20 and the blends have r = 3 (area pi/2 x 3 x 8 = 12 pi)."""
    from cad_for_ai.kernel.fixtures import build_bracket

    moved = build_bracket(hole_x_mm=20.0, fillet_mm=3.0)
    assert _face_names(moved) == _face_names(bracket)
    assert set(moved.edge_names()) == set(bracket.edge_names())
    assert set(moved.vertex_names()) == set(bracket.vertex_names())
    wall = moved.face_props(moved.names.ids("hole.wall[0]")[0])
    assert wall.centroid_mm == pytest.approx((20.0, 0.0, 4.0), abs=1e-9)
    blend = moved.face_props(moved.names.ids("round.blend[plate.side[s]^plate.side[w]]")[0])
    assert blend.radius_mm == pytest.approx(3.0, rel=1e-12)
    assert blend.area_mm2 == pytest.approx(12 * math.pi, rel=1e-12)


def test_second_hole_changes_no_existing_name(bracket: Any) -> None:
    """Cutting a second d10 hole at x = -15 adds hole2.wall[0] and keeps every face and edge name of the bracket
    (plate.end and plate.start are modified, not renamed)."""
    from build123d import Align, Cylinder, Pos

    shape = bracket.b3d() - Pos(-15, 0, 0) * Cylinder(5, 8, align=(Align.CENTER, Align.CENTER, Align.MIN))
    two = bracket.derive(shape, shape._history, feature="hole2", roles=lambda i, f, o: ("wall", "0"))
    assert _face_names(two) == _face_names(bracket) | {"hole2.wall[0]"}
    old_edges = set(bracket.edge_names())
    assert old_edges <= set(two.edge_names())
    assert set(two.edge_names()) - old_edges == {
        "hole2.wall[0]^hole2.wall[0]",
        "hole2.wall[0]^plate.end",
        "hole2.wall[0]^plate.start",
    }
    end = two.face_props(two.names.ids("plate.end")[0])
    assert end.area_mm2 == pytest.approx(2384 - 21 * math.pi - 25 * math.pi, rel=1e-12)


def test_pocket_splitting_plate_end_numbers_the_pieces(bracket: Any) -> None:
    """A 6 mm slot across the plate at x = -10 (2 deep) splits plate.end into plate.end~1 (x < -13, centroid first)
    and plate.end~2; the bare name selects both pieces and a singular selector on it is ambiguous."""
    from build123d import Box, Pos

    from cad_for_ai.kernel.select import select

    def pocket_roles(i: int, face: Any, origin: Any) -> tuple[str, str | None]:
        from cad_for_ai.kernel.brep import _face_props

        n = _face_props(face, i, None).normal
        return ("floor", None) if n is not None and n[2] > 0.5 else ("wall", None)

    shape = bracket.b3d() - Pos(-10, 0, 8) * Box(6, 50, 4)
    pocketed = bracket.derive(shape, shape._history, feature="pocket", roles=pocket_roles)
    names = _face_names(pocketed)
    assert "plate.end" not in names
    assert {"plate.end~1", "plate.end~2", "pocket.floor", "pocket.wall~1", "pocket.wall~2"} <= names
    first = pocketed.face_props(pocketed.names.ids("plate.end~1")[0])
    second = pocketed.face_props(pocketed.names.ids("plate.end~2")[0])
    assert first.centroid_mm[0] < -13 < -7 < second.centroid_mm[0]
    # left piece: 17 x 40 minus the two r2 corners: 680 - 2 (4 - pi)
    assert first.area_mm2 == pytest.approx(17 * 40 - 2 * (4 - math.pi), rel=1e-12)
    both = select(pocketed, "plate.end")
    assert sorted(both.names) == ["plate.end~1", "plate.end~2"]
    with pytest.raises(CadError) as err:
        select(pocketed, "plate.end", one=True)
    assert err.value.code == "E_REF_AMBIGUOUS" and len(err.value.candidates) == 2
    with pytest.raises(CadError) as err:
        select(pocketed, "face(of=plate,normal=+z)")
    assert err.value.code == "E_REF_AMBIGUOUS"
    assert {row["ref"] for row in err.value.candidates} == {"plate.end~1", "plate.end~2"}


def test_raw_index_of_another_version_is_stale(bracket: Any) -> None:
    """face:17@<other hash> raises E_REF_STALE; a raw index of the current version resolves and warns
    W_REF_UNSTABLE."""
    from cad_for_ai.kernel.select import select

    current = bracket.version_hash()[:8]
    other = "0" * 8 if current != "0" * 8 else "1" * 8
    with pytest.raises(CadError) as err:
        select(bracket, f"face:17@{other}")
    assert err.value.code == "E_REF_STALE"
    ctx = FakeCtx()
    sel = select(bracket, f"face:3@{current}", ctx=ctx)  # type: ignore[arg-type]
    assert sel.ids == (3,) and sel.names == (bracket.names.name(3),)
    assert [c for c, _m in ctx.warnings] == ["W_REF_UNSTABLE"]


def test_rematch_confidences_on_the_bracket(bracket: Any) -> None:
    """2.6 worked examples (L = sqrt(60^2 + 40^2 + 8^2) = 72.553): the hole wall moved by 5 mm has c_pos = 5 / L =
    0.0689 and confidence 1 - 0.4 c_pos = 0.972; a blend going from r2 to r3 has c_area = c_rad = 1/3 and
    c_pos = 0.0071 (the blend centroid moves from (28 + 4/pi, 18 + 4/pi) to (27 + 6/pi, 17 + 6/pi): by
    sqrt(2) (1 - 2/pi) / L), confidence 1 - (0.4 c_pos + 0.3 / 3 + 0.1 / 3) = 0.864."""
    from cad_for_ai.kernel.fixtures import build_bracket
    from cad_for_ai.kernel.names import rematch

    moved = build_bracket(hole_x_mm=20.0)
    wall = "hole.wall[0]"
    old = [(wall, bracket.fingerprint(bracket.names.ids(wall)[0]))]
    new = [(i, moved.fingerprint(i)) for i in range(len(moved.faces()))]
    got = rematch(old, new, size_mm=moved.size_mm())
    assert moved.size_mm() == pytest.approx(L_BRACKET, rel=1e-12)
    ids, confidence = got[wall]
    assert ids == moved.names.ids(wall)
    assert confidence == pytest.approx(1 - 0.4 * 5 / L_BRACKET, abs=1e-9)
    assert confidence == pytest.approx(0.972, abs=1e-3)

    r3 = build_bracket(fillet_mm=3.0)
    blend = "round.blend[plate.side[e]^plate.side[n]]"
    old = [(blend, bracket.fingerprint(bracket.names.ids(blend)[0]))]
    new = [(i, r3.fingerprint(i)) for i in range(len(r3.faces()))]
    got = rematch(old, new, size_mm=r3.size_mm(), min_confidence=0.0)
    ids, confidence = got[blend]
    assert ids == r3.names.ids(blend)
    c_pos = math.sqrt(2) * (1 - 2 / math.pi) / L_BRACKET
    assert c_pos == pytest.approx(0.0071, abs=1e-4)
    assert confidence == pytest.approx(1 - (0.4 * c_pos + 0.3 / 3 + 0.1 / 3), abs=1e-9)
    assert confidence == pytest.approx(0.864, abs=1e-3)


def test_derive_without_history_rebinds_only_confident_faces(bracket: Any) -> None:
    """Without history the hole wall moved 5 mm (confidence 0.972 >= 0.9) keeps its name, while the r3 blends
    (0.864 < 0.9) are never rebound silently: they get new names. Re-matching by fingerprint warns W_REF_UNSTABLE
    (2.2): 7 of the 11 names rebound (the lowest confidence is the hole wall's 0.972), 4 not."""
    from cad_for_ai.kernel import guards
    from cad_for_ai.kernel.fixtures import build_bracket

    rebuilt = build_bracket(hole_x_mm=20.0, fillet_mm=3.0)
    with guards.collect_warnings() as warned:
        fresh = bracket.derive(rebuilt.shape, None, feature="scan")
    names = _face_names(fresh)
    assert "hole.wall[0]" in names
    assert {"plate.end", "plate.start", "plate.side[e]", "plate.side[n]"} <= names
    assert not any(n.startswith("round.blend") for n in names)
    assert sum(n.startswith("scan.face") for n in names) == 4
    assert [w["code"] for w in warned] == ["W_REF_UNSTABLE"]
    assert (warned[0]["rebound"], warned[0]["unbound"]) == (7, 4)
    assert "0.972" in warned[0]["msg"]
    ctx = FakeCtx()
    bracket.derive(rebuilt.shape, None, feature="scan", ctx=ctx)  # type: ignore[arg-type]
    assert [c for c, _m in ctx.warnings] == ["W_REF_UNSTABLE"]


def test_free_edge_names_and_tessellation_labels() -> None:
    """A sheet's free edges carry stored names that derive() keeps; tessellation labels every triangle with its
    face name (label = face id + 1)."""
    from build123d import Rectangle, Shell

    from cad_for_ai.kernel.brep import BrepModel, SheetParams

    shell = Shell([Rectangle(40, 20).face()])
    sheet = BrepModel.from_shape(
        shell, feature="base", roles=lambda i, f, o: ("face", None), sheet=SheetParams(2.0, 2.0, 0.5, "inside")
    )
    names = sheet.names.copy()
    for k in range(len(sheet.edges())):
        names.add_edge(f"base.edge[e{k}]", [k])
    named = sheet.evolve(names=names)
    assert sorted(n for n in named.edge_names()) == [f"base.edge[e{k}]" for k in range(4)]
    mesh = named.tessellate(0.01, 2.0)
    assert mesh.names.names() == ["base.face"]
    assert mesh.manifold.volume() == pytest.approx(1600.0, rel=1e-9)
