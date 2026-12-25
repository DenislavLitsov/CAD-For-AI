"""What an op that only reads calls inside gets no name and no version in the project (sections 4.4 step 9 and 4.11).

An op that returns no model checks, measures or reports. A call it makes finds what it saved itself under its name,
so recipes and scripts run inside a check as they do outside; the project and the next call of the check do not see it.
Generators and recipes that somebody calls directly save as before, and so does an op of a plugin where it chooses the
name. What a check writes into a file goes elsewhere as well. The ops live in a file plugin, because the answers of ops
defined in a test are never stored."""

from __future__ import annotations

import dataclasses
import json
import os
import textwrap
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import cad_for_ai as cad
from cad_for_ai.core.registry import active
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.plugins.loader import forget_file, load_file

PLUGIN = '''
"""Ops of the tests on what a check leaves behind."""

from __future__ import annotations

import os
import threading
import time

import cad_for_ai as cad
from cad_for_ai.core.types import FileIn, FileOut
from cad_for_ai.plugin import Ctx, Metric, ModelRef, Result, op
from cad_for_ai.runner import jobs

SAID = {"answer": Metric("str", "volumes in mm3 or a reference")}


def _volume(ctx, ref) -> str:
    return f"{ctx.load(ref, 'mesh').volume_mm3():.0f}"


@op("x.fakecheck.ask", version="1.0.0", returns=SAID)
def ask(ctx: Ctx, calls: list[dict], then: str = "", how: str = "ctx") -> dict:
    """A check: run calls one after the other, then measure a model by its name.

    Args:
        calls: op and with of each call.
        then: a model name.
        how: ctx (ctx.call), call (cad_for_ai.call), job (that as a job), map (ctx.map) or thread (a thread of its own).
    """
    said = []

    def run(item):
        if how == "job":
            started = cad.call(item["op"], **item["with"], job=True)
            assert started.ok, started.error
            env = jobs.wait(started.id, 120, workspace=ctx.workspace.root)
            assert env.ok, env.error
            return env.unwrap()
        if how == "call":
            env = cad.call(item["op"], **item["with"])
            assert env.ok, env.error
            return env.unwrap()
        return ctx.call(item["op"], **item["with"])

    if how == "map":
        results = ctx.map(run, calls, threads=2)
    elif how == "thread":
        results = []
        for item in calls:
            worker = threading.Thread(target=lambda item=item: results.append(run(item)))
            worker.start()
            worker.join()
    else:
        results = [run(item) for item in calls]
    for result in results:
        made = result.models.get("out")
        said.append(str(result.data.get("answer") or (_volume(ctx, made) if made else result.verdict)))
    if then:
        said.append(_volume(ctx, then))
    return {"answer": ", ".join(said)}


@op("x.fakecheck.size", version="1.0.0", returns=SAID)
def size(ctx: Ctx, model: ModelRef) -> dict:
    """The volume of a model.

    Args:
        model: the model.
    """
    return {"answer": _volume(ctx, model)}


@op("x.fakecheck.desk", version="1.0.0", returns=SAID, runs_in="main", cacheable=False)
def desk(ctx: Ctx, model: ModelRef) -> dict:
    """Enlarge a part in this process and once more in a worker, and measure it.

    Args:
        model: the part.
    """
    ctx.call("model.transform", model=model, scale=2)
    env = ctx.submit("model.transform", model=model, scale=2).result()
    assert env.ok, env.error
    return {"answer": f"{ctx.call('measure.volume', model=model).data['volume_mm3']:.0f}"}


@op("x.fakecheck.twice", version="1.0.0", returns=SAID, produces="mesh")
def twice(ctx: Ctx, model: ModelRef, place: str = "ctx") -> Result:
    """A generator that saves a step under a name of its own and goes on from that name.

    Args:
        model: the part to double.
        place: ctx (on the thread of the call) or thread (on one of its own).
    """
    done = {}

    def build():
        ctx.call("model.transform", model=model, scale=2, save_as=f"{ctx.feature}_step")
        if place == "thread":
            ctx.save(ctx.load(f"{ctx.feature}_step"), "extra", name="extra")
        moved = ctx.call("model.transform", model=f"{ctx.feature}_step", translate_mm=[1, 0, 0])
        done.update(moved.models)

    if place == "thread":
        worker = threading.Thread(target=build)
        worker.start()
        worker.join()
    else:
        build()
    out = done["out"]
    return Result(data={"answer": f"{out.volume_mm3():.0f}"}, models={"out": out})


@op("x.fakecheck.stuck", version="1.0.0", returns=SAID, produces="mesh")
def stuck(ctx: Ctx, how: str) -> Result:
    """A generator that takes 40 s and does not look at the clock, or that ends its process.

    Args:
        how: slow or crash.
    """
    from cad_for_ai.core import execute

    if how == "crash":
        assert execute.RUNNER_PROCESS, "this would end the process of the caller"
        os._exit(3)
    end = time.monotonic() + 40
    while time.monotonic() < end:
        time.sleep(0.05)
    (ctx.workspace.root / "done.txt").write_text("done")
    return Result(data={"answer": "done"}, models={"out": ctx.load("fixture:cube")})


@op("x.fakecheck.export", version="1.0.0", returns=SAID)
def export(ctx: Ctx, model: ModelRef, path: str) -> dict:
    """Write a part to a file and measure the file.

    Args:
        model: the part.
        path: the file.
    """
    ctx.call("io.write", model=model, path=path, sidecar=False)
    return {"answer": ctx.call("x.fakecheck.size", model=path).data["answer"]}


@op("x.fakecheck.note", version="1.0.0", returns=SAID)
def note(ctx: Ctx, model: ModelRef, paths: list[FileOut]) -> Result:
    """Write the volume of a part into text files. This answer is stored.

    Args:
        model: the part.
        paths: the files.
    """
    said = _volume(ctx, model)
    files = {}
    for n, path in enumerate(paths):
        target = ctx.workspace.path_in(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"{n}: {said}")
        files[f"out{n}"] = ctx.workspace.rel(target)
    return Result(data={"answer": said}, files=files)


@op("x.fakecheck.text", version="1.0.0", returns=SAID)
def text(ctx: Ctx, path: FileIn) -> dict:
    """What a text file says.

    Args:
        path: the file.
    """
    return {"answer": ctx.workspace.file_path(path).read_text()}


@op("x.fakecheck.outer", version="1.0.0", returns=SAID, produces="mesh")
def outer(ctx: Ctx, source: str) -> Result:
    """A generator that runs a design script on its way.

    Args:
        source: the script.
    """
    out = ctx.load(ctx.call("model.script", source=source).models["out"], "mesh")
    return Result(data={"answer": f"{out.volume_mm3():.0f}"}, models={"out": out})
'''


