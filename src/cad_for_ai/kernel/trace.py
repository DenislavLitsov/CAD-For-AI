"""Where the faces of a model came from (section 2.6). Every kernel step that makes a model from others notes which face
of a source became which face of the result, and the matrix when it only moved the part. kernel.carry reads the notes
to keep tags and intents on the faces they were put on, whatever these are called afterwards.

The notes belong to the model object in memory: they are neither stored nor hashed. A model without them (loaded, or
built from arrays) has no known past, and carry then goes by exact names.

The same holds for the entities of sketches and drawings, whose ids take the place of the face ids.
"""

from __future__ import annotations

from collections.abc import Hashable, Iterable, Sequence
from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    import numpy as np

    from cad_for_ai.kernel.model import Model

__all__ = [
    "Found",
    "Step",
    "Trace",
    "follow",
    "forget",
    "from_tagged",
    "motion",
    "note",
    "note_entities",
    "note_found",
    "note_move",
    "of_finished",
    "relabelled",
    "rows",
    "trace_of",
    "way",
]


class Step(NamedTuple):
    """One source of a model."""

    source: Trace
    faces: Any  # rows (face id of the source, face id here), int array (n, 2); None: every face keeps its id
    merged: Any = None  # rows of the faces that went into one that goes on as another face
    move: Any = None  # 4x4 matrix the source went through; None: it stayed where it was


class Trace:
    """The past of one model: a step per source, the first operand first. tagged: whether the model has tags or
    intents itself. finished: it is the result of a call or a version of the workspace, so these are its own."""

    __slots__ = ("finished", "steps", "tagged")

    def __init__(self, model: Model, steps: Sequence[Step] = (), *, finished: bool = False) -> None:
        self.steps = tuple(steps)
        self.tagged = bool(getattr(model, "tags", None) or getattr(model, "intents", None))
        self.finished = finished


class Found(NamedTuple):
    """What a selector of a source became on the result (kernel.follow)."""

    text: str | None  # None: lost
    why: str = "gone"  # when lost
    kind: str = "face"
    missing: frozenset[Hashable] = frozenset()  # the entities of the source that are not there
    of: int = 0  # how many entities it picked on the source
    more: tuple[str, ...] = ()  # names of new entities that match its filter as well, but do not belong to it
    over: bool = False  # a plane at the same place whose normal points the other way


def trace_of(model: Model) -> Trace:
    """The model's past (empty when nothing was noted)."""
    known = model.__dict__.get("_trace")
    return known or model.__dict__.setdefault("_trace", Trace(model))  # one, also for two threads


def rows(pairs: Iterable[tuple[int, int]]) -> np.ndarray:
    """(face id of a source, face id of the result) pairs as Step.faces keeps them."""
    import numpy as np

    return np.array(list(pairs), dtype=np.int64).reshape(-1, 2)


def relabelled(old: np.ndarray, new: np.ndarray) -> np.ndarray:
    """Step.faces for triangles that got the labels `new` instead of `old` (0: no face)."""
    import numpy as np

    pairs = np.unique(np.asarray(old, dtype=np.int64) << 32 | np.asarray(new, dtype=np.int64))
    faces = np.column_stack([pairs >> 32, pairs & 0xFFFFFFFF])
    return faces[(faces > 0).all(axis=1)]  # type: ignore[no-any-return]


def note(model: Model, *sources: tuple[Any, ...]) -> None:
    """`model` was made from these models in place: (source, faces[, merged]) each as in Step, the first operand
    first."""
    object.__setattr__(model, "_trace", Trace(model, [Step(trace_of(src), *rows) for src, *rows in sources]))


def note_move(model: Model, source: Model, matrix: np.ndarray) -> None:
    """`model` is `source` moved by the 4x4 matrix; the faces are as noted before, else they keep their ids."""
    src = trace_of(source)
    step = next((s for s in trace_of(model).steps if s.source is src), Step(src, None))
    object.__setattr__(model, "_trace", Trace(model, [step._replace(move=matrix)]))


