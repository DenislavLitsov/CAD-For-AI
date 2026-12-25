"""Carrying tags and intents through ops (section 2.6, D24): the runtime calls `carry` for every produced model
(execute step 8); generators add their own intents after it.

A tag or an intent target means the entities it selects on the input, and it stays on them:

1. Follow (kernel.follow): the entities are found again on the output. The stored text stays when it still selects
   exactly these, else it becomes their names: "box.top" for faces(normal=+z) after the part was turned over,
   "pin.wall~2" for pin.wall after a pin of the same name was added. Fingerprint tags ("fp:" + JSON, see
   `fingerprint_tag`) get new fingerprints.
   A filter among the targets of an intent, faces(type=cyl), also matches faces that a later step adds. Where the intent
   looks at every face of a region they belong to it, else it stays on its faces and W_INTENT_PARTIAL names the new
   ones (kernel.intents.of_new_faces).
2. Lose: a tag without entities is dropped, one that keeps some of them stays; both warn W_TAG_LOST. Intent targets
   likewise (W_INTENT_LOST): an intent left without targets is removed, and so is one that needs all its targets (its
   kind takes a fixed number, or it is the distance between two) and lost one of them, since it can no longer be
   checked. A target that is not a selector at all is lost too (named "(not a selector)" in the warning).
3. Turn: directions among the params of an intent (a force, a pull or print direction, a plane) turn with the part. An
   assert holds the params of another op (kernel.intents.map_call): its selectors are followed as targets are, its
   directions, forces and points turn and move.
4. Unite: the output's own tags and intents come first, then each input's in order. An identical record is kept once,
   also when it is already held under a renamed copy of its id; a different record under a taken id is renamed
   `<id>_2`, `<id>_3`, ..., also when the record of an earlier input is lost: its id must not come to mean another
   face. An assembly gets the records of its parts with part-qualified targets ("lid/hinge1.pin"). A finished model that
   an op read from the workspace has the records already, as the calls that made it carried them: its way back to the
   input is not known, and they are not put on it once more. When the op went on with a kernel step, they are lost.
5. Lineage: the output's provenance.lineage becomes the sorted union of the inputs' lineages, the inputs' producing
   ops and `op` (op names without @version).
"""

from __future__ import annotations

import dataclasses
import itertools
import json
import math
from collections.abc import Collection, Iterator, Mapping, Sequence
from typing import TYPE_CHECKING, Any, NamedTuple

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel import guards
from cad_for_ai.kernel.model import Intent, Provenance, intent_kind
from cad_for_ai.kernel.names import Fingerprint, rematch
from cad_for_ai.kernel.trace import Found, motion, of_finished, way

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.core.refs import SelectorAst
    from cad_for_ai.kernel.follow import New, Source
    from cad_for_ai.kernel.model import Model
    from cad_for_ai.kernel.select import Selector

# kernel.follow and kernel.select are imported where they are needed: most models have no tags and no intents.

__all__ = ["FP_PREFIX", "Loss", "carry", "fingerprint_tag", "read_fingerprint_tag", "report_losses", "resolves"]

FP_PREFIX = "fp:"
_BODIES = ("brep", "mesh", "surface", "asm")  # kinds with faces; the others are drawings and paths
_NO_SELECTOR = "(not a selector)"
_NO_AXIS = "lies along no axis any more"
_QUOTED = 8  # a warning names so many records, and how many more there are
_DRAWN = "the model keeps them, this result is a drawing or a path of it"
_MADE = "the sketch keeps them, this result is a body made from it"
_BESIDE = "the result has none of its faces, it keeps them"
_WHOLE = "they are about all of a tool, which is no part of the result"


def _op_name(op: str) -> str:
    return op.split("@", 1)[0]


def _unique_id(base: str, taken: Collection[str]) -> str:
    k = 2
    while f"{base}_{k}" in taken:
        k += 1
    return f"{base}_{k}"


def _same_or_renamed(key: str, base: str) -> bool:
    """key is base or a copy of it renamed by _unique_id (base_2, base_3, ...)."""
    return key == base or (key.startswith(base + "_") and key[len(base) + 1 :].isdigit())


def resolves(model: Model, target: str) -> bool:
    """True when `target` selects something on `model` (kernel.select). Targets are selectors relative to the model,
    part-qualified on assemblies ("lid/hinge1.pin", section 2.6) and layer-qualified on flats ("CUT/e3").

    A qualifier naming a part or layer the model does not have, or any qualifier on a model without parts and
    layers, means lost (False). A target that is not a selector at all raises E_REF_SYNTAX (a hard error, never
    "resolved"; carry drops such a target as lost). Kept (True) because they cannot be judged here: a ref to
    another model ("other::all"), a part whose model is neither attached nor in the workspace, and kernel errors
    other than not-found and stale."""
    from cad_for_ai.core.refs import parse_entity_ref
    from cad_for_ai.kernel.follow import LOST
    from cad_for_ai.kernel.select import select

    ref = parse_entity_ref(target)
    if ref.model is not None:
        return True
    qual = ref.qual
    if qual is not None:
        if model.kind == "asm":
            if qual not in getattr(model, "parts", {}):
                return False
            try:
                model.part_model(qual)  # type: ignore[attr-defined]
            except CadError:
                return True
        elif model.kind == "flat":
            if qual not in getattr(model, "layers", {}):
                return False
        else:
            return False
    try:
        sel = select(model, ref.selector, qual=qual, one=False)
    except NotImplementedError:
        return True
    except CadError as exc:
        if exc.code == "E_REF_SYNTAX":
            raise
        return exc.code not in LOST
    return bool(sel.ids) or bool(sel.geometry)


