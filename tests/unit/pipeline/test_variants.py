"""Which variant of a part its name means at the end of a run (pipeline.variants), on steps written down by hand: which of
them is saved last is chance in a real run, so every order is tried here."""

from __future__ import annotations

import random
import re
from collections.abc import Collection

import pytest

from cad_for_ai.pipeline import variants
from cad_for_ai.pipeline.execute import NodeState, critical_warnings
from cad_for_ai.pipeline.plan import Node
from cad_for_ai.pipeline.spec import Step
from cad_for_ai.pipeline.variants import Made, left_out, whole_models

ADVICE = ". For one part with all changes let each step go on from the one before; for variants give each its own name with save:"


def _edit(step: str, made: str, source: str | None = None, *, also: Collection[str] = ()) -> Made:
    """A step that changed `source` into `made`, with other models beside it. No source: it was a file."""
    given = {*also, *([source] if source else [])}
    return Made(step, (made,), frozenset(given), source, made.partition("@")[0] == (source or made).partition("@")[0])


def _new(step: str, made: str, *read: str) -> Made:
    return Made(step, (made,), frozenset(read))


def _said(*steps: Made, same: dict[str, str] | None = None) -> list[str]:
    """The messages, whatever the order of the steps. `same`: versions that hold the same content."""
    content = (same or {}).get
    found = [[w["msg"] for w in left_out(order, lambda ref: content(ref, ref))] for order in (steps, steps[::-1])]
    assert found[0] == found[1]
    return found[0]


@pytest.mark.parametrize(("first", "second"), [("left", "right"), ("right", "left")])
def test_the_name_means_the_one_that_was_saved_last(first: str, second: str) -> None:
    steps = [_new("plate", "plate@v1"), _edit(first, "plate@v2", "plate@v1"), _edit(second, "plate@v3", "plate@v1")]
    text = f"plate alone now means {second} (plate@v3), not {first} (plate@v2): both start from plate@v1{ADVICE}"
    assert _said(*steps) == [text]
    (told,) = left_out(steps)
    assert (told["code"], told["step"]) == ("W_VERSION_RACE", second)


def test_only_the_end_of_each_line_is_named() -> None:
    """a and b follow each other; the hole of a is in b, so b stands for both."""
    steps = [
        _edit("a", "plate@v2", "plate@v1"),
        _edit("b", "plate@v3", "plate@v2"),
        _edit("c", "plate@v4", "plate@v1"),
    ]
    assert _said(*steps) == [f"plate alone now means c (plate@v4), not b (plate@v3): both start from plate@v1{ADVICE}"]
    assert not _said(*steps[:2])  # one after the other is what the name is for


@pytest.mark.parametrize("last", ["left", "right"])
def test_put_together_again(last: str) -> None:
    """A union, an assembly or any other step that takes both: nothing is missing in what comes after."""
    other = "right" if last == "left" else "left"
    steps = [_edit(other, "plate@v2", "plate@v1"), _edit(last, "plate@v3", "plate@v1")]
    assert _said(*steps)
    assert not _said(*steps, _edit("both", "plate@v4", "plate@v2", also=["plate@v3"]))
    copy = _new("copy", "tool@v1", "plate@v2")  # by way of a model with another name
    assert not _said(*steps, copy, _edit("both", "plate@v4", "plate@v3", also=["tool@v1"]))


def test_variants_that_go_on_under_names_of_their_own() -> None:
    """The last step of each case of a matrix is saved as final-0, final-1: these are the parts of the recipe, and plate
    only what they were made from. As long as one of them has no name of its own, somebody can miss it."""
    holes = [_edit("hole@0", "plate@v2", "plate@v1"), _edit("hole@1", "plate@v3", "plate@v1")]
    final = [_edit("round@0", "final-0@v1", "plate@v2"), _edit("round@1", "final-1@v1", "plate@v3")]
    assert _said(*holes) and not _said(*holes, *final)
    assert _said(*holes, final[0]) and _said(*holes, final[1])


def test_variants_that_end_under_one_name() -> None:
    """Two plates with a hole each, and both are finished with save: final. Chance decides which one final means; plate is
    only what they were made from."""
    holes = [_edit("left", "plate@v2", "plate@v1"), _edit("right", "plate@v3", "plate@v1")]
    steps = [*holes, _edit("fl", "final@v1", "plate@v2"), _edit("fr", "final@v2", "plate@v3")]
    assert _said(*steps) == [f"final alone now means fr (final@v2), not fl (final@v1){ADVICE}"]
    # both finished under it by a single step each, without a step that changes it under the same name
    steps = [_edit("a", "holed@v1", "plate@v1"), _edit("b", "holed@v2", "plate@v1"), _edit("c", "holed@v3", "holed@v1")]
    assert _said(*steps) == [f"holed alone now means c (holed@v3), not b (holed@v2){ADVICE}"]


