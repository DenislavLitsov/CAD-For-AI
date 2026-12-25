"""kernel.trace and kernel.follow: which face of a model became which face of a later one, through several steps."""

from __future__ import annotations

import manifold3d as m3
import numpy as np
import pytest

from cad_for_ai.core.refs import parse_selector
from cad_for_ai.kernel.follow import Faces, Source, _is_rule, picked_by_place, stored_target
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.select import Selector
from cad_for_ai.kernel.trace import follow, forget, from_tagged, motion, note, note_found, note_move, rows, way


def cube(feature: str, size=(10.0, 10.0, 10.0), at=(0.0, 0.0, 0.0)) -> MeshModel:
    return MeshModel.from_manifold(m3.Manifold.cube(size, True).translate(at), feature=feature, roles_by_normal=True)


def names(model: MeshModel, ids: set[int]) -> set[str | None]:
    return {model.names.name(i) for i in ids}


def test_faces_are_followed_through_several_steps() -> None:
    """Union with a cube of the same name, half a turn, a cut: the top of the first cube is box.top~1 then (it lies
    further left at first), and its two parts beside the slot keep its trace."""
    first, second = cube("box"), cube("box", at=(30.0, 0.0, 0.0))
    top = first.names.ids("box.top")[0]
    both = first.boolean(second, "union", feature="u")
    turned = both.transform(np.diag([-1.0, -1.0, 1.0, 1.0]))
    slot = cube("slot", (4.0, 20.0, 4.0), (0.0, 0.0, 5.0))
    out = turned.boolean(slot, "cut", feature="c")
    steps = way(out, first)
    assert steps is not None and motion(steps) == pytest.approx(np.diag([-1.0, -1.0, 1.0, 1.0]))
    (new,) = follow([top], steps)[top]
    face = out.face_props(new)
    assert face.name == "box.top~1" and face.area_mm2 == pytest.approx(60.0) and abs(face.centroid_mm[0]) < 1e-9
    assert way(out, cube("box")) is None  # an equal model is not the same one
    assert way(out, first, [both]) is None  # a way through another input does not count


def test_gone_and_merged_faces() -> None:
    """Face 1 stays, 2 is gone, 3 went into 1: alone it cannot be told from 1 any more; 1 and 3 together can."""
    source, model = cube("a"), cube("b")
    note(model, (source, rows([(1, 7), (4, 7), (4, 8)]), rows([(3, 7)])))
    steps = way(model, source)
    assert follow([1, 2, 3], steps) == {1: set(), 2: set(), 3: set()}
    assert follow([4], steps) == {4: {8}}
    assert follow([1, 4], steps) == {1: {7}, 4: {7, 8}}
    assert follow([1, 2, 3], steps, alone=False) == {1: {7}, 2: set(), 3: {7}}


def test_moves_and_findings_are_added() -> None:
    """note_move keeps the faces that were noted; note_found adds a face that an op found again itself; forget starts
    anew."""
    source, model = cube("a"), cube("b")
    note(model, (source, rows([(1, 5)])))
    note_move(model, source, np.diag([2.0, 2.0, 2.0, 1.0]))
    note_found(model, source, [(2, 6)])
    steps = way(model, source)
    assert follow([1, 2, 3], steps) == {1: {5}, 2: {6}, 3: set()}
    assert motion(steps) == pytest.approx(np.diag([2.0, 2.0, 2.0, 1.0]))
    forget(model)
    assert way(model, source) is None


def test_a_selector_is_kept_while_it_means_the_same() -> None:
    """faces(normal=+z) on a cube stays as written when a hole is drilled; when a second cube with a top of its own
    comes along, the name of the first top is written down. Half a turn about x makes it b.top as well."""
    start = cube("b")
    for step, text in (
        (start.boolean(cube("pin", (2.0, 2.0, 20.0)), "cut", feature="c"), "faces(normal=+z)"),
        (start.boolean(cube("k", at=(30.0, 0.0, 0.0)), "union", feature="u"), "b.top"),
        (start.transform(np.diag([1.0, -1.0, -1.0, 1.0])), "b.top"),
    ):
        source = Source(Faces(start, step, way(step, start)), Selector(start), Selector(step))
        assert source.follow("faces(normal=+z)").text == text
        assert source.follow("other::b.top").text == "other::b.top"  # another model is not judged here


def test_places_are_told_apart_from_rules() -> None:
    from cad_for_ai.core.refs import parse_selector

    for text, place in {
        "face(near=(0,0,5))": True,
        "faces(type=plane) - face( near = (0, 0, 5) )": True,
        "axis(face(near=(0,0,5)))": True,
        "faces(normal=+z)": False,
        "b.top": False,
        "faces(max=z)": False,
    }.items():
        assert picked_by_place(parse_selector(text)) is place, text
    model = cube("b")
    assert stored_target(model, "face(near = (0, 0, 5))") == "b.top"
    assert stored_target(model, "faces(max=z)") == "faces(max=z)"
    assert stored_target(model, "plane(face(near=(0,0,5)))") == "plane(b.top)"