@pytest.fixture
def plugin(tmp_path: Path) -> Iterator[None]:
    path = tmp_path / "plug" / "fakecheck.py"
    path.parent.mkdir()
    path.write_text(textwrap.dedent(PLUGIN), encoding="utf-8")
    record = load_file(path)
    assert record.status == "ok", record.error
    yield
    forget_file(path)


def _box(name: str, z_mm: float) -> None:
    """A box of 10 x 10 x z_mm: 100 mm3 for each mm of height."""
    env = cad.call("mesh.primitive", shape="box", size_mm=[10, 10, z_mm], feature="b", save_as=name)
    assert env.ok, env.error


def _names(ws: Workspace) -> bytes:
    return (ws.state / "names.json").read_bytes()


def _case(ws: Workspace, op: str, params: dict[str, Any], asserts: list[str]) -> None:
    case = {"id": "R-1", "op": op, "with": params, "assert": asserts}
    (ws.root / "checks.cadforai.json").write_text(json.dumps({"cadforai": 1, "cases": [case]}), encoding="utf-8")


def _ask(calls: list[tuple[str, dict[str, Any]]], then: str = "", **more: Any) -> Any:
    env = cad.call("x.fakecheck.ask", calls=[{"op": op, "with": params} for op, params in calls], then=then, **more)
    assert env.ok, env.error
    return env


HIGHER = ("model.transform", {"model": "part", "scale": 2})


def test_each_call_of_a_check_starts_from_the_project(plugin: None, ws: Workspace) -> None:
    """A case enlarges the part and the next one measures it: it finds the part of 300 mm3, not the copy of the other."""
    _box("part", 3)
    before = _names(ws)
    larger = {"op": HIGHER[0], "with": HIGHER[1], "assert": ["ok"]}
    size = {"op": "measure.volume", "with": {"model": "part"}, "assert": ["volume_mm3 == 300"]}
    cases = [{"id": f"R-{i}", **case} for i, case in enumerate((larger, size, larger, size))]
    (ws.root / "checks.cadforai.json").write_text(json.dumps({"cadforai": 1, "cases": cases}), encoding="utf-8")
    for _ in range(2):
        env = cad.call("check.regress")
        assert env.verdict == "pass", (env.data, env.error)
        assert _names(ws) == before


SIZE = ("x.fakecheck.size", {"model": "part"})


@pytest.mark.parametrize("how", ["ctx", "call", "thread", "job"])
def test_an_own_op_goes_on_from_its_copies(plugin: None, ws: Workspace, how: str) -> None:
    """Somebody's own op that returns no model enlarges the part by its name, measures it by its name and does both once
    more. Every call finds what the one before has made, as on the command line (300 mm3 x 8, x 8 again). The part of the
    project stays as it is. As a case the op says the same, and it follows the part."""
    calls = [HIGHER, SIZE, HIGHER, SIZE]
    asked = {"calls": [{"op": op, "with": params} for op, params in calls], "then": "part", "how": how}
    for z_mm in (3, 5):
        _box("part", z_mm)
        before = _names(ws)
        said = "{0}, {0}, {1}, {1}, {1}".format(800 * z_mm, 6400 * z_mm)
        for _ in range(2):
            assert _ask(calls, then="part", how=how).data["answer"] == said
            assert _names(ws) == before
        _case(ws, "x.fakecheck.ask", asked, [f"answer == '{said}'"])
        env = cad.call("check.regress")
        assert env.verdict == "pass", (env.data, env.error)
        assert _names(ws) == before


