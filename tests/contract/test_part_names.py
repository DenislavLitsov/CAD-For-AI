"""A face named with its part in front ("block::box.top", "block@v1::box.top") is the same face as the plain name, in every
operation of the catalogue that takes a face, an edge or another entity of its model. The agent guide recommends this
form and the viewer returns it, and an exact solid counts its faces from 0 while its triangles have labels from 1.

The operations and their selectors come from the catalogue: a parameter typed as a selector (FaceSel, EdgeSel,
EntitySel, also in a list), and each text of an operation's first example that selects something on the example's model
({"at": "box.top"}, {"box.top": "paint_red"}). The other parameters are those of the example. A new operation is covered
as soon as it is registered. When none of its replies here is an answer, it needs an example that uses the selector.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator, Mapping
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.execute import CallOptions, execute, in_process
from cad_for_ai.core.refs import parse_selector
from cad_for_ai.core.schema import _typed_params
from cad_for_ai.kernel.names import NameTable
from cad_for_ai.plugins import contract
from cad_for_ai.testing import call as build
from cad_for_ai.testing.contract import op_names

pytestmark = pytest.mark.brep

Spot = tuple[Any, ...]  # the way to a selector in the params; its last step ("key", k) is a key of a mapping

ENTITIES = ("face", "edge", "vertex", "body")
FIRST = {"heavy": 2, "slow": 4}  # how many of the names a costly operation tries; the others eight
RAILS = {"part.sweep"}  # the path of a sweep is an entity of any model
OPEN_BOX = "open box"
# other calls than the examples: a path and a loop of free edges on the model, a flat wall (a round one takes minutes)
CALLS: dict[str, dict[str, Any]] = {
    "part.surface_fill": {"model": OPEN_BOX, "boundary": "rim"},
    "part.sweep": {
        "model": "fixture:box:kernel=brep",
        "path": "box.side[-x]^box.side[-y]",
        "profile": "fixture:part_circle:r_mm=1,cx_mm=-5,cy_mm=-10",
    },
    "gcode.coverage": {
        "toolpath": "fixture:gcode_zone_bar:infill_along=y",
        "model": "fixture:box:x_mm=6,y_mm=20,z_mm=4",
        "zones": ["box.side[-x]"],
        "load_dir": "+y",
        "reach_mm": 1.0,
    },
}


# --- the selectors of the catalogue ---------------------------------------------------------------------------------


def _texts(value: Any, path: Spot = ()) -> Iterator[tuple[Spot, str]]:
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, Mapping):
        for key, item in value.items():
            yield (*path, ("key", key)), key
            yield from _texts(item, (*path, key))
    elif isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            yield from _texts(item, (*path, i))


def _refs(node: Any, many: bool = False) -> Iterator[tuple[tuple[str, ...], bool]]:
    if node.kind == "str" and node.ref is not None and node.ref.entity:
        yield tuple(k for k in ENTITIES if k in node.ref.kinds), many
    for arg in node.args or ():
        yield from _refs(arg, many or node.kind == "list")


def _typed(name: str) -> dict[str, tuple[tuple[str, ...], bool]]:
    """Parameter -> (the kinds of entities it takes, whether it is a list), without those for planes and axes."""
    infos, _ = _typed_params(contract.spec_of(name))
    found = {p.name: next(iter(_refs(p.node)), ((), False)) for p in infos or ()}
    return {param: typed for param, typed in found.items() if typed[0]}


def _params(name: str) -> dict[str, Any]:
    """The call to vary: the first example with a selector in it, else the first one."""
    calls = [CALLS[name]] if name in CALLS else [dict(e.params) for e in contract.spec_of(name).examples]
    main = _main(name)
    with_one = [c for c in calls if any(_is_selector(t) for path, t in _texts(c) if path[0] != main)]
    return copy.deepcopy([*with_one, *calls, {}][0])


def _main(name: str) -> str | None:
    """The parameter with the part that the selectors are on."""
    infos, _ = _typed_params(contract.spec_of(name))
    return next((p.name for p in infos or () if p.name in ("model", "asm")), None)


def _is_selector(text: str) -> bool:
    try:
        parse_selector(text.rpartition("/")[2])
    except CadError:
        return False
    return "." in text or "(" in text


NAMES = [
    name
    for name in op_names()
    if (main := _main(name)) is not None
    and (_typed(name) or any(_is_selector(t) for path, t in _texts(_params(name)) if path[0] != main))
]
FACES = [name for name in NAMES if any(kinds == ("face",) for kinds, _ in _typed(name).values())]


def _kind(model: Any, text: str) -> str | None:
    """What a text selects on a model: "face", "edge", ..., or None."""
    try:
        found = Ctx(op="test").entities(text, model)
    except (CadError, NotImplementedError):
        return None
    return found.kind if found.kind in ENTITIES else None


def _spots(name: str, model: Any) -> tuple[dict[str, Any], dict[Spot, tuple[str, ...]]]:
    """The params of the operation's example with room for its selectors, and which kinds each of these takes."""
    params, main = _params(name), _main(name)
    spots: dict[Spot, tuple[str, ...]] = {}
    for spot, text in _texts({k: v for k, v in params.items() if k != main}):
        kind = _kind(model, text)
        if kind is not None:
            spots[spot] = ("face",) if kind == "body" else (kind,)
    for param, (kinds, many) in _typed(name).items():
        if not any(spot[0] == param for spot in spots):
            params[param] = ["", ""] if many else ""
            spots.update(dict.fromkeys([(param, 0), (param, 1)] if many else [(param,)], kinds))
    return params, spots


