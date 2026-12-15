import { test } from "node:test";
import assert from "node:assert/strict";
import { ReceiptQueue, currentReads, receiptDetail } from "../src/receipts.ts";
import type { Snapshot, Selection, WorkspaceEvent } from "../src/api/client.ts";

const hash = "b".repeat(64);
const target = { model: "part", v: 1, hash, verified: true };
const pick: Selection = { kind: "face", ref: "cube.top", at_mm: [2, 3, 4] };
const pin = { ...target, id: "n:1234abcd", no: 3 };
const snapshot = {
  models: [{ name: "part", versions: [{ v: 1, hash }] }],
  selection: { ...target, active: true, rev: 7, items: [pick] },
  notes: { rev: 12, notes: [pin, { ...pin, id: "n:aabbccdd", no: 4 }] },
} as Snapshot;
const event = {
  ev: "receipt",
  call: "9-2",
  by: { client: "Reader" },
  name: "part",
  v: 1,
  hash,
  t: 1700000000,
  kind: "selection",
  rev: 7,
  shown: 1,
  total: 1,
};
const end = { ev: "end", call: "9-2", op: "viewer.selection", ok: true };

function read(queued: WorkspaceEvent = event, done: WorkspaceEvent = end) {
  const queue = new ReceiptQueue();
  assert.deepEqual(queue.accept(queued), []);
  return queue.accept(done);
}

test("require a successful matching call, discard on reset and reject malformed events", () => {
  assert.deepEqual(new ReceiptQueue().accept(end), []);
  assert.deepEqual(read(event, { ...end, ok: false }), []);
  assert.deepEqual(read(event, { ...end, op: "viewer.notes" }), []);
  assert.deepEqual(read(event, { ...end, call: "9-3" }), []);
  for (const bad of [{ shown: 2 }, { t: Infinity }, { hash: "a" }, { v: 1.5 }, { name: "@v3" }, { rev: 0 }])
    assert.deepEqual(read({ ...event, ...bad }), []);
  const queue = new ReceiptQueue();
  queue.accept(event);
  queue.accept({ ev: "reset" });
  assert.deepEqual(queue.accept(end), []);
});

test("receipts describe only the verified selected item and loaded revision", () => {
  const rows = read();
  assert.match(currentReads(rows, snapshot, "part@v1", pick).selection!, /Reader retrieved selection · part@v1/);
  assert.equal(currentReads(rows, snapshot, "part@v1").selection, undefined);
  assert.equal(currentReads(rows, snapshot, "part@v2", pick).selection, undefined);
  assert.equal(currentReads(rows, snapshot, "part@v1", { ...pick, ref: "cube.bottom" }).selection, undefined);
  for (const change of [{ verified: false }, { active: false }, { hash: "d".repeat(64) }, { rev: 8 }]) {
    const updated = { ...snapshot, selection: { ...snapshot.selection, ...change } };
    assert.equal(currentReads(rows, updated, "part@v1", pick).selection, undefined);
  }
  assert.equal(currentReads(rows, { ...snapshot, models: [] }, "part@v1", pick).selection, undefined);
});

test("filtered note receipts distinguish previews and full reads and clear on edit", () => {
  const notesEvent = { ...event, kind: "notes", rev: 12, pins: [[pin.id, pin.no, true]] };
  const notesEnd = { ...end, op: "viewer.notes@1" };
  const rows = read(notesEvent, notesEnd);
  const result = currentReads(rows, snapshot, "part@v1", pick);
  assert.match(receiptDetail(rows[0]), /#3 \(excerpt\)/);
  assert.equal(result.selection, undefined);
  assert.equal(result.noteLabels.size, 1);
  assert.match(result.noteLabels.get(pin.id)!, /Reader retrieved an excerpt/);
  const updated = { ...snapshot, notes: { ...snapshot.notes, rev: 13 } };
  assert.equal(currentReads(rows, updated, "part@v1").noteLabels.size, 0);
  const full = read({ ...notesEvent, pins: [[pin.id, pin.no, false]] } as WorkspaceEvent, notesEnd);
  assert.match(
    currentReads([...full, ...rows], snapshot, "part@v1").noteLabels.get(pin.id)!,
    /retrieved this note/,
  );
});