def test_an_own_op_that_runs_in_the_main_process(plugin: None, pool: None, ws: Workspace) -> None:
    """An op that hands calls to workers has to run in the main process, as recipes do. It is no recipe: when it returns
    no model, the part of the project stays as it is (300 mm3, x 8, x 8), whoever runs it."""
    _box("part", 3)
    before = _names(ws)
    _case(ws, "x.fakecheck.desk", {"model": "part"}, ["answer == '19200'"])
    for _ in range(2):
        env = cad.call("x.fakecheck.desk", model="part")
        assert env.ok and env.data["answer"] == "19200", env.error
        assert _names(ws) == before
        assert cad.call("check.regress").verdict == "pass"
        assert _names(ws) == before


@pytest.mark.parametrize("where", ["here", "in a check"])
def test_the_copies_of_an_own_op_and_what_it_keeps(plugin: None, pool: None, ws: Workspace, where: str) -> None:
    """The copy of the part goes before the part of the project, for a recipe in worker processes and for a script too,
    until the op saves something under that name for good: then the next call finds that. Two ops do not see each other's
    copies, except that the one which is called finds those of its caller."""
    _box("part", 3)
    shape = {"shape": "box", "size_mm": [10, 10, 5]}
    made = {"assert": ["volume_mm3 == 500"]}
    size = {"op": "measure.volume", "with": {"model": "part"}, "assert": ["abs(volume_mm3 - 2400) < 0.01"]}
    script = "import cad_for_ai as cad\n\ndef build():\n    return cad.load('part')\n"
    moved = {"model": "part", "translate_mm": [1, 0, 0], "save_as": "part"}
    calls = [
        HIGHER,  # copy: 2400
        ("design.run", {"steps": {"size": size}}),
        ("model.script", {"source": script, "save_as": "loaded"}),
        ("x.fakecheck.ask", {"calls": [{"op": SIZE[0], "with": SIZE[1]}, {"op": HIGHER[0], "with": HIGHER[1]}]}),
        SIZE,  # the copy of the inner op was its own
        ("model.transform", moved),  # version 2: 2400
        SIZE,
        HIGHER,  # copy: 19200
        SIZE,
        ("design.run", {"steps": {"new": {"op": "mesh.primitive", "with": shape, "save": "part", **made}}}),  # 3: 500
        SIZE,
    ]
    said = "2400, pass, 2400, 2400, 19200, 2400, 2400, 2400, 19200, 19200, pass, 500"
    if where == "in a check":
        before = _names(ws)
        asked = {"calls": [{"op": op, "with": params} for op, params in calls]}
        _case(ws, "x.fakecheck.ask", asked, [f"answer == '{said}'"])
        for _ in range(2):
            env = cad.call("check.regress")
            assert env.verdict == "pass", (env.data, env.error)
            assert _names(ws) == before
        return
    assert _ask(calls).data["answer"] == said
    assert {(row["name"], row["v"]) for row in ws.models()} == {("part", 1), ("part", 2), ("part", 3), ("loaded", 1)}
    assert cad.call("measure.volume", model="part@v2").data["volume_mm3"] == pytest.approx(2400)
    assert cad.call("measure.volume", model="part").data["volume_mm3"] == pytest.approx(500)


@pytest.mark.parametrize("first", ["user", "check"])
@pytest.mark.parametrize("recipe", [True, False], ids=["with a recipe", "stored"])  # an answer with a recipe is not
@pytest.mark.parametrize("how", ["ctx", "call", "thread"])
def test_what_an_own_op_saves_by_name(plugin: None, ws: Workspace, how: str, recipe: bool, first: str) -> None:
    """Somebody's own op that returns no model can still make some for the user. What it saves under a name it has
    chosen, or lets a recipe save, is found by its next call and is in the project afterwards, also when a check has
    asked the same before; the copy that an edit makes of the part on the way is not. As a case the op gives the same
    answer, from its own models and not from those that the project has under these names, and leaves nothing."""
    size = "x.fakecheck.size"
    raw = {"op": "mesh.primitive", "with": {"shape": "box", "size_mm": [10, 10, 5]}}
    steps = {"raw": {**raw, "save": "lid", "assert": ["volume_mm3 == 500"]}}
    calls = [
        ("model.transform", {"model": "part", "scale": 2, "save_as": "large"}),
        (size, {"model": "large"}),
        HIGHER,
        (size, {"model": "part"}),
        ("design.run", {"steps": steps}) if recipe else (raw["op"], {**raw["with"], "save_as": "lid"}),
        (size, {"model": "lid"}),
    ]
    said = f"2400, 2400, 2400, 2400, {'pass' if recipe else 500}, 500, 2400"
    asked = {"calls": [{"op": op, "with": params} for op, params in calls], "then": "part", "how": how}
    _case(ws, "x.fakecheck.ask", asked, [f"answer == '{said}'"])
    _box("part", 3)

    def check() -> None:
        before = _names(ws)
        for _ in range(2):
            env = cad.call("check.regress")
            assert env.verdict == "pass", (env.data, env.error)
            assert _names(ws) == before

    if first == "check":
        check()
    assert _ask(calls, then="part", how=how).data["answer"] == said
    assert {(row["name"], row["v"]) for row in ws.models()} == {("part", 1), ("large", 1), ("lid", 1)}
    for name in ("large", "lid"):
        _box(name, 1)
    check()


