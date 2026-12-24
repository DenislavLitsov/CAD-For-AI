"""Unit tests of $ references (pipeline/refs) and file reading (pipeline/load)."""

from __future__ import annotations

from pathlib import Path

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.quantity import Trust
from cad_for_ai.pipeline import refs
from cad_for_ai.pipeline.load import parse_json, parse_yaml, read_document


def test_parse_dollar() -> None:
    """Roots, item indexes and paths (with list indexes) parse; step() names the step a reference depends on."""
    r = refs.parse_dollar("$mass.data.mass_g")
    assert (r.root, r.index, r.path, r.step) == ("mass", None, ("data", "mass_g"), "mass")
    r = refs.parse_dollar("$load[1].data.sf")
    assert (r.root, r.index, r.path) == ("load", 1, ("data", "sf"))
    r = refs.parse_dollar("$slice.data.objects[2].name")
    assert r.path == ("data", "objects", 2, "name")
    assert refs.parse_dollar("$baseline.mass.data.mass_g").step == "mass"
    assert refs.parse_dollar("$vars.t_mm").step is None
    for bad in ("$", "$Mass", "$vars", "$item[1].x", "$a.b-c", "$baseline"):
        with pytest.raises(CadError) as info:
            refs.parse_dollar(bad)
        assert info.value.code == "E_REF_SYNTAX"


def test_scan_resolve_and_paths() -> None:
    """$ references and = expressions are found and replaced anywhere in nested params; get_path walks mappings
    and lists and names a missing key with did_you_mean."""
    params = {"a": "$x", "b": [1, "=2 + 3", {"c": "$y.data.v"}], "d": "plain"}
    dollars, exprs = refs.scan(params)
    assert dollars == ["$x", "$y.data.v"] and exprs == ["2 + 3"]
    assert refs.is_dynamic(params) and not refs.is_dynamic({"d": "plain", "e": [1, 2]})
    out = refs.resolve_value(params, lambda t: t.upper(), lambda s, unit: eval(s))
    assert out == {"a": "$X", "b": [1, 5, {"c": "$Y.DATA.V"}], "d": "plain"}
    asked = {"load_n": "=a", "size_mm": ["=b", {"x": "=c", "box_h": "=d"}], "count": "=e", "vars": {"wait_h": "=f"}}
    units = refs.resolve_value(asked, str, lambda s, unit: (s, *(symbol for symbol, _ in unit)), declared=True)
    assert units == {
        "load_n": ("a", "n"),
        "size_mm": [("b", "mm"), {"x": ("c", "mm"), "box_h": ("d", "h")}],
        "count": ("e",),
        "vars": {"wait_h": ("f", "h")},
    }
    # a parameter surely ends in its unit, a name that somebody chose may not
    assert refs.unit_of("time_h", declared=True) == refs.unit_of("time_h") == (("h", Trust.SURE),)
    assert refs.unit_of("box_h", declared=True) == (("h", Trust.SURE),) != refs.unit_of("box_h")
    assert refs.unit_of("count", declared=True) == refs.unit_of("count") == ()
    env = {"data": {"mass_g": 50.0, "list": [10, 20]}}
    assert refs.get_path(env, ("data", "list", 1)) == 20
    with pytest.raises(CadError) as info:
        refs.get_path(env, ("data", "mass"), "$m.data.mass")
    assert info.value.code == "E_REF_NOT_FOUND" and "mass_g" in info.value.did_you_mean


def test_json_and_yaml_duplicates(tmp_path: Path) -> None:
    """Duplicate keys are problems, never silently merged (two steps with one id); syntax errors are problems."""
    data, problems = parse_json('{"steps": {"a": {"op": "x"}, "a": {"op": "y"}}}')
    assert problems == ["duplicate key 'a'"] and data["steps"]["a"]["op"] == "y"
    _, problems = parse_json('{"a": }', "p.json")
    assert problems and "not valid JSON" in problems[0]
    data, problems = parse_yaml("steps:\n  a: {op: x}\n  a: {op: y}\n")
    assert problems == ["duplicate key 'a'"]
    path = tmp_path / "p.cadforai.yaml"
    path.write_text("cadforai: 1\nname: p\nsteps:\n  s: {op: model.tag}\n", encoding="utf-8")
    data, problems = read_document(path)
    assert problems == [] and data["steps"]["s"]["op"] == "model.tag"