def _why_lost(model: Model, target: str) -> str | None:
    """None when a target of the output's own resolves on it, else why it is lost."""
    try:
        return None if resolves(model, target) else "gone"
    except CadError as exc:
        if exc.code == "E_REF_SYNTAX":
            return _NO_SELECTOR
        raise


# --- fingerprint tags ------------------------------------------------------------------------------------------------


def fingerprint_tag(model: Model, ids: Sequence[int]) -> str:
    """The stored value of a fingerprint tag for faces `ids` of `model` (tags created from a point or an index):
    "fp:" + JSON {"faces": [{"name": <face name or null>, "fp": Fingerprint.to_dict()}, ...]}."""
    face_props = getattr(model, "face_props", None)
    if face_props is None:
        raise CadError("E_KERNEL_MISMATCH", f"{model.kind} models have no faces to fingerprint", "tag faces")
    faces = []
    for i in ids:
        props = face_props(int(i))
        faces.append({"name": props.name, "fp": props.fingerprint().to_dict()})
    return FP_PREFIX + json.dumps({"faces": faces}, sort_keys=True, separators=(",", ":"))


def read_fingerprint_tag(value: str) -> list[tuple[str | None, Fingerprint]]:
    """(face name or None, fingerprint) of each face stored in a fingerprint tag."""
    if not value.startswith(FP_PREFIX):
        raise ValueError("not a fingerprint tag")
    data = json.loads(value[len(FP_PREFIX) :])
    return [(f.get("name"), Fingerprint.from_dict(f["fp"])) for f in data.get("faces", ())]


def _face_fingerprints(model: Model) -> list[tuple[int, Fingerprint, str | None]]:
    face_props = getattr(model, "face_props", None)
    if face_props is None:
        return []
    if hasattr(model, "label_groups"):
        ids = sorted(model.label_groups())  # type: ignore[attr-defined]
    elif hasattr(model, "faces"):
        ids = list(range(len(model.faces())))  # type: ignore[attr-defined]
    else:
        return []
    out = []
    for i in ids:
        try:
            props = face_props(i)
        except (CadError, NotImplementedError, ValueError):
            continue
        out.append((int(i), props.fingerprint(), props.name))
    return out


def _rematched_tag(value: str, output: Model, renamed: Mapping[str, str | None], cache: dict[str, Any]) -> str | None:
    """The updated fingerprint tag of a model whose past is not known (names, else fingerprints), or None when one of
    its faces is lost."""
    faces = read_fingerprint_tag(value)
    if "faces" not in cache:
        cache["faces"] = _face_fingerprints(output)
        lo, hi = output.bbox()
        cache["size"] = max(math.dist(lo, hi), 1e-9)
    known = cache["faces"]
    by_id = {i: (fp, name) for i, fp, name in known}
    out = []
    pending: list[tuple[str, Fingerprint]] = []
    for k, (name, fp) in enumerate(faces):
        new_name = renamed.get(name, name) if name else None
        ids = output.names.ids(new_name) if new_name else []
        if ids and ids[0] in by_id:
            nfp, nname = by_id[ids[0]]
            out.append({"name": nname, "fp": nfp.to_dict()})
        elif ids:
            out.append({"name": new_name, "fp": fp.to_dict()})
        else:
            pending.append((f"#{k}", fp))
    if pending:
        matched = rematch(pending, [(i, fp) for i, fp, _ in known], size_mm=cache["size"])
        for key, _fp in pending:
            hit = matched.get(key)
            if not hit:
                return None
            nfp, nname = by_id[hit[0][0]]
            out.append({"name": nname, "fp": nfp.to_dict()})
    return FP_PREFIX + json.dumps({"faces": out}, sort_keys=True, separators=(",", ":"))


# --- what is lost ----------------------------------------------------------------------------------------------------


class Loss(NamedTuple):
    """A tag or an intent target that selects less on an output than on its input, or nothing."""

    what: str  # "tag" or "intent"; "new": nothing is lost, but found.more match an intent's filter and are not in it
    id: str  # as on the input
    source: int  # which input it came with (-1: the output's own)
    target: str  # or "param=value" (found.kind "param")
    found: Found
    removed: bool  # the output has no such tag or intent at all
    aside: str = ""  # why nothing is lost: the output is no later version of the input, which keeps the record
    whose: str = ""  # the op's param with the input, when it is not the first one


def _cuts(ctx: Ctx | None) -> bool:
    """Whether the op only cuts its first model with the others: a tool is no part of the result, while the second part
    of a union is as much a part of it as the first."""
    params = getattr(ctx, "params", None) or {}
    return params.get("op") == "cut" or params.get("cutter") is not None


