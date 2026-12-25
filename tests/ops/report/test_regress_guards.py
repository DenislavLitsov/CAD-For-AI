"""What a stored regression case guards (section 8.15): the newest version of the part that was asked about, with the
parameters of that call and no others. A case is replayed before the reply says that it holds."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.registry import active
from cad_for_ai.core.types import ModelRef
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.testing import envelope

# An assertion that holds for the first example of each op with parameters that exclude each other.
HOLDS = {
    "calc.beam": "max_deflection_mm <= 2.1",
    "calc.bolt": "preload_n >= 8000",
    "calc.column": "critical_load_n >= 16000",
    "calc.spring": "rate_n_per_mm <= 1",
    "calc.thermal_expansion": "delta_mm <= 0.12",
    "design.run": "verdict == 'pass'",
    "fit.stackup": "nominal_mm == 30",
    "gcode.read": "layers == 1",
    "io.info": "points == 1",
    "io.read": "points == 1",
    "measure.mass": "mass_g <= 1.3",
    "measure.stability": "stable",
    "mesh.decimate": "tris_after < 5000",
    "mesh.pattern": "volume_mm3 == 3000",
    "mesh.split": "volumes_mm3[0] < 501",
    "model.script": "intents == 1",
    "part.chamfer": "volume_mm3 < 6000",
    "part.hole": "volume_removed_mm3 > 196",
    "part.pattern": "copies == 2",
}


def _ok(op: str, /, **params: Any) -> dict[str, Any]:
    env = envelope(op, detail="full", **params)
    assert env["ok"], env["error"]
    return env


def _box(name: str, z_mm: float) -> str:
    """A plate of 40 x 30 x z_mm: its thinnest wall is z_mm."""
    out = _ok("mesh.primitive", shape="box", size_mm=[40, 30, z_mm], feature="p", save_as=name)["models"]["out"]
    return str(out)


def _cases(ws: Workspace, file: str = "checks.cadforai.json") -> list[dict[str, Any]]:
    return list(json.loads((Path(ws.root) / file).read_text(encoding="utf-8"))["cases"])


def _lock(env: dict[str, Any], *asserts: str, **more: Any) -> dict[str, Any]:
    return _ok("report.regress", from_result=env["id"], asserts=list(asserts), title="guard", **more)


def _verify(**params: Any) -> dict[str, Any]:
    return _ok("check.regress", **params)


def _rows(env: dict[str, Any]) -> list[dict[str, Any]]:
    table = env["data"]["cases"]
    return [dict(zip(table["cols"], row)) for row in table["rows"]]


def _warned(env: dict[str, Any], code: str) -> list[str]:
    return [w["msg"] for w in env.get("warn") or [] if w["code"] == code]


def test_the_list_of_ops_is_complete() -> None:
    names = {name.split("@")[0] for name, entry in active().manifest().items() if entry.stability != "planned"}
    assert sorted(name for name in names if active().get(name).exclusive) == sorted(HOLDS)


@pytest.mark.parametrize("name", sorted(HOLDS))
def test_a_case_that_holds_passes_at_once(ws: Workspace, name: str) -> None:
    """Weight, stability, beams, bolts and all other ops with alternatives: the case holds no unused parameter."""
    spec = active().get(name)
    if "brep" in spec.requires:
        pytest.importorskip("OCP")
    locked = _lock(_ok(name, **spec.examples[0].params), HOLDS[name])
    assert locked["data"]["holds"] is True and "holds now" in locked["summary"], locked
    (case,) = _cases(ws)
    assert None not in case["with"].values() and set(spec.examples[0].params) <= set(case["with"])
    verified = _verify()
    assert verified["verdict"] == "pass" and verified["data"]["failed"] == 0, verified


def test_a_case_of_an_earlier_version_runs_with_its_nulls(ws: Workspace) -> None:
    """Earlier versions stored the unused parameters as null. Such a file runs: 12000 mm3 of PLA weigh 14.88 g."""
    _box("lid", 10)
    asked = {"model": "lid", "material": "material:pla", "density_g_cm3": None, "pose": {}}
    case = {"id": "R-0001", "op": "measure.mass", "with": asked, "assert": ["mass_g <= 15"], "near_policy": "fail"}
    (Path(ws.root) / "checks.cadforai.json").write_text(json.dumps({"cadforai": 1, "cases": [case]}), "utf-8")
    env = _verify()
    assert env["verdict"] == "pass" and _rows(env)[0]["value"] == pytest.approx(14.88), env


@pytest.mark.parametrize("asked", ["cover", "cover@v1", "cover@latest", "result"])
@pytest.mark.parametrize("before", ["", "base", "cover@v1", "cover"])
def test_the_part_that_was_asked_about_is_guarded(ws: Workspace, before: str, asked: str) -> None:
    """base and cover are equal at first, 3 mm thick. The wall of the cover is locked in, in every way the cover can be
    named, also when the answer is already stored for the other part or another spelling. The reply names the cover as
    the guarded part, and the case fails when the cover becomes 1 mm thick."""
    _box("base", 3)
    made = _ok("mesh.primitive", shape="box", size_mm=[40, 30, 3], feature="p", save_as="cover")
    if before:
        _ok("measure.thickness", model=before, limit_mm=2)
    model = made["id"] if asked == "result" else asked
    locked = _lock(_ok("measure.thickness", model=model, limit_mm=2), "min_mm >= 2")
    assert locked["data"]["guards"] == ["cover"] and "cover" in locked["summary"], locked
    assert _cases(ws)[0]["with"]["model"] == "cover"
    assert _verify()["verdict"] == "pass"
    _box("cover", 1)
    env = _verify()
    assert env["verdict"] == "fail" and _rows(env)[0]["value"] == pytest.approx(1), env
    _box("cover", 5)
    assert _verify()["verdict"] == "pass"


def test_a_version_can_be_pinned_on_purpose(ws: Workspace) -> None:
    """pinned=true keeps the version that was measured: the case goes on checking v1, says so when it is written, and
    is not warned about later."""
    _box("cover", 3)
    locked = _lock(_ok("measure.thickness", model="cover", limit_mm=2), "min_mm >= 2", pinned=True)
    assert locked["data"]["guards"] == ["cover@v1"] and "cover@v1" in locked["summary"], locked
    assert _cases(ws)[0]["with"]["model"] == "cover@v1"
    _box("cover", 1)
    env = _verify()
    assert env["verdict"] == "pass" and not env.get("warn"), env


@pytest.mark.parametrize(
    ("a", "b", "kept"),
    [
        ("cover@v1", "cover", ("cover@v1", "cover")),
        ("cover", "cover@v1", ("cover", "cover@v1")),
        ("cover@v1", "cover@v2", ("cover@v1", "cover")),
        ("cover@v2", "cover@v1", ("cover", "cover@v1")),
        ("base@v1", "cover@v2", ("base", "cover")),
    ],
)
def test_a_comparison_keeps_the_version_it_compares_with(ws: Workspace, a: str, b: str, kept: tuple[str, str]) -> None:
    """The new cover against an approved one: without the version the case would compare the part with itself and could
    never fail. All plates are 3 mm at first, so every spelling asks about equal models; the stored answer of one
    direction must not stand in for the other. At 5 mm the outsides lie 1 mm apart, and the case fails."""
    for name in ("base", "cover"):
        _box(name, 3)
    _box("cover", 2)
    _box("cover", 3)  # v3 has the content of v1
    _ok("measure.deviation", a=b, b=a)
    _box("cover", 3)
    locked = _lock(_ok("measure.deviation", a=a, b=b), "hausdorff_mm < 0.6")
    stored = _cases(ws)[0]["with"]
    assert (stored["a"], stored["b"]) == kept, stored
    assert locked["data"]["guards"] == list(dict.fromkeys(kept)) and locked["data"]["holds"] is True
    _box("cover", 5)
    env = _verify()
    assert env["verdict"] == "fail" and _rows(env)[0]["value"] == pytest.approx(1), env


def test_an_old_file_that_checks_an_old_version_says_so(ws: Workspace) -> None:
    """A file written by an earlier version names cover@v1. It runs as it stands; the moment a newer cover exists the
    pass is one about the past, and the reply says so at every detail level."""
    _box("cover", 3)
    case = {
        "id": "R-0001", "op": "measure.thickness", "with": {"model": "cover@v1", "limit_mm": 2}, "assert": ["min_mm >= 2"],
    }  # fmt: skip
    (Path(ws.root) / "checks.cadforai.json").write_text(json.dumps({"cadforai": 1, "cases": [case]}), "utf-8")
    env = _verify()
    assert env["verdict"] == "pass" and not _warned(env, "W_CASE_PINNED"), env
    _box("cover", 1)
    for detail in ("summary", "normal"):
        env = envelope("check.regress", detail=detail)
        assert env["verdict"] == "pass" and "(fixed version)" in env["summary"], env
    (said,) = _warned(env, "W_CASE_PINNED")
    assert "R-0001" in said and "cover@v1" in said and "cover@v2" in said
    card = _ok("report.card", model="cover", process="cnc")
    assert _warned(card, "W_CASE_PINNED")


_WALL = {"op": "measure.thickness", "with": {"model": "$vars.part", "limit_mm": 2}, "assert": ["min_mm >= 2"]}
_RECIPE = {"cadforai": 1, "name": "p", "vars": {"part": "cover@v1"}, "steps": {"wall": _WALL}}


@pytest.mark.parametrize(
    ("asked", "guards"),
    [
        ({"steps": {"wall": {**_WALL, "with": {"model": "cover@v1", "limit_mm": 2}}}}, ["cover@v1"]),
        ({"steps": {"wall": {**_WALL, "with": {"model": "cover", "limit_mm": 2}}}}, ["cover"]),
        ({"pipeline": _RECIPE}, ["cover@v1"]),
        ({"pipeline": json.dumps(_RECIPE)}, ["cover@v1"]),
        ({"pipeline": "wall.cadforai.json"}, ["cover@v1"]),
        (
            {
                "steps": {
                    "make": {"op": "model.transform", "with": {"model": "cover", "scale": 2}, "save": "lid"},
                    "wall": {**_WALL, "with": {"model": "lid", "limit_mm": 2}, "needs": ["make"]},
                }
            },
            ["cover"],
        ),
    ],
    ids=["in a step", "without a version", "in a variable", "in a text", "in a file", "a model of its own"],
)
def test_the_parts_that_a_recipe_names(ws: Workspace, asked: dict[str, Any], guards: list[str]) -> None:
    """What a recipe names was written into it, so it stays as it is. The reply lists the parts, and when one is named
    with its version it says that later versions are not checked, unless that is meant."""
    _box("cover", 3)
    (Path(ws.root) / "wall.cadforai.json").write_text(json.dumps(_RECIPE), encoding="utf-8")
    env = _ok("design.run", **asked)
    locked = _lock(env, "verdict == 'pass'")
    fixed = guards == ["cover@v1"]
    assert locked["data"]["guards"] == guards and bool(_warned(locked, "W_CASE_PINNED")) is fixed, locked
    assert not _warned(_lock(env, "verdict == 'pass'", pinned=True, file="meant.json"), "W_CASE_PINNED")
    _box("cover", 1.5)  # the lid made of it is 3 mm thick
    verified = _verify()
    assert verified["verdict"] == ("pass" if fixed or "make" in str(asked) else "fail"), verified
    assert bool(_warned(verified, "W_CASE_PINNED")) is fixed
    assert not _warned(_verify(file="meant.json"), "W_CASE_PINNED")


def _wall(model: str, **more: Any) -> dict[str, Any]:
    return {"op": "measure.thickness", "with": {"model": model, "limit_mm": 2}, "assert": ["min_mm >= 2"], **more}


def _moved(model: str, **more: Any) -> dict[str, Any]:
    return {"op": "model.transform", "with": {"model": model, "translate_mm": [0, 0, 1]}, **more}


_LOADS = """
import cad_for_ai as cad

