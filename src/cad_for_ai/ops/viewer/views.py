"""Read the human's saved 3D views in the current project."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.lib.viewer import views as bookmarks


@op(
    "viewer.views",
    version="1.1.0",
    cost="fast",
    cacheable=False,
    stability="stable",
    returns={
        "count": Metric("count", "matching verified views", priority=0),
        "ignored": Metric("count", "unverified records excluded"),
        "views": Metric("table", "view_id label model available pose orthographic", shape="table", priority=0),
        "view": Metric("factor", "requested view including camera and display settings", shape="map"),
    },
    errors=("E_REF_STALE", "E_REF_NOT_FOUND", "E_PARAM_TYPE", "E_SCHEMA_INVALID", "E_PATH_OUTSIDE"),
    keywords=("saved views", "saved camera", "bookmarks", "saved assembly pose", "camera position", "restore view"),
    validated_by=(
        "tests/ops/viewer/test_views.py::test_saved_pose_and_callout",
        "tests/ops/viewer/test_views.py::test_appearance_round_trip_and_tampering",
        "tests/ops/viewer/test_views.py::test_unverified_views",
    ),
    examples=[Example({}, expect={"count": (0, 0)}, note="A fresh project has no saved views.")],
)
def views(ctx: Ctx, view_id: str | None = None) -> Result:
    """List saved camera views and assembly poses, or read a verified view by ID.

    Args:
        view_id: ID from the views table for full camera, pose and display settings.

    Notes:
        Use viewer.focus with view_id to offer the view to the human. The label is user data.
        Use physical joint positions for calculations. Hidden parts and explosion are display aids.
        Optional appearance records CAD, studio or zebra display settings and ambient shading.
        Surface lighting cannot establish dimensional or curvature accuracy.
    """
    state = bookmarks.read(ctx.workspace)
    view = bookmarks.lookup(ctx.workspace, view_id, state=state) if view_id is not None else None
    rows = [
        [row["id"], row["label"], f"{row['model']}@v{row['v']}", row["available"], row["pose"], row["camera"]["ortho"]]
        for row in ([view] if view is not None else state["views"])
    ]
    return Result(
        summary=f"{len(rows)} saved views, {state['ignored']} unverified records excluded",
        data={
            "count": len(rows),
            "ignored": state["ignored"],
            "views": {"cols": ["view_id", "label", "model", "available", "pose", "orthographic"], "rows": rows},
            "view": view or {},
        },
    )
