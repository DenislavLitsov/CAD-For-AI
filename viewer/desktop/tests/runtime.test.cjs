const test = require("node:test");
const assert = require("node:assert/strict");
const { join } = require("node:path");
const { existsSync, mkdirSync, writeFileSync, readFileSync, linkSync, readdirSync } = require("node:fs");
const { validateRuntime, verifyRuntime } = require("../out/main/runtime");
const { inspectKit, readKit, paths } = require("../out/main/offline");
const { fixture, fakeRuntime, sha } = require("./kit.cjs");

const invalid = { code: "E_SETUP_MANIFEST" };
const hash = async (file) => sha(readFileSync(file));
const win = process.platform === "win32";

test("the optional interpreter must be complete, bounded and require no inherited paths", (t) => {
  const { folder, write } = fixture(t);
  const runtime = fakeRuntime(folder);
  const total = runtime.files.reduce((n, f) => n + f.size, 0);
  assert.equal(validateRuntime(runtime, "3.14"), total);
  for (const version of ["3.13.10", "3.14", "3.14.rc", "..", "3.14.10.2"])
    assert.throws(() => validateRuntime({ ...runtime, version }, "3.14"), invalid);
  for (const file of [
    "../danger.py",
    "Lib\\outside.py",
    "Lib/../bad.py",
    "Lib/sitecustomize.py",
    "Lib/site-packages/foo.py",
    "Lib/CON.txt",
    "Lib/more.pth",
    "Lib/os.PY",
    "Lib//lib.py",
    "Lib/file:stream",
    "python.exe",
    "other.exe",
  ]) {
    const row = { ...runtime.files[0], file };
    assert.throws(() => validateRuntime({ ...runtime, files: [...runtime.files, row] }, "3.14"), invalid);
  }
  for (const change of [{ size: -1 }, { size: 2 ** 31 }, { size: 1.5 }, { sha256: "0" }, { file: 123 }])
    assert.throws(
      () =>
        validateRuntime(
          { ...runtime, files: [{ ...runtime.files[0], ...change }, ...runtime.files.slice(1)] },
          "3.14",
        ),
      invalid,
    );
  assert.throws(() => validateRuntime({ ...runtime, files: runtime.files.slice(1) }, "3.14"), invalid);
  if (!win) assert.throws(() => readKit(folder, write({ runtime })), { code: "E_SETUP_PLATFORM" });
});

test("private interpreter inspection and staging check every file and preserve unrelated paths", async (t) => {
  const { folder, data, write } = fixture(t);
  const runtime = fakeRuntime(folder);
  const work = join(data, "scratch");
  const stages = [];
  mkdirSync(work);
  if (win) {
    const info = await inspectKit(data, folder, write({ runtime }));
    assert.equal(info.runtime, runtime.version);
    assert.ok(!existsSync(paths(data).root));
  }
  await verifyRuntime(folder, runtime, "3.14", hash, (s) => stages.push(s));
  assert.deepEqual(readdirSync(data), ["scratch"]);
  const exe = await verifyRuntime(folder, runtime, "3.14", hash, (s) => stages.push(s), work);
  assert.match(stages.at(-1), /100%$/);
  assert.ok(exe.startsWith(join(data, "python-")));
  assert.equal(sha(readFileSync(exe)), runtime.files[0].sha256);
  const source = join(folder, "python-runtime", "python.exe");
  writeFileSync(source, "X".repeat(runtime.files[0].size));
  await assert.rejects(
    verifyRuntime(folder, runtime, "3.14", hash, () => {}, work),
    invalid,
  );
  assert.equal(sha(readFileSync(exe)), runtime.files[0].sha256);
  assert.equal(readdirSync(data).filter((name) => name.startsWith("python-")).length, 1);
});

for (const kind of ["extra", "link", "mutation"])
  test("reject runtime payload with " + kind, async (t) => {
    const { folder, data } = fixture(t);
    const runtime = fakeRuntime(folder);
    const dir = join(folder, "python-runtime");
    if (kind === "extra") writeFileSync(join(dir, "shadow.py"), "");
    if (kind === "link") linkSync(join(dir, "python.exe"), join(data, "other"));
    if (kind === "mutation") writeFileSync(join(dir, "Lib/os.py"), "changed");
    await assert.rejects(
      verifyRuntime(folder, runtime, "3.14", hash, () => {}),
      invalid,
    );
  });