def build():
    part = cad.load("{model}")
    assert part.volume_mm3() > 2399
    return part
"""
_AGAINST = {"op": "measure.deviation", "with": {"a": "$vars.old", "b": "cover"}, "assert": ["hausdorff_mm < 0.6"]}
# Recipes about the cover: OLD stands for cover@v2, RESULT for the id of the result that made it.
_FIXED = {
    "a result id": {"wall": _wall("RESULT")},
    "saved as cover": {"move": _moved("OLD", save="cover"), "wall": _wall("$move")},
    "save_as cover": {
        "move": {"op": "model.transform", "with": {"model": "OLD", "translate_mm": [0, 0, 1], "save_as": "cover"}},
        "wall": _wall("$move"),
    },
    "a step called cover": {"cover": _moved("OLD"), "wall": _wall("$cover")},
    "a result id, saved as cover": {"move": _moved("RESULT", save="cover"), "wall": _wall("$move")},
    "a variable, saved as cover": {"vars": {"part": "OLD"}, "move": _moved("$vars.part", save="cover")},
    "for each of a list": {"wall": _wall("$item.part", foreach={"part": ["OLD"]})},
    "the newest one in another step": {"wall": _wall("OLD"), "size": _moved("cover", save="other")},
    "a variable, and the newest one": {"vars": {"part": "OLD"}, "wall": _wall("$vars.part"), "size": _moved("cover")},
    "a recipe in the recipe": {"inner": {"op": "design.run", "with": {"steps": {"wall": _wall("OLD")}}}},
    "a script": {"make": {"op": "model.script", "with": {"source": _LOADS.replace("{model}", "OLD")}}},
    # there is nothing to repair, so the result has the very content of what it was made from
    "an edit without effect": {"mend": {"op": "mesh.repair", "with": {"model": "OLD"}}, "wall": _wall("$mend")},
}
_OPEN = {
    "saved as cover": {"move": _moved("cover", save="cover"), "wall": _wall("$move")},
    "a step called cover": {"cover": _moved("cover"), "wall": _wall("$cover")},
    "a variable": {"vars": {"part": "cover"}, "wall": _wall("$vars.part")},
    "a script": {"make": {"op": "model.script", "with": {"source": _LOADS.replace("{model}", "cover")}}},
    "an edit without effect": {"mend": {"op": "mesh.repair", "with": {"model": "cover"}}, "wall": _wall("$mend")},
    # the check names the version it looks at in the calls it makes itself
    "a check of its requirements": {
        "ask": {"op": "check.intent", "with": {"model": "cover"}, "assert": ["failed == 0"]}
    },
}


def _recipe(steps: dict[str, Any], made: dict[str, Any]) -> dict[str, Any]:
    recipe = {"cadforai": 1, "name": "p", "vars": steps.get("vars", {})}
    recipe["steps"] = {key: step for key, step in steps.items() if key != "vars"}
    text = json.dumps(recipe).replace("OLD", made["models"]["out"]).replace("RESULT", made["id"])
    return dict(json.loads(text))


def _cover(z_mm: float) -> dict[str, Any]:
    """The cover, 40 x 30 x z_mm, which has to be 2 mm thick."""
    _ok("mesh.primitive", shape="box", size_mm=[40, 30, z_mm], feature="p", save_as="cover")
    asked = {"op": "measure.thickness", "with": {"limit_mm": 2}, "assert": ["min_mm >= 2"]}
    return _ok("model.intent", model="cover", kind="assert", targets=[], params=asked)


@pytest.mark.parametrize("steps", _FIXED.values(), ids=_FIXED)
def test_a_recipe_that_checks_a_fixed_version_says_so(ws: Workspace, steps: dict[str, Any]) -> None:
    """The recipe reads one version of the cover, in every way that can be written, also when it makes a cover itself or
    reads the newest one in another step. It passes whatever becomes of the cover, so the reply says so when the case is
    stored and again at every check, once there is another cover. Not when it is meant."""
    made = _cover(3)
    env = _ok("design.run", pipeline=_recipe(steps, made))
    locked = _lock(env, "verdict != 'fail'")
    assert "cover@v2" in locked["data"]["guards"], locked
    (said,) = _warned(locked, "W_CASE_PINNED")
    assert "cover@v2" in said and "R-0001" in said
    made_another = len(ws.models("cover")) > 2  # the recipe itself, when it was run above
    assert bool(_warned(_verify(), "W_CASE_PINNED")) is made_another
    assert not _warned(_lock(env, "verdict != 'fail'", pinned=True, file="meant.json"), "W_CASE_PINNED")
    _cover(1)
    for _ in range(2):
        verified = _verify()
        (said,) = _warned(verified, "W_CASE_PINNED")
        assert verified["verdict"] == "pass" and "cover@v2" in said, verified
        assert f"cover@v{len(ws.models('cover'))}" in said
    assert not _warned(_verify(file="meant.json"), "W_CASE_PINNED")


@pytest.mark.parametrize("steps", _OPEN.values(), ids=_OPEN)
def test_a_recipe_that_follows_the_part(ws: Workspace, steps: dict[str, Any]) -> None:
    """The recipe names the cover without a version: `guards` has it, nothing is warned about, and the case fails when
    the cover becomes 1 mm thick (a volume of 1200 mm3)."""
    env = _ok("design.run", pipeline=_recipe(steps, _cover(3)))
    locked = _lock(env, "verdict != 'fail'")
    assert locked["data"]["guards"] == ["cover"] and not _warned(locked, "W_CASE_PINNED"), locked
    _cover(1)
    verified = _verify()
    assert verified["verdict"] == "fail" and not _warned(verified, "W_CASE_PINNED"), verified


def test_a_recipe_that_compares_two_versions(ws: Workspace) -> None:
    """One step compares the approved cover with the newest one: that is no case about the past, so there is no warning,
    and it fails when the cover changes (5 mm: the outsides lie 1 mm apart)."""
    made = _cover(3)
    against = {**_AGAINST, "with": {"a": "OLD", "b": "cover"}}
    for n, steps in enumerate(({"against": against}, {"vars": {"old": "OLD"}, "against": _AGAINST})):
        locked = _lock(_ok("design.run", pipeline=_recipe(steps, made)), "verdict == 'pass'", file=f"{n}.json")
        assert "cover" in locked["data"]["guards"] and not _warned(locked, "W_CASE_PINNED"), locked
    _box("cover", 5)
    for n in (0, 1):
        verified = _verify(file=f"{n}.json")
        assert verified["verdict"] == "fail" and not _warned(verified, "W_CASE_PINNED"), verified


def test_a_script_that_loads_a_fixed_version(ws: Workspace) -> None:
    """The same for a script that is a case itself: only its run tells which models it reads."""
    _cover(3)
    for model in ("cover@v2", "cover"):
        locked = _lock(_ok("model.script", source=_LOADS.format(model=model)), "ok", file=f"{model[:6]}.json")
        assert locked["data"]["guards"] == [model]
        assert bool(_warned(locked, "W_CASE_PINNED")) is (model != "cover")


def test_a_case_about_a_part_in_the_trash(ws: Workspace) -> None:
    """The case keeps checking a version of a part that is no longer in the project. The reply says so."""
    _box("cover", 3)
    case = {"id": "R-0001", "op": "measure.thickness", "with": {"model": "cover@v1", "limit_mm": 2}}
    _write(ws, {**case, "assert": ["min_mm >= 2"]})
    entry = ws.models("cover")[-1]
    assert ws.set_trashed("cover", v=entry["v"], expected=entry["hash"], trashed=True)
    env = _verify()
    (said,) = _warned(env, "W_CASE_PINNED")
    assert env["verdict"] == "pass" and "cover@v1" in said and "Trash" in said, env


def test_a_recipe_that_adds_a_case_can_be_one(ws: Workspace) -> None:
    """A recipe measures a cube and locks the result in. As a case it runs at every check, but a check adds no case."""
    steps = {
        "size": {"op": "measure.summary", "with": {"model": "fixture:cube"}},
        "lock": {
            "op": "report.regress",
            "with": {"from_result": "$size.id", "asserts": ["volume_mm3 >= 900"], "title": "not too small"},
            "assert": ["holds"],
        },
    }
    locked = _lock(_ok("design.run", steps=steps), "verdict == 'pass'")
    assert locked["data"]["id"] == "R-0002" and len(_cases(ws)) == 2
    before = (Path(ws.root) / "checks.cadforai.json").read_bytes()
    for _ in range(2):
        assert _verify()["verdict"] == "pass"
        assert (Path(ws.root) / "checks.cadforai.json").read_bytes() == before


@op("x.guards.lock", version="1.0.0", returns={"case": Metric("str", "the case")})
def lock_volume(ctx: Ctx, model: ModelRef) -> dict[str, Any]:
    """Lock in that a part does not become smaller.

    Args:
        model: the part.
    """
    now = ctx.call("measure.volume", model=model)
    full = envelope("measure.volume", model=model)
    asked = {"from_result": full["id"], "asserts": [f"volume_mm3 >= {now.data['volume_mm3']}"], "title": "no less"}
    return {"case": ctx.call("report.regress", **asked).data["id"]}


def test_an_op_that_locks_in_a_case_for_the_user(ws: Workspace) -> None:
    """Somebody's own op may lock in results: called by the user it adds the case to the file."""
    _box("cover", 3)
    assert _ok("x.guards.lock", model="cover")["data"]["case"] == "R-0001"
    assert [case["with"]["model"] for case in _cases(ws)] == ["cover"] and _verify()["verdict"] == "pass"


