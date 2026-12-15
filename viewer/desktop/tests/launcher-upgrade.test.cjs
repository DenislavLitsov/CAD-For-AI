const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { join, dirname, basename } = require("node:path");
const { tmpdir } = require("node:os");
const { createHash } = require("node:crypto");
const child = require("node:child_process");
const setup = require("../out/main/setup");

// Keep the real file operations and pairing logic. Stand in only for Python, pip and the manager process.
const actual = child.execFile;
let execute;
child.execFile = (...args) => execute(...args);
const {
  changeEngine,
  paths,
  readKit,
  launcherReview,
  manifest,
  repairEngine,
  olderEngines,
} = require("../out/main/offline");
child.execFile = actual;

const sha = (s) => createHash("sha256").update(s).digest("hex");
const read = (file) => fs.readFileSync(file, "utf8");
function write(file, text) {
  fs.mkdirSync(dirname(file), { recursive: true });
  fs.writeFileSync(file, text, { mode: 0o700 });
}

function fixture(t) {
  const data = fs.realpathSync.native(fs.mkdtempSync(join(tmpdir(), "upgrade-")));
  t.after(() => fs.rmSync(data, { force: true, recursive: true }));
  const folder = join(data, "package");
  const files = paths(data);
  const engine = "cad_for_ai-2.0-py3-none-any.whl";
  const launcher = "cadforai_launcher-0.1.1-py3-none-any.whl";
  const wheels = [engine, launcher].map((file) => {
    write(join(folder, file), file);
    return { file, size: file.length, sha256: sha(file) };
  });
  const raw = JSON.stringify({
    cadforai: 1,
    version: "2.0",
    platform: process.platform,
    arch: process.arch,
    python: "3.14",
    wheels,
    launcher,
  });
  write(join(folder, manifest), raw);
  const old = {
    command: sha("old"),
    manager: sha("manager"),
    wheel: sha("prior launcher"),
  };
  write(files.command, "old");
  write(files.manager, "manager");
  write(files.receipt, JSON.stringify(old));
  const pointer = join(files.root, "engine", "current.json");
  write(pointer, JSON.stringify({ version: "1.0", previous: "0.9" }));
  write(join(data, "engine.json"), "previous pairing");
  write(join(data, "settings.json"), "preferences");
  write(join(data, "project", ".cadforai", "names.json"), "history");
  const options = {
    folder,
    checksum: sha(raw),
    python: join(data, "python.exe"),
    upgradeFrom: old.wheel,
  };
  write(options.python, "test interpreter");
  const commands = [];
  const state = { fail: "" };
  execute = (command, args, settings, done) => {
    commands.push(command);
    const result = (value) =>
      done(null, {
        stdout: typeof value === "string" ? value : JSON.stringify(value),
      });
    if (args.includes("-c")) return result(state.runtime || "3.14 " + process.arch + " 0");
    if (args[0] === "cleanup") {
      state.moves.push(args);
      return result({
        ok: true,
        action: "cleanup",
        operation: args.includes("--restore") ? "restore" : "quarantine",
        dry_run: args.includes("--dry-run"),
        current: "1.0",
        previous: "0.9",
        skipped: [{ version: "0.1" }],
        candidates: [{ version: "0.8", bytes: 2034, files: 10, approve_sha256: sha("approved") }],
        moved: args.includes("--approve") ? "0.8" : undefined,
        ...state.review,
      });
    }
    if (args[0] === "repair") {
      state.repairs.push(args);
      if (state.fail === "interrupted") {
        write(join(files.root, "engine", ".repair.json"), "{}");
        return done(Error());
      }
      return result({
        ok: true,
        action: "repair",
        dry_run: args.includes("--dry-run"),
        version: "2.0",
        previous: "1.0",
        files: 12,
        bytes: 3050,
        changed: true,
        approve_sha256: sha("approved"),
        backup: ".repair-backup-example",
        ...state.review,
      });
    }
    if (args.includes("venv")) {
      write(files.python, "interpreter");
      return result("");
    }
    if (args.includes("pip")) {
      if (state.fail === "pip") return done(Error());
      write(files.command, "replacement");
      write(files.manager, "new manager");
      return result("");
    }
    if (args[0] === "status")
      return result({
        ok: true,
        version: "1.0",
        launcher_wheel_sha256: sha(launcher),
      });
    if (state.fail === "install") return done(Error());
    write(pointer, JSON.stringify({ version: "2.0", previous: "1.0" }));
    return result({ ok: true, version: "2.0", action: "install" });
  };
  return { data, files, options, commands, old, state, pointer };
}