def test_an_own_op_that_asks_another_one(plugin: None, ws: Workspace) -> None:
    """The names that the inner one of two own ops has chosen stay as well."""
    _box("part", 3)
    named = {"op": "model.transform", "with": {"model": "part", "scale": 2, "save_as": "large"}}
    copy = {"op": HIGHER[0], "with": HIGHER[1]}
    inner = ("x.fakecheck.ask", {"calls": [named, copy]})
    assert (
        _ask([inner, ("x.fakecheck.size", {"model": "large"})], then="part").data["answer"] == "2400, 2400, 2400, 300"
    )
    assert {(row["name"], row["v"]) for row in ws.models()} == {("part", 1), ("large", 1)}


@pytest.mark.parametrize("how", ["ctx", "call"])
@pytest.mark.parametrize("first", ["check", "user"])
def test_the_answers_of_a_check_and_of_the_user_do_not_mix(plugin: None, ws: Workspace, first: str, how: str) -> None:
    """The same edit asked by a check and by the user, in both orders and twice. The user's call makes version 2 also
    when the check has calculated the same before. The check makes no version when the user's answer is stored, not
    even when the name has moved on since (a stored answer names its model again)."""
    _box("part", 3)
    turns = [first, "user" if first == "check" else "check"] * 2
    for turn in turns:
        before = _names(ws)
        if turn == "check":
            assert _ask([HIGHER], how=how).data["answer"] == "2400"
            assert _names(ws) == before
        else:
            env = cad.call("model.transform", model="part@v1", scale=2)
            assert env.ok and env.models == {"out": f"part@v{ws.models('part')[-1]['v']}"}, (env.error, env.models)
            assert cad.call("measure.volume", model="part").data["volume_mm3"] == pytest.approx(2400)
            _box("part", 3)  # the name moves on to the first content again
    assert [row["op"].split("@")[0] for row in ws.models("part")] == ["mesh.primitive", "model.transform"] * 2 + [
        "mesh.primitive"
    ]


def test_a_check_uses_the_answer_of_the_user(plugin: None, ws: Workspace) -> None:
    """The user has enlarged the part. A check that asks for the same copy gets it from the store, however long it took
    to make, and the name stays where it is. Nothing is taken from the store when the user wants a fresh run."""
    _box("part", 3)
    env = cad.call(HIGHER[0], **HIGHER[1])
    assert env.ok and env.models == {"out": "part@v2"}
    before = _names(ws)

    def runs() -> int:
        stored = [path.read_text(encoding="utf-8") for path in (ws.state / "results").glob("*.json")]
        return sum('"op":"model.transform@' in text for text in stored)

    pinned = (HIGHER[0], {**HIGHER[1], "model": "part@v1"})
    assert _ask([pinned, ("x.fakecheck.size", {"model": "part"})]).data["answer"] == "2400, 2400"
    assert runs() == 1 and _names(ws) == before
    assert _ask([pinned], cache=False).data["answer"] == "2400"
    assert runs() == 2 and _names(ws) == before


def test_a_check_does_not_say_that_a_name_has_moved(plugin: None, ws: Workspace) -> None:
    """The user has enlarged version 1 while there was a version 2, and the reply said that the name has moved and which
    version it saved. A case that is answered from the store saves nothing, so it does not repeat that."""
    _box("part", 3)
    _box("part", 5)
    env = cad.call("model.transform", model="part@v1", scale=2)
    assert env.models == {"out": "part@v3"} and [w["code"] for w in env.warn] == ["W_VERSION_RACE"]
    asked = {"model": "part@v1", "scale": 2}
    _case(ws, "model.transform", asked, ["ok", "'W_VERSION_RACE' not in warn"])
    env = cad.call("check.regress")
    assert env.verdict == "pass" and [w["code"] for w in env.warn] == ["W_CASE_PINNED"], (env.data, env.warn)


RECIPE = {
    "cadforai": 1,
    "name": "lid",
    "steps": {
        "raw": {"op": "mesh.primitive", "with": {"shape": "box", "size_mm": [10, 10, 5]}, "save": "lid"},
        "big": {"op": "model.transform", "with": {"model": "lid", "scale": 2}, "needs": ["raw"]},
        "size": {"op": "measure.volume", "with": {"model": "lid"}, "needs": ["big"]},
        "turned": {"op": "x.fakecheck.ask", "with": {"calls": [], "then": "lid"}, "needs": ["big"]},
    },
    "outputs": {"volume_mm3": "$size.data.volume_mm3", "again": "$turned.data.answer", "lid": "$big"},
}


