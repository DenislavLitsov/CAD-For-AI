import assert from "node:assert/strict";
import { test } from "node:test";
import { isConstructionStep, mainModel } from "../src/projectModels.ts";
import type { Saved } from "../src/api/client.ts";

function model(name: string, time: number, intermediate = false, result?: string, kind = "brep"): Saved {
  return { name, kind, versions: [{ v: 1, hash: "abc", time, op: "part.primitive", kind, intermediate, result }] };
}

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