test("archive and restore only move the reviewed obsolete engine", async (t) => {
  const { data, state, pointer } = fixture(t);
  state.moves = [];
  const before = read(pointer);
  for (const restore of [false, true]) {
    const listed = await olderEngines(data, restore, "", () => assert.fail("no approval required to list"));
    assert.deepEqual(listed.items, [{ version: "0.8", files: 10, bytes: 2034 }]);
    assert.equal(listed.skipped, 1);
    assert.equal((await olderEngines(data, restore, "0.8", async () => false)).cancelled, true);
    assert.ok(state.moves.at(-1).includes("--dry-run"));
    const result = await olderEngines(data, restore, "0.8", async (candidate) => candidate.version === "0.8");
    assert.equal(result.moved, "0.8");
    assert.deepEqual(state.moves.at(-1).slice(-2), ["--approve", sha("approved")]);
    assert.equal(state.moves.at(-1).includes("--restore"), restore);
    assert.equal(read(pointer), before);
  }
  for (const invalid of ["../", "0.9", "1.0", "9.9"]) {
    await assert.rejects(
      olderEngines(data, false, invalid, () => assert.fail("unexpected approval")),
      { code: "E_SETUP_CLEANUP" },
    );
  }
  state.review = { current: "0.8" };
  await assert.rejects(
    olderEngines(data, false, "0.8", () => assert.fail("protected")),
    { code: "E_SETUP_CLEANUP" },
  );
  assert.equal(read(pointer), before);
});

test("repair reviews the exact selected kit, handles cancellation and forwards only the approved digest", async (t) => {
  const { data, files, options, commands, state } = fixture(t);
  const { folder, checksum } = options;
  await assert.rejects(repairEngine(data, folder, checksum, assert.fail), { code: "E_SETUP_REPAIR" });
  assert.equal(commands.length, 0);
  await changeEngine(data, options);
  const before = read(join(data, "engine.json"));
  state.repairs = [];
  const cancel = async (plan) => {
    assert.deepEqual(plan, { version: "2.0", previous: "1.0", files: 12, bytes: 3050, changed: true });
    return false;
  };
  assert.equal(await repairEngine(data, folder, checksum, cancel), undefined);
  assert.equal(state.repairs.length, 1);
  assert.ok(state.repairs[0].includes("--dry-run"));
  const repair = await repairEngine(data, folder, checksum, async () => true);
  assert.deepEqual(repair, { engine: "2.0", backup: ".repair-backup-example" });
  assert.deepEqual(state.repairs[2].slice(-2), ["--approve", sha("approved")]);
  assert.deepEqual(state.repairs[2].slice(0, -2), state.repairs[1].slice(0, -1));
  assert.equal(read(join(data, "engine.json")), before);
  assert.ok(!fs.existsSync(join(files.root, ".setup.lock")));
});

test("repair refuses malformed reviews and a launcher that changed while the dialog was open", async (t) => {
  const { data, files, options, state } = fixture(t);
  await changeEngine(data, options);
  const { folder, checksum } = options;
  state.repairs = [];
  for (const review of [
    { version: "1.0" },
    { previous: "../escape" },
    { files: -1 },
    { bytes: "0" },
    { approve_sha256: "wrong" },
    { dry_run: false },
  ]) {
    state.review = review;
    await assert.rejects(repairEngine(data, folder, checksum, assert.fail), { code: "E_SETUP_REPAIR" });
  }
  state.review = {};
  await assert.rejects(
    repairEngine(data, folder, checksum, async () => {
      write(files.manager, "replacement");
      return true;
    }),
    { code: "E_SETUP_LAUNCHER" },
  );
  assert.ok(state.repairs.every((args) => args.includes("--dry-run")));
});

test("interrupted repair preserves the recovery record and supplies specific diagnostics", async (t) => {
  const { data, files, options, state } = fixture(t);
  await changeEngine(data, options);
  state.repairs = [];
  state.fail = "interrupted";
  await assert.rejects(repairEngine(data, options.folder, options.checksum, assert.fail), {
    code: "E_SETUP_REPAIR_RECOVERY",
  });
  assert.ok(fs.existsSync(join(files.root, "engine", ".repair.json")));
});

