"""A stored answer is used again only while everything it was made from is unchanged (section 4.12).

The key of a call holds what its declared parameters name. Whatever else a run read is recorded with the answer and
compared before the answer is served: a part or file named in a plain text, a setting, the defaults that filled an
inner call, a missing part, file or op, and all of this for inner calls of any depth, whether they ran, failed or
came from the store. The ops live in a file plugin (origin file:), because ops defined in a test are never stored."""

from __future__ import annotations

import json
import textwrap
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai import call
from cad_for_ai.core import execute as runtime
from cad_for_ai.core.cache import dep_digest
from cad_for_ai.core.execute import cache_status, client_session, pipeline_defaults, set_session
from cad_for_ai.core.reads import Deps, recording
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.workspace import Workspace, confined
from cad_for_ai.plugins.loader import forget_file, load_file
from cad_for_ai.testing import fixture_model

HEADER = '''
"""Ops of the stored-answer tests."""

from __future__ import annotations

import json
from pathlib import Path

from cad_for_ai.plugin import CadError, Ctx, MeshIn, Metric, Money, PosLength, ProfileRef, Result, op

SAID = {"answer": Metric("str", "what the op read")}
'''

PLUGIN = (
    HEADER
    + '''

@op("x.fakedeps.weigh", version="1.0.0", returns=SAID)
def weigh(ctx: Ctx, part: str = "lid") -> dict:
    """The volume of a part that a plain text names.

    Args:
        part: a model name, not declared as a reference.
    """
    return {"answer": f"{ctx.load(part, 'mesh').volume_mm3():.0f} mm3"}


@op("x.fakedeps.declared", version="1.0.0", returns=SAID)
def declared(ctx: Ctx, model: MeshIn) -> dict:
    """The volume of a declared model reference.

    Args:
        model: the part.
    """
    return {"answer": f"{ctx.load(model, 'mesh').volume_mm3():.0f} mm3"}


@op("x.fakedeps.read", version="1.0.0", returns=SAID)
def read(ctx: Ctx, file: str) -> dict:
    """The text of a file that a plain text names, or "none".

    Args:
        file: a path, not declared as a file.
    """
    path = ctx.workspace.file_path(file)
    return {"answer": path.read_text(encoding="utf-8") if path.is_file() else "none"}


@op("x.fakedeps.inside", version="1.0.0", returns=SAID)
def inside(ctx: Ctx, file: str) -> dict:
    """The name of a file that lies in the workspace or in a folder the settings allow.

    Args:
        file: its path.
    """
    return {"answer": ctx.workspace.path_in(file).name}


@op("x.fakedeps.money", version="1.0.0", returns=SAID)
def money(ctx: Ctx, price: float = 4.5) -> dict:
    """A price in the configured currency.

    Args:
        price: the amount.
    """
    return {"answer": f"{ctx.settings.currency} {price}"}


@op("x.fakedeps.price", version="1.0.0", returns=SAID)
def price(ctx: Ctx, limit_money: Money) -> dict:
    """An amount as it was given, without its currency.

    Args:
        limit_money: the amount.
    """
    return {"answer": f"{limit_money:g}"}


@op("x.fakedeps.nozzle", version="1.0.0", returns=SAID)
def nozzle(ctx: Ctx) -> dict:
    """The nozzle of the default printer, which no parameter names.

    Args:
    """
    printer = ctx.settings.defaults.get("printer", "printer:fdm_generic_0.4")
    return {"answer": f"{ctx.profile(printer)['nozzle_mm']} mm"}


@op("x.fakedeps.density", version="1.0.0", returns=SAID)
def density(ctx: Ctx, material: ProfileRef = "material:pla", scale: float = 1.0) -> dict:
    """The density of a material, by default the configured one.

    Args:
        material: the material.
        scale: a factor.
    """
    return {"answer": f"{ctx.profile(material)['density_g_cm3'] * scale:.3f}"}


@op("x.fakedeps.keep", version="1.0.0", returns=SAID, produces="mesh")
def keep(ctx: Ctx, model: MeshIn, name: str = "copy") -> Result:
    """Keep a copy under a second name, and go on without it when that is refused.

    Args:
        model: the part.
        name: the second name.
    """
    part = ctx.load(model, "mesh")
    try:
        said = ctx.save(part, "copy", name=name)
    except CadError as err:
        said = err.code
    return Result(data={"answer": said}, models={"out": part})


@op("x.fakedeps.outer", version="1.0.0", returns=SAID)
def outer(ctx: Ctx, op: str, params: dict = {}) -> dict:  # noqa: B006
    """What an inner call answers, or the code of its error.

    Args:
        op: the inner op.
        params: its parameters.
    """
    try:
        return {"answer": ctx.call(op, **params).data["answer"]}
    except CadError as err:
        return {"answer": err.code}
'''
)

LATE = (
    HEADER
    + '''

@op("x.fakelate.hello", version="1.0.0", returns=SAID)
def hello() -> dict:
    """An op that is installed later.

    Args:
    """
    return {"answer": "hello"}
'''
)


