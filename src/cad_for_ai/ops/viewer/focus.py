"""Publish a local, opt-in point-back callout to the viewer."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Pose, ResultRef
from cad_for_ai.lib.viewer import focus as callouts
from cad_for_ai.lib.viewer import presence


@op(
    "viewer.focus",
    version="1.0.0",
    cost="fast",
    cacheable=False,
    stability="stable",
    returns={
        "shown": Metric("bool", "posted to an open viewer, without confirming a human saw it", volatile=True),
        "viewer": Metric("enum", "open, closed or elsewhere", volatile=True),
        "model": Metric("ref", "pinned model, null for a status check", priority=0),
        "queued": Metric("bool", "signed callout saved in this workspace", priority=0),
        "ttl_s": Metric("s", "lifetime of a callout"),
    },
    errors=(
        "E_REF_NOT_FOUND",
        "E_REF_AMBIGUOUS",
        "E_REF_STALE",
        "E_REF_SYNTAX",
        "E_PARAM_TYPE",
        "E_PARAM_MISSING",
        "E_PARAM_CONFLICT",
        "E_PARAM_UNKNOWN",
        "E_PARAM_RANGE",
        "E_KERNEL_MISMATCH",
        "E_SCHEMA_INVALID",
        "E_TOO_LARGE",
        "E_PATH_OUTSIDE",
        "W_VIEWER_ELSEWHERE",
    ),
    keywords=(
        "viewer callout",
        "focus",
        "point out a face",
        "highlight for user",
        "show a finding",
        "point back",
        "show in viewer",
        "show saved view",
        "show measured distance",
        "dimension endpoints",
    ),
    validated_by=(
        "tests/ops/viewer/test_focus.py::test_face_and_dismiss",
        "tests/ops/viewer/test_focus.py::test_report_finding",
        "tests/ops/viewer/test_focus.py::test_distance_callout_keeps_both_endpoints_on_the_measured_revision",
    ),
    examples=[
        Example(
            {}, expect={"ttl_s": (300, 0)}, note="Check the viewer and callout lifetime without publishing a request."
        )
    ],
)
def focus(
    ctx: Ctx,
    target: str = "",
    result: ResultRef | None = None,
    finding: str | None = None,
    text: str = "",
    pose: Pose | None = None,
    view_id: str | None = None,
) -> Result:
    """Show a pinned model, face, finding or measured distance in the local viewer.

    Args:
        target: saved model or entity such as bracket@v1::hole.wall[0].
        result: saved check or measure.distance r:ID. Uses the measured revision and pose.
        finding: report letter, starting at A.
        text: optional plain text, up to 2000 characters.
        pose: free joint positions for an assembly target without a report.
        view_id: a saved view from viewer.views, instead of a target, report or pose.

    Notes:
        No arguments checks status. Each request replaces the last and expires after five minutes.
        For a dimension, pass only the distance result and optional text. Both endpoints must
        share one saved model revision. Search bounds cannot be displayed as measurements.
        The user can choose Show or Dismiss. Camera following is opt-in and excludes reports.
        A request never replaces the human selection or confirms that the person saw it.
    """
    ws = ctx.workspace
    model = None
    if target or result or finding is not None or text or pose or view_id is not None:
        model = callouts.publish(ctx, target, result, finding, text, pose or {}, view_id)
    viewer, other = presence.status(ws)
    if other:
        ctx.warn("W_VIEWER_ELSEWHERE", "The viewer shows another folder. Check the workspace before continuing.")
    summary = f"Callout queued for {model} for 5 minutes" if model else "Viewer callouts expire after 5 minutes"
    return Result(
        summary=summary,
        data={
            "shown": bool(model and viewer == "open"),
            "viewer": viewer,
            "model": model,
            "queued": bool(model),
            "ttl_s": callouts.TTL_S,
        },
    )
