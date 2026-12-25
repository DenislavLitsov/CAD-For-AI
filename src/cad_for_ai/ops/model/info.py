"""model.info: what a model is and where it came from: kind, name, version, hash, provenance, tags, intents, names."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef


@op(
    "model.info",
    version="1.0.0",
    returns={
        "kind": Metric("enum", "model kind", priority=0),
        "name": Metric("str", "workspace name (fixtures: the fixture, files: the stem)", priority=0),
        "version": Metric("count", "workspace version number (name@vN)", priority=0),
        "hash": Metric("str", "first 8 hex digits of the version hash (name@<hash8> selects it)"),
        "units_source": Metric("str", "where the units came from: native, assumed, step_header, ..."),
        "provenance_op": Metric("str", "the op that made this version"),
        "lineage": Metric("str", "sorted names of every op among its ancestors", shape="list"),
        "tags": Metric("str", "agent tags: tag -> stored selector", shape="map"),
        "intents": Metric("table", "design intents: id, kind, targets", shape="table"),
        "names": Metric("str", "entity names (faces; sketches and flats: entities)", shape="list"),
        "parts": Metric("table", "assemblies: part, source, material", shape="table"),
    },
    cost="instant",
    stability="stable",
    cacheable=False,  # the answer is about a name; another name, or a later version, can hold the same content
    keywords=("provenance", "lineage", "version", "hash", "tags", "intents", "names", "what is this"),
    validated_by=(
        "tests/ops/model/test_info.py::test_fixture_info",
        "tests/ops/model/test_info.py::test_workspace_versions_tags_intents",
        "tests/ops/model/test_info.py::test_names_with_equal_content",
        "tests/ops/model/test_info.py::test_assembly_parts",
    ),
    examples=[
        Example(
            {"model": "fixture:cube"},
            expect={"kind": ("mesh", 0), "units_source": ("native", 0), "names[0]": ("cube.bottom", 0)},
        ),
        Example(
            {"model": "reviewed@v1"},
            setup=(
                {
                    "op": "model.tag",
                    "params": {
                        "model": "fixture:review_pair",
                        "name": "other",
                        "select": "box_b.top",
                        "save_as": "reviewed",
                    },
                },
            ),
            expect={"version": (1, 0), "tags.other": ("box_b.top", 0), "provenance_op": ("model.tag", 0)},
            note="read the pinned revision and verify both the new tag and its provenance",
        ),
        Example(
            {"model": "fixture:asm_hinge"},
            expect={"parts[1].material": ("material:petg", 0)},
            note="read the source and material of each assembly part",
        ),
    ],
)
def info(ctx: Ctx, model: ModelRef) -> Result:
    """What a model is: kind, name, version, hash, provenance, lineage, tags, intents and names.

    Args:
        model: any model ref (workspace name, name@vN, file, fixture or r:ID).
    """
    from cad_for_ai.core.refs import brief_selector

    m = ctx.load(model)
    name, version = _identity(ctx, model)
    prov = m.provenance
    made_by = _made_by(ctx, name, version, prov.op if prov is not None else None)
    data: dict[str, Any] = {"kind": m.kind}
    if name:
        data["name"] = name
    if version is not None:
        data["version"] = version
    data["hash"] = m.version_hash()[:8]
    data["units_source"] = (prov.units_source if prov is not None else None) or m.meta.get("units_source") or "native"
    if made_by:
        data["provenance_op"] = made_by
    if prov is not None and prov.lineage:
        data["lineage"] = list(prov.lineage)
    if m.tags:
        data["tags"] = {
            k: (brief_selector(v) if not str(v).startswith("fp:") else "fp:(fingerprint)")
            for k, v in sorted(m.tags.items())
        }
    if m.intents:
        rows = [[i.id, i.kind, ",".join(map(brief_selector, i.targets))] for i in m.intents]
        data["intents"] = {"cols": ["id", "kind", "targets"], "rows": rows}
    names = _names(m)
    if names:
        data["names"] = names
    if m.kind == "asm":
        rows = [[p, ref.source, ref.material] for p, ref in sorted(m.parts.items())]
        data["parts"] = {"cols": ["part", "source", "material"], "rows": rows}
    label = f"{name}@v{version}" if name and version is not None else (name or m.kind)
    text = f"{label}: {m.kind}, hash {data['hash']}"
    if made_by:
        text += f", made by {made_by}"
    text += f", {len(names)} names"
    if m.tags:
        text += f", {len(m.tags)} tags"
    if m.intents:
        text += f", {len(m.intents)} intents"
    return Result(data=data, summary=text)


def _identity(ctx: Ctx, ref: Any) -> tuple[str | None, int | None]:
    """(name, version) of a model ref: workspace names and r:ID refs from the workspace, fixtures by their name,
    files by their stem; in-memory models have none."""
    if not isinstance(ref, str):
        return None, None
    from pathlib import PurePath

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.refs import parse_model_ref

    parsed = parse_model_ref(ref)
    if parsed.kind == "fixture":
        return parsed.value, None
    if parsed.kind == "file":
        return PurePath(parsed.value.replace("\\", "/")).stem, None
    try:
        handle = ctx.workspace.resolve(ref)
    except (NotImplementedError, CadError):
        return (parsed.value if parsed.kind == "name" else None), None
    return handle.name, handle.version


def _made_by(ctx: Ctx, name: str | None, version: int | None, recorded: str | None) -> str | None:
    """The op that made this version: the one the history names, else the one recorded in the model. Equal content is
    stored once, with the record of whoever stored it first, and an op without an input model leaves none."""
    if name is None or version is None:
        return recorded
    entries = ctx.workspace.names(include_trashed=True).get(name) or ()
    label = next((str(e.get("op") or "") for e in entries if e.get("v") == version), "")
    made, versioned, _ = label.partition("@")  # "cad.save" and the viewer's edits are no ops
    if not versioned or (recorded or "").partition("@")[0] == made:
        return recorded
    return made


def _names(m: Any) -> list[str]:
    if m.kind == "sketch":
        return [str(e.get("id")) for e in m.entities]
    if m.kind == "flat":
        return [f"{layer}/{e.get('id')}" for layer in sorted(m.layers) for e in m.layers[layer]]
    return list(m.names.names())