def _put(params: dict[str, Any], spot: Spot, text: str) -> None:
    place: Any = params
    for step in spot[:-1]:
        place = place[step]
    if isinstance(spot[-1], tuple):  # a key: the others keep their order
        items = [(text if key == spot[-1][1] else key, item) for key, item in place.items()]
        place.clear()
        place.update(items)
    else:
        place[spot[-1]] = text


def _now(params: dict[str, Any], spot: Spot) -> str:
    place: Any = params
    for step in spot[:-1]:
        place = place[step]
    return str(spot[-1][1] if isinstance(spot[-1], tuple) else place[spot[-1]])


# --- the parts -------------------------------------------------------------------------------------------------------


def _load(ref: str) -> Any:
    return Ctx(op="test").load(ref)


@cache
def _block() -> Any:
    """An exact box with three different sides: box.top, box.side[+x], ..."""
    return _load("fixture:box:x_mm=40,y_mm=24,z_mm=10,kernel=brep")


@cache
def _other() -> Any:
    return _load("fixture:box:x_mm=30,y_mm=18,z_mm=12,kernel=brep")


@cache
def _row() -> Any:
    """Three boxes in one exact model, 0.5 mm and 1.2 mm apart."""
    boxes = [
        build(
            "model.transform", model=_load(f"fixture:box:x_mm=10,y_mm={y},z_mm=8,kernel=brep"), translate_mm=[x, 0, 0]
        )
        for x, y in ((0, 12), (10.5, 14), (21.7, 16))
    ]
    a, *b = [r.models["out"] for r in boxes]
    return build("part.boolean", a=a, b=b, op="union").models["out"]


@cache
def _sample(name: str) -> Any:
    """The part of the operation's own example, as an exact solid when it can be one."""
    ref = _params(name).get(_main(name))
    if ref == OPEN_BOX:
        import build123d as bd

        from cad_for_ai.kernel.brep import BrepModel

        shell = BrepModel.from_shape(bd.Shell(bd.Box(10, 20, 30).faces().sort_by(bd.Axis.Z)[:-1]), feature="open")
        rim = [shell.edge_name(i) for i in range(len(shell.edges())) if len(shell.edge_faces(i)) == 1]
        return shell.evolve(tags={"rim": "+".join(rim)})
    if not isinstance(ref, str) or not ref.startswith("fixture:"):
        return _block()
    fixture, _, rest = ref.removeprefix("fixture:").partition(":")
    given = [p for p in rest.split(",") if p and not p.startswith(("kernel=", "segments=", "k="))]
    try:
        return _load(f"fixture:{fixture}:" + ",".join([*given, "kernel=brep"]))
    except (CadError, TypeError):
        return _load(ref)


def _choices(model: Any, kinds: tuple[str, ...], limit: int) -> list[str]:
    """Names of all faces (or edges) of a model, or `limit` of them from the first to the last; one edge and one corner
    besides for a parameter that takes them too."""
    if model.kind == "asm":
        names = [f"{part}/{face}" for part in sorted(model.parts) for face in model.part_model(part).names.names()]
    else:
        names = model.names.names() if "face" in kinds else sorted(model.edge_names())
    if len(names) > limit:
        names = [names[round(i * (len(names) - 1) / (limit - 1))] for i in range(limit)]
    if "face" in kinds and "edge" in kinds:
        names[1:1] = [min(model.edge_names()), "vertices(max=x)"]
    return names


# --- the calls -------------------------------------------------------------------------------------------------------


def _call(name: str, params: Mapping[str, Any], ws: Any) -> Any:
    kept = {"save_as": "made"} if contract.spec_of(name).produces is not None else {}
    with in_process():
        return execute(name, {**params, **kept}, CallOptions(cache=False, workspace=Path(ws.root)))


def _shape(model: Any) -> str:
    """The geometry of a produced model, whatever its faces are called."""
    return str(model.evolve(names=NameTable(), tags={}, intents=(), meta={}).version_hash())


