"""Version-pinned, signed camera and pose bookmarks. Only the viewer writes them."""

from __future__ import annotations

import json
import math
import re
import secrets
from typing import Any

from cad_for_ai.core import link
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.workspace import Workspace, parse_record
from cad_for_ai.lib.viewer import store
from cad_for_ai.lib.viewer.focus import _folder

_MAX_VIEWS = 100
_MAX_BYTES = 1024**2
_ID = re.compile(r"view:[0-9a-f]{16}")
_BOOL = {"edges", "xray", "grid", "flip", "section"}


def _load(ws: Workspace) -> tuple[dict, bytes | None]:
    try:
        source = store._source(ws, "views", _MAX_BYTES)
        data = parse_record(source)
        if (
            not isinstance(data, dict)
            or data.get("cadforai") != 1
            or type(data.get("rev")) is not int
            or data["rev"] < 0
            or not isinstance(data.get("views"), list)
            or len(data["views"]) > _MAX_VIEWS
        ):
            raise ValueError
        keys = set()
        for row in data["views"]:
            if (
                not isinstance(row, dict)
                or not isinstance(row.get("id"), str)
                or not _ID.fullmatch(row["id"])
                or row["id"] in keys
            ):
                raise ValueError
            keys.add(row["id"])
        json.dumps(data, allow_nan=False)
        return data, source
    except FileNotFoundError:
        return {"cadforai": 1, "rev": 0, "views": []}, None
    except (ValueError, TypeError, RecursionError) as exc:
        raise CadError(
            "E_SCHEMA_INVALID",
            "The saved view list is damaged.",
            "Restore a valid copy of the view list. Existing records were preserved.",
        ) from exc


def _local(row: dict, folder: str) -> bool:
    return row.get("cadforai_view_bookmark") == 1 and row.get("folder") == folder and link.verify(row)


def _public(ws: Workspace, data: dict) -> dict:
    models = ws.names(include_trashed=True)
    visible = []
    ignored = 0
    folder = _folder(ws)
    for row in data["views"]:
        if not _local(row, folder):
            ignored += 1
            continue
        versions = models.get(row["model"], [])
        if versions and versions[-1].get("trashed"):
            continue
        live = any(r["v"] == row["v"] and r["hash"] == row["hash"] for r in versions)
        visible.append(
            {k: row[k] for k in ("id", "label", "model", "v", "hash", "pose", "camera", "flags", "hidden", "explode")}
        )
        if "appearance" in row:
            visible[-1]["appearance"] = row["appearance"]
        visible[-1]["available"] = live and ws.has_object(row["hash"])
    return {"rev": data["rev"], "views": visible, "ignored": ignored}


def read(ws: Workspace) -> dict:
    return _public(ws, _load(ws)[0])


def lookup(ws: Workspace, view_id: str, *, state: dict | None = None) -> dict:
    if not isinstance(view_id, str) or not _ID.fullmatch(view_id):
        raise store._bad("view_id", "Use the ID returned by viewer.views.")
    for row in (read(ws) if state is None else state)["views"]:
        if row["id"] == view_id:
            if row["available"]:
                return row
            raise CadError(
                "E_REF_STALE",
                "The saved view references an unavailable revision.",
                "Restore that version or save a view on the intended revision.",
            )
    raise CadError(
        "E_REF_NOT_FOUND",
        "No verified view with this ID in the project.",
        "Use viewer.views to list available IDs in the current workspace.",
    )