def test_a_recipe_inside_a_check_works_on_its_own_models(plugin: None, ws: Workspace) -> None:
    """The recipe saves a lid of 500 mm3, enlarges what is called lid and measures it: 4000 mm3. The project has a lid
    of 100 mm3, which is neither measured nor changed. Run directly, the recipe saves its lid, as it always did."""
    _box("lid", 1)
    before = _names(ws)
    asserts = ["verdict != 'fail'", "outputs.volume_mm3 == 4000", "outputs.again == '4000'"]
    _case(ws, "design.run", {"pipeline": RECIPE}, asserts)
    for _ in range(2):  # the second time from stored steps
        env = cad.call("check.regress")
        assert env.ok and env.verdict == "pass", (env.error, env.data)
        assert _names(ws) == before
    assert cad.call("measure.volume", model="lid").data["volume_mm3"] == pytest.approx(100)
    env = cad.call("design.run", pipeline=RECIPE)
    assert env.ok and env.data["outputs"]["volume_mm3"] == pytest.approx(4000), (env.error, env.data)
    assert [row["v"] for row in ws.models("lid")] == [1, 2, 3]
    assert cad.call("measure.volume", model="lid").data["volume_mm3"] == pytest.approx(4000)


@pytest.mark.parametrize("place", ["ctx", "thread"])
def test_a_generator_keeps_its_steps_and_a_check_none_of_them(plugin: None, ws: Workspace, place: str) -> None:
    """A generator that goes on from a step it saved: 300 mm3 doubled in every direction are 2400 mm3. Called directly
    it leaves the step and the part, as it always did; called by a check it leaves nothing."""
    _box("part", 3)
    before = _names(ws)
    asked = ("x.fakecheck.twice", {"model": "part", "place": place})
    assert _ask([asked]).data["answer"] == "2400"
    assert _names(ws) == before
    if place == "ctx":  # a thread the op starts itself does not know the workspace of its call: a known limit
        assert cad.call("x.fakecheck.twice", model="part").ok
        assert {row["name"] for row in ws.models()} == {"part", "twice1_step"}
        assert cad.call("measure.volume", model="part").data["volume_mm3"] == pytest.approx(2400)


def test_a_script_inside_a_check_works_on_its_own_models(plugin: None, ws: Workspace) -> None:
    """A design script that saves, changes and measures by name. In a check it finds its own body (500 mm3, doubled to
    4000 mm3), and the step after it finds it as well; the body of the project stays as it is."""
    source = """
        import cad_for_ai as cad

        def build():
            box = cad.call("mesh.primitive", shape="box", size_mm=[10, 10, 5], feature="b", save_as="body")
            assert box.ok, box.error
            assert cad.call("model.transform", model="body", scale=2).ok
            assert cad.call("measure.volume", model="body").data["volume_mm3"] > 3999
            return cad.load("body")
    """
    _box("body", 1)
    before = _names(ws)
    steps = {
        "make": {"op": "model.script", "with": {"source": textwrap.dedent(source)}},
        "size": {"op": "measure.volume", "with": {"model": "body"}, "needs": ["make"]},
    }
    recipe = {"cadforai": 1, "name": "body", "steps": steps, "outputs": {"volume_mm3": "$size.data.volume_mm3"}}
    _case(ws, "design.run", {"pipeline": recipe}, ["outputs.volume_mm3 == 4000"])
    for _ in range(3):  # from the second time on the answer of the script is a stored one
        env = cad.call("check.regress")
        assert env.ok and env.verdict == "pass", (env.error, env.data)
        assert _names(ws) == before
    assert cad.call("measure.volume", model="body").data["volume_mm3"] == pytest.approx(100)


SCRIPT = """
import cad_for_ai as cad

def build():
    part = cad.load("fixture:cube")
    cad.save(part, "step")
    for height in (5, 7):
        assert cad.call("mesh.primitive", shape="box", size_mm=[10, 10, height], feature="b", save_as="step").ok
    return part
"""


@pytest.mark.parametrize("first", ["check", "user", "user's steps"])
@pytest.mark.parametrize(
    ("make", "left", "volume"),
    [
        ({"op": "x.fakecheck.twice", "with": {"model": "part"}}, "make_step", 2400),
        ({"op": "model.script", "with": {"source": SCRIPT}}, "step", 700),
        ({"op": "x.fakecheck.outer", "with": {"source": SCRIPT}}, "step", 700),
    ],
    ids=["generator", "script", "generator with a script"],
)
def test_a_stored_answer_brings_the_names_of_its_steps(
    plugin: None, ws: Workspace, make: dict[str, Any], left: str, volume: float, first: str
) -> None:
    """A step of a recipe leaves a model under a name of its own choice, and the next step measures that name. In a case
    this gives the same answer at every run: when the first step is calculated, when its answer is stored, and when the
    user has run the recipe before and has another model under that name since (100 mm3)."""
    _box("part", 3)
    steps = {"make": make, "size": {"op": "measure.volume", "with": {"model": left}, "needs": ["make"]}}
    recipe = {"cadforai": 1, "name": "r", "steps": steps, "outputs": {"volume_mm3": "$size.data.volume_mm3"}}
    if first == "user":
        assert cad.call("design.run", pipeline=recipe).data["outputs"]["volume_mm3"] == pytest.approx(volume)
    elif first == "user's steps":
        assert cad.call(make["op"], **make["with"]).ok
    _box("part", 3)
    _box(left, 1)
    before = _names(ws)
    _case(ws, "design.run", {"pipeline": recipe}, [f"abs(outputs.volume_mm3 - {volume}) < 0.01"])
    for _ in range(3):
        env = cad.call("check.regress")
        assert env.ok and env.verdict == "pass", (env.error, env.data)
        assert _names(ws) == before


