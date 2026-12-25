"""Which model a name means at the end of a run (section 5.2; pipeline.execute asks when all steps are done).

A step that changes a model saves the next version of it under the same name. Steps that start from the same version
make variants. Each is right for whoever goes on from it as `$step`, but the name alone means the one that was saved
last, and that is chance. `left_out` follows the versions through the run and says what the name lacks. It says nothing
where every variant can be found under another name: it was saved under one of its own (`save:`), or it has gone into
something that was made with it, like two pins that are cut from one plate. Nor does it where a later step puts the
variants together under their own name, and where they are equal. Which step was faster decides what the name means, not
whether this is said.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

__all__ = ["VERSION_RE", "Made", "left_out", "whole_models"]

VERSION_RE = re.compile(r"[a-z][a-z0-9_-]{0,63}@v\d+")
_MOST = 4  # variants named in a warning


@dataclass(frozen=True)
class Made:
    """What a step has made, and from what. Models are versions: "plate@v2"."""

    step: str
    models: tuple[str, ...]  # the main one ("$step") first
    read: frozenset[str] = frozenset()  # the whole models that went into it (a drawing only shows the part)
    source: str | None = None  # the one that it changed, None for a file and where it made something new
    edits: bool = False  # the main model is the next version of that one and has its name


def whole_models(params: Any, plain: Sequence[str]) -> Iterator[str]:
    """The versions among a step's parameters, also those that a plain name stood for (`plain`: meta.read of its reply).
    A face of a model ("plate@v2::plate.top") is no whole one."""
    if isinstance(params, str):
        if VERSION_RE.fullmatch(params):
            yield params
        yield from (ref for ref in plain if params in (_name(ref), f"{_name(ref)}@latest"))
    elif isinstance(params, (Mapping, list, tuple)):
        for item in params.values() if isinstance(params, Mapping) else params:
            yield from whole_models(item, plain)


def _name(ref: str) -> str:
    return ref.partition("@")[0]


def _number(ref: str) -> int:
    return int(ref.rpartition("@v")[2])


def left_out(steps: Sequence[Made], content: Callable[[str], str] = str) -> list[dict[str, Any]]:
    """W_VERSION_RACE for each name under which a step has saved a changed part, when its newest version of this run
    lacks what other steps have made under it: {"code", "msg", "step"}, the step that made this version. `content(ref)`
    is what a version holds; two versions of a name with the same content are one here."""
    keys: dict[str, tuple[str, str]] = {}  # version -> (name, content)
    versions: dict[tuple[str, str], set[str]] = {}  # and back: the versions that hold it
    makers: dict[tuple[str, str], list[Made]] = {}

    def key(ref: str) -> tuple[str, str]:
        if ref not in keys:
            keys[ref] = _name(ref), content(ref)
            versions.setdefault(keys[ref], set()).add(ref)
        return keys[ref]

    for made in steps:
        for ref in made.models:
            makers.setdefault(key(ref), []).append(made)
    by_ref = {ref: made for made in steps for ref in made.models}
    newest = {_name(ref): ref for ref in sorted(by_ref, key=_number)}  # what each name means now

    def behind(model: tuple[str, str]) -> set[tuple[str, str]]:
        """The model and all that it was made from in this run."""
        found: set[tuple[str, str]] = set()
        todo = [model]
        while todo:
            if (one := todo.pop()) not in found:
                found.add(one)
                todo += [key(ref) for made in makers.get(one, ()) for ref in made.read]
        return found

    def left(name: str) -> list[tuple[str, str]]:
        """The models under this name that its newest version lacks, only the last one where they follow each other."""
        inside = behind(key(newest[name]))
        lost = [m for m in makers if m[0] == name and m not in inside]
        within = {one for m in lost for one in behind(m) if one != m}
        return sorted((m for m in lost if m not in within), key=lambda m: min(map(_number, versions[m])))

    def shown(model: tuple[str, str]) -> str:
        """ "left (plate@v2)", the newest version of the model that a step has made."""
        ref = max((r for r in versions[model] if r in by_ref), key=_number)
        return f"{by_ref[ref].step} ({ref})"

    changed = {_name(made.models[0]) for made in steps if made.edits or made.source}
    lacks = {name: left(name) for name in sorted(changed)}
    # what can be found under a name: all that is in its newest version, and in those that the warning about it names
    found = {name: set().union(*map(behind, (key(ref), *lacks.get(name, ())))) for name, ref in newest.items()}
    out = []
    for name, others in lacks.items():
        last = newest[name]
        elsewhere = set().union(*(there for other, there in found.items() if other != name))
        if others and not {key(last), *others} <= elsewhere:
            listed = ", ".join(map(shown, others[:_MOST]))
            if len(others) > _MOST:
                listed += f" and {len(others) - _MOST} more"
            shared = set.intersection(*map(behind, (key(last), *others)))
            common = [ref for m in shared if m[0] == name for ref in versions[m]]
            both = "both" if len(others) == 1 else "all"
            why = f": {both} start from {max(common, key=_number)}" if common else ""
            msg = (
                f"{name} alone now means {shown(key(last))}, not {listed}{why}. For one part with all changes let each "
                "step go on from the one before; for variants give each its own name with save:"
            )
            out.append({"code": "W_VERSION_RACE", "msg": msg, "step": by_ref[last].step})
        line = [last]  # back to the version that the run started from
        while line[-1] in by_ref and by_ref[line[-1]].source not in (None, *line):
            line.append(str(by_ref[line[-1]].source))
        # with save: the name can change on the way, and the versions of another name have numbers of their own
        first = min(_number(ref) for ref in line if _name(ref) == name)
        between = [f"{name}@v{v}" for v in range(first + 1, _number(last))]
        foreign = [ref for ref in between if ref not in by_ref and key(ref) not in behind(key(last))]
        if foreign:  # saved by somebody else meanwhile, or before the run when a step names an older version itself
            msg = f"{last} is made from v{first}: what changed up to v{_number(foreign[-1])} is not in it"
            out.append({"code": "W_VERSION_RACE", "msg": msg, "step": by_ref[last].step})
    return out