def report_losses(outputs: Mapping[str, tuple[Model, Sequence[Loss]]], *, op: str, ctx: Ctx | None = None) -> None:
    """W_TAG_LOST and W_INTENT_LOST (trust-critical, naming the ids and the op) for the outputs of one op (role ->
    the carried model, its losses). What only some of them lack, as the halves of a split part, is not lost, nor what
    a drawing of a part lacks, nor what a cutting tool had when the part has a record of the same name: warnings marked
    as resolved say where it is."""
    short, cutting = _op_name(op), _cuts(ctx)
    for what, code in (("tag", "W_TAG_LOST"), ("intent", "W_INTENT_LOST")):
        records: dict[tuple[int, str], dict[str, list[Loss]]] = {}
        held: dict[str, Collection[str]] = {}
        for role, (model, losses) in outputs.items():
            held[role] = list(model.tags) if what == "tag" else [i.id for i in model.intents]
            for loss in losses:
                if loss.what == what:
                    records.setdefault((loss.source, loss.id), {}).setdefault(role, []).append(loss)
        lost: list[Loss] = []
        noted: dict[str, list[Loss]] = {}  # why nothing is lost -> the records
        kept: dict[str, list[str]] = {}  # the outputs that have a record -> the ids of such records
        for (source, name), by_role in records.items():
            if all(loss.aside for losses in by_role.values() for loss in losses):
                first = next(iter(by_role.values()))
                noted.setdefault(first[0].aside, []).extend(first)
                continue
            holders = [
                role
                for role, ids in held.items()
                if any(_same_or_renamed(i, name) for i in ids)
                and not any(loss.removed for loss in by_role.get(role, ()))
            ]
            nowhere = _nowhere(by_role, len(outputs)) if holders else _apart(by_role, len(outputs))
            if cutting and not holders and source > 0 and any(name in ids for ids in held.values()):  # the part's own
                noted.setdefault(f"the result has {'a tag' if what == 'tag' else 'an intent'} of that name", []).extend(
                    nowhere
                )
            else:
                lost += nowhere
            if not nowhere and len(holders) < len(outputs) and name not in kept.setdefault(", ".join(holders), []):
                kept[", ".join(holders)].append(name)
        said = getattr(ctx, "resolved", {}).get(code)  # the op's own note says more
        for note, losses in (("", lost), *noted.items()):
            if losses:
                text = _tags_lost(losses) if what == "tag" else _intents_lost(losses)
                data: dict[str, Any] = {f"{what}s": list(dict.fromkeys(loss.id for loss in losses)), "op": short}
                guards.warn(code, f"{short}: {text}", ctx=ctx, **data, **({"resolved": said or note} if note else {}))
        if kept:
            text = "; ".join(f"{what}{'s'[: len(ids) > 1]} {', '.join(ids)} only on {at}" for at, ids in kept.items())
            data = {f"{what}s": list(dict.fromkeys(i for ids in kept.values() for i in ids)), "op": short}
            elsewhere = said or "the other models do not have these faces"
            guards.warn(code, f"{short}: {text}", ctx=ctx, **data, resolved=elsewhere)
    fresh = [loss for _, losses in outputs.values() for loss in losses if loss.what == "new"]
    if fresh:
        data = {"intents": list(dict.fromkeys(loss.id for loss in fresh)), "op": short}
        guards.warn("W_INTENT_PARTIAL", f"{short}: {_not_covered(fresh)}", ctx=ctx, **data)


def _not_covered(losses: Sequence[Loss]) -> str:
    """The new faces that match the filters of intents without belonging to them (on any output)."""
    from cad_for_ai.core.refs import brief_selector

    names: dict[tuple[str, str], dict[str, None]] = {}
    for loss in losses:
        names.setdefault((_name(loss), loss.target), {}).update(dict.fromkeys(loss.found.more))
    parts = []
    for (intent, target), new in names.items():
        kind = next(loss.found.kind for loss in losses if _name(loss) == intent)
        shown = ", ".join(list(new)[:_QUOTED]) + (f" and {len(new) - _QUOTED} more" if len(new) > _QUOTED else "")
        what = f"a new {kind} that matches" if len(new) == 1 else f"new {_plural(kind)} that match"
        parts.append(f"intent {intent} does not cover {shown}, {what} {brief_selector(target)}")
    return "; ".join(parts[:_QUOTED] + [f"and {len(parts) - _QUOTED} more"] * (len(parts) > _QUOTED))


def _nowhere(by_role: Mapping[str, Sequence[Loss]], outputs: int) -> list[Loss]:
    """The targets of one record that lack the same entities on every output, each with these."""
    by_target: dict[str, list[Loss]] = {}
    for losses in by_role.values():
        for loss in losses:
            by_target.setdefault(loss.target, []).append(loss)
    out = []
    for losses in by_target.values():
        if len(losses) == outputs:
            missing = frozenset.intersection(*(loss.found.missing for loss in losses))
            if missing or not losses[0].found.of:
                first = next((loss for loss in losses if loss.found.why != "gone"), losses[0])  # it says more
                out.append(first._replace(found=first.found._replace(missing=missing)))
    return out


def _apart(by_role: Mapping[str, Sequence[Loss]], outputs: int) -> list[Loss]:
    """What a record that no output has is missing: the entities that are gone, or its targets when each of them is
    still there, but not all on one output (a distance between two halves)."""
    gone = _nowhere(by_role, outputs) if outputs > 1 else list(next(iter(by_role.values())))
    if gone:
        return gone
    found = {loss.target: loss for losses in by_role.values() for loss in losses}
    return [loss._replace(found=loss.found._replace(why="on different models")) for _, loss in sorted(found.items())]


def _plural(kind: str) -> str:
    return {"vertex": "vertices", "body": "bodies", "entity": "entities"}.get(kind, kind + "s")


def _some_of(found: Found) -> str:
    return f"{len(found.missing)} of its {found.of} {_plural(found.kind)}"


