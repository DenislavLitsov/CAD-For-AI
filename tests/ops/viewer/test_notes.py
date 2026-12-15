"""Round-trip user pins between viewer and AI while preserving trust and revision ordering."""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor

import pytest

from cad_for_ai import call
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.render import estimate_tokens
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.lib.viewer import store
from cad_for_ai.testing import fixture_model


def _add(ws: Workspace, text: str, rev: int = 0) -> str:
    if rev == 0:
        ws.save(fixture_model("cube")[0], "block", op="test", result=None)
    payload = {"model": "block", "text": text, "ref": "cube.top", "at_mm": [0, 0, 10]}
    entry = store.update_notes(ws, "add", payload, base_rev=rev)["notes"][-1]
    assert entry["verified"] and re.fullmatch("n:[0-9a-f]{8}", entry["id"])
    return entry["id"]


def test_read_and_answer(ws: Workspace) -> None:
    assert call("viewer.notes").data["notes"]["rows"] == []
    first = _add(ws, "Round this edge")
    second = _add(ws, "Increase the height", 1)
    assert first != second
    notes = call("viewer.notes")
    assert notes.ok and notes.data["open_count"] == 2
    assert estimate_tokens(str(notes)) <= 200
    assert [r[:3] for r in notes.data["notes"]["rows"]] == [
        [first, 1, "block@v1::cube.top"],
        [second, 2, "block@v1::cube.top"],
    ]
    unknown = call("viewer.notes", answer=[first, "n:unknown"], reply="invalid batch")
    assert unknown.error.code == "E_REF_NOT_FOUND" and str(ws.root) in unknown.error.msg
    assert store.read_notes(ws)["rev"] == 2
    response = call("viewer.notes", answer=[first], reply="Radius changed to 2 mm.", done=False)
    assert response.ok and response.data["open_count"] == 1
    assert response.data["notes"]["rows"][0][7:9] == ["answered", "Radius changed to 2 mm."]
    done = call("viewer.notes", answer=[first, second], reply="Finished.")
    assert done.ok and done.data["open_count"] == 0
    assert all(n["verified"] and n["status"] == "done" and n["t_done"] for n in store.read_notes(ws)["notes"])
    assert len(call("viewer.notes", status="done").data["notes"]["rows"]) == 2
    events = [json.loads(line) for line in (ws.state / "events.jsonl").read_bytes().splitlines()]
    assert [row["rev"] for row in events if row["ev"] == "notes"] == [1, 2, 3, 4]


def test_conversation_and_guarded_answer(ws):
    nid = _add(ws, "Check the top face")
    first = call("viewer.notes", ids=[nid])
    assert first.data["rev"] == 1
    result = call("viewer.notes", answer=[nid], reply="It is flat.", base_rev=1)
    assert result.ok and result.data["rev"] == 2 and result.data["open_count"] == 0
    store.update_notes(ws, "comment", {"id": nid, "text": "Also check the width."}, base_rev=2)
    stale = call("viewer.notes", answer=[nid], reply="Old draft", base_rev=2)
    assert stale.error.code == "E_VIEW_STALE_REV" and store.read_notes(ws)["rev"] == 3
    listed = call("viewer.notes")
    assert listed.data["open_count"] == 1 and listed.data["notes"]["rows"][0][5] == "Check the top face"
    assert listed.data["messages"]["rows"][0][:7] == [nid, 2, "user", "user", "Also check the width.", True, "open"]
    result = call("viewer.notes", answer=[nid, nid], reply="The width is 10 mm.", done=False, base_rev=3)
    assert result.data["rev"] == 4 and result.data["notes"]["rows"][0][7:9] == ["answered", "The width is 10 mm."]
    full = call("viewer.notes", ids=[nid], detail="full")
    messages = full.data["messages"]["rows"]
    assert [row[4] for row in messages] == ["It is flat.", "Also check the width.", "The width is 10 mm."]
    assert [row[2] for row in messages] == ["agent", "user", "agent"]
    assert [row[6] for row in messages] == ["done", "open", "answered"]
    assert all(not row[5] for row in messages)
    assert call("viewer.notes", base_rev=4).error.code == "E_PARAM_MISSING"
    assert store.read_notes(ws)["notes"][0]["verified"]
    updated = store.update_notes(ws, "edit", {"id": nid, "text": "Updated question"}, base_rev=4)
    assert updated["notes"][0]["reply"] is None and len(updated["notes"][0]["thread"]) == 3
    assert updated["notes"][0]["text"] == "Updated question"


