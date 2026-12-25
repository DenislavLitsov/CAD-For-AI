"""Acceptance tests of check.regress (section 8.15): regression files of a workspace re-run."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import cad_for_ai as cad
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.testing import call, envelope, fixture_model, stub_op


def _write(ws: Any, cases: list[dict[str, Any]], name: str = "checks.cadforai.json") -> None:
    (Path(ws.root) / name).write_text(json.dumps({"cadforai": 1, "cases": cases}), encoding="utf-8")


def _tag_case(cid: str, asserts: list[str]) -> dict[str, Any]:
    return {
        "id": cid,
        "title": "the top of a cube is one face",
        "op": "model.tag",
        "with": {"model": "fixture:cube", "name": "lid", "select": "faces(normal=+z)"},
        "assert": asserts,
    }


def test_cases_pass_and_fail(ws: Any) -> None:
    """A cube's top is one face (matched == 1 passes, matched == 2 fails): 2 cases, 1 failed, verdict fail."""
    _write(ws, [_tag_case("R-0001", ["matched == 1"]), _tag_case("R-0002", ["matched == 2", "ok"])])
    res = call("check.regress")
    rows = {r[0]: r for r in res.data["cases"]["rows"]}
    assert rows["R-0001"][1] == "pass" and rows["R-0002"][1] == "fail" and rows["R-0002"][2:] == [1, 2]
    assert res.data["failed"] == 1 and res.verdict == "fail"
    assert {c.id for c in res.checks} == {"regress.R-0001", "regress.R-0002[0]", "regress.R-0002[1]"}


def test_near_policy_defaults_to_fail(ws: Any) -> None:
    """A gap of 0.344 against min 0.35 with accuracy 0.01 (margin -0.006, inside the band): the default near_policy
    fail fails the case; near_policy warn makes it near (verdict warn)."""

    def gap(**params: Any) -> Result:
        return Result(data={"min_gap_mm": 0.344}, accuracy={"abs_mm": 0.01})

    base = {"title": "printed gap", "op": "x.regtest.gap", "with": {}, "assert": ["min_gap_mm >= 0.35"]}
    _write(ws, [dict(base, id="strict"), dict(base, id="lenient", near_policy="warn")])
    with stub_op("x.regtest.gap", fn=gap):
        res = call("check.regress")
        strict = call("check.regress", ids=["strict"])
        lenient = call("check.regress", ids=["lenient"])
    rows = {r[0]: r for r in res.data["cases"]["rows"]}
    assert rows["strict"][1] == "fail" and rows["lenient"][1] == "near"
    assert strict.verdict == "fail" and lenient.verdict == "warn"
    assert res.summary == "FAIL 2 cases: 0 pass, 1 near, 1 fail (strict)"  # near is never counted as pass
    (check,) = strict.checks
    assert check.margin == pytest.approx(-0.006) and check.tol == pytest.approx(0.01)


def test_error_envelope_cases_and_ids(ws: Any) -> None:
    """A case may assert on an error envelope (ok == False, error.code); ids select cases; an unknown id is
    E_PARAM_RANGE; a malformed file is E_SCHEMA_INVALID."""
    err_case = {
        "id": "R-0003",
        "title": "a selector matching nothing names it",
        "op": "model.tag",
        "with": {"model": "fixture:cube", "name": "holes", "select": "faces(type=cyl)"},
        "assert": ["ok == False", "error.code == 'E_REF_NOT_FOUND'"],
    }
    _write(ws, [_tag_case("R-0001", ["matched == 1"]), err_case])
    res = call("check.regress", ids=["R-0003"])
    assert [r[:2] for r in res.data["cases"]["rows"]] == [["R-0003", "pass"]] and res.verdict == "pass"
    with pytest.raises(CadError) as info:
        call("check.regress", ids=["R-0009"])
    assert info.value.code == "E_PARAM_RANGE"
    (Path(ws.root) / "bad.cadforai.json").write_text(json.dumps({"cadforai": 1, "cases": [{"id": "x"}]}), "utf-8")
    with pytest.raises(CadError) as info:
        call("check.regress", file="bad.cadforai.json")
    assert info.value.code == "E_SCHEMA_INVALID"