def _reasons(names: Sequence[str], losses: Sequence[Loss], gone: str, other: str = "") -> str:
    """The names with what happened to them, once when it is the same for all of them ("a, b gone")."""
    whys = [gone if loss.found.why == "gone" else other + loss.found.why for loss in losses]
    if not whys:
        return ""
    more = f" and {len(names) - _QUOTED} more" if len(names) > _QUOTED else ""
    if len(set(whys)) == 1:
        return f"{', '.join(names[:_QUOTED])}{more} {whys[0]}"
    return ", ".join(f"{name} {why}" for name, why in zip(names[:_QUOTED], whys)) + more


def _name(loss: Loss) -> str:
    return f"{loss.id} of {loss.whose}" if loss.whose else loss.id


def _tags_lost(losses: Sequence[Loss]) -> str:
    whole = [loss for loss in losses if loss.removed]
    parts = [f"tag {_name(loss)} lost {_some_of(loss.found)}" for loss in losses if not loss.removed]
    if len(parts) > _QUOTED:
        parts[_QUOTED:] = [f"and {len(parts) - _QUOTED} more"]
    if whole:
        many = len(whole) > 1
        reasons = _reasons(list(map(_name, whole)), whole, f"no longer resolve{'' if many else 's'}", "lost: ")
        parts.insert(0, f"tag{'s'[:many]} {reasons}")
    return "; ".join(parts)


def _intents_lost(losses: Sequence[Loss]) -> str:
    from cad_for_ai.core.refs import brief_selector

    parts = []
    for (_, name), group in itertools.groupby(losses, key=lambda loss: (loss.source, _name(loss))):
        mine = list(group)
        gone = [loss for loss in mine if loss.found.text is None]
        targets = _reasons([brief_selector(loss.target) for loss in gone], gone, "gone")
        if gone and gone[0].found.kind != "param":
            targets = f"target{'s'[: len(gone) > 1]} {targets}"
        if mine[0].removed:
            parts.append(f"intent {name} removed ({targets})")
        elif gone:
            parts.append(f"intent {name} lost {targets.removesuffix(' gone')}")
        if not mine[0].removed:
            some = [loss for loss in mine if loss.found.text is not None]
            parts += [
                f"intent {name} lost {_some_of(loss.found)} (target {brief_selector(loss.target)})" for loss in some
            ]
    more = [f"and {len(parts) - _QUOTED} more"] if len(parts) > _QUOTED else []
    return "; ".join(parts[:_QUOTED] + more)


# --- where the records come from -------------------------------------------------------------------------------------


class _Brought(NamedTuple):
    """The tags and intents of one input, or of one part of an assembly."""

    source: Source
    tags: Mapping[str, str]
    intents: Sequence[Intent]
    index: int  # the number of the input
    foreign: bool = False  # the output is known to be made from other inputs
    beside: bool = False  # and the first input is one of them: the op only looked at this one
    settled: bool = False  # the output is a finished model, or made of such: it has what is left of these


def _brought(
    inputs: Sequence[Model], output: Model, now: Selector, renamed: Mapping[str, str | None], cuts: bool
) -> Iterator[_Brought]:
    from cad_for_ai.kernel.follow import Faces, Source
    from cad_for_ai.kernel.select import Selector

    models = list({id(m): m for m in inputs}.values())
    if not any(m.tags or m.intents for m in models):
        return
    if output.kind == "asm" and all(m.kind != "asm" for m in models):
        yield from _brought_by_parts(models, output, now, renamed)
        return
    ways = [way(output, m, models) for m in models]

    def taken() -> set[int]:
        """The output's faces that are known to come from an input."""
        faces = [Faces(m, output, steps, renamed) for m, steps in zip(models, ways) if steps is not None]
        return {
            i for f in faces for new in f([i for i, _ in f.source.names.items()], alone=False).values() for i in new
        }

    for k, (model, steps) in enumerate(zip(models, ways)):
        if not (model.tags or model.intents):
            continue
        if steps is None:
            if output.kind == model.kind == "asm":
                steps = []  # its parts are known by name and hash
            elif any(
                way(m, model) is not None or m.version_hash() == model.version_hash()
                for m, other in zip(models, ways)
                if other is not None
            ):
                continue  # an input that was made from it in this call, or a second copy of it, brings its records
        source = Source(Faces(model, output, steps, renamed, taken), Selector(model), now, tool=cuts and k > 0)
        tags, intents = model.tags, model.intents
        if model.kind == "asm" and output.kind != "asm":
            tags, intents = _beside_its_parts(model, models)
        foreign = steps is None and any(w is not None for w in ways)
        settled = steps is None and not foreign and of_finished(output)
        yield _Brought(source, tags, intents, k, foreign, foreign and ways[0] is not None, settled)


def _beside_its_parts(asm: Any, inputs: Sequence[Model]) -> tuple[Mapping[str, str], Sequence[Intent]]:
    """The records of an assembly without the copies of those that its parts bring themselves, being inputs too."""
    by_hash = {m.version_hash(): m for m in inputs if m is not asm}
    read = {name: by_hash[ref.hash] for name, ref in asm.parts.items() if ref.hash in by_hash}

    def from_a_part(record: str | Intent, name: str) -> bool:
        first = record if isinstance(record, str) else next(iter(record.targets), "")
        qual = first.partition("/")[0]
        if qual not in read:
            return False
        if isinstance(record, str):  # a fingerprint is held under its tag
            own = read[qual].tags.items()
            return any(_same_or_renamed(name, t) and record in (f"{qual}/{v}", f"{qual}/{t}") for t, v in own)
        return any(
            _same_or_renamed(name, i.id)
            and (i.kind, tuple(f"{qual}/{t}" for t in i.targets or ("all",))) == (record.kind, record.targets)
            for i in read[qual].intents
        )

    tags = {t: v for t, v in asm.tags.items() if not from_a_part(v, t)}
    return tags, [i for i in asm.intents if not from_a_part(i, i.id)]


