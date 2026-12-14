"""Carrying tags and intents through ops (section 2.6, D24): the runtime calls `carry` for every produced model
(execute step 8); generators add their own intents after it.

Steps, in order:
1. Unite: the output's own tags and intents first, then each input's in order. An identical record is kept once,
   also when it is already held under a renamed copy of its id; a different record under a taken id is renamed
   `<id>_2`, `<id>_3`, ...
2. Remap: intent targets, and the names stored in fingerprint tags, go through `name_map` (old name -> new name;
   None or "" means the name is gone). Edge refs `a^b` are remapped per operand and re-sorted.
3. Tags: a selector tag is re-resolved on the output (kernel.select); a fingerprint tag ("fp:" + JSON, see
   `fingerprint_tag`) keeps its faces when their names still exist, else re-matches them by fingerprint (2.6);
   tags that resolve to nothing are dropped with W_TAG_LOST.
4. Intents: a target that no longer resolves is dropped (W_INTENT_LOST). Targets keep their part qualifier on
   assemblies ("lid/hinge1.pin") and their layer on flats (`resolves`); a target that is not a selector at all is
   lost too (named "(not a selector)" in the warning). An intent left without targets is removed, and so is an
   intent whose kind takes a fixed number of targets ("1" or "2") and lost one of them, since it can no longer be
   checked; "1+" kinds keep their remaining targets.
5. Lineage: the output's provenance.lineage becomes the sorted union of the inputs' lineages, the inputs' producing
   ops and `op` (op names without @version).
"""

from __future__ import annotations

import dataclasses
import json
import math
import re
from collections.abc import Iterator, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel import guards
from cad_for_ai.kernel.model import Intent, Provenance
from cad_for_ai.kernel.names import Fingerprint, Name, edge_name, rematch

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.model import Model

__all__ = ["FP_PREFIX", "carry", "fingerprint_tag", "read_fingerprint_tag", "resolves"]

FP_PREFIX = "fp:"
_TAG_RE = re.compile(r"[a-z][a-z0-9_]*")
_LOST = ("E_REF_NOT_FOUND", "E_REF_STALE")


def _op_name(op: str) -> str:
    return op.split("@", 1)[0]


def _unique_id(base: str, taken: set[str] | Mapping[str, Any]) -> str:
    k = 2
    while f"{base}_{k}" in taken:
        k += 1
    return f"{base}_{k}"


def _same_or_renamed(key: str, base: str) -> bool:
    """key is base or a copy of it renamed by _unique_id (base_2, base_3, ...)."""
    return key == base or (key.startswith(base + "_") and key[len(base) + 1 :].isdigit())


def _split_terms(sel: str) -> list[str]:
    """Split a selector at its depth-0 '+' and '-' operators, keeping the operators as separate items."""
    out: list[str] = []
    depth = 0
    start = 0
    for i, ch in enumerate(sel):
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif ch in "+-" and depth == 0 and i > start:
            out.append(sel[start:i])
            out.append(ch)
            start = i + 1
    out.append(sel[start:])
    return out


def _map_eref(term: str, name_map: Mapping[str, str | None]) -> str | None:
    """Map a name or an edge/vertex ref through name_map; None when one of its faces is gone."""
    text = term.strip()
    qual = ""
    if "/" in text and "[" not in text.split("/", 1)[0]:
        qual, text = text.split("/", 1)
        qual += "/"
    k = None
    if "~~" in text and text.rsplit("~~", 1)[1].isdigit():
        text, ks = text.rsplit("~~", 1)
        k = int(ks)
    parts = _split_caret(text)
    free = parts[-1] == "free" if len(parts) > 1 else False
    if free:
        parts = parts[:-1]
    if not parts or not all(_is_name(p) for p in parts):
        return term
    mapped = []
    changed = False
    for p in parts:
        if p in name_map:
            new = name_map[p]
            if not new:
                return None
            mapped.append(new)
            changed = True
        else:
            mapped.append(p)
    if not changed:
        return term
    if len(mapped) == 1 and not free and k is None:
        return qual + mapped[0]
    return qual + edge_name(mapped, free=free, k=k)


def _split_caret(text: str) -> list[str]:
    parts, depth, start = [], 0, 0
    for i, ch in enumerate(text):
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        elif ch == "^" and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return parts


def _is_name(s: str) -> bool:
    try:
        Name.parse(s)
    except CadError:
        return False
    return True


