import assert from "node:assert/strict";
import { test } from "node:test";
import { isConstructionStep, mainModel, trackRevision } from "../src/projectModels.ts";
import type { Saved } from "../src/api/client.ts";

function model(name: string, time: number, intermediate = false, result?: string, kind = "brep"): Saved {
  return {
    name,
    kind,
    versions: [{ v: 1, hash: "abc", time, op: "part.primitive", kind, intermediate, result }],
  };
}

test("reading a delayed revision never clears a newer or unrelated save", () => {
  const first = trackRevision(new Map(), "case", 1);
  const second = trackRevision(trackRevision(first, "lid", 1), "case", 2);
  assert.equal(first.get("case"), 1);
  assert.equal(trackRevision(second, "case", 1, true), second);
  assert.equal(trackRevision(second, "case", 1), second);
  assert.deepEqual(trackRevision(second, "case", 2, true), new Map([["lid", 1]]));
  assert.deepEqual(trackRevision(second, "lid"), new Map([["case", 2]]));
  assert.equal(trackRevision(second, "case", Infinity), second);
  let many = second;
  for (let i = 1; i <= 300; i++) many = trackRevision(many, "part" + i, 1);
  assert.equal(many.size, 256);
  assert.equal(many.has("case"), false);
  assert.equal(many.get("part300"), 1);
});

test("automatic selection never opens an unfinished construction step", () => {
  const part = model("case_tmp_base", 12, true);
  assert.equal(isConstructionStep(part), true);
  assert.equal(mainModel([part]), undefined);
  const own = model("user_tmp_project", 8);
  assert.equal(mainModel([part, own]), own);
  assert.equal(isConstructionStep(own), false);
  part.versions.push({ ...own.versions[0], v: 2, time: 15 });
  assert.equal(mainModel([part, own]), part);
  assert.equal(isConstructionStep(part), false);
});

test("returning to a multi-output creation opens its assembly, while unrelated work stays first", () => {
  const caseModel = model("case", 9, false, "r:12121212", "asm");
  const lid = model("case-lid", 10, false, "r:12121212");
  const own = model("other", 11, false, "r:abcdef01");
  const output = [caseModel, lid];
  assert.equal(mainModel(output), caseModel);
  assert.deepEqual(output, [caseModel, lid]);
  assert.equal(mainModel([...output, own]), own);
});