def _table(env: dict[str, Any], *path: str) -> list[dict[str, Any]]:
    table = env
    for key in path:
        table = table[key]
    return [dict(zip(table["cols"], row)) for row in table["rows"]]


def test_a_case_that_cannot_be_judged_tells_why(ws: Any) -> None:
    """A model that is gone, a wrong op, a wrong parameter and a misspelt metric are no fault of the part. Each case is
    `error` with the reason, in the table, in the checks and (the first one) in the summary; a case that is judged and
    fails shows its numbers. All of them fail the run."""
    summary = {"op": "measure.summary", "assert": ["volume_mm3 >= 700"], "with": {"model": "fixture:cube"}}
    _write(
        ws,
        [
            dict(summary, id="fine"),
            dict(summary, id="gone", **{"with": {"model": "rodd"}}),
            dict(summary, id="badop", op="measure.sumary"),
            dict(summary, id="badparam", **{"with": {"modell": "fixture:cube"}}),
            dict(summary, id="typo", **{"assert": ["volume_mm3 >= 1", "volum_mm3 >= 700"]}),
            dict(summary, id="not ok", **{"with": {"model": "rodd"}, "assert": ["ok"]}),
            dict(summary, id="real", **{"assert": ["volume_mm3 >= 1100"]}),
        ],
    )
    env = envelope("check.regress")
    rows = {row["id"]: row for row in _table(env, "data", "cases")}
    said = {
        "gone": ("E_REF_NOT_FOUND", "no model named 'rodd'"),
        "badop": ("E_OP_UNKNOWN", "measure.summary"),
        "badparam": ("E_PARAM_UNKNOWN", "modell"),
        "typo": ("", "unknown name 'volum_mm3' (did you mean volume_mm3?)"),
        "not ok": ("E_REF_NOT_FOUND", "no model named 'rodd'"),
    }
    for cid, words in said.items():
        assert rows[cid]["status"] == ("fail" if cid == "not ok" else "error"), rows[cid]
        assert all(word in rows[cid]["why"] for word in words), rows[cid]
    assert rows["fine"]["why"] is None and rows["fine"]["status"] == "pass"
    assert rows["real"] == {"id": "real", "status": "fail", "value": 1000, "limit": 1100, "why": None}
    checks = {row["id"]: row for row in _table(env, "checks")}
    assert (checks["regress.gone"]["value"], checks["regress.gone"]["limit"]) == ("E_REF_NOT_FOUND", "ok")
    assert checks["regress.typo[0]"]["status"] == "pass" and checks["regress.typo[1]"]["value"] == "E_EXPR_INVALID"
    assert env["verdict"] == "fail" and env["data"]["failed"] == 6
    assert env["summary"].startswith("FAIL 7 cases: 1 pass, 2 fail, 4 error (gone: E_REF_NOT_FOUND: ")
    assert "rodd" in env["summary"]


@op("x.regtest.endless", version="0.1.0", returns={"n": Metric("count", "rounds")})
def endless(ctx: Ctx) -> dict[str, Any]:
    """An op that never ends by itself."""
    while True:
        ctx.check_cancel()
        time.sleep(0.01)


def _within(seconds: float) -> dict[str, Any]:
    """check.regress with a time limit. The answer about the cube is stored before, so a slow computer has it in time."""
    call("check.solid", model="fixture:cube")
    return dict(json.loads(cad.call("check.regress", timeout_s=seconds).to_json("normal")))


