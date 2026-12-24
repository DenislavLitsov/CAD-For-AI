"""What a call makes belongs to the model it was given, and a result id to one answer (sections 4.11 and 4.12).

Two models of equal content under two names are two models: the same edit on each gives each its own new version,
whether the first answer is stored or not. A repeated call still comes from the store and names what a fresh run
would name. A result id is never given to a second, different answer."""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import cad_for_ai as cad
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.plugin import Ctx, Metric, PosLength, Result, op
from cad_for_ai.testing import fixture_model


def _volume(ref: str) -> float:
    return float(cad.call("measure.volume", model=ref).data["volume_mm3"])


def _plates(kernel: str = "mesh") -> tuple[str, str]:
    """Two plates of 40 x 30 x 5 mm with the same content under the names left and right."""
    for name in ("left", "right"):
        env = cad.call(f"{kernel}.primitive", shape="box", size_mm=[40, 30, 5], feature="plate", save_as=name)
        assert env.ok, env.error
    return "left", "right"


@pytest.mark.parametrize(
    ("op", "params", "volume_mm3"),
    [
        ("mesh.pattern", {"linear": {"n": 3, "step_mm": 50}}, 18000.0),
        ("model.transform", {"translate_mm": [1, 2, 3]}, 6000.0),
        ("model.transform", {"scale": 2.0}, 48000.0),
        ("model.tag", {"name": "mount", "select": "plate.top"}, 6000.0),
    ],
    ids=["pattern", "move", "scale", "tag"],
)
def test_the_same_edit_on_two_equal_models(ws: Workspace, op: str, params: dict[str, Any], volume_mm3: float) -> None:
    """Each plate gets its own second version, and only it; the repeats come from the store under the right name."""
    for name in _plates():
        first = cad.call(op, model=name, **params)
        assert first.ok and first.models == {"out": f"{name}@v2"}, (first.error, first.models)
        assert _volume(name) == pytest.approx(volume_mm3)
        again = cad.call(op, model=f"{name}@v1", **params)
        assert again.meta["cached"] is True and again.models == first.models and again.id == first.id
    assert {row["name"] for row in ws.models()} == {"left", "right"}


@pytest.mark.brep
def test_two_designs_with_the_same_first_steps(ws: Workspace) -> None:
    """Design a: a plate, two holes, a 1 mm chamfer. Design b starts with the same steps and gets a 2 mm chamfer.
    Both plates have their holes and their own chamfer: 6000 - 2 x pi 3^2 5 - c^2 / 2 x 30 mm3."""
    holes = 2 * math.pi * 3**2 * 5
    for name, chamfer in (("left", 1.0), ("right", 2.0)):
        cad.call("part.primitive", shape="box", size_mm=[40, 30, 5], feature="plate", save_as=name)
        face = {"face": "plate.top", "at_mm": [[10, 0], [-10, 0]], "diameter_mm": 6}
        env = cad.call("part.hole", model=name, **face)
        assert env.ok and env.models["out"] == f"{name}@v2", (env.error, env.models)
        env = cad.call("part.chamfer", model=name, edges="plate.side[+x]^plate.top", distance_mm=chamfer)
        assert env.ok and env.models["out"] == f"{name}@v3", (env.error, env.models)
    assert _volume("left") == pytest.approx(6000 - holes - 1.0**2 / 2 * 30, rel=1e-6)
    assert _volume("right") == pytest.approx(6000 - holes - 2.0**2 / 2 * 30, rel=1e-6)


def test_an_edit_that_changes_nothing(ws: Workspace) -> None:
    """The largest body of a plate is the plate: no new version, but the reply names the plate that was given."""
    for name in _plates():
        assert cad.call("mesh.bodies", model=name, action="keep_largest").models == {"out": f"{name}@v1"}


def test_an_edit_with_several_outputs(ws: Workspace) -> None:
    """mesh.split names its pieces after the model that was cut."""
    for name in _plates():
        env = cad.call("mesh.split", model=name, plane="plane:x=5")
        assert env.models == {"above": f"{name}-above@v1", "below": f"{name}-below@v1"}
    assert _volume("right-above") == pytest.approx(15 * 30 * 5)


def test_a_model_named_by_the_result_that_made_it(ws: Workspace) -> None:
    """An r:ID stands for the version that result saved, so an edit of it belongs to that name."""
    made = [
        cad.call("mesh.primitive", shape="box", size_mm=[4, 5, 6], feature="b", save_as=name) for name in ("one", "two")
    ]
    moved = [cad.call("model.transform", model=env.id, translate_mm=[1, 0, 0]).models["out"] for env in made]
    assert moved == ["one@v2", "two@v2"]