def _answer(env: Any, part: str) -> str:
    """What a reply says, its numbers and shapes or its error, with "part::" taken out of the refs it repeats."""
    if env.ok:
        returns, full = contract.spec_of(env.op.partition("@")[0]).returns, env.full
        data = {k: v for k, v in full["data"].items() if not returns[k].volatile}
        shapes = [_shape(env.model(role)) for role in env.models]
        said: Any = [data, full["verdict"], full["checks"], full["findings"], shapes]
    else:
        said = [env.error.code, env.error.msg]
    return json.dumps(said, default=str).replace(f"{part}@v1::", "").replace(f"{part}::", "")


@pytest.mark.parametrize("name", NAMES)
def test_the_part_in_front_changes_nothing(name: str, ws: Any) -> None:
    """Every face of an exact box with three different sides, and of three boxes in a row where bodies count; of the
    part of the operation's example when it cannot answer on a box: the plain name, "part::name" and "part@v1::name"
    give one answer."""
    main, limit, sample = _main(name), FIRST.get(contract.spec_of(name).cost, 8), _sample(name)
    parts = {"block": _block(), "sample": sample} if sample.kind != "asm" else {"sample": sample}
    if any("body" in kinds for kinds, _ in _typed(name).values()) and sample.kind != "asm":
        parts = {"row": _row(), **parts}
    answers, selectors = 0, []
    for part, model in parts.items():
        if part == "sample" and answers:
            continue
        ws.save(model, part, op="test", result=None)
        params, spots = _spots(name, sample)
        choices = {spot: _choices(model, kinds, limit) for spot, kinds in spots.items()}
        if not any(choices.values()):
            continue
        # the example as it is, then each name in each of the places
        tries = [{spot: _now(params, spot) or names[0] for spot, names in choices.items()}] if part == "sample" else []
        for i in range(max(map(len, choices.values()))):
            tries.append({spot: names[(i + j) % len(names)] for j, (spot, names) in enumerate(choices.items())})
        for i, chosen in enumerate(tries):
            said = []
            for front in ("", f"{part}@v1::" if i % 2 else f"{part}::"):
                call = {**copy.deepcopy(params), main: part}
                for spot, text in chosen.items():
                    _put(call, spot, front + text)
                env = _call(name, call, ws)
                said.append(_answer(env, part))
                answers += env.ok
            assert said[0] == said[1], f"{name} {chosen} on {part}: the part in front gives another answer"
        selectors += list(spots)
    if selectors:
        assert answers, f"{name}: no call here gives an answer; it needs an example that uses {selectors[0]}"


@pytest.mark.parametrize("name", sorted(set(NAMES) - RAILS))
def test_an_entity_of_another_part_or_version_is_refused(name: str, ws: Any) -> None:
    """A face is a number inside: on another part it would be read as the face that has this number here."""
    model = _sample(name)
    params, spots = _spots(name, model)
    if not spots:
        return
    changed = build("model.transform", model=model, translate_mm=[1, 0, 0]).models["out"]
    for part, version in (("other", _other()), ("part", changed), ("part", model)):
        ws.save(version, part, op="test", result=None)
    own = {spot: _now(params, spot) or _choices(model, kinds, 2)[0] for spot, kinds in spots.items()}
    for spot in own:
        for front in ("part@v1", "other"):
            call = {**copy.deepcopy(params), _main(name): "part"}
            for place, text in own.items():
                _put(call, place, f"{front}::{text}" if place == spot else text)
            env = _call(name, call, ws)
            assert not env.ok, (name, spot, front, env.summary)
            assert env.error.code == "E_PARAM_CONFLICT", (name, spot, front, env.error)
            assert env.error.param == spot[0], (name, env.error)
            assert ("other@v1" if front == "other" else "part@v1") in env.error.msg and "part@v2" in env.error.msg
            assert env.error.fix


@pytest.mark.parametrize("name", FACES)
def test_a_parameter_for_faces_takes_nothing_else(name: str, ws: Any) -> None:
    """An edge is refused, never read as the face with its number; `all` is refused or means every face."""
    sample = _sample(name)
    model = sample if getattr(sample, "sheet", None) is not None else _block()
    ws.save(model, "part", op="test", result=None)
    params, _ = _spots(name, sample)
    for param, (kinds, many) in _typed(name).items():
        if kinds != ("face",):
            continue

        def said(text: str, param: str = param, many: bool = many) -> Any:
            return _call(name, {**copy.deepcopy(params), "model": "part", param: [text] if many else text}, ws)

        edge, every = said(min(model.edge_names())), said("all")
        assert not edge.ok, (name, param, edge.summary)
        assert edge.error.code == "E_PARAM_TYPE", (name, param, edge.error)
        assert not every.ok or _answer(every, "part") == _answer(said("faces(all)"), "part")
