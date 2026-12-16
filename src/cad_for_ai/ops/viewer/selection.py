"""Retrieve a human pick at a pinned model version and assembly pose."""

from __future__ import annotations

from typing import Annotated, Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Range
from cad_for_ai.lib.viewer import presence, receipts, store


def _properties(ctx: Ctx, item: dict, pose: dict) -> tuple[str | None, float | None, float | None]:
    location = store.reference(item)
    if not location or not item.get("ref") or item.get("kind") not in ("face", "edge", "vertex", "part"):
        return None, None, None
    try:
        version = ctx.workspace.resolve(item["model"])
        if version.version != item["v"]:
            try:
                ctx.entities(f"{version}::{item['ref']}", one=True, pose=pose)
            except CadError:
                ctx.warn(
                    "W_REF_UNSTABLE", f"{location} no longer resolves on {version}. Ask the user to select it again."
                )
        sel = ctx.entities(location, one=True, pose=pose)
        if sel.kind == "face" and sel.model.kind in ("mesh", "brep"):
            face = sel.model.face_props(sel.ids[0])
            return face.type, face.radius_mm, face.area_mm2
        if sel.kind == "edge" and sel.model.kind == "brep":
            edge = sel.model.edge_props(sel.ids[0])
            return edge.type, edge.radius_mm, None
        return sel.kind, None, None
    except CadError:
        ctx.warn("W_REF_UNSTABLE", f"{location} could not be resolved. Ask the user to select it again.")
        return None, None, None


@op(
    "viewer.selection",
    version="1.0.0",
    cost="instant",
    cacheable=False,
    stability="stable",
    returns={
        "model": Metric("ref", "model version at pick time", priority=0),
        "active": Metric("bool", "still selected", priority=0),
        "age_s": Metric("s", "time since the selection changed", volatile=True),
        "viewer": Metric("enum", "open, closed or elsewhere", volatile=True),
        "latest": Metric("bool", "selection uses current model version"),
        "verified": Metric("bool", "signed by this local user"),
        "pose": Metric("factor", "free joints at pick time", shape="map"),
        "via": Metric("enum", "hosted for hosted selections"),
        "items": Metric("table", "kind, pinned ref, type, radius, area, point", shape="table"),
    },
    errors=(
        "E_PARAM_RANGE",
        "E_SCHEMA_INVALID",
        "E_PATH_OUTSIDE",
        "W_NOTE_UNVERIFIED",
        "W_REF_UNSTABLE",
        "W_VIEWER_ELSEWHERE",
    ),
    keywords=(
        "selection",
        "selected",
        "clicked",
        "picked",
        "pointed",
        "highlighted",
        "this face",
        "selected in the CAD_For_AI viewer",
        "selected in the CAD-For-AI viewer",
    ),
    validated_by=(
        "tests/ops/viewer/test_selection.py::test_selection_and_clear",
        "tests/ops/viewer/test_selection.py::test_signed_pose",
    ),
    examples=[
        Example(
            {},
            expect={"active": (False, 0), "verified": (False, 0), "latest": (False, 0)},
            note="In a fresh workspace no face is selected. Never infer a human choice from this state.",
        )
    ],
)
def selection(ctx: Ctx, max_items: Annotated[int, Range(ge=1, le=200)] = 20) -> Result:
    """Read what the user selected in the CAD_For_AI viewer at the saved pose.

    Args:
        max_items: maximum items to return.

    Notes:
        Confirm unverified picks with the user. Cleared picks retain the last items.
    """
    ws = ctx.workspace
    saved = store.read_selection(ws)
    state, other = presence.status(ws)
    if other:
        ctx.warn("W_VIEWER_ELSEWHERE", f"The CAD_For_AI viewer shows {other}. Confirm the folder before editing.")
    verified = saved["verified"]
    model = store.model_ref(saved)
    active = bool(saved["active"]) if "active" in saved else False
    pose = saved.get("pose", {}) if verified else {}
    if saved["rev"] and not verified:
        ctx.warn("W_NOTE_UNVERIFIED", "Selection came with this folder. Confirm with the user before acting.")
    latest = False
    if model and verified:
        try:
            current = ws.resolve(saved["model"])
            latest = current.version == saved["v"] and current.hash == saved["hash"]
            if ws.resolve(model).hash != saved["hash"]:
                ctx.warn(
                    "W_REF_UNSTABLE", "The saved selection no longer matches this model. Ask the user to pick again."
                )
                verified = False
        except CadError:
            ctx.warn("W_REF_UNSTABLE", "The selected version is unavailable. Ask the user to pick again.")
    items = saved["items"]
    rows: list[list[Any]] = []
    for item in items[:max_items]:
        kind = item.get("kind")
        ref = store.reference(item)
        typ = radius = area = None
        if kind == "finding":
            ref = f"{item.get('result')}/{item.get('letter')}"
            typ = item.get("code")
        elif verified:
            typ, radius, area = _properties(ctx, item, pose if store.model_ref(item) == model else {})
        rows.append([kind, ref, typ, radius, area, item.get("at_mm")])
    data = {
        "model": model,
        "active": active,
        "age_s": store.age(saved),
        "viewer": state,
        "latest": latest,
        "verified": verified,
        "pose": pose,
        "via": saved.get("via"),
        "items": {"cols": ["kind", "ref", "type", "r_mm", "area_mm2", "at_mm"], "rows": rows},
    }
    if model is None:
        summary = "Nothing is selected in the CAD_For_AI viewer for this folder"
    elif not active:
        summary = f"Selection cleared. Last pick on {model} had {len(items)} items."
    else:
        summary = f"{model} selected in the CAD_For_AI viewer"
        if items:
            summary = f"{len(items)} items on {summary}" if len(items) > 1 else f"1 {items[0].get('kind')} on {summary}"
        if len(items) > max_items:
            summary += f". Showing first {max_items}."
    if verified and active:
        receipts.selection_read(ws, saved, len(rows))
    return Result(data=data, summary=summary)
