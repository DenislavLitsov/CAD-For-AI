"""Short-lived, folder-bound callouts from an agent to a human. Never modify a selection."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import stat
import time
from pathlib import Path
from typing import Any

from cad_for_ai.core import link
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.refs import parse_model_ref, split_model
from cad_for_ai.core.workspace import ModelHandle, Workspace, atomic_write, read_bytes, read_record

TTL_S = 300
_ID = re.compile(r"[0-9a-f]{24}")
_RESULT = re.compile(r"r:[a-f0-9]{8,64}")
_PIN = re.compile(r"[a-z][a-z0-9_-]{0,63}@v[1-9][0-9]*")


def _folder(ws: Workspace) -> str:
    # Bind the signature to this project without embedding an absolute path in it.
    return hashlib.sha256(os.fsencode(os.path.normcase(str(ws.root.resolve())))).hexdigest()


def _local(path: Path) -> Path:
    if path.resolve() != path.absolute():
        raise CadError("E_PATH_OUTSIDE", "Viewer records cannot be links.", "Use the project's own records.")
    return path


def _record(ws: Workspace) -> Path:
    return _local(ws.state / "viewer" / "focus.json")


def _report(ws: Workspace, rid: str) -> tuple[dict, str]:
    if not _RESULT.fullmatch(rid):
        raise CadError("E_REF_SYNTAX", "Expected a complete result ID.", "Use r:ID without a field.", param="result")
    path = _local(ws.result_path(rid))
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise ValueError
        if info.st_size > 16 * 1024**2:
            raise CadError("E_TOO_LARGE", "The report exceeds 16 MiB.", "Point to a named face instead.")
        raw = read_bytes(path)
        report = json.loads(raw)
        if not isinstance(report, dict) or report.get("id") != rid or report.get("ok") is not True:
            raise ValueError
    except (ValueError, RecursionError, OSError) as exc:
        raise CadError(
            "E_REF_NOT_FOUND", "Report unavailable.", "Use a successful result from this workspace.", param="result"
        ) from exc
    return report, hashlib.sha256(raw).hexdigest()


def _finding(full: dict, letter: str) -> dict:
    if not re.fullmatch(r"[A-Z]{1,8}", letter):
        raise CadError("E_PARAM_TYPE", "Invalid finding letter.", "Use A, B, ... or AA.", param="finding")
    number = 0
    for c in letter:
        number = number * 26 + ord(c) - ord("A") + 1
    rows = full.get("findings")
    if not isinstance(rows, list) or number > len(rows) or not isinstance(rows[number - 1], dict):
        raise CadError("E_REF_NOT_FOUND", "No such finding.", "Check the letters in the saved report.", param="finding")
    return rows[number - 1]


def _pin(ws: Workspace, value: str) -> ModelHandle:
    if parse_model_ref(value).kind != "name":
        raise CadError("E_REF_SYNTAX", "Expected a saved model.", "Use name@vN or name@vN::face.", param="target")
    handle = ws.resolve(value)
    if handle.version is None or handle.name in ws.trashed_names() or not ws.has_object(handle.hash):
        raise CadError("E_REF_STALE", "Model unavailable.", "Restore it or specify a saved revision.")
    if handle.kind == "toolpath":
        raise CadError("E_KERNEL_MISMATCH", "No 3D toolpath display.", "Use the model that was sliced.")
    return handle


def _point(value: Any) -> list[float]:
    if (
        not isinstance(value, (tuple, list))
        or len(value) != 3
        or not all(type(v) in (float, int) and abs(v) < math.inf for v in value)
    ):
        raise CadError("E_PARAM_TYPE", "Invalid point.", "Use three finite coordinates in mm.")
    return list(value)


def _target(ctx: Ctx, model: str, selector: str, pose: dict) -> dict:
    """Resolve selectors now, so a callout contains only a single canonical entity or point."""
    picked = ctx.entities(f"{model}::{selector}", one=True, pose=pose)
    if picked.kind == "point":
        return {"at_mm": _point(picked.geometry["at_mm"])}
    if picked.kind == "part":
        return {"ref": picked.names[0]}
    if picked.kind not in ("face", "edge", "vertex"):
        raise CadError(
            "E_PARAM_TYPE", "Unsupported target.", "Use a face, edge, vertex, part or point.", param="target"
        )
    ref = (picked.qual + "/" if picked.qual else "") + picked.names[0]
    if len(ref) > 512 or any(ord(c) < 32 for c in ref):
        raise CadError("E_PARAM_TYPE", "Invalid entity name.", "Use a local feature with a short name.")
    record: dict = {"ref": ref}
    if picked.kind == "edge" and hasattr(picked.model, "edge_props"):
        at = picked.model.edge_props(picked.ids[0]).midpoint_mm
    elif picked.kind == "vertex" and hasattr(picked.model, "vertex_point"):
        at = picked.model.vertex_point(picked.ids[0])
    else:
        return record
    if picked.frame is not None:
        at = (picked.frame @ [*at, 1])[:3].tolist()
    return {**record, "at_mm": _point(list(at))}


def dimension(full: dict) -> tuple[str, dict] | None:
    """Extract a drawable distance from a result in one pinned coordinate system.

    The label is measured from the reported points. A lower bound, a cross-model
    result or an incomplete point pair cannot supply a dimension in this view.
    """
    if str(full.get("op", "")).partition("@")[0] != "measure.distance" or full.get("ok") is not True:
        return None
    inputs, data = full.get("inputs"), full.get("data")
    if not isinstance(inputs, dict) or not isinstance(data, dict):
        return None
    revisions = set()
    for key in ("a", "b"):
        value = inputs.get(key)
        if not isinstance(value, str) or len(value) > 2048:
            return None
        qualifier, local, _ = split_model(value)
        if qualifier is None and local.startswith("point(") and local.endswith(")"):
            continue
        name = qualifier if qualifier is not None else local
        if not _PIN.fullmatch(name):
            return None
        revisions.add(name)
    if len(revisions) != 1 or full.get("method") == "estimate":
        return None
    try:
        first = _point(data.get("point_a_mm"))
        second = _point(data.get("point_b_mm"))
        number = data.get("distance_mm")
        if type(number) not in (int, float) or not math.isfinite(number) or number < 0:
            return None
        if not math.isclose(math.dist(first, second), number, abs_tol=1e-7, rel_tol=1e-7):
            return None
        # Leave headroom for camera transforms in single-precision WebGL buffers.
        if any(abs(x) > 1e30 for x in first + second):
            return None
    except (CadError, ValueError, TypeError, OverflowError):
        return None
    mode = inputs.get("mode", "min")
    if mode not in ("min", "max"):
        return None
    measure = {"a_mm": first, "b_mm": second, "distance_mm": number, "mode": mode}
    error = full.get("accuracy")
    tolerance = error.get("abs_mm") if isinstance(error, dict) else None
    if type(tolerance) in (float, int) and 0 <= tolerance < math.inf:
        measure["abs_mm"] = tolerance
    return revisions.pop(), measure


def _from_report(ws: Workspace, result: str, finding: str | None) -> tuple[str, dict, dict]:
    full, digest = _report(ws, result)
    inputs = full.get("inputs")
    data = full.get("data") or {}
    if not isinstance(inputs, dict) or not isinstance(data, dict):
        raise CadError("E_SCHEMA_INVALID", "Invalid report.", "Run the check again.")
    pinned = inputs.get("model") or inputs.get("asm")
    measured = dimension(full)
    if measured is not None:
        pinned = measured[0]
    elif str(full.get("op", "")).partition("@")[0] == "measure.distance":
        raise CadError(
            "E_REF_STALE",
            "The distance needs two measured endpoints in one saved revision.",
            "Run measure.distance on two features of the same pinned model without a search limit.",
        )
    if not isinstance(pinned, str) or not _PIN.fullmatch(pinned):
        raise CadError("E_REF_STALE", "The report has no pinned model.", "Run the check on a saved model revision.")
    pose = data.get("at_pose", inputs.get("pose", {})) or {}
    info: dict = {"result": result, "report_hash": digest}
    if measured is not None:
        info["dimension"] = measured[1]
    if finding is not None:
        row = _finding(full, finding)
        info["finding"] = finding
        if row.get("at") is not None:
            info["at_mm"] = _point(row["at"])
        ref = row.get("ref")
        if isinstance(ref, str) and ref:
            qualifier, local, _ = split_model(ref)
            if qualifier and qualifier not in (pinned, pinned.split("@")[0]):
                raise CadError("E_REF_STALE", "Finding belongs to another model.", "Use the matching report.")
            if len(local) <= 512 and not any(ord(c) < 32 for c in local):
                info["ref"] = local
    return pinned, pose, info


def publish(
    ctx: Ctx, target: str, result: str | None, finding: str | None, text: str, pose: dict, view_id: str | None = None
) -> str:
    """Publish a validated, versioned callout and return the pinned model reference."""
    ws = ctx.workspace
    view = None
    if view_id is not None:
        from cad_for_ai.lib.viewer.views import lookup

        if target or result or finding is not None or pose:
            raise CadError(
                "E_PARAM_CONFLICT",
                "The saved view supplies its model and pose.",
                "Use only view_id and optional text for a saved view.",
            )
        view = lookup(ws, view_id)
        target = f"{view['model']}@v{view['v']}"
        pose = view["pose"]
    if len(text) > 2000 or len(target) > 1024:
        raise CadError("E_TOO_LARGE", "Callout too long.", "Limit text to 2000 characters and target to 1024.")
    if finding is not None and not result:
        raise CadError("E_PARAM_MISSING", "A finding needs a result.", "Pass the report ID in result.", param="result")
    model, selector, _ = split_model(target)
    if model is not None and not selector:
        raise CadError("E_REF_SYNTAX", "Missing target after ::.", "Give one feature or omit ::.", param="target")
    if model is None:
        model, selector = target, ""
    extra: dict = {}
    if view is not None:
        extra["view"] = view
    if result:
        if pose or (selector and finding is not None):
            raise CadError(
                "E_PARAM_CONFLICT",
                "The report supplies its pose and finding.",
                "Omit pose and choose either a finding or an entity.",
            )
        pinned, pose, extra = _from_report(ws, result, finding)
        if selector and "dimension" in extra:
            raise CadError(
                "E_PARAM_CONFLICT",
                "The distance already defines both endpoints.",
                "Use the result ID alone or with its model revision.",
            )
        if model and str(_pin(ws, model)) != pinned:
            raise CadError(
                "E_REF_STALE", "The report belongs to a different revision.", "Use the report's pinned model."
            )
        model = pinned
    if not model:
        raise CadError(
            "E_PARAM_MISSING", "A callout needs a target.", "Specify a saved model or report.", param="target"
        )
    handle = _pin(ws, model)
    pinned = str(handle)
    if not isinstance(pose, dict) or not all(
        isinstance(k, str) and type(v) in (str, int, float) for k, v in pose.items()
    ):
        raise CadError("E_PARAM_TYPE", "Invalid report pose.", "Use free joint positions.")
    if pose:
        if handle.kind != "asm":
            raise CadError("E_PARAM_CONFLICT", "A pose needs an assembly.", "Omit pose or target an assembly.")
        rig = ctx.load(pinned)
        values = rig.joint_values(pose)
        pose = {k: values[k] for k in pose}
    if selector:
        extra.update(_target(ctx, pinned, selector, pose))
    now = time.time()
    item = {
        "cadforai_focus": 1,
        "id": secrets.token_hex(12),
        "folder": _folder(ws),
        "model": handle.name,
        "v": handle.version,
        "hash": handle.hash,
        "pose": pose,
        "text": text.strip(),
        "expires": now + TTL_S,
        **extra,
    }
    with ws.lock():
        if _pin(ws, pinned).hash != handle.hash:
            raise CadError("E_REF_STALE", "The revision changed.", "Review the new revision first.")
        item["sig"] = link.sign(item)
        raw = json.dumps(item, ensure_ascii=True, allow_nan=False).encode("ascii")
        if len(raw) > 65536:
            raise CadError("E_TOO_LARGE", "The callout exceeds 64 KiB.", "Use fewer hidden parts or a shorter message.")
        atomic_write(_record(ws), raw)
        ws.append_event({"ev": "focus", "id": item["id"]})
    return pinned


def current(ws: Workspace) -> dict | None:
    """Ignore expired, moved, changed or unverifiable callouts without blocking the project."""
    try:
        path = _record(ws)
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
            return None
        item = read_record(path)
        if not isinstance(item, dict) or item.get("cadforai_focus") != 1 or not link.verify(item):
            return None
        if item["folder"] != _folder(ws) or not 0 < item["expires"] - time.time() <= TTL_S:
            return None
        if _pin(ws, f"{item['model']}@v{item['v']}").hash != item["hash"]:
            return None
        if "result" in item and _report(ws, item["result"])[1] != item["report_hash"]:
            return None
        if "view" in item:
            from cad_for_ai.lib.viewer.views import lookup

            if lookup(ws, item["view"]["id"]) != item["view"]:
                return None
        return {
            key: value for key, value in item.items() if key not in {"cadforai_focus", "folder", "sig", "report_hash"}
        }
    except (OSError, CadError, ValueError, KeyError, TypeError, RuntimeError, OverflowError):
        return None


def dismiss(ws: Workspace, event_id: str) -> dict:
    """A delayed click must not remove a newer request from a different agent."""
    if not isinstance(event_id, str) or not _ID.fullmatch(event_id):
        raise ValueError("Choose the current callout.")

    class Replaced(Exception):
        pass

    def still_current() -> None:
        ws._check_location()
        item = current(ws)
        if item is None or item["id"] != event_id:
            raise Replaced

    with ws.lock():
        try:
            still_current()
            atomic_write(_record(ws), b"{}", before_replace=still_current)
        except Replaced:
            return {"dismissed": False}
        ws.append_event({"ev": "focus", "id": event_id})
        return {"dismissed": True}
