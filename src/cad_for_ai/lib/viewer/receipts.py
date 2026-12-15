"""Local retrieval receipts tied to an operation call and a signed viewer document.

An event records which rows the operation fetched. It does not assert that a person
read them or that an AI acted on them. Never copy text, geometry or a project path
into the event log.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from cad_for_ai.core import link
from cad_for_ai.core.workspace import Workspace


def _bound(root: Path, event: dict) -> dict:
    # Bind to this project without publishing its path or trusting imported logs.
    return {**event, "receipt_root": os.path.normcase(os.path.realpath(root))}


def valid_receipt(root: Path, event: dict) -> bool:
    """Only locally emitted receipts in this workspace may reach the viewer."""
    return (
        event.get("ev") == "receipt"
        and "receipt_root" not in event
        and event.get("kind") in ("notes", "selection")
        and link.verify(_bound(root, event))
    )


def _emit(ws: Workspace, record: dict, rev: int, kind: str, **fields: object) -> None:
    event = {
        "ev": "receipt",
        "kind": kind,
        "by": link.actor(),
        "t": round(time.time(), 3),
        "call": link.call_id.get(),
        "name": record["model"],
        "v": record["v"],
        "hash": record["hash"],
        "rev": rev,
        **fields,
    }
    event["sig"] = link.sign(_bound(ws.root, event))
    ws.append_event(event)


def _matches(names: dict, item: dict) -> bool:
    return item.get("verified") is True and any(
        entry["v"] == item["v"] and entry["hash"] == item["hash"] for entry in names.get(item["model"], ())
    )


def selection_read(ws: Workspace, saved: dict, shown: int) -> None:
    """Do not acknowledge cleared, imported, removed or mismatched picks."""
    try:
        if not saved.get("active") or not link.call_id.get() or not _matches(ws.names(), saved):
            return
        # A multi-model pick only pins a hash for the primary model.
        if any((row["model"], row["v"]) != (saved["model"], saved["v"]) for row in saved["items"][:shown]):
            return
        _emit(ws, saved, saved["rev"], "selection", shown=shown, total=len(saved["items"]))
    except Exception as exc:  # noqa: BLE001 - optional activity may never break a read
        link.report_once("viewer selection receipt", exc)


def notes_read(ws: Workspace, rev: int, records: list[dict], shortened: set[str]) -> None:
    """Acknowledge only the filtered rows and distinguish excerpts from full notes."""
    try:
        if not records or not link.call_id.get() or not 0 < rev < 2**53:
            return
        names = ws.names()
        groups: dict[tuple[str, int], list[dict]] = {}
        for note in records:
            if _matches(names, note) and 0 < note["no"] < 2**53:
                groups.setdefault((note["model"], note["v"]), []).append(note)
        for group in groups.values():
            # Keep each line under 4096 bytes even with 128 non-BMP client characters.
            for start in range(0, len(group), 32):
                batch = group[start : start + 32]
                pins = [[n["id"], n["no"], n["id"] in shortened] for n in batch]
                _emit(ws, batch[0], rev, "notes", pins=pins)
    except Exception as exc:  # noqa: BLE001 - e.g. unwritable project or event log
        link.report_once("viewer notes receipt", exc)
