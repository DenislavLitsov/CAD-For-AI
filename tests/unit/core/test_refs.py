"""The reference grammar of section 4.9 (acceptance 8.1 "Refs"): every production parses, errors report columns,
drive paths are files and r:HEX is a result, EREF operands are sorted byte-wise, the bare-word rule, and plain refs
survive yaml.safe_load as plain scalars."""

from __future__ import annotations

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.refs import (
    FilterAst,
    brief_selector,
    format_name,
    parse_entity_ref,
    parse_entity_value,
    parse_model_ref,
    parse_selector,
)


@pytest.mark.parametrize(
    ("text", "kind", "value", "extra"),
    [
        ("C:/parts/x.stl", "file", "C:/parts/x.stl", {}),
        ("C:\\parts\\x.stl", "file", "C:/parts/x.stl", {}),
        ("r:/parts/x.stl", "file", "r:/parts/x.stl", {}),
        ("r:\\x.step", "file", "r:/x.step", {}),
        ("r:91ab03c4", "result", "91ab03c4", {}),
        ("r:91ab03c4.models.out", "result", "91ab03c4", {"path": "models.out"}),
        ("r:91ab03c4.data.min_mm", "result", "91ab03c4", {"path": "data.min_mm"}),
        ("fixture:tube:od_mm=20,id_mm=16", "fixture", "tube", {"params": {"od_mm": "20", "id_mm": "16"}}),
        ("fixture:cube:kernel=brep", "fixture", "cube", {"params": {"kernel": "brep"}}),
        ("fixture:bracket", "fixture", "bracket", {"params": {}}),
        ("$plate", "step", "plate", {}),
        ("$slice.files.gcode", "step", "slice", {"path": "files.gcode"}),
        ("$inputs.asm", "step", "inputs", {"path": "asm"}),
        ("file:parts/x.stl", "file", "parts/x.stl", {}),
        ("parts/x.stl", "file", "parts/x.stl", {}),
        ("x.step", "file", "x.step", {}),
        ("bracket", "name", "bracket", {"version": None}),
        ("bracket@v3", "name", "bracket", {"version": "v3"}),
        ("bracket@3f9a1c2e", "name", "bracket", {"version": "3f9a1c2e"}),
        ("bracket@latest", "name", "bracket", {"version": "latest"}),
        ("hinge1-add_a", "name", "hinge1-add_a", {}),
    ],
)
def test_model_ref_productions(text: str, kind: str, value: str, extra: dict) -> None:
    ref = parse_model_ref(text)
    assert (ref.kind, ref.value) == (kind, value)
    for key, expected in extra.items():
        got = getattr(ref, key)
        assert (dict(got) if key == "params" else got) == expected


@pytest.mark.parametrize(
    ("text", "column"),
    [
        ("bracket@v", 9),  # bad version
        ("Bracket", 1),  # names are lowercase
        ("r:xyz", 3),  # result ids are hex
        ("fixture:tube:od_mm", 19),  # k=v needs '='
        ("a b", 2),
        ("x.foo", 2),  # unknown extension
    ],
)
def test_model_ref_errors_report_the_column(text: str, column: int) -> None:
    with pytest.raises(CadError) as info:
        parse_model_ref(text)
    assert info.value.code == "E_REF_SYNTAX"
    assert info.value.column == column  # type: ignore[attr-defined]
    assert f"at col {column}" in info.value.msg
    assert info.value.fix