def test_a_body_is_not_replaced_by_another_one() -> None:
    """Three loose cubes at x 0, 20 and 40; the last one is the tagged body, picked as the one with the largest x. A
    fourth cube at x 60 joins, a hole is drilled through the tagged one, and the row is turned round: the tag stays on
    it. When it is cut away the tag is lost, and the one at x 20 does not take its place."""
    from cad_for_ai.core.refs import parse_selector

    row = cube("a").boolean([cube("b", at=(20.0, 0.0, 0.0)), cube("c", at=(40.0, 0.0, 0.0))], "union", feature="u")
    pin = cube("pin", (2.0, 2.0, 30.0), (42.0, 0.0, 0.0))
    knife = cube("knife", (12.0, 12.0, 12.0), (40.0, 0.0, 0.0))

    def after(model: MeshModel) -> tuple[str | None, float | None]:
        source = Source(Faces(row, model, way(model, row)), Selector(row), Selector(model))
        found = source.follow("bodies(max=x)")
        if found.text is None:
            return None, None
        now = Selector(model)
        (body,) = now(parse_selector(found.text)).ids
        ids, at = now.centres("body")
        return found.text, at[ids.index(body)][0]

    assert after(row.boolean(pin, "cut", feature="c")) == ("bodies(max=x)", pytest.approx(40 - 2 * 40 / 960, abs=0.05))
    text, x = after(row.boolean(cube("d", at=(60.0, 0.0, 0.0)), "union", feature="u2"))
    assert text != "bodies(max=x)" and x == pytest.approx(40)
    assert after(row.transform(np.diag([-1.0, -1.0, 1.0, 1.0])))[1] == pytest.approx(-40)
    assert after(row.boolean(knife, "cut", feature="c")) == (None, None)


def test_a_model_knows_whether_it_comes_from_one_with_records() -> None:
    """A kernel step gives a model without tags. Whether the part had some decides if the way back to it is needed."""
    plain = cube("box")
    tagged = plain.evolve(tags={"lid": "box.top"})
    slot = cube("slot", (4.0, 20.0, 4.0), (0.0, 0.0, 5.0))
    for part, known in ((plain, False), (tagged, True)):
        cut = part.boolean(slot, "cut", feature="c").transform(np.diag([-1.0, -1.0, 1.0, 1.0]))
        assert not cut.tags and from_tagged(part) == from_tagged(cut) == from_tagged(cut.evolve(tags={})) == known
        forget(cut)
        assert not from_tagged(cut)
    assert not from_tagged(slot)


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("faces(type=cyl)", True),
        ("faces(type=cyl,r<3)+(edges(convex)-edges(type=line))", True),
        ("faces(normal=+z)-lid.top", True),
        ("faces(all)-lid.top", True),
        ("faces()-faces(tag=bore)", True),
        ("lid.top", False),
        ("bore", False),
        ("faces(type=cyl)+lid.wall", False),
        ("faces(of=lid,type=cyl)", False),
        ("faces(tag=bore)", False),
        ("face(near=(0,0,5))", False),
        ("faces(type=cyl,nth=0)", False),
    ],
)
def test_what_counts_as_a_rule_for_later_faces(text: str, rule: bool) -> None:
    """Filters for looks, size and place are a rule. Names, tags, features, numbers and points mean something in
    particular, although a new face can get the same name."""
    assert _is_rule(parse_selector(text)) == rule


def test_new_faces_that_match_a_filter() -> None:
    """A groove is cut into the top of a block, and its floor faces up as well. For a rule it belongs to
    faces(normal=+z), when there was more than one such face before or in any case; else it is named. A face that was there
    already never comes in: the bottom after half a turn, or the top of a second post that is the highest one now."""
    block = cube("box", (40.0, 20.0, 10.0))
    slot = cube("slot", (4.0, 30.0, 4.0), (8.0, 0.0, 5.0))

    def found(source: MeshModel, result: MeshModel, text: str, new: str) -> tuple[str | None, tuple[str, ...]]:
        got = Source(Faces(source, result, way(result, source)), Selector(source), Selector(result)).follow(
            text, new=new
        )
        return got.text, got.more

    up, cut = "faces(normal=+z)", block.boolean(slot, "cut", feature="c")
    assert found(block, cut, up, "") == ("box.top", ())
    assert found(block, cut, up, "join") == (up, ())
    text, more = found(block, cut, up, "group")
    assert text != up and len(more) == 1 and found(block, cut, up, "tell") == (text, more)
    twice = cut.boolean(cube("other", (4.0, 30.0, 6.0), (-8.0, 0.0, 5.0)), "cut", feature="d")
    assert found(cut, twice, up, "group") == (up, ())
    over = block.transform(np.diag([1.0, -1.0, -1.0, 1.0]))
    assert found(block, over, up, "join") == ("box.top", ())
    posts = cube("a", (4.0, 4.0, 10.0)).boolean(cube("b", (4.0, 4.0, 12.0), (20.0, 0.0, 0.0)), "union", feature="u")
    lower = posts.boolean(cube("saw", (6.0, 6.0, 4.0), (20.0, 0.0, 6.0)), "cut", feature="s")
    assert found(posts, lower, "faces(max=z)", "join")[0] is None  # b.top is gone, and a.top was there before