def _brought_by_parts(
    models: Sequence[Model], output: Any, now: Selector, renamed: Mapping[str, str | None]
) -> Iterator[_Brought]:
    """The records of the parts an assembly is built from, once per instance: an op can place the same input twice,
    tessellate it, or split the inputs across plates, so the part list tells which ones belong on this assembly. An
    edit of an existing assembly instead brings its own (already qualified) records."""
    from cad_for_ai.kernel.follow import Faces, Source
    from cad_for_ai.kernel.select import Selector

    by_hash = {m.version_hash(): k for k, m in enumerate(models)}
    homes = output.pose({})
    for name in sorted(output.parts):
        k = by_hash.get(output.parts[name].hash, -1)
        part = models[k] if k >= 0 else output.part_model(name)
        place = np.asarray(homes[name], dtype=float)
        tags, intents = dict(part.tags), list(part.intents)
        for j, model in enumerate(models if k < 0 else ()):
            steps = way(part, model)
            if steps is None:
                continue
            # a part made from an input (tessellated, turned) still has the input's records: they mean its entities
            old_tags = {t: tags.pop(t) for t, v in part.tags.items() if model.tags.get(t) == v and t in tags}
            old_intents = [i for i in intents if i in model.intents]
            intents = [i for i in intents if i not in old_intents]
            moved = motion(steps)
            move = place if moved is None else place @ moved
            source = Source(Faces(model, part, steps, renamed), Selector(model), now, qual=name, move=move)
            yield _Brought(source, old_tags, old_intents, j)
        source = Source(Faces(part, part, [], renamed), Selector(part), now, qual=name, move=place)
        yield _Brought(source, tags, intents, k)


# --- carry -----------------------------------------------------------------------------------------------------------


def carry(
    inputs: Sequence[Model],
    output: Model,
    *,
    op: str,
    name_map: Mapping[str, str | None] | None = None,
    ctx: Ctx | None = None,
    losses: list[Loss] | None = None,
) -> Model:
    """Unite the tags and intents of `inputs` into `output`, each on the entities it selects on its input (ids
    deduplicated with _2, _3). name_map: old face name -> new one (None: gone) for what the kernel cannot tell. Lost
    entities -> W_INTENT_LOST / W_TAG_LOST, or into `losses` for report_losses. Extends lineage."""
    tags: dict[str, str] = {}
    intents: tuple[Intent, ...] = ()
    lost: list[Loss] = []
    if any(m.tags or m.intents for m in (output, *inputs)):
        with guards.collect_warnings():  # reading a selector can warn about unstable references: that is the ops' part
            tags, intents, lost = _united(inputs, output, dict(name_map or {}), ctx)
    if losses is not None:
        losses += lost

    lineage = {_op_name(op)}
    for model in inputs:
        prov = model.provenance
        if prov is not None:
            lineage.update(prov.lineage)
            if prov.op:
                lineage.add(_op_name(prov.op))
    prov = output.provenance
    if prov is not None:
        lineage.update(prov.lineage)
        new_prov = dataclasses.replace(prov, lineage=tuple(sorted(lineage)))
    else:
        new_prov = Provenance(op=op, params_hash="", inputs=(), kernels={}, lineage=tuple(sorted(lineage)))
    result = output.evolve(tags=tags, intents=intents, provenance=new_prov)
    if losses is None:
        report_losses({"out": (result, lost)}, op=op, ctx=ctx)
    return result