def test_entity_refs_with_model_part_and_layer_qualifiers() -> None:
    ref = parse_entity_ref("bracket::hole.wall[0]")
    assert ref.model.kind == "name" and ref.model.value == "bracket"
    assert ref.qual is None
    assert ref.selector.terms[0].kind == "eref" and ref.selector.terms[0].value == ("hole.wall[0]",)
    ref = parse_entity_ref("box::lid/pin.wall")
    assert (ref.model.value, ref.qual, ref.selector.terms[0].value) == ("box", "lid", ("pin.wall",))
    ref = parse_entity_ref("box::lid/all")
    assert ref.qual == "lid" and ref.selector.terms[0].kind == "all"
    ref = parse_entity_ref("plate_dxf::CUT/e12")
    assert (ref.qual, ref.selector.terms[0].kind, ref.selector.terms[0].value) == ("CUT", "entity_id", "e12")
    ref = parse_entity_ref("plate_dxf::CUT/entities(type=circle)")
    assert ref.selector.terms[0].filters == (FilterAst("type", "=", ("circle",)),)
    ref = parse_entity_ref("sk::e3")
    assert ref.selector.terms[0].kind == "entity_id"
    ref = parse_entity_ref("lid/hinge1.pin")
    assert ref.model is None and ref.qual == "lid"
    ref = parse_entity_ref("fixture:tube:od_mm=20::faces(type=cyl)")
    assert ref.model.kind == "fixture" and dict(ref.model.params) == {"od_mm": "20"}
    ref = parse_entity_ref("C:/parts/x.stl::faces(max=z)")
    assert ref.model.kind == "file" and ref.selector.terms[0].filters == (FilterAst("max", "=", "z"),)
    ref = parse_entity_ref("r:91ab03c4.models.out::all")
    assert ref.model.kind == "result" and ref.model.path == "models.out"
    ref = parse_entity_ref("box::parts(name=lid)")
    assert ref.selector.terms[0].filters == (FilterAst("name", "=", "lid"),)


def test_nested_keys_split_indexes_free_edges_and_k() -> None:
    term = parse_selector("round.blend[plate.side[e]^plate.side[n]]").terms[0]
    assert term.kind == "eref" and term.value == ("round.blend[plate.side[e]^plate.side[n]]",)
    term = parse_selector("hole.wall[0]^plate.end~~2").terms[0]
    assert term.value == ("hole.wall[0]", "plate.end") and term.k == 2
    term = parse_selector("plate.end~2").terms[0]
    assert term.value == ("plate.end~2",) and term.k is None
    term = parse_selector("sheet.edge[tip]^free").terms[0]
    assert term.value == ("sheet.edge[tip]",) and term.free is True
    term = parse_selector("hole.wall[0]^hole.wall[0]").terms[0]
    assert term.value == ("hole.wall[0]", "hole.wall[0]")  # a seam names its face twice
    term = parse_selector("pat.side[+x,2]").terms[0]
    assert term.value == ("pat.side[+x,2]",)  # + and , inside a KEY belong to the KEY
    term = parse_selector("a.b^c.d^e.f").terms[0]
    assert len(term.value) == 3  # a vertex


def test_edge_names_sort_byte_wise() -> None:
    term = parse_selector("plate.side[n]^plate.side[e]").terms[0]
    assert term.value == ("plate.side[e]", "plate.side[n]")
    assert format_name(term.value, free=term.free, k=term.k) == "plate.side[e]^plate.side[n]"
    assert format_name(["plate.end", "hole.wall[0]"], k=2) == "hole.wall[0]^plate.end~~2"
    assert format_name(["sheet.edge[tip]"], free=True) == "sheet.edge[tip]^free"
    assert format_name(["b.x", "B.x"]) == "B.x^b.x"  # byte order: uppercase first


