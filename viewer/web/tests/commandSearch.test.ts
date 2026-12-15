import { test } from "node:test";
import assert from "node:assert/strict";
import { searchCommands } from "../src/commandSearch.ts";
test("commands prioritize exact names, normalize separators, require all words and never run during search", () => {
  const fail = () => assert.fail("search must never execute commands");
  const list = [
    { label: "Fit top view", group: "View", run: fail },
    { label: "Top view", group: "View", run: fail },
    { label: "pinion_mount", group: "Model", run: fail },
    { label: "Export STL or 3MF", words: "download", group: "File", run: fail },
  ];
  assert.deepEqual(searchCommands(list, "top VIEW"), [list[1], list[0]]);
  assert.deepEqual(searchCommands(list, "pinion-mount model"), [list[2]]);
  assert.deepEqual(searchCommands(list, "download 3mf"), [list[3]]);
  assert.deepEqual(searchCommands(list, "export nonexistent"), []);
  assert.equal(searchCommands(Array(80).fill(list[2]), "pin").length, 50);
});
