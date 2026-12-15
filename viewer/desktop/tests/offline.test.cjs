const test = require("node:test");
const assert = require("node:assert/strict");
const { writeFileSync, readFileSync, existsSync, mkdirSync } = require("node:fs");
const { join, basename } = require("node:path");
const { layout, options } = require("../scripts/package.cjs");
const { projectArgs, restartDelay } = require("../out/main/engine");
const { isViewImage, downloadFormat } = require("../out/main/security");
const { engineFileError } = require("../out/main/diagnostics");
const { paths, readKit, inspectKit, pythonHint, changeEngine } = require("../out/main/offline");

const { fixture, sha } = require("./kit.cjs");

test("installer plans use native formats and never request an automatic installation", () => {
  for (const arch of ["x64", "arm64"]) {
    for (const [os, expected] of [
      ["win32", ["exe"]],
      ["darwin", ["dmg", "zip"]],
      ["linux", ["deb", "AppImage"]],
    ]) {
      const built = layout(os, arch, true);
      assert.deepEqual(
        built.artifacts.map((path) => basename(path).split(".").pop()),
        expected,
      );
      assert.equal(built.archive, built.artifacts[0]);
      assert.notEqual(built.folder, layout(os, arch).folder);
    }
  }
  const opts = options(true);
  assert.equal(opts.publish, "never");
  for (const key of ["perMachine", "allowElevation", "runAfterFinish", "deleteAppDataOnUninstall", "packElevateHelper"])
    assert.equal(opts.config.nsis[key], false, key);
});

test("project commands preserve spaces, reject paths as names and pass only signed-history identifiers", () => {
  assert.deepEqual(projectArgs(process.execPath), ["--", process.execPath]);
  assert.deepEqual(projectArgs({ sample: true }), ["--sample"]);
  assert.deepEqual(projectArgs({ create: "  Gear 4 & 6  " }), ["--new=Gear 4 & 6"]);
  assert.deepEqual(projectArgs({ create: "--sample" }), ["--new=--sample"]);
  assert.deepEqual(projectArgs({ recent: "a".repeat(32) }), ["--open-recent", "a".repeat(32)]);
  for (const value of [
    "relative",
    "",
    null,
    { recent: "--sample" },
    { sample: false },
    { create: 42 },
    ...["", ".", "..", "a/b", "a\\b", "NUL", "lpt1.a", "test.", "a\0b", "a".repeat(81)].map((create) => ({ create })),
  ])
    assert.throws(() => projectArgs(value), { code: "E_PROJECT_OPEN" });
});

test("restarts back off and expire within a rolling minute, with a specific policy refusal", () => {
  const exits = [];
  assert.deepEqual(
    [0, 500, 1500, 3500, 60500, 125000].map((t) => restartDelay(exits, t)),
    [500, 1000, 2000, undefined, 1000, 500],
  );
  assert.equal(engineFileError({ errno: -4551 }).code, "E_ENGINE_BLOCKED");
  assert.equal(engineFileError({ errno: 577 }).code, "E_ENGINE_BLOCKED");
});

test("view images require the expected name, type and viewer origin", () => {
  const origin = "http://127.0.0.1:32100";
  const url = "blob:" + origin + "/00677da1-946f-4fb9-8619-90975249abbe";
  const filename = "cad-view.png";
  const mime = "image/png";
  assert.ok(isViewImage(url, origin, filename, mime));
  for (const args of [
    [url, null, filename, mime],
    [url, origin + "0", filename, mime],
    [url, origin, "x.exe", mime],
    [url, origin, filename, "text/html"],
    [url + "?x", origin, filename, mime],
    [origin + "/image", origin, filename, mime],
  ])
    assert.ok(!isViewImage(...args));
});

test("CAD downloads require a generated local blob, approved extension and matching content type", () => {
  const origin = "http://127.0.0.1:32100";
  const blob = "blob:" + origin + "/00677da1-946f-4fb9-8619-90975249abbe";
  for (const [file, type, extension] of [
    ["cad-view.png", "image/png", "png"],
    ["cad-gearbox-v2-lid.stl", "model/stl", "stl"],
    ["cad-plate-v1.3mf", "model/3mf", "3mf"],
    ["cad-example-preview.gcode", "application/octet-stream", "gcode"],
  ]) {
    assert.equal(downloadFormat(blob, origin, file, type)?.extension, extension);
    for (const name of ["../" + file, "cad-..\\file.stl", file + ".exe", "cad-.stl", "cad-file.gcode", "untrusted.stl"])
      assert.equal(downloadFormat(blob, origin, name, type), undefined);
    assert.equal(downloadFormat(blob, origin, file, "text/html"), undefined);
    assert.equal(downloadFormat(blob, origin + "0", file, type), undefined);
    assert.equal(downloadFormat(origin + "/" + file, origin, file, type), undefined);
  }
});

