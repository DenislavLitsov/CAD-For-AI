"""What selects on the result of a step what a selector picked on its input (section 2.6): kernel.carry keeps tags and
intent targets on their entities with it.

- Faces go where kernel.trace says, or to the faces of the same exact name when nothing was noted. A piece number
  ("wall~2") then counts only while the name has the same pieces: with one more or less all of them are numbered anew.
- Edges and vertices go to the ones between the faces that their faces became. Where several join the same faces, each
  goes to the one it lies on. Vertices of a mesh have no names: a corner goes to the one at its place.
- Points, axes, planes and triangle corners go where the move of the part takes them, and so do bodies. A body that a
  step changed goes to the one with its faces.
- Entities of sketches and drawings go where kernel.trace says. When nothing was noted, a line that looks the same (the
  same kind, size and place) is the same one.

`all` and faces(all) mean whatever there is. Any other selector stays as it is when it picks exactly these entities on
the result. Else it is written anew: as their names ("box.top", "pin.wall~2"), as the selector without what else it
picks when that is shorter ("faces(type=cyl)-pin.wall"), or as their place when they have no names. Entities that are
gone, or merged with others so that they cannot be told apart, are lost: another entity never takes their place.

A filter in a requirement can be meant as a rule, though: faces(type=cyl) for every bore, also one that is drilled later.
`New` says what becomes of new faces that match it.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from functools import cached_property, partial
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.refs import SelectorAst, _depth0_find, parse_entity_ref, parse_selector
from cad_for_ai.kernel.names import piece_base, sort_names
from cad_for_ai.kernel.select import Selector, _split_eref, entity_ids, nearest_on_segments, segments
from cad_for_ai.kernel.trace import Found, Step, follow, motion, way

if TYPE_CHECKING:
    from cad_for_ai.kernel.model import Model, Selection

__all__ = ["LOST", "Faces", "Source", "between_frames", "picked_by_place", "stored_target"]

LOST = ("E_REF_NOT_FOUND", "E_REF_STALE")
# What becomes of new entities that match a filter: "" nothing; "tell": they do not belong to it, Found.more names
# them; "join": they do; "group": they do when it picked several before, else it can mean just this one.
New = Literal["", "tell", "group", "join"]
_PLACES = 200  # so many entities without names are written down one by one, each with its place


class Faces:
    """Which faces of `result` the faces of `source` became: by the noted `steps`, else by exact name, leaving out the
    faces known to come from another input (`taken`). `renamed` (carry's name_map) goes before both."""

    def __init__(
        self,
        source: Model,
        result: Model,
        steps: Sequence[Step] | None,
        renamed: Mapping[str, str | None] = MappingProxyType({}),
        taken: Callable[[], set[int]] = set,
    ) -> None:
        self.source = source
        self.result = result
        self.steps = steps
        self.renamed = renamed
        self.taken = taken

    @cached_property
    def present(self) -> set[int]:
        """The face ids of the result."""
        return _face_ids(self.result)

    @cached_property
    def ids(self) -> dict[str, list[int]]:
        """Exact face name of the source -> face ids."""
        return _by_name(self.source.names.items())

    @cached_property
    def _pieces(self) -> dict[str, set[int]]:
        """Bare face name of the result -> the ids of all its pieces."""
        named = ((i, piece_base(name)) for i, name in self.result.names.items() if i in self.present)
        return {name: set(ids) for name, ids in _by_name(named).items()}

    @cached_property
    def renumbered(self) -> set[str]:
        """The names of the source (each piece of them) that stand for other pieces here, so that they say nothing."""
        before: dict[str, set[str]] = {}
        for name in self.ids:
            before.setdefault(piece_base(name), set()).add(name)
        after = {base: {self.result.names.name(i) for i in ids} for base, ids in self._pieces.items()}
        return {name for base, names in before.items() if base in after and names != after[base] for name in names}

    @cached_property
    def _named(self) -> dict[str, list[int]]:
        free = self.present - self.taken()
        return _by_name((i, name) for i, name in self.result.names.items() if i in free)

    def __call__(self, ids: Iterable[int], *, alone: bool = True) -> dict[int, set[int]]:
        """Face id of the source -> its face ids on the result (see kernel.trace.follow)."""
        out: dict[int, set[int]] = {}
        rest = []
        for i in ids:
            name = self.source.names.name(i)
            if name in self.renamed:
                out[i] = set(self.result.names.ids(self.renamed[name] or "")) & self.present
            else:
                rest.append(i)
        if self.steps is not None:
            out.update((i, new & self.present) for i, new in follow(rest, self.steps, alone=alone).items())
        else:
            names = {i: self.source.names.name(i) or "" for i in rest}
            out.update((i, set() if n in self.renumbered else set(self._named.get(n, ()))) for i, n in names.items())
        return out

    def write(self, ids: set[int]) -> str | None:
        """The names of faces of the result, the bare name for all pieces of one; None when one has no name."""
        names = {i: self.result.names.name(i) for i in ids}
        terms: set[str] = set()
        for base in {piece_base(name) for name in names.values() if name is not None}:
            pieces = self._pieces[base]
            terms |= {base} if pieces <= ids else {str(names[i]) for i in pieces & ids}
        if None in names.values():
            return None
        return "+".join(sorted(terms, key=lambda t: (piece_base(t), len(t), t)))


def _face_ids(model: Any) -> set[int]:
    if hasattr(model, "label_groups"):
        return set(model.label_groups())
    if hasattr(model, "faces"):
        return set(range(len(model.faces())))
    return set(np.unique(model.labels).tolist()) if model.kind == "surface" else set()


def _by_name(items: Iterable[tuple[int, str]]) -> dict[str, list[int]]:
    out: dict[str, list[int]] = {}
    for i, name in items:
        out.setdefault(name, []).append(i)
    return out


class Source:
    """An input of a step, read through `was`, and its result, read through `now`. A part of an assembly is read there
    under `qual` (and here under `own`, when the input is an assembly too). `move` takes places from here to there.
    tool: the input has only cut the result, which has some of its faces but nothing that is all of it."""

    def __init__(
        self,
        faces: Faces,
        was: Selector,
        now: Selector,
        *,
        own: str | None = None,
        qual: str | None = None,
        move: np.ndarray | None = None,
        tool: bool = False,
    ) -> None:
        self.faces = faces
        self.tool = tool
        self.model = faces.source
        self.was = was
        self.now = now
        self.own = own
        self.qual = qual
        self.move = motion(faces.steps or ()) if move is None else move
        self._scale = 1.0 if self.move is None else float(np.linalg.norm(self.move[:3, 0]))
        self._parts: dict[str, Source | None] = {}
        self._tables: dict[tuple[bool, str], dict[tuple[Any, ...], list[str]]] = {}
        self._covers: dict[tuple[tuple[str, ...], frozenset[str]], dict[str, set[str]]] = {}
        self._old: dict[str, set[Any]] = {}  # kind -> the entities of the result that were there before

    @property
    def known(self) -> bool:
        """Whether the result is known to be made from this input."""
        return self.faces.steps is not None

    def follow(
        self, target: str, renamed: Mapping[str, str] = MappingProxyType({}), *, anew: bool = False, new: New = ""
    ) -> Found:
        """What selects on the result what `target` selects here (E_REF_SYNTAX: not a selector). renamed: tags of the
        input that have another id there (a part of an assembly keeps its own tags); anew: write the entities down even
        where the text still picks them; new: what becomes of new ones that match."""
        ref = parse_entity_ref(target)
        if ref.model is not None:
            return Found(target)  # another model: not judged here
        qual, at = ref.qual, self
        text = ref.selector.text if self.qual is not None else renamed.get(target, ref.selector.text)
        if self.model.kind == "asm":
            sel = _unbracketed(ref.selector)
            if qual is None and all(t.kind in ("tag", "entity_id") for t in sel.terms):
                # the tags themselves name their parts
                words = [renamed.get(str(t.value), str(t.value)) for t in sel.terms]
                known = all(word in self.now.tags for word in words)
                text = "".join(map("".join, zip(("", *sel.ops), words)))
                return Found((text if sel is ref.selector else f"({text})") if known else None)
            if qual is not None:
                try:
                    part = self._part(qual)
                except CadError:
                    return Found(target)  # a part that cannot be loaded: not judged here
                if part is None:
                    return Found(None)
                at = part
        elif qual is not None and self.model.kind != "flat":
            return Found(None)
        there = qual if at.qual is None else at.qual
        if self.model.kind == "flat" and there not in getattr(self.faces.result, "layers", ()):
            there = None  # drawn on another layer now, or in a sketch, which has none
        try:
            was = at.was(ref.selector, qual=qual if at.own is None else at.own)
        except NotImplementedError:
            return Found(target)
        except CadError as exc:
            if exc.code == "E_REF_SYNTAX":
                raise
            return Found(None) if exc.code in LOST else Found(target)
        found = at._find(was, ref.selector, there, None if anew else text, new)
        return found if found.text is None or there is None else found._replace(text=f"{there}/{found.text}")

    def pick(self, target: str) -> tuple[dict[int, set[int]], Found]:
        """The faces that a tag of the input selects, and what became of them (no text)."""
        try:
            ids = self.was(parse_selector(target)).ids
        except CadError:
            return {}, Found(None)
        became = self.faces(ids)
        gone = frozenset(i for i, new in became.items() if not new)
        why = self._why("face", ids) if len(gone) == len(became) else "gone"
        return became, Found(None, why, "face", gone, len(became))

    def turned(self, direction: Any) -> np.ndarray:
        """A direction of the input as the part stands now."""
        d = np.asarray(direction, dtype=float)
        return d if self.move is None else self.move[:3, :3] @ d / self._scale

    def moved(self, point: Any) -> np.ndarray:
        """A point of the input, or an array of them (n, 3), where the part has it now."""
        p = np.asarray(point, dtype=float)
        return p if self.move is None else p @ self.move[:3, :3].T + self.move[:3, 3]

    def selects(self, text: str) -> bool:
        """Whether `text` picks entities of the input (another word, such as a material, does not)."""
        try:
            ref = parse_entity_ref(text)
            return ref.model is None and bool(self.was(ref.selector, qual=ref.qual).ids)
        except (CadError, NotImplementedError):
            return False

    @cached_property
    def _homes(self) -> tuple[Mapping[str, np.ndarray], Mapping[str, np.ndarray]]:
        """Where the parts of the two assemblies stand: part -> 4x4."""
        before: Any = self.model
        after: Any = self.faces.result
        return before.pose({}), after.pose({})

    def _part(self, name: str) -> Source | None:
        """The part of an input assembly and the same part of the result (None: it is not there)."""
        if name not in self._parts:
            before: Any = self.model
            after: Any = self.faces.result
            self._parts[name] = None
            if after.kind == "asm" and name in after.parts:
                mine, new = before.part_model(name), after.part_model(name)
                same = before.parts[name].hash == after.parts[name].hash
                old, now = (np.asarray(homes[name], dtype=float) for homes in self._homes)
                move = now @ np.linalg.inv(old)
                faces = Faces(mine, new, [] if same else way(new, mine), self.faces.renamed)
                self._parts[name] = Source(faces, self.was, self.now, own=name, qual=name, move=move)
        return self._parts[name]

    def _pick(self, text: str, qual: str | None, kind: str | None = None) -> Selection | None:
        try:
            ref = parse_entity_ref(text)
            got = self.now(ref.selector, qual=qual if ref.qual is None else ref.qual)
        except (CadError, NotImplementedError):
            return None
        return got if kind in (None, got.kind) else None

    def _find(self, was: Selection, ast: SelectorAst, qual: str | None, text: str | None, new: New = "") -> Found:
        """The selection on the result: `text` when that picks it there, else the entities written down."""
        kind = was.kind
        became: Mapping[Any, set[Any]]
        write: Callable[[set[Any]], str | None]
        place = partial(self._places, kind, qual=qual)
        if self.tool and (kind == "body" or _everything(ast)):
            return Found(None, kind="body")
        if _everything(ast):  # no entities in particular: what a later step adds belongs to it as well
            got = self._pick(ast.text, qual)  # the bodies of a part are the part in an assembly
            same = got is not None and (got.kind == kind or {got.kind, kind} == {"body", "part"})
            return Found(ast.text if same else None, kind=kind)
        if kind in ("point", "axis", "plane"):
            return self._find_place(was, ast, qual, text)
        if kind == "face":
            became, write = self.faces(was.ids), self.faces.write
        elif kind == "part":
            parts = getattr(self.faces.result, "parts", {})
            became, write = {n: {n} & set(parts) for n in was.names}, _part_terms
        elif all("." in n for n in was.names) and (kind == "edge" or self._joints(kind, after=True)):
            became, write = self._joined(kind, was.names), lambda names: "+".join(sort_names(names))
        elif kind == "entity":
            became = follow(was.ids, self.faces.steps) if self.faces.steps is not None else self._alike(was.ids, qual)
            ids = partial(self._entities, qual=qual)
            write, place = (place, ids) if picked_by_place(ast) else (ids, place)
        else:
            became = self._bodies(was.ids, qual) if kind == "body" else self._moved(kind, was.ids, qual)
            write = place
        want = set().union(*became.values())
        gone = frozenset(k for k, new in became.items() if not new)
        why = "cannot be told from another one"
        if not want:
            why = self._why(kind, was.ids if kind == "face" else was.names)
        elif write is place and len(want) > _PLACES:
            why = f"no rule picks them any more, and {len(want)} places are too many to store"
        if want:
            more = self._added(ast, text, qual, kind, want) if new and text is not None else set()
            joins = bool(more) and (new == "join" or (new == "group" and len(became) > 1))
            if joins and self._picked(text or "", qual, kind, want) == want | more:  # else others would come or go, too
                return Found(text, why, kind, gone, len(became))
            numbered = self.faces.result.names.name if kind == "face" else lambda i: None
            names = more if kind == "edge" else [numbered(i) or f"{kind} {i}" for i in more]
            for written in self._texts(text, qual, kind, want, write, place):
                if written is not None and self._picked(written, qual, kind, want) == want:
                    return Found(written, why, kind, gone, len(became), tuple(sort_names(names)))
        return Found(None, why, kind, frozenset(became), len(became))

    def _added(self, ast: SelectorAst, text: str, qual: str | None, kind: str, want: set[Any]) -> set[Any]:
        """What the filter `text` picks on the result that no entity of the input became (corners and lines of sketches
        come and go with every step: nobody asks for them)."""
        if kind not in ("face", "edge", "body") or not _is_rule(ast):
            return set()
        more = self._picked(text, qual, kind, want) - want
        if not more:
            return more
        if kind not in self._old:
            became: Mapping[Any, set[Any]]
            if kind == "face":
                became = self.faces(_face_ids(self.model), alone=False)
            elif kind == "edge":
                became = self._joined(kind, _named(self.model, kind))
            else:
                became = self._bodies(self.was.centres(kind, qual=self.own)[0], qual)
            self._old[kind] = set().union(*became.values())
        return more - self._old[kind]

    def _picked(self, text: str, qual: str | None, kind: str, like: set[Any]) -> set[Any]:
        """What `text` picks on the result, as names or ids like those in `like`."""
        got = self._pick(text, qual, kind)
        return set() if got is None else set(got.names if isinstance(next(iter(like)), str) else got.ids)

    def _texts(
        self,
        text: str | None,
        qual: str | None,
        kind: str,
        want: set[Any],
        write: Callable[[set[Any]], str | None],
        place: Callable[[set[Any]], str | None],
    ) -> Iterator[str | None]:
        """What may select `want` on the result, best first."""
        yield text
        names = write(want)
        if text is not None and kind in ("face", "edge"):
            rule = text if (cut := _depth0_find(text, "-")) < 0 else text[:cut]
            more = self._picked(rule, qual, kind, want) - want
            others = write(more) if more else None
            if others is not None:
                less = f"{rule}-({others})" if _depth0_find(others, "+") >= 0 else f"{rule}-{others}"
                if names is None or len(less) < len(names):
                    yield less
        yield names
        if place is not write:
            yield place(want)

    def _why(self, kind: str, picked: Sequence[Any]) -> str:
        """Why none of these entities is left."""
        if kind == "face":
            names = [self.model.names.name(i) for i in picked]
            merged = any(self.faces(picked, alone=False).values())
        else:
            names = [side for name in picked for side in _split_eref(name)[0]]
            merged = any(not on.isdisjoint(picked) for cover in self._covers.values() for on in cover.values())
        if not self.known and not self.faces.renumbered.isdisjoint(names):
            return "cannot be told from another one"
        return f"merged with another {kind}" if merged else "gone"

    # --- edges and vertices ---

    def _joints(self, kind: str, *, after: bool) -> dict[tuple[Any, ...], list[str]]:
        """(sorted face names, free) -> the names of the edges or vertices there, of the result or of this model."""
        if (after, kind) not in self._tables:
            table = self._tables[after, kind] = {}
            for name in _named(self.faces.result if after else self.model, kind):
                sides, free, _ = _split_eref(name)
                table.setdefault((*sorted(sides), free), []).append(name)
        return self._tables[after, kind]

    def _joined(self, kind: str, names: Sequence[str]) -> dict[str, set[str]]:
        """Name of an edge or vertex -> the names of those between the faces that its faces became."""
        here, there = self._joints(kind, after=False), self._joints(kind, after=True)
        table = self.faces.result.names
        sides = {side for name in names for side in _split_eref(name)[0]}
        moved = self.faces([i for side in sides for i in self.faces.ids.get(side, ())], alone=False)
        # a side without faces is the stored name of a free edge, which stays
        ends = {
            side: {str(table.name(j)) for i in self.faces.ids[side] for j in moved[i]}
            if side in self.faces.ids
            else {side}
            for side in sides
        }
        out: dict[str, set[str]] = {}
        picked = set(names)
        for name in names:
            mine, free, _ = _split_eref(name)
            became = [ends[side] for side in mine]
            if math.prod(map(len, became)) <= max(1000, len(there)):
                keys = {(*sorted(some), free) for some in itertools.product(*became)}
            else:
                keys = {key for key in there if key[-1] == free and _shares(key[:-1], became)}
            # the seam of a face stays a seam: it is not the border between two pieces of the face
            found = {n for key in keys if len(set(key)) == len(set(mine)) + 1 for n in there.get(key, ())}
            twins = here.get((*sorted(mine), free), [name])
            if len(found) > 1 or (found and len(twins) > 1):
                on = self._twins(kind, tuple(twins), frozenset(found))
                # an edge that is made of a twin as well cannot be told from that one
                found = {n for n in found if name in on[n] and on[n] <= picked}
            out[name] = found
        return out

    def _twins(self, kind: str, twins: tuple[str, ...], found: frozenset[str]) -> dict[str, set[str]]:
        """Which of `twins`, the edges or vertices of the input between the same faces, each of `found` lies on. It can
        be several: where the seam of a cylinder cuts the rim of a hole in two, a mesh has the rim in one piece. It is
        none for one that lies far off compared with the others: there the faces only touch each other now."""
        if (twins, found) not in self._covers:
            lines, new = _lines(self.model, kind), _lines(self.faces.result, kind)
            moved = motion(self.faces.steps or ())
            old = {
                t: lines[t] if moved is None else lines[t] @ moved[:3, :3].T + moved[:3, 3] for t in twins if t in lines
            }
            on = _lie_on({n: new[n] for n in found if n in new}, old, self._tolerance)
            far = 1e3 * self._tolerance
            if self.known:  # else the part can have moved, and an edge can lie where its twin was
                far = max(far, 4 * min((off for _, off in on.values()), default=0.0))
            self._covers[twins, found] = {n: on[n][0] if n in on and on[n][1] <= far else set() for n in found}
        return self._covers[twins, found]

    # --- by place: bodies, triangle corners, sketch entities, points, axes and planes ---

    @cached_property
    def _tolerance(self) -> float:
        lo, hi = self.model.bbox()
        return 1e-6 * max(1.0, math.dist(lo, hi)) * self._scale

    def _moved(self, kind: str, ids: Sequence[int], qual: str | None) -> dict[int, set[int]]:
        (old, here), (new, there) = self.was.centres(kind, qual=self.own), self.now.centres(kind, qual=qual)
        rows = {i: k for k, i in enumerate(old)} if len(ids) > 1 else {i: old.index(i) for i in ids}
        want = self.moved(here[[rows[i] for i in ids]])
        if len(ids) < 20 or not len(there):
            hits = [np.flatnonzero(np.linalg.norm(there - p, axis=1) <= self._tolerance) for p in want]
        else:
            from scipy.spatial import cKDTree

            hits = cKDTree(there).query_ball_point(want, self._tolerance)
        return {i: {new[k] for k in hit} for i, hit in zip(ids, hits)}

    def _alike(self, ids: Sequence[int], qual: str | None) -> dict[int, set[int]]:
        here, there = self.was.shapes(qual=self.own), self.now.shapes(qual=qual)
        return {i: {j for j, shape in there.items() if shape == here[i]} for i in ids}

    def _bodies(self, ids: Sequence[int], qual: str | None) -> dict[int, set[int]]:
        here, there = (dict(zip(*s.centres("body", qual=q))) for s, q in ((self.was, self.own), (self.now, qual)))
        if not self.known and len(here) == len(there) == 1 and not self.faces.taken():
            return {i: set(there) for i in ids}  # made from this input alone, and there is no other body
        out = self._moved("body", list(here), qual)
        changed = [i for i, new in out.items() if not new]
        if set(ids).isdisjoint(changed):
            return {i: out[i] for i in ids}
        faces = _body_faces(self.model)
        became = {i: set().union(*self.faces(faces[i], alone=False).values()) for i in changed}
        unchanged = set().union(*out.values())
        for j, present in enumerate(_body_faces(self.faces.result)):
            owners = [i for i in changed if became[i] & present] if j not in unchanged else []
            if owners:  # a face can lie on several bodies, as the top of a plate that was sawn in two
                out[min(owners, key=lambda i: math.dist(there[j], self.moved(here[i])))].add(j)
        return {i: out[i] for i in ids}

    def _places(self, kind: str, ids: set[Any], *, qual: str | None) -> str | None:
        there, at = self.now.centres(kind, qual=qual)
        if len(ids) > _PLACES or not ids.issubset(there):
            return None
        places = [f"near=({', '.join(map(repr, at[there.index(i)].tolist()))})" for i in sorted(ids)]
        text = "+".join(f"{kind}({place})" for place in places)
        if self._picked(text, qual, kind, ids) == ids:
            return text
        return "+".join(f"{kind}({place},tol=1e-6)" for place in places)  # another one is within the usual tolerance

    def _entities(self, ids: set[int], *, qual: str | None) -> str | None:
        """The ids of sketch entities ("e1+e3"), in a drawing with their layer in front ("CUT/e1+e3")."""
        found = [name.rpartition("/") for name, i in entity_ids(self.faces.result).items() if i in ids]
        layers = {layer for layer, _, _ in found}
        if len(layers) != 1:
            return None
        text = "+".join(sorted((eid for _, _, eid in found), key=lambda e: (len(e), e)))
        return text if qual is not None or layers == {""} else f"{layers.pop()}/{text}"

    def _find_place(self, was: Selection, ast: SelectorAst, qual: str | None, text: str | None) -> Found:
        if text is not None and self._same_place(text, qual, was):
            return Found(text, kind=was.kind, over=self._over(text, qual, was))
        term = _unbracketed(ast).terms[0]
        written, why = None, "gone"
        if was.kind == "point":
            written = "point({!r},{!r},{!r})".format(*map(float, self.moved(was.geometry["at_mm"])))
        elif term.kind in ("axis", "plane") and term.sub is not None:
            inner = self._find(self.was(term.sub, qual=self.own), term.sub, qual, None)
            written, why = f"{term.kind}({inner.text})" if inner.text is not None else None, inner.why
        elif was.kind == "plane":
            normal, why = self.turned(was.geometry["normal"]), "lies along no axis any more"
            k = max(range(3), key=lambda i: abs(normal[i]))
            if abs(normal[k]) > 1 - 1e-12:
                written = f"plane:{'xyz'[k]}={float(self.moved(was.geometry['origin_mm'])[k])!r}"
        if written is not None and self._same_place(written, qual, was):
            return Found(written, kind=was.kind, over=self._over(written, qual, was))
        return Found(None, why, was.kind)

    def _over(self, text: str, qual: str | None, was: Selection) -> bool:
        """Whether `text` gives the plane `was` turned over: one at a coordinate always looks to the same side."""
        got = self._pick(text, qual, was.kind) if was.kind == "plane" else None
        return got is not None and float(np.dot(got.geometry["normal"], self.turned(was.geometry["normal"]))) < 0

    def _same_place(self, text: str, qual: str | None, was: Selection) -> bool:
        """Whether `text` gives on the result the point, axis or plane `was`, moved with the part."""
        got = self._pick(text, qual, was.kind)
        if got is None:
            return False
        if was.kind == "point":
            return math.dist(got.geometry["at_mm"], self.moved(was.geometry["at_mm"])) <= self._tolerance
        at, along = ("point_mm", "dir") if was.kind == "axis" else ("origin_mm", "normal")
        d, n = np.asarray(got.geometry[along]), self.turned(was.geometry[along])
        off = np.asarray(got.geometry[at]) - self.moved(was.geometry[at])
        apart = float(np.linalg.norm(np.cross(off, n))) if was.kind == "axis" else abs(float(off @ n))
        return bool(np.linalg.norm(np.cross(d, n)) <= 1e-9) and apart <= self._tolerance


def _part_terms(names: set[str]) -> str:
    return "+".join(f"parts(name={n})" for n in sorted(names))


def _shares(sides: Sequence[str], ends: Sequence[set[str]]) -> bool:
    """Whether each of `sides` can be given to one of `ends` that holds it."""
    return len(sides) == len(ends) and any(
        all(side in end for side, end in zip(order, ends)) for order in itertools.permutations(sides)
    )


def _named(model: Any, kind: str) -> list[str]:
    """The names of a model's edges or vertices."""
    if kind == "edge":
        names = model.edge_name_list() if hasattr(model, "edge_name_list") else getattr(model, "edge_names", dict)()
    else:
        names = model.vertex_names() if hasattr(model, "vertex_names") else ()
    return [n for n in names if n]


def _body_faces(model: Any) -> list[set[int]]:
    """The face ids of every body, in the order the body selector numbers them (none in a drawing or a tool path)."""
    if hasattr(model, "solid_faces"):
        return [set(faces) for faces in model.solid_faces()]
    bodies = model.body_manifolds() if hasattr(model, "body_manifolds") else ()
    return [set(np.unique(np.asarray(body.to_mesh64().face_id)).tolist()) - {0} for body in bodies]


def _lines(model: Any, kind: str) -> Mapping[str, np.ndarray]:
    """Name -> points of the edges (along them) or vertices."""
    if kind == "edge":
        return model.edge_names()  # type: ignore[no-any-return]
    return {n: np.array([model.vertex_point(i)]) for i, n in enumerate(model.vertex_names()) if n}


def _along(line: np.ndarray, at: Sequence[float]) -> np.ndarray:
    """Points of a polyline at these fractions of its length."""
    line = np.asarray(line, dtype=float)
    length = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1))])
    return np.column_stack([np.interp(np.asarray(at) * length[-1], length, line[:, k]) for k in range(3)])