def _united(
    inputs: Sequence[Model], output: Model, renamed: Mapping[str, str | None], ctx: Ctx | None
) -> tuple[dict[str, str], tuple[Intent, ...], list[Loss]]:
    """The tags and intents of the output and its inputs on the entities of the output, and what is lost."""
    from cad_for_ai.kernel.select import Selector

    cuts = _cuts(ctx)
    lost: list[Loss] = []
    tags: dict[str, str] = {}  # as carried so far
    brought = []
    alike: set[int] = set()  # the inputs that are bodies as the output is, or drawings and sketches as it is
    other = _MADE if output.kind in _BODIES else _DRAWN
    for b in _brought(inputs, output, Selector(output, tags=tags), renamed, cuts):
        if (b.source.model.kind in _BODIES) == (output.kind in _BODIES):
            alike.add(b.index)
        if b.beside:
            note = _BESIDE if b.index in alike else other
            stay = [("tag", t, v) for t, v in b.tags.items() if output.tags.get(t) != v]
            stay += [("intent", i.id, t) for i in b.intents if i not in output.intents for t in i.targets or ("all",)]
            lost += [Loss(what, name, b.index, target, Found(None), True, note) for what, name, target in stay]
        elif b.settled:
            held = [*output.tags], [i.id for i in output.intents]
            gone = [("tag", t, v) for t, v in b.tags.items() if not any(_same_or_renamed(h, t) for h in held[0])]
            missing = [i for i in b.intents if not any(_same_or_renamed(h, i.id) for h in held[1])]
            gone += [("intent", i.id, t) for i in missing for t in i.targets or ("all",)]
            lost += [Loss(what, name, b.index, target, Found(None), True) for what, name, target in gone]
        else:
            brought.append(b)
    # What the output holds already is its own, or a copy that the op passed on: that one is followed like the rest,
    # but where the output is made from other inputs, the op gave it the record on purpose.
    own_tags = dict(output.tags)
    own_intents: list[Intent | None] = list(output.intents)
    todo_tags: list[list[tuple[str, str]]] = []
    todo_intents: list[list[tuple[int | None, Intent]]] = []
    for b in brought:
        todo_tags.append([])
        for tag, value in b.tags.items():
            copy = next((t for t, v in own_tags.items() if v == value and _same_or_renamed(t, tag)), None)
            if copy is None or not b.foreign:
                own_tags.pop(copy or "", None)
                todo_tags[-1].append((tag, value))
        todo_intents.append([])
        for intent in b.intents:
            at = next((i for i, own in enumerate(own_intents) if _same_intent(own, intent)), None)
            if at is None or not b.foreign:
                todo_intents[-1].append((at, intent))
                if at is not None:
                    own_intents[at] = None

    _keep_own_tags(own_tags, output, renamed, tags, lost)
    new_ids = [_carry_tags(b, todo, output, renamed, tags, lost, alike) for b, todo in zip(brought, todo_tags)]
    _drop_dangling_tags([t for t in own_tags if t in tags], output, tags, lost)
    staged = output.evolve(tags=tags)
    intents: list[Intent | None] = [_keep_own_intent(own, staged, lost) for own in own_intents]
    for b, ids, todo in zip(brought, new_ids, todo_intents):
        for at, intent in todo:
            kept = _carry_intent(b, intent, ids, lost, ctx)
            if kept is None or any(_same_intent(i, kept) for i in intents):
                continue
            taken = {i.id for i in intents if i is not None} | _lost_ids("intent", b.index, lost, alike)
            if kept.id in taken:
                kept = dataclasses.replace(kept, id=_unique_id(kept.id, taken))
            if at is None:
                intents.append(kept)
            else:
                intents[at] = kept
    for k, x in enumerate(lost):
        if x.source >= 0 and x.source not in alike:
            lost[k] = x._replace(aside=other)  # a drawing of a part is no later version of it, nor a body of a sketch
        elif cuts and x.source > 0 and x.found.kind == "body":
            lost[k] = x._replace(aside=_WHOLE)
    return tags, tuple(i for i in intents if i is not None), lost


def _same_intent(held: Intent | None, intent: Intent) -> bool:
    """`held` is the intent, or a copy of it under a renamed id."""
    return held is not None and _same_or_renamed(held.id, intent.id) and held == dataclasses.replace(intent, id=held.id)


def _keep_own_tags(
    own: Mapping[str, str], output: Model, renamed: Mapping[str, str | None], tags: dict[str, str], lost: list[Loss]
) -> None:
    """The output's own tags: those that select nothing are dropped. One that names other tags only gets its id here,
    since the inputs' tags are still to come."""
    cache: dict[str, Any] = {}
    for tag, value in sorted(own.items()):
        if value.startswith(FP_PREFIX):
            new, why = _reread(value, output, renamed, cache), "gone"
        else:
            why = "" if _tags_in(value) else _why_lost(output, value) or ""
            new = None if why else value
        if new is None:
            lost.append(Loss("tag", tag, -1, value, Found(None, why), True))
        else:
            tags[tag] = new


def _drop_dangling_tags(own: Sequence[str], output: Model, tags: dict[str, str], lost: list[Loss]) -> None:
    """Drop the output's own tags that name another tag which is not among `tags`, all that the output has now."""
    naming = [tag for tag in own if _tags_in(tags[tag])]
    staged = output.evolve(tags=tags) if naming else output
    for tag in naming:
        if why := _why_lost(staged, tags[tag]):
            lost.append(Loss("tag", tag, -1, tags.pop(tag), Found(None, why), True))


def _reread(value: str, output: Model, renamed: Mapping[str, str | None], cache: dict[str, Any]) -> str | None:
    try:
        return _rematched_tag(value, output, renamed, cache)
    except NotImplementedError:
        return value  # this model kind cannot re-match faces yet: keep the tag as it was
    except (CadError, ValueError, KeyError):
        return None