def note_found(model: Model, source: Model, pairs: Iterable[tuple[int, int]]) -> None:
    """More faces of `source`, the only source of `model`, that an op found again itself: (face id there, here)."""
    found = dict(pairs)
    steps = way(model, source) or []
    known = follow([i for i, _ in source.names.items() if i not in found], steps)
    faces = rows([*((i, j) for i, new in known.items() for j in new), *found.items()])
    object.__setattr__(model, "_trace", Trace(model, [Step(trace_of(source), faces, move=motion(steps))]))


def note_entities(
    model: Model, *sources: tuple[Model, Iterable[tuple[str, str]]], move: np.ndarray | None = None
) -> None:
    """The sketch or flat `model` was drawn from these: (source, (name of an entity there, its name here)), "e3" or
    "CUT/e3". Names that one of the two does not have are left out."""
    from cad_for_ai.kernel.select import entity_ids

    here = entity_ids(model)
    notes = []
    for source, pairs in sources:
        there = entity_ids(source)
        faces = rows((there[old], here[new]) for old, new in pairs if old in there and new in here)
        notes.append((source, faces, None, move))
    note(model, *notes)


def forget(model: Model) -> None:
    """Drop the model's past: a finished result starts a new one, so that a long session does not pile up notes."""
    object.__setattr__(model, "_trace", Trace(model, finished=True))


def from_tagged(model: Model) -> bool:
    """Whether the model, or one it was made from, has tags or intents: then somebody will ask for the way back."""
    stack, seen = [trace_of(model)], set()
    while stack:
        here = stack.pop()
        if here.tagged:
            return True
        if id(here) not in seen:
            seen.add(id(here))
            stack.extend(step.source for step in here.steps)
    return False


def of_finished(model: Model) -> bool:
    """Whether the model is a finished one, or was made of nothing else: the calls that made those have followed the
    records of their own inputs, and what a kernel step has dropped since is not known here."""
    stack, seen = [trace_of(model)], set()
    while stack:
        here = stack.pop()
        if here.finished or id(here) in seen:
            continue
        if not here.steps:
            return False
        seen.add(id(here))
        stack.extend(step.source for step in here.steps)
    return True


def way(output: Model, source: Model, inputs: Iterable[Model] = ()) -> list[Step] | None:
    """The steps from `source` to `output`, oldest first, or None when `output` was not made from it. A way through
    another one of `inputs` does not count (that model has its own copy of the records). When several ways lead back,
    as in the union of a model with moved copies of itself, the first operand's counts."""
    goal = trace_of(source)
    closed = {id(trace_of(m)) for m in inputs} - {id(goal)}
    stack: list[tuple[Trace, Any]] = [(trace_of(output), None)]
    while stack:
        here, link = stack.pop()
        if here is goal:
            steps = []
            while link is not None:
                step, link = link
                steps.append(step)
            return steps
        if id(here) not in closed:
            closed.add(id(here))
            stack.extend((step.source, (step, link)) for step in reversed(here.steps))
    return None


def follow(faces: Iterable[int], steps: Iterable[Step], *, alone: bool = True) -> dict[int, set[int]]:
    """Face id of the source -> its ids at the end of the way (an empty set: the face is gone). alone: a face that was
    merged with one outside `faces` counts as gone too, since it can no longer be told from that one."""
    now = {int(f): {int(f)} for f in faces}
    for step in steps:
        if step.faces is None:
            continue
        rows = step.faces.tolist()
        if not alone and step.merged is not None:
            rows += step.merged.tolist()
        became: dict[int, set[int]] = {}
        for old, new in rows:
            became.setdefault(old, set()).add(new)
        mine = set().union(*now.values())
        shared = {new for old, new in rows if old not in mine} if alone else set()
        now = {f: set().union(*(became.get(i, ()) for i in ids)) - shared for f, ids in now.items()}
    return now


def motion(steps: Iterable[Step]) -> np.ndarray | None:
    """The 4x4 matrix of all moves on the way; None when the part stayed in place."""
    total = None
    for step in steps:
        if step.move is not None:
            total = step.move if total is None else step.move @ total
    return total