def _remap_target(target: str, name_map: Mapping[str, str | None]) -> str | None:
    if not name_map:
        return target
    if target in name_map:
        return name_map[target] or None
    pieces = _split_terms(target)
    out = []
    for piece in pieces:
        if piece in ("+", "-"):
            out.append(piece)
            continue
        mapped = _map_eref(piece, name_map)
        if mapped is None:
            return None
        out.append(mapped)
    return "".join(out)


def _fallback_resolves(model: Model, target: str) -> bool:
    """A minimal resolver used while kernel.select is unavailable: names, edge refs, tags and all."""
    text = target.strip()
    if text in ("all", ""):
        return True
    if "/" in text and "[" not in text.split("/", 1)[0]:
        part, text = text.split("/", 1)
        parts = getattr(model, "parts", None)
        # the part's own selector is resolved inside the part
        return not (isinstance(parts, Mapping) and part not in parts)
    pieces = [p for p in _split_terms(text) if p not in ("+", "-")]
    for piece in pieces:
        piece = piece.strip()
        if piece == "all":
            continue
        base = piece.rsplit("~~", 1)[0] if "~~" in piece else piece
        operands = [p for p in _split_caret(base) if p != "free"]
        if operands and all(_is_name(p) for p in operands):
            if not all(model.names.ids(p) for p in operands):
                return False
            continue
        if _TAG_RE.fullmatch(piece):
            if piece not in model.tags:
                return False
            continue
        # kind selectors, points, planes: cannot be judged without kernel.select
    return True


def resolves(model: Model, target: str) -> bool:
    """True when `target` selects something on `model` (kernel.select). Targets are selectors relative to the model,
    part-qualified on assemblies ("lid/hinge1.pin", section 2.6) and layer-qualified on flats ("CUT/e3").

    A qualifier naming a part or layer the model does not have, or any qualifier on a model without parts and
    layers, means lost (False). A target that is not a selector at all raises E_REF_SYNTAX (a hard error, never
    "resolved"; carry drops such a target as lost). Kept (True) because they cannot be judged here: a ref to
    another model ("other::all"), a part whose model is neither attached nor in the workspace, and kernel errors
    other than not-found and stale."""
    from cad_for_ai.core.refs import parse_entity_ref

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
        from cad_for_ai.kernel.select import select

        sel = select(model, ref.selector, qual=qual, one=False)
    except NotImplementedError:
        return _fallback_resolves(model, target)
    except CadError as exc:
        if exc.code == "E_REF_SYNTAX":
            raise
        return exc.code not in _LOST
    return bool(sel.ids) or bool(sel.geometry)


def _check_target(model: Model, target: str | None) -> str | None:
    """None when the (remapped) target resolves on `model`, else why it is lost: "gone" or "not a selector"."""
    if target is None:
        return "gone"
    try:
        return None if resolves(model, target) else "gone"
    except CadError as exc:
        if exc.code == "E_REF_SYNTAX":
            return "not a selector"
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


def _carry_fp_tag(value: str, output: Model, name_map: Mapping[str, str | None], cache: dict[str, Any]) -> str | None:
    """The updated fingerprint tag, or None when one of its faces is lost."""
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
        new_name = name_map.get(name, name) if name else None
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


# --- carry -----------------------------------------------------------------------------------------------------------


def _target_rule(kind: str) -> str:
    try:
        from cad_for_ai.kernel.model import intent_kind

        return intent_kind(kind).targets
    except CadError:
        return "1+"


def _records(inputs: Sequence[Model], output: Model) -> Iterator[tuple[Mapping[str, str], Sequence[Intent]]]:
    """Lift each component once per instance when building an assembly from parts.

    An op can place the same input twice, tessellate it, or split the inputs across plates.
    The output's part list determines which records belong on this particular assembly.
    An edit of an existing assembly instead carries its own (already qualified) records.
    """
    if output.kind != "asm" or not inputs or any(m.kind == "asm" for m in inputs):
        for model in inputs:
            yield model.tags, model.intents
        return

    if not any(m.tags or m.intents for m in inputs):
        return

    from cad_for_ai.kernel.asm import AsmModel

    assert isinstance(output, AsmModel)
    sources = {m.version_hash(): m for m in inputs}
    for name in sorted(output.parts):
        part = sources.get(output.parts[name].hash) or output.part_model(name)

        def qualify(target: str, part_name: str = name) -> str:
            return target if "::" in target else f"{part_name}/{target}"

        # A fingerprint lives in the part's face table. Refer to its local tag by name.
        tags = {k: qualify(k if v.startswith(FP_PREFIX) else v) for k, v in part.tags.items()}
        intents = [dataclasses.replace(i, targets=tuple(map(qualify, i.targets))) for i in part.intents]
        yield tags, intents


