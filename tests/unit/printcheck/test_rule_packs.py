"""The rule packs WP-check ships (data/rules/{fdm.basic,cnc.shop_basic,molding.basic}.json, section 7.5): they load
through the rules-1 schema, name a source, run only check ops, read only metrics their op returns, and their
assertions evaluate as intended on the checks' own results (measure.features stubbed)."""

from __future__ import annotations

import ast
from typing import Any

import pytest

from cad_for_ai.core import expr
from cad_for_ai.core.registry import active
from cad_for_ai.core.resources import load_json
from cad_for_ai.ops.check import cnc as _cnc  # noqa: F401 - registers check.cnc
from cad_for_ai.ops.check import fdm as _fdm  # noqa: F401 - registers check.fdm
from cad_for_ai.ops.check import molding as _molding  # noqa: F401 - registers check.molding
from cad_for_ai.testing import call, stub_op

PACKS = ["fdm.basic", "cnc.shop_basic", "molding.basic"]


def _bare_names(src: str) -> set[str]:
    tree = ast.parse(src, mode="eval")
    called = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    return {
        n.id
        for n in ast.walk(tree)
        if isinstance(n, ast.Name) and n.id not in ("None", "True", "False") and id(n) not in called
    }


@pytest.mark.parametrize("name", PACKS)
def test_pack_is_well_formed(name: str) -> None:
    """Loaded with schema validation; a source; unique ids; check ops only; every bare name a returned metric."""
    pack = load_json("rules", name)
    assert pack["rules"] == name and pack["source"] and pack["version"] == "1.0.0"
    ids = [c["id"] for c in pack["checks"]]
    assert len(ids) == len(set(ids))
    for rule in pack["checks"]:
        spec = active().get(rule["op"])
        assert rule["op"].startswith("check.") and rule["sev"] in ("fail", "warn")
        expr.compile_expr(rule["assert"])
        assert _bare_names(rule["assert"]) <= set(spec.returns), rule["id"]


def _verdicts(pack: dict[str, Any], data: dict[str, Any]) -> dict[str, bool]:
    return {r["id"]: bool(expr.evaluate(expr.compile_expr(r["assert"]), {"data": data})) for r in pack["checks"]}


def _status(rule: dict[str, Any], result: Any) -> str:
    """A rule's status as check.rules documents it (section 7.5, 4.6): a single comparison of a bare metric with a
    number is a check in the metric's unit, near inside the op's accuracy band; anything else is evaluated as a
    boolean (pass or the rule's sev)."""
    from cad_for_ai.core.result import Check, check_status
    from cad_for_ai.core.units import suffix_of

    src = rule["assert"]
    tree = ast.parse(src, mode="eval").body
    cmp = {ast.Eq: "==", ast.LtE: "<=", ast.GtE: ">=", ast.Lt: "<", ast.Gt: ">"}
    if (
        isinstance(tree, ast.Compare)
        and len(tree.ops) == 1
        and type(tree.ops[0]) in cmp
        and isinstance(tree.left, ast.Name)
        and isinstance(tree.comparators[0], ast.Constant)
        and result.data.get(tree.left.id) is not None
    ):
        key = tree.left.id
        check = Check(f"assert.{key}", result.data[key], tree.comparators[0].value, cmp[type(tree.ops[0])])
        check.unit = suffix_of(key) or ""
        check.sev = rule["sev"]
        return check_status(check, result.accuracy)[0]
    ok = bool(expr.evaluate(expr.compile_expr(src), {"data": result.data}))
    return "pass" if ok else rule["sev"]


def test_clean_parts_pass_every_rule() -> None:
    """A clean part passes every rule of its pack, with check.rules' accuracy band: zero-limit areas are written
    round(x, 2) == 0 so that an exact 0 is not "near" a 0 limit. Clean parts: the 10 mm cube (fdm.basic), the
    1 deg drafted box (molding.basic, measure.draft stubbed: nothing below the limit) and the 30 deep pocket with
    r 2.5 corners against a 3 mm end mill (cnc.shop_basic, measure.features stubbed: no holes)."""
    faces = {"cols": ["ref", "min_deg", "max_deg", "area_mm2"], "rows": [["draft_box.wall", 1.0, 1.0, 800.0]]}
    draft = {"min_draft_deg": 1.0, "area_below_mm2": 0.0, "negative_area_mm2": 0.0, "faces": faces}
    holes = {"holes": {"cols": ["ref", "d_mm", "depth_mm"], "rows": []}}
    with stub_op("measure.draft", returns=draft), stub_op("measure.features", returns=holes):
        runs = {
            "fdm.basic": call("check.fdm", model="fixture:cube"),
            "molding.basic": call("check.molding", model="fixture:draft_box"),
            "cnc.shop_basic": call(
                "check.cnc", model="fixture:pocket_block:depth_mm=30,corner_r_mm=2.5", tools=["tool:endmill_3"]
            ),
        }
    for name, result in runs.items():
        pack = load_json("rules", name)
        got = {r["id"]: _status(r, result) for r in pack["checks"]}
        assert set(got.values()) == {"pass"}, (name, got)


def test_cnc_pack_on_pockets() -> None:
    """cnc.shop_basic on the sharp 10 x 10 x 50 pocket: inner radius 0 < 1.5 and ratio 5 > 4 break their rules;
    access, walls and holes hold. The repaired pocket (30 deep, r 2.5 corners, ratio 3) keeps every rule."""
    pack = load_json("rules", "cnc.shop_basic")
    holes = {"holes": {"cols": ["ref", "d_mm", "depth_mm"], "rows": []}}
    with stub_op("measure.features", returns=holes):
        bad = call("check.cnc", model="fixture:pocket_block", tools=["tool:endmill_3"])
        good = call("check.cnc", model="fixture:pocket_block:depth_mm=30,corner_r_mm=2.5", tools=["tool:endmill_3"])
    got = _verdicts(pack, bad.data)
    assert not got["inner_radius"] and not got["pocket_ratio"]
    assert got["access"] and got["thin_wall"] and got["deep_holes"] and got["drill_sizes"]
    assert all(_verdicts(pack, good.data).values())


def test_null_metrics_pass_null_safe_rules() -> None:
    """Rules on metrics that may be null (no neck, no pocket, no holes) are written "x == None or ...": they hold on
    null and evaluate the limit otherwise."""
    pack = load_json("rules", "fdm.basic")
    data = {
        "islands": 0,
        "bodies_off_bed": 0,
        "fits_bed": True,
        "thin_under_1line_mm2": 0.0,
        "z_gap_min_layers": None,
        "overhang_mm2": 0.0,
        "thin_under_2lines_mm2": 0.0,
        "predicted_fill_min_ratio": None,
        "bridge_max_span_mm": None,
    }
    assert all(_verdicts(pack, data).values())
    data["predicted_fill_min_ratio"] = 0.597
    assert not _verdicts(pack, data)["neck_fill"]
