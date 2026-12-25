"""kernel.intents.map_call: what stands on the model in the params of an op call (assert intents, section 4.10.1)."""

from __future__ import annotations

from typing import Any

import pytest

from cad_for_ai.kernel.intents import map_call, of_new_faces


def _seen(op: str, params: dict[str, Any]) -> list[tuple[str, str]]:
    """(what, path) of every value that is passed on."""
    seen: list[tuple[str, str]] = []
    map_call(op, params, lambda what, path, value: (seen.append((what, path)), value)[1])
    return seen


@pytest.mark.parametrize(
    ("op", "params", "want"),
    [
        ("measure.thickness", {"region": "lid.top", "method": "ray", "samples": 50}, [("entity", "region")]),
        ("measure.ray", {"origin_mm": [0, 0, 5], "dir": "+z"}, [("point", "origin_mm"), ("dir", "dir")]),
        ("measure.ray", {"origin_mm": [0, 0, 5], "dir": [0, 0, 2]}, [("point", "origin_mm"), ("dir", "dir")]),
        ("measure.section", {"plane": "plane:z=5"}, [("entity", "plane")]),
        ("check.fdm", {"between": ["a.top", "b.top"]}, [("entity", "between[0]"), ("entity", "between[1]")]),
        # a direction or a selector in one param; without a model param the selectors have to name it
        ("measure.angle", {"a": "a.top", "b": "+z"}, [("entity", "a"), ("dir", "b")]),
        ("measure.angle", {"a": "part@v2::a.top", "b": "+z"}, [("other", "a")]),
        ("measure.distance", {"a": "a.top", "b": "lid"}, [("entity", "a"), ("other", "b")]),
        ("measure.deviation", {"a": "lid", "b": "lid@v1"}, [("model", "a"), ("model", "b")]),
        # sizes along the axes are no points, and a profile is no selector
        ("check.molding", {"pull": "+y", "cavity_size_mm": [9, 9, 9]}, [("dir", "pull")]),
        ("measure.mass", {"material": "material:pla"}, []),
        # free-form values go by their keys
        (
            "fe.voxel_static",
            {"fixtures": ["a.bottom", {"at": "a.top", "dofs": "z"}], "loads": [{"at": "b.top", "force_n": [0, 0, -5]}]},
            [
                ("entity", "fixtures[0]"),
                ("text", "fixtures[1].at"),
                ("axes", "fixtures[1].dofs"),
                ("text", "loads[0].at"),
                ("force", "loads[0].force_n"),
            ],
        ),
        (
            "measure.gdt",
            {"frame": {"type": "position", "target": "a.wall", "nominal_mm": [1, "2 mm", 3], "axis": [0, 0, 1]}},
            [("text", "frame.target"), ("point", "frame.nominal_mm"), ("dir", "frame.axis")],
        ),
        # the keys of the fixed temperatures are faces
        (
            "fe.thermal",
            {"temps": {"a.top": 80, "a.bottom": "20 degC"}, "flux": [{"at": "a.wall", "w": 2}]},
            [("text", "flux[0].at"), ("entity", "temps"), ("entity", "temps")],
        ),
        ("x.no.such", {"face": "a.top", "axis": "-x", "at_mm": [1, 2, 3], "size_mm": [1, 2, 3], "n": 4}, None),
        # a call that names its model speaks of that one
        ("measure.thickness", {"model": "lid@v1", "region": "lid.top"}, []),
    ],
)
def test_what_stands_on_the_model(op: str, params: dict[str, Any], want: list[tuple[str, str]] | None) -> None:
    assert _seen(op, params) == (want if want is not None else [("text", "face"), ("dir", "axis"), ("point", "at_mm")])


def test_what_new_faces_mean_for_a_filter() -> None:
    """A rule where any number of faces is listed or checked, these faces where they hold, load or size the part."""
    kinds = {
        "min_wall": "join",
        "no_seam": "join",
        "load": "tell",
        "fixture": "tell",
        "dimension": "tell",
        "x.own": "tell",
    }
    assert {kind: of_new_faces(kind) for kind in kinds} == kinds
    paths = {"select": "join", "region": "join", "zones[1]": "join", "fixtures[0]": "tell", "loads[0].at": "tell"}
    paths |= {"entity": "group", "a": "group", "frame.target": "group", "temps": "tell"}
    assert {path: of_new_faces("assert", path) for path in paths} == paths


def test_the_values_are_replaced_in_a_copy() -> None:
    given = {"fixtures": [{"at": "a.top"}], "loads": [{"at": "b.top", "force_n": [0, 0, -5]}], "voxel_mm": 1}
    out = map_call("fe.voxel_static", given, lambda what, path, value: [9, 9, 9] if what == "force" else f"<{value}>")
    assert out == {"fixtures": [{"at": "<a.top>"}], "loads": [{"at": "<b.top>", "force_n": [9, 9, 9]}], "voxel_mm": 1}
    assert given["loads"] == [{"at": "b.top", "force_n": [0, 0, -5]}]


def test_a_part_of_an_assembly_in_front_makes_it_a_selector() -> None:
    """Without a model param "lid/lid.top" is read as a file, but not on an assembly with a part `lid`."""
    seen: list[tuple[str, str]] = []
    for params in ({"a": "lid/lid.top", "b": "base/top.stl"}, {"a": "lid/(all)", "b": "lid"}):
        map_call("measure.distance", params, lambda what, path, value: (seen.append((what, value)), value)[1], {"lid"})
    assert seen == [("entity", "lid/lid.top"), ("other", "base/top.stl"), ("entity", "lid/(all)"), ("other", "lid")]


@pytest.mark.parametrize(
    ("new", "there"),
    [("bore", "(bore)"), ("boss.step", "(boss.step)"), ("a.top~2", "a.top~2"), ("k::bore", "k::bore")],
)
def test_a_new_selector_is_not_taken_for_a_model(new: str, there: str) -> None:
    """Without a model param the word `bore` names a model, and boss.step a file: brackets make them selectors. With one
    they are selectors as they are. A selector that names its model stays as it is."""
    assert map_call("measure.radius", {"entity": "a.top"}, lambda *_: new) == {"entity": there}
    assert map_call("measure.thickness", {"region": "a.top"}, lambda *_: new) == {"region": new}


def test_a_direction_beside_a_selector_turns_with_it() -> None:
    turned = map_call("measure.angle", {"a": "a.top", "b": "+z"}, lambda what, _, v: [0, 1, 0] if what == "dir" else v)
    assert turned == {"a": "a.top", "b": [0, 1, 0]}


def test_tuples_become_lists_and_keys_are_replaced_in_place() -> None:
    given = {"between": ("a.top", "b.top"), "layer_mm": 0.2}
    assert map_call("check.fdm", given, lambda what, path, value: f"{value}~2") == {
        "between": ["a.top~2", "b.top~2"],
        "layer_mm": 0.2,
    }
    given = {"temps": {"a.top": 80, "a.bottom": 20}, "flux": ({"at": "a.wall", "w": 2},)}
    out = map_call("fe.thermal", given, lambda what, path, value: value.replace("a.", "b."))
    assert list(out["temps"].items()) == [("b.top", 80), ("b.bottom", 20)] and out["flux"] == [{"at": "b.wall", "w": 2}]