def carry(
    inputs: Sequence[Model],
    output: Model,
    *,
    op: str,
    name_map: Mapping[str, str] | None = None,
    ctx: Ctx | None = None,
) -> Model:
    """Unite the tags and intents of `inputs` into `output` (ids deduplicated with _2, _3), remap targets through
    name_map, re-resolve selector tags, rematch fingerprint tags; lost targets -> W_INTENT_LOST / W_TAG_LOST
    (trust-critical, naming the ids and the op); an intent left without targets is removed; extends lineage."""
    nmap: dict[str, str | None] = dict(name_map or {})
    short = _op_name(op)

    # 1. unite (a record already held under its id or a renamed copy of it, <id>_k, is kept once)
    tags: dict[str, str] = dict(output.tags)
    intents: list[Intent] = list(output.intents)
    ids = {i.id for i in intents}
    for source_tags, source_intents in _records(inputs, output):
        for tag, value in source_tags.items():
            if any(v == value for k, v in tags.items() if _same_or_renamed(k, tag)):
                continue
            if tag in tags:
                tag = _unique_id(tag, tags)
            tags[tag] = value
        for intent in source_intents:
            if any(i == dataclasses.replace(intent, id=i.id) for i in intents if _same_or_renamed(i.id, intent.id)):
                continue
            if intent.id in ids:
                intent = dataclasses.replace(intent, id=_unique_id(intent.id, ids))
            intents.append(intent)
            ids.add(intent.id)

    # 3. tags (before intents: an intent target may be a tag)
    lost_tags: list[str] = []
    tag_notes: dict[str, str] = {}  # tag -> "tag (not a selector)" for the message
    kept_tags: dict[str, str] = {}
    fp_cache: dict[str, Any] = {}
    staged = output.evolve(tags={k: v for k, v in tags.items() if not v.startswith(FP_PREFIX)})
    for tag, value in sorted(tags.items()):
        if value.startswith(FP_PREFIX):
            try:
                new_value = _carry_fp_tag(value, output, nmap, fp_cache)
            except NotImplementedError:
                new_value = value  # this model kind cannot re-match faces yet: keep the tag as it was
            except (CadError, ValueError, KeyError, json.JSONDecodeError):
                new_value = None
            if new_value is None:
                lost_tags.append(tag)
            else:
                kept_tags[tag] = new_value
            continue
        mapped = _remap_target(value, nmap)
        why = _check_target(staged, mapped)
        if why is not None:
            lost_tags.append(tag)
            if why != "gone":
                tag_notes[tag] = f"{tag} ({why})"
        else:
            kept_tags[tag] = mapped  # type: ignore[assignment]
    if lost_tags:
        listed = [tag_notes.get(t, t) for t in lost_tags]
        guards.warn(
            "W_TAG_LOST",
            f"{short}: tags {', '.join(listed)} no longer resolve"
            if len(listed) > 1
            else f"{short}: tag {listed[0]} no longer resolves",
            ctx=ctx,
            tags=lost_tags,
            op=short,
        )
    staged = output.evolve(tags=kept_tags)

    # 4. intents
    kept: list[Intent] = []
    lost_msgs: list[str] = []
    lost_ids: list[str] = []
    for intent in intents:
        if not intent.targets:
            kept.append(intent)
            continue
        good: list[str] = []
        gone: list[str] = []
        for target in intent.targets:
            mapped = _remap_target(target, nmap)
            why = _check_target(staged, mapped)
            if why is None:
                good.append(mapped)  # type: ignore[arg-type]
            else:
                gone.append(target if why == "gone" else f"{target} ({why})")
        if not gone:
            kept.append(intent if tuple(good) == intent.targets else dataclasses.replace(intent, targets=tuple(good)))
            continue
        lost_ids.append(intent.id)
        if good and _target_rule(intent.kind) == "1+":
            kept.append(dataclasses.replace(intent, targets=tuple(good)))
            lost_msgs.append(f"intent {intent.id} lost target{'s' if len(gone) > 1 else ''} {', '.join(gone)}")
        else:
            lost_msgs.append(
                f"intent {intent.id} removed (target{'s' if len(gone) > 1 else ''} {', '.join(gone)} gone)"
            )
    if lost_msgs:
        guards.warn("W_INTENT_LOST", f"{short}: " + "; ".join(lost_msgs), ctx=ctx, intents=lost_ids, op=short)

    # 5. lineage
    lineage = {short}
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
    return output.evolve(tags=kept_tags, intents=tuple(kept), provenance=new_prov)