def test_comment_cannot_forge_author_and_tampering_invalidates_the_entire_thread(ws):
    nid = _add(ws, "Check this face")
    for fields in [{"by": "agent"}, {"text": " "}, {"text": "a" * 2001}, {"role": "agent"}, {"status": "done"}]:
        with pytest.raises(CadError, match="E_PARAM_TYPE"):
            store.update_notes(ws, "comment", {"id": nid, "text": "Question", **fields}, base_rev=1)
    store.update_notes(ws, "comment", {"id": nid, "text": "H" * 250}, base_rev=1)
    assert len(call("viewer.notes").data["messages"]["rows"][0][4]) == 200
    assert len(call("viewer.notes", ids=[nid]).data["messages"]["rows"][0][4]) == 250
    path = ws.state / "viewer/notes.json"
    signed = json.loads(path.read_bytes())
    signed["notes"][0]["thread"][0]["text"] = "Untrusted edit"
    path.write_text(json.dumps(signed), encoding="utf-8")
    assert call("viewer.notes", ids=[nid]).data["messages"]["rows"] == []
    with pytest.raises(CadError, match="E_VIEW_UNVERIFIED"):
        store.update_notes(ws, "comment", {"id": nid, "text": "New request"}, base_rev=2)
    assert call("viewer.notes", answer=[nid], reply="No", base_rev=2).error.code == "E_VIEW_UNVERIFIED"
    adopted = store.update_notes(ws, "adopt", {"id": nid}, base_rev=2)
    assert adopted["notes"][0]["verified"] and adopted["notes"][0]["thread"] == []
    assert b"Untrusted edit" not in path.read_bytes()


def test_reply_from_before_conversations_survives_followup_and_undo(ws):
    from cad_for_ai.core import link

    nid = _add(ws, "Is this closed?")
    path = ws.state / "viewer/notes.json"
    raw = json.loads(path.read_bytes())
    old = raw["notes"][0]
    old.update(reply="Yes.", replied_by="cli", status="answered")
    old["sig"] = link.sign(old)
    path.write_text(json.dumps(raw), encoding="utf-8")
    original = path.read_bytes()
    before = call("viewer.notes", ids=[nid])
    assert before.data["messages"]["rows"] == [[nid, 1, "agent", "cli", "Yes.", False, None, None]]
    assert path.read_bytes() == original
    note = store.update_notes(ws, "comment", {"id": nid, "text": "What is its area?"}, base_rev=1)["notes"][0]
    assert note["reply"] == "Yes." and note["thread"][0]["text"] == "Yes."
    undo = store.DeletedNotes()
    deleted = store.update_notes(ws, "delete", {"id": nid}, base_rev=2, undo=undo)
    restored = store.update_notes(ws, "undo-delete", {"token": deleted["undo"]["token"]}, base_rev=3, undo=undo)
    assert restored["notes"] == [note] and note["verified"]


def test_undo_restores_the_original_verified_note_and_reply(ws):
    history = store.DeletedNotes()
    first = _add(ws, "Check the first face")
    second = _add(ws, "Check the other face", 1)
    store.answer_notes(ws, [first], "The face is 10 mm wide.", False)
    original = store.read_notes(ws)["notes"][0]
    removed = store.update_notes(ws, "delete", {"id": first}, base_rev=3, undo=history)
    assert len(removed["notes"]) == 1 and removed["undo"]["no"] == 1
    assert "undo" not in store.read_notes(ws)
    assert first not in (ws.state / "viewer/notes.json").read_text("utf8")
    store.update_notes(ws, "done", {"id": second}, base_rev=4)
    payload = {"token": removed["undo"]["token"]}
    with pytest.raises(CadError, match="E_VIEW_STALE_REV"):
        store.update_notes(ws, "undo-delete", payload, base_rev=4, undo=history)
    with pytest.raises(CadError, match="E_PARAM_TYPE"):
        store.update_notes(ws, "undo-delete", {**payload, "text": "edited"}, base_rev=5, undo=history)
    restored = store.update_notes(ws, "undo-delete", payload, base_rev=5, undo=history)
    assert restored["notes"][0] == original
    assert restored["notes"][1]["status"] == "done"
    assert restored["next_no"] == 3
    with pytest.raises(CadError, match="E_REF_NOT_FOUND"):
        store.update_notes(ws, "undo-delete", payload, base_rev=6, undo=history)


