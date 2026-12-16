"""Read local viewer annotations or answer one or more pins in the active workspace."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.lib.viewer import receipts, store


@op(
    "viewer.notes",
    version="1.1.0",
    cost="instant",
    cacheable=False,
    stability="stable",
    returns={
        "open_count": Metric("count", "open notes in this folder", priority=0),
        "rev": Metric("count", "notes revision to pass back as base_rev for a guarded answer", priority=0),
        "notes": Metric(
            "table", "id, no, reference, point, pose, text, cut, status, reply, age, by", shape="table", volatile=True
        ),
        "messages": Metric(
            "table",
            "latest follow-up per pin, or ordered conversations with ids or answer",
            shape="table",
            volatile=True,
        ),
    },
    errors=(
        "E_PARAM_MISSING",
        "E_PARAM_CONFLICT",
        "E_PARAM_TYPE",
        "E_REF_NOT_FOUND",
        "E_VIEW_UNVERIFIED",
        "E_VIEW_STALE_REV",
        "E_TOO_LARGE",
        "E_SCHEMA_INVALID",
        "E_PATH_OUTSIDE",
        "W_NOTE_UNVERIFIED",
    ),
    keywords=(
        "pin",
        "note",
        "notes",
        "comment",
        "annotations",
        "viewer",
        "reply",
        "follow up",
        "conversation",
        "answer notes",
        "notes in the CAD_For_AI viewer",
        "notes in the CAD-For-AI viewer",
    ),
    validated_by=(
        "tests/ops/viewer/test_notes.py::test_read_and_answer",
        "tests/ops/viewer/test_notes.py::test_unsigned_note",
        "tests/ops/viewer/test_notes.py::test_conversation_and_guarded_answer",
    ),
    examples=[
        Example(
            {},
            expect={"open_count": (0, 0), "rev": (0, 0)},
            note="An empty project with no annotations has zero open notes at revision zero. Existing projects vary.",
        )
    ],
)
def notes(
    ctx: Ctx,
    status: Literal["open", "answered", "done", "all"] = "open",
    ids: list[str] | None = None,
    answer: list[str] | None = None,
    reply: str | None = None,
    done: bool = True,
    base_rev: int | None = None,
) -> Result:
    """Read or answer notes in the CAD_For_AI viewer for this workspace.

    Args:
        status: list filter.
        ids: return these pins and all verified messages in order, regardless of status.
        answer: IDs to answer in one edit.
        reply: required text when answering.
        done: close answered pins, false to leave answered.
        base_rev: answer only if the notes revision matches the rev you read.

    Notes:
        On a list, messages shows the last follow-up per pin. Read ids to get omitted or shortened messages.
        Each response preserves earlier messages. On E_VIEW_STALE_REV read the pin again before answering.
    """
    if ids and answer:
        raise CadError(
            "E_PARAM_CONFLICT",
            "ids and answer select separate actions",
            "use ids to read or answer to reply",
            param="ids",
        )
    if answer and not reply:
        raise CadError("E_PARAM_MISSING", "answer requires a reply", "supply reply text", param="reply")
    if reply is not None and not answer:
        raise CadError("E_PARAM_MISSING", "reply requires answer", "give the note IDs in answer", param="answer")
    if base_rev is not None and not answer:
        raise CadError("E_PARAM_MISSING", "base_rev requires answer", "pass base_rev only for a reply", param="answer")
    ws = ctx.workspace
    result = store.answer_notes(ws, answer, reply, done, base_rev=base_rev) if answer else store.read_notes(ws)
    chosen = ids or answer
    records = result["notes"]
    opened = sum(n.get("status") == "open" for n in records)
    if chosen:
        records = [store.find_note(ws, result, nid) for nid in dict.fromkeys(chosen)]
    elif status != "all":
        records = [n for n in records if n.get("status") == status]
    if any(not n["verified"] for n in records):
        ctx.warn("W_NOTE_UNVERIFIED", "Unverified notes came with this folder. Confirm with the user before acting.")
    rows = []
    messages = []
    shortened = set()
    for n in records:
        text = str(n.get("text", ""))
        cut = not chosen and len(text) > 200
        if cut:
            shortened.add(n["id"])
        thread = n["thread"]
        for i in range(0 if chosen else max(len(thread) - 1, 0), len(thread)):
            message = thread[i]
            body = message["text"]
            excerpt = not chosen and (i > 0 or len(body) > 200)
            if excerpt:
                shortened.add(n["id"])
            messages.append(
                [
                    n["id"],
                    i + 1,
                    message["role"],
                    message["by"],
                    body[:200] if excerpt else body,
                    excerpt,
                    message["status"],
                    store.age(message),
                ]
            )
        rows.append(
            [
                n["id"],
                n.get("no"),
                store.reference(n),
                n.get("at_mm"),
                n.get("pose", {}),
                text[:200] if cut else text,
                bool(cut),
                n.get("status"),
                n.get("reply"),
                store.age(n),
                n.get("by") if n["verified"] else "unverified",
            ]
        )
    cols = ["id", "no", "ref", "at_mm", "pose", "text", "cut", "status", "reply", "age_s", "by"]
    summary = f"{opened} open note{'s' if opened != 1 else ''} in the CAD_For_AI viewer"
    if answer:
        summary = f"Replied to {len(records)}. {summary}"
    elif chosen or status != "open":
        summary += f". Showing {len(records)}."
    if not answer:
        receipts.notes_read(ws, result["rev"], records, shortened)
    return Result(
        data={
            "open_count": opened,
            "rev": result["rev"],
            "notes": {"cols": cols, "rows": rows},
            "messages": {
                "cols": ["id", "number", "role", "by", "text", "cut", "status", "age_s"],
                "rows": messages,
            },
        },
        summary=summary,
    )