test("incompatible Python version, architecture or extension ABI stops before replacing the launcher", async (t) => {
  const { data, files, options, commands, state } = fixture(t);
  const file = "test-1.0-cp314-cp314-win_amd64.whl";
  write(join(options.folder, file), file);
  const kit = readKit(options.folder, options.checksum);
  kit.wheels.push({ file, sha256: sha(file), size: file.length });
  const raw = JSON.stringify(kit);
  write(join(options.folder, manifest), raw);
  options.checksum = sha(raw);
  for (const runtime of ["3.13 " + process.arch + " 0", "3.14 other 0", "3.14 " + process.arch + " 1"]) {
    state.runtime = runtime;
    await assert.rejects(changeEngine(data, options), { code: "E_SETUP_PLATFORM" });
    assert.equal(read(files.command), "old");
    assert.equal(read(join(data, "engine.json")), "previous pairing");
  }
  assert.deepEqual(commands, Array(3).fill(options.python));
});

test("changed wheel requires the exact reviewed prior digest, then preserves stable command and backup", async (t) => {
  const { data, files, options, commands, old } = fixture(t);
  const kit = readKit(options.folder, options.checksum);
  const review = await launcherReview(data, kit);
  assert.deepEqual(review, { from: old.wheel, to: sha(kit.launcher) });
  for (const upgradeFrom of [undefined, sha("other")]) {
    await assert.rejects(changeEngine(data, { ...options, upgradeFrom }), {
      code: "E_SETUP_LAUNCHER_REVIEW",
    });
    assert.equal(read(files.command), "old");
    assert.equal(commands.length, 0);
  }
  const result = await changeEngine(data, options);
  assert.equal(result.engine, "2.0");
  assert.equal(read(files.command), "replacement");
  assert.equal(JSON.parse(read(join(data, "engine.json"))).executable, files.command);
  assert.equal(read(join(files.root, result.launcherBackup, "receipt.json")), JSON.stringify(old));
  assert.equal(read(join(data, "settings.json")), "preferences");
  assert.equal(read(join(data, "project", ".cadforai", "names.json")), "history");
});

test("corrupt receipts and redirected launcher directories are never replaced", async (t) => {
  const { data, files, options, commands, old } = fixture(t);
  for (const bad of [{ ...old, wheel: "?" }, { ...old, command: sha("changed") }, {}]) {
    write(files.receipt, JSON.stringify(bad));
    await assert.rejects(changeEngine(data, options), {
      code: "E_SETUP_LAUNCHER",
    });
  }
  write(files.receipt, JSON.stringify(old));
  const original = join(data, "elsewhere");
  fs.renameSync(files.launcher, original);
  try {
    fs.symlinkSync(original, files.launcher, process.platform === "win32" ? "junction" : "dir");
  } catch (error) {
    if (error.code !== "EPERM") throw error;
    // Sandboxed Windows runners can forbid junction creation. Exercise the redirected path check there too.
    fs.renameSync(original, files.launcher);
    const realpath = fs.realpathSync.native;
    t.mock.method(fs.realpathSync, "native", (path) => (path === files.launcher ? original : realpath(path)));
  }
  await assert.rejects(changeEngine(data, options), {
    code: "E_SETUP_LAUNCHER",
  });
  assert.equal(read(files.command), "old");
  assert.equal(commands.length, 0);
});

for (const stage of ["pip", "install", "pairing"]) {
  test("failed " + stage + " restores original launcher, pairing and selection", async (t) => {
    const { data, files, options, state, pointer, old } = fixture(t);
    const before = read(pointer);
    state.fail = stage;
    if (stage === "pairing")
      t.mock.method(setup, "remember", () => {
        throw Error();
      });
    await assert.rejects(changeEngine(data, options));
    assert.equal(read(files.command), "old");
    assert.equal(read(files.receipt), JSON.stringify(old));
    assert.equal(read(pointer), before);
    assert.equal(read(join(data, "engine.json")), "previous pairing");
    assert.ok(!fs.existsSync(join(files.root, ".setup.lock")));
  });
}

test("blocked recovery leaves a separate intact launcher backup and the failed upgrade", async (t) => {
  const { data, files, options, state, old } = fixture(t);
  state.fail = "install";
  const rename = fs.renameSync;
  t.mock.method(fs, "renameSync", (source, destination) => {
    if (basename(source).startsWith("launcher-backup-")) throw Error("locked");
    rename(source, destination);
  });
  await assert.rejects(changeEngine(data, options), {
    code: "E_SETUP_LAUNCHER_RECOVERY",
  });
  const dirs = fs.readdirSync(files.root);
  const backup = dirs.find((d) => d.startsWith("launcher-backup-"));
  assert.equal(read(join(files.root, backup, "receipt.json")), JSON.stringify(old));
  assert.ok(dirs.some((d) => d.startsWith("launcher-failed-")));
  assert.equal(read(join(data, "engine.json")), "previous pairing");
});