def test_a_part_that_changed_after_the_measurement(ws: Workspace) -> None:
    """The result is about the 3 mm cover; meanwhile the cover has 1 mm. The case guards the newest cover, so it does
    not hold now, and the reply says which part it looked at."""
    _box("cover", 3)
    measured = _ok("measure.thickness", model="cover@v1", limit_mm=2)
    _box("cover", 1)
    locked = _lock(measured, "min_mm >= 2")
    assert locked["data"]["holds"] is False
    assert "does not hold" in locked["summary"] and "cover@v2" in locked["summary"], locked["summary"]


@pytest.mark.brep
def test_an_edit_that_replaced_the_part_itself(ws: Workspace) -> None:
    """A chamfer without save_as makes the next version of the part. On that version the edge is gone, so the edit cannot
    be repeated there. The error says which versions it is about, and the way out that it names works."""
    _ok("part.primitive", shape="box", size_mm=[40, 30, 20], feature="p", save_as="block")
    edited = _ok("part.chamfer", model="block", edges="p.top^p.side[+x]", distance_mm=1)
    assert edited["models"]["out"] == "block@v2"
    asked = {"from_result": edited["id"], "asserts": ["volume_mm3 < 24000"], "title": "the chamfer fits"}
    bad = envelope("report.regress", **asked)
    assert not bad["ok"] and bad["error"]["code"] == "E_REF_NOT_FOUND", bad
    assert "block@v1" in bad["error"]["msg"] and "block@v2" in bad["error"]["msg"]
    assert "pinned=true" in bad["error"]["fix"] and "block@v1" in bad["error"]["fix"]
    locked = _ok("report.regress", **asked, pinned=True)
    assert locked["data"]["holds"] is True and locked["data"]["guards"] == ["block@v1"]
    assert _verify()["verdict"] == "pass"