@pytest.mark.parametrize(
    "wanted", ["verdict != 'fail'", "verdict not in ('fail', 'incomplete')", "len(findings) == 0", "'W_X' not in warn"]
)
def test_a_case_that_did_not_run_does_not_pass(ws: Any, wanted: str) -> None:
    """The answer of a call that failed has no verdict, no findings and no warnings, so each of these holds for it. Such
    a case is `error` with the reason: no such model, op or parameter, or no time left. On the cube it passes."""
    solid = {"op": "check.solid", "with": {"model": "fixture:cube"}, "assert": [wanted]}
    _write(
        ws,
        [
            dict(solid, id="fine"),
            dict(solid, id="gone", **{"with": {"model": "covr"}}),
            dict(solid, id="badop", op="check.sollid"),
            dict(solid, id="badparam", **{"with": {"modell": "fixture:cube"}}),
            dict(solid, id="late", op="x.regtest.endless", **{"with": {}}),
        ],
    )
    env = _within(3)
    rows = {row["id"]: row for row in _table(env, "data", "cases")}
    assert rows["fine"]["status"] == "pass", env
    for cid, word in (("gone", "covr"), ("badop", "check.solid"), ("badparam", "modell"), ("late", "E_TIMEOUT")):
        assert rows[cid]["status"] == "error" and word in rows[cid]["why"], rows[cid]
    assert env["verdict"] == "fail" and env["data"]["failed"] == 4
    assert env["summary"].startswith("FAIL 5 cases: 1 pass, 4 error (gone: E_REF_NOT_FOUND: ")


def test_a_case_that_expects_an_error(ws: Any) -> None:
    """`ok` and `error` tell that a call has failed, so an assertion on them is judged. Out of time is another matter: it
    says nothing about the call, so only an assertion that names the error is judged then."""
    gone = {"op": "check.solid", "with": {"model": "covr"}}
    late = {"op": "x.regtest.endless", "with": {}}
    _write(
        ws,
        [
            {"id": "refused", **gone, "assert": ["not ok", "len(findings) == 0"]},
            {"id": "which", **gone, "assert": ["error.code == 'E_REF_NOT_FOUND'"]},
            {"id": "late", **late, "assert": ["not ok"]},
        ],
    )
    env = _within(2)
    assert [(r["id"], r["status"]) for r in _table(env, "data", "cases") if r["status"] != "error"] == [
        ("refused", "pass"),
        ("which", "pass"),
    ]
    assert "E_TIMEOUT" in env["summary"], env


@pytest.mark.parametrize(
    ("wanted", "status"),
    [
        ("ok", "error"),
        ("'W_X' not in warn", "error"),
        ("outputs.wall != 0", "error"),
        ("outputs.size >= 900", "pass"),
        ("verdict != 'fail'", "fail"),
        ("verdict == 'fail'", "pass"),
        ("failed[0].error == 'E_REF_NOT_FOUND'", "pass"),
    ],
)
def test_a_recipe_with_a_step_that_did_not_run(ws: Any, wanted: str, status: str) -> None:
    """A recipe answers although one of its steps could not run. What a case says about the other steps is judged, and so
    is one that asks for the failure; the rest would hold for an empty answer and is `error` with the step's reason."""
    recipe = {
        "steps": {
            "wall": {"op": "measure.thickness", "with": {"model": "covr", "limit_mm": 2}},
            "size": {"op": "measure.volume", "with": {"model": "fixture:cube"}},
        },
        "outputs": {"wall": "$wall.data.min_mm", "size": "$size.data.volume_mm3"},
    }
    recipe = {"cadforai": 1, "name": "r", **recipe}
    _write(ws, [{"id": "r", "op": "design.run", "with": {"pipeline": recipe}, "assert": [wanted]}])
    (row,) = _table(envelope("check.regress"), "data", "cases")
    assert row["status"] == status, row
    if status != "pass":
        assert row["why"].startswith("step wall: E_REF_NOT_FOUND: ") and "covr" in row["why"]