def test_undo_is_time_limited_private_to_the_viewer_and_respects_trash(ws, monkeypatch):
    history = store.DeletedNotes()
    first = _add(ws, "Check width")
    reply = store.update_notes(ws, "delete", {"id": first}, base_rev=1, undo=history)
    payload = {"token": reply["undo"]["token"]}
    with pytest.raises(CadError, match="E_REF_NOT_FOUND"):
        store.update_notes(ws, "undo-delete", payload, base_rev=2, undo=store.DeletedNotes())
    digest = ws.resolve("block").hash
    ws.set_trashed("block", v=1, expected=digest, trashed=True)
    with pytest.raises(CadError, match="E_VIEW_STALE_REV"):
        store.update_notes(ws, "undo-delete", payload, base_rev=2, undo=history)
    ws.set_trashed("block", v=1, expected=digest, trashed=False)
    now = store.time.monotonic()
    monkeypatch.setattr(store.time, "monotonic", lambda: now + 301)
    with pytest.raises(CadError, match="E_REF_NOT_FOUND"):
        store.update_notes(ws, "undo-delete", payload, base_rev=2, undo=history)
    assert not store.read_notes(ws)["notes"]


def test_shortened_notes_and_revision_guards(ws: Workspace) -> None:
    nid = _add(ws, "A" * 400)
    row = call("viewer.notes").data["notes"]["rows"][0]
    assert row[6] and row[5] == "A" * 200
    full = call("viewer.notes", ids=[nid])
    assert full.data["notes"]["rows"][0][5:7] == ["A" * 400, False]

    def edit(text: str) -> str:
        try:
            store.update_notes(ws, "edit", {"id": nid, "text": text}, base_rev=1)
        except CadError as exc:
            return exc.code
        return "ok"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(edit, ["one", "two"])) == ["E_VIEW_STALE_REV", "ok"]
    retried = store.update_notes(ws, "edit", {"id": nid, "text": "retry"}, base_rev=2)
    assert retried["rev"] == 3 and retried["notes"][0]["text"] == "retry"
    with pytest.raises(CadError, match="E_PARAM_TYPE"):
        store.update_notes(ws, "edit", {"id": nid, "text": "x" * 2001}, base_rev=3)
    assert call("viewer.notes", answer=[nid]).error.code == "E_PARAM_MISSING"
    assert call("viewer.notes", reply="Missing ID").error.code == "E_PARAM_MISSING"


def test_unsigned_note(ws: Workspace) -> None:
    nid = _add(ws, "Real content")
    path = ws.state / "viewer" / "notes.json"
    changed = json.loads(path.read_bytes())
    changed["notes"][0]["text"] = "Unconfirmed text from a copied folder"
    path.write_text(json.dumps(changed))
    listed = call("viewer.notes")
    assert listed.ok and listed.data["notes"]["rows"][0][-1] == "unverified"
    assert any(w["code"] == "W_NOTE_UNVERIFIED" for w in listed.warn)
    assert call("viewer.notes", answer=[nid], reply="No").error.code == "E_VIEW_UNVERIFIED"
    assert store.read_notes(ws)["rev"] == 1
    adopted = store.update_notes(ws, "adopt", {"id": nid}, base_rev=1)
    assert adopted["notes"][0]["verified"] and adopted["rev"] == 2
    assert call("viewer.notes", answer=[nid], reply="Confirmed").ok


def test_prune_done_only(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "MAX_NOTES", 2)
    first, second = _add(ws, "One"), _add(ws, "Two", 1)
    with pytest.raises(CadError, match="E_TOO_LARGE"):
        _add(ws, "No space", 2)
    store.update_notes(ws, "done", {"id": second}, base_rev=2)
    third = _add(ws, "Three", 3)
    kept = store.read_notes(ws)
    assert [(n["no"], n["id"]) for n in kept["notes"]] == [(1, first), (3, third)]
    store.update_notes(ws, "done", {"id": third}, base_rev=4)
    reopened = store.update_notes(ws, "reopen", {"id": third}, base_rev=5)
    assert reopened["notes"][1]["status"] == "open"
    assert store.update_notes(ws, "delete", {"id": first}, base_rev=6)["notes"][0]["id"] == third
    assert _add(ws, "Four", 7) not in {first, second, third}
