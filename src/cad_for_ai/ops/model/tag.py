"""model.tag: name a set of entities with an agent tag that stays on them in later versions."""

from __future__ import annotations

import re

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef

_TAG_RE = re.compile(r"^[a-z][a-z0-9_]*$")


@op(
    "model.tag",
    version="1.0.0",
    produces="brep",
    returns={
        "matched": Metric("count", "entities the selector matches", priority=0),
        "names": Metric("ref", "names of the matched entities (first 20)", shape="list"),
    },
    cost="fast",
    stability="stable",
    errors=("E_REF_NOT_FOUND", "E_REF_SYNTAX", "E_PARAM_TYPE", "E_PARAM_CONFLICT"),
    keywords=("tag", "name", "label", "select", "faces", "selector", "design intent"),
    validated_by=(
        "tests/ops/model/test_tag.py::test_tag_top_face_of_box",
        "tests/ops/model/test_tag.py::test_tag_survives_translation",
        "tests/ops/model/test_tag.py::test_errors",
        "tests/ops/model/test_tag.py::test_point_selector_stores_a_fingerprint",
    ),
    examples=[
        Example(
            {"model": "fixture:cube", "name": "lid", "select": "faces(normal=+z)"},
            expect={"matched": (1, 0.0)},
            note="tag the top face of a 10 mm cube",
        )
    ],
)
def tag(ctx: Ctx, model: ModelRef, name: str, select: str) -> Result:
    """Store a tag for the entities a selector matches; it stays on them in later versions.

    Args:
        model: the model to tag.
        name: the tag, [a-z][a-z0-9_]* (later used as a selector, e.g. faces(tag=mount) or mount).
        select: a selector of section 4.9 relative to the model, e.g. "faces(type=cyl,r=2.2)".

    Notes:
        A tag means these entities, not the rule that found them (only all and faces(all) mean whatever there is).
        After a cut or a move it is still on them: the selector is kept while it picks exactly these, else it is
        written anew, with names. A pick by a point (near=) or a raw index is stored by name (faces: with their
        fingerprints; a line of a sketch: by its place). W_TAG_LOST names a tag whose faces are gone, or were merged
        with other ones. A tag name already on the model is E_PARAM_CONFLICT: tags are carried through every op,
        never replaced.
    """
    if not isinstance(name, str) or not _TAG_RE.match(name):
        raise CadError(
            "E_PARAM_TYPE",
            f"tag name {name!r} must match [a-z][a-z0-9_]* (no dots: names hold feature.role)",
            "use a lowercase word such as mount",
            param="name",
        )
    loaded = ctx.load(model)
    if name in loaded.tags:
        free = _free_name(name, loaded.tags)
        raise CadError(
            "E_PARAM_CONFLICT",
            f"the model already has a tag {name!r} ({loaded.tags[name][:60]})",
            "tags are carried through every op and never replaced: pass another name, or tag an earlier version",
            param="name",
            retry={"name": free},
        )
    select = ctx.selector(select, loaded)  # the part can get another name, and its tags go with it
    selection = ctx.entities(select, loaded)
    ids = tuple(selection.ids)
    names = [str(n) for n in selection.names]
    if not ids and not names and not selection.geometry:
        raise CadError(
            "E_REF_NOT_FOUND", f"{select!r} matches nothing on the model", "check the selector", param="select"
        )
    from cad_for_ai.core.refs import parse_entity_ref
    from cad_for_ai.kernel.carry import fingerprint_tag
    from cad_for_ai.kernel.follow import picked_by_place, stored_target

    measured = selection.kind == "face" and hasattr(loaded, "face_props")
    if measured and picked_by_place(parse_entity_ref(select).selector):
        value = fingerprint_tag(loaded, ids)
    else:
        value = stored_target(loaded, select)
    out = loaded.evolve(tags={**dict(loaded.tags), name: value})
    count = len(ids) if ids else len(names)
    return Result(
        data={"matched": count, "names": names[:20]},
        models={"out": out},
        summary=f"tag {name}: {count} {selection.kind}{'s' if count != 1 else ''}"
        + (f" ({', '.join(names[:3])}{', ...' if len(names) > 3 else ''})" if names else ""),
    )


def _free_name(name: str, taken: object) -> str:
    k = 2
    while f"{name}_{k}" in taken:  # type: ignore[operator]
        k += 1
    return f"{name}_{k}"