def test_a_new_kind_of_model_is_named_after_its_input(ws: Workspace) -> None:
    """The outline of a plate is saved beside it, as "<plate>-silhouette"."""
    names = [cad.call("measure.silhouette", model=name, view="top").models["out"] for name in _plates()]
    assert names == ["left-silhouette@v1", "right-silhouette@v1"]


def test_a_reply_names_the_model_it_was_given(ws: Workspace) -> None:
    """The table of print.arrange lists the parts by name, also when an equal part was arranged before."""
    rows = [cad.call("print.arrange", models=[name]).data["placed"]["rows"] for name in _plates()]
    assert [row[0][0] for row in rows] == ["left", "right"]


def test_what_a_stored_result_was_asked_about(ws: Workspace) -> None:
    """The stored inputs of a measurement (the viewer and view.heatmap read them) name the model that was given."""
    results = [cad.call("measure.volume", model=name) for name in _plates()]
    assert [ws.result(env.id)["inputs"]["model"] for env in results] == ["left@v1", "right@v1"]


def test_a_repeated_design_comes_from_the_store(ws: Workspace) -> None:
    """The same steps once more: every step is stored, and the names hold what a fresh run would leave. The version
    number is no part of the question: right@v3 has the content of right@v1."""
    steps = [
        ("mesh.primitive", {"shape": "box", "size_mm": [40, 30, 5], "feature": "plate", "save_as": "right"}),
        ("mesh.pattern", {"model": "right", "linear": {"n": 3, "step_mm": 50}}),
        ("measure.volume", {"model": "right"}),
    ]
    first = [cad.call(op, **params) for op, params in steps]
    again = [cad.call(op, **params) for op, params in steps]
    assert [env.meta["cached"] for env in again] == [True, True, True]
    assert [env.id for env in again] == [env.id for env in first]
    assert [env.models.get("out") for env in again[:2]] == ["right@v3", "right@v4"]
    assert _volume("right") == pytest.approx(18000.0)


def test_two_equal_plates_on_the_command_line(ws: Workspace) -> None:
    """Separate processes share the store of the workspace, not the memory: the second plate gets its holes too."""

    def cli(*words: str) -> dict[str, Any]:
        done = subprocess.run(
            [sys.executable, "-m", "cad_for_ai", *words], capture_output=True, text=True, timeout=120, check=False
        )
        assert done.returncode == 0, done.stdout + done.stderr
        return json.loads(done.stdout)

    for name in _plates():
        reply = cli("mesh.pattern", f"model={name}", 'linear={"n":2,"step_mm":50}')
        assert reply["models"] == {"out": f"{name}@v2"} and "warn" not in reply
    assert _volume("left") == _volume("right") == pytest.approx(12000.0)


def test_a_result_id_stands_for_one_answer(ws: Workspace) -> None:
    """The lid of a requirement is replaced: the second answer of the same call has its own id, the first result
    keeps what it said, and the history of answers can be compared."""
    from cad_for_ai.kernel.model import Intent

    def lid(size_mm: float) -> None:
        ws.save(fixture_model("cube", size_mm=size_mm)[0], "lid", op="test", result=None)

    rule = {"op": "measure.volume", "with": {"model": "lid"}, "assert": ["volume_mm3 <= 2000"]}
    base = fixture_model("cube", size_mm=30)[0].evolve(intents=(Intent("small", "assert", (), rule),))
    ws.save(base, "base", op="test", result=None)
    ids: dict[str, str] = {}
    for size, verdict in ((10, "pass"), (20, "fail"), (10, "pass"), (20, "fail")):
        lid(size)
        env = cad.call("check.intent", model="base")
        assert env.verdict == verdict
        assert ids.setdefault(env.id, verdict) == verdict
    assert len(ids) >= 2 and {ws.result(rid)["verdict"] for rid, v in ids.items() if v == "pass"} == {"pass"}
    first, second = list(ids)[:2]
    assert cad.call("report.diff", a=first, b=second).data["n_changed"] > 0
    assert cad.call("check.intent", model="base", since=first).ok


def test_the_id_stays_when_the_answer_must_be_the_same(ws: Workspace) -> None:
    """A produced file that was deleted is made again: nothing the answer was made from has changed, so the run keeps
    its id (since= and quoted ids go on working)."""
    first = cad.call("measure.thickness", model="fixture:cube", sample_file=True)
    assert first.ok and first.files, first.error
    produced = Path(ws.root) / next(iter(first.files.values()))
    produced.unlink()
    again = cad.call("measure.thickness", model="fixture:cube", sample_file=True)
    assert again.meta["cached"] is False and again.id == first.id and produced.is_file()