def _carry_tags(
    brought: _Brought,
    todo: Sequence[tuple[str, str]],
    output: Model,
    renamed: Mapping[str, str | None],
    tags: dict[str, str],
    lost: list[Loss],
    alike: Collection[int],
) -> dict[str, str]:
    """File the tags of one input; returns the new ids of those that had to be renamed."""
    from cad_for_ai.core.refs import split_model

    source, new_ids, cache = brought.source, {}, {}
    values = dict(todo)

    def level(tag: str, above: tuple[str, ...] = ()) -> int:
        if tag not in values or tag in above:
            return 0
        return 1 + max((level(t, (*above, tag)) for t in _tags_in(values[tag])), default=-1)

    # a tag that names other tags comes after them
    for tag, value in sorted(todo, key=lambda item: (level(item[0]), item[0])):
        new: str | None
        if value.startswith(FP_PREFIX) and source.qual is None:
            if source.known:
                became, found = source.pick(tag)
                ids = set().union(*became.values())
                if hasattr(output, "face_props"):
                    new = fingerprint_tag(output, sorted(ids)) if ids else None
                else:  # a surface: its faces have names, but no measured properties
                    new = source.faces.write(ids) or None
            else:  # a name that stands for other pieces now says nothing: the fingerprint decides
                sure = {**dict.fromkeys(source.faces.renumbered), **renamed}
                new, found = _reread(value, output, sure, cache), Found(None)
        else:  # a fingerprint lives in the part's face table: an assembly refers to the part's tag by name
            text = tag if value.startswith(FP_PREFIX) else split_model(value)[1]  # tags ignore a model in front
            try:
                found = source.follow(text, new_ids)
            except CadError as exc:
                if exc.code != "E_REF_SYNTAX":
                    raise
                found = Found(None, _NO_SELECTOR)
            new = found.text
        if new is None or found.missing:
            lost.append(Loss("tag", tag, brought.index, value, found, new is None))
        if new is None:
            continue
        name = next((t for t, v in tags.items() if v == new and _same_or_renamed(t, tag)), None)
        if name is None:
            taken = tags.keys() | _lost_ids("tag", brought.index, lost, alike)
            name = _unique_id(tag, taken) if tag in taken else tag
            tags[name] = new
        if name != tag:
            new_ids[tag] = name
    return new_ids


def _lost_ids(what: str, index: int, lost: Sequence[Loss], alike: Collection[int]) -> set[str]:
    """The ids of records that inputs before `index` have lost, those among `alike`: a sketch and the part made from it
    have nothing in common."""
    gone = [x for x in lost if x.what == what and x.removed and not x.aside]
    return {x.id for x in gone if 0 <= x.source < index and x.source in alike}


def _tags_in(value: str) -> set[str]:
    """The other tags that a tag is written with."""
    from cad_for_ai.core.refs import parse_entity_ref

    def used(sel: SelectorAst) -> Iterator[str]:
        for t in sel.terms:
            if t.kind in ("tag", "entity_id"):
                yield str(t.value)
            yield from (str(f.value) for f in t.filters if f.name == "tag")
            yield from used(t.sub) if t.sub is not None else ()

    try:
        return set() if value.startswith(FP_PREFIX) else set(used(parse_entity_ref(value).selector))
    except CadError:
        return set()


def _needs_all(intent: Intent) -> bool:
    """Whether the intent cannot be checked without one of its targets. A distance needs both of them: the one left
    would be read as the diameter of a hole."""
    try:
        return intent.kind == "dimension" or intent_kind(intent.kind).targets != "1+"
    except CadError:
        return False


def _keep_own_intent(intent: Intent | None, staged: Model, lost: list[Loss]) -> Intent | None:
    """One of the output's own intents without the targets that select nothing; None when it cannot be checked."""
    if intent is None or not intent.targets:
        return intent
    found = []
    for target in intent.targets:
        why = _why_lost(staged, target)
        found.append((target, Found(target) if why is None else Found(None, why)))
    return _settle(intent, found, -1, lost)


def _carry_intent(
    brought: _Brought, intent: Intent, new_ids: Mapping[str, str], lost: list[Loss], ctx: Ctx | None
) -> Intent | None:
    """The intent on the entities its targets select on its input; None when it can no longer be checked. What a tool
    asks is about its own faces only."""
    from cad_for_ai.kernel.intents import of_new_faces

    source = brought.source
    new: New = "" if source.tool else of_new_faces(intent.kind)
    found: list[tuple[str, Found]] = []
    # Older versions stored the name of the part in front of a target, and one with a model in front is not followed.
    for target in intent.selectors if ctx is None else ctx.targets(intent, source.model):
        try:
            found.append((target, source.follow(target, new_ids, new=new)))
        except CadError as exc:
            if exc.code != "E_REF_SYNTAX":
                raise
            found.append((target, Found(None, _NO_SELECTOR)))
    kept = _settle(intent, found, brought.index, lost)
    if kept is not None and kept.kind == "assert":
        return _carry_call(kept, source, new_ids, brought.index, lost)
    if kept is None or source.qual is not None or source.model.kind == "asm":
        return kept
    return _turned(kept, source, brought.index, lost)