def _validated(ws: Workspace, values: dict[str, Any]) -> dict:
    if set(values) - {"appearance"} != {"label", "model", "v", "hash", "pose", "camera", "flags", "hidden", "explode"}:
        raise store._bad("view", "Supply the pinned model, name, pose, display options and camera.")
    label = store._text(values["label"], "label", 80).strip()
    if any(ord(c) < 32 for c in label):
        raise store._bad("label", "Use a single-line name.")
    if not values["hash"] or values["v"] is None:
        raise store._bad("view", "Supply an exact model revision and hash.")
    context = store._context(ws, values)
    camera = context["camera"]
    supplied = values["camera"]
    if not isinstance(supplied, dict) or set(supplied) != {"eye_mm", "target_mm", "up", "ortho", "fov_deg", "zoom"}:
        raise store._bad("camera", "Supply both camera points, up, projection, field of view and zoom.")
    zoom = supplied["zoom"]
    eye, at = camera.get("eye_mm"), camera.get("target_mm")
    if (
        eye is None
        or at is None
        or not 1e-10 < math.dist(eye, at) < 1e12
        or any(abs(v) > 1e12 for v in eye + at)
        or camera["up"] != [0, 0, 1]
        or camera["fov_deg"] != 30
        or not store._number(zoom)
        or not 1e-10 < zoom < 1e10
        or (not camera["ortho"] and zoom != 1)
    ):
        raise store._bad("camera", "Use the viewer's Z-up camera at a nonzero distance and positive scale.")
    camera["zoom"] = zoom
    flags = values["flags"]
    if (
        not isinstance(flags, dict)
        or set(flags) - {"box"} != _BOOL | {"level", "axis"}
        or not all(type(flags[k]) is bool for k in _BOOL)
        or flags["axis"] not in ("x", "y", "z")
        or not store._number(flags["level"])
        or not 0 <= flags["level"] <= 1
    ):
        raise store._bad("flags", "Use display switches, a section axis and position from zero to one.")
    if "box" in flags:
        box = flags["box"]
        if (
            not flags["section"]
            or not isinstance(box, list)
            or len(box) != 6
            or not all(store._number(v) and 0 <= v <= 1 for v in box)
            or any(box[i] >= box[3 + i] for i in range(3))
        ):
            raise store._bad("box", "Supply six ordered fractional section limits.")
    explode = values["explode"]
    if not store._number(explode) or not 0 <= explode <= 1:
        raise store._bad("explode", "Use the explosion fraction between zero and one.")
    hidden = values["hidden"]
    if not isinstance(hidden, list) or not all(isinstance(part, str) for part in hidden):
        raise store._bad("hidden", "List the hidden assembly parts.")
    if hidden or explode:
        if context["kind"] != "asm":
            raise store._bad("hidden", "Only assemblies have hidden parts and exploded spacing.")
        asm = ws.load_object(context["hash"])
        if set(hidden) - asm.parts.keys() or not asm.parts.keys() - set(hidden):
            raise store._bad("hidden", "Leave at least one named component visible.")
    # Keep optional display settings outside the legacy flags. Earlier readers
    # can open these records without accepting extra section or camera fields.
    saved = {**context, "label": label, "flags": flags, "hidden": sorted(set(hidden)), "explode": explode}
    if "appearance" in values:
        look = values["appearance"]
        if (
            not isinstance(look, dict)
            or set(look) != {"mode", "angle", "stripes", "ambient"}
            or look["mode"] not in ("cad", "studio", "zebra")
            or type(look["angle"]) is not int
            or not -180 <= look["angle"] <= 180
            or type(look["stripes"]) is not int
            or not 3 <= look["stripes"] <= 24
            or type(look["ambient"]) is not bool
        ):
            raise store._bad(
                "appearance",
                "Choose CAD, studio or zebra, an angle from -180 to 180, 3 to 24 bands and an ambient switch.",
            )
        saved["appearance"] = dict(look)
    return saved


def change(ws: Workspace, action: str, values: dict, *, base_rev: int) -> dict:
    ws.ensure()
    with ws.lock():
        data, source = _load(ws)
        store._check_revision("views", data, base_rev)
        entries = data["views"]
        folder = _folder(ws)
        if action == "save":
            if len(entries) >= _MAX_VIEWS:
                raise CadError("E_TOO_LARGE", "100 saved views in this workspace.", "Remove an unused saved view.")
            row = _validated(ws, values)
            row.update(cadforai_view_bookmark=1, folder=folder, id="view:" + secrets.token_hex(8))
            row["sig"] = link.sign(row)
            entries.append(row)
        elif action == "delete" and set(values) == {"id"}:
            match = next((r for r in entries if r["id"] == values["id"] and _local(r, folder)), None)
            if match is None:
                raise CadError(
                    "E_REF_NOT_FOUND", "Saved view unavailable.", "Reload the list and choose a verified view."
                )
            entries.remove(match)
        else:
            raise store._bad("action", "Choose save or delete.")
        data["rev"] += 1
        if len(json.dumps(data, ensure_ascii=True, allow_nan=False)) > _MAX_BYTES:
            raise CadError("E_TOO_LARGE", "The saved views exceed 1 MiB.", "Remove views with long part lists.")
        store._write(ws, "views", data, source)
        return _public(ws, data)