def _length(line: np.ndarray) -> float:
    return float(np.linalg.norm(np.diff(line, axis=0), axis=1).sum())


def _lie_on(
    lines: Mapping[str, np.ndarray], others: Mapping[str, np.ndarray], tol: float
) -> dict[str, tuple[set[str], float]]:
    """For each of `lines` the ones of `others` that it is made of, and how far it is off them. The two can come from
    different kernels, or have moved a little with their faces, so that distances are compared with each other and not
    with a tolerance: a point of a line is on the one that is less than a quarter as far away as the next one."""
    if not others:
        return {}
    names, them = list(others), [np.asarray(line, dtype=float) for line in others.values()]
    parts, sizes = [segments(line) for line in them], np.array([_length(line) for line in them])
    lo, hi = np.array([line.min(axis=0) for line in them]), np.array([line.max(axis=0) for line in them])
    out: dict[str, tuple[set[str], float]] = {}
    for name, line in ((n, np.asarray(line, dtype=float)) for n, line in lines.items()):
        # two faces can meet in hundreds of edges: those whose boxes are far away need no closer look
        apart = np.linalg.norm(np.maximum(0.0, np.maximum(lo - line.max(axis=0), line.min(axis=0) - hi)), axis=1)
        order, count = np.argsort(apart, kind="stable"), 4
        while True:
            some, beyond = order[:count], apart[order[count]] if count < len(order) else math.inf
            points = _along(line, np.linspace(0, 1, 17))
            if len(short := some[sizes[some] < _length(line) / 8]):  # perhaps none of the points falls on it
                at, off = nearest_on_segments(*segments(line), np.vstack([_along(them[k], [0.5]) for k in short]))
                points = np.vstack([points, at[np.arange(len(short)), np.argmin(off, axis=1)]])
            starts, steps = zip(*(parts[k] for k in some))
            _, off = nearest_on_segments(np.concatenate(starts), np.concatenate(steps), points)
            off = np.minimum.reduceat(off, np.cumsum([0, *map(len, starts[:-1])]), axis=1).T  # (some, points)
            near = off.min(axis=0)
            next_ = np.minimum(np.partition(off, 1, axis=0)[1] if len(some) > 1 else math.inf, beyond)
            mine = np.isin(np.arange(len(some)), np.argmin(off, axis=0)[(near < 0.25 * next_) & (next_ > tol)])
            gap = float(off[mine].min(axis=0).max()) if mine.any() else math.inf
            if count >= len(order) or (gap if mine.any() else near.max()) < 0.25 * beyond:
                break
            count *= 4
        if gap < 0.25 * min(beyond, off[~mine].max(axis=1).min() if not mine.all() else math.inf):
            out[name] = {names[k] for k in some[mine]}, gap
        else:
            out[name] = set(), math.inf
    return out