def test_kind_terms_and_filters() -> None:
    sel = parse_selector("faces(type=cyl|cone, r<3, x>0)")
    assert sel.terms[0].kind == "kind" and sel.terms[0].value == "faces"
    assert sel.terms[0].filters == (
        FilterAst("type", "=", ("cyl", "cone")),
        FilterAst("r", "<", 3.0),
        FilterAst("x", ">", 0.0),
    )
    assert parse_selector("faces(normal=+z~5, area>=10+-0.5)").terms[0].filters == (
        FilterAst("normal", "=", "+z", 5.0),
        FilterAst("area", ">=", 10.0, 0.5),
    )
    assert parse_selector("edges(parallel=x, length>5)").terms[0].filters[0] == FilterAst("parallel", "=", "x")
    assert parse_selector("faces(normal=[0,0.6,0.8])").terms[0].filters[0].value == (0.0, 0.6, 0.8)
    assert parse_selector("edge(near=(0,0,20))").terms[0].filters[0] == FilterAst("near", "=", (0.0, 0.0, 20.0))
    assert parse_selector("vertex(max=z)").terms[0].filters[0] == FilterAst("max", "=", "z")
    box = parse_selector("faces(in=box(0,0,0,10,10,10))").terms[0].filters[0]
    assert box == FilterAst("in", "=", ("box", (0.0, 0.0, 0.0, 10.0, 10.0, 10.0)))
    sphere = parse_selector("faces(in=sphere(0,0,0,5))").terms[0].filters[0]
    assert sphere.value == ("sphere", (0.0, 0.0, 0.0, 5.0))
    filters = parse_selector("faces(of=hole, tag=mount, convex, nth=2, tol=0.01, all)").terms[0].filters
    assert [f.name for f in filters] == ["of", "tag", "convex", "nth", "tol", "all"]
    assert parse_selector("entities(layer=CUT, concave)").terms[0].filters[0] == FilterAst("layer", "=", "CUT")
    assert parse_selector("bodies()").terms[0].filters == ()


def test_other_terms_and_operators() -> None:
    assert parse_selector("face:17@3f9a1c2e").terms[0].value == ("face", 17, "3f9a1c2e")
    assert parse_selector("point(1,2,-3.5)").terms[0].value == (1.0, 2.0, -3.5)
    axis = parse_selector("axis(hole.wall[0])").terms[0]
    assert axis.kind == "axis" and axis.sub.terms[0].value == ("hole.wall[0]",)
    assert parse_selector("plane(plate.end)").terms[0].kind == "plane"
    assert parse_selector("plane:z=-5").terms[0].value == ("z", -5.0)
    assert parse_selector("xy").terms[0].value == "xy"
    assert parse_selector("all").terms[0].kind == "all"
    assert parse_selector("mount").terms[0].kind == "tag"
    sel = parse_selector("(mount + top) - faces(type=plane)")
    assert [t.kind for t in sel.terms] == ["group", "kind"] and sel.ops == ("-",)
    assert sel.terms[0].sub.ops == ("+",)
    sel = parse_selector("faces(of=hole)-hole.wall[0]+top")
    assert sel.ops == ("-", "+")
    assert sel.text == "faces(of=hole)-hole.wall[0]+top"


@pytest.mark.parametrize(
    ("text", "column"),
    [
        ("faces(type=cyl,,r=2)", 16),
        ("faces(type=foo)", 12),
        ("plate.side[e", 11),
        ("a.b.c", 4),
        ("faces(normal=x)", 14),
        ("hole.wall[0]^", 14),
        ("+mount", 1),
        ("mount +", 8),
        ("face:17@3f9a", 9),
        ("faces(bogus=1)", 7),
    ],
)
def test_selector_errors_report_the_column(text: str, column: int) -> None:
    with pytest.raises(CadError) as info:
        parse_selector(text)
    assert info.value.code == "E_REF_SYNTAX"
    assert info.value.column == column  # type: ignore[attr-defined]


def test_entity_ref_error_column_counts_from_the_whole_ref() -> None:
    with pytest.raises(CadError) as info:
        parse_entity_ref("bracket::faces(type=foo)")
    assert info.value.column == 21  # type: ignore[attr-defined]


def test_bare_word_rule() -> None:
    sel = parse_entity_value("mount", has_model=True)
    assert sel.model is None and sel.selector.terms[0].kind == "tag"
    whole = parse_entity_value("other::all", has_model=True)
    assert whole.model.value == "other" and whole.selector.terms[0].kind == "all"
    model = parse_entity_value("other", has_model=False)
    assert model.model.kind == "name" and model.model.value == "other"
    assert model.selector.terms[0].kind == "all"
    picked = parse_entity_value("other::faces(type=cyl)", has_model=False)
    assert picked.model.value == "other" and picked.selector.terms[0].kind == "kind"