def test_a_case_that_cannot_run_is_not_stored(ws: Workspace) -> None:
    """The part is gone from the project by the time the result is locked in: the reply is the real error, and no case
    is written that would fail for ever."""
    _box("cover", 3)
    measured = _ok("measure.thickness", model="cover", limit_mm=2)
    entry = ws.models("cover")[-1]
    assert ws.set_trashed("cover", v=entry["v"], expected=entry["hash"], trashed=True)
    env = envelope("report.regress", from_result=measured["id"], asserts=["min_mm >= 2"], title="guard")
    assert not env["ok"] and env["error"]["code"] == "E_REF_NOT_FOUND" and "Trash" in env["error"]["msg"], env
    assert not (Path(ws.root) / "checks.cadforai.json").exists()


@pytest.mark.parametrize("wanted", ["verdict != 'fail'", "len(findings) == 0", "'W_X' not in warn"])
def test_an_empty_answer_does_not_hold(ws: Workspace, wanted: str) -> None:
    """The part has been checked and is gone. Each of these assertions is true of an answer that is not there, and none
    may be stored as a case that holds."""
    _box("cover", 3)
    checked = _ok("check.fdm", model="cover")
    assert _lock(checked, wanted, file="there.json")["data"]["holds"] is True
    entry = ws.models("cover")[-1]
    assert ws.set_trashed("cover", v=entry["v"], expected=entry["hash"], trashed=True)
    env = envelope("report.regress", from_result=checked["id"], asserts=[wanted], title="guard")
    assert not env["ok"] and env["error"]["code"] == "E_REF_NOT_FOUND" and "Trash" in env["error"]["msg"], env
    assert not (Path(ws.root) / "checks.cadforai.json").exists()