_LOST = {"op": "measure.thickness", "with": {"model": "covr", "limit_mm": 2}}
_FOUND = {"op": "measure.volume", "with": {"model": "fixture:cube"}}


@pytest.fixture
def kit(ws: Any) -> Iterator[None]:
    """x.regkit.lid: the wall and the size of a part, made of two steps, of which the first one finds no model."""
    from cad_for_ai.plugins.loader import forget_file, load_file

    returns = {"wall_mm": {"from": "$wall.data.min_mm"}, "size_mm3": {"from": "$size.data.volume_mm3"}}
    op_ = {"name": "x.regkit.lid", "version": "0.1.0", "summary": "Wall and size of the lid"}
    doc = {"cadforai": 1, "op": op_, "inputs": {}, "steps": {"wall": _LOST, "size": _FOUND}, "returns": returns}
    path = Path(ws.root) / "regkit.cadforai.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert load_file(path).status == "ok"
    yield
    forget_file(path)


_STEPS = {"wall": _LOST, "size": _FOUND}
_NESTED = {"cadforai": 1, "name": "n", "outputs": {"wall": "$in.data.wall_mm", "size": "$in.data.size_mm3"}}
_INNER = {"cadforai": 1, "name": "i", "steps": _STEPS, "outputs": {"size": "$size.data.volume_mm3"}}
_GRID = {"pipeline": {"cadforai": 1, "name": "g", "vars": {"k": 1}, "steps": _STEPS}, "grid": {"k": [1, 2]}}
# What holds the step that could not run -> op, parameters, its null metric, what the other step has measured
HOLDERS: dict[str, tuple[str, dict[str, Any], str, str]] = {
    "composite op": ("x.regkit.lid", {}, "wall_mm", "size_mm3"),
    "composite op in a recipe": (
        "design.run",
        {"pipeline": {**_NESTED, "steps": {"in": {"op": "x.regkit.lid"}}}},
        "outputs.wall",
        "outputs.size",
    ),
    "recipe in a recipe": (
        "design.run",
        {
            "pipeline": {
                "cadforai": 1,
                "name": "n",
                "steps": {"in": {"op": "design.run", "with": {"pipeline": _INNER}}, "size": _FOUND},
                "outputs": {"size": "$size.data.volume_mm3"},
            }
        },
        "",
        "outputs.size",
    ),
    "sweep": (
        "design.sweep",
        {**_GRID, "metrics": ["wall.min_mm", "size.volume_mm3"]},
        "rows.rows[1][1]",
        "rows.rows[1][2]",
    ),
}


@pytest.mark.parametrize("holder", HOLDERS)
def test_a_step_that_did_not_run_further_inside(ws: Any, kit: None, holder: str) -> None:
    """The step that finds no model lies in an op made of steps, in a recipe that is a step itself, or in every run of a
    sweep. These answer all the same, and the case says what was wrong as it does for a plain recipe. Only what the other
    step has measured is judged, and an assertion that asks for the failure."""
    op_name, params, lost, size = HOLDERS[holder]
    sweep = holder == "sweep"  # it has no verdict of its own
    wanted = {
        "ok": "error",
        "len(findings) == 0": "error",
        "'W_X' not in warn": "error",
        "verdict != 'fail'": "error" if sweep else "fail",
        "verdict == 'pass'": "error" if sweep else "fail",
        "verdict == 'fail'": "error" if sweep else "pass",
        f"{size} >= 900": "pass",
        **({f"{lost} != 0": "error", f"{lost} >= 2": "error"} if lost else {}),
    }
    _write(ws, [{"id": src, "op": op_name, "with": params, "assert": [src]} for src in wanted])
    rows = {row["id"]: row for row in _table(envelope("check.regress"), "data", "cases")}
    assert {src: row["status"] for src, row in rows.items()} == wanted, rows
    for src, row in rows.items():
        if row["status"] != "pass":
            assert "wall: E_REF_NOT_FOUND: " in row["why"] and "covr" in row["why"], row
        else:
            assert row["why"] is None or src == "verdict == 'fail'", row


