"""Print-bed actions for the isolated viewer worker. Preview requests never publish models."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.plate import MAX_INSTANCES, Bed, inspect_plate, is_plate
from cad_for_ai.lib.prep.plate import build_plate, edit_settings

if TYPE_CHECKING:
    from cad_for_ai.core.workspace import Workspace

_NAME = re.compile(r"[a-z][a-z0-9_-]{0,63}")
_HASH = re.compile(r"[a-f0-9]{64}")


def _stale() -> CadError:
    return CadError(
        "E_VIEW_STALE_REV",
        "A part or plate has changed or is no longer available.",
        "Reopen the saved revision or save a separate plate under a new name.",
    )


def _pin(item: dict, history: dict, *, latest: bool = False) -> str:
    if not isinstance(item, dict) or set(item) != {"model", "v", "expected"}:
        raise ValueError("Choose a saved model revision from this project.")
    name, v, digest = item["model"], item["v"], item["expected"]
    if (
        not isinstance(name, str)
        or not _NAME.fullmatch(name)
        or type(v) is not int
        or v < 1
        or not isinstance(digest, str)
        or not _HASH.fullmatch(digest)
    ):
        raise ValueError("Provide the model name, revision number and geometry hash.")
    versions = history.get(name, [])
    if not any(row["v"] == v and row["hash"] == digest for row in (versions[-1:] if latest else versions)):
        raise _stale()
    return digest


def _load(ws: Workspace, digest: str):
    model = ws.load_object(digest)
    if model.version_hash() != digest:
        raise _stale()
    return model


def _preview(plate, layout) -> dict:
    report = layout.report()
    edits = edit_settings(layout)
    return {
        **report,
        "items": {key: {**item, **edits[key]} for key, item in layout.positions.items()},
        "hash": plate.version_hash(),
    }


def edit(ws: Workspace, job: str, args: dict) -> dict:
    """Open, check or save a layout of explicitly pinned project components."""
    if job == "plate/open":
        plate = _load(ws, _pin(args, ws.names()))
        if not is_plate(plate):
            raise ValueError("Open an existing print plate.")
        return _preview(plate, inspect_plate(plate))
    saving = job == "plate/save"
    keys = {"items", "bed_mm", "gap_mm", "edge_mm"}
    optional = {"rotate"}
    if saving:
        keys.update(("name", "reviewed"))
        optional.add("base")
    if job not in ("plate/check", "plate/save") or not keys <= args.keys() <= keys | optional:
        raise ValueError("Supply plate settings and a list of parts.")
    bed = Bed.create(args["bed_mm"], args["gap_mm"], args["edge_mm"])
    items = args["items"]
    rotate = args.get("rotate", True)
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_INSTANCES or type(rotate) is not bool:
        raise ValueError(f"Choose between 1 and {MAX_INSTANCES} parts and a rotation preference.")
    history = ws.names()
    models = {}
    sources = {}
    placements = {}
    for entry in items:
        if (
            not isinstance(entry, dict)
            or not {"id", "source"} <= entry.keys()
            or entry.keys() - {"id", "source", "part", "at_mm", "rotate_deg", "face"}
        ):
            raise ValueError("Choose a part and its placement.")
        key = entry["id"]
        if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", key) or key in models:
            raise ValueError("Use a unique instance name for each part.")
        digest = _pin(entry["source"], history)
        if digest not in sources:
            sources[digest] = _load(ws, digest)
        models[key] = sources[digest]
        placements[key] = {k: v for k, v in entry.items() if k not in ("source", "id")}
    plate, layout = build_plate(models, placements, bed, rotate=rotate)
    if not saving:
        return _preview(plate, layout)
    layout.require_ready()
    if args["reviewed"] != plate.version_hash():
        raise _stale()
    name = args["name"]
    base = args.get("base")
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ValueError("Use a lowercase name, beginning with a letter, up to 64 characters.")
    with ws.lock():
        history = ws.names()
        for item in items:
            _pin(item["source"], history)
        previous = None
        if base is not None:
            previous = _pin(base, history, latest=True)
            if name != base["model"] or not is_plate(_load(ws, previous)):
                raise ValueError("Only a reviewed print plate may receive a new revision.")
        elif name in history or name in ws.trashed_names():
            raise CadError(
                "E_VIEW_STALE_REV",
                "This model name is already in use.",
                "Choose an unused name or reopen the existing plate to edit it.",
            )
        saved = ws.save(plate, name, op="viewer.plate", result=None, parent=previous)
    return {"model": name, "v": saved.version, "hash": saved.hash}