def test_a_recipe_that_cannot_finish_tells_why(ws: Workspace) -> None:
    """The part that a recipe measures is gone. The run itself answers with the verdict fail; the reason is the error of
    its step, also when the assertion reads an output that is missing then."""
    _box("cover", 3)
    steps = {"wall": {"op": "measure.thickness", "with": {"model": "cover", "limit_mm": 2}}}
    recipe = {"cadforai": 1, "name": "p", "steps": steps, "outputs": {"min_mm": "$wall.data.min_mm"}}
    env = _ok("design.run", pipeline=recipe)
    for wanted in ("verdict != 'fail'", "outputs.min_mm >= 2"):
        assert _lock(env, wanted)["data"]["holds"] is True
    entry = ws.models("cover")[-1]
    assert ws.set_trashed("cover", v=entry["v"], expected=entry["hash"], trashed=True)
    verified = _verify()
    assert [row["status"] for row in _rows(verified)] == ["error", "fail"], verified
    for row in _rows(verified):
        assert row["why"].startswith("step wall: E_REF_NOT_FOUND") and "Trash" in row["why"], row
    assert "step wall: E_REF_NOT_FOUND" in verified["summary"]
    late = _lock(env, "verdict != 'fail'")
    assert late["data"]["holds"] is False and "step wall: E_REF_NOT_FOUND" in late["summary"], late
    bad = envelope("report.regress", from_result=env["id"], asserts=["outputs.min_mm >= 2"], title="guard")
    assert not bad["ok"] and bad["error"]["code"] == "E_REF_NOT_FOUND" and "step wall" in bad["error"]["msg"], bad


