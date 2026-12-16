const test = require("node:test");
const assert = require("node:assert/strict");
const { command, launchURL, environment } = require("../out/main/engine");
const { allowed, starting, failed } = require("../out/main/security");
const { checkSize, checkModules } = require("../scripts/package.cjs");
const { diagnostic, mcpCheckError } = require("../out/main/diagnostics");
const { windowSize } = require("../out/main/windowSize");

test("the packaged module list must match the main process and preload sources", () => {
  const { readdirSync } = require("node:fs");
  const { join } = require("node:path");
  const sources = readdirSync(join(__dirname, "../src"), { recursive: true });
  checkModules();
  checkModules([...sources, "ambient.d.ts"]);
  assert.throws(() => checkModules([...sources, "main/new-feature.ts"]), /module list/);
  assert.throws(() => checkModules(sources.filter((name) => !name.endsWith("windowSize.ts"))), /module list/);
});

test("both desktop windows fit small work areas before the native frame is added", () => {
  for (const view of ["projects", "model"]) {
    for (const [width, height] of [[640, 480], [744, 560], [1024, 640], [1280, 720], [1920, 1080]]) {
      const size = windowSize(view, { width, height });
      assert.ok(size.minWidth > 0 && size.minWidth <= size.width);
      assert.ok(size.minHeight > 0 && size.minHeight <= size.height);
      assert.ok(size.width + 32 <= width && size.height + 80 <= height);
      assert.ok(size.minHeight + 44 < height);
      assert.ok(Object.values(size).every(Number.isInteger));
    }
  }
});

test("the preferred size is preserved on roomy displays and invalid metrics do not yield a zero window", () => {
  for (const area of [{ width: 2560, height: 1440 }, { width: 0, height: NaN }]) {
    const model = windowSize("model", area);
    const home = windowSize("projects", area);
    assert.deepEqual([model.width, model.height], [1400, 900]);
    assert.deepEqual([home.width, home.height], [990, 735]);
  }
});

test("MCP repair advice distinguishes a broken SDK and never copies engine error text", () => {
  const data = {
    ok: false,
    step: "dependencies",
    dependency: "import_failed",
    error: { code: "E_DEP_MISSING", msg: "private details" },
  };
  const problem = (code, stdout) => diagnostic(mcpCheckError({ code, stdout }));
  const failed = problem(4, JSON.stringify(data));
  assert.equal(failed.code, "E_CLIENT_MCP_LOAD");
  assert.match(failed.fix, /Repair/);
  assert.ok(!JSON.stringify(failed).includes("private details"));
  for (const stdout of [undefined, "{", JSON.stringify({ ...data, step: "tools" }), "private details"])
    assert.equal(problem(4, stdout).code, "E_CLIENT_MCP_MISSING");
  assert.equal(problem(6, JSON.stringify(data)).code, "E_ENGINE_TIMEOUT");
  assert.equal(problem(5, JSON.stringify(data)).code, "E_CLIENT_TEST");
});

const origin = "http://127.0.0.1:53212";
const link = origin + "/?t=" + "a".repeat(43);

test("the Windows installer budget applies to the installer, independently of the offline runtime", () => {
  checkSize(150_000_000, true);
  checkSize(150_000_001, false);
  assert.throws(() => checkSize(150_000_001, true), /150 MB/);
  for (const bad of [NaN, Infinity, -1, 0, 1024 * 1024]) {
    assert.throws(() => checkSize(bad, true));
    assert.throws(() => checkSize(bad, false));
  }
});

test("only exact per-window HTTP origins and the two static shell pages pass", () => {
  for (const url of [link, origin + "/api/v1/session", origin + "/assets/index.js"]) {
    assert.equal(allowed(url, origin), true);
    assert.equal(allowed(url, null), false);
  }
  for (const url of [starting, failed]) assert.equal(allowed(url, null), true);
  for (const url of [
    "https://127.0.0.1:53212/",
    "http://127.0.0.1:53213/",
    "http://localhost:53212/",
    "http://user@127.0.0.1:53212/",
    "http://127.0.0.1:53212@example.org/",
    "file:///tmp/model",
    "javascript:void(0)",
    "blob:" + origin + "/foo",
    "data:text/html,test",
    "cadforai://shell/starting?next=file",
    "cadforai://shell/other",
    "malformed",
  ])
    assert.equal(allowed(url, origin), false, url);
});

test("startup rejects incompatible or ambiguous engine destinations without revealing codes", () => {
  const valid = { protocol: 1, port: 53212, url: link };
  assert.equal(launchURL(JSON.stringify(valid)).href, link);
  for (const invalid of [
    { protocol: 2 },
    { port: 65536 },
    { port: "53212" },
    { port: 43212 },
    { url: link + "&other=a" },
    { url: link.replace("127.0.0.1", "example.org") },
    { url: link.replace("http:", "file:") },
    { url: link + "#fragment" },
    { url: origin + "/?t=abc" },
  ])
    assert.throws(() => launchURL(JSON.stringify({ ...valid, ...invalid })), {
      message: "Invalid CAD engine startup record",
    });
  assert.throws(() => launchURL('{"url":"' + link), { message: "Invalid CAD engine startup record" });
});

test("the viewer passes only explicit portable slicer overrides to the engine", () => {
  const clean = environment({
    CADFORAI_VIEWER_ORCA_EXE: "/apps/OrcaSlicer",
    CADFORAI_VIEWER_PRUSA_EXE: "/apps/PrusaSlicer",
    CADFORAI_VIEWER_ORCA_ARGS: "--load=project",
    CADFORAI_VIEWER_OTHER_EXE: "/apps/unsafe",
  });
  assert.equal(clean.CADFORAI_VIEWER_ORCA_EXE, "/apps/OrcaSlicer");
  assert.equal(clean.CADFORAI_VIEWER_PRUSA_EXE, "/apps/PrusaSlicer");
  assert.equal(clean.CADFORAI_VIEWER_ORCA_ARGS, undefined);
  assert.equal(clean.CADFORAI_VIEWER_OTHER_EXE, undefined);
});

test("launch is independent of the model directory and strips ambient code loading settings", () => {
  assert.throws(() => command({ CADFORAI_COMMAND: "cadforai" }));
  assert.equal(command({ CADFORAI_COMMAND: process.execPath }), process.execPath);
  const clean = environment({
    HOME: "/test",
    PYTHONPATH: ".",
    PYTHONHOME: "unsafe",
    NODE_OPTIONS: "unsafe",
    CADFORAI_PLUGIN_PATH: "project",
    CADFORAI_ALLOW_PLUGINS: "1",
    CADFORAI_ALLOW_SCRIPTS: "1",
    CADFORAI_WORKSPACE: "unrelated",
    ELECTRON_RUN_AS_NODE: "1",
  });
  assert.equal(clean.HOME, "/test");
  assert.equal(clean.CADFORAI_ALLOW_SCRIPTS, "0");
  assert.equal(clean.CADFORAI_ALLOW_PLUGINS, "0");
  for (const key of [
    "CADFORAI_PLUGIN_PATH",
    "CADFORAI_WORKSPACE",
    "PYTHONHOME",
    "PYTHONPATH",
    "NODE_OPTIONS",
    "ELECTRON_RUN_AS_NODE",
  ]) {
    assert.equal(clean[key], undefined);
  }
});