def test_the_failed_step_of_a_deep_recipe(ws: Any) -> None:
    """Three recipes inside each other: the reply names the way to the step that could not run in one line, however deep
    it lies, and does not repeat what is in between."""
    recipe: dict[str, Any] = {"lost": _LOST}
    for name in ("c", "b", "a"):
        recipe = {name: {"op": "design.run", "with": {"steps": recipe}}}
    (failed,) = envelope("design.run", steps=recipe)["data"]["failed"]
    assert failed["step"] == "a" and failed["verdict"] == "fail", failed
    assert (failed["inner"]["step"], failed["inner"]["error"]) == ("b > c > lost", "E_REF_NOT_FOUND")
    assert "inner" not in failed["inner"] and "covr" in failed["inner"]["msg"]
    _write(ws, [{"id": "deep", "op": "design.run", "with": {"steps": recipe}, "assert": ["ok"]}])
    (row,) = _table(envelope("check.regress"), "data", "cases")
    assert row["status"] == "error" and row["why"].startswith("step a > b > c > lost: E_REF_NOT_FOUND: "), row


def test_a_sweep_with_some_runs_that_failed(ws: Any) -> None:
    """A sweep is there to find out which variants work. One run that fails is no reason to doubt the others."""
    cut = {"op": "mesh.primitive", "with": {"shape": "box", "size_mm": [10, 10, "$vars.k"]}}
    params = {"pipeline": {"cadforai": 1, "name": "g", "vars": {"k": 1}, "steps": {"c": cut}}, "grid": {"k": [0, 2]}}
    case = {"id": "s", "op": "design.sweep", "with": {**params, "metrics": ["c.volume_mm3"]}}
    _write(ws, [{**case, "assert": ["ok", "rows.rows[1][1] == 200", "rows.rows[0][2] == 'fail'"]}])
    (row,) = _table(envelope("check.regress"), "data", "cases")
    assert row["status"] == "pass", row


def test_a_verdict_that_is_not_the_wanted_one_tells_why(ws: Any) -> None:
    """An assertion on the verdict of an op fails with two words. The op itself says what it has found; a number that is
    compared speaks for itself."""

    def wall(**params: Any) -> Result:
        return Result(data={"min_mm": 0.6}, verdict="fail", summary="FAIL wall 0.6 mm < 0.8 mm at (1, 2, 3)")

    asserts = [
        "verdict == 'pass'",
        "verdict != 'fail'",
        "verdict in ('pass', 'warn')",
        "min_mm >= 0.8",
        "verdict == 'fail'",
    ]
    _write(ws, [{"id": src, "op": "x.regtest.wall", "with": {}, "assert": [src]} for src in asserts])
    with stub_op("x.regtest.wall", fn=wall):
        rows = {row["id"]: row for row in _table(envelope("check.regress"), "data", "cases")}
    assert [rows[src]["status"] for src in asserts] == ["fail"] * 4 + ["pass"]
    assert [rows[src]["why"] for src in asserts] == ["FAIL wall 0.6 mm < 0.8 mm at (1, 2, 3)"] * 3 + [None, None]


def test_a_recipe_with_an_assertion_that_cannot_be_read(ws: Any) -> None:
    """The step ran, but its own assertion names a metric that the op does not return: the reason says so."""
    steps = {"size": {"op": "measure.volume", "with": {"model": "fixture:cube"}, "assert": ["volum_mm3 > 1"]}}
    _write(ws, [{"id": "r", "op": "design.run", "with": {"steps": steps}, "assert": ["verdict == 'pass'"]}])
    (row,) = _table(envelope("check.regress"), "data", "cases")
    assert row["status"] == "fail" and row["why"].startswith("step size: volum_mm3 > 1: unknown name 'volum_mm3'"), row