def test_an_op_that_knows_a_default_from_a_choice(ws: Workspace) -> None:
    """check.laser passes over the project's default filament, but refuses it as the stock that somebody chose for an
    acrylic profile. The case leaves the default out then, so it can run; else it keeps the material that was used."""
    env = _ok("check.laser", target="fixture:part_rect:w_mm=50,h_mm=50", cut2d="cut2d:co2_60w_acrylic_3mm")
    locked = _lock(env, f"verdict == '{env['verdict']}'")
    assert locked["data"]["holds"] is True and "material" not in _cases(ws)[0]["with"], locked
    assert _verify()["verdict"] == "pass"
    _box("lid", 10)
    _lock(_ok("measure.mass", model="lid"), "mass_g <= 15")
    assert _cases(ws)[1]["with"]["material"] == "material:pla"


def test_a_result_about_a_model_in_memory(ws: Workspace) -> None:
    """Python code can measure a model that has never been saved. A case could not find it again, so the reply says to
    save it first."""
    from cad_for_ai.testing import fixture_model

    env = _ok("measure.volume", model=fixture_model("cube")[0])
    bad = envelope("report.regress", from_result=env["id"], asserts=["volume_mm3 >= 1"], title="guard")
    assert not bad["ok"] and bad["error"]["param"] == "from_result", bad
    assert "in memory" in bad["error"]["msg"] and "cad.save" in bad["error"]["fix"]