def test_variants_that_are_used_up_elsewhere() -> None:
    """A pin is put to two places. Nothing is missing when both can be found in what was made with them: in one part, in an
    assembly, or each in a part of its own. A pin that no step takes is told."""
    pins = [_edit("l", "pin@v2", "pin@v1"), _edit("r", "pin@v3", "pin@v1")]
    text = f"pin alone now means r (pin@v3), not l (pin@v2): both start from pin@v1{ADVICE}"
    assert not _said(*pins, _edit("out", "plate@v2", "plate@v1", also=["pin@v2", "pin@v3"]))
    assert not _said(*pins, _new("rig", "rig@v1", "plate@v1", "pin@v2", "pin@v3"))
    base, lid = _edit("b", "base@v2", "base@v1", also=["pin@v2"]), _edit("t", "lid@v2", "lid@v1", also=["pin@v3"])
    assert not _said(*pins, base, lid)
    assert _said(*pins, base) == _said(*pins, lid) == [text]
    # two offsets of one outline, each extruded: the tray is cut from the block, or they are floor and roof
    offsets = [_edit("outer", "rim@v2", "rim@v1"), _edit("inner", "rim@v3", "rim@v1")]
    bodies = [_new("o", "o@v1", "rim@v2"), _new("i", "i@v1", "rim@v3")]
    assert not _said(*offsets, *bodies)
    assert not _said(*offsets, *bodies, _edit("shell", "o@v2", "o@v1", also=["i@v1"]))
    assert _said(*offsets, bodies[0])


def test_cases_that_share_the_name_of_an_assembly() -> None:
    """Each case of a matrix puts its pin into an assembly, and all of these are called rig: the name means the last one,
    so the pins of the others are found nowhere."""
    pins = [_edit("p@0", "pin@v2", "pin@v1"), _edit("p@1", "pin@v3", "pin@v1")]
    rigs = [_new("rig@0", "rig@v1", "pin@v2"), _new("rig@1", "rig@v2", "pin@v3")]
    assert _said(*pins, *rigs) == [
        f"pin alone now means p@1 (pin@v3), not p@0 (pin@v2): both start from pin@v1{ADVICE}"
    ]
    # plates that are variants themselves are told as such, and the pins in them once with them
    plates = [_edit("a", "plate@v2", "plate@v1", also=["pin@v2"]), _edit("b", "plate@v3", "plate@v1", also=["pin@v3"])]
    assert _said(*pins, *plates) == [
        f"plate alone now means b (plate@v3), not a (plate@v2): both start from plate@v1{ADVICE}"
    ]


def test_many_variants_are_counted() -> None:
    (text,) = _said(*[_edit(f"hole[{i}]", f"plate@v{i + 2}", "plate@v1") for i in range(6)])
    assert text.startswith("plate alone now means hole[5] (plate@v7), not hole[0] (plate@v2), ")
    assert "hole[3] (plate@v5) and 1 more: all start from plate@v1." in text and "hole[4]" not in text


def test_variants_without_a_common_start() -> None:
    """Cases of a matrix, or steps that read a file: there is no version that both come from."""
    steps = [
        _new("plate@0", "plate@v1"),
        _new("plate@1", "plate@v2"),
        _edit("hole@0", "plate@v3", "plate@v1"),
        _edit("hole@1", "plate@v4", "plate@v2"),
    ]
    assert _said(*steps) == [f"plate alone now means hole@1 (plate@v4), not hole@0 (plate@v3){ADVICE}"]
    files = [_edit("a", "plate@v1"), _edit("b", "plate@v2")]
    assert _said(*files) == [f"plate alone now means b (plate@v2), not a (plate@v1){ADVICE}"]
    assert not _said(*steps[:2])  # parts that were only made