def test_a_model_that_was_cleared_away_is_made_again(plugin: None, ws: Workspace) -> None:
    """The models that a check has made are not kept for ever (ws.gc). The script's own result is still there, the box of
    700 mm3 that it left on its way is not: the next check notices that and makes it again."""
    _box("part", 3)
    make = {"op": "model.script", "with": {"source": SCRIPT}}
    steps = {"make": make, "size": {"op": "measure.volume", "with": {"model": "step"}, "needs": ["make"]}}
    recipe = {"cadforai": 1, "name": "r", "steps": steps, "outputs": {"volume_mm3": "$size.data.volume_mm3"}}
    _case(ws, "design.run", {"pipeline": recipe}, ["abs(outputs.volume_mm3 - 700) < 0.01"])
    objects = ws.state / "objects"
    for _ in range(3):
        env = cad.call("check.regress")
        assert env.ok and env.verdict == "pass", (env.error, env.data)
        stored = [path.name.removesuffix(".meta.json") for path in objects.rglob("*.meta.json")]
        (box,) = [digest for digest in stored if cad.load(f"step@{digest}").volume_mm3() == pytest.approx(700)]
        for path in objects.rglob(f"{box}.*"):
            path.unlink()


def test_a_name_in_the_trash_is_free_inside_a_check(plugin: None, ws: Workspace) -> None:
    """A save under a name that lies in the Trash is refused in the project. A check takes no name, so it runs."""
    _box("part", 3)
    _box("old", 1)
    entry = ws.models("old")[0]
    assert ws.set_trashed("old", v=1, expected=entry["hash"], trashed=True)
    before = _names(ws)
    asked = {"model": "part", "scale": 2, "save_as": "old"}
    assert not cad.call("model.transform", **asked).ok
    _case(ws, "model.transform", asked, ["ok"])
    assert cad.call("check.regress").verdict == "pass"
    assert _names(ws) == before


def test_a_check_still_follows_the_part_it_copied(plugin: None, ws: Workspace) -> None:
    """One call of an own op reads the part by a name that no parameter declares, the next one makes the very same content
    under the part's name. The stored answer must not take the part for its own work: when the part changes, the op
    answers anew."""
    same = ("mesh.primitive", {"shape": "box", "size_mm": [10, 10, 3], "feature": "part"})
    assert cad.call(same[0], **same[1]).models == {"out": "part@v1"}
    first = _ask([SIZE, same], then="part")
    assert first.data["answer"] == "300, 300, 300"
    assert _ask([SIZE, same], then="part").meta["cached"] is True
    _box("part", 7)
    after = _ask([SIZE, same], then="part")
    assert after.data["answer"] == "700, 300, 300" and after.meta["cached"] is False


def test_a_copy_can_be_loaded_by_its_content(plugin: None, ws: Workspace) -> None:
    """What a call of a check made is kept as an object: the reference in its stored result still loads it."""
    _box("part", 3)
    _ask([HIGHER])
    made = [json.loads(path.read_text(encoding="utf-8")) for path in (ws.state / "results").glob("*.json")]
    (ref,) = [full["models"]["out"] for full in made if full["op"].startswith("model.transform")]
    name, _, content = ref.partition("@")
    assert name == "part" and len(content) >= 8 and not content.startswith("v")
    assert cad.call("measure.volume", model=ref).data["volume_mm3"] == pytest.approx(2400)


def test_an_op_that_exports_for_the_user(plugin: None, ws: Workspace) -> None:
    """An op that returns no model can be there to write files. Called by the user, its inner export goes where it says.
    As a case it writes a file of its own and reads that one, and the file of the project stays."""
    _box("part", 3)
    env = cad.call("x.fakecheck.export", model="part", path="part.stl")
    assert env.ok and env.data["answer"] == "300", env.error
    file = ws.root / "part.stl"
    exported = file.read_bytes()
    _box("part", 7)
    _case(ws, "x.fakecheck.export", {"model": "part", "path": "part.stl"}, ["answer == '700'"])
    for _ in range(2):
        env = cad.call("check.regress")
        assert env.verdict == "pass" and file.read_bytes() == exported, (env.data, env.error)