@pytest.mark.brep
def test_a_case_about_warnings(ws: Workspace) -> None:
    """An assertion on `warn` reads the codes of the warnings that the call gives. It read an empty list, so a case that
    forbids a warning always passed. The second check takes the answer from the store."""
    _ok("part.primitive", shape="box", size_mm=[20, 16, 5], feature="p", save_as="plate")
    env = _ok("check.fdm", model="plate")
    assert _warned(env, "W_AUTO_TESSELLATED"), env
    assert _lock(env, "'W_AUTO_TESSELLATED' in warn")["data"]["holds"] is True
    assert _lock(env, "'W_AUTO_TESSELLATED' not in warn")["data"]["holds"] is False
    for _ in range(2):
        assert {row["id"]: row["status"] for row in _rows(_verify())} == {"R-0001": "pass", "R-0002": "fail"}


def test_a_misspelt_metric_is_refused(ws: Workspace) -> None:
    """volum_mm3 is no metric of measure.summary: the error names the right one, and nothing is stored."""
    env = _ok("measure.summary", model="fixture:cube")
    for wrong in ("volum_mm3 >= 100", "data.volum_mm3 >= 100", "volume_mm3 >= 100 and volum_mm3 < 2000"):
        bad = envelope("report.regress", from_result=env["id"], asserts=["volume_mm3 >= 1", wrong], title="guard")
        assert not bad["ok"] and bad["error"]["code"] == "E_EXPR_INVALID", bad
        assert "volum_mm3" in bad["error"]["msg"] and bad["error"]["did_you_mean"] == ["volume_mm3"]
    assert not (Path(ws.root) / "checks.cadforai.json").exists()


@pytest.mark.parametrize("op", ["report.card", "check.regress", "report.regress"])
def test_what_runs_the_cases_cannot_be_one(ws: Workspace, op: str) -> None:
    """A report card runs the regression cases. As a case it would run itself, so it is refused with advice."""
    measured = _ok("measure.summary", model="fixture:cube")
    asked = {
        "report.card": {"model": "fixture:cube", "process": "cnc"},
        "check.regress": {},
        "report.regress": {
            "from_result": measured["id"],
            "asserts": ["volume_mm3 >= 1"],
            "title": "x",
            "file": "o.json",
        },
    }[op]
    env = _ok(op, **asked)
    bad = envelope("report.regress", from_result=env["id"], asserts=["ok"], title="stays green")
    assert not bad["ok"] and bad["error"]["code"] == "E_PARAM_RANGE" and bad["error"]["param"] == "from_result", bad
    assert op in bad["error"]["msg"] and "measure." in bad["error"]["fix"]
    assert not (Path(ws.root) / "checks.cadforai.json").exists()


