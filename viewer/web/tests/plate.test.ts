import { test } from "node:test";
import assert from "node:assert/strict";
import {
  arrange,
  asManual,
  instances,
  manualFallback,
  newPlateHistory,
  opened,
  recordEdit,
  stale,
  stepHistory,
  unsavedPlate,
  validDraft,
  type Draft,
  type Checked,
  type Position,
} from "../src/plate/layout.ts";

const pin = { model: "foot", v: 1, expected: "abcd" };
function data(): Draft {
  return {
    items: instances(pin, ["base", "lid"]),
    bed_mm: [180, 250, 240],
    gap_mm: 5,
    edge_mm: 2.5,
    rotate: true,
  };
}
test("plate history preserves unsaved names and clears redo after a new edit", () => {
  const first = data();
  const changed = { ...first, gap_mm: 6 };
  const opening = newPlateHistory();
  assert.equal(stepHistory(opening, first), undefined);
  assert.equal(stepHistory(opening, first, true), undefined);
  const history = recordEdit(opening, first);
  assert.equal(unsavedPlate(opening, "a", "a"), false);
  assert.equal(unsavedPlate(history, "a", "a"), true);
  const undone = stepHistory(history, changed)!;
  assert.deepEqual(undone.draft, first);
  assert.equal(unsavedPlate(undone.history, "a", "a"), false);
  assert.equal(unsavedPlate(undone.history, "a", "b"), true);
  const redone = stepHistory(undone.history, first, true)!;
  assert.deepEqual(redone.draft, changed);
  assert.equal(unsavedPlate(redone.history, "a", "a"), true);
  const branch = recordEdit(undone.history, first);
  assert.equal(stepHistory(branch, { ...first, gap_mm: 7 }, true), undefined);
  assert.equal(undone.history.future.length, 1);
});

test("plate history warns after the opening layout falls outside its undo limit", () => {
  for (const count of [50, 51, 125]) {
    let history = newPlateHistory();
    let draft = data();
    for (let i = 0; i < count; i++) {
      history = recordEdit(history, draft);
      draft = { ...draft, gap_mm: draft.gap_mm + 1 };
    }
    assert.equal(history.past.length, 50);
    for (let i = 0; i < 50; i++) ({ draft, history } = stepHistory(history, draft)!);
    assert.equal(stepHistory(history, draft), undefined);
    assert.equal(draft.gap_mm, data().gap_mm + count - 50);
    assert.equal(unsavedPlate(history, "plate", "plate"), count > 50);
    const changed = recordEdit(history, draft);
    const back = stepHistory(changed, { ...draft, edge_mm: 9 })!;
    assert.equal(unsavedPlate(back.history, "plate", "plate"), count > 50);
  }
});

test("instance names are distinct and never use unsafe source names", () => {
  const items = instances(pin, ["a-b", "a_b", "a_b_2", "a_b", "3d", "a".repeat(75), "a".repeat(75)]);
  assert.equal(new Set(items.map((i) => i.id)).size, items.length);
  assert.ok(items.every((item) => /^[a-z][a-z0-9_]{0,63}$/.test(item.id)));
  assert.equal(instances(pin, ["a_b"], items)[0].id, "a_b_4");
  assert.deepEqual(instances(pin, []), [{ id: "foot", source: pin }]);
});
test("manual corrections keep the other part on the bed and never reapply face rotation", () => {
  const draft = data();
  draft.items[0].face = "top";
  const layout: Checked = {
    ...draft,
    ready: true,
    hash: "test",
    min_gap_mm: 10,
    min_edge_mm: 5,
    issues: [],
    items: {
      base: { at_mm: [20, 40], rotate_deg: [180, 0, 45] } as Position,
      lid: { at_mm: [80, 100], rotate_deg: [0, 0, 0] } as Position,
    },
  };
  const edited = asManual(draft, layout);
  assert.deepEqual(edited.items[0], {
    id: "base",
    source: pin,
    part: "base",
    at_mm: [20, 40],
    rotate_deg: [180, 0, 45],
  });
  assert.deepEqual(edited.items[1].at_mm, [80, 100]);
  assert.equal(draft.items[0].face, "top");
  assert.deepEqual(opened(pin, layout), edited);
  const automatic = arrange(edited);
  assert.equal(automatic.items[0].at_mm, undefined);
  assert.deepEqual(manualFallback(automatic).items[1].at_mm, [90, 125]);
});
test("empty numeric edits and unavailable inputs block publication", () => {
  const draft = data();
  assert.equal(validDraft(draft), true);
  assert.equal(stale(draft, [])?.id, "base");
  const models = [
    { name: "foot", kind: "asm", versions: [{ v: 1, hash: "abcd", kind: "asm", op: "asm.create", time: 0 }] },
  ];
  assert.equal(stale(draft, models), undefined);
  models[0].versions[0].hash = "0123";
  assert.ok(stale(draft, models));
  assert.equal(validDraft({ ...draft, gap_mm: NaN }), false);
  draft.items[0].at_mm = [1, Infinity];
  assert.equal(validDraft(draft), false);
});