test("offline setup checks a trusted manifest, host and one matching launcher and engine wheel", (t) => {
  const { folder, write, base } = fixture(t);
  const digest = write();
  assert.deepEqual(readKit(folder, digest.toUpperCase()), base);
  const invalid = { code: "E_SETUP_MANIFEST" };
  assert.throws(() => readKit(folder, sha("wrong")), invalid);
  assert.throws(() => readKit(folder, ""), invalid);
  for (const extra of [{ platform: "other" }, { arch: "other" }, { python: "2.7" }])
    assert.throws(() => readKit(folder, write(extra)), { code: "E_SETUP_PLATFORM" });
  for (const extra of [
    { version: "../escape" },
    { version: "0.1.0" },
    { launcher: "custom.whl" },
    { wheels: [] },
    { wheels: [...base.wheels, ...base.wheels] },
    ...[{ file: "../another.whl" }, { file: "C:evil.whl" }, { size: 0 }, { sha256: "abc" }].map((field) => ({
      wheels: [...base.wheels, { ...base.wheels[0], file: "other.whl", ...field }],
    })),
  ])
    assert.throws(() => readKit(folder, write(extra)), invalid);
});

test("read-only requirements check measures disk needs and rejects additional or changed wheels", async (t) => {
  const { folder, write, data, base, engine } = fixture(t);
  const checksum = write();
  const stages = [];
  const info = await inspectKit(data, folder, checksum, (text) => stages.push(text));
  assert.equal(info.wheels, 2);
  assert.equal(info.version, base.version);
  assert.equal(info.python, base.python);
  assert.equal(info.launcher, "new");
  assert.equal(info.total, engine.length + base.launcher.length);
  assert.equal(info.required, info.total + 2 * 1024 ** 3);
  assert.match(stages.at(-1), /100%$/);
  assert.ok(!existsSync(paths(data).root));
  writeFileSync(join(folder, engine), "x".repeat(engine.length));
  await assert.rejects(inspectKit(data, folder, checksum), { code: "E_SETUP_MANIFEST" });
  writeFileSync(join(folder, engine), engine);
  writeFileSync(join(folder, "extra.whl"), "extra");
  await assert.rejects(inspectKit(data, folder, checksum), { code: "E_SETUP_MANIFEST" });
  assert.ok(!existsSync(paths(data).root));
});

test("Python file chooser only suggests matching conventional local installs", (t) => {
  const { data } = fixture(t);
  const folder = join(data, "Programs", "Python", "Python314");
  mkdirSync(folder, { recursive: true });
  const interpreter = join(folder, "python.exe");
  writeFileSync(interpreter, "does not execute");
  assert.equal(pythonHint("3.14", { PATH: folder }), undefined);
  assert.equal(pythonHint("3.13", { LOCALAPPDATA: data }), undefined);
  assert.equal(pythonHint("../", { LOCALAPPDATA: data }), undefined);
  assert.equal(pythonHint("3.14", { LOCALAPPDATA: data }), process.platform === "win32" ? interpreter : undefined);
});

test("a modified package or failed recovery never changes the pairing or bootstraps Python", async (t) => {
  const { folder, write, engine, data } = fixture(t);
  const install = { folder, checksum: write(), python: process.execPath };
  const pairing = join(data, "engine.json");
  writeFileSync(pairing, "existing");
  writeFileSync(join(folder, engine), "x".repeat(engine.length));
  await assert.rejects(changeEngine(data, install), { code: "E_SETUP_MANIFEST" });
  assert.ok(!existsSync(paths(data).launcher));
  await assert.rejects(changeEngine(data, null), { code: "E_SETUP_LAUNCHER" });
  assert.equal(readFileSync(pairing, "utf8"), "existing");
});

test("changed manager binaries block rollback before any process starts", async (t) => {
  const { data } = fixture(t);
  const files = paths(data);
  mkdirSync(join(files.manager, ".."), { recursive: true });
  writeFileSync(files.manager, "changed");
  writeFileSync(files.command, "stable");
  writeFileSync(
    files.receipt,
    JSON.stringify({ manager: sha("original"), command: sha("stable"), wheel: sha("wheel") }),
  );
  await assert.rejects(changeEngine(data, null), { code: "E_SETUP_LAUNCHER" });
  assert.ok(!existsSync(join(data, "engine.json")));
});