def test_the_cases_that_need_attention_come_first(ws: Any) -> None:
    """A long table is cut after twelve rows. Of 40 cases the last four are no pass: they lead the table and the checks,
    with their reasons, those that could not be judged before the one that fails. The rest keep the order of the file."""
    size = {"op": "measure.summary", "with": {"model": "fixture:cube"}, "assert": ["volume_mm3 >= 700"]}
    fine = [dict(size, id=f"fine{n}") for n in range(36)]
    small = dict(size, id="small", **{"assert": ["volume_mm3 >= 1100"]})
    gone = [dict(size, id=f"gone{n}", **{"with": {"model": f"lost{n}"}}) for n in range(3)]
    _write(ws, [*fine, small, *gone])
    env = envelope("check.regress")
    rows = _table(env, "data", "cases")
    assert [row["id"] for row in rows] == ["gone0", "gone1", "gone2", "small", *(f"fine{n}" for n in range(8))]
    assert [f"lost{n}" in rows[n]["why"] for n in range(3)] == [True] * 3 and rows[3]["value"] == 1000
    assert [row["id"] for row in _table(env, "checks")][:5] == [
        "regress.gone0", "regress.gone1", "regress.gone2", "regress.small", "regress.fine0",
    ]  # fmt: skip
    assert env["summary"].startswith("FAIL 40 cases: 36 pass, 1 fail, 3 error (gone0: ")


def test_the_reason_column_appears_when_it_is_needed(ws: Any) -> None:
    _write(ws, [_tag_case("R-0001", ["matched == 1"]), _tag_case("R-0002", ["matched == 2"])])
    env = envelope("check.regress")
    assert env["data"]["cases"]["cols"] == ["id", "status", "value", "limit"]


YAML = """\
# reviewed by the owner
cadforai: 1
cases:
  # keep: the lid once leaked
  - {id: R-0001, op: measure.summary, with: {model: 'fixture:cube'}, assert: ['volume_mm3 >= 900']}  # 1000 now
  - id: R-0003
    title: the cube is small
    op: measure.summary
    with:
      model: fixture:cube
    assert:
      - volume_mm3 <= 10   # it is not
# the end
"""


def _add(model: str = "fixture:cube", **more: Any) -> Any:
    env = envelope("measure.summary", model=model)
    return envelope("report.regress", from_result=env["id"], asserts=["volume_mm3 >= 1"], title="Größe: a # b", **more)


def test_a_case_goes_into_the_yaml_file_in_use(ws: Any) -> None:
    """A project that keeps its cases in checks.cadforai.yaml goes on doing so: the new case joins the others there
    under the next id, the comments and the layout of the file stay, and all cases are run."""
    pytest.importorskip("yaml")
    path = Path(ws.root) / "checks.cadforai.yaml"
    for text in (YAML, YAML.replace("\n", "\r\n"), YAML.replace("# the end\n", "description: cubes\n")):
        path.write_bytes(text.encode("utf-8"))
        before = call("check.regress")
        assert before.verdict == "fail" and [r[1] for r in before.data["cases"]["rows"]] == ["fail", "pass"]
        env = _add()
        assert env["ok"] and env["data"]["file"] == path.name and env["data"]["id"] == "R-0004", env
        assert not (Path(ws.root) / "checks.cadforai.json").exists()
        now = path.read_bytes().decode("utf-8")
        added = len(now) - len(text)
        assert any(now[:i] + now[i + added :] == text for i in range(len(text) + 1)), now  # nothing else has changed
        assert now.count("\n") == now.count("\r\n" if "\r\n" in text else "\n") and "Größe" in now
        after = envelope("check.regress")
        rows = [(row["id"], row["status"]) for row in _table(after, "data", "cases")]
        assert rows == [("R-0003", "fail"), ("R-0001", "pass"), ("R-0004", "pass")] and "warn" not in after


