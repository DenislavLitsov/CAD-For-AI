const test = require("node:test");
const assert = require("node:assert/strict");
const { mkdtempSync, writeFileSync, readFileSync, rmSync, chmodSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { createHash } = require("node:crypto");
const { expectedName, guidance, pair, selected } = require("../out/main/setup");
const { diagnostic, EngineError, engineFileError } = require("../out/main/diagnostics");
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
  assert.throws(() => selected(dir, false, {}), { code: "E_PAIR_MISSING" });
  assert.throws(() => selected(dir, false, { CADFORAI_COMMAND: dir }), { code: "E_ENGINE_OVERRIDE" });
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
  assert.throws(() => selected(dir, false, {}), { code: "E_PAIR_CHANGED" });
  rmSync(file);
  assert.throws(() => selected(dir, false, {}), { code: "E_ENGINE_MISSING" });
  writeFileSync(settings, "not JSON");
  assert.throws(() => selected(dir, false, {}), { code: "E_PAIR_INVALID" });
  assert.equal(selected(dir, false, { CADFORAI_COMMAND: process.execPath }), process.execPath);
});

test("first-run guidance covers ordinary and managed installations", () => {
  const prompt = guidance(new EngineError("E_PAIR_MISSING"));
  assert.ok(prompt.detail.includes(expectedName));
  assert.ok(prompt.detail.includes("desktop/launcher/venv/"));
  assert.match(prompt.detail, /temporary model/);
  assert.match(guidance(new EngineError("E_PAIR_CHANGED")).detail, /upgrade was intentional/);
});

test("app and project diagnostics discard raw paths and login codes", () => {
  const file = "/sensitive/project/test.stl";
  const link = "http://127.0.0.1:7654/?t=" + "secret".repeat(7);
  const err = Object.assign(Error(file + " " + link), { code: "EPERM" });
  assert.equal(diagnostic(err).code, "E_ENGINE_START");
  assert.equal(engineFileError(err).code, "E_ENGINE_ACCESS");
  assert.equal(engineFileError({ code: "ENOENT" }).code, "E_ENGINE_MISSING");
  for (const result of [diagnostic(err), guidance(err), diagnostic(engineFileError(err))]) {
    const text = JSON.stringify(result);
    assert.ok(!text.includes(file) && !text.includes(link) && !text.includes("secret"));
  }
});