def test_a_new_part_under_the_name_of_a_changed_one() -> None:
    """A step saves something else with save: plate, before or after the plate is changed. Either way the name has one of the
    two only. Three new pins under one name are told as well as soon as one of them is changed."""
    start = [_new("plate", "plate@v1")]
    assert _said(*start, _new("other", "plate@v2"), _edit("a", "plate@v3", "plate@v1")) == [
        f"plate alone now means a (plate@v3), not other (plate@v2){ADVICE}"
    ]
    assert _said(*start, _edit("a", "plate@v2", "plate@v1"), _new("other", "plate@v3")) == [
        f"plate alone now means other (plate@v3), not a (plate@v2){ADVICE}"
    ]
    pins = [_new(f"pins[{i}]", f"pins@v{i + 1}") for i in range(3)]
    short = _edit("short", "pins@v4", "pins@v1")
    assert _said(*pins, short) == [
        f"pins alone now means short (pins@v4), not pins[1] (pins@v2), pins[2] (pins@v3){ADVICE}"
    ]
    assert not _said(*pins, short, _new("rig", "rig@v1", "pins@v4", "pins@v2", "pins@v3"))


def test_equal_variants_are_one() -> None:
    """Two cases of a matrix whose hole is the same: the second plate is saved again between the two, so there are four
    versions of two parts."""
    steps = [
        _new("plate@0", "plate@v1"),
        _edit("hole@0", "plate@v2", "plate@v1"),
        _new("plate@1", "plate@v3"),
        _edit("hole@1", "plate@v4", "plate@v3"),
    ]
    assert not _said(*steps, same={"plate@v3": "plate@v1", "plate@v4": "plate@v2"})
    assert _said(*steps, same={"plate@v3": "plate@v1"}) == [  # negative control: another hole
        f"plate alone now means hole@1 (plate@v4), not hole@0 (plate@v2): both start from plate@v3{ADVICE}"
    ]
    assert not _said(_new("plate", "plate@v1"), _edit("cut", "plate@v1", "plate@v1"))  # a cut that misses
    assert not _said(_edit("a", "plate@v2", "plate@v1"), _edit("b", "plate@v2", "plate@v1"))


def test_versions_that_somebody_else_saved() -> None:
    """v2 and v3 are of no step of this run."""
    missing = "what changed up to v3 is not in it"
    assert _said(_edit("hole", "plate@v4", "plate@v1")) == [f"plate@v4 is made from v1: {missing}"]
    line = [_edit("a", "plate@v4", "plate@v1"), _edit("b", "plate@v5", "plate@v4")]
    assert _said(*line) == [f"plate@v5 is made from v1: {missing}"]
    assert not _said(_edit("both", "plate@v3", "plate@v1", also=["plate@v2"]))  # it is in it, as the tool
    # an older version as the tool is not where the part comes from
    assert not _said(_edit("cut", "plate@v6", "plate@v5", also=["plate@v1"]))
    # and what has the content of the start is no change
    assert not _said(_edit("hole", "plate@v3", "plate@v1"), same={"plate@v2": "plate@v1"})


@pytest.mark.parametrize("plate", [1, 7])
def test_versions_count_within_one_name(plate: int) -> None:
    """plate -> body (save: body) -> the body with a hole. The number of the plate says nothing about the versions of the
    body: those before v3 are of an earlier run, and v3 is where the body of this one begins."""
    start = [_new("plate", f"plate@v{plate}"), _edit("body", "body@v3", f"plate@v{plate}")]
    assert not _said(*start, _edit("hole", "body@v4", "body@v3"))
    # what somebody else has saved since is missing, however many versions the plate has
    line = [_edit("hole", "body@v5", "body@v3"), _edit("round", "body@v6", "body@v5")]
    assert _said(*start, *line) == ["body@v6 is made from v3: what changed up to v4 is not in it"]
    # by way of another name and back again
    away = [_edit("mirror", "tmp@v9", "body@v3"), _edit("back", "body@v6", "tmp@v9")]
    assert _said(*start, *away) == ["body@v6 is made from v3: what changed up to v5 is not in it"]


def _random_run(rng: random.Random) -> tuple[list[Made], dict[str, set[str]]]:
    """Up to seven steps on two or three parts, some of which have versions already, while others save as well. The second
    value says for each version what is in it, itself included: written down while the run is made up."""
    saved = {name: rng.randint(0, 3) for name in "abc"[: rng.choice([2, 3])]}
    holds: dict[str, set[str]] = {}
    steps: list[Made] = []
    for i in range(rng.randint(2, 7)):
        name = rng.choice(list(saved))
        given = [m.models[0] for m in steps]
        old = f"{name}@v{rng.randint(1, saved[name])}" if saved[name] else None
        # more often a step before it than an older version or a new part
        source = rng.choice([*given, *given, old, None])
        if source is not None and rng.random() < 0.65:
            name = source.partition("@")[0]  # else it is saved under a name of its own
        tools = rng.sample(given, k=min(len(given), rng.choice([0, 0, 0, 1, 2])))
        saved[name] += 1
        ref, read = f"{name}@v{saved[name]}", {*tools, *([source] if source else [])}
        steps.append(Made(f"s{i}", (ref,), frozenset(read), source, bool(source) and source.startswith(f"{name}@")))  # type: ignore[union-attr]
        holds[ref] = {ref}.union(*(holds.get(r, {r}) for r in read))
        if rng.random() < 0.1:
            saved[rng.choice(list(saved))] += 1  # somebody else
    return steps, holds