OTHER_FORMS = {
    "empty": "cadforai: 1\ncases: []\n",
    "in brackets": """\
cadforai: 1
cases: [{id: R-0001, op: measure.summary, with: {model: 'fixture:cube'}, assert: [ok]}, ]""",
    "no last line end": """\
cadforai: 1
cases:
- id: R-0001
  op: measure.summary
  assert: [ok]
  with:
    model: fixture:cube""",
    "block text": """\
cadforai: 1
cases:
- id: R-0001
  op: measure.summary
  with: {model: 'fixture:cube'}
  assert: [ok]
  source: |
    two
    lines

description: more
""",
    "json": """\
{"cadforai": 1, "cases": [
  {"id": "R-0001", "op": "measure.summary", "with": {"model": "fixture:cube"}, "assert": ["ok"]}]}""",
}


@pytest.mark.parametrize("form", list(OTHER_FORMS))
def test_other_forms_of_a_yaml_file(ws: Any, form: str) -> None:
    """An empty list, a list in brackets, one that is not indented, and JSON text, which earlier versions wrote into a
    YAML file. A file that does not exist yet becomes a YAML file when its name says so."""
    yaml = pytest.importorskip("yaml")
    path, text = Path(ws.root) / "cases.yaml", OTHER_FORMS[form]
    path.write_text(text, encoding="utf-8")
    old = yaml.safe_load(text)["cases"]
    for n in (1, 2):
        env = _add(file="cases.yaml")
        assert env["ok"] and env["data"]["cases"] == len(old) + n, env
    cases = yaml.safe_load(path.read_text(encoding="utf-8"))["cases"]
    assert cases[: len(old)] == old and [c["title"] for c in cases[len(old) :]] == ["Größe: a # b"] * 2
    assert call("check.regress", file="cases.yaml").verdict == "pass"
    env = _add(file="new.yaml")
    assert env["ok"] and (Path(ws.root) / "new.yaml").read_text(encoding="utf-8").startswith(
        "cadforai: 1\ncases:\n- id"
    )


def test_a_yaml_file_whose_last_case_ends_in_an_alias(ws: Any) -> None:
    """The last line refers to a part of the case before, so the new case goes behind the comment at the end."""
    pytest.importorskip("yaml")
    path = Path(ws.root) / "checks.cadforai.yaml"
    text = """\
cadforai: 1
cases:
  - {id: a, op: measure.summary, assert: [ok], with: &cube {model: 'fixture:cube'}}
  - id: b
    op: measure.summary
    assert: [ok]
    with: *cube
# the end
"""
    path.write_text(text, encoding="utf-8")
    assert _add()["ok"]
    assert path.read_text(encoding="utf-8").startswith(text)
    assert [r[:2] for r in call("check.regress").data["cases"]["rows"]] == [
        ["a", "pass"],
        ["b", "pass"],
        ["R-0003", "pass"],
    ]