def _unbracketed(sel: SelectorAst) -> SelectorAst:
    """The selector without brackets round the whole of it."""
    while len(sel.terms) == 1 and sel.terms[0].kind == "group" and sel.terms[0].sub is not None:
        sel = sel.terms[0].sub
    return sel


def _everything(sel: SelectorAst) -> bool:
    """True for `all` and for a kind without a filter: faces(all), edges(), also in brackets."""
    (term, *more) = _unbracketed(sel).terms
    return not more and (term.kind == "all" or (term.kind == "kind" and all(f.name == "all" for f in term.filters)))


def _is_rule(sel: SelectorAst) -> bool:
    """True when what a selector picks is said by filters for looks, size and place: faces(type=cyl)-lid.wall. One with
    a feature, a tag or a number of its own means something in particular."""
    named = {"near", "nth", "of", "tag", "name", "layer"}
    return all(
        _is_rule(t.sub)
        if t.kind == "group" and t.sub is not None
        else t.kind == "kind" and named.isdisjoint(f.name for f in t.filters)
        for op, t in zip(("+", *sel.ops), sel.terms)
        if op == "+"
    )


_FRAMED = {"normal", "axis", "parallel", "perp", "x", "y", "z", "in", "near", "max", "min", "nth"}


def _has_places(sel: SelectorAst) -> bool:
    """True when it depends on where the model stands what a selector picks: on a direction, a place or an order."""
    return any(
        t.kind == "point"
        or (t.kind == "plane" and t.sub is None)
        or not _FRAMED.isdisjoint(f.name for f in t.filters)
        or (t.sub is not None and _has_places(t.sub))
        for t in sel.terms
    )