def test_what_is_said_of_any_run_is_true_and_complete(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whatever was changed can be found: in what a name means now, or in a version that a warning names. No warning is
    given without a reason, and what others have saved is missing just when no version since the start of the part has it."""
    monkeypatch.setattr(variants, "_MOST", 99)
    rng, kinds = random.Random(9), [0, 0, 0]
    for _ in range(1500):
        steps, holds = _random_run(rng)
        makers = {m.models[0]: m for m in steps}
        newest: dict[str, str] = {}
        for ref in makers:
            newest[ref[0]] = max(ref, newest.get(ref[0], ref), key=lambda r: int(r[3:]))
        told: dict[str, set[str]] = {}
        since: dict[str, tuple[int, int]] = {}
        for text in (w["msg"] for w in left_out(steps)):
            if race := re.fullmatch(r"(\w)@v\d+ is made from v(\d+): what changed up to v(\d+) is not in it", text):
                since[race[1]] = int(race[2]), int(race[3])
            else:
                now, *others = re.findall(r"\w@v\d+", text.partition(": ")[0].partition(". For")[0])
                assert now == newest[now[0]] and others, text
                told[now[0]] = {now, *others}
        found = {name: set().union(*(holds[r] for r in {ref, *told.get(name, ())})) for name, ref in newest.items()}
        everywhere = set().union(*found.values())
        changed = {ref[0] for ref, made in makers.items() if made.source}
        assert all(ref in everywhere for ref in makers if ref[0] in changed), steps
        for name, named in told.items():
            missing = named - {newest[name]}
            assert not missing & holds[newest[name]], (steps, name)
            assert not named <= set().union(*(there for other, there in found.items() if other != name)), (steps, name)
        for name in changed:
            line = [newest[name]]
            while line[-1] in makers and makers[line[-1]].source:
                line.append(str(makers[line[-1]].source))
            start = min(int(r[3:]) for r in line if r[0] == name)
            between = [v for v in range(start + 1, int(newest[name][3:])) if f"{name}@v{v}" not in makers]
            missing_v = [v for v in between if f"{name}@v{v}" not in holds[newest[name]]]
            assert since.get(name) == ((start, missing_v[-1]) if missing_v else None), (steps, name)
        kinds = [n + bool(x) for n, x in zip(kinds, (told, since, not told and not since))]
    assert min(kinds) > 100  # the runs are of every kind


def test_what_a_step_was_given() -> None:
    params = {
        "a": "plate@v2",
        "b": ["pin", {"at": "rod@latest"}],
        "face": "lid@v1::lid.top",
        "feature": "hole1",
        "at_mm": [[1, 2]],
    }
    plain = ["pin@v3", "rod@v1", "lid@v4"]  # lid only stood in front of a face
    assert sorted(whole_models(params, plain)) == ["pin@v3", "plate@v2", "rod@v1"]


def test_each_name_is_told_once_and_nested_warnings_are_kept() -> None:
    steps = [
        _edit("a", "lid@v2", "lid@v1"),
        _edit("b", "lid@v3", "lid@v1"),
        _edit("c", "box@v2", "box@v1"),
        _edit("d", "box@v3", "box@v1"),
    ]
    own = left_out(steps)
    assert [(w["msg"].split(" alone")[0], w["step"]) for w in own] == [("box", "d"), ("lid", "b")]
    states = {m.step: NodeState(Node(id=m.step, step=Step(id=m.step, op="part.hole"))) for m in steps}
    states["a"].notes.append({"code": "W_VERSION_RACE", "msg": "rib alone now means y (rib@v3)"})  # itself a recipe
    for w in own:
        states[w["step"]].notes.append(w)
    (kept,) = critical_warnings([*states.values()], told=own)
    assert kept["steps"] == ["a"] and "rib alone now means y" in kept["msg"]
    (merged,) = critical_warnings([*states.values()], runs=2)  # a sweep has only this line
    assert merged["steps"] == ["a", "b", "d"] and "3 of the runs' steps" in merged["msg"]