def test_planes_and_points_are_never_whole_models() -> None:
    """Regression (review F02): PlaneSpec values (4.2: "plane:z=5", "plane(plate.end)", "xy") on ops without a
    `model` parameter (sketch.rect) are selectors, not model refs; on any op a model-free selector (plane:z=5,
    point(...)) that is no model ref reads as that selector."""
    plane_kinds = ("plane",)
    xy = parse_entity_value("xy", has_model=False, kinds=plane_kinds)
    assert xy.model is None and (xy.selector.terms[0].kind, xy.selector.terms[0].value) == ("plane", "xy")
    z5 = parse_entity_value("plane:z=5", has_model=False, kinds=plane_kinds)
    assert z5.model is None and z5.selector.terms[0].value == ("z", 5.0)
    face = parse_entity_value("plane(plate.end)", has_model=False, kinds=plane_kinds)
    assert face.model is None and face.selector.terms[0].sub.terms[0].value == ("plate.end",)
    other = parse_entity_value("bracket::plane(plate.end)", has_model=False, kinds=plane_kinds)
    assert other.model is not None and other.model.value == "bracket"
    entity_kinds = ("face", "edge", "vertex", "body", "part", "entity", "point", "axis", "plane")  # EntitySel
    free = parse_entity_value("plane:z=5", has_model=False, kinds=entity_kinds)
    assert free.model is None and free.selector.terms[0].kind == "plane"
    point = parse_entity_value("point(1,2,3)", has_model=False, kinds=entity_kinds)
    assert point.model is None and point.selector.terms[0].value == (1.0, 2.0, 3.0)
    whole = parse_entity_value("xy", has_model=False, kinds=entity_kinds)  # the bare-word rule still holds
    assert whole.model is not None and whole.model.value == "xy"
    with pytest.raises(CadError) as info:
        parse_entity_value("faces(type=cyl)", has_model=False, kinds=entity_kinds)  # needs a model
    assert info.value.code == "E_REF_SYNTAX"


def test_deep_nesting_is_a_syntax_error_not_a_crash() -> None:
    """Regression (review F16): parenthesis nesting past MAX_NESTING raises E_REF_SYNTAX (no RecursionError)."""
    from cad_for_ai.core.refs import MAX_NESTING

    ok = "(" * MAX_NESTING + "all" + ")" * MAX_NESTING
    assert parse_selector(ok).terms[0].kind == "group"
    for text in ("(" * 2000 + "all" + ")" * 2000, "plane(" * 150 + "top" + ")" * 150):
        with pytest.raises(CadError) as info:
            parse_selector(text)
        assert info.value.code == "E_REF_SYNTAX" and "nest" in info.value.msg


def test_plain_refs_survive_yaml_safe_load() -> None:
    yaml = pytest.importorskip("yaml")
    refs = ["bracket@v3", "bracket::hole.wall[0]", "fixture:tube:od_mm=20", "box::lid/pin.wall", "r:91ab03c4"]
    for ref in refs:
        assert yaml.safe_load(f"model: {ref}\n") == {"model": ref}
        assert yaml.safe_load(f"- {ref}\n") == [ref]


def test_a_long_list_of_names_is_shown_with_its_number() -> None:
    """A tag on 200 walls is a sum of 200 names: a reply shows the first ones and the number. A "+" inside a name or a
    filter separates nothing, and what is short enough stays as it is."""
    names = [f"h{k}.wall^plate.side[+x]" for k in range(200)]
    shown = brief_selector("+".join(names), 80)
    assert shown == "h0.wall^plate.side[+x]+h1.wall^plate.side[+x]+h2.wall^plate.side[+x]+... (200 in all)"
    assert brief_selector(names[0]) == names[0]
    alone = "faces(in=box(" + ",".join(["1.234567"] * 20) + "))"
    assert brief_selector(alone, 40) == alone[:40] + "..."