def between_frames(
    asm: Any, part: str, was: Mapping[str, float | str] | None, now: Mapping[str, float | str] | None
) -> Callable[[str], str]:
    """Rewrites selectors on a part of an assembly that were written at the pose `was`, {} at home, so that they pick the
    same at the pose `now`, with the part in front ("lid/faces(normal=+z)"). None: for the part itself, whose places
    and directions are in a frame of its own (E_REF_NOT_FOUND: nothing says it there)."""
    source: Source | None = None

    def reader(pose: Mapping[str, float | str] | None) -> tuple[Selector, str | None, np.ndarray]:
        if pose is None:
            return Selector(asm.part_model(part)), None, np.eye(4)
        return Selector(asm, pose=pose), part, np.asarray(asm.pose(pose)[part], dtype=float)

    def rewrite(selector: str) -> str:
        nonlocal source
        try:
            placed = _has_places(parse_selector(selector))
        except CadError:
            placed = False  # no selector: the op that reads it says so
        if not placed:
            return selector if now is None else f"{part}/{selector}"
        if source is None:
            (there, own, before), (here, qual, after) = reader(was), reader(now)
            model = asm.part_model(part)
            move = after @ np.linalg.inv(before)
            source = Source(Faces(model, model, []), there, here, own=own, qual=qual, move=move)
        found = source.follow(selector)
        if found.text is None:
            raise CadError(
                "E_REF_NOT_FOUND",
                f"{part}/{selector} selects nothing here" if found.why == "gone" else f"{part}/{selector} {found.why}",
                "name the faces, or tag them on the part",
            )
        return found.text

    return rewrite


def picked_by_place(sel: SelectorAst) -> bool:
    """True for a selector with near= or a raw index: it picks entities of one version, not a rule for later ones."""
    return any(
        t.kind == "raw" or any(f.name == "near" for f in t.filters) or (t.sub is not None and picked_by_place(t.sub))
        for t in sel.terms
    )


def stored_target(model: Model, target: str) -> str:
    """What a new tag or intent on `model` stores for `target`: the names of entities picked by place (their exact
    place when they have no names), else the text as it is. On a sketch or drawing a place stays a place, because ids
    such as e1 are no names: the next edit numbers the lines anew."""
    ref = parse_entity_ref(target)
    if ref.model is not None or model.kind in ("sketch", "flat") or not picked_by_place(ref.selector):
        return target
    here = Source(Faces(model, model, []), Selector(model), Selector(model), move=np.eye(4))
    return here.follow(target, anew=True).text or target