@pytest.fixture
def runs(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """How often each op ran, inner calls included."""
    from cad_for_ai.core import execute

    counted: dict[str, int] = {}
    run = execute._run_in_process

    def count(spec: Any, params: Any, ctx: Any) -> Any:
        counted[spec.name] = counted.get(spec.name, 0) + 1
        return run(spec, params, ctx)

    monkeypatch.setattr(execute, "_run_in_process", count)
    return counted


def _write(ws: Workspace, *cases: dict[str, Any]) -> None:
    (Path(ws.root) / "checks.cadforai.json").write_text(json.dumps({"cadforai": 1, "cases": cases}), "utf-8")


def test_cards_that_earlier_versions_have_locked(ws: Workspace, runs: dict[str, int]) -> None:
    """The cards of two parts are cases of an old file, and so is a recipe that ends with a card. Each card runs once per
    run of the cases, without the cases in it, and passes; the card itself shows the cases as one of its groups."""
    for name in ("base", "lid"):
        _box(name, 10)
        size = {"max_size_mm": [40, 30, 10]}
        _ok("model.intent", model=name, kind="envelope", targets=["all"], params=size)
    cards = [{"model": name, "process": "cnc"} for name in ("base", "lid")]
    recipe = {"steps": {"card": {"op": "report.card", "with": {**cards[0], "run_fe": False}}}}
    _write(
        ws,
        *({"id": c["model"], "op": "report.card", "with": c, "assert": ["verdict == 'pass'"]} for c in cards),
        {"id": "recipe", "op": "design.run", "with": recipe, "assert": ["verdict == 'pass'"]},
    )
    env = _verify()
    assert env["verdict"] == "pass" and [row["status"] for row in _rows(env)] == ["pass"] * 3, env
    assert runs["check.regress"] == 1 and runs["report.card"] == 3
    card = _ok("report.card", **cards[0])
    groups = {row[0]: row[2] for row in card["data"]["groups"]["rows"]}
    assert card["verdict"] == "pass" and groups["regressions"] == "pass", card
    assert runs["check.regress"] == 2 and runs["report.card"] == 7


def test_cases_that_run_the_cases(ws: Workspace, runs: dict[str, int]) -> None:
    """An old file whose cases run the file again, directly and in a recipe. They cannot be judged and say why; the
    others are judged. Another file may be run by a case."""
    fine = {"op": "measure.summary", "with": {"model": "fixture:cube"}, "assert": ["volume_mm3 == 1000"]}
    (Path(ws.root) / "other.json").write_text(json.dumps({"cadforai": 1, "cases": [{"id": "in", **fine}]}), "utf-8")
    recipe = {"steps": {"again": {"op": "check.regress"}}}
    again = [{"id": f"again{i}", "op": "check.regress", "with": {}, "assert": ["failed == 0"]} for i in range(4)]
    _write(
        ws,
        {"id": "fine", **fine},
        *again,
        {"id": "recipe", "op": "design.run", "with": recipe, "assert": ["verdict == 'pass'"]},
        {"id": "other", "op": "check.regress", "with": {"file": "other.json"}, "assert": ["failed == 0"]},
    )
    env = _verify()
    rows = {row["id"]: row for row in _rows(env)}
    assert rows["fine"]["status"] == rows["other"]["status"] == "pass" and rows["recipe"]["status"] == "fail", rows
    for case in again:
        assert rows[case["id"]]["status"] == "error"
        assert "check.regress would run itself again" in rows[case["id"]]["why"]
    assert runs["check.regress"] <= 13, "one more round in the recipe, where the call belongs to a step"


def test_a_worker_knows_that_it_works_for_a_case(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    """A case runs a recipe, a step of it goes to a worker process, and a requirement checked there asks for a card. The
    card has four groups: it leaves the cases out, although check.regress runs in another process."""
    import cad_for_ai as cad
    from cad_for_ai.runner.pool import Pool, shutdown_pool

    sent: list[str] = []
    submit = Pool.submit

    def noted(self: Pool, op: str, *args: Any, **kwargs: Any) -> Any:
        sent.append(op.split("@")[0])
        return submit(self, op, *args, **kwargs)

    monkeypatch.setattr(Pool, "submit", noted)
    _box("other", 5)
    _box("part", 10)
    card = {"model": "other", "process": "cnc"}
    params = {"op": "report.card", "with": card, "assert": ["checks_run == 4"]}
    _ok("model.intent", model="part", kind="assert", targets=[], params=params)
    recipe = {"steps": {"look": {"op": "check.intent", "with": {"model": "part"}}}}
    _write(ws, {"id": "R-1", "op": "design.run", "with": recipe, "assert": ["verdict == 'pass'"]})
    try:
        env = cad.call("check.regress")
    finally:
        shutdown_pool()
    assert env.ok and env.verdict == "pass", (env.error, env.data)
    assert sent == ["check.intent"]


def test_a_requirement_that_asks_for_the_card_of_its_own_part(ws: Workspace, runs: dict[str, int]) -> None:
    """The card checks the requirements, and one of them asks for the card. The check ends in the second round."""
    params = {"op": "report.card", "with": {"process": "cnc"}, "assert": ["verdict == 'pass'"]}
    _box("part", 10)
    _ok("model.intent", model="part", kind="assert", targets=[], params=params)
    env = _ok("check.intent", model="part")
    assert env["verdict"] == "fail"
    assert runs["check.intent"] == 2 and runs["report.card"] == 2


def test_cases_added_at_the_same_time_are_all_kept(ws: Workspace) -> None:
    """Eight threads lock eight results at once, as the steps of a recipe do. Every case that a reply names is in the
    file, under an id of its own."""
    measured = [_ok("measure.summary", model=f"fixture:box:x_mm={10 + i}") for i in range(8)]
    together = threading.Barrier(len(measured))
    replies: list[dict[str, Any]] = []

    def lock(env: dict[str, Any]) -> None:
        together.wait()
        replies.append(envelope("report.regress", from_result=env["id"], asserts=["volume_mm3 >= 1"], title="guard"))

    threads = [threading.Thread(target=lock, args=(env,)) for env in measured]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert [r["ok"] for r in replies] == [True] * 8, replies
    ids = sorted(r["data"]["id"] for r in replies)
    assert ids == sorted(case["id"] for case in _cases(ws)) == [f"R-{n:04d}" for n in range(1, 9)]
    assert {case["with"]["model"] for case in _cases(ws)} == {f"fixture:box:x_mm={10 + i}" for i in range(8)}