@pytest.mark.parametrize("how", ["ctx", "call", "map", "thread", "job"])
def test_no_call_of_a_case_writes_a_file_of_the_project(plugin: None, ws: Workspace, how: str) -> None:
    """However an op makes its calls, on its own thread, on others or as a job: as a case it leaves the file of the
    project alone, before and after somebody has called it. Called by the user it writes the file, also when a check has
    asked the same before."""
    calls = [{"op": "x.fakecheck.note", "with": {"model": "part", "paths": ["n.txt"]}}]
    file = ws.root / "n.txt"
    file.write_text("by hand")
    for mm3 in (300, 700):
        _box("part", mm3 // 100)
        before = file.read_text()
        _case(ws, "x.fakecheck.ask", {"calls": calls, "how": how}, [f"answer == '{mm3}'"])
        env = cad.call("check.regress")
        assert env.verdict == "pass" and file.read_text() == before, (env.data, env.error)
        assert cad.call("x.fakecheck.ask", calls=calls, how=how).data["answer"] == str(mm3)
        assert file.read_text() == f"0: {mm3}"


@pytest.mark.parametrize("first", ["check", "user"])
def test_the_stored_answer_of_an_op_that_writes_files(plugin: None, ws: Workspace, first: str) -> None:
    """The op writes two files of one name in two folders, and its answer is stored. When a check has asked first, the
    user's call still writes the files. What a check writes changes no file of the project, whoever has asked before."""
    _box("part", 3)
    asked = {"model": "part", "paths": ["a/n.txt", "b/n.txt"]}
    files = [ws.root / name for name in asked["paths"]]
    steps = {"note": {"op": "x.fakecheck.note", "with": asked}}
    _case(ws, "design.run", {"steps": steps}, ["verdict != 'fail'"])
    for turn in (first, "user" if first == "check" else "check", "user", "check"):
        before = [file.read_text() if file.exists() else None for file in files]
        if turn == "check":
            assert cad.call("check.regress").verdict == "pass"
            assert [file.read_text() if file.exists() else None for file in files] == before
        else:
            env = cad.call("x.fakecheck.note", **asked)
            assert env.ok and env.files == {"out0": "a/n.txt", "out1": "b/n.txt"}, (env.error, env.files)
            assert [file.read_text() for file in files] == ["0: 300", "1: 300"]
    _box("part", 7)
    assert cad.call("check.regress").verdict == "pass"
    assert [file.read_text() for file in files] == ["0: 300", "1: 300"]
    written = sorted(path.read_text() for path in (ws.state / "out").rglob("n.txt"))
    assert {"0: 700", "1: 700"} <= {*written}, written


def test_the_file_of_a_stored_answer_stays_while_it_is_used(plugin: None, ws: Workspace) -> None:
    """The first step of a recipe writes a note, and its answer is stored. The second one exports the part, which clears
    away what no check has used for a day, and the third one reads the note. That is the same two days later."""
    _box("part", 3)
    steps = {
        "note": {"op": "x.fakecheck.note", "with": {"model": "part", "paths": ["n.txt"]}},
        "export": {"op": "io.write", "with": {"model": "part", "path": "part.stl"}, "needs": ["note"]},
        "read": {"op": "x.fakecheck.text", "with": {"path": "n.txt"}, "needs": ["export"]},
    }
    recipe = {"cadforai": 1, "name": "r", "steps": steps, "outputs": {"said": "$read.data.answer"}}
    _case(ws, "design.run", {"pipeline": recipe}, ["outputs.said == '0: 300'"])
    for _ in range(3):
        env = cad.call("check.regress")
        assert env.verdict == "pass", (env.data, env.error)
        for folder in (ws.state / "out").glob("check-*"):
            os.utime(folder, (time.time() - 2 * 24 * 3600,) * 2)


def test_the_last_run_stays_the_one_of_the_user(plugin: None, ws: Workspace) -> None:
    """`baseline: last` compares with the user's own last run of a recipe, not with one that a check has made."""
    recipe = {k: v for k, v in RECIPE.items() if k != "outputs"}
    env = cad.call("design.run", pipeline=recipe)
    assert env.ok, env.error
    assert ws.last_run("lid") == env.data["run"]
    _case(ws, "design.run", {"pipeline": recipe}, ["ok"])
    assert cad.call("check.regress").verdict == "pass"
    assert ws.last_run("lid") == env.data["run"]


def test_a_check_touches_no_baseline_and_no_old_version(plugin: None, ws: Workspace) -> None:
    """A recipe that stores its run as the baseline "good" and an op that deletes old versions, both run as cases: the
    baseline stays the user's, and the versions stay."""
    recipe = {k: v for k, v in RECIPE.items() if k != "outputs"}
    env = cad.call("design.run", pipeline=recipe, save_baseline="good")
    assert env.ok, env.error
    for height in range(1, 9):
        _box("part", height)
    before, baselines = _names(ws), ws.baselines()
    _case(ws, "design.run", {"pipeline": recipe, "save_baseline": "good"}, ["ok"])
    assert cad.call("check.regress").verdict == "pass"
    assert ws.baselines() == baselines == {"good": env.data["run"]}
    _case(ws, "ws.gc", {"keep_versions": 1}, ["ok"])
    env = cad.call("check.regress")
    assert env.verdict == "fail" and "check" in env.data["cases"]["rows"][0][4], env.data
    assert _names(ws) == before
    wanted = {"pipeline": recipe, "save_baseline": "asked"}  # somebody's own op stores one for the user
    assert _ask([("design.run", wanted)]).data["answer"] != "fail"
    assert {*ws.baselines()} == {"good", "asked"}


@pytest.fixture
def pool() -> Iterator[None]:
    from cad_for_ai.runner.pool import shutdown_pool

    yield
    shutdown_pool()


@pytest.mark.parametrize("how", ["slow", "crash"])
def test_a_step_that_makes_a_model_can_be_stopped(plugin: None, pool: None, ws: Workspace, how: str) -> None:
    """A step that does not look at the clock is stopped after its 2 s also when a check runs it, and one that takes its
    process down does not take the check down: the case fails with the reason, and the next one is judged."""
    _box("part", 3)
    before = _names(ws)
    limit = 2 if how == "slow" else 60
    steps = {"make": {"op": "x.fakecheck.stuck", "with": {"how": how}, "timeout_s": limit}}
    case = {"id": how, "op": "design.run", "with": {"steps": steps}, "assert": ["verdict == 'pass'"]}
    fine = {"id": "fine", "op": "measure.volume", "with": {"model": "part"}, "assert": ["volume_mm3 == 300"]}
    (ws.root / "checks.cadforai.json").write_text(json.dumps({"cadforai": 1, "cases": [case, fine]}), encoding="utf-8")
    env = cad.call("check.regress")
    assert env.ok, env.error
    rows = {row[0]: row for row in env.data["cases"]["rows"]}
    assert rows["fine"][1] == "pass" and rows[how][1] == "fail", rows
    assert ("E_TIMEOUT" if how == "slow" else "worker process exited") in rows[how][4], rows
    assert not (ws.root / "done.txt").exists() and _names(ws) == before


def test_the_steps_of_a_recipe_in_workers_find_the_names_of_the_check(
    pool: None, ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The steps of a recipe run in worker processes, one after the other. Each finds what the one before has saved in
    another process: the lid of 500 mm3 is enlarged under its own name and weighed (4000 mm3 x 1.24 g/cm3 = 4.96 g).
    The project keeps its lid."""
    from cad_for_ai.runner.pool import Pool

    sent: list[str] = []
    submit = Pool.submit

    def noted(self: Pool, op: str, *args: Any, **kwargs: Any) -> Any:
        sent.append(op.split("@")[0])
        return submit(self, op, *args, **kwargs)

    monkeypatch.setattr(Pool, "submit", noted)
    _box("lid", 1)
    before = _names(ws)
    steps = {key: RECIPE["steps"][key] for key in ("raw", "big")}  # type: ignore[index]
    steps["weight"] = {"op": "measure.mass", "with": {"model": "lid", "material": "material:pla"}, "needs": ["big"]}
    recipe = {"cadforai": 1, "name": "lid", "steps": steps, "outputs": {"mass_g": "$weight.data.mass_g"}}
    _case(ws, "design.run", {"pipeline": recipe}, ["abs(outputs.mass_g - 4.96) < 0.0001"])
    for _ in range(2):  # the second time from stored answers
        env = cad.call("check.regress")
        assert env.ok and env.verdict == "pass", (env.error, env.data)
        assert _names(ws) == before
    assert sent == ["mesh.primitive", "model.transform", "measure.mass"]


def test_a_report_that_submits_its_calls(ws: Workspace) -> None:
    """A report can queue calls for the worker processes (ctx.submit). What they save there stays out of the project
    as well, and neither of the two finds the copy of the other."""
    from cad_for_ai.core.op import Metric
    from cad_for_ai.core.result import Result
    from cad_for_ai.runner.pool import shutdown_pool

    def card(ctx: Any, model: str, **_: Any) -> Result:
        asked = [ctx.submit("model.transform", model=model, scale=k) for k in (2, 3)]
        made = [future.result() for future in asked]
        assert all(env.ok for env in made), [env.error for env in made]
        return Result(data={"answer": ", ".join(f"{env.model().volume_mm3():.0f}" for env in made)})

    _box("part", 3)
    before, real = _names(ws), active().get("report.card")
    card.__cadforai_typed__ = real.func  # type: ignore[attr-defined]
    active()._override(dataclasses.replace(real, func=card, returns={"answer": Metric("str", "volumes in mm3")}))
    try:
        env = cad.call("report.card", model="part", cache=False)
    finally:
        active()._restore()
        shutdown_pool()
    assert env.ok, env.error
    assert env.data["answer"] == "2400, 8100"
    assert _names(ws) == before


def test_ops_that_build_and_ops_that_read() -> None:
    """Which of the built-in ops leave names behind: those that return a model, and recipes."""
    from cad_for_ai.core.execute import _only_reads

    built_in = {name: entry for name, entry in active().manifest().items() if not name.startswith("x.")}
    names = [name for name, entry in built_in.items() if "@" not in name and entry.stability != "planned"]
    reading = {name for name in names if _only_reads(active().get(name))}
    recipes = {name for name in names if active().get(name).produces is None} - reading
    assert recipes == {"design.optimize", "design.run", "design.search", "design.sweep", "opt.parameters"}
    assert {"check.intent", "check.regress", "report.card", "report.regress", "asm.sweep", "cost.sheet"} <= reading