@pytest.fixture
def plugins(tmp_path: Path) -> Iterator[Callable[[str, str], Path]]:
    """load(stem, source): load a file plugin into a registry of its own."""
    loaded: list[Path] = []

    def load(stem: str, source: str) -> Path:
        path = tmp_path / "plug" / f"{stem}.py"
        path.parent.mkdir(exist_ok=True)
        path.write_text(textwrap.dedent(source), encoding="utf-8")
        loaded.append(path)
        record = load_file(path)
        assert record.status == "ok", record.error
        return path

    with use_registry(Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")):
        load("fakedeps", PLUGIN)
        yield load
    for path in loaded:
        forget_file(path)


def _save(ws: Workspace, name: str, size_mm: float) -> None:
    ws.save(fixture_model("cube", size_mm=size_mm)[0], name, op="test", result=None)


def _config(ws: Workspace, **sections: Any) -> None:
    (ws.root / "cadforai.json").write_text(json.dumps(sections), encoding="utf-8")


def _answer(env: Any) -> str:
    assert env.ok, env.error
    return str(env.data["answer"])


def _nested(op: str, params: dict[str, Any], depth: int) -> tuple[str, dict[str, Any]]:
    for _ in range(depth):
        op, params = "x.fakedeps.outer", {"op": op, "params": params}
    return op, params


def _follows(ws: Workspace, op: str, params: dict[str, Any], change: Callable[[], Any], depth: int) -> tuple[str, str]:
    """The answers before and after `change`: the repeat of an unchanged call comes from the store; after the change
    the same call answers like a run without the store, and that answer is stored in turn."""
    op, params = _nested(op, params, depth)
    first = call(op, **params)
    repeat = call(op, **params)
    assert repeat.meta["cached"] is True and (repeat.id, repeat.data) == (first.id, first.data)
    change()
    assert cache_status(op, params) == (False, None)  # a dry run knows it too
    after = call(op, **params)
    fresh = call(op, cache=False, **params)
    assert _answer(after) == _answer(fresh) and after.meta["cached"] is False
    repeat = call(op, **params)
    assert repeat.meta["cached"] is True and _answer(repeat) == _answer(fresh)
    return _answer(first), _answer(after)


@pytest.mark.parametrize("depth", [0, 1, 2])
@pytest.mark.parametrize(
    ("op", "params", "change", "answers"),
    [
        ("x.fakedeps.weigh", {"part": "lid"}, "part", ("1000 mm3", "8000 mm3")),
        ("x.fakedeps.weigh", {"part": "lid@latest"}, "part", ("1000 mm3", "8000 mm3")),
        ("x.fakedeps.weigh", {"part": "lid.stl"}, "mesh file", ("1000 mm3", "8000 mm3")),
        ("x.fakedeps.read", {"file": "note.txt"}, "file", ("before", "after")),
        ("x.fakedeps.read", {"file": "later.txt"}, "new file", ("none", "now here")),
        ("x.fakedeps.money", {}, "currency", ("USD 4.5", "EUR 4.5")),
        ("x.fakedeps.nozzle", {}, "printer", ("0.4 mm", "0.6 mm")),
    ],
    ids=["part", "latest", "mesh-file", "file", "new-file", "currency", "default-printer"],
)
def test_what_an_op_reads_by_itself(
    plugins: Any, ws: Workspace, op: str, params: dict[str, Any], change: str, answers: tuple[str, str], depth: int
) -> None:
    """A part, a file or a setting the op looks up by itself, read directly and one or two inner calls deep. 10 mm
    and 20 mm cubes are 1000 and 8000 mm3; the shipped printers have 0.4 and 0.6 mm nozzles."""
    from cad_for_ai.kernel.stl import write_stl

    def mesh_file(size_mm: float) -> None:
        write_stl(fixture_model("cube", size_mm=size_mm)[0], ws.root / "lid.stl")

    _save(ws, "lid", 10)
    mesh_file(10)
    (ws.root / "note.txt").write_text("before", encoding="utf-8")
    changes: dict[str, Callable[[], Any]] = {
        "part": lambda: _save(ws, "lid", 20),
        "mesh file": lambda: mesh_file(20),
        "file": lambda: (ws.root / "note.txt").write_text("after", encoding="utf-8"),
        "new file": lambda: (ws.root / "later.txt").write_text("now here", encoding="utf-8"),
        "currency": lambda: _config(ws, settings={"currency": "EUR"}),
        "printer": lambda: _config(ws, defaults={"printer": "printer:fdm_generic_0.6"}),
    }
    assert _follows(ws, op, params, changes[change], depth) == answers


def test_an_op_that_went_on_without_a_name_in_the_trash(plugins: Any, ws: Workspace) -> None:
    """The second name lies in the Trash, so the op answers without the copy. That answer is not used again: once the
    user has restored the name, the same call saves the copy."""
    _save(ws, "lid", 10)
    _save(ws, "copy", 20)
    entry = ws.models("copy")[0]
    assert ws.set_trashed("copy", v=1, expected=entry["hash"], trashed=True)
    for _ in range(2):
        env = call("x.fakedeps.keep", model="lid")
        assert _answer(env) == "E_PARAM_CONFLICT" and env.meta["cached"] is False
    assert ws.set_trashed("copy", v=1, expected=entry["hash"], trashed=False)
    assert _answer(call("x.fakedeps.keep", model="lid")) == "copy@v2"


@pytest.mark.parametrize("stored_first", [False, True], ids=["inner-ran", "inner-from-store"])
@pytest.mark.parametrize("depth", [1, 2])
@pytest.mark.parametrize("case", ["part", "default", "new default", "missing part"])
def test_what_inner_calls_were_given(plugins: Any, ws: Workspace, case: str, depth: int, stored_first: bool) -> None:
    """The key of an inner call holds the parts it names and the defaults that filled it; the caller's key does not.
    The caller follows them all the same, also when the inner answer itself came from the store. The shipped
    densities are 1.24 (PLA) and 1.27 g/cm3 (PETG)."""
    _save(ws, "lid", 10)
    op, params, change, answers = {
        "part": ("x.fakedeps.declared", {"model": "lid"}, lambda: _save(ws, "lid", 20), ("1000 mm3", "8000 mm3")),
        "default": (
            "x.fakedeps.density",
            {},
            lambda: set_session(None, {"material": "material:petg"}),
            ("1.240", "1.270"),
        ),
        "new default": (
            "x.fakedeps.density",
            {"material": "material:pla"},
            lambda: _config(ws, defaults={"scale": 2.0}),
            ("1.240", "2.480"),
        ),
        "missing part": (
            "x.fakedeps.declared",
            {"model": "knob"},
            lambda: _save(ws, "knob", 10),
            ("E_REF_NOT_FOUND", "1000 mm3"),
        ),
    }[case]
    if stored_first:
        call(op, **params)
    assert _follows(ws, op, params, change, depth) == answers


@pytest.mark.parametrize("depth", [1, 2])
def test_an_amount_written_with_its_currency(plugins: Any, ws: Workspace, depth: int) -> None:
    """An inner call takes "25 EUR" while the project calculates in euros and refuses it otherwise. The inner op never
    looks at the currency itself, and in the second case it does not even run."""
    question = ("x.fakedeps.price", {"limit_money": "25 EUR"})
    for currency, answers in (("EUR", ("E_UNIT_DIMENSION", "25")), ("USD", ("25", "E_UNIT_DIMENSION"))):
        change = partial(_config, ws, settings={"currency": currency})
        assert _follows(ws, *question, change, depth) == answers


def test_a_profile_that_is_added_broken_and_repaired(plugins: Any, ws: Workspace) -> None:
    """The error of an inner call is part of the answer of an op that goes on after it: a profile that is missing, then
    unreadable, then right gives three answers."""
    op, params = _nested("x.fakedeps.density", {"material": "material:shop"}, 1)
    path = ws.root / "cadforai_profiles" / "material" / "shop.json"
    path.parent.mkdir(parents=True)
    said = [_answer(call(op, **params))]
    assert call(op, **params).meta["cached"] is True
    for text in ("{ broken", '{"density_g_cm3": 2.5, "source": "test"}'):
        path.write_text(text, encoding="utf-8")
        said.append(_answer(call(op, **params)))
    assert said == ["E_PROFILE_NOT_FOUND", "E_PROFILE_INVALID", "2.500"]


def test_a_configured_default_that_does_not_fit(plugins: Any, ws: Workspace) -> None:
    """A default of the wrong type fails the inner call; once it is corrected, the caller asks again."""
    op, params = _nested("x.fakedeps.density", {"material": "material:pla"}, 1)
    _config(ws, defaults={"scale": "wide"})
    assert _answer(call(op, **params)) == "E_PARAM_TYPE"
    _config(ws, defaults={"scale": 0.5})
    assert _answer(call(op, **params)) == "0.620"


def test_the_defaults_of_a_recipe_reach_inner_calls(plugins: Any, ws: Workspace) -> None:
    """The same call with and without a recipe's defaults: each gets its own material, and its own printer where the op
    looks that up by itself."""
    recipe = {"material": "material:petg", "printer": "printer:fdm_generic_0.6"}
    for asked, answers in (("density", ("1.240", "1.270")), ("nozzle", ("0.4 mm", "0.6 mm"))):
        op, params = _nested(f"x.fakedeps.{asked}", {}, 1)
        assert _answer(call(op, **params)) == answers[0]
        with pipeline_defaults(recipe):
            assert _answer(call(op, **params)) == answers[1]
            assert call(op, **params).meta["cached"] is True
        assert _answer(call(op, **params)) == answers[0]


def test_defaults_a_run_chose_itself(plugins: Any, ws: Workspace) -> None:
    """A design script can set the session defaults of the calls it makes. From then on they are compared under its
    choice: another session around the script is no change, another configuration below the choice is one, also where
    the session around the script covers it."""
    with recording(Deps(str(ws.root))) as deps:
        call("x.fakedeps.density")
        set_session(None, {"printer": "printer:fdm_generic_0.6"})
        call("x.fakedeps.density")
        call("x.fakedeps.nozzle")  # reads the default printer from the settings by itself
    before, chosen = (key for key in deps if "defaults:" in key)
    assert chosen == 'session:{"printer": "printer:fdm_generic_0.6"} ' + before
    printer = "setting:defaults.printer"
    under = chosen.replace(before, printer)
    assert printer not in deps and deps[under] == dep_digest(under, ws) == dep_digest(printer, ws)
    set_session(None, {"material": "material:tpu95a"})
    around = dep_digest(before, ws)
    assert around != deps[before] and dep_digest(chosen, ws) == deps[chosen]
    assert dep_digest(printer, ws) != deps[under] == dep_digest(under, ws)
    with pipeline_defaults({"material": "material:tpu95a"}):
        assert dep_digest(before, ws) == around and dep_digest(chosen, ws) != deps[chosen]
    _config(ws, defaults={"material": "material:petg"})
    assert dep_digest(before, ws) == around and dep_digest(chosen, ws) != deps[chosen]
    assert dep_digest("session:{not json} defaults:material", ws) is None


def test_the_innermost_choice_of_a_default_counts(plugins: Any, ws: Workspace) -> None:
    """A recipe goes before the session it runs in. A session chosen inside the recipe, by one of its steps, is nearer
    to the calls that follow and goes before the recipe, but not before one further inside or one that comes later.
    The shipped densities are 1.27 (PETG), 1.22 (TPU) and 1.04 g/cm3 (ABS)."""

    def density() -> str:
        return _answer(call("x.fakedeps.density", cache=False))

    petg, tpu, abs_plastic = ({"material": f"material:{name}"} for name in ("petg", "tpu95a", "abs"))
    set_session(None, tpu)
    with pipeline_defaults(petg):
        assert density() == "1.270"
        with recording(Deps(str(ws.root))) as deps:
            set_session(None, tpu)
            assert density() == "1.220"
        with pipeline_defaults(abs_plastic):
            assert density() == "1.040"
        assert density() == "1.220"
    key = next(key for key in deps if key.startswith("session:"))
    with pipeline_defaults(petg):
        assert density() == "1.270"
        assert dep_digest(key, ws) == deps[key]  # compared under the choice of the run, whatever is around it
    with pipeline_defaults({"scale": 2.0}):
        assert density() == "2.440" and dep_digest(key, ws) != deps[key]
    with client_session(None, abs_plastic), recording(Deps(str(ws.root))) as deps:
        set_session(None, petg)  # the choice of the process, not of this client of a server
        assert density() == "1.040"
    assert deps and not [key for key in deps if key.startswith("session:")]


def test_an_op_installed_later_is_found(plugins: Any, ws: Workspace) -> None:
    """An answer that met a missing op is not repeated once the op is there."""
    op, params = _nested("x.fakelate.hello", {}, 1)
    assert _answer(call(op, **params)) == "E_OP_UNKNOWN"
    plugins("fakelate", LATE)
    assert _answer(call(op, **params)) == "hello"


def test_another_provider_of_an_interface_is_asked(plugins: Any, ws: Workspace) -> None:
    """Config "providers" picks the op behind an interface: the caller's stored answer follows the choice."""
    from cad_for_ai.core.op import Case, Metric, interface

    @interface(
        "fe.fakemodal",
        version="1.0.0",
        returns={"answer": Metric("str", "who answered")},
        acceptance=[Case(params={}, expect={"answer": ("fakeone", 0)}, derivation="by name")],
    )
    def fakemodal() -> None:
        """A reserved contract.

        Args:
        """

    for name in ("fakeone", "faketwo"):
        plugins(
            name,
            HEADER
            + f'''

@op("x.{name}.modal", version="1.0.0", implements="fe.fakemodal", returns=SAID)
def modal() -> dict:
    """One provider.

    Args:
    """
    return {{"answer": "{name}"}}
''',
        )
    op, params = _nested("fe.fakemodal", {}, 1)
    _config(ws, providers={"fe.fakemodal": "x.fakeone.modal"})
    assert _answer(call(op, **params)) == "fakeone"
    assert call(op, **params).meta["cached"] is True
    _config(ws, providers={"fe.fakemodal": "x.faketwo.modal"})
    assert _answer(call(op, **params)) == "faketwo"


def test_an_answer_cut_short_by_the_time_limit_is_not_stored(plugins: Any, ws: Workspace) -> None:
    """The time limit is no part of the question, so an op that goes on after running out of time is run again."""
    plugins(
        "fakeslow",
        HEADER
        + '''

@op("x.fakeslow.patient", version="1.0.0", returns=SAID)
def patient(ctx: Ctx, turn: int = 0) -> dict:
    """Names the error instead of failing when the time is up.

    Args:
        turn: tells the calls apart.
    """
    import time

    time.sleep(0.05)
    try:
        ctx.check_cancel()
    except CadError as err:
        return {"answer": err.code}
    return {"answer": "in time"}
''',
    )
    for depth in (0, 1):
        op, params = _nested("x.fakeslow.patient", {"turn": depth}, depth)
        assert _answer(call(op, timeout_s=0.01, **params)) == "E_TIMEOUT"
        assert _answer(call(op, timeout_s=60, **params)) == "in time"


# What an inner op can meet that says nothing about the question: (what it raises, the code the caller sees).
_MOMENTS = {
    "no memory": ("MemoryError()", "E_TOO_LARGE"),
    "a file held by another program": ("PermissionError(13, 'Permission denied', 'ref.stl')", "E_MODEL_LOAD"),
    "a full disk": ("OSError(28, 'No space left on device')", "E_MODEL_LOAD"),
    "a file still syncing": ("CadError('E_MODEL_LOAD', 'ref.stl changed during import', 'wait')", "E_MODEL_LOAD"),
    "a drive that is gone": ("CadError('E_WS_GONE', 'the project folder disappeared', 'reconnect')", "E_WS_GONE"),
    "a slow program": ("TimeoutError('slow')", "E_TIMEOUT"),
    "a program that crashed": ("subprocess.CalledProcessError(3, 'slicer')", "E_TOOL_FAILED"),
    "a missing package": ("ModuleNotFoundError('No module named x', name='x')", "E_DEP_MISSING"),
    "a bug": ("KeyError('x')", "E_INTERNAL"),
}


@pytest.mark.parametrize("depth", [1, 2])
@pytest.mark.parametrize("moment", _MOMENTS)
def test_an_error_of_the_moment_is_not_repeated(
    plugins: Any, ws: Workspace, monkeypatch: pytest.MonkeyPatch, moment: str, depth: int
) -> None:
    """An op that goes on after an inner error is asked again when the error had nothing to do with the question:
    nothing recorded could tell when the disk has room again. Here the environment stands for the moment."""
    plugins(
        "fakemoment",
        HEADER
        + f'''
import os
import subprocess


@op("x.fakemoment.ask", version="1.0.0", returns=SAID)
def ask() -> dict:
    """Answers, unless something is in the way.

    Args:
    """
    if os.environ.get("FAKE_MOMENT"):
        raise {_MOMENTS[moment][0]}
    return {{"answer": "fine"}}
''',
    )
    op, params = _nested("x.fakemoment.ask", {}, depth)
    monkeypatch.setenv("FAKE_MOMENT", "1")
    assert _answer(call(op, **params)) == _MOMENTS[moment][1]
    monkeypatch.delenv("FAKE_MOMENT")
    assert _answer(call(op, **params)) == "fine"
    assert call(op, **params).meta["cached"] is True


def test_an_error_about_the_question_is_stored(plugins: Any, ws: Workspace) -> None:
    """A wrong value stays wrong: the caller's answer to it comes from the store."""
    op, params = _nested("x.fakedeps.density", {"scale": "wide"}, 1)
    first = call(op, **params)
    assert _answer(first) == "E_PARAM_TYPE" and call(op, **params).meta["cached"] is True


def test_a_result_that_comes_back(plugins: Any, ws: Workspace) -> None:
    """A stored result named by its id is gone (cleaned up, not synced yet) and there again."""
    _save(ws, "lid", 10)
    op, params = _nested("x.fakedeps.declared", {"model": "r:0123abcd"}, 1)
    assert _answer(call(op, **params)) == "E_REF_NOT_FOUND"
    ws.store_result("r:0123abcd", {"id": "r:0123abcd", "ok": True, "models": {"out": "lid@v1"}})
    assert _answer(call(op, **params)) == "1000 mm3"


def test_a_folder_that_is_allowed_later(plugins: Any, ws: Workspace, tmp_path: Path) -> None:
    """The error says to add the folder to settings.allow_roots; done so, the same call is answered."""
    (tmp_path / "shop").mkdir()
    file = tmp_path / "shop" / "table.csv"
    file.write_text("1", encoding="utf-8")
    op, params = _nested("x.fakedeps.inside", {"file": file.as_posix()}, 1)
    assert _answer(call(op, **params)) == "E_PATH_OUTSIDE"
    _config(ws, settings={"allow_roots": [(tmp_path / "shop").as_posix()]})
    assert _answer(call(op, **params)) == "table.csv"


def test_versions_a_run_saves_itself_are_no_dependencies(plugins: Any, ws: Workspace) -> None:
    """An op that saves an intermediate part and reads it back by name: the repeat comes from the store, also after
    another call used the same intermediate name."""
    plugins(
        "fakeown",
        HEADER
        + '''

@op("x.fakeown.build", version="1.0.0", produces="mesh", returns=SAID)
def build(ctx: Ctx, size_mm: PosLength = 10.0) -> Result:
    """Save a cube as "scratch", then load it by that name.

    Args:
        size_mm: its size.
    """
    from cad_for_ai.kernel.fixtures import get_fixture

    ctx.save(get_fixture("cube", size_mm=size_mm)[0], "scratch", name="scratch")
    seen = ctx.call("x.fakedeps.weigh", part="scratch").data["answer"]
    return Result(data={"answer": seen}, models={"out": ctx.load("scratch")})
''',
    )
    first = call("x.fakeown.build", size_mm=10, save_as="small")
    assert _answer(call("x.fakeown.build", size_mm=20, save_as="large")) == "8000 mm3"
    again = call("x.fakeown.build", size_mm=10, save_as="small")
    assert again.meta["cached"] is True and again.id == first.id and _answer(again) == "1000 mm3"


def test_an_edit_without_effect_still_depends_on_the_part(plugins: Any, ws: Workspace) -> None:
    """An op repairs the part "lid", which no parameter names, by an inner call. There is nothing to repair, so the call
    saves the very content that it has read. When the lid changes, the answer does, and so does that of an op that asks
    the first one."""
    plugins(
        "fakemend",
        HEADER
        + '''

@op("x.fakemend.repair", version="1.0.0", produces="mesh", returns=SAID)
def repair(ctx: Ctx, model: MeshIn) -> Result:
    """Repair a part that is sound.

    Args:
        model: the part.
    """
    return Result(data={"answer": "0 repairs"}, models={"out": ctx.load(model)})


@op("x.fakemend.mend", version="1.0.0", produces="mesh", returns=SAID)
def mend(ctx: Ctx) -> Result:
    """Repair the lid.

    Args:
    """
    out = ctx.call("x.fakemend.repair", model="lid").models["out"]
    return Result(data={"answer": f"{out.volume_mm3():.0f} mm3"}, models={"out": out})


@op("x.fakemend.ask", version="1.0.0", produces="mesh", returns=SAID)
def ask(ctx: Ctx) -> Result:
    """Have the lid repaired.

    Args:
    """
    done = ctx.call("x.fakemend.mend")
    return Result(data={"answer": done.data["answer"]}, models={"out": done.models["out"]})
''',
    )
    for op in ("x.fakemend.mend", "x.fakemend.ask"):
        _save(ws, "lid", 10)
        assert _answer(call(op, save_as="mended")) == "1000 mm3"
        assert call(op, save_as="mended").meta["cached"] is True
        _save(ws, "lid", 20)
        assert _answer(call(op, save_as="mended")) == "8000 mm3"


def test_two_states_in_one_run_are_never_repeated(plugins: Any, ws: Workspace) -> None:
    """Another process saves the part between two looks at it: the answer mixes both, so it is not used again, even
    though the part has not changed since the second look."""
    plugins(
        "fakemix",
        HEADER
        + '''

@op("x.fakemix.twice", version="1.0.0", returns=SAID)
def twice(ctx: Ctx) -> dict:
    """The volume of "lid" twice, with a new version in between.

    Args:
    """
    from cad_for_ai.core import reads
    from cad_for_ai.kernel.fixtures import get_fixture

    a = ctx.load("lid", "mesh").volume_mm3()
    if a < 5000:
        with reads.recording(None):  # another process
            ctx.workspace.save(get_fixture("cube", size_mm=20)[0], "lid", op="other", result=None)
    return {"answer": f"{a:.0f} {ctx.load('lid', 'mesh').volume_mm3():.0f}"}
''',
    )
    _save(ws, "lid", 10)
    assert _answer(call("x.fakemix.twice")) == "1000 8000"
    assert _answer(call("x.fakemix.twice")) == "8000 8000"
    assert call("x.fakemix.twice").meta["cached"] is True


def test_a_repeat_loads_no_geometry(plugins: Any, ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    """Comparing what an answer was made from reads names and content numbers, never the parts themselves."""
    _save(ws, "lid", 10)
    op, params = _nested("x.fakedeps.weigh", {"part": "lid"}, 2)
    first = call(op, **params)

    def refuse(*_: Any, **__: Any) -> None:
        raise AssertionError("a repeat loaded a part")

    monkeypatch.setattr(Workspace, "load_object", refuse)
    monkeypatch.setattr(Workspace, "import_file", refuse)
    again = call(op, **params)
    assert again.meta["cached"] is True and again.data == first.data


def test_a_file_is_found_where_a_fresh_run_would_find_it(
    plugins: Any, ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file that the project does not have is read from the current directory: the same call from another directory
    reads the other file. Once the project has one, it is that one."""
    for name in ("here", "there"):
        (ws.root / name).mkdir()
        (ws.root / name / "note.txt").write_text(name, encoding="utf-8")
        monkeypatch.chdir(ws.root / name)
        assert _answer(call("x.fakedeps.read", file="note.txt")) == name
    (ws.root / "note.txt").write_text("project", encoding="utf-8")
    assert _answer(call("x.fakedeps.read", file="note.txt")) == "project"


def test_a_refused_file_beside_the_one_that_is_read(
    plugins: Any, ws: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A server reads files of the project only. That its current directory has another one of that name, which it may
    not read, says nothing about the answer: the repeat comes from the store. When that is the only one, the call is
    refused, and asked again once the settings allow the folder."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    for folder in (ws.root, elsewhere):
        (folder / "note.txt").write_text(folder.name, encoding="utf-8")
    monkeypatch.chdir(elsewhere)
    op, params = _nested("x.fakedeps.read", {"file": "note.txt"}, 1)
    with confined():
        assert _answer(call(op, **params)) == ws.root.name
        assert call(op, **params).meta["cached"] is True
        (ws.root / "note.txt").unlink()
        assert _answer(call(op, **params)) == "E_PATH_OUTSIDE"
        _config(ws, settings={"allow_roots": [elsewhere.as_posix()]})
        assert _answer(call(op, **params)) == "elsewhere"


def test_settings_that_were_not_read_do_not_matter(plugins: Any, ws: Workspace) -> None:
    """A changed currency re-runs what read it, and only that."""
    _save(ws, "lid", 10)
    weigh = call("x.fakedeps.weigh", part="lid")
    op, params = _nested("x.fakedeps.density", {"material": "material:pla"}, 1)
    call(op, **params)
    _config(ws, settings={"currency": "EUR"}, defaults={"printer": "printer:fdm_generic_0.6"})
    again = call("x.fakedeps.weigh", part="lid")
    assert again.meta["cached"] is True and again.id == weigh.id
    assert call(op, **params).meta["cached"] is True


def test_dependency_digests_of_names_paths_and_settings(ws: Workspace) -> None:
    """dep_digest follows a name through its versions and gives "absent" for what is not there."""
    assert dep_digest("model:lid", ws) == "absent"
    _save(ws, "lid", 10)
    ten = dep_digest("model:lid", ws)
    assert ten == ws.resolve("lid").hash == dep_digest("model:lid@v1", ws)
    _save(ws, "lid", 20)
    assert dep_digest("model:lid", ws) != ten == dep_digest("model:lid@v1", ws)
    assert dep_digest("path:note.txt", ws) == "absent"
    (ws.root / "note.txt").write_text("text", encoding="utf-8")
    assert dep_digest("path:note.txt", ws) not in (None, "absent")
    dollars = dep_digest("setting:currency", ws)
    _config(ws, settings={"currency": "EUR"})
    assert dollars != dep_digest("setting:currency", ws) is not None
    assert dep_digest("setting:defaults.nothing", ws) == "absent"
    assert dep_digest("op:x.nobody.here", ws) == "absent"
    assert dep_digest("made up:x", ws) is None


def test_calls_an_op_makes_through_the_python_interface(plugins: Any, ws: Workspace, tmp_path: Path) -> None:
    """An op that uses cad_for_ai.call instead of ctx.call is followed all the same. What it asks in another workspace
    cannot be compared here, so that answer is not stored."""
    plugins(
        "fakeapi",
        HEADER
        + '''

@op("x.fakeapi.ask", version="1.0.0", returns=SAID)
def ask(folder: str = "", fresh: bool = False) -> dict:
    """Weigh "lid" here or in another workspace.

    Args:
        folder: the other workspace.
        fresh: calculate again.
    """
    from cad_for_ai import call

    env = call("x.fakedeps.weigh", part="lid", cache=not fresh, **({"workspace": folder} if folder else {}))
    return {"answer": env.data["answer"] if env.ok else env.error.code}
''',
    )
    assert _follows(ws, "x.fakeapi.ask", {}, lambda: _save(ws, "lid", 10), 0) == ("E_REF_NOT_FOUND", "1000 mm3")
    assert _follows(ws, "x.fakeapi.ask", {}, lambda: _save(ws, "lid", 20), 1) == ("1000 mm3", "8000 mm3")
    asked_afresh = _follows(ws, "x.fakeapi.ask", {"fresh": True}, lambda: _save(ws, "lid", 10), 0)
    assert asked_afresh == ("8000 mm3", "1000 mm3")  # not stored itself, but what it read is known
    other = Workspace.find(explicit=tmp_path / "other")
    for size, answer in ((10, "1000 mm3"), (20, "8000 mm3")):
        _save(other, "lid", size)
        assert _answer(call("x.fakeapi.ask", folder=other.root.as_posix())) == answer


@pytest.mark.brep
def test_a_crosschecked_answer_is_stored(plugins: Any, ws: Workspace) -> None:
    """The second run, on the tessellation, is not stored. Everything it was made from is known all the same, so the
    answer with its verdict on both kernels comes from the store."""
    plugins(
        "fakecross",
        HEADER.replace("MeshIn", "SolidIn")
        + '''

@op("x.fakecross.width", version="1.0.0", returns={"width_mm": Metric("mm", "width")})
def width(ctx: Ctx, model: SolidIn) -> dict:
    """The width of a solid.

    Args:
        model: the solid.
    """
    (x0, _, _), (x1, _, _) = ctx.load(model).bbox()
    return {"width_mm": x1 - x0}
''',
    )
    params = {"model": "fixture:cube:size_mm=10,kernel=brep", "crosscheck": True}
    first = call("x.fakecross.width", **params)
    assert first.ok and first.data["width_mm"] == pytest.approx(10) and first.meta["cached"] is False
    repeat = call("x.fakecross.width", **params)
    assert repeat.meta["cached"] is True and repeat.id == first.id


def test_the_code_of_a_fixture_that_a_plugin_brings(plugins: Any, ws: Workspace) -> None:
    """A plugin's fixture is an input made of code: after an edit of that file the op that names it in a text runs
    again, although its own file is unchanged."""
    source = """
from cad_for_ai.kernel.fixtures import get_fixture
from cad_for_ai.plugin import fixture


@fixture("fakeknob", kernels=("mesh",))
def fakeknob(kernel: str):
    return get_fixture("cube", size_mm=10)
"""
    path = plugins("fakeknobs", source)
    for depth in (0, 1):
        op, params = _nested("x.fakedeps.weigh", {"part": "fixture:fakeknob"}, depth)
        assert _answer(call(op, **params)) == "1000 mm3"
        assert call(op, **params).meta["cached"] is True
    forget_file(path)
    plugins("fakeknobs", source.replace("size_mm=10", "size_mm=20"))
    for depth in (0, 1):
        op, params = _nested("x.fakedeps.weigh", {"part": "fixture:fakeknob"}, depth)
        assert _answer(call(op, **params)) == "8000 mm3"


def test_another_external_program(plugins: Any, ws: Workspace, tmp_path: Path) -> None:
    """An op that runs a program without declaring it depends on the file it ran and on its configuration."""
    plugins(
        "fakeprog",
        HEADER
        + '''
from cad_for_ai.plugin import ToolAdapter, register_tool, run_tool


@register_tool
class FakeProgram(ToolAdapter):
    name = "fakeprogram"

    def argv(self, job, workdir):
        return ["-c", "import sys; print(sys.version)"]

    def collect(self, run, job):
        return {}


@op("x.fakeprog.run", version="1.0.0", returns=SAID)
def run(ctx: Ctx) -> dict:
    """Run the configured program.

    Args:
    """
    run_tool(ctx.tool("fakeprogram"), {}, ctx=ctx, timeout_s=60)
    return {"answer": "ran"}
''',
    )
    import sys

    _config(ws, tools={"fakeprogram": {"exe": sys.executable}})
    first = call("x.fakeprog.run")
    assert _answer(first) == "ran" and call("x.fakeprog.run").meta["cached"] is True
    recorded = ws.result(first.id)["deps"]["tool:fakeprogram"]
    assert dep_digest("tool:fakeprogram", ws) == recorded
    program = tmp_path / "program.bin"
    program.write_bytes(b"one")
    _config(ws, tools={"fakeprogram": {"exe": str(program)}})
    before = dep_digest("tool:fakeprogram", ws)
    program.write_bytes(b"another one")
    assert len({recorded, before, dep_digest("tool:fakeprogram", ws)}) == 3
    _config(ws, tools={"fakeprogram": {"exe": str(tmp_path / "gone")}})
    assert dep_digest("tool:fakeprogram", ws) == "absent"


def test_an_answer_of_a_parallel_run_carries_the_same_dependencies(plugins: Any, ws: Workspace) -> None:
    """Inner calls on several threads (ctx.map) are followed like calls in a row, and so is a part that the op loads on
    a thread it has started itself."""
    plugins(
        "fakemap",
        HEADER
        + '''

@op("x.fakemap.sum", version="1.0.0", returns=SAID)
def total(ctx: Ctx, parts: str) -> dict:
    """The volumes of several parts, measured in parallel.

    Args:
        parts: their names.
    """
    seen = ctx.map(lambda p: ctx.call("x.fakedeps.weigh", part=p).data["answer"], parts.split(), threads=4)
    return {"answer": ", ".join(seen)}


@op("x.fakemap.alone", version="1.0.0", returns=SAID)
def alone(ctx: Ctx, part: str) -> dict:
    """The volume of a part that is loaded on a thread of the op's own.

    Args:
        part: its name.
    """
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(1) as pool:
        return {"answer": f"{pool.submit(ctx.load, part, 'mesh').result().volume_mm3():.0f} mm3"}
''',
    )
    for name in ("one", "two", "three"):
        _save(ws, name, 10)
    before = call("x.fakemap.sum", parts="one two three")
    assert _answer(before) == "1000 mm3, 1000 mm3, 1000 mm3"
    _save(ws, "three", 20)
    assert _answer(call("x.fakemap.sum", parts="one two three")) == "1000 mm3, 1000 mm3, 8000 mm3"
    asked = _follows(ws, "x.fakemap.alone", {"part": "one"}, lambda: _save(ws, "one", 20), 0)
    assert asked == ("1000 mm3", "8000 mm3")


def test_answers_of_the_earlier_key_format_are_not_used(
    plugins: Any, ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Older versions stored answers without these entries: the key names its format, so they are not served, while
    their stored results stay readable."""
    from cad_for_ai.core import cache as cache_mod

    _save(ws, "lid", 10)
    with monkeypatch.context() as patch:
        patch.setattr(cache_mod, "KEY_FORMAT", 1)
        old = call("x.fakedeps.weigh", part="lid")
        assert call("x.fakedeps.weigh", part="lid").meta["cached"] is True
    new = call("x.fakedeps.weigh", part="lid")
    assert new.meta["cached"] is False and new.id != old.id
    assert ws.result(old.id)["data"] == {"answer": "1000 mm3"}
    assert ws.resolve("lid").version == 1


def test_scripts_may_be_forbidden_later(plugins: Any, ws: Workspace) -> None:
    """A setting that an inner call read counts for the caller."""
    plugins(
        "fakeallow",
        HEADER
        + '''

@op("x.fakeallow.ask", version="1.0.0", returns=SAID)
def ask(ctx: Ctx) -> dict:
    """Whether scripts may run.

    Args:
    """
    return {"answer": str(ctx.settings.allow_scripts)}
''',
    )
    op, params = _nested("x.fakeallow.ask", {}, 1)
    assert _answer(call(op, **params)) == "True"
    _config(ws, settings={"allow_scripts": False})
    assert _answer(call(op, **params)) == "False"


def test_a_copied_section_of_the_settings_counts_as_a_whole() -> None:
    """A plugin can copy the defaults to add its own; every entry of the section then belongs to what it read."""
    from cad_for_ai.core.config import Settings, SettingsView

    deps: dict[str, str] = {}
    settings = Settings(defaults={"printer": "printer:fdm_generic_0.4", "scale": 2.0})
    copied = SettingsView(settings, deps).defaults.copy()
    assert copied == {"printer": "printer:fdm_generic_0.4", "scale": 2.0} and type(copied) is dict
    assert "setting:defaults" in deps


def test_the_runtime_reads_no_setting_for_the_op(plugins: Any, ws: Workspace) -> None:
    """Settings the runtime itself looks at (time limits, token budget, cache size) are no part of an answer."""
    first = call("x.fakedeps.declared", model="fixture:cube")
    assert not [k for k in ws.result(first.id)["deps"] if k.startswith("setting:")]
    _config(ws, settings={"budget_tokens": 300, "cache_gb": 1.5, "timeouts_s": {"fast": 30}})
    assert call("x.fakedeps.declared", model="fixture:cube").meta["cached"] is True
    assert runtime.session_state()[1] == {}