def test_ids_of_an_operation_defined_in_a_script(ws: Workspace) -> None:
    """An op of the user's own script or notebook runs at every call, because a changed number or helper beside it
    leaves no trace in the call. The same answer keeps its id, another one gets its own, and every stored result goes on
    saying what it said: 1000 mm3 for the 10 mm lid, 8000 for the 20 mm one, twice that with the other number."""
    beside = {"count": 1.0}

    @op("x.fakelocal.weigh", version="1.0.0", returns={"volume_mm3": Metric("mm3", "volume")})
    def weigh(ctx: Ctx, part: str = "lid") -> dict:
        """The volume of a part named by a text, times a number of the notebook.

        Args:
            part: its name.
        """
        return {"volume_mm3": ctx.load(part, "mesh").volume_mm3() * beside["count"]}

    def lid(size_mm: float) -> None:
        ws.save(fixture_model("cube", size_mm=size_mm)[0], "lid", op="test", result=None)

    def ask() -> tuple[str, float]:
        env = cad.call("x.fakelocal.weigh")
        assert env.ok and env.meta["cached"] is False, env.error
        return env.id, round(env.data["volume_mm3"])

    lid(10)
    first, again = ask(), ask()
    assert first == again == (first[0], 1000)
    lid(20)
    second = ask()
    beside["count"] = 2.0
    third = ask()
    assert [second[1], third[1]] == [8000, 16000] and len({first[0], second[0], third[0]}) == 3
    beside["count"] = 1.0
    lid(10)
    assert ask() == first
    assert [round(ws.result(rid)["data"]["volume_mm3"]) for rid, _ in (first, second, third)] == [1000, 8000, 16000]
    assert cad.call("report.diff", a=first[0], b=third[0]).data["n_changed"] > 0


def test_a_time_in_the_answer_is_no_other_answer(ws: Workspace) -> None:
    """A metric declared as volatile, such as the time a run took, differs every time and changes no id."""
    took = iter((1.5, 2.5, 3.5))

    @op(
        "x.fakelocal.timed",
        version="1.0.0",
        returns={"n": Metric("count", "a number"), "took_s": Metric("s", "time of the run", volatile=True)},
    )
    def timed(ctx: Ctx) -> dict:
        """A number and the time it took.

        Args:
        """
        return {"n": 1, "took_s": next(took)}

    replies = [cad.call("x.fakelocal.timed") for _ in range(3)]
    assert [env.data["took_s"] for env in replies] == [1.5, 2.5, 3.5] and len({env.id for env in replies}) == 1


def test_files_of_an_operation_defined_in_a_script(ws: Workspace) -> None:
    """A run writes its table under its own id. When the table is the same again, only the first one stays; when it
    differs, both stay, each with its result."""
    beside = {"row": "4 x M3"}

    @op("x.fakelocal.parts", version="1.0.0", returns={"rows": Metric("count", "rows")})
    def parts(ctx: Ctx) -> Result:
        """Write a parts list.

        Args:
        """
        return Result(data={"rows": 1}, files={"list": ctx.artifact("parts", beside["row"].encode(), "txt")})

    def written(env: Any) -> str:
        assert env.ok, env.error
        return (ws.root / env.files["list"]).read_text(encoding="utf-8")

    first, again = cad.call("x.fakelocal.parts"), cad.call("x.fakelocal.parts")
    assert again.id == first.id and again.files == first.files and written(again) == "4 x M3"
    assert len(list((ws.state / "out").glob("*parts*"))) == 1
    beside["row"] = "8 x M4"
    other = cad.call("x.fakelocal.parts")
    assert other.id != first.id and (written(first), written(other)) == ("4 x M3", "8 x M4")


def test_models_of_an_operation_defined_in_a_script(ws: Workspace) -> None:
    """The history of a part names the result that made each version, also for ops of a script."""
    beside = {"size": 10.0}

    @op("x.fakelocal.block", version="1.0.0", produces="mesh", returns={"size_mm": Metric("mm", "size")})
    def block(ctx: Ctx, extra_mm: PosLength = 1.0) -> Result:
        """A cube.

        Args:
            extra_mm: added to its size.
        """
        size = beside["size"] + extra_mm
        return Result(data={"size_mm": size}, models={"out": fixture_model("cube", size_mm=size)[0]})

    first, again = (cad.call("x.fakelocal.block", save_as="block") for _ in range(2))
    assert first.ok and (again.id, again.models) == (first.id, {"out": "block@v1"})
    beside["size"] = 20.0
    other = cad.call("x.fakelocal.block", save_as="block")
    assert other.models == {"out": "block@v2"} and other.id != first.id
    made_by = [entry["result"] for entry in ws.names()["block"]]
    assert made_by == [first.id, other.id]