def _carry_call(
    intent: Intent, source: Source, new_ids: Mapping[str, str], index: int, lost: list[Loss]
) -> Intent | None:
    """An assert intent with the call it holds as the model is now; None when one of its selectors is lost."""
    from cad_for_ai.kernel.intents import map_call, of_new_faces, qualifiers

    params, missing, fresh = dict(intent.params), [], []
    picks, whole = 0, False  # how many things of the model the call speaks of, and whether one is all of a tool
    call = params.get("with")
    # one that speaks of a part of an assembly stays in the part's frame
    moves = source.move is not None and source.qual is None and not (source.model.kind == "asm" and intent.targets)
    turns = {
        "dir": _turned_direction,
        "word": _turned_word,
        "force": _turned_vector,
        "point": _moved_point,
        "axes": _turned_axes,
    }

    def change(what: str, path: str, value: Any) -> Any:
        nonlocal picks, whole
        if what in ("other", "model") or (what == "text" and not source.selects(value)):
            return value
        picks += what in ("entity", "text")
        if what in turns:
            new = turns[what](value, source) if moves else value
            if new is None:
                missing.append((f"{path}={value}", Found(None, _NO_AXIS, "param")))
            return new
        try:
            found = source.follow(value, new_ids, new="" if source.tool else of_new_faces("assert", path))
        except CadError as exc:
            if exc.code != "E_REF_SYNTAX":
                raise
            found = Found(None, _NO_SELECTOR)
        if source.tool and found.kind == "body":
            whole = True
            return value
        if found.over and source.qual is None and params.get("op") == "measure.angle":  # which counts it by its normal
            found = found._replace(text=None, why="has its normal the other way round now")
        if found.more:
            fresh.append(Loss("new", intent.id, index, value, found, False))
        if found.text is None or found.missing:
            missing.append((f"{path}={value}", found._replace(kind="param") if found.text is None else found))
        return value if found.text is None else found.text

    if isinstance(call, Mapping):
        params["with"] = map_call(str(params.get("op")), call, change, qualifiers(source.model))
    if source.tool and (whole or not picks):
        missing = [("all", Found(None, kind="body"))]
    removed = any(found.text is None for _, found in missing)
    lost += [Loss("intent", intent.id, index, what, found, removed) for what, found in missing]
    if removed:
        return None
    lost += fresh
    targets = intent.targets or (() if source.qual is None else (f"{source.qual}/all",))
    changed = params != dict(intent.params) or targets != intent.targets
    return dataclasses.replace(intent, params=params, targets=targets) if changed else intent


def _settle(intent: Intent, found: Sequence[tuple[str, Found]], index: int, lost: list[Loss]) -> Intent | None:
    """The intent with the targets that are left, or None; what is missing goes to `lost`."""
    texts = tuple(f.text for _, f in found if f.text is not None)
    removed = len(texts) < len(found) and (not texts or _needs_all(intent))
    lost += [Loss("intent", intent.id, index, t, f, removed) for t, f in found if f.text is None or f.missing]
    lost += [Loss("new", intent.id, index, t, f, False) for t, f in found if f.more and not removed]
    if removed:
        return None
    return intent if texts == intent.targets else dataclasses.replace(intent, targets=texts)


def _turned(intent: Intent, source: Source, index: int, lost: list[Loss]) -> Intent | None:
    """The intent of a part with its directions and planes as the part stands now; None when it cannot be said."""
    try:
        units = intent_kind(intent.kind).params
    except CadError:
        return intent
    params = dict(intent.params)
    for key, value in intent.params.items():
        unit = units.get(key)
        if unit == "plane" and isinstance(value, str):
            try:
                plane = source.follow(value)
            except CadError:
                continue  # not a plane: check.intent says so
            if plane.text is None:
                lost.append(Loss("intent", intent.id, index, f"{key}={value}", plane._replace(kind="param"), True))
                return None
            params[key] = plane.text
        elif source.move is None:
            continue
        elif intent.kind == "fixture" and key == "dofs" and isinstance(value, str):
            held = _turned_axes(value, source)
            if held is None:
                lost.append(Loss("intent", intent.id, index, f"{key}={value}", Found(None, _NO_AXIS, "param"), True))
                return None
            params[key] = held
        elif unit == "dir":
            params[key] = _turned_direction(value, source)
        elif unit == "n" and isinstance(value, list) and len(value) == 3:  # a force vector
            params[key] = _turned_vector(value, source)
    return intent if params == dict(intent.params) else dataclasses.replace(intent, params=params)


def _turned_vector(value: Any, source: Source) -> list[float]:
    return _clean(source.turned(value))


def _moved_point(value: Any, source: Source) -> list[float]:
    return [round(c, 9) + 0.0 for c in source.moved(value).tolist()]


def _turned_direction(value: Any, source: Source) -> Any:
    """A direction ([x, y, z], or a token such as +x or z) after a turn; a token stays one along an axis."""
    if isinstance(value, list):
        return _clean(source.turned(value)) if len(value) == 3 else value
    token = value.strip().lower() if isinstance(value, str) else ""
    axis = "xyz".find(token[-1:] or "?")
    if axis < 0 or token[:-1] not in ("", "+", "-"):
        return value
    d = np.zeros(3)
    d[axis] = -1.0 if token[0] == "-" else 1.0
    new = _clean(source.turned(d))
    k = max(range(3), key=lambda i: abs(new[i]))
    if abs(new[k]) < 1 - 1e-12:
        return new
    return "xyz"[k] if len(token) == 1 else "-+"[new[k] > 0] + "xyz"[k]


def _turned_word(value: str, source: Source) -> str:
    """A direction written as text, "-z" or "0,0,-1", after a turn."""
    new = _turned_direction([float(c) for c in value.split(",")] if "," in value else value, source)
    return new if isinstance(new, str) else ",".join(map(repr, new))


def _turned_axes(value: str, source: Source) -> str | None:
    """The axes a fixture holds ("z" for a roller, "xy" for a slot) after a turn; None when no axes say it."""
    held = set(value.strip().lower())
    if not held or not held < set("xyz"):
        return value  # all of them turn into all of them
    (lone,) = held if len(held) == 1 else set("xyz") - held
    new = _turned_direction(lone, source)
    if not isinstance(new, str):
        return None
    return new if len(held) == 1 else "".join(sorted(set("xyz") - {new}))


def _clean(v: np.ndarray) -> list[float]:
    """Three numbers without the rounding noise of a turn."""
    size = float(np.linalg.norm(v))
    return [0.0 if abs(c) <= 1e-12 * size else float(f"{c:.14g}") for c in v.tolist()]
