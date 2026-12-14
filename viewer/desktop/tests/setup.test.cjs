const test = require("node:test");
const assert = require("node:assert/strict");
const { mkdtempSync, writeFileSync, readFileSync, rmSync, chmodSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { createHash } = require("node:crypto");
const { expectedName, pair, selected } = require("../out/main/setup");
const { layout } = require("../scripts/package.cjs");

test("portable layouts follow the host platform and require a supported architecture", () => {
  for (const os of ["win32", "linux", "darwin"]) {
    for (const arch of ["x64", "arm64"]) {
      const result = layout(os, arch);
      assert.ok(result.archive.endsWith(arch + (os === "linux" ? ".tar.gz" : ".zip")));
      assert.ok(result.binary.includes(os === "linux" ? "cad-for-ai" : "CAD for AI"));
    }
  }
  assert.throws(() => layout("win32", "ia32"));
  assert.throws(() => layout("unknown", "x64"));
});

test("pairing refuses changed launchers, malformed metadata and missing installed engines", async (t) => {
  const dir = mkdtempSync(join(tmpdir(), "cad-pair-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const settings = join(dir, "engine.json");
  assert.throws(() => selected(dir, false, {}));
  const file = join(dir, expectedName);
  writeFileSync(file, "test");
  chmodSync(file, 0o700);
  const sha256 = createHash("sha256").update("test").digest("hex");
  const original = JSON.stringify({ cadforai: 1, executable: file, sha256 });
  writeFileSync(settings, original);
  assert.equal(selected(dir, false, {}), file);
  await assert.rejects(pair(dir, "relative/" + expectedName));
  await assert.rejects(pair(dir, process.execPath));
  assert.equal(readFileSync(settings, "utf8"), original);
  writeFileSync(file, "changed");
  assert.throws(() => selected(dir, false, {}), /changed/);
  writeFileSync(settings, "not JSON");
  assert.throws(() => selected(dir, false, {}));
  assert.equal(selected(dir, false, { CADFORAI_COMMAND: process.execPath }), process.execPath);
});