def test_a_yaml_file_is_never_changed_beyond_the_new_case(ws: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The new text is read back before it is written. When anything but the new case would differ, the file stays as it
    is and the reply is an error."""
    pytest.importorskip("yaml")
    path = Path(ws.root) / "checks.cadforai.yaml"
    path.write_text(YAML, encoding="utf-8")
    monkeypatch.setattr(
        "cad_for_ai.pipeline.regress._with_case", lambda text, case: iter([text, "cadforai: 1\ncases: []"])
    )
    env = _add()
    assert not env["ok"] and env["error"]["code"] == "E_SCHEMA_INVALID" and env["error"]["param"] == "file", env
    assert path.read_text(encoding="utf-8") == YAML


def test_cases_in_two_files_are_all_run(ws: Any) -> None:
    """Earlier versions wrote checks.cadforai.json beside an existing YAML file and numbered it from R-0001 again. Both
    files count now, for check.regress and for the report card, and the reply says that there are two."""
    pytest.importorskip("yaml")
    (Path(ws.root) / "checks.cadforai.yaml").write_text(YAML, encoding="utf-8")
    _write(ws, [_tag_case("R-0001", ["matched == 1"])])
    env = envelope("check.regress")
    assert [row["id"] for row in _table(env, "data", "cases")] == ["R-0003", "R-0001", "yaml:R-0001"]
    assert env["verdict"] == "fail" and [w["code"] for w in env["warn"]] == ["W_CASE_FILES"]
    assert "checks.cadforai.json" in env["warn"][0]["msg"] and "checks.cadforai.yaml" in env["warn"][0]["msg"]
    assert [row[0] for row in call("check.regress", ids=["yaml:R-0001"]).data["cases"]["rows"]] == ["yaml:R-0001"]
    added = _add()
    assert added["data"]["id"] == "R-0004" and added["data"]["file"] == "checks.cadforai.json"
    card = call("report.card", model="fixture:cube", process="cnc")
    assert ["regressions", "check.regress", "fail"] in [row[:3] for row in card.data["groups"]["rows"]]


def test_missing_default_file_is_empty(ws: Any) -> None:
    """Without checks.cadforai.json there is nothing to verify (0 cases, no verdict); a named file that does not
    exist is E_REF_NOT_FOUND."""
    res = call("check.regress")
    assert res.data["cases"]["rows"] == [] and res.data["failed"] == 0 and res.verdict is None
    with pytest.raises(CadError) as info:
        call("check.regress", file="other.cadforai.json")
    assert info.value.code == "E_REF_NOT_FOUND"


def test_r_pipe_0001_strength_versus_fit(ws: Any) -> None:
    """Regression R-pipe-0001 (appendix A: fit and motion passed while strength failed): the case file runs through
    check.regress with measure.clearance stubbed (gap 0.5 >= 0.35 passes); the load intent has no FE evidence, so
    check.intent is incomplete, the pipeline's verdict is incomplete and the case passes; were the clearance to
    fail (0.2), the step's assertions fail and so does the case."""
    source = Path(__file__).resolve().parents[2] / "regression" / "cases" / "R-pipe-0001.json"
    (Path(ws.root) / "checks.cadforai.json").write_bytes(source.read_bytes())
    with stub_op("measure.clearance", returns={"min_gap_mm": 0.5, "interference_mm3": 0.0}) as gaps:
        res = call("check.regress")
    assert res.data["cases"]["rows"][0][:2] == ["R-pipe-0001", "pass"] and res.verdict == "pass"
    assert len(gaps) == 1
    with stub_op("measure.clearance", returns={"min_gap_mm": 0.2, "interference_mm3": 0.0}):
        res = call("check.regress", ids=["R-pipe-0001"])
    assert res.data["cases"]["rows"][0][1] == "fail"


def test_reverify_after_the_model_changed(ws: Any) -> None:
    """check.regress (cadforai verify) re-runs its cases every time: its own cache key cannot see the models its
    cases read (section 4.12). The case tags the top of workspace model "part": a cube has one top face
    (matched == 1 passes); after "part" is saved as two_boxes (two top faces, box_a.top and box_b.top) the same
    verify fails, never a cached pass (each case's own call is cached by its own key, which pins part@vN)."""
    cube, _ = fixture_model("cube")
    pair, _ = fixture_model("two_boxes")
    ws.save(cube, "part", op="test", result=None)
    case = dict(
        _tag_case("R-0001", ["matched == 1"]),
        **{"with": {"model": "part", "name": "lid", "select": "faces(normal=+z)"}},
    )
    _write(ws, [case])
    first = envelope("check.regress", detail="full")
    ws.save(pair, "part", op="test", result=None)
    second = envelope("check.regress", detail="full")
    assert first["verdict"] == "pass" and second["verdict"] == "fail"
    assert second["data"]["cases"]["rows"][0][:3] == ["R-0001", "fail", 2]
    assert not second["meta"].get("cached")
    from cad_for_ai.core.registry import active

    assert active().get("check.regress").cacheable is False
